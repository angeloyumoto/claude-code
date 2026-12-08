"""Settings storage, background jobs and error messages."""

import json
import threading
import time

import pytest

from toolkit import errors, settings
from toolkit.jobs import JobCancelled, JobManager


# ----------------------------------------------------------------------------- settings

def test_settings_defaults_save_and_reload(isolated_data):
    s = settings.load()
    assert s["transcribe_engine"] == "local" and s["download_dir"] == str(isolated_data["downloads"])
    saved = settings.save({"transcribe_engine": "groq", "groq_api_key": "  gsk_abcdefgh1234 ", "unknown": "x"})
    assert saved["transcribe_engine"] == "groq" and saved["groq_api_key"] == "gsk_abcdefgh1234"
    stored = json.loads(settings.SETTINGS_FILE.read_text())
    assert "unknown" not in stored and stored["groq_api_key"] == "gsk_abcdefgh1234"
    assert settings.load()["transcribe_engine"] == "groq"


@pytest.mark.parametrize("update", [{"transcribe_engine": "magic"}, {"whisper_model": "huge"},
                                    {"cookies_browser": "netscape"}, {"proxy": 5},
                                    {"transcript_language": "x" * 20}])
def test_settings_validation(update):
    with pytest.raises(ValueError):
        settings.save(update)


def test_settings_public_view_hides_secrets():
    settings.save({"youtube_api_key": "AIzaSyTESTKEY9876", "openai_api_key": "short"})
    view = settings.public_view()
    assert view["youtube_api_key"] == "" and view["youtube_api_key_set"] is True
    assert view["youtube_api_key_hint"] == "…9876"
    assert view["openai_api_key"] == "" and view["openai_api_key_hint"] == "saved"
    assert view["groq_api_key_set"] is False and view["groq_api_key_hint"] == ""
    assert view["cookies_file"] is False
    assert "AIzaSyTESTKEY9876" not in json.dumps(view)


def test_empty_download_dir_resets_to_default(isolated_data, tmp_path):
    settings.save({"download_dir": str(tmp_path / "somewhere-else")})
    assert settings.save({"download_dir": ""})["download_dir"] == str(isolated_data["downloads"])
    assert settings.download_dir().is_dir()


def test_corrupt_settings_file_falls_back_to_defaults():
    settings.ensure_dirs()
    settings.SETTINGS_FILE.write_text("{not json")
    assert settings.load()["transcribe_engine"] == "local"


# ----------------------------------------------------------------------------- errors

def test_friendly_messages(monkeypatch):
    from toolkit import ytdlp_utils

    # The bot-check hint depends on YouTube's JavaScript helper being installed (see the YouTube login tests).
    monkeypatch.setattr(ytdlp_utils, "js_runtime_available", lambda: True)
    msg, hint = errors.friendly(Exception(
        "ERROR: [youtube] dQw4w9WgXcQ: Sign in to confirm you're not a bot. Use --cookies-from-browser"))
    assert msg.startswith("Sign in to confirm") and "login check" in hint
    msg, hint = errors.friendly(Exception("\x1b[0;31mERROR:\x1b[0m [Instagram] abc: Requested content is not "
                                          "available, rate-limit reached or login required"))
    assert "\x1b" not in msg and "logged in" in hint
    assert errors.friendly(errors.ToolkitError("Plain", "Do this")) == ("Plain", "Do this")
    assert errors.friendly(Exception("HTTP Error 429: Too Many Requests"))[1].startswith("The site is limiting")
    assert errors.friendly(Exception("x" * 1000))[0].endswith("…")
    assert errors.hint_for("totally new problem") is None


# ----------------------------------------------------------------------------- jobs

def wait_for(job, timeout=5):
    end = time.time() + timeout
    while job.status in ("queued", "running") and time.time() < end:
        time.sleep(0.01)
    return job


def test_job_success_and_progress():
    manager = JobManager(max_workers=2)

    def work(job):
        job.update(0.5, "Halfway")
        return {"answer": 42}

    job = wait_for(manager.submit("transcript", "https://x", {}, work))
    d = job.to_dict()
    assert d["status"] == "done" and d["result"] == {"answer": 42} and d["progress"] == 1.0
    assert manager.get(job.id) is job and manager.get_many([job.id, "nope"]) == [job]


def test_job_error_is_friendly():
    manager = JobManager()

    def work(job):
        raise RuntimeError("ERROR: [youtube] abc: Video unavailable")

    job = wait_for(manager.submit("download", "https://x", {}, work))
    assert job.status == "error" and job.error == "Video unavailable" and "unavailable" in job.hint
    assert job.to_dict()["result"] is None


def test_job_cancel_while_running():
    manager = JobManager()
    started = threading.Event()

    def work(job):
        started.set()
        while True:
            job.check_cancel()
            time.sleep(0.01)

    job = manager.submit("download", "https://x", {}, work)
    assert started.wait(2)
    job.cancel()
    assert wait_for(job).status == "cancelled"


def test_job_cancelled_before_start_never_runs():
    manager = JobManager(max_workers=1)
    gate = threading.Event()
    ran = []
    first = manager.submit("download", "a", {}, lambda job: gate.wait(2))
    second = manager.submit("download", "b", {}, lambda job: ran.append(1))
    second.cancel()
    gate.set()
    wait_for(first)
    assert wait_for(second).status == "cancelled" and ran == []


def test_job_cancelled_is_a_ytdlp_cancel():
    """yt-dlp must not swallow a cancel as an ordinary failed playlist item."""
    from yt_dlp.utils import DownloadCancelled

    assert issubclass(JobCancelled, DownloadCancelled)
