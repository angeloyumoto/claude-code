"""Describe improvements found by studying other projects: measured cuts, look-alike frames, parts that end on a
cut, moments carried across parts, pacing figures and the shot list / A/V script files."""

from __future__ import annotations

import csv
import io
import subprocess
import time

import pytest

from toolkit import describe, frames, uploads, vision, whisper_engine
from toolkit.jobs import JobCancelled
from toolkit.ytdlp_utils import ffmpeg_path

H264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
needs_numpy = pytest.mark.skipif(frames._np is None, reason="numpy is not installed")


def _ffmpeg(*args: str) -> None:
    subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    d = tmp_path_factory.mktemp("clips")
    # Night footage: black, then a dark blue shot at 3 s, then a dark brown one at 6 s. ffmpeg's scene score
    # barely moves at these cuts (the brightness hardly changes), so a fixed threshold misses them.
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:d=3:s=160x90:r=25", "-f", "lavfi", "-i",
            "color=c=0x0a0a30:d=3:s=160x90:r=25", "-f", "lavfi", "-i", "color=c=0x2a1a08:d=3:s=160x90:r=25",
            "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", *H264, str(d / "dark.mp4"))
    # A slide that stays up for 40 s, then a moving test picture for 4 s.
    _ffmpeg("-f", "lavfi", "-i", "smptebars=d=40:s=160x90:r=10", "-f", "lavfi", "-i", "testsrc=d=4:s=160x90:r=10",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", *H264, str(d / "slide.mp4"))
    # Fast editing: a new colour every 0.8 s for 8 s.
    colours = ["red", "blue", "green", "yellow", "white", "purple", "orange", "black", "cyan", "pink"]
    inputs = []
    for c in colours:
        inputs += ["-f", "lavfi", "-i", f"color=c={c}:d=0.8:s=160x90:r=25"]
    _ffmpeg(*inputs, "-filter_complex", "".join(f"[{i}:v]" for i in range(len(colours)))
            + f"concat=n={len(colours)}:v=1:a=0[v]", "-map", "[v]", *H264, str(d / "fast.mp4"))
    return {p.stem: p for p in d.iterdir()}


# --------------------------------------------------------------------------- cuts

def test_adaptive_cuts_rule():
    flat = [0.0] * 30
    assert frames.adaptive_cuts(flat) == []
    jump = [1.0] * 30
    jump[10] = 40.0  # stands out: a cut
    jump[20] = 12.0  # stands out but too small to be a cut
    assert frames.adaptive_cuts(jump) == [10]
    shaky = [30.0, 32.0, 29.0, 35.0, 31.0, 33.0, 30.0, 34.0] * 3  # handheld: big changes everywhere, none stands out
    assert frames.adaptive_cuts(shaky) == []
    flash = [1.0] * 30
    flash[10] = flash[12] = 60.0  # into a flash and out of it 0.2 s later: one cut, not two
    assert frames.adaptive_cuts(flash) == [10]


@needs_numpy
def test_dark_cuts_are_found(clips, tmp_path):
    got, plan = frames.extract(str(clips["dark"]), str(tmp_path / "f"), 9.0, "standard")
    assert plan["cuts"] == pytest.approx([3.0, 6.0], abs=0.15)
    assert [f["t"] for f in got if f.get("cut")] == pytest.approx([3.0, 6.0], abs=0.15)
    # every cut frame shows the new shot, not the end of the old one
    for f in got:
        if f.get("cut"):
            colour = _mean_colour(f["path"])
            assert colour != pytest.approx((0, 0, 0), abs=4)


@needs_numpy
def test_without_numpy_the_old_rule_is_used(clips, tmp_path, monkeypatch):
    monkeypatch.setattr(frames, "_np", None)
    got, plan = frames.extract(str(clips["dark"]), str(tmp_path / "f"), 9.0, "standard")
    assert plan["cuts"] is None and not any(f.get("cut") for f in got)
    # the regular frames still come every 2 s; the dark cuts are only seen when the next one comes along
    assert [f["t"] for f in got] == pytest.approx([0, 2, 4, 6, 8], abs=0.05)


def _mean_colour(path) -> tuple[float, float, float]:
    raw = subprocess.run([ffmpeg_path(), "-v", "error", "-i", str(path), "-vf", "scale=1:1:flags=area",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return tuple(float(x) for x in raw[:3])


@needs_numpy
def test_many_cuts_keep_a_frame_each(clips, tmp_path):
    got, plan = frames.extract(str(clips["fast"]), str(tmp_path / "f"), 8.0, "standard")
    assert len(plan["cuts"]) == 9  # ten pictures, nine cuts
    assert plan["cuts"] == pytest.approx([0.8 * i for i in range(1, 10)], abs=0.15)
    assert sum(1 for f in got if f.get("cut")) == 9


@needs_numpy
def test_cancel_while_finding_cuts(clips, tmp_path, fake_job):
    class CancelSoon(fake_job):
        def update(self, progress=..., stage=None):
            super().update(progress, stage)
            if stage and "Finding the cuts" in stage:
                self.cancel()

    started = time.monotonic()
    with pytest.raises(JobCancelled):
        frames.extract(str(clips["slide"]), str(tmp_path / "f"), 44.0, "max", CancelSoon())
    assert time.monotonic() - started < 5


# --------------------------------------------------------------------------- look-alike frames and thinning

@needs_numpy
def test_look_alike_frames_are_left_out(clips, tmp_path):
    kept, plan = frames.extract(str(clips["slide"]), str(tmp_path / "a"), 44.0, "standard", skip_same=True)
    every, _ = frames.extract(str(clips["slide"]), str(tmp_path / "b"), 44.0, "standard")
    # every 2 s, and the cut at 40 s (the frame at 40.0 s, a tenth of a second before the cut frame, is left out)
    assert [f["t"] for f in every if f["t"] >= 38] == pytest.approx([38.0, 40.1, 42.1], abs=0.05)
    times = [f["t"] for f in kept]
    # the still slide: its first frame and then one every 12 s or so; the moving picture: every frame
    slide = [t for t in times if t < 40]
    assert slide[0] == 0.0 and len(slide) == 4 and all(b - a <= frames.KEEP_ALIVE + 2 for a, b in zip(slide, slide[1:]))
    assert [t for t in times if t >= 40] == pytest.approx([40.1, 42.1], abs=0.05)
    assert plan["same_skipped"] == len(every) - len(kept) and plan["found"] == len(kept)


def test_thin_keeps_cuts_and_fills_the_widest_gaps():
    items = [{"t": float(t)} for t in range(0, 60, 2)]  # a regular frame every 2 s for a minute
    for t in (31, 33, 35, 37):  # four quick cuts in the middle
        items.append({"t": float(t), "cut": True})
    items.sort(key=lambda f: f["t"])
    kept = frames.thin(items, 10)
    times = [f["t"] for f in kept]
    assert len(kept) == 10 and times[0] == 0 and times[-1] == 58
    assert {31.0, 33.0, 35.0, 37.0} <= set(times)
    # the other four frames go to the long stretches (31 s before the cuts, 21 s after), not next to the cuts
    assert [t for t in times if t not in (0, 58, 31, 33, 35, 37)] == [8, 16, 24, 48]
    many_cuts = [{"t": float(t), "cut": True} for t in range(100)]
    assert len(frames.thin(many_cuts, 7)) == 7


# --------------------------------------------------------------------------- parts that follow the shots

def test_parts_end_before_a_cut_in_their_last_third():
    fs = [{"t": float(i)} for i in range(50)]
    for i in (17, 19, 33):
        fs[i]["cut"] = True
    parts = describe._batches(fs, 20)
    assert [(first, len(b)) for first, b in parts] == [(1, 19), (20, 14), (34, 17)]
    assert all(b[0].get("cut") for _, b in parts[1:])
    plain = describe._batches([{"t": float(i)} for i in range(45)], 20)
    assert [(first, len(b)) for first, b in plain] == [(1, 20), (21, 20), (41, 5)]
    small = describe._batches(fs, 4)  # Ollama's small parts still move forward
    assert sum(len(b) for _, b in small) == 50 and all(b for _, b in small)


class ScriptedAI(vision.Provider):
    """Answers each part with one moment per frame; `continues` says which parts carry on the moment before."""

    name = "scripted"

    def __init__(self, continues=(), batch_frames=2):
        super().__init__("scripted-model")
        self.batch_frames, self.continues = batch_frames, set(continues)
        self.contexts: list[str] = []
        self.labels: list[list[str]] = []
        self.summary = None

    @property
    def label(self):
        return "Scripted AI"

    def generate(self, system, parts, schema, max_tokens, job=None):
        if "overview" in schema["properties"]:
            self.summary = parts[0][1]
            return {"overview": "o", "hook": "h", "people": [], "settings": "s", "visual_style": "v",
                    "key_moments": [], "b_roll": [{"time": "0:03", "shows": "a dark street", "search_terms":
                                                   "night street, dark city"}, {"time": None, "shows": ""}]}, {}
        labels = [v for k, v in parts if k == "text" and v.startswith("Frame ")]
        numbers = [int(v.split()[1]) for v in labels]
        self.contexts.append(parts[0][1])
        self.labels.append(labels)
        part = len(self.labels)
        return {"moments": [{"first_frame": n, **{k: f"{k} {n}" for k, _ in describe.FIELDS}} for n in numbers],
                "people": [{"label": "Person A", "description": "a woman in a red coat"}],
                "summary": f"part {part}", "continues_previous_moment": part in self.continues}, {}

    def cost(self, usage):
        return None


@pytest.fixture
def no_speech(monkeypatch):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: {"segments": [], "language": "en",
                                                                         "engine": "stand-in"})


def _describe(fake_job, monkeypatch, path, provider):
    monkeypatch.setattr(vision, "get_provider", lambda name=None: provider)
    with open(path, "rb") as fh:
        up = uploads.save(fh, path.name)
    job = fake_job(up["name"], {"upload_id": up["id"], "provider": "claude"})
    return describe.run(job)


@needs_numpy
def test_cut_frames_are_labeled_and_the_last_moment_is_passed_on(clips, fake_job, monkeypatch, no_speech):
    ai = ScriptedAI()
    r = _describe(fake_job, monkeypatch, clips["dark"], ai)
    flat = [label for labels in ai.labels for label in labels]
    assert sum("– new shot" in label for label in flat) == 2
    assert "The last moment before this part" not in ai.contexts[0]
    assert "The last moment before this part (already described):\nframes 2 to 2" in ai.contexts[1]
    assert "shot: shot 2 / action: action 2 / on_screen_text: on_screen_text 2" in ai.contexts[1]
    # no summary in the answer for the people: the roster is still saved and printed
    assert r["people"] == [{"label": "Person A", "description": "a woman in a red coat"}]
    assert r["summary"]["b_roll"] == [{"time": 3.0, "shows": "a dark street", "search_terms": "night street, dark city"}]


@needs_numpy
def test_a_moment_carried_across_two_parts_becomes_one(clips, fake_job, monkeypatch, no_speech):
    # the slide clip at standard detail with look-alike frames kept: parts of 2 frames, none starting on a cut
    monkeypatch.setattr(frames, "SAME_LEVELS", 0)
    ai = ScriptedAI(continues={2, 3})
    r = _describe(fake_job, monkeypatch, clips["slide"], ai)
    moments = r["moments"]
    first = moments[1]  # frame 2's moment absorbed frames 3 (part 2) and 5 (part 3)
    assert first["shot"] == "shot 2 shot 3" and first["action"] == "action 2 action 3"
    assert first["on_screen_text"] == "on_screen_text 2 | on_screen_text 3"
    assert len(first["frames"]) == 2 and moments[2]["shot"] == "shot 4 shot 5"
    assert sum(len(m["frames"]) for m in moments) == r["frames_used"]
    assert [m["start"] for m in moments] == sorted(m["start"] for m in moments)


@needs_numpy
def test_a_cut_is_never_merged_into_the_moment_before(clips, fake_job, monkeypatch, no_speech):
    ai = ScriptedAI(continues={2, 3, 4, 5}, batch_frames=1)  # it says "continues" for parts that start on a cut
    r = _describe(fake_job, monkeypatch, clips["dark"], ai)
    starts = [m["start"] for m in r["moments"]]
    assert any(abs(t - 3.0) < 0.15 for t in starts) and any(abs(t - 6.0) < 0.15 for t in starts)


# --------------------------------------------------------------------------- pacing and the files

def test_pacing_from_measured_cuts_and_from_moments():
    p = describe.pacing([1.0, 2.0, 4.0, 12.0, 40.0], [], 60.0)
    assert p == {"measured": True, "cuts": 5, "cuts_per_minute": 5.0, "average_shot": 10.0, "median_shot": 5.0,
                 "longest": [{"start": 12.0, "end": 40.0, "seconds": 28.0}, {"start": 40.0, "end": 60.0,
                                                                             "seconds": 20.0},
                             {"start": 4.0, "end": 12.0, "seconds": 8.0}],
                 "first_5s": 3, "first_10s": 3, "first_30s": 4}
    rough = describe.pacing(None, [{"start": 0.0}, {"start": 30.0}], 90.0)
    assert rough["measured"] is False and rough["cuts"] == 1 and rough["median_shot"] == 45.0
    assert "approximate" in describe.pacing_lines(rough)[0]
    assert describe.pacing([], [], None) is None
    assert describe.pacing([], [], 30.0)["cuts"] == 0


def test_shot_list_is_safe_for_spreadsheets():
    r = {"moments": [{"start": 65.0, "end": 70.5, "shot": "=HYPERLINK(\"x\")", "action": "Says \"hi\",\nthen waves",
                      "speech": "-5 degrees", "on_screen_text": "@handle"}]}
    text = describe.to_csv(r)
    assert text.startswith("﻿") and text.endswith("\r\n")
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    assert rows[1][:5] == ["1", "0:01:05", "0:01:10.5", "5.5", "'=HYPERLINK(\"x\")"]
    assert rows[1][5] == "Says \"hi\",\nthen waves" and rows[1][8] == "'@handle" and rows[1][-1] == "'-5 degrees"


def test_av_script_escapes_what_it_shows():
    r = {"title": "<b>Bold</b> & co", "url": "https://example.com/?a=1&b=2", "duration": 12, "described_by": "AI",
         "moments": [{"start": 0, "end": 12, "shot": "<script>alert(1)</script>", "action": "", "speech": "",
                      "editing": "zoom"}]}
    page = describe.to_av_script(r)
    assert "<script>alert" not in page and "&lt;script&gt;" in page and "&lt;b&gt;Bold&lt;/b&gt; &amp; co" in page
    assert 'href="https://example.com/?a=1&amp;b=2"' in page and "<i>(no speech)</i>" in page
    assert "<b>Editing:</b> zoom" in page
