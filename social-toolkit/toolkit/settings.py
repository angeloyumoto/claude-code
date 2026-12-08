"""User settings, stored as JSON in the app's data folder (never sent anywhere)."""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SETTINGS_FILE = DATA_DIR / "settings.json"
COOKIES_FILE = DATA_DIR / "cookies.txt"
MODELS_DIR = DATA_DIR / "models"
TEMP_DIR = DATA_DIR / "tmp"
CACHE_DIR = DATA_DIR / "cache"


def _default_download_dir() -> str:
    home = Path.home()
    downloads = home / "Downloads"
    return str((downloads if downloads.is_dir() else home) / "Social Toolkit")


DEFAULTS: dict = {
    "download_dir": _default_download_dir(),
    "transcribe_engine": "local",  # local | groq | openai
    "whisper_model": "small",
    "groq_api_key": "",
    "openai_api_key": "",
    "youtube_api_key": "",
    "cookies_browser": "",  # "" or one of BROWSERS
    "transcript_language": "en",
    "proxy": "",
    # Video descriptions (the Describe tab)
    "describe_provider": "claude",  # claude | gemini | openai | ollama | none
    "anthropic_api_key": "",
    "claude_model": "claude-opus-5-5",
    "gemini_api_key": "",
    "gemini_model": "gemini-3.8-flash",
    "openai_vision_model": "gpt-5.4-mini",
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen3-vl",
    "describe_language": "English",
}

SECRET_KEYS = ("groq_api_key", "openai_api_key", "youtube_api_key", "anthropic_api_key", "gemini_api_key")
DESCRIBE_PROVIDERS = ("claude", "gemini", "openai", "ollama", "none")
CLAUDE_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
ENGINES = ("local", "groq", "openai")
WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3-turbo")
BROWSERS = ("chrome", "firefox", "edge", "safari", "brave", "opera", "vivaldi", "chromium")

_lock = threading.Lock()
_cache: dict | None = None
_cache_mtime: float | None = None


def ensure_dirs() -> None:
    for d in (DATA_DIR, MODELS_DIR, TEMP_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load() -> dict:
    """Return the current settings merged over the defaults."""
    global _cache, _cache_mtime
    with _lock:
        try:
            mtime = SETTINGS_FILE.stat().st_mtime
        except OSError:
            mtime = None
        if _cache is not None and mtime == _cache_mtime:
            return dict(_cache)
        data = dict(DEFAULTS)
        if mtime is not None:
            try:
                stored = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    data.update({k: v for k, v in stored.items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass
        _cache, _cache_mtime = data, mtime
        return dict(data)


def _clean(key: str, value) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    value = value.strip()
    if key == "transcribe_engine" and value not in ENGINES:
        raise ValueError("Unknown transcription engine")
    if key == "whisper_model" and value not in WHISPER_MODELS:
        raise ValueError("Unknown Whisper model")
    if key == "cookies_browser" and value and value not in BROWSERS:
        raise ValueError("Unsupported browser")
    if key == "transcript_language":
        value = value.lower() or "en"
        if len(value) > 12:
            raise ValueError("Language code is too long")
    if key in SECRET_KEYS and (len(value) > 400 or any(c.isspace() for c in value)):
        raise ValueError("That doesn't look like an API key (it has spaces or is too long)")
    if key == "describe_provider" and value not in DESCRIBE_PROVIDERS:
        raise ValueError("Unknown AI choice for video descriptions")
    if key == "claude_model" and value not in CLAUDE_MODELS:
        raise ValueError("Unknown Claude model")
    if key in ("gemini_model", "openai_vision_model", "ollama_model"):
        value = value or DEFAULTS[key]
        if not re.fullmatch(r"[\w.:/@+-]{1,100}", value):
            raise ValueError("A model name can only have letters, numbers and . : / - _")
    if key == "ollama_url":
        value = (value or DEFAULTS[key]).rstrip("/")
        if not re.fullmatch(r"https?://[\w.\-\[\]:]+(:\d+)?(/[\w.\-/]*)?", value):
            raise ValueError("The Ollama address should look like http://127.0.0.1:11434")
    if key == "describe_language":
        value = value or "English"
        if len(value) > 40:
            raise ValueError("The description language is too long")
    if key == "download_dir":
        if not value:
            value = DEFAULTS["download_dir"]
        value = os.path.expanduser(value)
    return value


def save(updates: dict) -> dict:
    """Validate and store the given settings. Unknown keys are ignored."""
    global _cache, _cache_mtime
    current = load()
    for key, value in updates.items():
        if key in DEFAULTS:
            current[key] = _clean(key, value)
    ensure_dirs()
    with _lock:
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
        _cache, _cache_mtime = None, None
    return load()


def public_view(data: dict | None = None) -> dict:
    """Settings safe to show in the browser: secrets are replaced by a hint."""
    data = dict(data or load())
    for key in SECRET_KEYS:
        value = data.get(key) or ""
        data[key] = ""
        data[key + "_set"] = bool(value)
        data[key + "_hint"] = ("…" + value[-4:]) if len(value) >= 8 else ("saved" if value else "")
    data["cookies_file"] = COOKIES_FILE.exists()
    return data


def download_dir() -> Path:
    path = Path(os.path.expanduser(load()["download_dir"]))
    path.mkdir(parents=True, exist_ok=True)
    return path
