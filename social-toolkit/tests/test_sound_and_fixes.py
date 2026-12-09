"""The sound timeline (silences, sudden loud sounds, the sound recognizer, caption sound notes, Gemini listening)
and the second review's fixes: download progress, speech status, the frame budget, people, tenths of a second,
speech split across moments, Markdown and items in the summary."""

from __future__ import annotations

import hashlib
import io
import subprocess
import tarfile

import pytest
import requests
from test_describe import SPEECH, FakeProvider, describe_upload, moment, use_provider  # noqa: F401

from toolkit import applog, captions, describe, downloader, frames, settings, sounds, vision, whisper_engine
from toolkit.errors import ToolkitError
from toolkit.ytdlp_utils import ffmpeg_path

H264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
needs_numpy = pytest.mark.skipif(sounds.np is None, reason="numpy is not installed")


@pytest.fixture(autouse=True)
def keep_look_alike_frames(monkeypatch):
    monkeypatch.setattr(frames, "SAME_LEVELS", 0)


@pytest.fixture
def speech(monkeypatch):
    def fake_transcribe(path, job=None, translate=False, progress_range=(0.3, 0.98), target_lang=None):
        return {"segments": [dict(s) for s in SPEECH], "language": "en", "duration": 10.0, "engine": "Stand-in"}

    monkeypatch.setattr(whisper_engine, "transcribe", fake_transcribe)


def _ffmpeg(*args: str) -> None:
    subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def sound_media(tmp_path_factory):
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    d = tmp_path_factory.mktemp("sound")
    # A quiet tone (about -33 dB), silent from 3 s to 5 s, then the tone again with a very loud burst at 6.5 s.
    expr = "if(between(t,3,5),0,if(between(t,6.5,6.8),0.9,0.03))*sin(2*PI*440*t)"
    _ffmpeg("-f", "lavfi", "-i", f"aevalsrc='{expr}':s=16000:d=8", "-c:a", "pcm_s16le", str(d / "levels.wav"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=8:s=160x120:r=10", "-i", str(d / "levels.wav"), *H264, "-c:a", "aac",
            "-shortest", str(d / "levels.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=4:s=160x120:r=10", *H264, str(d / "silent_film.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=30:s=160x120:r=10", "-f", "lavfi", "-i", "sine=frequency=300:duration=30",
            *H264, "-c:a", "aac", "-shortest", str(d / "long.mp4"))
    return {p.stem: p for p in d.iterdir()}


# --------------------------------------------------------------------------- download progress (#0)

def test_download_bar_has_a_stretch_for_video_and_for_audio():
    # What yt-dlp hands the progress hook for each file. The two halves of a split download are named
    # <name>.f<format_id>.<ext>; a single file (an MP3 download too) keeps its own name.
    def hook(filename, **info):
        return {"status": "downloading", "filename": filename, "info_dict": info}

    video_part = hook("/d/video.f136.mp4", vcodec="avc1.4d401f", acodec="none", format_id="136", ext="mp4")
    audio_part = hook("/d/video.f140.m4a", vcodec="none", acodec="mp4a.40.2", format_id="140", ext="m4a")
    single = hook("/d/video.mp4", vcodec="avc1", acodec="mp4a.40.2", format_id="18", ext="mp4")
    lone_audio = hook("/d/u - song [1].m4a", vcodec="none", acodec="mp4a.40.2", format_id="140", ext="m4a")
    assert describe._stream_share(video_part) == (0.1, 0.85, "the video")
    assert describe._stream_share(audio_part) == (0.85, 1.0, "the audio")
    assert describe._stream_share(single) == (0.1, 1.0, "the video")
    assert describe._stream_share(lone_audio) == (0.1, 1.0, "the audio")
    assert describe._stream_share({}) == (0.1, 1.0, "the video")  # nothing known: one file
    assert downloader.stream_share(video_part) == ("video", 0.02, 0.85)
    assert downloader.stream_share(audio_part) == ("audio", 0.87, 0.08)
    assert downloader.stream_share(single) == ("video", 0.02, 0.93)
    assert downloader.stream_share(lone_audio) == ("audio", 0.02, 0.93)
    assert downloader.stream_share({}) == ("video", 0.02, 0.93)


# --------------------------------------------------------------------------- speech status (#12)

def test_speech_status_says_why_there_are_no_words(sound_media, fake_job, monkeypatch):
    use_provider(monkeypatch, FakeProvider(batch_frames=4))

    def broken(*args, **kwargs):
        raise ToolkitError("Groq needs an API key.", "Add one in Settings.")

    monkeypatch.setattr(whisper_engine, "transcribe", broken)
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="claude")
    assert r["speech_status"] == "failed" and r["transcript"] is None
    assert any("couldn't be transcribed: Groq needs an API key." in n for n in r["notes"])

    monkeypatch.setattr(whisper_engine, "transcribe",
                        lambda *a, **k: {"segments": [], "language": "en", "engine": "Stand-in"})
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="claude")
    assert r["speech_status"] == "none_found" and r["transcript"]["segments"] == []

    r, _, _ = describe_upload(fake_job, sound_media["silent_film"], provider="claude")
    assert r["speech_status"] == "no_audio" and r["sounds"] == []
    assert not any("hear the sound" in n for n in r["notes"])  # nothing to hear


# --------------------------------------------------------------------------- the frame budget (#15)

def test_long_video_uses_the_whole_budget_and_says_so(sound_media, fake_job, monkeypatch, speech):
    monkeypatch.setitem(frames.DETAIL_LEVELS, "standard", {**frames.DETAIL_LEVELS["standard"], "max_frames": 6})
    provider = use_provider(monkeypatch, FakeProvider(batch_frames=6))
    r, _, _ = describe_upload(fake_job, sound_media["long"], provider="claude")
    assert r["frame_interval"] == pytest.approx(5.0)  # 30 s over 6 frames (no cuts in this clip)
    assert r["frames_used"] == 6
    assert any("got a frame about every 5.0 s (instead of every 2 s)" in n and "Standard limit of 6" in n
               for n in r["notes"])
    assert "Frames: one every 5 s, plus one right after each cut." in provider.contexts[0]


def test_plan_leaves_room_for_the_cuts_found():
    assert frames.plan(600, "standard", 50)["interval"] == pytest.approx(6.0)  # 150 - 50 frames left for 600 s
    assert frames.plan(600, "standard", 500)["interval"] == pytest.approx(8.0)  # at most half goes to cuts


# --------------------------------------------------------------------------- people (#16)

def test_people_most_recently_seen_are_sent_first():
    ctx = describe._Context()
    for part in range(4):
        ctx.add_people([{"label": f"Person {part}-{i}", "description": f"looks {part}-{i}"} for i in range(12)])
    text = ctx.people_text()
    lines = text.splitlines()
    assert len(lines) == 41 and lines[-1] == "- (and 8 more people seen earlier in the video)"
    assert "Person 3-11" in text and "Person 3-0" in text  # the part just before: all there
    assert "Person 0-4" not in text and "Person 0-11" not in text  # the oldest make room
    ctx.add_people([])
    ctx.mark_seen("Person 0-5 (in a red coat) walks past; Person 0-50 doesn't exist")
    assert ctx.people_text().splitlines()[0] == "- Person 0-5: looks 0-5"  # named in this part's moments
    full = ctx.people_text(None, 5)
    assert len(full.splitlines()) == 48 and "(and" not in full  # the summary gets everyone, shortened
    assert "- Person 1-1: looks" in full


def test_mark_seen_matches_whole_labels_only():
    ctx = describe._Context()
    ctx.add_people([{"label": "Person A (man with a beard)", "description": "x"},
                    {"label": "Person AB", "description": "y"}])
    ctx.add_people([])
    ctx.mark_seen("Person AB waves")
    assert ctx.seen == {"Person A (man with a beard)": 1, "Person AB": 2}


# --------------------------------------------------------------------------- tenths and Markdown (#17, #19)

def _result(**more):
    moments = [
        {"start": 10.0, "end": 10.5, "shot": "Close-up", "action": "*new* drop_2024", "people": "", "objects": "",
         "on_screen_text": "# 1. SALE <b>", "editing": "", "sound": "Whoosh", "speech": "hi"},
        {"start": 10.5, "end": 11.75, "shot": "Wide", "action": "", "people": "", "objects": "",
         "on_screen_text": "", "editing": "", "sound": "", "speech": ""},
    ]
    base = {"title": "T", "url": None, "author": None, "duration": 12.0, "described_by": "X", "transcript": None,
            "summary": None, "people": [], "pacing": None, "moments": moments, "notes": [], "sounds": []}
    base.update(more)
    return base


def test_text_files_keep_tenths_of_a_second():
    text = describe.to_text(_result())
    assert "[00:10 – 00:10.5]" in text and "[00:10.5 – 00:11.8]" in text
    assert describe.clock(12.96, tenths=True) == "00:13" and describe.clock(3725.25, tenths=True) == "1:02:05.2"
    assert describe._hms(65.5) == "0:01:05.5" and describe._hms(65) == "0:01:05"
    av = describe.to_av_script(_result())
    assert "10:00" not in av and "00:10.5" in av
    lines = describe.pacing_lines({"measured": True, "cuts": 1, "cuts_per_minute": 5.0, "average_shot": 6.0,
                                   "median_shot": 6.0, "longest": [{"start": 0, "end": 10.5, "seconds": 10.5}],
                                   "first_5s": 0, "first_10s": 0, "first_30s": 1})
    assert "00:00–00:10.5 (10.5 s)" in lines[2]


def test_markdown_fields_are_list_items_and_ai_text_is_escaped():
    md = describe.to_text(_result(), markdown=True)
    assert "- **Shot:** Close-up\n- **What happens:** \\*new\\* drop\\_2024\n" in md
    assert "- **On-screen text:** \\# 1. SALE \\<b\\>" in md
    assert "- **Sound:** Whoosh\n- **Said:** \"hi\"" in md
    plain = describe.to_text(_result())
    assert "What happens: *new* drop_2024" in plain  # the .txt keeps the text as it is
    assert describe._md("1. first") == "1\\. first" and describe._md("2) second") == "2\\) second"
    assert describe._md("- dash") == "\\- dash" and describe._md("#tag") == "\\#tag"
    # A field is one line in the .md: a line of its own inside it could start a list, a heading or a code block.
    assert describe._md("1. first\n2) second\n- dash\n#tag") == "1\\. first / 2) second / - dash / #tag"


# --------------------------------------------------------------------------- summary: items and sound (#20)

def test_summary_gets_items_and_sound_and_returns_them(fake_job, monkeypatch):
    run = describe._Run(FakeProvider(), 2, 1, 20.0, {"title": "V"}, [], "English", fake_job())
    run.sounds = [{"start": 0.0, "end": 4.0, "kind": "music", "label": "Music: Hip hop"}]
    captured = {}

    def ask(provider, system, parts, schema, job, usage):
        captured["text"] = parts[0][1]
        return {}

    monkeypatch.setattr(describe, "_ask", ask)
    describe._summary(run, [{"start": 0.0, "end": 5.5, "shot": "Desk", "action": "", "objects": "A red mug",
                             "sound": "Lo-fi music"}], "English")
    assert "[00:00–00:05.5] Desk / Items: A red mug / Sound: Lo-fi music" in captured["text"]
    assert "Sounds measured in the audio:\n[00:00–00:04] Music: Hip hop" in captured["text"]
    assert "items" in describe.SUMMARY_SCHEMA["required"] and "sound" in describe.SUMMARY_SCHEMA["required"]
    s = describe._clean_summary({"overview": "o", "items": [{"time": "1:15", "item": "Nike shoes"}, "a mug",
                                                            {"time": 3, "item": ""}], "sound": "Upbeat music"})
    assert s["items"] == [{"time": 75.0, "item": "Nike shoes"}, {"time": None, "item": "a mug"}]
    assert s["sound"] == "Upbeat music"
    text = describe.to_text(_result(summary=s))
    assert "ITEMS AND PRODUCTS\n- 01:15 Nike shoes\n- a mug" in text and "SOUND\nUpbeat music" in text


# --------------------------------------------------------------------------- sounds.py

@needs_numpy
def test_features_have_the_classifier_shape_and_find_the_pitch():
    np = sounds.np
    t = np.arange(32000) / sounds.SR
    f = sounds.features(np.sin(2 * np.pi * 1000 * t).astype(np.float32))
    assert f.shape == (1, 64, 200) and f.dtype == np.float32
    band = int(np.argmax(f[0, :, 100]))
    mel = lambda hz: 1127 * np.log(1 + hz / 700)  # noqa: E731
    centre = (mel(1000) - mel(0)) / (mel(8000) - mel(0)) * 65 - 1
    assert abs(band - centre) <= 1  # the loudest band is the one around 1 kHz
    assert sounds.features(np.zeros(10, dtype=np.float32)).shape == (1, 64, 0)


@needs_numpy
def test_level_cues_find_silences_and_sudden_loud_sounds():
    quiet, silent, loud = -33.0, -90.0, -5.0
    levels = [quiet] * 30 + [silent] * 20 + [quiet] * 15 + [loud] * 3 + [quiet] * 12 + [silent] * 5
    cues = sounds.level_cues(levels)
    assert {"start": 3.0, "end": 5.0, "kind": "silence", "label": "Silence"} in cues
    hits = [c for c in cues if c["kind"] == "loud"]
    assert len(hits) == 1 and hits[0]["start"] == pytest.approx(6.2, abs=0.11)  # not when the tone comes back at 5 s
    assert not any(c["kind"] == "silence" and c["start"] == 8.0 for c in cues)  # 0.5 s is too short for a silence
    assert sounds.level_cues([silent] * 10) == [{"start": 0.0, "end": 1.0, "kind": "silence", "label": "Silence"}]


@needs_numpy
def test_tag_cues_merge_music_and_sounds():
    np = sounds.np
    labels = [f"label {i}" for i in range(527)]
    labels[137], labels[141], labels[280], labels[459], labels[0] = (
        "Music", "Electric guitar", "Exciting music", "Whoosh, swoosh, swish", "Speech")
    labels[72], labels[506] = "Animal", "Inside, small room"

    def window(**p):
        v = np.zeros(527)
        for k, x in p.items():
            v[int(k[1:])] = x
        return v

    music = dict(i137=0.9, i141=0.4, i280=0.3, i0=0.8, i72=0.9, i506=0.9)
    windows = [(0.0, 2.0, window(**music)), (1.0, 3.0, window(**music)), (2.0, 4.0, window(i459=0.6)),
               (3.0, 5.0, window()), (4.0, 6.0, window(i459=0.5)), (5.0, 7.0, window())]
    cues = sounds.tag_cues(windows, labels, 6.5)
    # (the music decision looks at each window's neighbours too, so it ends a window later)
    assert {"start": 0.0, "end": 4.0, "kind": "music",
            "label": "Music: Electric guitar, Exciting music (under the speech)"} in cues
    whoosh = [c for c in cues if c["label"] == "Whoosh"]
    assert whoosh == [{"start": 2.0, "end": 6.0, "kind": "sound", "label": "Whoosh"}]  # one missed window: joined
    assert not any(c["label"] in ("Animal", "Inside", "Speech") for c in cues)  # group names and the room left out


@needs_numpy
def test_analyse_measures_a_real_soundtrack(sound_media, fake_job):
    job = fake_job()
    r = sounds.analyse(str(sound_media["levels"]), 8.0, job, (0.0, 1.0), tag=False)
    assert r["tagged"] is False
    silence = [c for c in r["sounds"] if c["kind"] == "silence"]
    hits = [c for c in r["sounds"] if c["kind"] == "loud"]
    assert len(silence) == 1 and silence[0]["start"] == pytest.approx(3.0, abs=0.15)
    assert silence[0]["end"] == pytest.approx(5.0, abs=0.15)
    assert len(hits) == 1 and hits[0]["start"] == pytest.approx(6.4, abs=0.25)
    assert job.progress == pytest.approx(1.0, abs=0.15) and "Listening to the sound" in job.stage


class FakeTagger:
    heard: list = []

    def __init__(self, folder):
        self.labels = [f"Sound {i}" for i in range(527)]

    def batch(self, feats):
        FakeTagger.heard.append(feats.shape)
        p = sounds.np.zeros((len(feats), 527), dtype=sounds.np.float32)
        p[:, 400] = 0.9
        return p

    def __call__(self, x):
        return self.batch(sounds.features(x))[0]


@pytest.fixture
def fake_tagger(monkeypatch):
    FakeTagger.heard = []
    monkeypatch.setattr(sounds, "Tagger", FakeTagger)
    monkeypatch.setattr(sounds, "model_ready", lambda: True)
    monkeypatch.setattr(sounds, "tagger_installed", lambda: True)
    return FakeTagger


@needs_numpy
def test_analyse_runs_the_recognizer_every_second(sound_media, fake_job, fake_tagger):
    r = sounds.analyse(str(sound_media["levels"]), 8.0, fake_job())
    assert r["tagged"] is True
    assert fake_tagger.heard == [(7, 64, 200)]  # 2 s windows starting every second, the last at 6 s, in one go
    assert {"start": 0.0, "end": 8.0, "kind": "sound", "label": "Sound 400"} in r["sounds"]


@needs_numpy
def test_analyse_long_audio_in_batches(tmp_path, fake_job, fake_tagger):
    wav = tmp_path / "long.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=500:duration=70.5", "-ar", "16000", "-ac", "1", str(wav))
    r = sounds.analyse(str(wav), 70.5, fake_job())
    # 32 windows (33 s of sound) at a time; then the 5 that fit in the last 6.5 s, then the last 1.5 s.
    assert fake_tagger.heard == [(32, 64, 200), (32, 64, 200), (5, 64, 200), (1, 64, 150)]
    assert {"start": 0.0, "end": 70.5, "kind": "sound", "label": "Sound 400"} in r["sounds"]


def test_analyse_without_sound_is_an_error_not_a_hang(sound_media):
    if sounds.np is None:
        pytest.skip("numpy is not installed")
    with pytest.raises(ToolkitError, match="couldn't be read"):
        sounds.analyse(str(sound_media["silent_film"]), 4.0, None, tag=False)


def _tarball(files: dict) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, body: bytes):
        self.body, self.headers = body, {"content-length": str(len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i: i + size]


def test_model_download_keeps_only_the_two_files(monkeypatch, fake_job):
    import requests

    model = b"fake onnx model"
    body = _tarball({"pkg/model.int8.onnx": model, "pkg/class_labels_indices.csv": b"index,mid,display_name\n",
                     "pkg/model.onnx": b"big float model", "../../escape.txt": b"nope", "pkg/test_wavs/1.wav": b"x"})
    asked = []
    monkeypatch.setattr(requests, "get", lambda url, **kw: asked.append((url, kw)) or _FakeResponse(body))
    monkeypatch.setattr(sounds, "MODEL_SHA256", hashlib.sha256(model).hexdigest())
    settings.save({"proxy": "http://127.0.0.1:3128"})
    ensure = sounds.ensure_model.real
    job = fake_job()
    folder = ensure(job, (0.4, 0.5))
    assert sorted(p.name for p in folder.iterdir()) == ["class_labels_indices.csv", "model.int8.onnx"]
    assert (folder / "model.int8.onnx").read_bytes() == model and sounds.model_ready()
    assert not list(settings.DATA_DIR.rglob("escape.txt")) and not list(settings.TEMP_DIR.iterdir())
    assert asked[0][0] == sounds.MODEL_URL and asked[0][1]["proxies"]["https"] == "http://127.0.0.1:3128"
    assert "Getting the sound recognizer (48 MB, only once)… 100%" in job.stages
    asked.clear()
    assert ensure(job) == folder and asked == []  # once only


def test_model_download_refuses_a_different_file(monkeypatch):
    import requests

    body = _tarball({"pkg/model.int8.onnx": b"tampered", "pkg/class_labels_indices.csv": b"x"})
    monkeypatch.setattr(requests, "get", lambda url, **kw: _FakeResponse(body))
    with pytest.raises(ToolkitError, match="wasn't the expected file"):
        sounds.ensure_model.real()
    assert not sounds.model_ready() and not (sounds.model_dir() / "model.int8.onnx").exists()


class _Reply(_FakeResponse):
    def __init__(self, body: bytes, status: int = 200):
        super().__init__(body)
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error: Not Found for url: {sounds.MODEL_URL}",
                                     response=self)


def _damaged(body: bytes, at: float) -> bytes:
    damaged = bytearray(body)
    start = int(len(body) * at)
    damaged[start:start + 50] = bytes(b ^ 0xFF for b in damaged[start:start + 50])
    return bytes(damaged)


# An archive of the right kind, with the two files the app keeps and one it doesn't unpack (as the real one)
_LARGE = _tarball({"pkg/class_labels_indices.csv": b"index,mid,display_name\n",
                   "pkg/model.int8.onnx": bytes(range(256)) * 4000 + hashlib.sha512(b"a").digest() * 30000,
                   "pkg/model.onnx": hashlib.sha512(b"b").digest() * 40000})
COMPUTER = "it couldn't be saved on this computer"
NOT_IT = "what arrived wasn't the sound recognizer: a Wi-Fi sign-in page or a web filter may have answered instead"
DAMAGED = "the download arrived damaged or cut short"


@pytest.mark.parametrize("reply, reason", [
    # A hotel, school or office network's sign-in page, or a web filter's page, instead of the file
    (_Reply(b"<html><body>Please sign in to the hotel Wi-Fi to continue</body></html>"), NOT_IT),
    (_Reply(b""), NOT_IT),
    (_Reply(_LARGE[:len(_LARGE) // 2]), DAMAGED),  # cut short
    (_Reply(_damaged(_LARGE, 0.3)), DAMAGED),
    (_Reply(_tarball({"pkg/model.int8.onnx": b"another file", "pkg/class_labels_indices.csv": b"x"})),
     "what arrived wasn't the expected file"),
    (_Reply(_tarball({"pkg/readme.txt": b"not the files"})), "the download arrived incomplete"),
    # github.com answered, but without the file (it was moved, or a filter refused it)
    (_Reply(b"Not Found", 404), "github.com, where it's kept, didn't hand it over"),
])
def test_a_failed_recognizer_download_blames_the_right_thing(monkeypatch, fake_job, reply, reason):
    """Only a problem with this computer (a full disk, say) is called one: the user would look for it there."""
    monkeypatch.setattr(sounds, "ensure_model", sounds.ensure_model.real)  # the real download, with a stand-in reply
    monkeypatch.setattr(requests, "get", lambda url, **kw: reply)
    monkeypatch.setattr(sounds, "tagger_installed", lambda: True)
    monkeypatch.setattr(sounds, "analyse", lambda *a, **k: {"sounds": [], "tagged": False})
    notes: list[str] = []
    describe._measure_sounds(fake_job(), "clip.mp4", 8.0, notes)
    assert notes == [f"The sound recognizer couldn't be downloaded ({reason}), so music and sound effects weren't "
                     "identified. Silences and sudden loud sounds were still measured."]
    assert not sounds.model_ready() and not list(settings.TEMP_DIR.iterdir())  # nothing half-made is kept


def test_a_full_disk_while_unpacking_the_recognizer_is_this_computers(monkeypatch, fake_job):
    model = b"the right model"
    monkeypatch.setattr(sounds, "ensure_model", sounds.ensure_model.real)
    monkeypatch.setattr(sounds, "MODEL_SHA256", hashlib.sha256(model).hexdigest())
    body = _tarball({"pkg/model.int8.onnx": model, "pkg/class_labels_indices.csv": b"x"})
    monkeypatch.setattr(requests, "get", lambda url, **kw: _Reply(body))

    def full(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(sounds.os, "replace", full)
    monkeypatch.setattr(sounds, "tagger_installed", lambda: True)
    monkeypatch.setattr(sounds, "analyse", lambda *a, **k: {"sounds": [], "tagged": False})
    notes: list[str] = []
    describe._measure_sounds(fake_job(), "clip.mp4", 8.0, notes)
    assert notes[0].startswith(f"The sound recognizer couldn't be downloaded ({COMPUTER}), ")


def test_caption_sound_notes_keep_their_times():
    raw = [{"start": 0.5, "end": 2.6, "text": "[Music]"}, {"start": 2.6, "end": 4.0, "text": "[Music] so today"},
           {"start": 5.0, "end": 6.0, "text": "♪ ♪"}, {"start": 7.0, "end": 8.0, "text": "(applause) thanks [Foreign]"},
           {"start": 9.0, "end": 9.5, "text": "[__] no"}]
    assert captions.sound_tags(raw) == [{"start": 0.5, "end": 4.0, "label": "Music"},
                                        {"start": 5.0, "end": 6.0, "label": "Music"},
                                        {"start": 7.0, "end": 8.0, "label": "Applause"}]
    assert sounds.from_captions([{"start": 0.5, "end": 4.0, "label": "Music"}]) == [
        {"start": 0.5, "end": 4.0, "kind": "captions", "label": "Music (in the captions)"}]


# --------------------------------------------------------------------------- the whole run with sound

def test_no_ai_moments_list_the_measured_sounds(sound_media, fake_job, monkeypatch, speech):
    use_provider(monkeypatch, None)
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="none")
    assert any(c["label"] == "Silence" for c in r["sounds"])
    quiet = [m for m in r["moments"] if m["start"] < 5.0 and m["end"] > 3.0]  # frames every 2 s: 2-4 s and 4-6 s
    assert len(quiet) == 2 and all("Silence" in m["sound"] for m in quiet)
    assert "Silence" not in r["moments"][0]["sound"]
    assert any("couldn't be downloaded (no downloads in tests)" in n for n in r["notes"])
    assert "SOUNDS MEASURED IN THE AUDIO" in (settings.download_dir() / r["files"]["txt"]["path"]).read_text(
        encoding="utf-8")


@pytest.mark.parametrize("problem, reason", [
    (requests.ConnectionError("HTTPSConnectionPool(host='github.com', port=443): Max retries exceeded with url: "
                              "/k2-fsa/sherpa-onnx/releases/download/audio-tagging-models/made-up.tar.bz2 (Caused by "
                              "ProxyError('Unable to connect to proxy', OSError('127.0.0.1:9')))"),
     "github.com, where it's kept, couldn't be reached"),
    (OSError(28, "No space left on device"), "it couldn't be saved on this computer"),
])
def test_a_failed_recognizer_download_is_said_plainly(sound_media, fake_job, monkeypatch, speech, problem, reason):
    """The download's own error (addresses, a proxy, a long line that won't wrap on a phone) goes to the log for
    support; the note says what happened in plain words."""
    def fail(*args, **kwargs):
        raise problem

    monkeypatch.setattr(sounds, "tagger_installed", lambda: True)
    monkeypatch.setattr(sounds, "model_ready", lambda: False)
    monkeypatch.setattr(sounds, "ensure_model", fail)
    use_provider(monkeypatch, None)
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="none")
    assert [n for n in r["notes"] if "sound recognizer" in n] == [
        f"The sound recognizer couldn't be downloaded ({reason}), so music and sound effects weren't identified. "
        "Silences and sudden loud sounds were still measured."]
    assert str(problem)[:40] in applog.log_path().read_text(encoding="utf-8")
    assert any(c["label"] == "Silence" for c in r["sounds"])


class ListeningProvider(FakeProvider):
    hears_audio = True

    def __init__(self, decline_with_audio=False):
        super().__init__(batch_frames=4, name="gemini")
        self.decline_with_audio = decline_with_audio
        self.clips: list[bytes] = []
        self.texts: list[str] = []

    def generate(self, system, parts, schema, max_tokens, job=None):
        audio = [v for k, v in parts if k == "audio"]
        if "moments" in schema["properties"]:
            self.clips += audio
            self.texts += [v for k, v in parts if k == "text"]
            if audio and self.decline_with_audio:
                raise vision.Declined("RECITATION")
        return super().generate(system, [p for p in parts if p[0] != "audio"], schema, max_tokens, job)


def test_gemini_hears_each_part(sound_media, fake_job, monkeypatch, speech):
    provider = use_provider(monkeypatch, ListeningProvider())
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="gemini")
    assert len(provider.clips) == len([c for c in provider.calls if c != "summary"]) >= 1
    assert all(len(c) > 500 for c in provider.clips)
    assert any(t.startswith("The sound of this part: 0:00 in this clip is 00:00 in the video.") for t in provider.texts)
    assert not any("didn't hear the sound" in n for n in r["notes"])
    assert any(c["kind"] == "silence" for c in r["sounds"])

    settings.save({"gemini_listen": False})
    provider = use_provider(monkeypatch, ListeningProvider())
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="gemini")
    assert provider.clips == [] and any("didn't hear the sound itself" in n for n in r["notes"])


def test_a_part_refused_with_its_sound_is_described_without_it(sound_media, fake_job, monkeypatch, speech):
    provider = use_provider(monkeypatch, ListeningProvider(decline_with_audio=True))
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="gemini")
    parts = len([c for c in provider.calls if c != "summary"])
    assert parts >= 1 and len(provider.clips) == parts  # each part was tried once with its sound
    assert all(not m["missing"] for m in r["moments"])
    assert any(f"wouldn't take the sound of {parts} part(s)" in n for n in r["notes"])


# --------------------------------------------------------------------------- settings

def test_gemini_listen_setting():
    assert settings.load()["gemini_listen"] is True
    assert settings.save({"gemini_listen": False})["gemini_listen"] is False
    assert settings.save({"gemini_listen": "true"})["gemini_listen"] is True
    with pytest.raises(ValueError, match="on or off"):
        settings.save({"gemini_listen": "maybe"})
    settings.SETTINGS_FILE.write_text('{"gemini_listen": "no"}', encoding="utf-8")
    settings._cache = None
    assert settings.load()["gemini_listen"] is False
    settings.SETTINGS_FILE.write_text('{"gemini_listen": [1]}', encoding="utf-8")
    settings._cache = None
    assert settings.load()["gemini_listen"] is True
    assert settings.public_view()["gemini_listen"] is True


# --------------------------------------------------------------------------- third review: the sound pass

@pytest.fixture
def ffmpeg_runs(monkeypatch):
    """The ffmpeg processes started during the test; any still running at the end are stopped."""
    started = []
    real = subprocess.Popen

    def popen(*args, **kwargs):
        started.append(real(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(subprocess, "Popen", popen)
    yield started
    for proc in started:
        if proc.poll() is None:
            proc.kill()


def _within(seconds, fn):
    """Run fn in a thread: ("returned", value), ("raised", exception), or ("still running", None) after `seconds`."""
    import threading

    out = []

    def go():
        try:
            out.append(("returned", fn()))
        except BaseException as exc:  # noqa: BLE001
            out.append(("raised", exc))

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(seconds)
    return out[0] if out else ("still running", None)


@needs_numpy
@pytest.mark.parametrize("trouble", ["cancel", "error"])
def test_leaving_the_sound_pass_early_stops_ffmpeg(sound_media, fake_job, ffmpeg_runs, trouble):
    from toolkit.jobs import JobCancelled

    class Job(fake_job):
        def update(self, progress=..., stage=None):  # after the first second of a 30 s soundtrack
            if trouble == "error":
                raise RuntimeError("something broke")
            self.cancel()

    how, what = _within(10, lambda: sounds.analyse(str(sound_media["long"]), 30.0, Job(), tag=False))
    assert how == "raised" and isinstance(what, JobCancelled if trouble == "cancel" else RuntimeError)
    assert ffmpeg_runs and all(p.poll() is not None for p in ffmpeg_runs)  # not left stuck on a full pipe


def _install_model(model: bytes, labels: int = 527) -> None:
    d = sounds.model_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / sounds.MODEL_NAME).write_bytes(model)
    rows = ["index,mid,display_name", *(f'{i},/m/{i},"Sound {i}"' for i in range(labels))]
    (d / sounds.LABELS_NAME).write_text("\n".join(rows) + "\n", encoding="utf-8")


class _FakeOnnx:
    """Stands in for onnxruntime: it loads only the model b"the model", and hears "Sound 400" all the time."""

    class SessionOptions:
        pass

    class Input:
        name = "x"

    class InferenceSession:
        def __init__(self, path, opts=None, providers=None):
            with open(path, "rb") as fh:
                if fh.read() != b"the model":
                    raise RuntimeError("[ONNXRuntimeError] : 7 : INVALID_PROTOBUF : Load model failed")

        def get_inputs(self):
            return [_FakeOnnx.Input()]

        def run(self, outputs, feeds):
            p = sounds.np.zeros((len(feeds["x"]), 527), dtype=sounds.np.float32)
            p[:, 400] = 0.9
            return [p]


@needs_numpy
def test_a_recognizer_that_cannot_start_keeps_the_silences_and_loud_sounds(sound_media, fake_job, monkeypatch):
    from toolkit import applog

    class Broken:
        def __init__(self, folder):  # as onnxruntime on Windows without its system files
            raise ImportError("DLL load failed while importing onnxruntime_pybind11_state")

    _install_model(b"the model")
    monkeypatch.setattr(sounds, "MODEL_SHA256", hashlib.sha256(b"the model").hexdigest())
    monkeypatch.setattr(sounds, "tagger_installed", lambda: True)
    monkeypatch.setattr(sounds, "Tagger", Broken)
    levels = sound_media["long"].parent / "levels.mp4"
    r = sounds.analyse(str(levels), 8.0, fake_job())
    assert r["tagged"] is False
    assert r["tag_problem"] == "the sound recognizer couldn't start on this computer (restarting the app may fix it)"
    assert [c["kind"] for c in r["sounds"]] == ["silence", "loud"]
    assert sounds.model_ready()  # its files are fine: nothing to download again
    assert "DLL load failed" in applog.log_path().read_text(encoding="utf-8")  # the details are in the log

    notes: list[str] = []
    cues, tagged = describe._measure_sounds(fake_job(), str(levels), 8.0, notes)
    assert [c["kind"] for c in cues] == ["silence", "loud"] and tagged is False
    assert notes == ["Music and sound effects weren't identified because the sound recognizer couldn't start on "
                     "this computer (restarting the app may fix it). Silences and sudden loud sounds were still "
                     "measured."]


@needs_numpy
@pytest.mark.parametrize("damaged", [None, "model", "labels"])
def test_damaged_recognizer_files_are_removed_to_download_again(sound_media, fake_job, monkeypatch, damaged):
    import sys

    monkeypatch.setitem(sys.modules, "onnxruntime", _FakeOnnx)
    monkeypatch.setattr(sounds, "tagger_installed", lambda: True)
    monkeypatch.setattr(sounds, "MODEL_SHA256", hashlib.sha256(b"the model").hexdigest())
    _install_model(b"the" if damaged == "model" else b"the model", labels=200 if damaged == "labels" else 527)
    r = sounds.analyse(str(sound_media["long"].parent / "levels.mp4"), 8.0, fake_job())
    kinds = [c["kind"] for c in r["sounds"]]
    if damaged is None:  # the stand-in works like the real thing
        assert r["tagged"] is True and r["tag_problem"] is None and "sound" in kinds and sounds.model_ready()
        return
    assert r["tagged"] is False
    assert r["tag_problem"] == "the sound recognizer's files were damaged (they'll be downloaded again next time)"
    assert kinds == ["silence", "loud"]
    assert not sounds.model_ready()  # so the next Describe downloads it again


@needs_numpy
def test_a_recognizer_that_stops_partway_keeps_measuring(tmp_path, fake_job, fake_tagger, monkeypatch, ffmpeg_runs):
    wav = tmp_path / "long.wav"
    _ffmpeg("-f", "lavfi", "-i", "aevalsrc='if(gt(t,68),0,0.03)*sin(2*PI*440*t)':s=16000:d=70", str(wav))
    original, calls = fake_tagger.batch, []

    def batch(self, feats):
        calls.append(len(feats))
        if len(calls) == 2:
            raise RuntimeError("onnxruntime: out of memory")
        return original(self, feats)

    monkeypatch.setattr(fake_tagger, "batch", batch)
    how, r = _within(20, lambda: sounds.analyse(str(wav), 70.0, fake_job()))
    assert how == "returned", r
    assert r["tagged"] is False
    assert r["tag_problem"] == "the sound recognizer stopped partway through (describing the video again may work)"
    assert calls == [32, 32]  # 33 s and 65 s in; then no more
    # Not "Sound 400" for the first half only; the silence in the last 2 s was still measured.
    assert [(c["kind"], c["start"]) for c in r["sounds"]] == [("silence", pytest.approx(68.0, abs=0.15))]


def test_two_videos_getting_the_recognizer_at_once_download_it_once(monkeypatch, fake_job):
    import threading

    import requests

    model = b"fake onnx model"
    body = _tarball({"pkg/model.int8.onnx": model, "pkg/class_labels_indices.csv": b"index,mid,display_name\n"})
    monkeypatch.setattr(sounds, "MODEL_SHA256", hashlib.sha256(model).hexdigest())
    downloading, second_came = threading.Event(), threading.Event()
    asked = []

    class Slow(_FakeResponse):
        def iter_content(self, size):
            yield self.body[:10]
            second_came.wait(5)  # still downloading when the second video asks for it
            yield self.body[10:]

    def get(url, **kw):
        asked.append(url)
        (second_came if len(asked) > 1 else downloading).set()
        return Slow(body)

    class Job(fake_job):
        def update(self, progress=..., stage=None):
            super().update(progress, stage)
            if stage and stage.startswith("Waiting for the sound recognizer"):
                second_came.set()

    monkeypatch.setattr(requests, "get", get)
    jobs, got = [Job(), Job()], {}

    def ensure(i):
        try:
            got[i] = sounds.ensure_model.real(jobs[i])
        except Exception as exc:  # noqa: BLE001
            got[i] = exc

    first = threading.Thread(target=ensure, args=(0,))
    first.start()
    assert downloading.wait(5)
    second = threading.Thread(target=ensure, args=(1,))
    second.start()
    first.join(10)
    second.join(10)
    assert got == {0: sounds.model_dir(), 1: sounds.model_dir()}
    assert len(asked) == 1  # the second video waited for the first one's download
    assert "Waiting for the sound recognizer, which another video is getting…" in jobs[1].stages
    assert sounds.model_ready() and not list(settings.TEMP_DIR.iterdir())


def test_cancel_while_waiting_for_the_other_videos_download(fake_job):
    from toolkit.jobs import JobCancelled

    job = fake_job()
    job.cancel()
    with sounds._model_lock:  # another video is getting it
        how, what = _within(5, lambda: sounds.ensure_model.real(job))
    assert how == "raised" and isinstance(what, JobCancelled)
    assert job.stages == ["Waiting for the sound recognizer, which another video is getting…"]


@pytest.fixture(scope="module")
def shifted_media(sound_media, tmp_path_factory):
    """The levels soundtrack (silence 3-5 s, a bang at 6.5 s) starting 2 s after a 10 s picture, and the usual
    levels video as a .ts file, whose times start at 1.4 s."""
    d = tmp_path_factory.mktemp("shifted")
    folder = sound_media["long"].parent
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=10:s=160x120:r=10", "-itsoffset", "2", "-i", str(folder / "levels.wav"),
            "-map", "0:v", "-map", "1:a", *H264, "-c:a", "aac", str(d / "late.mp4"))
    _ffmpeg("-i", str(folder / "levels.mp4"), "-c", "copy", "-f", "mpegts", str(d / "levels.ts"))
    return {"late": d / "late.mp4", "ts": d / "levels.ts"}


@needs_numpy
def test_sound_that_starts_after_the_picture_keeps_the_videos_times(shifted_media, tmp_path):
    np = sounds.np
    r = sounds.analyse(str(shifted_media["late"]), 10.0, tag=False)
    silences = [(c["start"], c["end"]) for c in r["sounds"] if c["kind"] == "silence"]
    assert silences == [(0.0, pytest.approx(2.0, abs=0.15)), pytest.approx((5.0, 7.0), abs=0.15)]
    assert [c["start"] for c in r["sounds"] if c["kind"] == "loud"] == [pytest.approx(8.4, abs=0.25)]

    # Gemini hears each part's own stretch: the bang is in the part at 8-9.5 s, not in the silent one before.
    mp3 = describe._soundtrack(str(shifted_media["late"]), str(tmp_path))

    def loudest(span):
        clip = describe._audio_clip(mp3, span)
        raw = subprocess.run([ffmpeg_path(), "-v", "error", "-i", "pipe:0", "-ac", "1", "-f", "f32le", "pipe:1"],
                             input=clip or b"", capture_output=True).stdout
        return float(np.abs(np.frombuffer(raw[: len(raw) // 4 * 4], dtype="<f4")).max(initial=0.0))

    assert loudest((8.0, 9.5)) > 0.5
    assert loudest((5.2, 6.8)) < 0.1

    # A .ts file's 1.4 s start is already 0:00 for the frames: no silence is added in front.
    r = sounds.analyse(str(shifted_media["ts"]), 8.0, tag=False)
    assert [(c["kind"], c["start"]) for c in r["sounds"]][:1] == [("silence", pytest.approx(3.0, abs=0.15))]


# --------------------------------------------------------------------------- frames: a fast montage, then one long shot

def _montage_then_one_shot(cuts: int, every: float, interval: float, duration: float) -> list[dict]:
    """The frames extract() finds: the first, one after each cut, then one every `interval` s in the long shot."""
    found = [{"t": 0.0}] + [{"t": k * every + 0.08, "cut": True} for k in range(1, cuts + 1)]
    t = found[-1]["t"] + interval
    while t < duration:
        found.append({"t": round(t, 2)})
        t += interval
    return found


@pytest.mark.parametrize("cuts, every", [(300, 2.0), (147, 1.8)])
def test_a_fast_montage_leaves_the_long_shot_its_frames(cuts, every):
    # 20 minutes at Standard (150 frames): a fast montage, then one long shot (a talking head) to the end.
    p = frames.plan(1200, "standard", cuts)
    found = _montage_then_one_shot(cuts, every, p["interval"], 1200)
    kept = frames.thin(found, p["max_frames"])
    assert len(kept) == p["max_frames"] and kept[0] is found[0] and kept[-1] is found[-1]
    shot = [f for f in found if not f.get("cut") and f["t"] > cuts * every]
    assert len(shot) > 30 and all(any(k is f for k in kept) for f in shot)  # the long shot keeps every frame
    times = [f["t"] for f in kept]
    assert max(b - a for a, b in zip(times, times[1:])) <= p["interval"] + 0.01
    assert sum(1 for f in kept if f.get("cut")) >= p["max_frames"] // 2  # the cuts still get their half


def test_thin_with_odd_frame_lists():
    assert frames.thin([], 5) == []
    one = [{"t": 0.0, "cut": True}]
    assert frames.thin(one, 5) == one
    # a start before 0 (an edit list) puts several frames at 0.0
    clamped = [{"t": 0.0}, {"t": 0.0, "cut": True}, {"t": 0.0}]
    clamped += [{"t": float(t), "cut": t % 2 == 0} for t in range(1, 30)]
    kept = frames.thin(clamped, 6)
    assert len(kept) == 6 and kept[0] is clamped[0] and kept[-1] is clamped[-1]
    assert [f["t"] for f in kept] == sorted(f["t"] for f in kept)


def test_the_notes_say_how_many_cuts_got_a_frame():
    kept = [{"t": 0.0}, {"t": 1.0, "cut": True}, {"t": 2.0, "cut": True}, {"t": 9.0}]
    assert describe._cuts_covered({"cuts": [1.0, 2.0], "found": 9}, kept) == "each cut"
    assert describe._cuts_covered({"cuts": [], "found": 4}, kept) == "each cut"
    assert describe._cuts_covered({"cuts": [1.0, 1.5, 2.0, 3.0], "found": 9}, kept) == "2 of the 4 cuts"
    # without numpy ffmpeg finds the scene changes but doesn't mark them: only "each" when nothing was left out
    assert describe._cuts_covered({"cuts": None, "found": 4}, kept) == "each cut"
    assert describe._cuts_covered({"cuts": None, "found": 9}, kept) == "some of the cuts"


@pytest.fixture(scope="module")
def montage(tmp_path_factory):
    """12 cuts in under 10 s (a new colour every 0.8 s), then one 20-second shot."""
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    out = tmp_path_factory.mktemp("montage") / "montage.mp4"
    colours = ("geq=r='mod(floor(T/0.8)*97,256)':g='mod(floor(T/0.8)*53+40,256)':"
               "b='mod(floor(T/0.8)*151+80,256)'")
    _ffmpeg("-f", "lavfi", "-i", f"color=c=black:s=160x120:r=10:d=9.6,format=rgb24,{colours}",
            "-f", "lavfi", "-i", "testsrc=d=20:s=160x120:r=10",
            "-filter_complex", "[0:v]format=yuv420p[a];[1:v]format=yuv420p[b];[a][b]concat=n=2:v=1[v]",
            "-map", "[v]", *H264, str(out))
    return out


@needs_numpy
def test_more_cuts_than_room_keeps_the_long_shot_and_says_which_cuts_got_a_frame(montage, fake_job, monkeypatch):
    import re

    monkeypatch.setitem(frames.DETAIL_LEVELS, "standard", {**frames.DETAIL_LEVELS["standard"], "max_frames": 10})
    provider = use_provider(monkeypatch, FakeProvider(batch_frames=10))
    r, _, _ = describe_upload(fake_job, montage, provider="claude")
    assert r["frames_used"] == 10 and len(r["cuts"]) >= 10
    shot = [fr["t"] for m in r["moments"] for fr in m["frames"] if fr["t"] > 9.6]
    assert len(shot) >= 4 and max(b - a for a, b in zip([9.6, *shot, 29.6], shot + [29.6])) <= r["frame_interval"] + 0.2
    note = next(n for n in r["notes"] if "got a frame about every" in n)
    m = re.search(r"plus one at (\d+) of the (\d+) cuts\.", note)
    assert m and 0 < int(m.group(1)) < int(m.group(2)) == len(r["cuts"])
    told = f"plus one right after {m.group(1)} of the {m.group(2)} cuts. The other cuts have no frame of their own"
    assert told in provider.contexts[0] and "right after each cut" not in provider.contexts[0]


# --------------------------------------------------------------------------- fourth review: Describe

from test_describe import FRAME_RE  # noqa: E402


class PickyListener(ListeningProvider):
    """A listening AI that turns some requests down: answer(with_sound, frame_numbers) gives "declined", "garbled"
    or None (described)."""

    def __init__(self, answer):
        super().__init__()
        self.answer = answer
        self.requests: list[tuple[bool, list[int]]] = []

    def generate(self, system, parts, schema, max_tokens, job=None):
        if "moments" in schema["properties"]:
            with_sound = any(k == "audio" for k, _ in parts)
            numbers = [int(m.group(1)) for k, v in parts if k == "text" and (m := FRAME_RE.match(v))]
            self.requests.append((with_sound, numbers))
            what = self.answer(with_sound, numbers)
            if what == "declined":
                raise vision.Declined("SAFETY")
            if what == "garbled":
                raise vision.BadOutput("garbled")
        return super().generate(system, parts, schema, max_tokens, job)


def test_a_part_declined_with_and_without_its_sound_is_not_called_described(sound_media, fake_job, monkeypatch,
                                                                             speech):
    provider = use_provider(monkeypatch, PickyListener(lambda with_sound, numbers: "declined"))
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="gemini")
    assert provider.requests == [(True, [1, 2, 3, 4]), (False, [1, 2, 3, 4])]  # with its sound, then without
    assert [m["missing"] for m in r["moments"]] == [True]
    assert any("00:00–00:08 wasn't described: the AI declined it (SAFETY)." in n for n in r["notes"])
    assert not any("wouldn't take the sound" in n for n in r["notes"])  # it wasn't described without it either


def test_a_part_split_in_two_and_described_without_its_sound_counts_once(sound_media, fake_job, monkeypatch, speech):
    def answer(with_sound, numbers):  # the whole part comes back cut off, then each half is turned down
        return ("garbled" if len(numbers) > 2 else "declined") if with_sound else None

    provider = use_provider(monkeypatch, PickyListener(answer))
    r, _, _ = describe_upload(fake_job, sound_media["levels"], provider="gemini")
    assert provider.requests == [(True, [1, 2, 3, 4]), (True, [1, 2]), (False, [1, 2]), (True, [3, 4]),
                                 (False, [3, 4])]
    assert len(r["moments"]) == 4 and not any(m["missing"] for m in r["moments"])
    assert any("wouldn't take the sound of 1 part(s)" in n for n in r["notes"])


def test_markdown_keeps_each_field_in_its_place_and_links_working():
    r = _result(summary={"overview": "A cooking video.\n==="})
    r["moments"][0].update(on_screen_text="CHAPTER 1\n~~~ the beginning ~~~", action="BIG\n---\nsmall",
                           objects="~so cozy~ | ~~SALE~~ | Fish &amp; Chips &copy; | $5-$10",
                           people="www.myshop.com/summer_sale | https://x.com/a_b_c | hello_jane@gmail.com")
    md = describe.to_text(r, markdown=True)
    timeline = md.split("## Timeline\n", 1)[1].splitlines()
    assert all(not line or line.startswith(("### ", "- **")) for line in timeline)  # nothing spilled out of a moment
    assert "- **On-screen text:** CHAPTER 1 / \\~\\~\\~ the beginning \\~\\~\\~\n" in md
    assert "- **What happens:** BIG / --- / small\n" in md
    assert "\\~so cozy\\~ \\| \\~\\~SALE\\~\\~ \\| Fish \\&amp; Chips \\&copy; \\| \\$5-\\$10" in md
    # Viewers link these by themselves; a backslash in one would show and break the link.
    assert "- **People:** www.myshop.com/summer_sale \\| https://x.com/a_b_c \\| hello_jane@gmail.com\n" in md
    assert "## Summary\nA cooking video. / ===\n" in md  # not a heading
    assert describe._md("---") == "\\---" and describe._md("===") == "\\===" and describe._md(None) == ""
    assert describe._md("awww._so_") == "awww.\\_so\\_"  # not a link in the middle of a word: no italics
    assert describe._md("詳しくはhttps://x.com/a_b") == "詳しくはhttps://x.com/a_b"
    plain = describe.to_text(r)
    assert "On-screen text: CHAPTER 1\n~~~ the beginning ~~~" in plain  # the .txt keeps the lines as they are


def test_speech_in_languages_written_without_spaces_is_shared_out_by_time():
    def said(segments, bounds=((0, 2.9), (2.9, 5), (5, 8), (8, 12))):
        moments = [{"start": a, "end": b} for a, b in bounds]
        describe._attach_speech(moments, segments)
        return [m["speech"] for m in moments]

    line = "今日はとても良い天気ですね、みんなで公園に行きましょう"
    assert said([{"start": 2.8, "end": 11.0, "text": line}]) == [
        "", "今日はとても良…", "…い天気ですね、みんな…", "…で公園に行きましょう"]
    line = "今天天气很好，我们一起去公园吧"
    pieces = said([{"start": 2.8, "end": 11.0, "text": line}])
    assert pieces[0] == "" and all(pieces[1:]) and "".join(p.strip("…") for p in pieces) == line
    assert said([{"start": 4.9, "end": 6.0, "text": "Yeah."}]) == ["", "", "Yeah.", ""]  # where most of it is
    assert said([{"start": 6.0, "end": 6.0, "text": "嗯"}, {"start": 20, "end": 21, "text": "あ"}]) == [
        "", "", "嗯", "あ"]  # no length: where it starts; after the last moment: in the last one
    # Thai and Khmer marks stay on their letter; a word in another alphabet stays whole; nothing is lost
    assert describe._speech_tokens("ดีมาก") == ["ดี", "ม", "า", "ก"]
    assert describe._speech_tokens("សួស្តី") == ["សួ", "ស្តី"]
    assert describe._speech_tokens("今日はYouTubeで") == ["今", "日", "は", "YouTube", "で"]
    assert "".join(describe._speech_tokens(" a  b 今日")) == " a  b 今日" and describe._speech_tokens("") == []


def test_summary_lists_sent_as_text_or_one_entry_are_not_read_letter_by_letter():
    s = describe._clean_summary({"overview": "o", "items": "a red mug, laptop\nNike shoes",
                                 "people": "Person A: man in a hoodie; : ",
                                 "key_moments": {"time": "0:05", "what": "mug"}, "b_roll": True})
    assert [i["item"] for i in s["items"]] == ["a red mug, laptop", "Nike shoes"]
    assert s["people"] == [{"label": "Person A", "description": "man in a hoodie"}]
    assert s["key_moments"] == [{"time": 5.0, "what": "mug"}] and s["b_roll"] == []
    s = describe._clean_summary({"overview": "o", "people": [":", " : x"], "items": 5})
    assert s["people"] == [] and s["items"] == []
    # nothing usable in the summary's people: the people seen in the moments are listed, not "- : "
    text = describe.to_text(_result(summary=s, people=[{"label": "Person B", "description": "grey hoodie"}]))
    assert "PEOPLE\n- Person B: grey hoodie\n" in text and "- : " not in text
    ctx = describe._Context()
    ctx.add_people("Person A: man; Person B: woman")
    ctx.add_people(True)
    assert ctx.people == {"Person A": "man", "Person B": "woman"}


# --------------------------------------------------------------------------- review 3 (#8): links with one stream

import contextlib  # noqa: E402

from toolkit import ytdlp_utils  # noqa: E402


@pytest.fixture(scope="module")
def streams(tmp_path_factory):
    """Formats like a site's separate streams: a silent video and the sound, each a file of its own."""
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    d = tmp_path_factory.mktemp("streams")
    _ffmpeg("-f", "lavfi", "-i", "testsrc=d=2:s=160x120:r=10", *H264, str(d / "video.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:a", "aac", str(d / "audio.m4a"))
    return {"video": {"format_id": "v", "url": (d / "video.mp4").as_uri(), "ext": "mp4", "vcodec": "avc1.4d400c",
                      "acodec": "none"},
            "audio": {"format_id": "a", "url": (d / "audio.m4a").as_uri(), "ext": "m4a", "vcodec": "none",
                      "acodec": "mp4a.40.2"}}


def _link_with(monkeypatch, formats: list[dict]) -> None:
    """Any link offers just `formats`. yt-dlp's choice between them, the download and the progress hooks are real."""
    real_make_ydl = ytdlp_utils.make_ydl

    @contextlib.contextmanager
    def make_ydl(extra=None, cookies=True):
        with real_make_ydl({**(extra or {}), "enable_file_urls": True}, cookies) as ydl:
            def extract_info(url, download=True, **kwargs):
                info = {"id": "clip", "title": "Clip", "extractor": "generic", "extractor_key": "Generic",
                        "webpage_url": url, "formats": [dict(f) for f in formats]}
                return ydl.process_ie_result(info, download=download)

            ydl.extract_info = extract_info
            yield ydl

    monkeypatch.setattr(ytdlp_utils, "make_ydl", make_ydl)


def _bar_while_downloading(job) -> list[tuple[float, str]]:
    """(where the bar is, what it says) each time it shows how much is downloaded; filled in as the job runs."""
    seen: list[tuple[float, str]] = []
    update = job.update

    def noting(progress=..., stage=None):
        update(progress, stage)
        if stage and "%" in stage:
            seen.append((job.progress, stage.split("…")[0]))

    job.update = noting
    return seen


@pytest.mark.parametrize("parts, ends", [
    (["video"], {"Downloading video": 0.95}),  # a silent clip (Imgur, a Reddit post without sound)
    (["audio"], {"Downloading audio": 0.95}),  # only the sound (SoundCloud, a link straight to an .m4a)
    (["video", "audio"], {"Downloading video": 0.87, "Downloading audio": 0.95}),  # joined afterwards
])
def test_download_bar_goes_the_whole_way_once_for_one_stream_or_two(streams, fake_job, monkeypatch, parts, ends):
    _link_with(monkeypatch, [streams[p] for p in parts])
    job = fake_job("https://example.com/clip", {"quality": "best"})
    seen = _bar_while_downloading(job)
    downloader.run(job)
    bar = [at for at, _ in seen]
    assert bar[0] < 0.2 and bar == sorted(bar)
    assert {what: at for at, what in seen} == pytest.approx(ends, abs=0.001)  # where each file ends


@pytest.mark.parametrize("parts, ends", [  # Describe's download fills 0.02-0.25 of its bar
    (["video"], {"Downloading the video": 0.25}),
    (["audio"], {"Downloading the audio": 0.25}),
    (["video", "audio"], {"Downloading the video": 0.2155, "Downloading the audio": 0.25}),
])
def test_describe_download_bar_goes_the_whole_way_once_for_one_stream_or_two(streams, fake_job, monkeypatch,
                                                                             tmp_path, parts, ends):
    _link_with(monkeypatch, [streams[p] for p in parts])
    job = fake_job("https://example.com/clip")
    seen = _bar_while_downloading(job)
    describe._download(job, "https://example.com/clip", str(tmp_path), "English", True)
    bar = [at for at, _ in seen]
    assert bar[0] < 0.1 and bar == sorted(bar)
    assert {what: at for at, what in seen} == pytest.approx(ends, abs=0.001)


def test_only_the_two_halves_of_a_split_download_count_as_split():
    def hook(filename, format_id="137"):
        return {"status": "downloading", "filename": filename, "info_dict": {"format_id": format_id, "ext": "mp4"}}

    assert downloader.split_stream(hook("/d/u - clip [x].f137.mp4"))
    assert downloader.split_stream(hook("C:\\Videos\\clip [x].fhls-720p__main_.mp4", "hls-720p__main_"))
    assert not downloader.split_stream(hook("/d/u - clip [x].mp4"))  # one file: a silent clip, a song
    assert not downloader.split_stream(hook("/d/u - a.f137.b [x].mp4"))  # only right before the extension
    assert not downloader.split_stream(hook("/d/u - clip [x].mp4", "137+140"))  # ffmpeg fetching both at once
    assert not downloader.split_stream(hook("/d/video.f.mp4", None)) and not downloader.split_stream({})


# --------------------------------------------------------------------------- the video's clock everywhere (#4)

@pytest.fixture(scope="module")
def late_sound(sound_media, tmp_path_factory):
    """Sound starting 2 s after a 10 s picture: the levels soundtrack (silence 3-5 s, a bang at 6.5 s) in a .ts
    and an .mpg file, where ffmpeg counts from the first stream it reads, and a quiet start then a voice-like
    tone from 4 s (6 s in the video) in an .mp4."""
    d = tmp_path_factory.mktemp("late_sound")
    wav = str(sound_media["long"].parent / "levels.wav")

    def picture(fps):
        return ["-f", "lavfi", "-i", f"testsrc=d=10:s=160x120:r={fps}", "-itsoffset", "2"]

    _ffmpeg(*picture(10), "-i", wav, "-map", "0:v", "-map", "1:a", *H264, "-c:a", "aac", "-f", "mpegts",
            str(d / "late.ts"))
    _ffmpeg(*picture(25), "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "mpeg2video", "-c:a", "mp2",
            "-f", "mpeg", str(d / "late.mpg"))
    voice = "aevalsrc='if(lt(t,4),0.01,0.3)*sin(2*PI*300*t)':s=16000:d=8"
    _ffmpeg(*picture(10), "-f", "lavfi", "-i", voice, "-map", "0:v", "-map", "1:a", *H264, "-c:a", "aac",
            str(d / "speaks_late.mp4"))
    return {p.name: str(p) for p in d.iterdir()}


def _first_sound_above(samples, level: float) -> float:
    return float(sounds.np.nonzero(sounds.np.abs(samples) > level)[0][0]) / 16000


def _samples_of(mp3: str):
    raw = subprocess.run([ffmpeg_path(), "-v", "error", "-i", mp3, "-ac", "1", "-ar", "16000", "-f", "f32le",
                          "pipe:1"], capture_output=True, check=True).stdout
    return sounds.np.frombuffer(raw[: len(raw) // 4 * 4], dtype="<f4")


@needs_numpy
@pytest.mark.parametrize("name", ["late.ts", "late.mpg"])
def test_late_sound_in_ts_and_mpg_files_keeps_the_videos_times(late_sound, tmp_path, name):
    path = late_sound[name]
    assert sounds.keep_video_clock(path)  # the picture is read along: its start is the video's 0:00
    r = sounds.analyse(path, 10.0, tag=False)
    near = lambda t: pytest.approx(t, abs=0.15)  # noqa: E731
    assert [(c["kind"], c["start"], c["end"]) for c in r["sounds"]] == [
        ("silence", 0.0, near(2.0)), ("silence", near(5.0), near(7.0)), ("loud", near(8.2), near(8.7))]
    # Gemini's soundtrack and both kinds of AI transcription hear the bang at 8.5 s of the video too.
    gemini = _samples_of(describe._soundtrack(path, str(tmp_path)))
    api = _samples_of(whisper_engine.compress_for_api(path, str(tmp_path))[0])
    for samples in (gemini, api, whisper_engine._samples(path)):
        assert _first_sound_above(samples, 0.5) == pytest.approx(8.5, abs=0.1)


@needs_numpy
def test_the_transcript_of_late_sound_uses_the_videos_clock_like_the_sound_cues(late_sound, fake_job, monkeypatch,
                                                                                tmp_path):
    from types import SimpleNamespace

    class Model:  # stands in for faster-whisper: one line, starting a moment before the voice as Whisper's do
        def transcribe(self, audio, task, vad_filter, beam_size):
            start = _first_sound_above(audio, 0.15) - 0.1
            line = SimpleNamespace(start=start, end=start + 1.5, text=" Hello there.")
            return iter([line]), SimpleNamespace(duration=len(audio) / 16000, language="en")

    monkeypatch.setattr(whisper_engine, "local_available", lambda: True)
    monkeypatch.setattr(whisper_engine, "_get_model", lambda name: Model())
    path = late_sound["speaks_late.mp4"]
    assert sounds.keep_video_clock(path) == []  # an .mp4 counts from the file's start already: nothing more to read
    r = whisper_engine.transcribe(path, job=fake_job())
    assert r["segments"][0]["start"] == pytest.approx(5.9, abs=0.05) and r["duration"] == pytest.approx(10.0, abs=0.1)
    api = _samples_of(whisper_engine.compress_for_api(path, str(tmp_path))[0])
    assert _first_sound_above(api, 0.15) == pytest.approx(6.0, abs=0.05)  # the Groq / OpenAI engines: same clock

    # The levels hear the voice start as a sudden loud sound; with the transcript on the same clock it is known
    # to be someone starting to speak, and goes.
    cues = sounds.analyse(path, 10.0, tag=False)["sounds"]
    assert [c["start"] for c in cues if c["kind"] == "loud"] == [pytest.approx(5.7, abs=0.15)]
    assert [c["kind"] for c in sounds.name_hits(cues, [s["start"] for s in r["segments"]])] == ["silence"]


@needs_numpy
def test_whisper_on_this_computer_stops_reading_the_sound_on_cancel(sound_media, fake_job, ffmpeg_runs):
    from toolkit.jobs import JobCancelled

    job = fake_job()
    job.cancel()
    how, what = _within(10, lambda: whisper_engine._samples(str(sound_media["long"]), job))
    assert how == "raised" and isinstance(what, JobCancelled)
    assert ffmpeg_runs and all(p.poll() is not None for p in ffmpeg_runs)  # not left stuck on a full pipe
    with pytest.raises(ToolkitError, match="The sound in this file couldn't be read"):
        whisper_engine._samples(str(sound_media["silent_film"]))


@needs_numpy
def test_sound_starting_after_a_silence_is_not_a_sudden_loud_sound_a_second_later():
    # Sound that starts 2 s in (as late sound is padded): a quieter block as it comes in, then a steady tone.
    # Half of the 2 s before 3 s is silence and half is the tone; that's not the tone jumping up.
    assert [c["kind"] for c in sounds.level_cues([-120.0] * 19 + [-42.9] + [-21.0] * 40)] == ["silence"]
    # A bang a second after a short pause in speech still counts.
    speech = [-25.0, -22.0, -28.0, -24.0] * 5
    levels = speech * 2 + [-120.0] * 5 + speech[:10] + [-5.0] * 3 + speech
    assert [c["start"] for c in sounds.level_cues(levels) if c["kind"] == "loud"] == [pytest.approx(5.2, abs=0.11)]


def test_md_links_only_where_markdown_links_them_and_stays_fast():
    import time as _time
    # "www." right after other text isn't a link in Markdown, so its underscores are escaped.
    assert describe._md("Shop:www.shop.com/_sale_ now") == "Shop:www.shop.com/\\_sale\\_ now"
    # A real link and an email stay untouched.
    assert describe._md("see https://a.com/x_y_z and me_x@mail.com") == "see https://a.com/x_y_z and me_x@mail.com"
    assert describe._md("go to www.a.com/x_y") == "go to www.a.com/x_y"
    # A long run of text with no spaces doesn't take long.
    start = _time.perf_counter()
    describe._md("字" * 20000)
    assert _time.perf_counter() - start < 0.5

