"""Round 3, the server part: paragraphs with times (captions.to_paragraphs), every finished transcript kept in
"<download folder>/Transcripts" (transcripts.save_result, run in the job by server._and_save), what's said in a
description (describe's transcript part) and the Earlier transcripts / Earlier descriptions lists (/api/history).
Offline: stand-in jobs, made-up results and files written here."""

from __future__ import annotations

import asyncio
import datetime as dt
import errno
import itertools
import json
import os
import random
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from toolkit import applog, captions, describe, reddit, server, settings, transcripts, uploads, whisper_engine
from toolkit.errors import ToolkitError
from toolkit.ytdlp_utils import ffmpeg_path

H = {"X-Toolkit": "1"}
VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
WINDOWS_REFUSES = set('<>:"/\\|?*')
LINES = [
    {"start": 0.0, "end": 2.9, "text": "Have you ever wondered why bees build hexagons?"},
    {"start": 3.0, "end": 5.9, "text": "It turns out the answer is efficiency ."},
    {"start": 6.0, "end": 8.9, "text": "Hexagons use the least wax."},
    {"start": 30.0, "end": 33.0, "text": "After a long pause , a new part starts."},
]


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


def poll(client, job_id, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs?ids={job_id}").json()["jobs"][0]
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.02)
    raise AssertionError("job didn't finish")


def result_for(url=VIDEO, title="Why bees build hexagons", author="Curious Nature", lines=LINES, **meta):
    return transcripts.build_result(url, "youtube" if url and "youtu" in url else "other",
                                    {"title": title, "author": author, "duration": 33,
                                     "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg", **meta},
                                    captions.clean_segments([dict(seg) for seg in lines]),
                                    "YouTube captions (added by the creator)", "en")


def transcripts_dir() -> Path:
    return settings.download_dir() / "Transcripts"


def saved_names() -> list[str]:
    folder = transcripts_dir()
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


# =============================================================================== 1. paragraphs with times

def old_to_plain_text(segments):
    """captions.to_plain_text as it was before round 3, word for word: the new one must give exactly the same."""
    paragraphs, current, length, prev_end = [], [], 0, None
    for seg in segments:
        gap = (seg["start"] - prev_end) if prev_end is not None else 0
        if current and ((gap >= 2.5 and captions._ends_sentence(current[-1])) or gap >= 6
                        or (length >= 550 and captions._ends_sentence(current[-1])) or length >= 1100):
            paragraphs.append(" ".join(current))
            current, length = [], 0
        current.append(seg["text"])
        length += len(seg["text"]) + 1
        prev_end = seg["end"]
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", p)).strip() for p in paragraphs)


ROLLING_VTT = """WEBVTT

00:00:00.000 --> 00:00:02.000 align:start position:0%
so<00:00:00.500><c> today</c><00:00:01.000><c> we're</c>

00:00:02.010 --> 00:00:04.000 align:start position:0%
so today we're
talking<00:00:02.500><c> about</c><00:00:03.000><c> bees</c>
"""
# The inputs the existing tests use (tests/test_captions.py, tests/test_review_fixes.py), and what they give
EXISTING_INPUTS = [
    ([{"start": 0, "end": 1, "text": "First sentence ."}, {"start": 1, "end": 2, "text": "Still first paragraph."},
      {"start": 5, "end": 6, "text": "New paragraph after a pause ,"}, {"start": 6, "end": 7, "text": "continues"}],
     "First sentence. Still first paragraph.\n\nNew paragraph after a pause, continues"),
    (captions.parse_srt("1\n00:00:01,000 --> 00:00:02,000\nThe year was\n\n2\n00:00:02,000 --> 00:00:03,000\n"
                        "1969 and we landed\n"), "The year was 1969 and we landed"),
    (captions.parse_vtt(ROLLING_VTT), "so today we're talking about bees"),
    ([], ""),
]


@pytest.mark.parametrize("segments, expected", EXISTING_INPUTS)
def test_plain_text_is_unchanged_on_the_existing_inputs(segments, expected):
    assert captions.to_plain_text(segments) == old_to_plain_text(segments) == expected
    assert "\n\n".join(p["text"] for p in captions.to_paragraphs(segments)) == expected


def test_plain_text_is_unchanged_on_many_made_up_inputs():
    """Pauses at and around each rule (2.5 s after a sentence, 6 s, 550 and 1100 characters), stray spaces before
    punctuation, quotes and lines that are only a space: the same text as before, every time."""
    rnd = random.Random(3)
    words = ["hello", "world.", "why", "bees?", "ok,", "so", " ", "", "it's", "done!", "…", '"quoted."', "end.”",
             "a ,", "b .", "x" * 40]
    for _ in range(4000):
        t, segments = 0.0, []
        for _ in range(rnd.randint(0, 50)):
            t += rnd.choice([0, 0.5, 1, 2.4, 2.5, 3, 5.9, 6, 7, -1])
            segments.append({"start": t, "end": t + rnd.choice([0, 1, 2.5]),
                             "text": " ".join(rnd.choice(words) for _ in range(rnd.randint(1, 30)))})
        plain = captions.to_plain_text(segments)
        assert plain == old_to_plain_text(segments)
        paragraphs = captions.to_paragraphs(segments)
        assert [p["text"] for p in paragraphs] == [p for p in plain.split("\n\n") if p]
        assert all(p["text"] and p["start"] <= p["end"] for p in paragraphs)


def test_paragraphs_have_the_time_they_start_and_end():
    lines = captions.clean_segments([dict(seg) for seg in LINES])
    assert captions.to_paragraphs(lines) == [
        {"start": 0.0, "end": 8.9, "text": "Have you ever wondered why bees build hexagons? It turns out the answer "
                                           "is efficiency. Hexagons use the least wax."},
        {"start": 30.0, "end": 33.0, "text": "After a long pause, a new part starts."}]
    # A long run of talk without a pause is still cut into paragraphs (at a sentence end after ~550 characters)
    talk = [{"start": i * 2.0, "end": i * 2.0 + 2, "text": f"Sentence number {i} is right here."} for i in range(60)]
    paragraphs = captions.to_paragraphs(talk)
    assert len(paragraphs) > 2 and paragraphs[0]["start"] == 0.0
    assert all(a["end"] <= b["start"] for a, b in itertools.pairwise(paragraphs))
    assert paragraphs[-1]["end"] == 120.0
    # Only spaces: no paragraph (the plain text keeps what it always gave)
    assert captions.to_paragraphs([{"start": 0, "end": 1, "text": " "}]) == []


def test_transcript_results_have_paragraphs_only_with_timed_lines():
    r = result_for()
    assert r["paragraphs"] == captions.to_paragraphs(r["segments"])
    assert r["text"] == "\n\n".join(p["text"] for p in r["paragraphs"])
    assert list(r).index("paragraphs") == list(r).index("text") + 1
    untimed = transcripts.build_result(VIDEO, "youtube", {"title": "T"}, [], "Reddit post", None, text="Just words.")
    assert "paragraphs" not in untimed and untimed["text"] == "Just words."


def reddit_thread(is_video=False):
    post = {**reddit.post_fields({"secure_media": {"reddit_video": {"hls_url": "https://v.redd.it/x/HLS.m3u8",
                                                                     "has_audio": True}}} if is_video else {}),
            "id": "1abcde", "title": "What's a fact that sounds fake but is true?", "body": "Mine: bees make hexagons.",
            "author": "someone", "subreddit": "AskReddit", "is_video": is_video, "score": 12000, "num_comments": 3,
            "permalink": "https://www.reddit.com/r/AskReddit/comments/1abcde/whats_a_fact/", "created": 1_760_000_000}
    return {"post": post, "comments": [{"author": "replier", "score": 50, "body": "Octopuses have three hearts.",
                                        "replies": []}]}


def reddit_result(monkeypatch, fake_job, is_video=False):
    monkeypatch.setattr(reddit, "fetch_thread", lambda url, comment_limit=20, job=None: reddit_thread(is_video))
    monkeypatch.setattr(reddit, "_client", None)
    monkeypatch.setattr(transcripts, "media_transcript", lambda job, url, *a, **k: result_for(url, "The video"))
    return transcripts.run(fake_job("https://www.reddit.com/r/AskReddit/comments/1abcde/whats_a_fact/"))


def test_reddit_results_have_the_videos_paragraphs_under_the_thread(monkeypatch, fake_job):
    text_only = reddit_result(monkeypatch, fake_job)
    assert "paragraphs" not in text_only and "Octopuses have three hearts." in text_only["text"]
    video = reddit_result(monkeypatch, fake_job, is_video=True)
    assert video["paragraphs"] == captions.to_paragraphs(video["segments"]) and video["paragraphs"][0]["start"] == 0.0
    assert video["text"].startswith("What's a fact") and "──────── Video transcript ────────" in video["text"]
    assert video["text"].endswith("\n\n".join(p["text"] for p in video["paragraphs"]))


# =============================================================================== 2. every transcript is saved

def test_a_transcript_is_saved_as_txt_and_json(isolated_data):
    r = transcripts.save_result(result_for())
    stem = "Curious Nature - Why bees build hexagons [dQw4w9WgXcQ]"
    assert saved_names() == [f"{stem}.json", f"{stem}.txt"]
    saved = r["saved"]
    assert set(saved) == {"folder", "folder_path", "txt", "json", "saved_at"}
    assert saved["folder"] == saved["txt"]["path"] == f"Transcripts/{stem}.txt"
    assert saved["folder_path"] == str(transcripts_dir().resolve())
    for key, ext in (("txt", ".txt"), ("json", ".json")):
        entry, path = saved[key], transcripts_dir() / f"{stem}{ext}"
        assert entry["name"] == f"{stem}{ext}" and entry["path"] == f"Transcripts/{stem}{ext}"
        assert entry["url"] == "/api/files/" + quote(entry["path"]) and entry["size"] == path.stat().st_size
    when = dt.datetime.fromisoformat(saved["saved_at"])
    assert when.tzinfo is not None and abs(time.time() - when.timestamp()) < 60
    # The .txt: what the card's .txt button saves (title, link, details, source, then the text)
    assert (transcripts_dir() / f"{stem}.txt").read_text(encoding="utf-8") == (
        "Why bees build hexagons\n" + VIDEO + "\nCurious Nature · YouTube · 0:33 · 28 words · 51 words a minute\n"
        "Source: YouTube captions (added by the creator)\n\n" + r["text"])
    # The .json: the whole result, saved part and all (its own size is only known once it's written)
    on_disk = json.loads((transcripts_dir() / f"{stem}.json").read_text(encoding="utf-8"))
    assert on_disk == {**r, "saved": {**saved, "json": {**saved["json"], "size": None}}}
    assert on_disk["paragraphs"] == r["paragraphs"] and on_disk["segments"] == r["segments"]


def test_same_video_again_gets_a_number(isolated_data):
    stem = "Curious Nature - Why bees build hexagons [dQw4w9WgXcQ]"
    names = [transcripts.save_result(result_for())["saved"]["txt"]["name"] for _ in range(3)]
    assert names == [f"{stem}.txt", f"{stem} (2).txt", f"{stem} (3).txt"]
    # A file of the user's own with the next name is never written over; a .txt without its .json is skipped too
    (transcripts_dir() / f"{stem} (4).txt").write_text("my own notes", encoding="utf-8")
    (transcripts_dir() / f"{stem} (5).json").write_text("{}", encoding="utf-8")
    assert transcripts.save_result(result_for())["saved"]["txt"]["name"] == f"{stem} (6).txt"
    assert (transcripts_dir() / f"{stem} (4).txt").read_text(encoding="utf-8") == "my own notes"
    assert not (transcripts_dir() / f"{stem} (4).json").exists()


def test_two_jobs_saving_one_video_at_once_get_their_own_files(isolated_data):
    results = [result_for() for _ in range(8)]
    threads = [threading.Thread(target=transcripts.save_result, args=(r,)) for r in results]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    names = {r["saved"]["json"]["name"] for r in results}
    assert len(names) == 8 and len(saved_names()) == 16
    for r in results:
        assert json.loads((transcripts_dir() / r["saved"]["json"]["name"]).read_text(encoding="utf-8"))["title"]


def assert_safe_name(name: str):
    stem = name.rsplit(".", 1)[0]
    assert not WINDOWS_REFUSES & set(name) and not any(ord(ch) < 32 for ch in name), name
    assert stem.split(".")[0].rstrip(" ").lower() not in RESERVED, name
    assert stem == stem.strip(" .") and name.strip() == name, name
    assert len(name.encode("utf-8")) <= 255, name


def test_names_windows_refuses_or_keeps_for_itself(isolated_data):
    odd = transcripts.save_result(result_for(title='What? <A> "big" | small: 1/2 \\ star*', author="AC/DC"))
    assert odd["saved"]["txt"]["name"] == "AC_DC - What_ _A_ _big_ _ small_ 1_2 _ star_ [dQw4w9WgXcQ].txt"
    for title in ("CON", "nul", "COM1", "lpt9", "Aux.txt", "CON . . . . . . . . . . . . . . . . . . . . . . x"):
        # No channel and no video id (a site of its own, or a file from the computer): only the title is left
        r = transcripts.save_result(transcripts.build_result(None, "upload", {"title": title}, LINES, "Whisper", "en"))
        assert_safe_name(r["saved"]["txt"]["name"])
        assert r["saved"]["txt"]["name"].startswith("_")
    # With a channel or an id, the name isn't one Windows keeps: left as it is
    assert transcripts.save_result(result_for(title="NUL", author="PRN"))["saved"]["txt"]["name"] == \
        "PRN - NUL [dQw4w9WgXcQ].txt"
    assert all(path.parent == transcripts_dir() for path in transcripts_dir().iterdir())


def test_names_never_lead_out_of_the_transcripts_folder(isolated_data):
    for title, author in (("../../escape", "..\\..\\up"), ("/etc/passwd", "~"), ("..", ".."), ("", None)):
        r = transcripts.save_result(result_for(title=title, author=author))
        name = r["saved"]["txt"]["name"]
        assert_safe_name(name) and r["saved"]["txt"]["path"] == f"Transcripts/{name}"
    assert sorted(p.parent for p in settings.download_dir().rglob("*.txt")) == [transcripts_dir()] * 4
    assert [n for n in saved_names() if n.startswith("Untitled")] == ["Untitled [dQw4w9WgXcQ].json",
                                                                      "Untitled [dQw4w9WgXcQ].txt"]


LONG_TITLE, LONG_CHANNEL = "The longest title anyone ever wrote " * 20, "A channel with a very long name indeed " * 5


def test_very_long_titles_fit_in_a_windows_path(isolated_data):
    names = []
    for _ in range(3):  # the same again: " (2)" and " (3)" still fit
        r = transcripts.save_result(result_for(title=LONG_TITLE, author=LONG_CHANNEL))
        for key in ("txt", "json"):
            full = os.path.abspath(transcripts_dir() / r["saved"][key]["name"])
            assert len(full) < 240 and Path(full).is_file(), (len(full), full)
            assert_safe_name(r["saved"][key]["name"])
        names.append(r["saved"]["txt"]["name"])
    # The channel is cut at 50 characters, then the title as far as it fits, and the id stays
    assert names[0].startswith("A channel with a very long name indeed A channel w - The longest title anyone ever")
    assert names[1:] == [names[0].replace("].txt", "] (2).txt"), names[0].replace("].txt", "] (3).txt")]
    assert names[0].endswith("[dQw4w9WgXcQ].txt")


@pytest.mark.parametrize("depth", [3, 5, 6, 8])
def test_a_very_deep_download_folder_still_gets_short_enough_names(isolated_data, tmp_path, depth):
    """Room for less than a few words of title: the id goes first, then the title is cut short."""
    deep = tmp_path.joinpath(*["a long folder name"] * depth) / "Social Toolkit"
    settings.save({"download_dir": str(deep)})
    folder = len(os.path.abspath(deep / "Transcripts"))
    for _ in range(2):
        r = transcripts.save_result(result_for(title=LONG_TITLE, author=LONG_CHANNEL))
        for key in ("txt", "json"):
            name = r["saved"][key]["name"]
            assert_safe_name(name) and (transcripts_dir() / name).is_file()
            assert name.startswith(LONG_CHANNEL[:transcripts.MIN_NAME])
            if folder <= 239 - 1 - len(" (99).json") - transcripts.MIN_NAME:
                assert len(os.path.abspath(transcripts_dir() / name)) < 240, (folder, name)
            else:  # a folder this deep leaves room for nothing: the shortest name that says what it is
                assert len(name.split(" (")[0].rsplit(".", 1)[0]) == transcripts.MIN_NAME, name


def test_emoji_titles_stay_within_what_disks_allow(isolated_data):
    r = transcripts.save_result(result_for(title="POV: you learn why bees love hexagons " + "🐝" * 120,
                                           author="@nature.facts 🌿"))
    name = r["saved"]["txt"]["name"]
    assert_safe_name(name) and "🐝" in name and "🌿" in name and name.endswith(" [dQw4w9WgXcQ].txt")
    assert len(name.encode("utf-8")) <= transcripts.NAME_BYTES + len(" [dQw4w9WgXcQ].txt")
    assert (transcripts_dir() / name).read_text(encoding="utf-8").startswith("POV: you learn why bees love")


def full_disk(after_bytes=None):
    """open() for transcripts.py on a disk that's full (from the first write, or after some bytes)."""
    real_open = open

    def fake_open(path, mode="r", *args, **kwargs):
        fh = real_open(path, mode, *args, **kwargs)
        if "x" not in mode and "w" not in mode:
            return fh

        class Full:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                fh.close()
                return False

            def write(self, data):
                if after_bytes is None:
                    raise OSError(errno.ENOSPC, "No space left on device")
                fh.write(data[:after_bytes])
                raise OSError(errno.ENOSPC, "No space left on device")

        return Full()
    return fake_open


def test_a_full_disk_never_fails_the_transcript(isolated_data, monkeypatch):
    monkeypatch.setattr(transcripts, "open", full_disk(after_bytes=10), raising=False)
    r = transcripts.save_result(result_for())
    assert "saved" not in r and r["text"] and r["paragraphs"]
    assert r["notes"] == [("Your disk is full, so this transcript wasn't saved in your Transcripts folder. Free some "
                           "space, or press .txt to keep a copy.")]
    assert saved_names() == []  # the half-written file is gone
    assert "couldn't be saved" in applog.log_path().read_text(encoding="utf-8")


def test_a_full_disk_while_writing_the_json_leaves_nothing_half_done(isolated_data, monkeypatch):
    real = Path.write_text

    def fail(self, *args, **kwargs):
        if self.suffix == ".json":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail)
    r = transcripts.save_result(result_for())
    assert "saved" not in r and "Your disk is full" in r["notes"][0] and saved_names() == []


@pytest.mark.parametrize("problem, note", [
    (PermissionError(errno.EACCES, "Permission denied"), ("Social Toolkit isn't allowed to save in your download "
     "folder, so this transcript wasn't saved in your Transcripts folder. Choose another download folder in "
     "Settings, or press .txt to keep a copy.")),
    (OSError(errno.EROFS, "Read-only file system"), "Social Toolkit isn't allowed to save in your download folder"),
    (FileNotFoundError(errno.ENOENT, "No such file or directory"), ("Your download folder can't be used right now "
     "(is its drive connected?), so this transcript wasn't saved in your Transcripts folder. Press .txt to keep a "
     "copy.")),
    (RuntimeError("something odd"), ("Something went wrong on this computer, so this transcript wasn't saved in your "
     "Transcripts folder. Press .txt to keep a copy.")),
])
def test_a_folder_that_cant_be_written_is_a_note(isolated_data, monkeypatch, problem, note):
    def refuse():
        raise problem

    monkeypatch.setattr(settings, "download_dir", refuse)
    r = result_for()
    r["notes"] = ["An earlier note."]
    assert transcripts.save_result(r) is r and "saved" not in r
    assert r["notes"][0] == "An earlier note." and r["notes"][1].startswith(note) and len(r["notes"]) == 2


def test_a_read_only_transcripts_folder_is_a_note(isolated_data, monkeypatch):
    real_open = open

    def read_only(path, mode="r", *args, **kwargs):
        if "x" in mode:
            raise OSError(errno.EROFS, "Read-only file system", str(path))
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(transcripts, "open", read_only, raising=False)
    r = transcripts.save_result(result_for())
    assert "saved" not in r and r["notes"][0].startswith("Social Toolkit isn't allowed to save")


def test_a_transcripts_folder_that_links_elsewhere_gets_nothing(isolated_data, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    settings.download_dir().mkdir(parents=True, exist_ok=True)
    try:
        transcripts_dir().symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("links can't be made here")
    r = transcripts.save_result(result_for())
    assert "saved" not in r and list(elsewhere.iterdir()) == []
    assert r["notes"] == [("Your Transcripts folder is a link to another folder, so this transcript wasn't saved in "
                           "your Transcripts folder. Press .txt to keep a copy.")]
    # A link inside the download folder is fine: its files open through /api/files like any other
    transcripts_dir().unlink()
    (settings.download_dir() / "kept").mkdir()
    transcripts_dir().symlink_to(settings.download_dir() / "kept", target_is_directory=True)
    r = transcripts.save_result(result_for())
    assert r["saved"]["txt"]["path"] == "kept/Curious Nature - Why bees build hexagons [dQw4w9WgXcQ].txt"


def test_reddit_threads_are_saved_the_same_way(monkeypatch, fake_job, isolated_data):
    r = transcripts.save_result(reddit_result(monkeypatch, fake_job))
    name = "u_someone - What's a fact that sounds fake but is true_ [1abcde]"
    assert r["saved"]["txt"]["name"] == f"{name}.txt" and "paragraphs" not in r
    txt = (transcripts_dir() / f"{name}.txt").read_text(encoding="utf-8")
    assert txt.startswith("What's a fact that sounds fake but is true?\n"
                          "https://www.reddit.com/r/AskReddit/comments/1abcde/whats_a_fact/\nu/someone · Reddit · ")
    assert txt.endswith(r["text"]) and "Octopuses have three hearts." in txt
    assert json.loads((transcripts_dir() / f"{name}.json").read_text(encoding="utf-8"))["extra"] == {
        "subreddit": "AskReddit"}


def test_results_without_timed_lines_are_saved_too(isolated_data):
    r = transcripts.save_result(transcripts.build_result("https://example.com/post", "other", {"title": "A post"}, [],
                                                         "Web page", None, text="Only words here."))
    assert r["saved"]["txt"]["name"] == "A post.txt"
    assert (transcripts_dir() / "A post.txt").read_text(encoding="utf-8") == (
        "A post\nhttps://example.com/post\nWeb · 3 words\nSource: Web page\n\nOnly words here.")
    assert "paragraphs" not in json.loads((transcripts_dir() / "A post.json").read_text(encoding="utf-8"))


def test_whatever_isnt_a_transcript_is_left_alone(isolated_data):
    for value in ({"ok": True}, {"title": "Done!", "url": VIDEO}, {}, None, "text", ["a"]):
        assert transcripts.save_result(value) == value
    assert not transcripts_dir().exists()


def test_odd_results_are_saved_without_trouble(isolated_data):
    """Results made by stand-ins (the tests, the test servers): missing numbers, details of odd types."""
    r = transcripts.save_result({"text": "Hello there.", "title": 42, "duration": "long", "stats": None,
                                 "notes": "not a list", "when": dt.date(2026, 12, 1)})
    assert r["saved"]["txt"]["name"] == "42.txt"
    assert (transcripts_dir() / "42.txt").read_text(encoding="utf-8") == "42\n2 words\n\nHello there."
    assert json.loads((transcripts_dir() / "42.json").read_text(encoding="utf-8"))["when"] == "2026-12-01"


# ---- through the server: saving runs in the job, whatever runner RUNNERS holds

def test_saving_runs_in_the_job_not_in_the_request(client, monkeypatch, isolated_data):
    go = threading.Event()

    def stand_in(job):  # like the test servers' runners: RUNNERS["transcript"] replaced
        go.wait(5)
        return result_for(job.url)

    monkeypatch.setitem(server.RUNNERS, "transcript", stand_in)
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": VIDEO}).json()["jobs"][0]
    assert saved_names() == []  # the request only started the job
    go.set()
    done = poll(client, job["id"])
    assert done["status"] == "done" and done["result"]["saved"]["txt"]["name"].endswith("[dQw4w9WgXcQ].txt")
    assert len(saved_names()) == 2
    # The links work through /api/files, and Show in folder finds the file
    txt = client.get(done["result"]["saved"]["txt"]["url"])
    assert txt.status_code == 200 and txt.text.startswith("Why bees build hexagons\n")
    opened = []
    monkeypatch.setattr(server.subprocess, "Popen", lambda args, **kw: opened.append(args))
    r = client.post("/api/open-folder", headers=H, json={"path": done["result"]["saved"]["folder"]})
    assert r.status_code == 200 and r.json()["folder"] == str(transcripts_dir().resolve())
    assert len(opened) == 1


def test_every_way_a_transcript_job_starts_is_saved(client, monkeypatch, isolated_data):
    """The page's jobs, Claude's (the bridge sends from_claude) and files from the computer: all through _runner."""
    monkeypatch.setitem(server.RUNNERS, "transcript", lambda job: result_for(job.url))
    assert server._runner("transcript").__wrapped__ is server.RUNNERS["transcript"]
    assert server._runner("download") is server.RUNNERS["download"]
    jobs = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": "https://youtu.be/aaaaaaaaaaa",
                                                     "options": {"from_claude": True}}).json()["jobs"]
    assert poll(client, jobs[0]["id"])["result"]["saved"]["txt"]["name"].endswith("[aaaaaaaaaaa].txt")


def test_a_file_from_the_computer_is_saved_under_its_name(client, monkeypatch, isolated_data):
    from toolkit import frames

    monkeypatch.setattr(frames, "probe", lambda path: {"has_audio": True, "has_video": False, "duration": 9.0})
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: {
        "segments": [dict(seg) for seg in LINES], "language": "en", "engine": "AI transcription (stand-in)"})
    sent = {**H, "Content-Type": "application/octet-stream", "X-File-Name": "My%20interview.mp3"}
    up = client.post("/api/upload", content=b"not really sound", headers=sent).json()
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "uploads": [up["id"]]}).json()["jobs"][0]
    done = poll(client, job["id"])
    assert done["status"] == "done", done
    assert done["result"]["saved"]["txt"]["name"] == "My interview.txt" and saved_names() == [
        "My interview.json", "My interview.txt"]
    assert (transcripts_dir() / "My interview.txt").read_text(encoding="utf-8").startswith(
        "My interview\nYour file · 0:09 · 28 words")
    assert uploads.path_for(up["id"]) is None


def test_failed_or_cancelled_jobs_save_nothing(client, monkeypatch, isolated_data):
    def fails(job):
        raise ToolkitError("No captions here.")

    monkeypatch.setitem(server.RUNNERS, "transcript", fails)
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": VIDEO}).json()["jobs"][0]
    assert poll(client, job["id"])["status"] == "error"

    started = threading.Event()

    def cancelled_at_the_end(job):
        started.set()
        while not job.cancelled:
            time.sleep(0.01)
        return result_for(job.url)  # done anyway, but the user pressed Cancel

    monkeypatch.setitem(server.RUNNERS, "transcript", cancelled_at_the_end)
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": VIDEO}).json()["jobs"][0]
    assert started.wait(5)
    client.post(f"/api/jobs/{job['id']}/cancel", headers=H)
    assert poll(client, job["id"])["status"] == "cancelled"
    assert saved_names() == []


def test_a_disk_problem_in_a_job_is_a_note_on_a_finished_transcript(client, monkeypatch, isolated_data):
    monkeypatch.setitem(server.RUNNERS, "transcript", lambda job: result_for(job.url))
    monkeypatch.setattr(transcripts, "open", full_disk(), raising=False)
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": VIDEO}).json()["jobs"][0]
    done = poll(client, job["id"])
    assert done["status"] == "done" and "saved" not in done["result"]
    assert done["result"]["notes"][-1].startswith("Your disk is full")


# ---- what Claude sees doesn't change

def test_the_claude_bridge_answers_the_same_with_paragraphs_and_saved(isolated_data):
    pytest.importorskip("mcp")
    import toolkit_mcp

    rich = transcripts.save_result(result_for())
    assert rich["paragraphs"] and rich["saved"]
    plain = {k: v for k, v in rich.items() if k not in ("paragraphs", "saved")}

    def job(result):
        return {"id": "abc123", "kind": "transcript", "url": VIDEO, "status": "done", "result": result}

    assert asyncio.run(toolkit_mcp._one_job_answer(job(rich))) == asyncio.run(toolkit_mcp._one_job_answer(job(plain)))
    assert asyncio.run(toolkit_mcp._full_text(job(rich))) == asyncio.run(toolkit_mcp._full_text(job(plain)))
    info, text = asyncio.run(toolkit_mcp._summary(job(rich)))
    assert "saved" not in info and "paragraphs" not in info and "[0:03] It turns out" in text


# =============================================================================== 3. what's said in a description

@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    if not ffmpeg_path():
        pytest.skip("ffmpeg is not available")
    path = tmp_path_factory.mktemp("clip") / "talk.mp4"
    subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=d=4:s=160x120:r=5", "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:v",
                    "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
                   check=True)
    return path


def describe_clip(clip, fake_job, monkeypatch, lines):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: {
        "segments": [dict(seg) for seg in lines], "language": "en", "duration": 4.0, "engine": "AI (stand-in)"})
    with open(clip, "rb") as fh:
        up = uploads.save(fh, "talk.mp4")
    return describe.run(fake_job(up["name"], {"upload_id": up["id"], "provider": "none"}))


def test_a_description_has_what_is_said_as_text_with_numbers_and_paragraphs(clip, fake_job, monkeypatch):
    lines = [{"start": 0.2, "end": 1.0, "text": "Hello there ."}, {"start": 1.1, "end": 1.9, "text": "Look at this."},
             {"start": 3.0, "end": 3.8, "text": "And this one."}]
    r = describe_clip(clip, fake_job, monkeypatch, lines)
    t = r["transcript"]
    assert t["text"] == captions.to_plain_text(t["segments"]) == "Hello there. Look at this. And this one."
    assert t["stats"] == captions.text_stats(t["text"], r["duration"]) and t["stats"]["words"] == 8
    assert t["paragraphs"] == captions.to_paragraphs(t["segments"]) == [
        {"start": 0.2, "end": 3.8, "text": "Hello there. Look at this. And this one."}]
    assert (t["source"], t["language"]) == ("AI (stand-in)", "en")
    on_disk = json.loads((settings.download_dir() / r["folder"] / "description.json").read_text(encoding="utf-8"))
    assert on_disk["transcript"] == t


def test_a_description_without_speech_has_no_paragraphs(clip, fake_job, monkeypatch):
    r = describe_clip(clip, fake_job, monkeypatch, [{"start": 0.0, "end": 1.0, "text": "[Music]"}])
    assert r["speech_status"] == "none_found"
    assert r["transcript"]["text"] == "" and r["transcript"]["stats"]["words"] == 0
    assert "paragraphs" not in r["transcript"]


# =============================================================================== 4. the Earlier lists

def save_at(when: str, folder: Path | None = None, **fields) -> dict:
    """A transcript saved the real way, then dated `when` (an ISO time) as if it had been saved then."""
    r = transcripts.save_result(result_for(**fields))
    js = (folder or settings.download_dir()) / r["saved"]["json"]["path"]
    data = json.loads(js.read_text(encoding="utf-8"))
    data["saved"]["saved_at"] = when
    js.write_text(json.dumps(data), encoding="utf-8")
    return r


def description(name: str, mtime: float | None = None, base: Path | None = None, **fields) -> Path:
    """A description folder as describe.run writes it (the parts the list reads)."""
    base = base or settings.download_dir()
    folder = base / "Video descriptions" / name
    (folder / "frames").mkdir(parents=True)
    (folder / "frames" / "frame 0001 at 00-00.jpg").write_bytes(b"\xff\xd8 picture")
    (folder / "description.txt").write_text("A description.", encoding="utf-8")
    rel = (folder / "frames" / "frame 0001 at 00-00.jpg").relative_to(base).as_posix()
    data = {"kind": "describe", "url": VIDEO, "platform": "youtube", "platform_name": "YouTube",
            "title": "Why bees build hexagons", "author": "Curious Nature", "thumbnail": "/api/files/" + quote(rel),
            "duration": 58.0, "provider": "claude", "described_by": "Claude Opus 5.5", "moments": [],
            "summary": {"overview": "Colored title cards explain the shape of honeycomb."},
            "transcript": {"source": "YouTube captions", "language": "en", "segments": [
                {"start": 0.5, "end": 2.0, "text": "Bees build hexagons."},
                {"start": 2.1, "end": 4.0, "text": "Nobody tells them to."}]},
            "usage": {"cost_usd": 0.3123}, **fields}
    (folder / "description.json").write_text(json.dumps(data), encoding="utf-8")
    if mtime is not None:
        os.utime(folder / "description.json", (mtime, mtime))
    return folder


def history(client, **params):
    r = client.get("/api/history", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_earlier_transcripts_newest_first_with_every_field(client, monkeypatch, isolated_data):
    save_at("2026-12-01T10:00:00+00:00", title="Old one")
    newest = save_at("2026-12-03T09:30:00+00:00", title="Newest one", author="Other Channel")
    save_at("2026-12-02T08:00:00+00:00", title="Middle one")
    got = history(client, kind="transcripts")
    assert (got["total"], got["has_more"]) == (3, False)
    assert [i["title"] for i in got["items"]] == ["Newest one", "Middle one", "Old one"]
    item = got["items"][0]
    stem = "Other Channel - Newest one [dQw4w9WgXcQ]"
    assert item == {
        "kind": "transcript", "title": "Newest one", "channel": "Other Channel", "platform": "youtube",
        "platform_name": "YouTube", "url": VIDEO, "duration": 33, "words": 28,
        "source": "YouTube captions (added by the creator)",
        "saved_at": dt.datetime.fromisoformat("2026-12-03T09:30:00+00:00").astimezone().isoformat("T", "seconds"),
        "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        "json_url": "/api/files/" + quote(f"Transcripts/{stem}.json"), "folder": f"Transcripts/{stem}.txt",
        "txt": {**newest["saved"]["txt"]}, "json": {**newest["saved"]["json"], "size": item["json"]["size"]}}
    # Open: the saved JSON through /api/files; Show in folder: the .txt in its folder
    opened = client.get(item["json_url"])
    assert opened.status_code == 200 and opened.json()["title"] == "Newest one" and opened.json()["paragraphs"]
    shown = []
    monkeypatch.setattr(server.subprocess, "Popen", lambda args, **kw: shown.append(args))
    assert client.post("/api/open-folder", headers=H, json={"path": item["folder"]}).status_code == 200
    assert shown and str(transcripts_dir().resolve()) in " ".join(shown[0])


def test_earlier_descriptions_with_their_ai_and_cost(client, isolated_data):
    description("Old [dQw4w9WgXcQ]", mtime=1_764_000_000, title="An older one", provider="none", usage=None,
                described_by="No AI (frames and transcript only)")
    description("New [dQw4w9WgXcQ]", mtime=1_765_000_000)
    got = history(client, kind="descriptions")
    assert got["total"] == 2 and [i["title"] for i in got["items"]] == ["Why bees build hexagons", "An older one"]
    new, old = got["items"]
    assert (new["kind"], new["provider"], new["described_by"], new["cost"]) == (
        "description", "claude", "Claude Opus 5.5", 0.3123)
    assert (old["provider"], old["cost"]) == ("none", None)
    assert new["words"] == 7  # what's said: counted from the lines of a description saved before round 3
    assert new["folder"] == "Video descriptions/New [dQw4w9WgXcQ]/description.txt"
    assert new["json_url"] == "/api/files/" + quote("Video descriptions/New [dQw4w9WgXcQ]/description.json")
    frame = "Video descriptions/New [dQw4w9WgXcQ]/frames/frame 0001 at 00-00.jpg"
    assert new["thumbnail"] == "/api/files/" + quote(frame)
    assert client.get(new["thumbnail"]).content == b"\xff\xd8 picture"
    assert new["saved_at"] == dt.datetime.fromtimestamp(1_765_000_000).astimezone().isoformat("T", "seconds")
    assert (new["channel"], new["url"], new["duration"]) == ("Curious Nature", VIDEO, 58.0)


def test_a_description_folder_renamed_by_hand_still_shows_its_picture(client, isolated_data):
    folder = description("Before [x]")
    folder.rename(folder.parent / "After")
    item = history(client, kind="descriptions")["items"][0]
    assert item["thumbnail"] == "/api/files/" + quote("Video descriptions/After/frames/frame 0001 at 00-00.jpg")
    assert item["folder"] == "Video descriptions/After/description.txt"


def test_search_matches_titles_channels_and_what_was_said(client, isolated_data):
    long_talk = ("Bees are busy. " * 30) + "The queen lays up to two thousand eggs a day. " + ("Then more talk. " * 30)
    save_at("2026-12-01T10:00:00+00:00", title="About the queen", lines=[{"start": 0, "end": 60, "text": long_talk}])
    save_at("2026-12-02T10:00:00+00:00", title="Hexagon maths", author="Number Nerds")
    assert history(client, kind="transcripts", q="HEXAGON MATHS")["items"][0]["title"] == "Hexagon maths"
    assert [i["title"] for i in history(client, kind="transcripts", q="number nerds")["items"]] == ["Hexagon maths"]
    found = history(client, kind="transcripts", q="two  THOUSAND\neggs")
    assert found["total"] == 1 and found["items"][0]["title"] == "About the queen"
    snippet = found["items"][0]["snippet"]
    assert "two thousand eggs" in snippet and snippet.startswith("…") and snippet.endswith("…")
    assert 140 <= len(snippet) <= 220 and "  " not in snippet
    # A title match shows the start of what's said; no match lists nothing
    title_hit = history(client, kind="transcripts", q="maths")["items"][0]
    assert title_hit["snippet"].startswith("Have you ever wondered why bees build hexagons?")
    assert history(client, kind="transcripts", q="zebra") == {"items": [], "total": 0, "has_more": False}
    assert "snippet" not in history(client, kind="transcripts")["items"][0]
    # Characters that mean something to a search pattern are plain text
    assert history(client, kind="transcripts", q="(.*)")["total"] == 0


def test_search_in_descriptions_finds_what_was_said_and_the_summary(client, isolated_data):
    description("One [a]", transcript={"source": "x", "segments": [], "text": "They dance to say where flowers are.",
                                       "stats": {"words": 7}})
    description("Two [b]", title="Second")
    said = history(client, kind="descriptions", q="where flowers")
    assert said["total"] == 1 and said["items"][0]["words"] == 7 and "where flowers" in said["items"][0]["snippet"]
    assert history(client, kind="descriptions", q="honeycomb")["total"] == 2  # both summaries say it


def test_paging(client, isolated_data):
    for i in range(45):
        save_at(f"2026-11-{1 + i % 28:02d}T{i % 24:02d}:00:00+00:00", title=f"Video {i:02d}")
    first = history(client, kind="transcripts")
    assert (len(first["items"]), first["total"], first["has_more"]) == (20, 45, True)
    second = history(client, kind="transcripts", offset=20, limit=20)
    last = history(client, kind="transcripts", offset=40, limit=20)
    assert (len(last["items"]), last["has_more"]) == (5, False)
    titles = [i["title"] for page in (first, second, last) for i in page["items"]]
    assert sorted(titles) == sorted(f"Video {i:02d}" for i in range(45)) and len(set(titles)) == 45
    times = [i["saved_at"] for page in (first, second, last) for i in page["items"]]
    assert times == sorted(times, reverse=True)
    assert len(history(client, kind="transcripts", limit=1000)["items"]) == 45  # at most 100 at a time
    assert len(history(client, kind="transcripts", limit=0)["items"]) == 1
    assert history(client, kind="transcripts", offset=-5)["items"][0] == first["items"][0]
    assert history(client, kind="transcripts", offset=500) == {"items": [], "total": 45, "has_more": False}
    found = history(client, kind="transcripts", q="Video 4", limit=3)  # Video 40 to 44 (not Video 04)
    assert (found["total"], len(found["items"]), found["has_more"]) == (5, 3, True)


def test_unknown_list_and_nothing_saved_yet(client, isolated_data):
    assert client.get("/api/history", params={"kind": "downloads"}).status_code == 400
    assert history(client) == {"items": [], "total": 0, "has_more": False}  # transcripts by default
    assert history(client, kind="descriptions") == {"items": [], "total": 0, "has_more": False}


def test_broken_odd_old_and_huge_files_are_skipped_never_an_error(client, monkeypatch, isolated_data):
    folder = transcripts_dir()
    folder.mkdir(parents=True)
    (folder / "broken.json").write_text('{"text": "cut off', encoding="utf-8")
    (folder / "a list.json").write_text("[1, 2, 3]", encoding="utf-8")
    (folder / "not a transcript.json").write_text('{"title": "Analytics", "items": []}', encoding="utf-8")
    (folder / "empty.json").write_text("", encoding="utf-8")
    (folder / "deep.json").write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
    (folder / "binary.json").write_bytes(b"\xff\xfe\x00\x01garbage")
    (folder / "huge.json").write_text(json.dumps({"text": "x " * 3000, "title": "Huge"}), encoding="utf-8")
    monkeypatch.setattr(server, "MAX_HISTORY_JSON", 5000)
    (folder / "a folder.json").mkdir()
    # Old: saved by an earlier version (no saved part, no numbers, no paragraphs), in Notepad's UTF-8 with a BOM
    old = folder / "Old one [abc].json"
    old.write_text(json.dumps({"title": "Old one", "text": "Five words are said here.", "platform": "tiktok"}),
                   encoding="utf-8-sig")
    os.utime(old, (1_760_000_000, 1_760_000_000))
    # Odd details: wrong types, a link that isn't a web link, a made-up picture link
    (folder / "odd.json").write_text(json.dumps({
        "text": "Odd.", "title": ["not", "text"], "author": 7, "duration": "10:00", "url": "javascript:alert(1)",
        "thumbnail": "javascript:alert(1)", "stats": {"words": "many"}, "saved": {"saved_at": "yesterday"},
        "platform_name": None}), encoding="utf-8")
    # Numbers too big for the rest of the app, and a date before year 1 in this time zone
    (folder / "big.json").write_text('{"text": "Big.", "title": "Big numbers", "duration": 1' + "0" * 400 +
                                     ', "stats": {"words": 1e400}, "saved": {"saved_at": "0001-01-01T00:00:00+14:00"}}',
                                     encoding="utf-8")
    got = history(client, kind="transcripts")
    assert sorted(i["title"] for i in got["items"]) == ["Big numbers", "Old one", "Untitled"] and got["total"] == 3
    big = next(i for i in got["items"] if i["title"] == "Big numbers")
    assert (big["duration"], big["words"]) == (None, 1)
    assert abs(dt.datetime.fromisoformat(big["saved_at"]).timestamp() - time.time()) < 60  # when the file was made
    # A file dated after year 9999 (some disks allow it; this one may not): listed, with no date
    with server._history_lock:
        entry, path, base, before = server._saved_items("transcripts")[0]
    assert server._history_item("transcripts", {**entry, "ts": 1e12}, path, base, before)["saved_at"] is None
    old_item = next(i for i in got["items"] if i["title"] == "Old one")
    assert (old_item["words"], old_item["platform"], old_item["platform_name"], old_item["txt"]) == (
        5, "tiktok", "TikTok", None)
    assert old_item["folder"] == "Transcripts/Old one [abc].json"  # no .txt: Show in folder selects the JSON
    assert old_item["saved_at"] == dt.datetime.fromtimestamp(1_760_000_000).astimezone().isoformat("T", "seconds")
    odd = next(i for i in got["items"] if i["title"] == "Untitled")
    assert (odd["channel"], odd["duration"], odd["url"], odd["thumbnail"], odd["words"]) == (None, None, None, None, 1)
    assert odd["platform"] == "other" and odd["platform_name"] == "Web"
    # A broken description folder, a folder without its JSON and a stray file are skipped too
    descriptions = settings.download_dir() / "Video descriptions"
    (descriptions / "broken").mkdir(parents=True)
    (descriptions / "broken" / "description.json").write_text("{", encoding="utf-8")
    (descriptions / "no json").mkdir()
    (descriptions / "stray.txt").write_text("hello", encoding="utf-8")
    (descriptions / "not one").mkdir()
    (descriptions / "not one" / "description.json").write_text('{"text": "a transcript"}', encoding="utf-8")
    description("Fine [x]", transcript=None, summary=None, usage="free")
    got = history(client, kind="descriptions")
    assert got["total"] == 1 and got["items"][0]["words"] is None and got["items"][0]["cost"] is None


def test_text_that_cant_be_sent_as_it_is_never_breaks_the_list(client, isolated_data):
    folder = transcripts_dir()
    folder.mkdir(parents=True)
    # Half an emoji, as a file edited by hand can have it (written as \\ud83d): shown as "?"
    (folder / "half.json").write_text(json.dumps({
        "text": "Bees \ud83d dance.", "title": "Half \ud83d emoji", "author": "\udc80", "url": "https://x.y/\ud83d",
        "thumbnail": "https://i.ytimg.com/\ud83d.jpg", "source": "Cap\ud83dtions"}), encoding="utf-8")
    assert "\\ud83d" in (folder / "half.json").read_text(encoding="utf-8")
    # A file name that isn't proper text (made by another program on Linux): left out, since no link can lead to it
    try:
        with open(os.path.join(os.fsencode(folder), b"odd \xff name.json"), "wb") as fh:
            fh.write(json.dumps({"text": "Odd name.", "title": "Odd name"}).encode())
    except OSError:
        pass  # this disk refuses such names
    got = history(client, kind="transcripts", q="dance")
    assert got["total"] == 1
    item = got["items"][0]
    assert (item["title"], item["channel"], item["url"], item["source"]) == (
        "Half ? emoji", "?", "https://x.y/?", "Cap?tions")
    assert item["thumbnail"] == "https://i.ytimg.com/?.jpg" and item["snippet"] == "Bees ? dance."
    assert [i["title"] for i in history(client, kind="transcripts")["items"]] == ["Half ? emoji"]


def test_links_out_of_the_folders_are_never_followed(client, isolated_data, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.json").write_text(json.dumps({"text": "Private notes.", "title": "Secret"}), encoding="utf-8")
    (outside / "description.json").write_text(json.dumps({"title": "Secret description", "moments": []}),
                                              encoding="utf-8")
    folder = transcripts_dir()
    folder.mkdir(parents=True)
    try:
        (folder / "secret.json").symlink_to(outside / "secret.json")
    except OSError:
        pytest.skip("links can't be made here")
    transcripts.save_result(result_for())
    (settings.download_dir() / "Video descriptions").mkdir()
    (settings.download_dir() / "Video descriptions" / "linked").symlink_to(outside, target_is_directory=True)
    assert [i["title"] for i in history(client, kind="transcripts")["items"]] == ["Why bees build hexagons"]
    assert history(client, kind="transcripts", q="private")["total"] == 0
    assert history(client, kind="descriptions")["total"] == 0
    assert client.get("/api/files/Transcripts/secret.json").status_code == 404  # and /api/files agrees
    # A Transcripts folder that is itself a link out of the download folder: nothing in it is listed
    other = tmp_path / "elsewhere"
    other.mkdir()
    settings.save({"download_dir": str(other)})
    (other / "Transcripts").symlink_to(outside, target_is_directory=True)
    assert "Secret" not in [i["title"] for i in history(client, kind="transcripts")["items"]]


def test_earlier_download_folders_are_listed_too(client, monkeypatch, isolated_data, tmp_path):
    first = settings.download_dir()
    save_at("2026-12-01T10:00:00+00:00", title="Saved in the first folder")
    description("First [a]", mtime=1_764_000_000)
    settings.save({"download_dir": str(tmp_path / "second")})
    save_at("2026-12-02T10:00:00+00:00", title="Saved in the second folder")
    got = history(client, kind="transcripts")
    assert [i["title"] for i in got["items"]] == ["Saved in the second folder", "Saved in the first folder"]
    earlier = got["items"][1]
    assert client.get(earlier["json_url"]).json()["title"] == "Saved in the first folder"  # through _safe_file
    shown = []
    monkeypatch.setattr(server.subprocess, "Popen", lambda args, **kw: shown.append(args))
    assert client.post("/api/open-folder", headers=H, json={"path": earlier["folder"]}).json()["folder"] == str(
        (first / "Transcripts").resolve())
    assert history(client, kind="descriptions")["total"] == 1
    # The same name in both folders: /api/files opens the current folder's, so the earlier one isn't listed
    transcripts.save_result(result_for(title="Saved in the first folder"))
    assert [i["folder"] for i in history(client, kind="transcripts", q="first folder")["items"]] == [
        "Transcripts/Curious Nature - Saved in the first folder [dQw4w9WgXcQ].txt"]
    assert history(client, kind="transcripts")["total"] == 2
    # A folder that's gone (an unplugged drive) is skipped
    settings.save({"download_dir": str(tmp_path / "third")})
    (tmp_path / "third").rmdir()
    assert history(client, kind="transcripts")["total"] == 2


def test_the_short_fields_are_kept_by_modified_time(client, monkeypatch, isolated_data):
    for i in range(30):
        save_at(f"2026-12-01T10:{i:02d}:00+00:00", title=f"Video {i}")
    read = []
    real = server._read_saved
    monkeypatch.setattr(server, "_read_saved", lambda kind, path, st: read.append(path.name) or real(kind, path, st))
    assert history(client, kind="transcripts")["total"] == 30 and len(read) == 30
    read.clear()
    assert history(client, kind="transcripts", q="video 2")["total"] == 11 and read == []  # nothing read again
    # A changed file is read again; a deleted one is gone, from the list and from memory
    changed = transcripts_dir() / "Curious Nature - Video 7 [dQw4w9WgXcQ].json"
    data = json.loads(changed.read_text(encoding="utf-8"))
    data["title"] = "Video 7, renamed"
    changed.write_text(json.dumps(data), encoding="utf-8")
    os.utime(changed, (time.time() + 5, time.time() + 5))
    (transcripts_dir() / "Curious Nature - Video 8 [dQw4w9WgXcQ].json").unlink()
    got = history(client, kind="transcripts", limit=100)
    assert read == [changed.name] and got["total"] == 29
    assert "Video 7, renamed" in [i["title"] for i in got["items"]]
    assert not any("Video 8 [" in key for key in server._history_cache["transcripts"])


def test_hundreds_of_items_answer_fast_once_read(client, isolated_data):
    folder = transcripts_dir()
    folder.mkdir(parents=True)
    base = result_for()
    for i in range(400):
        (folder / f"Video {i:03d}.json").write_text(json.dumps({**base, "title": f"Video {i:03d}"}), encoding="utf-8")
    assert history(client, kind="transcripts")["total"] == 400
    started = time.perf_counter()
    for _ in range(3):
        assert history(client, kind="transcripts", q="least wax", limit=20)["total"] == 400
    assert (time.perf_counter() - started) / 3 < 1.0


# =============================================================================== the README

def test_the_readme_explains_round_3():
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    part = readme[readme.index("### Transcripts"):readme.index("### Describe video")]
    for words in ("`Downloads/Social Toolkit/Transcripts`", "**Earlier transcripts**", "**Saved in Transcripts**",
                  "**Show in folder**", "*Paragraphs*", "*Every line*", "**Hook**", "**Copy hook**",
                  "**Copy all hooks**", "**Select some words**", "**Redo with AI**", "*(2)*",
                  "Curious Nature - Why bees build hexagons [dQw4w9WgXcQ].txt"):
        assert words in part, words
    assert "**Timestamps**" not in readme  # the tickbox is gone: Times took its place
    describe_part = readme[readme.index("### Describe video"):readme.index("### Download")]
    assert "**Earlier descriptions**" in describe_part and "what it cost" in describe_part
    assert "**Earlier descriptions**" in readme[:readme.index("## 1. Start it")]  # in the table at the top
    claude = readme[readme.index("## 4. Use Social Toolkit in Claude"):readme.index("## 5. Connect NexLev")]
    assert "the transcripts Claude gets are saved" in claude
    curious = readme[readme.index("## For the technically curious"):]
    assert "`GET /api/history`" in curious and "<download folder>/Transcripts/" in curious
    trouble = readme[readme.index("## 7. If something goes wrong"):readme.index("## For the technically curious")]
    assert f'| A transcript says it "{transcripts.NOT_SAVED.removeprefix("this transcript ")}" |' in trouble
