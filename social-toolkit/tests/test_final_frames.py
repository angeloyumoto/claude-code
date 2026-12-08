"""Final polish of the frames: a changed number on a still picture, the last-instant cut, TS clocks, OCR progress."""

from __future__ import annotations

import os
import subprocess

import pytest

from toolkit import describe, frames, ocr, uploads, vision
from toolkit.ytdlp_utils import ffmpeg_path

needs_numpy = pytest.mark.skipif(frames._np is None, reason="numpy is not installed")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _ffmpeg(*args):
    subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


def _text(words: str, when: str = "1") -> str:
    font = f"fontfile={FONT}:" if os.path.exists(FONT) else ""
    return (f"drawtext={font}fontsize=18:fontcolor=white:x=900:y=600:text='{words}':enable='{when}'")


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    d = tmp_path_factory.mktemp("final-frames")
    h264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    try:
        # A 1080p still slide whose price changes from $09 to $89 at 5 s, in 18 px text.
        _ffmpeg("-f", "lavfi", "-i", "color=c=0x203040:s=1920x1080:r=25:d=10", "-vf",
                _text("Only $09 today", "lt(t,5)") + "," + _text("Only $89 today", "gte(t,5)"), *h264, d / "price.mp4")
        _ffmpeg("-f", "lavfi", "-i", "color=c=0x203040:s=1920x1080:r=25:d=26", "-vf", _text("Only $09 today"),
                *h264, d / "still.mp4")
    except subprocess.CalledProcessError:
        pytest.skip("this ffmpeg can't draw text")
    # MPEG-TS whose picture starts 1 s after its sound, with a white flash 1 s into the picture (2 s into the file).
    _ffmpeg("-itsoffset", "1", "-f", "lavfi", "-i",
            "color=c=black:s=160x120:r=25:d=5,drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='between(t,1,1.4)'",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-map", "0:v", "-map", "1:a", *h264,
            "-c:a", "aac", "-f", "mpegts", d / "flash_early.ts")
    _ffmpeg("-i", d / "flash_early.ts", "-an", "-c", "copy", d / "picture_only.ts")
    _ffmpeg("-i", d / "flash_early.ts", "-c", "copy", d / "flash_early.mkv")
    return d


# --------------------------------------------------------------------------- 1. a changed number on a still slide

@needs_numpy
def test_a_changed_price_on_a_still_slide_is_kept(media, tmp_path):
    kept, plan = frames.extract(str(media / "price.mp4"), str(tmp_path / "f"), 10.0, "standard", skip_same=True)
    times = [f["t"] for f in kept]
    # the first frame, then the first frame with the new price (6 s); the look-alike ones in between are left out
    assert times == pytest.approx([0.0, 6.0], abs=0.05)
    assert plan["same_skipped"] == 3


@needs_numpy
def test_a_truly_still_slide_is_still_thinned_to_its_keep_alive_frames(media, tmp_path):
    kept, plan = frames.extract(str(media / "still.mp4"), str(tmp_path / "f"), 26.0, "standard", skip_same=True)
    assert [f["t"] for f in kept] == pytest.approx([0.0, 12.0, 24.0], abs=0.05)
    assert plan["same_skipped"] == 10


@needs_numpy
def test_frames_that_cannot_be_read_back_are_all_kept(media, tmp_path, monkeypatch):
    monkeypatch.setattr(frames, "_thumbs", lambda pattern: iter(()))
    kept, plan = frames.extract(str(media / "still.mp4"), str(tmp_path / "f"), 26.0, "standard", skip_same=True)
    assert len(kept) == 13 and plan["same_skipped"] == 0


# --------------------------------------------------------------------------- 2. a cut in the very last instant

def test_a_cut_in_the_last_instant_does_not_count_as_missing():
    got = [{"t": 0.0}, {"t": 2.0, "cut": True}, {"t": 4.0}, {"t": 6.0, "cut": True}, {"t": 9.96}]
    plan = {"cuts": [2.0, 6.0, 9.9], "found": 5}  # 9.9: no frame after it (extract keeps the tiny copy's time)
    assert describe._cuts_covered(plan, got, 10.0) == "each cut"
    assert describe._cuts_covered({"cuts": [2.0, 6.0, 9.95], "found": 5}, got[:4] + [{"t": 9.9}], 10.0) == "each cut"


def test_a_cut_that_lost_its_frame_is_still_counted():
    got = [{"t": 0.0}, {"t": 2.0, "cut": True}, {"t": 8.0}]
    assert describe._cuts_covered({"cuts": [2.0, 5.0], "found": 4}, got, 10.0) == "1 of the 2 cuts"
    # the last frame is a cut frame: it counts, and a missing cut before it still shows
    got = [{"t": 0.0}, {"t": 4.0}, {"t": 9.5, "cut": True}]
    assert describe._cuts_covered({"cuts": [3.0, 9.5], "found": 4}, got, 10.0) == "1 of the 2 cuts"
    assert describe._cuts_covered({"cuts": [9.5], "found": 3}, got, None) == "each cut"


# --------------------------------------------------------------------------- 3. TS files keep the file's clock

@needs_numpy
def test_frames_of_a_ts_file_count_from_the_files_start_like_its_sound(media, tmp_path, monkeypatch):
    kept, plan = frames.extract(str(media / "flash_early.ts"), str(tmp_path / "a"), None, "max")
    assert kept[0]["t"] == pytest.approx(1.0, abs=0.1)  # the picture starts 1 s after the sound
    assert plan["cuts"][0] == pytest.approx(2.0, abs=0.15)  # the flash, on the sound's timeline
    monkeypatch.setattr(frames, "_file_clock", lambda path: [])
    early, plan = frames.extract(str(media / "flash_early.ts"), str(tmp_path / "b"), None, "max")
    assert plan["cuts"][0] == pytest.approx(1.0, abs=0.15)  # what the picture's own clock said before


def test_only_own_clock_files_with_sound_get_the_extra_output(media):
    assert frames._file_clock(str(media / "flash_early.ts")) == ["-map", "0:a:0?", "-c", "copy", "-f", "null", "-"]
    assert frames._file_clock(str(media / "picture_only.ts")) == []
    assert frames._file_clock(str(media / "flash_early.mkv")) == []
    assert frames._file_clock(str(media / "still.mp4")) == []


def test_measuring_a_ts_file_counts_from_the_files_start(media):
    assert frames.measure_duration(str(media / "flash_early.ts")) == pytest.approx(6.0, abs=0.2)


# --------------------------------------------------------------------------- 4. a fairer share for the text reader

def test_reading_the_text_gets_a_fairer_share_of_the_progress_bar(media, fake_job, monkeypatch):
    asked = {}
    real_extract = frames.extract

    def extract(*args, **kwargs):
        asked["extract"] = args[5] if len(args) > 5 else kwargs.get("progress")
        return real_extract(*args, **kwargs)

    def read_frames(frame_list, job, progress, every=1):
        asked["ocr"] = progress
        return 0

    monkeypatch.setattr(frames, "extract", extract)
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_frames", read_frames)
    monkeypatch.setattr(vision, "get_provider", lambda name=None: None)
    path = media / "still.mp4"
    with open(path, "rb") as fh:
        up = uploads.save(fh, path.name)
    describe.run(fake_job(up["name"], {"upload_id": up["id"], "provider": "none"}))
    assert asked == {"extract": (0.46, 0.47), "ocr": (0.47, 0.5)}
