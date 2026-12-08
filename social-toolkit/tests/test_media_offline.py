"""Real yt-dlp + ffmpeg runs against a tiny web server on this computer (no internet needed).

These exercise the actual download, audio conversion, caption and AI-transcription plumbing; only the
AI model itself is replaced by a stand-in, because it needs a one-time download from the internet.
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from toolkit import downloader, settings, transcripts, whisper_engine
from toolkit.errors import ToolkitError
from toolkit.jobs import JobCancelled
from toolkit.ytdlp_utils import ffmpeg_path

VTT = """WEBVTT

00:00:00.000 --> 00:00:01.500
Hello from the test clip.

00:00:01.500 --> 00:00:03.000
This is the second line.
"""


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        pytest.skip("ffmpeg is not available")
    root = tmp_path_factory.mktemp("site")
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=25",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                    str(root / "clip.mp4")], check=True)
    shutil.copy(root / "clip.mp4", root / "clip2.mp4")
    (root / "clip.en.vtt").write_text(VTT)
    (root / "with-captions.html").write_text(
        "<html><head><title>Captioned clip</title></head><body><video controls>"
        '<source src="clip.mp4" type="video/mp4">'
        '<track kind="subtitles" src="clip.en.vtt" srclang="en" label="English"></video></body></html>')
    (root / "two-videos.html").write_text(
        '<html><head><title>Two clips</title></head><body><video src="clip.mp4"></video>'
        '<video src="clip2.mp4"></video></body></html>')
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(root)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def probe(path: Path) -> str:
    """ffmpeg's description of a media file's streams."""
    proc = subprocess.run([ffmpeg_path(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    return proc.stderr


def test_download_best_mp4(site, fake_job):
    job = fake_job(f"{site}/clip.mp4", {"quality": "best"})
    result = downloader.run(job)
    assert len(result["files"]) == 1
    f = result["files"][0]
    path = settings.download_dir() / f["path"]
    assert f["name"] == "Unknown - clip [clip].mp4" and f["kind"] == "video" and path.stat().st_size > 10_000
    assert f["url"] == "/api/files/Unknown%20-%20clip%20%5Bclip%5D.mp4"
    info = probe(path)
    assert "Video: h264" in info and "Audio: aac" in info
    assert result["platform"] == "other" and job.progress > 0.9

    again = downloader.run(fake_job(f"{site}/clip.mp4", {"quality": "best"}))  # already there: still reported
    assert [x["name"] for x in again["files"]] == [f["name"]]


def test_download_audio_only_mp3(site, fake_job):
    result = downloader.run(fake_job(f"{site}/clip.mp4", {"quality": "mp3"}))
    f = result["files"][0]
    assert f["name"].endswith(".mp3") and f["kind"] == "audio"
    info = probe(settings.download_dir() / f["path"])
    assert "Audio: mp3" in info and "Video:" not in info


def test_download_whole_page_as_playlist(site, fake_job):
    result = downloader.run(fake_job(f"{site}/two-videos.html", {"quality": "720", "allow_playlist": True,
                                                                  "max_items": 10}))
    assert sorted(f["name"] for f in result["files"]) == [
        "Unknown - Two clips (1) [two-videos-1].mp4", "Unknown - Two clips (2) [two-videos-2].mp4"]


def test_playlist_needs_the_option(fake_job):
    with pytest.raises(ToolkitError, match="channel, profile or playlist") as err:
        downloader.run(fake_job("https://www.youtube.com/@somechannel"))
    assert "Allow whole playlists" in err.value.hint


def test_cancel_stops_a_playlist_immediately(site, fake_job):
    job = fake_job(f"{site}/two-videos.html", {"allow_playlist": True})
    job.cancel()
    with pytest.raises(JobCancelled):
        downloader.run(job)
    assert list(settings.download_dir().glob("*.mp4")) == []


def test_transcript_from_the_pages_own_captions(site, fake_job, monkeypatch):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: pytest.fail("AI should not be used"))
    r = transcripts.run(fake_job(f"{site}/with-captions.html", {"language": "en"}))
    assert r["source"] == "Web captions" and r["language"] == "en" and r["title"] == "Captioned clip (1)"
    assert r["text"] == "Hello from the test clip. This is the second line."
    assert len(r["segments"]) == 2 and r["stats"]["words"] == 10
    assert not any(settings.TEMP_DIR.iterdir())  # temporary files cleaned up


def test_transcript_falls_back_to_ai(site, fake_job, monkeypatch):
    seen = {}

    def fake_transcribe(path, job=None, translate=False, progress_range=(0.3, 0.98), target_lang=None):
        seen["size"] = os.path.getsize(path)
        seen["streams"] = probe(Path(path))
        return {"segments": [{"start": 0.0, "end": 2.9, "text": " A tone, and nothing else. "}],
                "language": "en", "duration": 3.0, "engine": "AI transcription (stand-in)"}

    monkeypatch.setattr(whisper_engine, "transcribe", fake_transcribe)
    r = transcripts.run(fake_job(f"{site}/with-captions.html", {"force_ai": True}))
    assert seen["size"] > 1000 and "Audio:" in seen["streams"]
    assert r["source"] == "AI transcription (stand-in)" and r["text"] == "A tone, and nothing else."
    assert r["duration"] == 3.0 and not any(settings.TEMP_DIR.iterdir())


def test_transcript_rejects_profile_links(fake_job):
    with pytest.raises(ToolkitError, match="channel or profile"):
        transcripts.run(fake_job("https://www.tiktok.com/@someone"))


def test_api_transcription_with_groq(site, fake_job, monkeypatch, tmp_path):
    settings.save({"transcribe_engine": "groq", "groq_api_key": "gsk_test_123456"})
    clip = tmp_path / "clip.mp4"
    import requests

    clip.write_bytes(requests.get(f"{site}/clip.mp4", timeout=10).content)
    sent = {}

    class Resp:
        status_code = 200

        def json(self):
            return {"language": "english", "duration": 3.0,
                    "segments": [{"start": 0, "end": 1.4, "text": " one"}, {"start": 1.4, "end": 3, "text": "two "}]}

    def fake_post(url, headers=None, files=None, data=None, timeout=None, proxies=None):
        name, fh, mime = files["file"]
        sent.update(url=url, auth=headers["Authorization"], model=data["model"], name=name, size=len(fh.read()))
        return Resp()

    monkeypatch.setattr(whisper_engine.requests, "post", fake_post)
    result = whisper_engine.transcribe(str(clip), job=fake_job())
    assert sent["url"] == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert sent["auth"] == "Bearer gsk_test_123456" and sent["model"] == "whisper-large-v3-turbo"
    assert sent["name"] == "speech.mp3" and sent["size"] > 1000
    assert [s["text"] for s in result["segments"]] == ["one", "two"] and result["language"] == "english"
    assert result["engine"] == "AI transcription (Groq Whisper)"


def test_api_transcription_needs_a_key(tmp_path):
    settings.save({"transcribe_engine": "openai"})
    with pytest.raises(ToolkitError, match="No OpenAI API key"):
        whisper_engine.transcribe(str(tmp_path / "x.mp3"))


def test_status_reports_tools(site):
    from toolkit.ytdlp_utils import base_options

    opts = base_options()
    assert "ffmpeg" in os.path.basename(opts["ffmpeg_location"])
    assert json.dumps(opts.get("js_runtimes", {}))  # deno is optional but must be serialisable config
