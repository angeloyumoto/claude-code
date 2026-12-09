"""Shared test setup: every test gets its own empty data folder and download folder."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from toolkit import settings  # noqa: E402


class FakeJob:
    """Stands in for jobs.Job inside runner functions."""

    def __init__(self, url: str = "", options: dict | None = None):
        self.url = url
        self.options = options or {}
        self.progress = 0.0
        self.stage = ""
        self.stages: list[str] = []
        self.cancelled = False

    def update(self, progress=..., stage=None):
        if progress is not ... and progress is not None:
            self.progress = progress
        if stage:
            self.stage = stage
            self.stages.append(stage)

    def cancel(self):
        self.cancelled = True

    def check_cancel(self):
        if self.cancelled:
            from toolkit.jobs import JobCancelled

            raise JobCancelled()


@pytest.fixture(autouse=True)
def never_hand_over(monkeypatch):
    """Nothing in a test may run the real Start file, whatever Python runs the tests (see run.launch)."""
    monkeypatch.setenv("SOCIAL_TOOLKIT_FROM_START_FILE", "1")


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    data = tmp_path / "data"
    downloads = tmp_path / "downloads"
    monkeypatch.setattr(settings, "DATA_DIR", data)
    monkeypatch.setattr(settings, "SETTINGS_FILE", data / "settings.json")
    monkeypatch.setattr(settings, "COOKIES_FILE", data / "cookies.txt")
    monkeypatch.setattr(settings, "MODELS_DIR", data / "models")
    monkeypatch.setattr(settings, "TEMP_DIR", data / "tmp")
    monkeypatch.setattr(settings, "CACHE_DIR", data / "cache")
    monkeypatch.setitem(settings.DEFAULTS, "download_dir", str(downloads))
    monkeypatch.setattr(settings, "_cache", None)
    monkeypatch.setattr(settings, "_cache_mtime", None)
    yield {"data": data, "downloads": downloads}
    settings._cache = None


@pytest.fixture(autouse=True)
def no_sound_recognizer_download(monkeypatch):
    """Tests never fetch the 48 MB sound recognizer: Describe goes on with the levels only, as when offline."""
    from toolkit import sounds
    from toolkit.errors import ToolkitError

    def refuse(*args, **kwargs):
        raise ToolkitError("no downloads in tests")

    refuse.real = sounds.ensure_model  # for the tests of the download itself (with a stand-in server)
    monkeypatch.setattr(sounds, "ensure_model", refuse)
    settings._cache_mtime = None


@pytest.fixture(autouse=True)
def no_anthropic_env(monkeypatch):
    """Claude keys, sign-in profiles and API addresses from this computer must never reach a test."""
    for name in list(os.environ):
        if name.startswith("ANTHROPIC_"):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_job():
    return FakeJob


@pytest.fixture(autouse=True)
def no_real_ocr(monkeypatch):
    """Tests never run the on-screen text reader, even where it's installed: Describe goes on as without it.

    The OCR tests put a stand-in engine in its place.
    """
    from toolkit import ocr

    monkeypatch.setattr(ocr, "available", lambda: False)
