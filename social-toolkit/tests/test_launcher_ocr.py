"""Reading on-screen text with OCR (a stand-in engine, and the real one where it's installed), Describe's use of
it, and the launcher: the OCR part, yt-dlp nightly updates, one copy at a time, QuickEdit, and the job log."""

from __future__ import annotations

import ctypes
import errno
import itertools
import json
import re
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

import run
from toolkit import applog, describe, frames, ocr, python_rule, settings, uploads, vision
from toolkit.jobs import JobCancelled, JobManager
from toolkit.ytdlp_utils import ffmpeg_path

np = pytest.importorskip("numpy")
ROOT = Path(run.__file__).resolve().parent


# --------------------------------------------------------------------------- a stand-in OCR engine

def box(x: float, y: float, w: float = 100, h: float = 20) -> list[list[float]]:
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


class Result:
    def __init__(self, found):  # [(box, text, score)]
        self.boxes = np.array([b for b, _, _ in found], dtype=float) if found else None
        self.txts = tuple(t for _, t, _ in found) if found else None
        self.scores = tuple(s for _, _, s in found) if found else None


class FakeEngine:
    """Answers each picture it's given from `pages` (picture -> found lines), or the next of `sequence`."""

    def __init__(self, pages=None, sequence=None, error=None):
        self.pages, self.sequence, self.error = pages or {}, list(sequence or []), error
        self.seen: list = []

    def __call__(self, img):
        self.seen.append(img)
        if self.error:
            raise self.error
        if img in self.pages:
            return Result(self.pages[img])
        return Result(self.sequence[(len(self.seen) - 1) % len(self.sequence)] if self.sequence else [])


@pytest.fixture
def engine(monkeypatch):
    """OCR with a stand-in engine. Pictures are their file paths; each one looks different from the others unless
    the test says otherwise in looks[path]."""
    fake = FakeEngine()
    looks: dict = {}
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "_get_engine", lambda: fake)
    monkeypatch.setattr(ocr, "_load", lambda path: path)

    def thumb(img):
        if img not in looks:
            looks[img] = np.full((4, 4), 60 * len(looks), dtype=np.int16)
        return looks[img]

    monkeypatch.setattr(ocr, "_thumb", thumb)
    fake.looks = looks
    return fake


def lines(*texts: str, score: float = 0.99) -> list:
    return [(box(10, 40 * i), t, score) for i, t in enumerate(texts)]


def frame(t: float, path: str | None = None, cut: bool = False) -> dict:
    return {"t": t, "path": path or f"f{t}", **({"cut": True} if cut else {})}


# --------------------------------------------------------------------------- one picture

def test_lines_come_in_reading_order_and_doubtful_ones_are_dropped(engine):
    engine.pages["p"] = [
        (box(300, 100.0), "right", 0.95),
        (box(20, 500), "Source: Federal Reserve, Dec 2026", 0.97),
        (box(10, 104.0), "left", 0.95),  # the same row as "right", a little lower: still read first
        (box(10, 20), "BREAKING: Fed cuts rates", 0.99),
        (box(10, 300), "Ηλλάδα garbage", 0.52),  # another script read as low-score guesses
        (box(10, 320), "x", 0.99),  # one letter
        (box(10, 340), "--", 0.99),  # no letter or digit
        (box(10, 360), "  He paid   $1,250,000 for it ", 0.8),
    ]
    assert ocr.read_image("p") == ["BREAKING: Fed cuts rates", "left", "right", "He paid $1,250,000 for it",
                                   "Source: Federal Reserve, Dec 2026"]


def test_a_picture_without_text_has_no_lines(engine):
    assert ocr.read_image("empty") == []


def test_too_many_lines_are_capped(engine):
    engine.pages["page"] = [(box(10, 30 * i), f"line {i}", 0.9) for i in range(ocr.MAX_LINES + 10)]
    assert len(ocr.read_image("page")) == ocr.MAX_LINES


# --------------------------------------------------------------------------- frames of a video

def test_each_frame_gets_its_lines_and_the_progress_moves(engine, fake_job):
    engine.pages.update({"a": lines("SALE"), "b": lines("SALE", "50% OFF"), "c": []})
    clip = [frame(0, "a"), frame(2, "b"), frame(4, "c")]
    job = fake_job()
    assert ocr.read_frames(clip, job, (0.48, 0.5)) == 3
    assert [f["ocr"] for f in clip] == [["SALE"], ["SALE", "50% OFF"], []]
    assert job.progress == 0.5 and any(s.startswith("Reading the text on screen") for s in job.stages)


def test_a_frame_that_looks_the_same_is_not_read_again(engine):
    engine.pages.update({"a": lines("Did you know"), "c": lines("the average CEO")})
    engine.looks.update({"a": np.zeros((4, 4), np.int16), "b": np.full((4, 4), ocr.SAME_LEVELS - 1, np.int16),
                         "c": np.full((4, 4), 40, np.int16)})
    clip = [frame(0, "a"), frame(2, "b"), frame(4, "c")]
    assert ocr.read_frames(clip) == 2 and engine.seen == ["a", "c"]
    assert clip[1]["ocr"] == ["Did you know"] and clip[2]["ocr"] == ["the average CEO"]


def test_small_changes_add_up_against_the_frame_really_read(engine):
    # a slow fade: each frame differs little from the one before, but the third is far from the first one read
    step = ocr.SAME_LEVELS - 1
    engine.looks.update({p: np.full((4, 4), step * i, np.int16) for i, p in enumerate("abc")})
    engine.pages.update({"a": [], "c": lines("FADED IN")})
    clip = [frame(0, "a"), frame(1, "b"), frame(2, "c")]
    ocr.read_frames(clip)
    assert engine.seen == ["a", "c"] and clip[2]["ocr"] == ["FADED IN"]


def test_every_second_frame_frames_in_between_get_the_lines_around_them(engine):
    engine.pages.update({"0": lines("TITLE", "Save"), "1": lines("TITLE", "on"), "1.5": lines("TITLE", "every"),
                         "2.5": lines("TITLE", "bye")})
    clip = [frame(0, "0"), frame(0.5, "0.5"), frame(1.0, "1"), frame(1.5, "1.5", cut=True), frame(2.0, "2"),
            frame(2.5, "2.5")]
    assert ocr.read_frames(clip, every=2) == 4
    assert engine.seen == ["0", "1", "1.5", "2.5"]  # 0.5 and 2.0 passed over; the cut and the last frame read
    assert clip[1]["ocr"] == ["TITLE"] and clip[4]["ocr"] == ["TITLE"]


@pytest.mark.parametrize("minutes", [2, 5, 10, 30])
def test_maximum_detail_reads_at_most_about_300_frames_whatever_the_length(engine, minutes):
    # Frames far apart (a long video at Maximum detail) are passed over too, or a 30-minute video reads all 600
    plan = frames.plan(minutes * 60, "max")
    count = min(plan["max_frames"], int(minutes * 60 / plan["interval"]))
    clip = [frame(i * plan["interval"], str(i)) for i in range(count)]
    read = ocr.read_frames(clip, every=2)
    assert read == count // 2 + 1 and read <= 301  # every 2nd frame and the last


def test_a_frame_after_a_damaged_one_is_read_even_when_it_would_be_passed_over(engine, monkeypatch):
    monkeypatch.setattr(ocr, "_load", lambda path: (_ for _ in ()).throw(ValueError("bad")) if path == "b" else path)
    clip = [frame(0, "a"), frame(1, "x"), frame(2, "b"), frame(3, "c"), frame(4, "d"), frame(5, "e")]
    ocr.read_frames(clip, every=2)
    assert engine.seen == ["a", "c", "e"]


def test_a_damaged_frame_gets_the_lines_around_it(engine, monkeypatch):
    def load(path):
        if path == "bad":
            raise ValueError("cannot read the picture")
        return path

    monkeypatch.setattr(ocr, "_load", load)
    engine.pages.update({"a": lines("@moneyfacts", "first"), "c": lines("@moneyfacts", "third")})
    clip = [frame(0, "a"), frame(2, "bad"), frame(4, "c")]
    ocr.read_frames(clip)
    assert clip[1]["ocr"] == ["@moneyfacts"]


def test_cancel_stops_the_reading(engine, fake_job):
    job = fake_job()
    job.cancel()
    with pytest.raises(JobCancelled):
        ocr.read_frames([frame(0, "a")], job)
    assert engine.seen == []


# --------------------------------------------------------------------------- the on-screen text timeline

def test_text_track_joins_a_line_across_frames_and_ends_it_where_it_goes():
    clip = [{"t": 0.0, "ocr": ["BREAKING: Fed cuts rates", "@moneyfacts"]},
            {"t": 2.0, "ocr": ["BREAKING: Fed cuts rates", "He paid $1,250,000 for it", "@moneyfacts"]},
            {"t": 4.0, "ocr": ["He paid $1,250,000 for it", "@moneyfacts"]},
            {"t": 6.0, "ocr": ["@moneyfacts"]},
            {"t": 8.0, "ocr": ["@moneyfacts"]}]
    assert ocr.text_track(clip, 10.0) == [
        {"start": 0.0, "end": 4.0, "text": "BREAKING: Fed cuts rates"},
        {"start": 0.0, "end": 10.0, "text": "@moneyfacts"},
        {"start": 2.0, "end": 6.0, "text": "He paid $1,250,000 for it"},
    ]


def test_text_track_bridges_one_missed_frame_but_not_two():
    clip = [{"t": float(t), "ocr": ocr_lines} for t, ocr_lines in enumerate(
        [["SALE"], [], ["SALE"], [], [], ["SALE"]])]
    assert ocr.text_track(clip, 6.0) == [{"start": 0.0, "end": 3.0, "text": "SALE"},
                                         {"start": 5.0, "end": 6.0, "text": "SALE"}]


def test_text_track_keeps_the_reading_seen_most_often():
    clip = [{"t": 0.0, "ocr": ["5 GROCERYHACKS"]}, {"t": 1.0, "ocr": ["5 GROCERY HACKS"]},
            {"t": 2.0, "ocr": ["5 GROCERY'HACKS"]}, {"t": 3.0, "ocr": ["5 GROCERY HACKS"]}]
    assert ocr.text_track(clip, 4.0) == [{"start": 0.0, "end": 4.0, "text": "5 GROCERY HACKS"}]


def test_text_track_skips_frames_that_were_not_read_and_runs_to_the_last_frame():
    clip = [{"t": 0.0, "ocr": ["Hi"]}, {"t": 1.0}, {"t": 2.0, "ocr": ["Hi"]}]
    assert ocr.text_track(clip) == [{"start": 0.0, "end": 2.0, "text": "Hi"}]
    assert ocr.text_track([{"t": 0.0}]) == []


def test_the_real_text_reader_reads_a_drawn_frame(tmp_path):
    """Only where the on-screen text reader is installed (the Start file's optional part)."""
    pytest.importorskip("rapidocr")
    cv2 = pytest.importorskip("cv2")
    img = np.full((640, 360, 3), 255, np.uint8)
    cv2.putText(img, "SALE 50% OFF", (20, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
    cv2.putText(img, "@shop_daily", (20, 560), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    path = tmp_path / "frame é.jpg"  # an accent in the path: cv2.imread can't open those on Windows
    path.write_bytes(cv2.imencode(".jpg", img)[1].tobytes())
    clip = [{"t": 0.0, "path": str(path)}]
    assert ocr.read_frames(clip) == 1
    assert clip[0]["ocr"] == ["SALE 50% OFF", "@shop_daily"]


# --------------------------------------------------------------------------- Describe with OCR

class RecordingAI(vision.Provider):
    name = "fake"

    def __init__(self, batch_frames: int = 3):
        super().__init__("fake-model")
        self.batch_frames = batch_frames
        self.requests: list[list] = []
        self.systems: list[str] = []

    @property
    def label(self):
        return "Recording AI"

    def generate(self, system, parts, schema, max_tokens, job=None):
        if "overview" in schema["properties"]:
            return {"overview": "o", "hook": "h", "people": [], "settings": "s", "visual_style": "v",
                    "key_moments": [], "b_roll": [], "items": [], "sound": ""}, {}
        self.requests.append(parts)
        self.systems.append(system)
        numbers = [int(v.split()[1]) for k, v in parts if k == "text" and v.startswith("Frame ")]
        return {"moments": [{"first_frame": n, **{k: f"{k} {n}" for k, _ in describe.FIELDS}} for n in numbers],
                "people": [], "summary": "s", "continues_previous_moment": False}, {}


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    out = tmp_path_factory.mktemp("ocr-media") / "two shots.mp4"
    subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=d=3:s=160x120:r=10", "-f", "lavfi", "-i",
                    "smptebars=d=3:s=160x120:r=10", "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                    "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out)],
                   check=True)
    return out


@pytest.fixture
def keep_all_frames(monkeypatch):
    monkeypatch.setattr(frames, "SAME_LEVELS", 0)


def _describe(fake_job, monkeypatch, path, ai, **options):
    monkeypatch.setattr(vision, "get_provider", lambda name=None: ai)
    with open(path, "rb") as fh:
        up = uploads.save(fh, path.name)
    return describe.run(fake_job(up["name"], {"upload_id": up["id"], **options}))


def test_ocr_lines_go_to_the_ai_next_to_each_frame(clip, engine, fake_job, monkeypatch, keep_all_frames):
    # the clip gives frames at 0, 2, 3.1 (a cut) and 5.1 s; parts of the video: frames 1-2 and 3-4
    sale = lines("SALE", "50% OFF")
    engine.sequence = [sale, sale, sale, lines("@shop_daily")]
    ai = RecordingAI(batch_frames=3)
    r = _describe(fake_job, monkeypatch, clip, ai, provider="claude")
    assert "text an OCR program" in ai.systems[0] and "write what you see" in ai.systems[0]
    assert len(ai.requests) == 2
    texts = [v for parts in ai.requests for k, v in parts if k == "text"]

    def after(label: str) -> str | None:
        i = next(i for i, v in enumerate(texts) if v.startswith(label))
        return texts[i + 1] if i + 1 < len(texts) else None

    assert after("Frame 1 at") == 'Text read by OCR in this frame: "SALE" | "50% OFF"'
    assert after("Frame 2 at") == "Text read by OCR in this frame: the same as in the frame before."
    # a new part starts with the whole text again, never "the same as before"
    assert after("Frame 3 at") == 'Text read by OCR in this frame: "SALE" | "50% OFF"'
    assert after("Frame 4 at") == 'Text read by OCR in this frame: "@shop_daily"'
    cut = r["moments"][3]["start"]
    assert r["on_screen_text"] == [{"start": 0.0, "end": cut, "text": "SALE"},
                                   {"start": 0.0, "end": cut, "text": "50% OFF"},
                                   {"start": cut, "end": r["duration"], "text": "@shop_daily"}]
    assert r["moments"][0]["on_screen_text"] == "on_screen_text 1"  # the AI writes the field; OCR only helps
    assert r["moments"][0]["frames"][0]["ocr"] == ["SALE", "50% OFF"]


def test_no_ai_mode_gets_the_on_screen_text_from_ocr(clip, engine, fake_job, monkeypatch, keep_all_frames):
    engine.sequence = [lines("SALE", "50% OFF"), lines("SALE", "50% OFF"), lines("@shop_daily"), []]
    r = _describe(fake_job, monkeypatch, clip, None, provider="none")
    moments = r["moments"]
    assert moments[0]["on_screen_text"] == "SALE | 50% OFF" and moments[2]["on_screen_text"] == "@shop_daily"
    assert all(m["frames"][0]["ocr"] == [x for x in m["on_screen_text"].split(" | ") if x] for m in moments)
    track = r["on_screen_text"]
    assert track[0] == {"start": 0.0, "end": moments[2]["start"], "text": "SALE"}
    assert {"start": moments[2]["start"], "end": moments[3]["start"], "text": "@shop_daily"} in track
    assert not any("text reader" in n for n in r["notes"])
    folder = settings.download_dir()
    txt = (folder / r["files"]["txt"]["path"]).read_text(encoding="utf-8")
    assert "ON-SCREEN TEXT (READ BY OCR)\n- 00:00–00:" in txt and " 50% OFF\n" in txt
    md = (folder / r["files"]["md"]["path"]).read_text(encoding="utf-8")
    assert "## On-screen text (read by OCR)" in md and "@shop\\_daily" in md
    saved = json.loads((folder / r["files"]["json"]["path"]).read_text(encoding="utf-8"))
    assert saved["on_screen_text"] == track and saved["moments"][0]["frames"][0]["ocr"] == ["SALE", "50% OFF"]
    csv = (folder / r["files"]["csv"]["path"]).read_text(encoding="utf-8-sig")
    assert "SALE | 50% OFF" in csv


def test_a_failing_text_reader_is_a_note_and_the_ai_reads_alone(clip, engine, fake_job, monkeypatch):
    engine.error = RuntimeError("onnxruntime could not load the model")
    ai = RecordingAI()
    r = _describe(fake_job, monkeypatch, clip, ai, provider="claude")
    assert any(n.startswith("The on-screen text reader failed (onnxruntime could not load the model), so the AI "
                            "read the on-screen text by itself.") for n in r["notes"])
    assert r["on_screen_text"] is None
    assert not any("ocr" in f for m in r["moments"] for f in m["frames"])
    assert not any(v.startswith("Text read by OCR") for parts in ai.requests for k, v in parts if k == "text")


def test_no_ai_mode_without_the_text_reader_says_how_to_get_it(clip, fake_job, monkeypatch):
    r = _describe(fake_job, monkeypatch, clip, None, provider="none")
    assert r["on_screen_text"] is None and all(m["on_screen_text"] == "" for m in r["moments"])
    assert any("text reader isn't installed" in n and "Start file again" in n and "Start window says why" in n
               for n in r["notes"])
    assert "ON-SCREEN TEXT" not in describe.to_text(r)


def test_cancel_while_reading_text_cancels_the_job(clip, engine, fake_job, monkeypatch):
    job_box = {}

    def cancel_on_read(img):
        job_box["job"].cancel()
        return Result([])

    monkeypatch.setattr(ocr, "_get_engine", lambda: cancel_on_read)
    monkeypatch.setattr(vision, "get_provider", lambda name=None: None)
    with open(clip, "rb") as fh:
        up = uploads.save(fh, clip.name)
    job = job_box["job"] = fake_job(up["name"], {"upload_id": up["id"], "provider": "none"})
    with pytest.raises(JobCancelled):
        describe.run(job)


@pytest.mark.parametrize("detail, every", [("standard", 1), ("high", 1), ("max", 2)])
def test_maximum_detail_reads_every_second_frame(clip, fake_job, monkeypatch, detail, every):
    asked = {}

    def read_frames(frame_list, job, progress, every=1):
        asked.update(progress=progress, every=every)
        return 0

    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_frames", read_frames)
    _describe(fake_job, monkeypatch, clip, None, provider="none", detail=detail)
    assert asked == {"progress": (0.47, 0.5), "every": every}  # OCR got a fairer share of the bar


def test_the_text_part_of_to_text_uses_tenths_and_escapes_markdown():
    r = {"title": "T", "duration": 12, "described_by": "No AI", "transcript": None, "moments": [],
         "on_screen_text": [{"start": 3.0, "end": 12.5, "text": "*50%* OFF_today"}]}
    assert "ON-SCREEN TEXT (READ BY OCR)\n- 00:03–00:12.5 *50%* OFF_today\n" in describe.to_text(r)
    assert "## On-screen text (read by OCR)\n- 00:03–00:12.5 \\*50%\\* OFF\\_today\n" in describe.to_text(r, True)


# --------------------------------------------------------------------------- the launcher: the OCR part

@pytest.fixture
def launcher(tmp_path, monkeypatch):
    data = tmp_path / "data"
    for name, value in (("DATA", data), ("STATE_FILE", data / "install-state.json"),
                        ("LOCK_FILE", data / "app.lock"), ("RUNNING_FILE", data / "running.json"),
                        ("UPDATE_NOW_FILE", data / "update-engine-now"), ("STABLE_FILE", data / "stable-engine")):
        monkeypatch.setattr(run, name, value)
    monkeypatch.setattr(run.sys, "argv", ["run.py"])
    calls: list[list[str]] = []
    results: list[bool] = []

    def pip(args, quiet=False, timeout=None):
        calls.append(list(args))
        return results.pop(0) if results else True

    monkeypatch.setattr(run, "pip_install", pip)
    monkeypatch.setattr(run, "installed", lambda module: True)
    monkeypatch.setattr(run, "package_version", lambda name: "2026.12.6")
    monkeypatch.setattr(run, "engine_starts", lambda: True)
    return types.SimpleNamespace(data=data, calls=calls, results=results)


def test_the_text_reader_is_its_own_optional_part_after_the_transcriber():
    names = [p[0] for p in run.OPTIONAL_PARTS]
    assert names.index("ocr") == names.index("ai") + 1
    name, args, module, label, fallback = run.OPTIONAL_PARTS[names.index("ocr")]
    assert args == ["rapidocr>=3.10.1", "onnxruntime"] and module == "rapidocr"
    assert "on-screen text reader" in label and "AI only" in fallback


def test_a_failed_text_reader_install_does_not_stop_the_app(launcher, monkeypatch, capsys):
    run.save_state({**run.this_python(), "core": run.file_hash(ROOT / "requirements.txt"), "deno_ok": True,
                    "ai_ok": True, "claude_ok": True, "last_update": time.time()})
    monkeypatch.setattr(run, "installed", lambda module: module != "rapidocr")
    launcher.results.append(False)
    assert run.ensure_installed() is True
    assert launcher.calls == [["rapidocr>=3.10.1", "onnxruntime"]]
    out = capsys.readouterr().out
    assert "(Skipped: the on-screen text reader (about 190 MB) couldn't be installed. On-screen text will be read " \
           "by the AI only.)" in out
    assert run.load_state()["ocr_tries"] == 1 and run.load_state()["ai_ok"] is True


# --------------------------------------------------------------------------- the launcher: engine updates

def _engine_calls(calls):
    return [c for c in calls if any(a.startswith("yt-dlp") for a in c)]


def test_the_engine_comes_from_the_nightly_builds_with_deno_kept_in_step(launcher):
    run.save_state({"deno_ok": True, "last_update": 0})
    run.update_engine()
    assert launcher.calls == [["--upgrade", "--timeout", "10", "--retries", "1",
                               "yt-dlp[default,curl-cffi,deno]>=0.0.dev0", "youtube-transcript-api<2"]]
    assert time.time() - run.load_state()["last_update"] < 60


def test_without_deno_the_deno_extra_is_left_out(launcher, monkeypatch):
    run.save_state({"deno_ok": False, "last_update": 0})
    run.update_engine()
    assert launcher.calls[0][5] == "yt-dlp[default,curl-cffi]>=0.0.dev0"
    monkeypatch.setattr(run, "installed", lambda module: module != "deno")
    run.save_state({"deno_ok": True, "last_update": 0})
    launcher.calls.clear()
    run.update_engine()
    assert launcher.calls[0][5] == "yt-dlp[default,curl-cffi]>=0.0.dev0"


def test_a_failed_deno_download_does_not_hold_back_the_engine(launcher):
    run.save_state({"deno_ok": True, "last_update": 0})
    launcher.results.extend([False, True])
    run.update_engine()
    assert [c[5] for c in launcher.calls] == ["yt-dlp[default,curl-cffi,deno]>=0.0.dev0",
                                              "yt-dlp[default,curl-cffi]>=0.0.dev0"]
    assert time.time() - run.load_state()["last_update"] < 60


def test_a_failed_update_is_tried_again_next_start(launcher):
    run.save_state({"deno_ok": False, "last_update": 0})
    launcher.results.append(False)
    run.update_engine()
    assert run.load_state()["last_update"] == 0


@pytest.mark.parametrize("how", ["file", "flag"])
def test_users_can_stay_on_stable_releases(launcher, monkeypatch, how):
    run.save_state({"deno_ok": False, "last_update": 0})
    if how == "file":
        launcher.data.mkdir(exist_ok=True)
        run.STABLE_FILE.touch()
    else:
        monkeypatch.setattr(run.sys, "argv", ["run.py", "--stable-engine"])
    run.update_engine()
    assert launcher.calls[0][5] == "yt-dlp[default,curl-cffi]"


def test_an_engine_that_does_not_start_is_swapped_back(launcher, monkeypatch, capsys):
    run.save_state({"deno_ok": False, "last_update": 0})
    monkeypatch.setattr(run, "engine_starts", lambda: False)
    monkeypatch.setattr(run, "package_version", lambda name: "2026.12.7.232651.dev0")
    run.update_engine()
    assert launcher.calls[1] == ["--timeout", "10", "--retries", "1", "yt-dlp==2026.12.7.232651.dev0"]
    assert "put back" in capsys.readouterr().out
    assert time.time() - run.load_state()["last_update"] < 60  # not again on every start today


def test_no_update_within_a_day_unless_the_app_asked_for_one(launcher):
    run.save_state({"deno_ok": False, "last_update": time.time()})
    run.update_engine()
    assert launcher.calls == []
    run.UPDATE_NOW_FILE.touch()  # left by the app after "this site changed"
    run.update_engine()
    assert len(_engine_calls(launcher.calls)) == 1 and not run.UPDATE_NOW_FILE.exists()


def test_the_engine_check_runs_a_fresh_python(monkeypatch):
    seen = {}

    def call(cmd, **kwargs):
        seen["cmd"], seen["timeout"] = cmd, kwargs.get("timeout")
        return 1

    monkeypatch.setattr(run.subprocess, "call", call)
    assert run.engine_starts() is False
    assert seen == {"cmd": [sys.executable, "-c", "import yt_dlp"], "timeout": 60}
    monkeypatch.setattr(run.subprocess, "call", lambda *a, **k: (_ for _ in ()).throw(
        subprocess.TimeoutExpired("python", 60)))
    assert run.engine_starts() is False


def test_the_real_engine_check_passes_here():
    assert run.engine_starts() is True
    assert run.package_version("yt-dlp") and run.package_version("no-such-package-xyz") is None


# --------------------------------------------------------------------------- the launcher: one copy at a time

@pytest.fixture
def unlock():
    yield
    if run._lock_handle is not None:
        run._lock_handle.close()
        run._lock_handle = None


def test_only_one_copy_holds_the_lock(launcher, unlock):
    assert run.take_lock() is True
    assert run.take_lock() is False  # a second open of the lock file can't get it
    run._lock_handle.close()
    run._lock_handle = None
    assert run.take_lock() is True  # let go as soon as its holder is gone


def test_a_copy_in_another_process_holds_the_lock(launcher, unlock, tmp_path):
    code = ("import sys, pathlib; sys.path.insert(0, sys.argv[1]); import run; "
            "run.DATA = pathlib.Path(sys.argv[2]); run.LOCK_FILE = run.DATA / 'app.lock'; "
            "print(run.take_lock(), flush=True); sys.stdin.readline()")
    other = subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(launcher.data)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline().strip() == "True"
        assert run.take_lock() is False
    finally:
        other.communicate("\n", timeout=30)
    assert run.take_lock() is True  # the other one ended: the system let go of its lock


@pytest.mark.skipif(sys.platform == "win32", reason="the POSIX lock")
def test_a_drive_that_cannot_lock_does_not_stop_the_app(launcher, unlock, monkeypatch):
    import fcntl

    def no_locks(fd, flags):
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", no_locks)
    assert run.take_lock() is True


def test_a_second_start_opens_the_copy_already_running(launcher, monkeypatch, capsys):
    launcher.data.mkdir()
    run.RUNNING_FILE.write_text(json.dumps({"port": 8767, "pid": 1, "browser": True}))
    asked, opened = [], []
    monkeypatch.setattr(run, "_local_get", lambda url, timeout=1.5: asked.append(url) or {"app": "Social Toolkit"})
    monkeypatch.setattr(run.webbrowser, "open", opened.append)
    assert run.wait_for_other(no_browser=False) == 0
    assert asked == ["http://127.0.0.1:8767/api/status"] and opened == ["http://127.0.0.1:8767"]
    assert "already running at http://127.0.0.1:8767" in capsys.readouterr().out


@pytest.mark.parametrize("other_opens_browser, expect_open", [(True, False), (False, True)])
def test_a_second_start_waits_while_the_first_installs(launcher, monkeypatch, capsys, other_opens_browser,
                                                        expect_open):
    launcher.data.mkdir()
    sleeps, opened, asked = [], [], []

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:  # the first copy finished installing: it notes its port, then its server answers
            run.RUNNING_FILE.write_text(json.dumps({"port": 8766, "pid": 1, "browser": other_opens_browser}))

    def local_get(url, timeout=1.5):
        asked.append(url)
        return {"app": "Social Toolkit"} if ":8766/" in url else None

    monkeypatch.setattr(run, "_local_get", local_get)
    monkeypatch.setattr(run.time, "sleep", sleep)
    monkeypatch.setattr(run.webbrowser, "open", opened.append)
    assert run.wait_for_other(no_browser=False) == 0
    out = capsys.readouterr().out
    assert out.count("already starting in another window") == 1 and "you can close this window" in out
    assert "It's ready at http://127.0.0.1:8766" in out and sleeps == [2, 2]
    assert asked[0] == "http://127.0.0.1:8765/api/status"  # nothing noted yet: the usual port
    assert opened == (["http://127.0.0.1:8766"] if expect_open else [])


def test_a_second_start_gives_up_waiting_after_ten_minutes(launcher, monkeypatch):
    clock = itertools.count(0, 100)
    monkeypatch.setattr(run.time, "time", lambda: next(clock))
    monkeypatch.setattr(run.time, "sleep", lambda s: None)
    monkeypatch.setattr(run, "_local_get", lambda url, timeout=1.5: None)
    assert run.wait_for_other(no_browser=True) == 0


def test_main_waits_for_the_other_copy_instead_of_installing(launcher, monkeypatch):
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(run, "take_lock", lambda: False)
    monkeypatch.setattr(run, "wait_for_other", lambda no_browser: 7)
    monkeypatch.setattr(run, "ensure_installed", lambda: pytest.fail("a second copy must not install"))
    assert run.main() == 7


def test_main_with_the_lock_starts_without_checking_the_first_port(launcher, monkeypatch, unlock):
    import uvicorn

    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(run.sys, "argv", ["run.py", "--skip-install", "--no-browser"])
    monkeypatch.setattr(run, "_local_get", lambda *a, **k: pytest.fail("no 'already running' check"))
    monkeypatch.setattr(run, "port_free", lambda port: port == 8766)
    monkeypatch.setitem(sys.modules, "toolkit.server", types.SimpleNamespace(app="the app"))
    started = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, log_level: started.update(app=app, port=port))
    assert run.main() == 0
    assert started == {"app": "the app", "port": 8766}
    info = json.loads(run.RUNNING_FILE.read_text())
    assert info["port"] == 8766 and info["browser"] is False and info["pid"] > 0


# --------------------------------------------------------------------------- the launcher: QuickEdit

class _Fn:
    """A stand-in for a Windows function reached through ctypes."""

    def __init__(self, body):
        self.body, self.restype = body, None

    def __call__(self, *args):
        return self.body(*args)


def test_quick_edit_is_turned_off_in_the_windows_console(monkeypatch):
    set_to = []

    def get_mode(handle, mode_ref):
        mode_ref._obj.value = 0x01F7  # QuickEdit (0x40) on, as in the old console
        return 1

    kernel32 = types.SimpleNamespace(GetStdHandle=_Fn(lambda which: 42 if which == -10 else None),
                                     GetConsoleMode=_Fn(get_mode),
                                     SetConsoleMode=_Fn(lambda handle, mode: set_to.append((handle, mode)) or 1))
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(kernel32=kernel32), raising=False)
    with monkeypatch.context() as m:
        m.setattr(run.os, "name", "nt")
        run.quick_edit_off()
    assert set_to == [(42, (0x01F7 & ~0x40) | 0x80)]


def test_quick_edit_change_never_stops_the_start(monkeypatch):
    monkeypatch.setattr(ctypes, "windll", None, raising=False)  # no console to talk to
    with monkeypatch.context() as m:
        m.setattr(run.os, "name", "nt")
        run.quick_edit_off()  # no error


def test_quick_edit_is_left_alone_elsewhere(monkeypatch):
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(kernel32=None), raising=False)
    with monkeypatch.context() as m:
        m.setattr(run.os, "name", "posix")
        run.quick_edit_off()


# --------------------------------------------------------------------------- the job log

def test_a_failed_job_goes_to_the_log_with_details_and_one_line_to_the_console(capsys):
    settings.save({"youtube_api_key": "AIzaSECRET-KEY-123456"})
    manager = JobManager(max_workers=1)

    def fails(job):
        raise RuntimeError("HTTP Error 400 for https://www.googleapis.com/youtube/v3/videos?id=x&key="
                           "AIzaSECRET-KEY-123456&part=snippet (token=abc.def)")

    job = manager.submit("analytics", "https://www.youtube.com/@someone", {}, fails)
    manager._executor.shutdown(wait=True)  # the job, its log line and its console line are all done
    assert job.status == "error"
    log = applog.log_path().read_text(encoding="utf-8")
    assert f"[job {job.id}] analytics failed for https://www.youtube.com/@someone" in log
    assert "Traceback (most recent call last)" in log and "in fails" in log
    assert "AIzaSECRET" not in log and "key=[hidden]" in log and "token=[hidden]" in log
    out = capsys.readouterr().out
    assert f"[job {job.id}] analytics failed: " in out and "Traceback" not in out
    assert applog.log_path().parent == settings.DATA_DIR / "logs"


def test_secrets_are_hidden_from_the_log():
    settings.save({"anthropic_api_key": "sk-ant-api03-abcdefgh", "proxy": "http://me:pa55word@proxy.example:8080"})
    text = applog.redact("key sk-ant-api03-abcdefgh via http://me:pa55word@proxy.example:8080 "
                         "Authorization: Bearer abc.DEF-123 and http://u:p@host/x?api_key=zzz")
    assert "sk-ant" not in text and "pa55word" not in text and "abc.DEF" not in text and "zzz" not in text
    assert "Bearer [hidden]" in text and "//[hidden]@host" in text


def test_logging_never_breaks_a_job(monkeypatch):
    monkeypatch.setattr(applog, "_file_handler", lambda: (_ for _ in ()).throw(OSError("disk full")))
    try:
        raise ValueError("boom")
    except ValueError:
        applog.exception("a job failed")  # no error


def test_support_details_have_the_versions_and_the_end_of_the_log():
    assert applog.support_details({"version": "1", "ytdlp": "2026.12.6"}).endswith("\nThe log is empty.\n")
    try:
        raise ValueError("boom")
    except ValueError:
        applog.exception("[job abc] describe failed for my-video.mp4")
    text = applog.support_details({"version": "1.0.0", "ytdlp": "2026.12.07.232651.dev0", "ffmpeg": True,
                                   "js_runtime": False, "local_ai": True, "ocr": False})
    assert text.startswith("Social Toolkit 1.0.0\nVideo engine (yt-dlp): 2026.12.07.232651.dev0 (nightly build)\n")
    assert "ffmpeg: found" in text and "YouTube helper: missing" in text
    assert "On-screen text reader: not installed" in text and f"Python: {sys.version.split()[0]}" in text
    assert re.search(r"Last \d+ lines of the log:\n.*describe failed for my-video\.mp4", text)
    assert text.rstrip().endswith("ValueError: boom")


# --------------------------------------------------------------------------- fixes from the review

@pytest.mark.parametrize("version, nightly", [("2026.12.07.232651dev", True), ("2026.12.7.232651.dev0", True),
                                              ("2026.1.2rc1", True), ("2026.12.06", False), ("2026.12.6", False),
                                              ("2021.1.24.post1", False), (None, False)])
def test_nightly_builds_are_told_from_stable_releases(version, nightly):
    assert run.nightly_build(version) is nightly


def test_choosing_stable_moves_off_a_nightly_at_once_and_then_daily(launcher, monkeypatch, capsys):
    # pip keeps an installed nightly that is newer than the newest stable release, so the plain spec did nothing
    run.save_state({"deno_ok": False, "last_update": time.time(), "engine_channel": "nightly"})  # updated today
    launcher.data.mkdir(exist_ok=True)
    run.STABLE_FILE.touch()
    monkeypatch.setattr(run, "package_version", lambda name: "2026.12.07.232651dev")
    assert run.update_engine() is True
    assert launcher.calls[0][5] == "yt-dlp[default,curl-cffi]!=2026.12.07.232651dev"
    assert "Switching the video engine to its stable version" in capsys.readouterr().out
    assert run.load_state()["engine_channel"] == "stable"
    launcher.calls.clear()
    run.update_engine()  # still on that nightly (say the stable one didn't start and it was put back)
    assert launcher.calls == []  # tried again tomorrow, not on every start


def test_the_spec_rules_out_only_the_nightly_and_gets_the_newest_stable_release():
    """What pip does with the spec, checked with the version rules pip itself uses."""
    specifiers = pytest.importorskip("packaging.specifiers")
    spec = specifiers.SpecifierSet(run.engine_spec(False, False, "2026.12.07.232651dev").split("]", 1)[1])
    assert not spec.contains("2026.12.7.232651.dev0", prereleases=True)  # the installed one no longer satisfies it
    assert list(spec.filter(["2026.12.6", "2026.12.6.3813.dev0", "2026.12.7.232651.dev0"])) == ["2026.12.6"]
    assert list(spec.filter(["2026.12.6", "2026.12.20", "2026.12.21.1.dev0"])) == ["2026.12.6", "2026.12.20"]


def test_stable_users_on_a_stable_release_and_nightly_users_are_not_switched(launcher, monkeypatch):
    run.save_state({"deno_ok": False, "last_update": time.time()})
    monkeypatch.setattr(run, "package_version", lambda name: "2026.12.07.232651dev")
    run.update_engine()  # nightly wanted: nothing to switch, and it's not time yet
    launcher.data.mkdir(exist_ok=True)
    run.STABLE_FILE.touch()
    monkeypatch.setattr(run, "package_version", lambda name: "2026.12.06")
    run.update_engine()  # stable wanted and already there
    assert launcher.calls == []


def test_a_put_back_that_fails_is_not_reported_as_done_and_stops_the_start(launcher, monkeypatch, capsys):
    run.save_state({"deno_ok": False, "last_update": 0})
    monkeypatch.setattr(run, "engine_starts", lambda: False)
    launcher.results.extend([True, False])  # the update installs, then the connection drops
    assert run.update_engine() is False
    out = capsys.readouterr().out
    assert "couldn't be" in out and "Check the internet connection, then run the Start file again." in out
    assert "was put back" not in out
    assert run.load_state()["last_update"] == 0  # the next start tries again


def test_a_put_back_that_fails_while_the_engine_still_starts_lets_the_app_run(launcher, monkeypatch, capsys):
    run.save_state({"deno_ok": False, "last_update": 0})
    starts = iter([False, True])
    monkeypatch.setattr(run, "engine_starts", lambda: next(starts))
    launcher.results.extend([True, False])
    assert run.update_engine() is True
    assert "put back" not in capsys.readouterr().out and run.load_state()["last_update"] == 0


def test_main_stops_when_the_engine_was_left_unable_to_start(launcher, monkeypatch, unlock):
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(run, "ensure_installed", lambda: True)
    monkeypatch.setattr(run, "update_engine", lambda: False)
    monkeypatch.setattr(run, "port_free", lambda port: pytest.fail("the app must not start"))
    assert run.main() == 1


def _installed_but(*missing):
    return lambda module: module not in missing


@pytest.mark.parametrize("missing, expect", [
    (("rapidocr",), "(The on-screen text reader doesn't work with Python {v} yet. To get it, install Python 3.0 "
                    "from python.org, then close the black window and start the app again with {start}: it "
                    "switches over by itself.)"),
    # The transcriber has a quicker way out than another Python
    (("rapidocr", "faster_whisper"), "(The free AI transcriber and the on-screen text reader don't work with "
                                     "Python {v} yet. Quickest fix: use a free Groq key (Settings > AI "
                                     "transcription). Or install Python 3.0 from python.org, then close the black "
                                     "window and start the app again with {start}: it switches over by itself.)"),
])
def test_the_text_reader_on_too_new_python_says_which_python_to_install(launcher, monkeypatch, capsys, missing,
                                                                        expect):
    # onnxruntime, which both need, has no packages for the newest Python yet: retrying can't help
    run.save_state({**run.this_python(), "core": run.file_hash(ROOT / "requirements.txt"), "deno_ok": True,
                    "ai_ok": True, "ocr_ok": True, "last_update": time.time()})
    monkeypatch.setattr(run, "installed", _installed_but(*missing))
    monkeypatch.setattr(run, "ai_python", lambda: "3.0")
    launcher.results.extend([False, False])
    assert run.ensure_installed() is True
    out = capsys.readouterr().out
    lines = out.splitlines()
    note = lines[next(n for n, line in enumerate(lines) if "work with Python" in line):]
    assert len(note) > 1 and max(map(len, note)) <= 110  # wrapped into lines that fit the window
    words = " ".join(out.split())
    assert expect.format(v=f"{sys.version_info[0]}.{sys.version_info[1]}", start=python_rule.start_file()) in words
    assert out.count("work with Python") == 1


def test_no_python_note_when_the_text_reader_fails_on_a_supported_python(launcher, monkeypatch, capsys):
    run.save_state({**run.this_python(), "core": run.file_hash(ROOT / "requirements.txt"), "deno_ok": True,
                    "ai_ok": True, "ocr_ok": True, "last_update": time.time()})
    monkeypatch.setattr(run, "installed", _installed_but("rapidocr"))
    monkeypatch.setattr(run, "ai_python", lambda: "99.0")
    launcher.results.append(False)
    run.ensure_installed()
    assert "work with Python" not in capsys.readouterr().out


def test_a_console_that_cannot_show_the_line_does_not_leave_the_job_running(monkeypatch):
    # A cp1252 console (output redirected on Windows) can't show the emoji; a paused console blocks the write.
    # Either way the page must already show the job as failed.
    from toolkit import jobs

    seen, box_ = [], {}

    def bad_print(*args, **kwargs):
        seen.append((box_["job"].status, box_["job"].stage))
        raise UnicodeEncodeError("charmap", "🔥", 0, 1, "character maps to <undefined>")

    def fails(job):
        box_["job"] = job
        raise RuntimeError("Couldn't save “Mi vídeo 🔥.mp4”")

    monkeypatch.setattr(jobs, "print", bad_print, raising=False)
    manager = JobManager(max_workers=1)
    job = manager.submit("download", "https://example.com/v", {}, fails)
    manager._executor.shutdown(wait=True)
    assert seen == [("error", "Failed")]
    assert job.status == "error" and job.stage == "Failed" and job.finished
    assert "Mi vídeo 🔥.mp4" in applog.log_path().read_text(encoding="utf-8")


@pytest.mark.parametrize("home, text, expect", [
    (r"C:\Users\Ana Pérez",
     'File "C:\\Users\\Ana Pérez\\Desktop\\social-toolkit\\toolkit\\jobs.py", line 123, in _run',
     'File "~\\Desktop\\social-toolkit\\toolkit\\jobs.py", line 123, in _run'),
    (r"C:\Users\Ana Pérez",  # inside quotes in an error message the backslashes are doubled
     "No such file or directory: 'C:\\\\Users\\\\Ana Pérez\\\\Videos\\\\a.mp4'",
     "No such file or directory: '~\\\\Videos\\\\a.mp4'"),
    (r"C:\Users\Ana Pérez", "ffmpeg: c:/users/ana pérez/Downloads/x.mp4", "ffmpeg: ~/Downloads/x.mp4"),
    (r"C:\Users\Ana Pérez", r"C:\Users\Ana Pérez2\x.mp4", r"C:\Users\Ana Pérez2\x.mp4"),  # someone else's
    ("/Users/ana", "/Users/ana/Desktop/x.mp4 and /Users/anabel/y", "~/Desktop/x.mp4 and /Users/anabel/y"),
    ("~", "/Users/ana/x", "/Users/ana/x"),  # home folder unknown
    ("/", "/Users/ana/x", "/Users/ana/x"),
])
def test_the_home_folder_is_hidden_from_the_log(monkeypatch, home, text, expect):
    monkeypatch.setattr(applog, "_home_folder", lambda: home)
    assert applog.redact(text) == expect


def test_support_details_hide_the_home_folder_in_older_log_lines(monkeypatch):
    applog.log_path().parent.mkdir(parents=True, exist_ok=True)
    applog.log_path().write_text('  File "/Users/ana/social-toolkit/toolkit/jobs.py", line 1\n', encoding="utf-8")
    monkeypatch.setattr(applog, "_home_folder", lambda: "/Users/ana")
    text = applog.support_details({"version": "1"})
    assert '  File "~/social-toolkit/toolkit/jobs.py", line 1' in text and "/Users/ana" not in text
    assert "Last 1 lines of the log:" in text


def test_a_frame_of_another_size_is_read_again(engine):
    engine.looks.update({"a": np.zeros((4, 4), np.int16), "b": np.zeros((4, 6), np.int16)})
    clip = [frame(0, "a"), frame(12, "b")]
    assert ocr.read_frames(clip) == 2


@pytest.mark.parametrize("size", [(1280, 720), (1024, 576), (720, 1280)])
def test_a_one_digit_change_between_look_alike_digits_is_read_again(size):
    """'$09' to '$89' in thin text changed a 96x96 copy by only 3 levels, so the old reading ($09) was copied."""
    cv2 = pytest.importorskip("cv2")
    w, h = size

    def picture(text, px):
        rng = np.random.default_rng(1)
        img = cv2.GaussianBlur((rng.random((h, w, 3)) * 80 + 60).astype(np.uint8), (0, 0), 6)
        scale = cv2.getFontScaleFromHeight(cv2.FONT_HERSHEY_SIMPLEX, px, 1)
        cv2.putText(img, text, (40, int(h * 0.8)), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA)
        return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])[1], cv2.IMREAD_COLOR)

    for px in (12, 14, 16, 20):
        for a, b in (("$09", "$89"), ("5", "6"), ("3", "8"), ("0", "8"), ("1", "7")):
            change = int(abs(ocr._thumb(picture(f"Only {a}9 today", px)) -
                             ocr._thumb(picture(f"Only {b}9 today", px))).max())
            assert change >= ocr.SAME_LEVELS, (px, a, b, change)
    same = picture("Only $09 today", 16)
    assert ocr._thumb(same).shape == (round(256 * h / max(w, h)), round(256 * w / max(w, h)))
    assert int(abs(ocr._thumb(same) - ocr._thumb(same.copy())).max()) < ocr.SAME_LEVELS
