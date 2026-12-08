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
    (re.compile(r"((?:api[_-]?key|key|token|access_token|password|sig|signature)=)[^&\s'\"]+", re.I),
     r"\1[hidden]"),
    (re.compile(r"(Bearer\s+)[\w.~+/=-]+", re.I), r"\1[hidden]"),
    (re.compile(r"(//)[^/@\s:]+:[^/@\s]+@"), r"\1[hidden]@"),  # user:password@ in a proxy address
]


def _home_folder() -> str:
    return os.path.expanduser("~")


def redact(text: str) -> str:
    """The text without the keys and passwords saved in Settings, or ones in web addresses: the log may be sent
    to someone for help. The home folder becomes "~": on Windows and Mac its name is often the person's name."""
    try:
        s = settings.load()
        saved = [str(s.get(k) or "") for k in (*settings.SECRET_KEYS, "proxy")]
    except Exception:  # noqa: BLE001 - a damaged settings file must not stop the logging
        saved = []
    for value in sorted(saved, key=len, reverse=True):
        if len(value) >= 6:
            text = text.replace(value, "[hidden]")
    for pattern, replacement in _SECRET_IN_TEXT:
        text = pattern.sub(replacement, text)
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
        f"Video engine (yt-dlp): {ytdlp}" + (" (nightly)" if "dev" in ytdlp else ""),
        f"Python: {sys.version.split()[0]} ({platform.machine() or '?'})",
        f"System: {platform.platform(terse=True)}",
        f"ffmpeg: {found.get(bool(status.get('ffmpeg')))}",
        f"YouTube helper (Deno): {found.get(bool(status.get('js_runtime')))}",
        f"Free AI transcriber: {'installed' if status.get('local_ai') else 'not installed'}",
    ]
    if "ocr" in status:
        lines.append(f"On-screen text reader: {'installed' if status['ocr'] else 'not installed'}")
    log = tail()
    if log:  # again: lines written before a key was saved, say
        log = redact("\n".join(log)).split("\n")
    lines += ["", f"Last {len(log)} lines of the log:" if log else "The log is empty.", *log]
    return "\n".join(lines) + "\n"
