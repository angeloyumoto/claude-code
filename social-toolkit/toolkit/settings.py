"""User settings, stored as JSON in the app's data folder (never sent anywhere)."""

from __future__ import annotations

import errno
import json
import os
import re
import sys
import threading
from pathlib import Path

from .errors import MAC_FOLDER_HINT, WINDOWS_BROWSER_HINT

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
    # Describe video (its tab and its card in Settings)
    "describe_provider": "claude",  # claude | gemini | openai | ollama | none
    "anthropic_api_key": "",
    "claude_model": "claude-opus-5-5",
    "gemini_api_key": "",
    "gemini_model": "gemini-3.8-flash",
    "openai_vision_model": "gpt-5.4-mini",
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen3-vl",
    "describe_language": "English",
    "gemini_listen": True,  # Gemini also gets each part's sound
    # Using Social Toolkit in the Claude app (its card in Settings)
    "claude_can_spend": False,  # Claude may start jobs that are paid from the user's own keys
    "claude_describe_per_day": 10,  # the most videos Claude may describe in one day
    # When the app asks NexLev for YouTube captions, if NexLev is connected: "blocked" (only when YouTube won't
    # give them to the app), "first" (before YouTube) or "off" (never)
    "nexlev_captions": "blocked",
    # Folders used for downloads before the current one, so files saved there can still be opened.
    # Kept by the app itself; never taken from the browser.
    "past_download_dirs": [],
}
INTERNAL_KEYS = ("past_download_dirs",)
MAX_PAST_DIRS = 10

BOOL_KEYS = ("gemini_listen", "claude_can_spend")
INT_KEYS = {"claude_describe_per_day": (1, 100)}  # key: (lowest, highest)
NEXLEV_CAPTIONS = ("blocked", "first", "off")
SECRET_KEYS = ("groq_api_key", "openai_api_key", "youtube_api_key", "anthropic_api_key", "gemini_api_key")
DESCRIBE_PROVIDERS = ("claude", "gemini", "openai", "ollama", "none")
CLAUDE_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
ENGINES = ("local", "groq", "openai")
WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3-turbo")
BROWSERS = ("chrome", "firefox", "edge", "safari", "brave", "opera", "vivaldi", "chromium")
# Since Chrome 127 (2024) these lock their logins on Windows with App-Bound Encryption, which no other app can
# undo, even with the browser closed (yt-dlp issues 10927 and 7271). Opera, Vivaldi and Chromium don't yet.
WINDOWS_BLOCKED_BROWSERS = ("chrome", "edge", "brave")

if sys.platform.startswith("win"):
    _FOLDER_EXAMPLE = r"C:\Users\Name\Videos"
elif sys.platform == "darwin":
    _FOLDER_EXAMPLE = "/Users/name/Movies"
else:
    _FOLDER_EXAMPLE = "/home/name/Videos"

_lock = threading.Lock()  # the settings file and the copy of it kept in memory
# One save at a time, from reading the settings to writing them: Settings saves each change on its own, and two
# quick saves read at the same time would each write back the other's field unchanged, so one change would be lost.
# A lock of its own, so a slow folder check in one save doesn't hold up everything that only reads the settings.
_save_lock = threading.Lock()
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
                    # A hand-edited file may hold "yes", 0, "lots" or 500: a value that can't be used counts as unset
                    for k in (*BOOL_KEYS, *INT_KEYS, "nexlev_captions"):
                        try:
                            data[k] = _clean(k, data[k])
                        except ValueError:
                            data[k] = DEFAULTS[k]
            except (OSError, ValueError):
                pass
        _cache, _cache_mtime = data, mtime
        return dict(data)


def _clean(key: str, value) -> str | bool | int:
    if key in BOOL_KEYS:
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in ("true", "1", "yes", "on"):
            return True
        if str(value).strip().lower() in ("false", "0", "no", "off", ""):
            return False
        raise ValueError(f"{key} must be on or off")
    if key in INT_KEYS:
        return _whole_number(value, *INT_KEYS[key])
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
        value = _folder_text(value)
        if not os.path.isabs(value):
            raise ValueError(f"Type the full folder path, for example {_FOLDER_EXAMPLE}")
    if key == "nexlev_captions" and value not in NEXLEV_CAPTIONS:
        raise ValueError("Unknown choice for YouTube captions through NexLev")
    return value


def _whole_number(value, low: int, high: int) -> int:
    """A number typed in a box arrives as text ("10") or a number (10 or 10.0); true and false are no number."""
    problem = f"Type a whole number from {low} to {high}."
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(problem)
    try:
        number = float(value.strip()) if isinstance(value, str) else float(value)
    except (ValueError, OverflowError):  # OverflowError: a whole number too long for a float (300 digits, say)
        raise ValueError(problem) from None
    if not number.is_integer() or not low <= number <= high:
        raise ValueError(problem)
    return int(number)


def _folder_text(value: str) -> str:
    """A folder path as typed or pasted. Windows' "Copy as path" wraps it in quotes, so those are dropped."""
    value = value.strip() if isinstance(value, str) else ""  # a hand-edited settings file may hold anything
    while len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return os.path.expanduser(value or DEFAULTS["download_dir"])


def _check_folder(path: str) -> None:
    """Make sure downloads can go into this folder (it is created if needed)."""
    folder = Path(path)
    try:
        is_file = folder.exists() and not folder.is_dir()
        if not is_file:
            folder.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as exc:  # no permission, a drive that isn't connected, a bad character…
        if is_mac_privacy_block(exc):
            raise ValueError(MAC_FOLDER_HINT) from exc
        reason = getattr(exc, "strerror", None) or str(exc)
        raise ValueError(f"That folder can't be used ({reason}). Check the path, "
                         "and that the drive is connected.") from exc
    if is_file:
        raise ValueError("That is a file, not a folder. Choose a folder for downloads.")


def is_mac_privacy_block(exc: BaseException) -> bool:
    """macOS refused the app a protected folder (Downloads, Desktop, Documents): a privacy setting, not a drive."""
    return sys.platform == "darwin" and isinstance(exc, PermissionError) and exc.errno == errno.EPERM


def save(updates: dict) -> dict:
    """Validate and store the given settings. Unknown keys are ignored."""
    with _save_lock:
        return _save(updates)


def _save(updates: dict) -> dict:
    global _cache, _cache_mtime
    current = load()
    old_browser = current["cookies_browser"]
    # Compared as cleaned paths, so a folder saved with quotes by an older version doesn't count as a change.
    old_folder = _folder_text(current["download_dir"])
    for key, value in updates.items():
        if key in DEFAULTS and key not in INTERNAL_KEYS:
            current[key] = _clean(key, value)
    # Only a new choice is refused: one saved before must not block saving the other settings.
    if (sys.platform.startswith("win") and current["cookies_browser"] in WINDOWS_BLOCKED_BROWSERS
            and current["cookies_browser"] != old_browser):
        raise ValueError(WINDOWS_BROWSER_HINT)
    new_folder = _folder_text(current["download_dir"])
    if new_folder != old_folder:
        # Checked only when it changes, so an unplugged drive doesn't block saving other settings.
        _check_folder(new_folder)
        past = [d for d in _past_dirs(current) if _folder_text(d) not in (old_folder, new_folder)]
        current["past_download_dirs"] = [old_folder, *past][:MAX_PAST_DIRS]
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
    data.pop("past_download_dirs", None)
    return data


def download_dir() -> Path:
    path = Path(_folder_text(load()["download_dir"]))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _past_dirs(data: dict) -> list[str]:
    past = data.get("past_download_dirs")
    return [d for d in past if isinstance(d, str) and d] if isinstance(past, list) else []


def download_folders() -> list[Path]:
    """The current download folder, then earlier ones. Nothing is created here."""
    data = load()
    return [Path(_folder_text(d)) for d in [data["download_dir"], *_past_dirs(data)]]
