"""A log file for support: what went wrong, with the technical details, in data/logs/app.log.

The black window only gets one short line per problem. Long tracebacks there are hard to read, and on Windows a
click in the window can pause anything that writes to it.
"""

from __future__ import annotations

import logging
import os
import platform
import re
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import settings

MAX_BYTES, BACKUPS = 1_000_000, 3  # app.log plus app.log.1 to .3: at most about 4 MB
SUPPORT_LINES = 50

_logger = logging.getLogger("social_toolkit")
_logger.propagate = False  # only to the file
_logger.setLevel(logging.INFO)
_lock = threading.Lock()


def log_path() -> Path:
    return settings.DATA_DIR / "logs" / "app.log"


def _file_handler() -> None:
    """Point the logger at the log file of the current data folder, making the folder the first time."""
    path = os.path.abspath(log_path())
    if any(getattr(h, "baseFilename", None) == path for h in _logger.handlers):
        return
    for old in list(_logger.handlers):
        _logger.removeHandler(old)
        old.close()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    _logger.addHandler(handler)


_SECRET_IN_TEXT = [
    # In a web address, any such part (&resourcekey=...); elsewhere a whole name only: "hotkey=F5" and
    # "monkey=banana" in a transcript are words, not keys
    (re.compile(r"((?:(?<=[?&])[\w.-]*|(?<![A-Za-z]))(?:api[_-]?key|key|token|access_token|password|sig|signature)=)"
                r"[^&\s'\"]+", re.I), r"\1[hidden]"),
    # Only what looks like a sign-in: letters and digits together, or a long run. Transcripts and titles that pass
    # through hide_keys say "the bearer of bad news", "flag bearer 2024" and "the ring bearer Ñuñez".
    (re.compile(r"(Bearer\s+)(?:(?=[\w.~+/=-]{20})|(?=[\w.~+/=-]*\d)(?=[\w.~+/=-]*[A-Za-z]))[\w.~+/=-]+", re.I),
     r"\1[hidden]"),
    (re.compile(r"(//)[^/@\s:]+:[^/@\s]+@"), r"\1[hidden]@"),  # user:password@ in a proxy address
]
# Keys of the services the app uses, by their look, wherever they are: Anthropic and OpenAI (sk-..., long and with
# digits in it, unlike a channel called @sk-gaming-official-channel), Groq (gsk_), Google (AIza..., and the newer AQ.
# Gemini keys) and sign-in tokens (three dotted parts starting with eyJ)
_KEY_SHAPES = [
    (re.compile(r"\b(?:sk-(?=[\w-]*\d)[\w-]{32,}|gsk_\w{20,}|AIza[\w-]{30,}|AQ\.[\w.-]{20,}|"
                r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,})"), "[hidden]"),
]


# Secrets the app keeps outside Settings, like the NexLev sign-in: functions that list them (see keep_hidden)
_secret_sources: list = []


def keep_hidden(source) -> None:
    """Hide what source() lists wherever the keys saved in Settings are hidden: for secrets kept in other files."""
    _secret_sources.append(source)


def _home_folder() -> str:
    return os.path.expanduser("~")


def _saved_secrets() -> list[str]:
    found: list[str] = []
    try:
        s = settings.load()
        found += [str(s.get(k) or "") for k in (*settings.SECRET_KEYS, "proxy")]
    except Exception:  # noqa: BLE001 - a damaged settings file must not stop the logging
        pass
    for source in list(_secret_sources):
        try:
            found += [value for value in source() if isinstance(value, str)]
        except Exception:  # noqa: BLE001 - nor a damaged file of another part
            pass
    return found


def hide_keys(text: str, saved: bool = True) -> str:
    """The text without API keys and passwords: the ones saved in Settings (and the NexLev sign-in), ones in web
    addresses (key=..., token=..., Bearer ..., user:password@) and anything shaped like the key of a service the app
    uses.

    Job errors go through this (the page shows them, and through the Claude app connection Claude reads them), and
    so does every text toolkit_mcp.py hands to Claude, with saved=False: that program never reads Settings. Folder
    paths are kept as they are: the page shows real folders. Never raises.
    """
    if not isinstance(text, str) or not text:
        return text
    try:
        for value in sorted(_saved_secrets() if saved else [], key=len, reverse=True):
            if len(value) >= 6:
                text = text.replace(value, "[hidden]")
        for pattern, replacement in (*_SECRET_IN_TEXT, *_KEY_SHAPES):
            text = pattern.sub(replacement, text)
    except Exception:  # noqa: BLE001 - an error must still reach the page
        pass
    return text


def redact(text: str) -> str:
    """The text without the keys and passwords saved in Settings, or ones in web addresses: the log may be sent
    to someone for help. The home folder becomes "~": on Windows and Mac its name is often the person's name."""
    text = hide_keys(text)
    home = _home_folder().rstrip("\\/")
    if len(home) > 3:  # not "~" (unknown), a drive or the root
        # As written, inside quotes (C:\\Users\\Ana in an error message) and with forward slashes
        for form in sorted({home, home.replace("\\", "\\\\"), home.replace("\\", "/")}, key=len, reverse=True):
            text = re.sub(re.escape(form) + r"(?![\w.-])", "~", text, flags=re.I)
    return text


def exception(message: str) -> None:
    """Log the message with the error being handled and its traceback. Never raises: logging mustn't break a job."""
    try:
        text = redact(f"{message}\n{traceback.format_exc()}".rstrip())
        with _lock:
            _file_handler()
            _logger.error(text)
    except Exception:  # noqa: BLE001 - a full or read-only disk
        pass


def note(message: str) -> None:
    """Log one line for support (no traceback): something worth knowing that the page says in plainer words.
    Never raises."""
    try:
        text = redact(str(message))
        with _lock:
            _file_handler()
            _logger.info(text)
    except Exception:  # noqa: BLE001 - a full or read-only disk
        pass


def tail(lines: int = SUPPORT_LINES) -> list[str]:
    """The last lines of the log (none when there's no log yet)."""
    try:
        with open(log_path(), encoding="utf-8", errors="replace") as fh:
            return [line.rstrip("\n") for line in fh.readlines()[-lines:]]
    except OSError:
        return []


def support_details(status: dict) -> str:
    """Plain text to paste into a message for help: the versions of everything, then the end of the log.

    status: the app's /api/status answer (version, ytdlp, python, ffmpeg, js_runtime, local_ai…).
    """
    ytdlp = str(status.get("ytdlp") or "unknown")
    found = {True: "found", False: "missing"}
    lines = [
        f"Social Toolkit {status.get('version', '?')}",
        f"Video engine (yt-dlp): {ytdlp}" + (" (nightly build)" if "dev" in ytdlp else ""),
        f"Python: {sys.version.split()[0]} ({platform.machine() or '?'})",
        f"System: {platform.platform(terse=True)}",
        f"ffmpeg: {found.get(bool(status.get('ffmpeg')))}",
        f"YouTube helper: {found.get(bool(status.get('js_runtime')))}",
        f"Free AI transcriber: {'installed' if status.get('local_ai') else 'not installed'}",
    ]
    if "ocr" in status:
        lines.append(f"On-screen text reader: {'installed' if status['ocr'] else 'not installed'}")
    log = tail()
    if log:  # again: lines written before a key was saved, say
        log = redact("\n".join(log)).split("\n")
    lines += ["", f"Last {len(log)} lines of the log:" if log else "The log is empty.", *log]
    return "\n".join(lines) + "\n"
