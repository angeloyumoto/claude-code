"""The "describe video" feature, offline: frames taken with the real ffmpeg from generated clips, the whole
describe job with a stand-in AI model and stand-in transcription, uploads, the server endpoints and settings."""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote, unquote

import pytest
from fastapi.testclient import TestClient

from toolkit import describe, frames, server, settings, transcripts, uploads, vision, whisper_engine
from toolkit.errors import ToolkitError
from toolkit.jobs import JobCancelled
from toolkit.ytdlp_utils import ffmpeg_path

H = {"X-Toolkit": "1"}
CUT_TIMES = [0.0, 2.0, 3.5, 5.5, 7.0, 9.0]  # every 2 s, plus the cuts at 3.5 s and 7.0 s
SPEECH = [
    {"start": 0.5, "end": 1.5, "text": " Hello there. "},
    {"start": 4.0, "end": 5.0, "text": "Now the color bars."},
    {"start": 7.8, "end": 8.6, "text": "And now it is red."},
]
VTT = """WEBVTT

00:00:00.500 --> 00:00:01.500
Captions from the page.
"""


@pytest.fixture(autouse=True)
def keep_look_alike_frames(monkeypatch):
    """The test clips are mostly still pictures: keep every frame here (tests of skipping turn it back on)."""
    monkeypatch.setattr(frames, "SAME_LEVELS", 0)


# --------------------------------------------------------------------------- generated media

def _ffmpeg(*args: str) -> None:
    subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


H264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    d = tmp_path_factory.mktemp("media")
    # Three different pictures one after the other (cuts at 3.5 s and 7 s) with a tone under them.
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=3.5:s=160x120:r=10", "-f", "lavfi", "-i", "smptebars=d=3.5:s=160x120:r=10",
            "-f", "lavfi", "-i", "color=c=red:d=3:s=160x120:r=10", "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
            "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-map", "3:a",
            *H264, "-c:a", "aac", "-shortest", str(d / "cuts.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=2:s=180x320:r=5", *H264, str(d / "vertical.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=1:s=320x180:r=5", *H264, str(d / "landscape.mp4"))
    _ffmpeg("-display_rotation", "90", "-i", str(d / "landscape.mp4"), "-c", "copy", str(d / "rotated.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=1:s=1600x900:r=5", *H264, str(d / "big.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=30:s=160x120:r=10", *H264, str(d / "long.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:a", "libmp3lame", str(d / "tone.mp3"))
    (d / "notes.txt").write_text("This is not a video.\n" * 20)
    return {p.stem: p for p in d.iterdir()}


def save_upload(path: Path, name: str | None = None) -> dict:
    with open(path, "rb") as fh:
        return uploads.save(fh, name or path.name)


def leftover_workdirs() -> list[str]:
    if not settings.TEMP_DIR.exists():
        return []
    return [p.name for p in settings.TEMP_DIR.iterdir() if p.name.startswith("describe-")]


# --------------------------------------------------------------------------- frames.probe

def test_probe_video_with_sound(media):
    info = frames.probe(str(media["cuts"]))
    assert info["duration"] == pytest.approx(10.0, abs=0.1) and info["start"] == pytest.approx(0.0, abs=0.1)
    assert (info["width"], info["height"]) == (160, 120)
    assert info["has_video"] is True and info["has_audio"] is True


def test_probe_vertical_and_rotated_video(media):
    info = frames.probe(str(media["vertical"]))
    assert (info["width"], info["height"]) == (180, 320)
    assert info["has_video"] is True and info["has_audio"] is False
    rotated = frames.probe(str(media["rotated"]))  # stored 320x180 with a "rotate 90°" display matrix
    assert (rotated["width"], rotated["height"]) == (180, 320)


def test_probe_audio_only(media):
    info = frames.probe(str(media["tone"]))
    assert info["has_video"] is False and info["has_audio"] is True
    assert info["width"] is None and info["duration"] == pytest.approx(2.0, abs=0.15)


def test_probe_rejects_other_files(media, tmp_path):
    fake_video = tmp_path / "notes.mp4"  # text with a video file name
    fake_video.write_bytes(media["notes"].read_bytes())
    noise = tmp_path / "noise.bin"
    noise.write_bytes(bytes(range(256)) * 12)
    for path in (fake_video, noise, tmp_path / "missing.mp4"):
        with pytest.raises(ToolkitError, match="isn't a video or audio file"):
            frames.probe(str(path))


def test_probe_rejects_a_text_file(media):
    with pytest.raises(ToolkitError, match="isn't a video or audio file"):
        frames.probe(str(media["notes"]))


def test_frames_need_ffmpeg(monkeypatch, media):
    monkeypatch.setattr(frames, "ffmpeg_path", lambda: None)
    with pytest.raises(ToolkitError, match="ffmpeg is missing"):
        frames.probe(str(media["cuts"]))


# --------------------------------------------------------------------------- frames.plan / thin

@pytest.mark.parametrize("detail", ["standard", "high", "max"])
def test_plan_short_video_uses_the_level_as_is(detail):
    level = frames.DETAIL_LEVELS[detail]
    for duration in (None, 0, 5.0, 30.0):
        p = frames.plan(duration, detail)
        assert p == {"interval": level["interval"], "min_gap": level["min_gap"], "max_frames": level["max_frames"],
                     "edge": level["edge"]}


@pytest.mark.parametrize("detail", ["standard", "high", "max"])
@pytest.mark.parametrize("duration", [600.0, 3600.0, 4 * 3600.0])
@pytest.mark.parametrize("cuts", [None, 0, 12, 10_000])
def test_plan_long_video_uses_the_whole_frame_budget(detail, duration, cuts):
    level = frames.DETAIL_LEVELS[detail]
    p = frames.plan(duration, detail, cuts)
    assert p["interval"] >= level["interval"]
    regular = duration / p["interval"]
    # The cut frames come off the budget first (at most half of it); the regular frames get all the rest.
    budget = level["max_frames"] - min(cuts or 0, level["max_frames"] // 2)
    if p["interval"] > level["interval"]:
        assert regular == pytest.approx(budget, rel=0.01)
    else:
        assert regular <= budget
    assert p["min_gap"] == pytest.approx(max(level["min_gap"], p["interval"] / 4), abs=0.001)
    assert p["max_frames"] == level["max_frames"] and p["edge"] == level["edge"]


def test_plan_examples_and_unknown_level():
    assert frames.plan(3600, "standard")["interval"] == pytest.approx(24.0)
    assert frames.plan(3600, "standard")["min_gap"] == pytest.approx(6.0)
    assert frames.plan(600, "standard", cuts=30)["interval"] == pytest.approx(5.0)
    assert frames.plan(3600, "max")["interval"] == pytest.approx(6.0)
    assert frames.plan(120, "high")["interval"] == 1.0
    assert frames.plan(60, "ultra") == frames.plan(60, "standard")
    longer = [frames.plan(d, "high")["interval"] for d in (60, 600, 6000)]
    assert longer == sorted(longer) and longer[0] < longer[-1]


def test_thin_keeps_first_last_and_limit():
    items = [{"t": float(i)} for i in range(100)]
    for limit in (2, 3, 7, 50, 99):
        kept = frames.thin(items, limit)
        assert len(kept) == limit and kept[0]["t"] == 0.0 and kept[-1]["t"] == 99.0
        assert [k["t"] for k in kept] == sorted({k["t"] for k in kept})  # in order, no repeats
    assert frames.thin(items, 100) == items and frames.thin(items, 500) == items
    assert frames.thin(items, 1) == items[:1]
    kept = frames.thin(items, 12)
    gaps = [b["t"] - a["t"] for a, b in zip(kept, kept[1:])]
    assert max(gaps) - min(gaps) <= 1.0  # spread evenly


# --------------------------------------------------------------------------- frames.extract

def test_extract_takes_regular_frames_and_cuts(media, tmp_path, fake_job):
    job = fake_job()
    got, plan = frames.extract(str(media["cuts"]), str(tmp_path / "f"), 10.0, "standard", job, (0.4, 0.5))
    times = [f["t"] for f in got]
    assert times == pytest.approx(CUT_TIMES, abs=0.11)
    assert plan["found"] == len(got) == 6 and plan["interval"] == 2.0
    for f in got:
        data = Path(f["path"]).read_bytes()
        assert data[:2] == b"\xff\xd8" and Path(f["path"]).parent == tmp_path / "f"
    assert 0.4 <= job.progress <= 0.5 and any("Taking frames" in s for s in job.stages)


def test_extract_high_detail_and_start_offset(media, tmp_path):
    # an MPEG-TS copy starts at 1.4 s inside the file (31.4 s with an offset); times must still count from 0
    ts = tmp_path / "cuts.ts"
    subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(media["cuts"]), "-c", "copy",
                    "-output_ts_offset", "30", str(ts)], check=True)
    assert frames.probe(str(ts))["start"] > 30
    for path in (media["cuts"], ts):
        got, plan = frames.extract(str(path), str(tmp_path / path.suffix[1:]), 10.0, "high")
        assert plan["interval"] == 1.0 and plan["min_gap"] == 0.5
        # every second, the cuts at 3.5 s and 7 s, and the regular spacing restarting after each cut
        expected = (0, 1, 2, 3, 3.5, 4.5, 5.5, 6.5, 7, 8, 9)
        # The .ts copy's sound starts 0.023 s before its picture; frames now count from the file's start, like
        # the sound timeline, so its frames sit a little later.
        assert [f["t"] for f in got] == pytest.approx(expected, abs=0.15)


def test_extract_shrinks_big_frames_and_keeps_orientation(media, tmp_path):
    big, _ = frames.extract(str(media["big"]), str(tmp_path / "big"), 1.0, "standard")
    info = frames.probe(big[0]["path"])
    assert (info["width"], info["height"]) == (1024, 576)
    rotated, _ = frames.extract(str(media["rotated"]), str(tmp_path / "rot"), 1.0, "standard")
    info = frames.probe(rotated[0]["path"])
    assert (info["width"], info["height"]) == (180, 320)


def test_extract_thins_to_the_frame_limit(media, tmp_path, monkeypatch):
    monkeypatch.setitem(frames.DETAIL_LEVELS, "standard",
                        {"interval": 0.5, "min_gap": 0.25, "max_frames": 5, "edge": 256})
    got, plan = frames.extract(str(media["cuts"]), str(tmp_path / "f"), None, "standard")
    assert plan["found"] > 5 and len(got) == 5
    assert got[0]["t"] == 0.0 and got[-1]["t"] >= 9.0


def test_extract_from_a_file_without_pictures(media, tmp_path):
    with pytest.raises(ToolkitError):
        frames.extract(str(media["tone"]), str(tmp_path / "f"), 2.0, "standard")


def test_cancel_during_extract(media, tmp_path, fake_job):
    class CancelOnFirstFrame(fake_job):
        def update(self, progress=..., stage=None):
            super().update(progress, stage)
            self.cancel()

    job = CancelOnFirstFrame()
    started = time.monotonic()
    with pytest.raises(JobCancelled):
        frames.extract(str(media["long"]), str(tmp_path / "f"), 30.0, "max", job)
    assert time.monotonic() - started < 5


# --------------------------------------------------------------------------- a stand-in AI model

FRAME_RE = re.compile(r"^Frame (\d+) at ")
SUMMARY = {
    "overview": "A test pattern, then color bars, then a red screen.",
    "hook": "A moving test pattern.",
    "people": [{"label": "Person A", "description": "a test person"}, {"description": "no label"}, "junk"],
    "settings": "None; generated pictures.",
    "visual_style": "Hard cuts.",
    "key_moments": [{"time": 7, "what": "Red screen"}, {"time": "3.5", "what": "Bars"}, {"time": "soon"},
                    {"time": -2, "what": "Start"}],
}


class FakeProvider(vision.Provider):
    """Describes every frame it is shown as its own moment. `on_call(frame_numbers, job)` can raise or cancel."""

    name = "fake"
    batch_frames = 2

    def __init__(self, on_call=None, moments_for=None, batch_frames=2, name="fake"):
        super().__init__("fake-model")
        self.batch_frames, self.name = batch_frames, name
        self.on_call = on_call or (lambda numbers, job: None)
        self.moments_for = moments_for or (lambda numbers: [moment(n) for n in numbers])
        self.calls: list = []
        self.systems: list[str] = []
        self.contexts: list[str] = []
        self.summary_text = ""

    @property
    def label(self):
        return "Fake AI"

    def generate(self, system, parts, schema, max_tokens, job=None):
        assert max_tokens == describe.MAX_TOKENS
        if "overview" in schema["properties"]:
            assert schema is describe.SUMMARY_SCHEMA and len(parts) == 1
            self.calls.append("summary")
            self.summary_text = parts[0][1]
            return dict(SUMMARY), {"input_tokens": 50, "output_tokens": 5, "model": "fake-model-1"}
        assert schema is describe.MOMENT_SCHEMA
        numbers = [int(m.group(1)) for kind, value in parts if kind == "text" and (m := FRAME_RE.match(value))]
        images = [value for kind, value in parts if kind == "image"]
        assert len(images) == len(numbers) and all(img[:2] == b"\xff\xd8" for img in images)
        self.calls.append(numbers)
        self.systems.append(system)
        self.contexts.append(parts[0][1])
        self.on_call(numbers, job)
        return ({"moments": self.moments_for(numbers),
                 "people": [{"label": "Person A", "description": "a test person"}],
                 "summary": f"part with frames {numbers}"},
                {"input_tokens": 100, "output_tokens": 10, "cache_read_tokens": 1, "model": "fake-model-1"})

    def cost(self, usage):
        return usage["input_tokens"] / 1000


def moment(n: int) -> dict:
    return {"first_frame": n, **{key: f"{key} of frame {n}" for key, _ in describe.FIELDS}}


@pytest.fixture
def speech(monkeypatch):
    calls = []

    def fake_transcribe(path, job=None, translate=False, progress_range=(0.3, 0.98), target_lang=None):
        calls.append({"path": path, "translate": translate})
        return {"segments": [dict(s) for s in SPEECH], "language": "en", "duration": 10.0,
                "engine": "AI transcription (stand-in)"}

    monkeypatch.setattr(whisper_engine, "transcribe", fake_transcribe)
    return calls


def use_provider(monkeypatch, provider):
    monkeypatch.setattr(vision, "get_provider", lambda name=None: provider)
    return provider


def moment_at(moments: list[dict], t: float) -> dict:
    return next(m for m in moments if m["start"] <= t < m["end"])


def describe_upload(fake_job, path, name=None, **options):
    up = save_upload(path, name)
    job = fake_job(up["name"], {"upload_id": up["id"], **options})
    return describe.run(job), up, job


# --------------------------------------------------------------------------- describe.run, end to end

def test_describe_an_uploaded_video(media, fake_job, monkeypatch, speech):
    provider = use_provider(monkeypatch, FakeProvider())
    r, up, job = describe_upload(fake_job, media["cuts"], "My test clip.mp4", provider="claude", language="Spanish")

    assert r["kind"] == "describe" and r["url"] is None and r["platform"] == "upload"
    assert r["platform_name"] == "Your file" and r["title"] == "My test clip"
    assert r["duration"] == pytest.approx(10.0, abs=0.1) and (r["width"], r["height"]) == (160, 120)
    assert r["detail"] == "standard" and r["provider"] == "claude" and r["described_by"] == "Fake AI"
    assert r["language"] == "Spanish" and r["frames_used"] == 6

    # the AI saw the frames two at a time, then wrote the summary
    assert provider.calls == [[1, 2], [3, 4], [5, 6], "summary"]
    assert all("Write all descriptions in Spanish" in s for s in provider.systems)
    assert "part 1 of 3" in provider.contexts[0] and "frames 1 to 2 of 6" in provider.contexts[0]
    assert "Hello there." in provider.contexts[0] and "And now it is red." not in provider.contexts[0]
    assert "Person A: a test person" in provider.contexts[1]  # people seen earlier are passed on
    assert "part with frames [1, 2]" in provider.contexts[1]  # and so is the story so far

    moments = r["moments"]
    starts = [m["start"] for m in moments]
    assert starts == sorted(starts) and starts == pytest.approx(CUT_TIMES, abs=0.11)
    for i, m in enumerate(moments):
        assert m["start"] == m["frames"][0]["t"]  # each moment starts at one of its frames
        assert m["end"] == (moments[i + 1]["start"] if i + 1 < len(moments) else r["duration"])
        assert m["shot"] == f"shot of frame {i + 1}" and m["missing"] is False
        assert "first_frame" not in m and "_missing" not in m
    for seg in SPEECH:  # each line belongs to the moment its middle falls in
        assert seg["text"].strip() in moment_at(moments, (seg["start"] + seg["end"]) / 2)["speech"]
    assert sum(1 for m in moments if m["speech"]) == 3

    s = r["summary"]
    assert s["overview"].startswith("A test pattern") and s["settings"] == "None; generated pictures."
    assert s["people"] == [{"label": "Person A", "description": "a test person"}]
    assert s["key_moments"] == [{"time": 0.0, "what": "Start"}, {"time": 3.5, "what": "Bars"},
                                {"time": 7.0, "what": "Red screen"}]
    assert "[00:00–00:02] shot of frame 1 / action of frame 1" in provider.summary_text
    assert "[00:00.5] Hello there." in provider.summary_text

    assert r["usage"] == {"input_tokens": 350, "output_tokens": 35, "cache_write_tokens": 0, "cache_read_tokens": 3,
                          "models": ["fake-model-1"], "cost_usd": 0.35}
    assert r["transcript"]["source"] == "AI transcription (stand-in)" and r["transcript"]["language"] == "en"
    assert [t["text"] for t in r["transcript"]["segments"]] == [s["text"].strip() for s in SPEECH]
    assert len(speech) == 1 and speech[0]["path"].endswith("My test clip.mp4")
    assert any("The AI didn't hear the sound itself" in n for n in r["notes"])
    assert all("aren't described" not in n for n in r["notes"])
    assert isinstance(r["sounds"], list) and r["frame_interval"] == 2.0 and r["speech_status"] == "transcribed"

    # files on disk
    base = settings.download_dir()
    folder = base / r["folder"]
    assert r["folder"] == "Video descriptions/My test clip" and folder.is_dir()
    names = {"txt": "description.txt", "md": "description.md", "srt": "description.srt", "json": "description.json",
             "csv": "shot list.csv", "av": "A-V script.html"}
    assert sorted(r["files"]) == sorted(names)
    for kind, entry in r["files"].items():
        assert entry["url"].startswith("/api/files/") and entry["name"] == names[kind]
        assert (base / unquote(entry["url"][len("/api/files/"):])).is_file()
        assert entry["size"] == (folder / entry["name"]).stat().st_size
    jpgs = sorted((folder / "frames").glob("*.jpg"))
    assert len(jpgs) == r["frames_used"] and jpgs[0].name == "frame 0001 at 00-00.jpg"
    frame_urls = [f["url"] for m in moments for f in m["frames"]]
    assert len(frame_urls) == 6 and r["thumbnail"] == frame_urls[0]
    assert all((base / unquote(u[len("/api/files/"):])).is_file() for u in frame_urls)

    saved = json.loads((folder / "description.json").read_text(encoding="utf-8"))
    assert saved["moments"] == moments and saved["summary"] == s and saved["title"] == "My test clip"
    txt = (folder / "description.txt").read_text(encoding="utf-8")
    assert "Described by: Fake AI" in txt and "TIMELINE" in txt and 'Said: "Hello there."' in txt
    assert "[00:00 – 00:02]" in txt and "FULL TRANSCRIPT" in txt and "KEY MOMENTS" in txt
    md = (folder / "description.md").read_text(encoding="utf-8")
    assert md.startswith("# My test clip\n") and "### [00:00 – 00:02]" in md and "**Shot:** shot of frame 1" in md
    srt = (folder / "description.srt").read_text(encoding="utf-8")
    assert srt.startswith("1\n00:00:00,000 --> 00:00:02,000\naction of frame 1\n[Text: on_screen_text of frame 1]")
    assert srt.count(" --> ") == 6
    sheet = (folder / "shot list.csv").read_bytes().decode("utf-8")
    assert sheet.startswith("\ufeff#,Start,End,Seconds,Shot,What happens,People,Items,On-screen text,Editing,Sound,Said\r\n")
    assert "1,0:00:00,0:00:02,2.0,shot of frame 1,action of frame 1," in sheet and sheet.count("\r\n") == 7
    av = (folder / "A-V script.html").read_text(encoding="utf-8")
    assert "<title>A/V script: My test clip</title>" in av and av.count("<tr><td class=t>") == 6
    assert "“Hello there.”" in av and "<b>On-screen text:</b> on_screen_text of frame 1" in av
    # pacing from the cuts measured in the clip (3.5 s and 7 s; the frame after each is a tenth of a second on)
    assert r["cuts"] == pytest.approx([3.6, 7.1], abs=0.11)
    assert r["pacing"]["measured"] is True and r["pacing"]["cuts"] == 2 and r["pacing"]["first_5s"] == 1
    assert "PACING" in txt and "2 cuts (cuts measured in the video): 12.0 a minute" in txt

    # clean-up: the upload and the work folder are gone
    assert uploads.path_for(up["id"]) is None and not (uploads.upload_root() / up["id"]).exists()
    assert leftover_workdirs() == []
    assert job.stages[-1] == "Saving the description…" and job.progress == pytest.approx(0.97)


def test_a_declined_part_becomes_a_placeholder(media, fake_job, monkeypatch, speech):
    def decline_second_part(numbers, job):
        if 3 in numbers:
            raise vision.Declined("cyber")

    provider = use_provider(monkeypatch, FakeProvider(decline_second_part))
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert provider.calls == [[1, 2], [3, 4], [5, 6], "summary"]
    moments = r["moments"]
    assert [m["missing"] for m in moments] == [False, False, True, False, False]
    gap = moments[2]
    assert gap["shot"] == "Not described: the AI declined this part." and gap["action"] == ""
    assert len(gap["frames"]) == 2 and gap["start"] == pytest.approx(3.5, abs=0.11)
    assert gap["end"] == moments[3]["start"]
    assert any("wasn't described: the AI declined it (cyber)" in n for n in r["notes"])
    assert "Not described" not in provider.summary_text  # missing parts are left out of the summary request
    assert r["usage"]["input_tokens"] == 250  # two parts and the summary


def test_a_declined_part_still_counts_toward_the_cost(media, fake_job, monkeypatch, speech):
    """A refusal can be billed: what the refused request used is added to the totals."""
    def decline_second_part(numbers, job):
        if 3 in numbers:
            exc = vision.Declined("cyber")
            exc.usage = {"input_tokens": 70, "output_tokens": 0, "model": "fake-model-1"}
            raise exc

    use_provider(monkeypatch, FakeProvider(decline_second_part))
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert r["usage"]["input_tokens"] == 320  # two parts, the refused part and the summary


def test_bad_output_splits_the_part_and_retries(media, fake_job, monkeypatch, speech):
    def only_small_parts(numbers, job):
        if len(numbers) > 2:
            raise vision.BadOutput("cut off")

    provider = use_provider(monkeypatch, FakeProvider(only_small_parts, batch_frames=4))
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert provider.calls == [[1, 2, 3, 4], [1, 2], [3, 4], [5, 6], "summary"]
    assert [m["start"] for m in r["moments"]] == pytest.approx(CUT_TIMES, abs=0.11)
    assert not any(m["missing"] for m in r["moments"])
    assert not any("wasn't described" in n for n in r["notes"])


def test_bad_output_on_a_single_frame_becomes_a_placeholder(media, fake_job, monkeypatch, speech):
    def frame_one_is_unreadable(numbers, job):
        if 1 in numbers:
            raise vision.BadOutput("not JSON")

    provider = use_provider(monkeypatch, FakeProvider(frame_one_is_unreadable))
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert provider.calls == [[1, 2], [1], [2], [3, 4], [5, 6], "summary"]
    first = r["moments"][0]
    assert first["missing"] is True and first["shot"] == "Not described: the AI's answer couldn't be read."
    assert len(first["frames"]) == 1 and r["moments"][1]["shot"] == "shot of frame 2"
    assert len(r["moments"]) == 6
    assert any("the AI's answer couldn't be read" in n for n in r["notes"])


def test_moments_pointing_at_other_frames_are_cleaned(media, fake_job, monkeypatch, speech):
    def messy(numbers):
        first, last = numbers[0], numbers[-1]
        if first == 3:  # nothing usable for the middle part
            return [{"first_frame": 99, "shot": "outside"}, {"first_frame": 0, "shot": "zero"}, "junk"]
        return [moment(last), {"first_frame": last, "shot": "duplicate"}, {"first_frame": last + 5, "shot": "later"},
                {"first_frame": first - 1, "shot": "earlier"}, {"first_frame": "x"}, None]

    use_provider(monkeypatch, FakeProvider(moments_for=messy))
    r, _, _ = describe_upload(fake_job, media["cuts"])
    moments = r["moments"]
    assert [m["shot"] for m in moments] == ["shot of frame 2", "Not described: the AI returned nothing for this part.",
                                            "shot of frame 6"]
    assert [len(m["frames"]) for m in moments] == [2, 2, 2]  # the kept moment covers the start of its part
    assert moments[0]["start"] == 0.0 and moments[1]["missing"] is True
    assert [m["start"] for m in moments] == sorted(m["start"] for m in moments)


def test_clean_moments_unit():
    raw = [{"first_frame": 4, "shot": "B", "action": "None.", "people": "n/a", "objects": "-", "on_screen_text": "SALE",
            "editing": "nothing"},
           {"first_frame": 4, "shot": "duplicate"}, {"first_frame": 9, "shot": "outside"},
           {"first_frame": 2, "shot": "before"}, "junk", {"first_frame": "x"}, {"first_frame": "5", "shot": "C"}]
    cleaned = describe._clean_moments(raw, 3, 3)
    assert [m["first_frame"] for m in cleaned] == [3, 5]
    assert cleaned[0] == {"first_frame": 3, "shot": "B", "action": "", "people": "", "objects": "",
                          "on_screen_text": "SALE", "editing": "", "sound": ""}
    assert cleaned[1]["shot"] == "C" and cleaned[1]["action"] == ""
    empty = describe._clean_moments(None, 7, 2)
    assert empty == [describe._placeholder(7, "the AI returned nothing for this part.")]


def test_local_model_summary_uses_part_summaries(media, fake_job, monkeypatch, speech):
    provider = use_provider(monkeypatch, FakeProvider(name="ollama"))
    describe_upload(fake_job, media["cuts"])
    assert "What happens, part by part:" in provider.summary_text and "Moments:" not in provider.summary_text
    assert "[00:00] part with frames [1, 2]" in provider.summary_text


def test_summary_failure_is_a_note(media, fake_job, monkeypatch, speech):
    class NoSummary(FakeProvider):
        def generate(self, system, parts, schema, max_tokens, job=None):
            if "overview" in schema["properties"]:
                raise vision.BadOutput("cut off")
            return super().generate(system, parts, schema, max_tokens, job)

    use_provider(monkeypatch, NoSummary())
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert r["summary"] is None and len(r["moments"]) == 6
    assert any("overall summary couldn't be written (cut off)" in n for n in r["notes"])


def test_no_ai_gives_frames_and_transcript(media, fake_job, speech):
    r, up, _ = describe_upload(fake_job, media["cuts"], provider="none")  # the real get_provider("none")
    assert r["described_by"] == "No AI (frames and transcript only)" and r["provider"] == "none"
    assert r["summary"] is None and r["usage"] is None
    assert len(r["moments"]) == r["frames_used"] == 6
    assert all(m[key] == "" for m in r["moments"] for key, _ in describe.FIELDS)
    assert [len(m["frames"]) for m in r["moments"]] == [1] * 6
    assert moment_at(r["moments"], 1.0)["speech"] == "Hello there."
    assert not any("Sounds and music" in n for n in r["notes"])
    assert (settings.download_dir() / r["folder"] / "description.srt").read_text().count("(no description)") == 6
    assert uploads.path_for(up["id"]) is None


def test_the_result_keeps_its_full_folder(media, fake_job, speech):
    """Where the files were saved, in full: the download folder in Settings may change later (Claude reads it)."""
    r, _, _ = describe_upload(fake_job, media["cuts"], provider="none")
    folder = (settings.download_dir() / r["folder"]).resolve()
    assert r["folder_path"] == str(folder) and (folder / "description.txt").is_file()
    assert json.loads((folder / "description.json").read_text(encoding="utf-8"))["folder_path"] == str(folder)


PAID_HINT = ("To let Claude do that, turn on \"Let Claude use paid services\" in Social Toolkit's Settings, or "
             "switch Settings to free transcription on this computer.")


@pytest.mark.parametrize("engine, label", [("groq", "Groq"), ("openai", "OpenAI")])
def test_a_description_claude_started_doesnt_pay_for_whats_said(media, fake_job, speech, engine, label):
    """The same rule as for Claude's transcripts: Groq or OpenAI only while the user lets Claude use paid services.
    The pictures are still described (here with no AI, which is free), without what's said."""
    settings.save({"transcribe_engine": engine, f"{engine}_api_key": "made-up-key-for-tests"})
    r, _, _ = describe_upload(fake_job, media["cuts"], provider="none", from_claude=True)
    assert speech == [] and r["transcript"] is None and r["frames_used"] == 6  # nothing was sent to transcribe
    assert (f"What's said couldn't be transcribed: Transcribing this file would use your {label} account, which "
            f"costs money. {PAID_HINT}") in r["notes"]


@pytest.mark.parametrize("change, from_claude", [
    ({"claude_can_spend": True}, True),  # the user allowed it
    ({"transcribe_engine": "local"}, True),  # free, on this computer
    ({}, False),  # the user's own description in the app
])
def test_a_description_transcribes_when_allowed(media, fake_job, speech, change, from_claude):
    settings.save({"transcribe_engine": "groq", "groq_api_key": "made-up-key-for-tests", **change})
    r, _, _ = describe_upload(fake_job, media["cuts"], provider="none", from_claude=from_claude)
    assert len(speech) == 1 and r["transcript"]["source"] == "AI transcription (stand-in)"
    assert not any("couldn't be transcribed" in n for n in r["notes"])


def test_video_without_sound_skips_transcription(media, fake_job, speech):
    r, _, _ = describe_upload(fake_job, media["vertical"], provider="none")
    assert speech == [] and r["transcript"] is None and "The video has no sound." in r["notes"]
    assert (r["width"], r["height"]) == (180, 320) and r["moments"][-1]["end"] == pytest.approx(2.0, abs=0.1)


def test_transcription_failure_is_a_note(media, fake_job, monkeypatch):
    def broken(path, job=None, translate=False, progress_range=(0.3, 0.98)):
        raise ToolkitError("Groq is down.", "Try again later.")

    monkeypatch.setattr(whisper_engine, "transcribe", broken)
    provider = use_provider(monkeypatch, FakeProvider())
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert any(n == "What's said couldn't be transcribed: Groq is down. Try again later." for n in r["notes"])
    assert r["transcript"] is None and all(m["speech"] == "" for m in r["moments"])
    assert len(r["moments"]) == 6 and provider.calls[-1] == "summary"
    assert "(nothing)" in provider.contexts[0] and "(no speech)" in provider.summary_text


def test_no_speech_found_is_a_note(media, fake_job, monkeypatch):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: {
        "segments": [{"start": 0, "end": 1, "text": "[Music]"}], "language": None, "engine": "stand-in"})
    r, _, _ = describe_upload(fake_job, media["cuts"], provider="none")
    assert "No speech was found in the video." in r["notes"] and r["transcript"]["segments"] == []


def test_audio_only_upload_is_refused(media, fake_job, monkeypatch, speech):
    use_provider(monkeypatch, FakeProvider())
    with pytest.raises(ToolkitError, match="no picture") as err:
        describe_upload(fake_job, media["tone"])
    assert "Transcripts tab" in err.value.hint
    assert speech == [] and leftover_workdirs() == []


def test_cancel_in_the_middle(media, fake_job, monkeypatch, speech):
    provider = use_provider(monkeypatch, FakeProvider(lambda numbers, job: job.cancel()))
    up = save_upload(media["cuts"])
    with pytest.raises(JobCancelled):
        describe.run(fake_job(up["name"], {"upload_id": up["id"]}))
    assert provider.calls == [[1, 2]]
    assert leftover_workdirs() == []
    assert not (settings.download_dir() / describe.OUTPUT_FOLDER).exists()
    assert uploads.path_for(up["id"]) is not None  # kept, so it can be tried again


def test_missing_upload_and_bad_choices(fake_job, monkeypatch):
    with pytest.raises(ToolkitError, match="isn't there any more"):
        describe.run(fake_job("gone.mp4", {"upload_id": "0" * 32, "provider": "none"}))
    with pytest.raises(ToolkitError, match="Unknown AI choice"):
        describe.run(fake_job("x.mp4", {"upload_id": "0" * 32, "provider": "skynet"}))
    with pytest.raises(ToolkitError, match="No Gemini API key"):  # checked before anything is downloaded
        describe.run(fake_job("https://example.com/v.mp4", {"provider": "gemini"}))
    assert leftover_workdirs() == []


def test_unknown_detail_and_odd_language_fall_back(media, fake_job, monkeypatch, speech):
    provider = use_provider(monkeypatch, FakeProvider())
    r, _, _ = describe_upload(fake_job, media["cuts"], detail="insane", language="<script>alert(1)</script>")
    assert r["detail"] == "standard" and r["language"] == "scriptalert(1)script"
    assert "Write all descriptions in scriptalert(1)script." in provider.systems[0]


# --------------------------------------------------------------------------- describe.run with a link

@pytest.fixture(scope="module")
def site(media):
    root = media["cuts"].parent
    (root / "clip.en.vtt").write_text(VTT)
    (root / "page.html").write_text(
        "<html><head><title>Captioned clip</title></head><body><video controls>"
        '<source src="cuts.mp4" type="video/mp4">'
        '<track kind="subtitles" src="clip.en.vtt" srclang="en" label="English"></video></body></html>')
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_describe_a_link_uses_the_pages_captions(site, fake_job, monkeypatch):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: pytest.fail("captions should be used"))
    provider = use_provider(monkeypatch, FakeProvider())
    r = describe.run(fake_job(f"{site}/page.html", {"provider": "claude"}))
    assert r["url"] == f"{site}/page.html" and r["platform"] == "other" and r["platform_name"] == "Web"
    assert r["title"].startswith("Captioned clip") and r["transcript"]["source"] == "Web captions"
    assert r["transcript"]["segments"] == [{"start": 0.5, "end": 1.5, "text": "Captions from the page."}]
    assert r["frames_used"] == 6 and len(provider.calls) == 4
    assert re.fullmatch(r"Video descriptions/Captioned clip.* \[[\w-]+\]", r["folder"])
    assert leftover_workdirs() == []


def test_describe_a_link_with_ai_transcription(site, fake_job, speech):
    r = describe.run(fake_job(f"{site}/cuts.mp4", {"provider": "none", "force_ai": True}))
    assert len(speech) == 1 and r["transcript"]["source"] == "AI transcription (stand-in)"
    assert r["frames_used"] == 6 and leftover_workdirs() == []


@pytest.mark.parametrize("force_ai, lead", [
    (False, "This video has no captions, and transcribing it"),
    (True, "Transcribing this video with AI"),
])
def test_a_link_claude_describes_isnt_transcribed_with_a_paid_service(site, fake_job, speech, force_ai, lead):
    settings.save({"transcribe_engine": "openai", "openai_api_key": "made-up-key-for-tests"})
    r = describe.run(fake_job(f"{site}/cuts.mp4", {"provider": "none", "force_ai": force_ai, "from_claude": True}))
    assert speech == [] and r["transcript"] is None and r["frames_used"] == 6
    assert (f"What's said couldn't be transcribed: {lead} would use your OpenAI account, which costs money. "
            f"{PAID_HINT}") in r["notes"]
    assert leftover_workdirs() == []


# --------------------------------------------------------------------------- small helpers

def test_clock_and_srt():
    assert describe.clock(None) == "00:00" and describe.clock(-5) == "00:00"
    assert describe.clock(75.4) == "01:15" and describe.clock(3725) == "1:02:05"
    assert describe.clock(3725.25, millis=True) == "01:02:05,250"
    srt = describe.to_srt([{"start": 0, "end": 0, "action": "", "shot": "", "on_screen_text": ""},
                           {"start": 2.5, "end": 4, "action": "", "shot": "Wide", "on_screen_text": "HI"}])
    assert srt == ("1\n00:00:00,000 --> 00:00:01,000\n(no description)\n\n"
                   "2\n00:00:02,500 --> 00:00:04,000\nWide\n[Text: HI]\n")


def test_clock_rounds_up_into_the_next_second():
    assert describe.clock(1.9996, millis=True) == "00:00:02,000"
    assert describe.clock(59.9996, millis=True) == "00:01:00,000"


def test_attach_speech_unit():
    moments = [{"start": 0.0, "end": 5.0}, {"start": 5.0, "end": 10.0}, {"start": 10.0, "end": 15.0}]
    describe._attach_speech(moments, [{"start": 9.0, "end": 12.0, "text": "c"}, {"start": 0.0, "end": 1.0, "text": "a"},
                                      {"start": 4.0, "end": 4.9, "text": "a2"}, {"start": 20, "end": 21, "text": "d"}])
    assert [m["speech"] for m in moments] == ["a a2", "", "c d"]  # a one-word line stays whole, where most of it is
    describe._attach_speech([], [{"start": 0, "end": 1, "text": "x"}])  # nothing to attach to: no error


def test_attach_speech_splits_a_long_line_by_time():
    moments = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}, {"start": 4.0, "end": 6.0},
               {"start": 6.0, "end": 12.0}, {"start": 12.0, "end": 14.0}]
    words = "today I am going to show you the three mistakes that cost me my first channel".split()
    describe._attach_speech(moments, [{"start": 0.5, "end": 11.5, "text": " ".join(words)}])
    said = [m["speech"] for m in moments]
    # 1.5 s, 2 s, 2 s and 5.5 s of the 11 s line: the words are shared out the same way, in order.
    assert said[0].startswith("today") and said[0].endswith("…") and said[4] == ""
    assert all(s.startswith("…") for s in said[1:4]) and not said[3].endswith("…")
    assert " ".join(s.strip("…") for s in said if s).split() == words
    counts = [len(s.strip("…").split()) for s in said[:4]]
    assert counts == [2, 3, 3, 8]
    lone = [{"start": 0.0, "end": 5.0}, {"start": 5.0, "end": 9.0}]
    describe._attach_speech(lone, [{"start": 4.0, "end": 4.0, "text": "zero length line"}, {"start": 9.5, "end": 10, "text": "after"}])
    assert [m["speech"] for m in lone] == ["zero length line", "after"]  # no time span: where it starts


def test_output_folder_names(isolated_data):
    first = describe._output_dir("My: clip?", "abc/123!")
    second = describe._output_dir("My: clip?", "abc/123!")
    assert first.name == "My_ clip_ [abc123]" and second.name == "My_ clip_ [abc123] (2)"
    assert describe._output_dir("holiday.MP4", None).name == "holiday"
    assert describe._output_dir("", None).name == "Video"
    assert first.parent == settings.download_dir() / "Video descriptions"


def test_titles_with_dots_keep_their_whole_name(isolated_data):
    assert uploads.safe_name("Dr. Who interview") == "Dr. Who interview"
    assert describe._output_dir("Ep. 5 - The finale", None).name == "Ep. 5 - The finale"


# --------------------------------------------------------------------------- uploads

@pytest.mark.parametrize("raw, safe", [
    ("clip one.mp4", "clip one.mp4"),
    ("../../evil/clip.mp4", "clip.mp4"),
    ("C:\\Users\\me\\Videos\\con.mp4", "_con.mp4"),
    ('a<b>:"c|?*.mov', "a_b___c___.mov"),
    ("AUX", "_AUX"),
    ("lpt9.mkv", "_lpt9.mkv"),
    ("..", "video"),
    ("", "video"),
    ("  .hidden.mp4  ", "hidden.mp4"),
    ("tab\there.mp4", "tab_here.mp4"),
    ("x" * 300 + ".webm", "x" * 120 + ".webm"),
    ("weird.ext with space", "weird.ext with space"),
    ("archive.verylongextension", "archive.verylongextension"),
])
def test_safe_name(raw, safe):
    assert uploads.safe_name(raw) == safe


def test_safe_name_reserved_name_with_two_extensions():
    assert uploads.safe_name("nul.tar.gz") != "nul.tar.gz"


def test_upload_save_path_and_remove(media):
    up = save_upload(media["vertical"], "My clip.mp4")
    assert re.fullmatch(r"[0-9a-f]{32}", up["id"]) and up["name"] == "My clip.mp4"
    assert up["size"] == media["vertical"].stat().st_size
    path = uploads.path_for(up["id"])
    assert path.read_bytes() == media["vertical"].read_bytes() and path.parent.parent == uploads.upload_root()
    for bad in ("../" + up["id"], up["id"].upper(), "", None, 5, "0" * 32):
        assert uploads.path_for(bad) is None
    uploads.remove("../../..")  # ignored
    assert uploads.path_for(up["id"]) is not None
    uploads.remove(up["id"])
    assert uploads.path_for(up["id"]) is None


def test_upload_rejects_empty_and_too_big(monkeypatch):
    import io

    with pytest.raises(ValueError, match="empty"):
        uploads.save(io.BytesIO(b""), "e.mp4")
    monkeypatch.setattr(uploads, "MAX_BYTES", 10)
    with pytest.raises(uploads.TooBig):
        uploads.save(io.BytesIO(b"x" * 11), "big.mp4")
    assert list(uploads.upload_root().iterdir()) == []  # nothing left behind


# --------------------------------------------------------------------------- the server

@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def no_run(monkeypatch):
    """Jobs are created but nothing heavy runs."""
    ran = []
    for kind in ("describe", "transcript"):
        monkeypatch.setitem(server.RUNNERS, kind, lambda job: ran.append(job) or {"ok": True})
    return ran


def poll(client, job_id, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs?ids={job_id}").json()["jobs"][0]
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.02)
    raise AssertionError("job didn't finish")


def upload_via_api(client, data: bytes = b"fake video bytes", name: str = "clip.mp4"):
    r = client.post("/api/upload", files={"file": (name, data, "video/mp4")}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_upload_form(client):
    data = os.urandom(3000)
    got = upload_via_api(client, data, "clip one.mp4")
    assert set(got) == {"id", "name", "size"} and got["name"] == "clip one.mp4" and got["size"] == 3000
    assert uploads.path_for(got["id"]).read_bytes() == data
    assert client.post("/api/upload", files={"file": ("x.mp4", b"x", "video/mp4")}).status_code == 403
    assert client.post("/api/upload", files={"file": ("e.mp4", b"", "video/mp4")}, headers=H).status_code == 400
    assert client.post("/api/upload", data={"other": "field"}, files={"nope": ("a.mp4", b"a", "video/mp4")},
                       headers=H).status_code == 400


def test_upload_raw_body_with_name_header(client):
    data = os.urandom(5000)
    r = client.post("/api/upload", content=data,
                    headers={**H, "Content-Type": "application/octet-stream", "X-File-Name": quote("Été ü/2.mov")})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["name"] == "2.mov" and got["size"] == 5000 and uploads.path_for(got["id"]).read_bytes() == data
    r = client.post("/api/upload", content=b"abc",
                    headers={**H, "Content-Type": "application/octet-stream", "X-File-Name": quote("Été à Paris.mp4")})
    assert r.json()["name"] == "Été à Paris.mp4"
    r = client.post("/api/upload", content=b"abc", headers={**H, "Content-Type": "application/octet-stream"})
    assert r.json()["name"] == "video"
    r = client.post("/api/upload", content=b"", headers={**H, "Content-Type": "application/octet-stream"})
    assert r.status_code == 400 and "empty" in r.json()["detail"]
    assert len(list(uploads.upload_root().iterdir())) == 3  # the empty one was cleaned up


@pytest.mark.parametrize("name, safe", [
    ("../../evil/clip.mp4", "clip.mp4"),
    ("C:\\Users\\me\\con.mp4", "_con.mp4"),
    ("aux", "_aux"),
    ("..", "video"),
])
def test_upload_names_are_made_safe(client, name, safe):
    got = upload_via_api(client, b"abc", name)
    assert got["name"] == safe
    assert uploads.path_for(got["id"]).name == safe


def test_upload_too_big(client, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_BYTES", 10)
    r = client.post("/api/upload", content=b"x" * 50, headers={**H, "Content-Type": "application/octet-stream"})
    assert r.status_code == 413  # refused from the Content-Length alone

    def chunks():  # no Content-Length: the size is only known while writing
        for _ in range(5):
            yield b"x" * 8

    r = client.post("/api/upload", content=chunks(), headers={**H, "Content-Type": "application/octet-stream"})
    assert r.status_code == 413
    assert client.post("/api/upload", files={"file": ("b.mp4", b"x" * 50, "video/mp4")}, headers=H).status_code == 413
    assert not uploads.upload_root().exists() or list(uploads.upload_root().iterdir()) == []


def test_delete_upload(client):
    got = upload_via_api(client)
    assert client.delete(f"/api/upload/{got['id']}").status_code == 403
    assert uploads.path_for(got["id"]) is not None
    assert client.delete("/api/upload/not-an-id", headers=H).json() == {"ok": True}
    assert uploads.path_for(got["id"]) is not None
    assert client.delete(f"/api/upload/{got['id']}", headers=H).json() == {"ok": True}
    assert uploads.path_for(got["id"]) is None


def test_describe_job_from_uploads(client, no_run):
    a, b = upload_via_api(client, b"a", "first.mp4"), upload_via_api(client, b"b", "second.mov")
    r = client.post("/api/jobs", headers=H, json={
        "type": "describe", "urls": "https://youtu.be/dQw4w9WgXcQ", "uploads": [a["id"], b["id"]],
        "options": {"provider": "none", "upload_id": "f" * 32}})
    assert r.status_code == 200, r.text
    jobs = r.json()["jobs"]
    assert [j["url"] for j in jobs] == ["https://youtu.be/dQw4w9WgXcQ", "first.mp4", "second.mov"]
    assert all(j["kind"] == "describe" for j in jobs)
    options = [server.jobs.get(j["id"]).options for j in jobs]
    assert options == [{"provider": "none"}, {"provider": "none", "upload_id": a["id"]},
                       {"provider": "none", "upload_id": b["id"]}]  # a link job can't borrow an upload
    for j in jobs:
        assert poll(client, j["id"])["status"] == "done"


def test_upload_jobs_are_checked(client, no_run):
    good = upload_via_api(client)
    for bad_id in ("0" * 32, "../../etc", ""):
        r = client.post("/api/jobs", headers=H, json={"type": "describe", "uploads": [bad_id]})
        assert r.status_code == 400 and "upload it again" in r.json()["detail"]
    for kind in ("download", "analytics"):
        r = client.post("/api/jobs", headers=H, json={"type": kind, "uploads": [good["id"]]})
        assert r.status_code == 400 and "transcripts and descriptions" in r.json()["detail"]
    r = client.post("/api/jobs", headers=H, json={"type": "describe", "urls": "", "uploads": []})
    assert r.status_code == 400 and "choose a file" in r.json()["detail"]
    r = client.post("/api/jobs", headers=H, json={"type": "transcript", "uploads": [good["id"]]})
    assert r.status_code == 200 and r.json()["jobs"][0]["url"] == "clip.mp4"


def test_describe_limit(client, no_run):
    links = [f"https://youtu.be/video{i:06d}" for i in range(11)]
    r = client.post("/api/jobs", headers=H, json={"type": "describe", "urls": links})
    assert r.status_code == 400 and "up to 10" in r.json()["detail"]
    ids = [upload_via_api(client, b"x", f"f{i}.mp4")["id"] for i in range(5)]
    r = client.post("/api/jobs", headers=H, json={"type": "describe", "urls": links[:6], "uploads": ids})
    assert r.status_code == 400
    r = client.post("/api/jobs", headers=H, json={"type": "describe", "urls": links[:5], "uploads": ids})
    assert r.status_code == 200 and len(r.json()["jobs"]) == 10
    r = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": links})  # only Describe is limited
    assert r.status_code == 200 and len(r.json()["jobs"]) == 11


def test_describe_job_runs_through_the_server(client, media, monkeypatch, speech):
    use_provider(monkeypatch, FakeProvider())
    r = client.post("/api/upload", content=media["cuts"].read_bytes(),
                    headers={**H, "Content-Type": "application/octet-stream", "X-File-Name": "server%20clip.mp4"})
    up = r.json()
    job = client.post("/api/jobs", headers=H, json={"type": "describe", "uploads": [up["id"]]}).json()["jobs"][0]
    done = poll(client, job["id"])
    assert done["status"] == "done", done
    result = done["result"]
    assert result["title"] == "server clip" and len(result["moments"]) == 6
    txt = client.get(result["files"]["txt"]["url"])
    assert txt.status_code == 200 and "Described by: Fake AI" in txt.text
    frame = client.get(result["moments"][0]["frames"][0]["url"])
    assert frame.status_code == 200 and frame.content[:2] == b"\xff\xd8"
    assert uploads.path_for(up["id"]) is None


def test_ollama_models_endpoint(client, monkeypatch):
    seen = []
    monkeypatch.setattr(vision, "ollama_models", lambda url: seen.append(url) or ["qwen3-vl:latest", "llava:7b"])
    assert client.get("/api/ollama-models").json() == {"models": ["qwen3-vl:latest", "llava:7b"]}
    client.post("/api/settings", headers=H, json={"ollama_url": "http://192.168.1.20:11434/"})
    client.get("/api/ollama-models")
    assert seen == ["http://127.0.0.1:11434", "http://192.168.1.20:11434"]


def test_status_mentions_the_describe_feature(client):
    s = client.get("/api/status").json()
    assert s["claude_connector"] is True and s["describe_provider"] == "claude"


# --------------------------------------------------------------------------- settings

def test_describe_settings_round_trip(client):
    r = client.post("/api/settings", headers=H, json={
        "describe_provider": "gemini", "anthropic_api_key": "sk-ant-api03-SECRETKEY", "claude_model": "claude-sonnet-5-5",
        "gemini_api_key": "AIzaSySECRETGEMINI", "gemini_model": "gemini-3.8-pro", "openai_vision_model": "gpt-5.4",
        "ollama_url": "http://localhost:11434/", "ollama_model": "llava:13b", "describe_language": "Spanish"})
    assert r.status_code == 200, r.text
    assert "SECRETKEY" not in r.text and "SECRETGEMINI" not in r.text
    got = client.get("/api/settings").json()
    assert got["describe_provider"] == "gemini" and got["claude_model"] == "claude-sonnet-5-5"
    assert got["gemini_model"] == "gemini-3.8-pro" and got["openai_vision_model"] == "gpt-5.4"
    assert got["ollama_url"] == "http://localhost:11434" and got["ollama_model"] == "llava:13b"
    assert got["describe_language"] == "Spanish"
    for key in ("anthropic_api_key", "gemini_api_key"):
        assert got[key] == "" and got[key + "_set"] is True
    assert got["anthropic_api_key_hint"] == "…TKEY" and "SECRET" not in json.dumps(got)
    stored = settings.load()
    assert stored["anthropic_api_key"] == "sk-ant-api03-SECRETKEY" and stored["gemini_api_key"] == "AIzaSySECRETGEMINI"

    client.post("/api/settings", headers=H, json={"gemini_model": "", "ollama_url": "", "describe_language": ""})
    got = client.get("/api/settings").json()
    assert got["gemini_model"] == settings.DEFAULTS["gemini_model"] and got["ollama_url"] == "http://127.0.0.1:11434"
    assert got["describe_language"] == "English"


@pytest.mark.parametrize("update", [
    {"describe_provider": "chatgpt"},
    {"describe_provider": ""},
    {"claude_model": "claude-3-opus"},
    {"gemini_model": "gemini pro"},
    {"openai_vision_model": "gpt 5"},
    {"ollama_model": "llava; rm -rf /"},
    {"ollama_url": "localhost:11434"},
    {"ollama_url": "ftp://127.0.0.1:11434"},
    {"ollama_url": "http://127.0.0.1:11434/?x=<script>"},
    {"anthropic_api_key": "sk-ant has spaces"},
    {"gemini_api_key": "x" * 401},
    {"describe_language": "x" * 41},
    {"claude_model": 5},
])
def test_bad_describe_settings_are_refused(client, update):
    r = client.post("/api/settings", headers=H, json=update)
    assert r.status_code == 400, update
    assert settings.load()["describe_provider"] == "claude"  # nothing was saved


# --------------------------------------------------------------------------- transcripts of uploaded files

def test_transcript_of_an_uploaded_file(media, fake_job, speech):
    up = save_upload(media["cuts"], "Interview.mp4")
    r = transcripts.run(fake_job("Interview.mp4", {"upload_id": up["id"], "translate": True}))
    assert r["platform"] == "upload" and r["platform_name"] == "Your file" and r["url"] is None
    assert r["title"] == "Interview" and r["source"] == "AI transcription (stand-in)" and r["language"] == "en"
    assert r["duration"] == pytest.approx(10.0, abs=0.1)
    assert r["text"].split() == "Hello there. Now the color bars. And now it is red.".split()
    assert speech == [{"path": str(uploads.upload_root() / up["id"] / "Interview.mp4"), "translate": True}]
    assert uploads.path_for(up["id"]) is None


def test_transcript_of_an_audio_file(media, fake_job, speech):
    up = save_upload(media["tone"])
    r = transcripts.run(fake_job("tone.mp3", {"upload_id": up["id"]}))
    assert r["title"] == "tone" and len(r["segments"]) == 3 and speech[0]["translate"] is False


def test_transcript_of_an_upload_without_sound(media, fake_job, speech):
    up = save_upload(media["vertical"])
    with pytest.raises(ToolkitError, match="no sound"):
        transcripts.run(fake_job("vertical.mp4", {"upload_id": up["id"]}))
    assert speech == []


def test_transcript_of_an_upload_without_speech(media, fake_job, monkeypatch):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: {"segments": [], "engine": "stand-in"})
    up = save_upload(media["cuts"])
    with pytest.raises(ToolkitError, match="No speech was found in this file"):
        transcripts.run(fake_job("cuts.mp4", {"upload_id": up["id"]}))


def test_transcript_of_a_missing_or_bad_upload(media, fake_job, speech):
    with pytest.raises(ToolkitError, match="isn't there any more"):
        transcripts.run(fake_job("x.mp4", {"upload_id": "a" * 32}))
    up = save_upload(media["notes"], "notes.mp4")
    with pytest.raises(ToolkitError, match="isn't a video or audio file"):
        transcripts.run(fake_job("notes.mp4", {"upload_id": up["id"]}))
    assert speech == []


def test_transcript_job_from_upload_through_the_server(client, media, speech):
    up = upload_via_api(client, media["cuts"].read_bytes(), "talk.mp4")
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "uploads": [up["id"]]}).json()["jobs"][0]
    done = poll(client, job["id"])
    assert done["status"] == "done", done
    assert done["result"]["platform"] == "upload" and done["result"]["title"] == "talk"
    assert uploads.path_for(up["id"]) is None


# --------------------------------------------------------------------------- frames: unusual files

def test_non_square_pixels_are_shown_at_their_real_shape(media, tmp_path):
    hdv = tmp_path / "hdv.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=1:s=1440x1080:r=5", "-vf", "setsar=4/3", *H264, str(hdv))
    assert (frames.probe(str(hdv))["width"], frames.probe(str(hdv))["height"]) == (1440 * 4 // 3, 1080)
    got, _ = frames.extract(str(hdv), str(tmp_path / "f"), 1.0, "standard")
    info = frames.probe(got[0]["path"])
    assert (info["width"], info["height"]) == (1024, 576)


def test_percent_sign_in_the_folder_name(media, tmp_path):
    got, _ = frames.extract(str(media["cuts"]), str(tmp_path / "Social Toolkit 100% free" / "frames"), 10.0,
                            "standard")
    assert [f["t"] for f in got] == pytest.approx(CUT_TIMES, abs=0.11)
    assert all(os.path.exists(f["path"]) for f in got)


def test_length_is_measured_when_the_file_does_not_say(media, tmp_path):
    webm = tmp_path / "recording.webm"
    # Written through a pipe, as browser recorders do, so the header has no duration.
    data = subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                           "testsrc=d=12:s=160x120:r=10", "-c:v", "libvpx", "-b:v", "200k", "-f", "webm", "-"],
                          capture_output=True, check=True).stdout
    webm.write_bytes(data)
    assert frames.probe(str(webm))["duration"] is None
    assert frames.measure_duration(str(webm)) == pytest.approx(12.0, abs=0.3)


def test_hdr_video_is_tone_mapped(media, tmp_path):
    if not (frames._has_filter("zscale") and frames._has_filter("tonemap")):
        pytest.skip("this ffmpeg has no tone mapping filters")
    hlg = tmp_path / "hlg.mp4"
    try:
        _ffmpeg("-f", "lavfi", "-i", "smptebars=d=1:s=320x240:r=5", "-vf",
                "zscale=tin=bt709:min=bt709:pin=bt709:t=arib-std-b67:p=bt2020:m=bt2020nc:r=tv,format=yuv420p10le",
                "-c:v", "libx265", "-x265-params", "log-level=none", "-color_primaries", "bt2020",
                "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", str(hlg))
    except subprocess.CalledProcessError:
        pytest.skip("this ffmpeg can't make an HLG test file")
    info = frames.probe(str(hlg))
    assert info["hdr"] is True

    def spread(path):
        out = subprocess.run([ffmpeg_path(), "-hide_banner", "-i", path, "-vf", "signalstats,metadata=print",
                              "-f", "null", "-"], capture_output=True, text=True).stderr
        return float(re.search(r"SATAVG=([\d.]+)", out).group(1))

    mapped, _ = frames.extract(str(hlg), str(tmp_path / "mapped"), 1.0, "standard", hdr=True)
    flat, _ = frames.extract(str(hlg), str(tmp_path / "flat"), 1.0, "standard", hdr=False)
    assert spread(mapped[0]["path"]) > spread(flat[0]["path"]) * 1.2


# --------------------------------------------------------------------------- AI failures don't throw away paid work

def test_a_failing_summary_keeps_the_moments(media, fake_job, monkeypatch, speech):
    class SummaryFails(FakeProvider):
        def generate(self, system, parts, schema, max_tokens, job=None):
            if "overview" in schema["properties"]:
                raise ToolkitError("Claude says you've hit your rate limit.")
            return super().generate(system, parts, schema, max_tokens, job)

    use_provider(monkeypatch, SummaryFails())
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert r["summary"] is None and len(r["moments"]) == 6 and r["files"]["txt"]
    assert any("summary couldn't be written" in n and "rate limit" in n for n in r["notes"])


def test_a_failing_part_is_skipped_and_two_in_a_row_stop_the_run(media, fake_job, monkeypatch, speech):
    def busy_after_first(numbers, job):
        if numbers[0] > 2:
            raise ToolkitError("Claude is busy right now.")

    provider = use_provider(monkeypatch, FakeProvider(busy_after_first, batch_frames=1))
    r, _, _ = describe_upload(fake_job, media["cuts"])
    assert provider.calls == [[1], [2], [3], [4], "summary"]  # parts 5 and 6 are not sent
    assert [m["missing"] for m in r["moments"]] == [False, False, True, True, True, True]
    assert any("failed twice in a row" in n for n in r["notes"]) and r["files"]["json"]


def test_a_failing_first_part_shows_the_error(media, fake_job, monkeypatch, speech):
    def no_credit(numbers, job):
        raise ToolkitError("Your Claude account is out of credit.")

    use_provider(monkeypatch, FakeProvider(no_credit))
    with pytest.raises(ToolkitError, match="out of credit"):
        describe_upload(fake_job, media["cuts"])


def test_claude_without_any_key_fails_before_downloading(fake_job, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(describe, "_download", lambda *a, **k: pytest.fail("nothing should be downloaded"))
    with pytest.raises(ToolkitError, match="No Claude API key"):
        describe.run(fake_job("https://example.com/video", {"provider": "claude"}))


def test_live_streams_are_refused():
    with pytest.raises(ToolkitError, match="live stream"):
        transcripts.refuse_live({"is_live": True}, "described")
    transcripts.refuse_live({"live_status": "was_live"}, "described")


def test_odd_answers_are_tidied():
    raw = [{"first_frame": 1, "shot": "Wide shot", "people": ["Person A: man", "Person B: woman"],
            "objects": {"phone": "black", "mug": None}, "on_screen_text": ["SALE", "50% OFF"], "action": None},
           {"first_frame": 2, "shot": "n/a", "editing": 12}]
    got = describe._clean_moments(raw, 5, 2)  # a model that counts each part's frames from 1
    assert [m["first_frame"] for m in got] == [5, 6]
    assert got[0]["people"] == "Person A: man; Person B: woman" and got[0]["objects"] == "phone: black"
    assert got[0]["on_screen_text"] == "SALE; 50% OFF" and got[0]["action"] == ""
    assert got[1]["shot"] == "" and got[1]["editing"] == "12"
    s = describe._clean_summary({"overview": ["One.", "Two."], "people": ["Person A: host"],
                                 "key_moments": [{"time": "0:05", "what": "a"}, {"time": "01:12", "what": "b"},
                                                 {"time": "1:02:03", "what": "c"}, {"time": "soon", "what": "d"}]})
    assert s["overview"] == "One.; Two." and s["people"] == [{"label": "Person A", "description": "host"}]
    assert [k["time"] for k in s["key_moments"]] == [5.0, 72.0, 3723.0]
