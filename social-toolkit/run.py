#!/usr/bin/env python3
"""Start Social Toolkit.

Installs anything missing (first run only), checks for video-engine updates about once a day,
then starts the app on this computer and opens it in your browser.
Run it with the Start file for your system rather than directly.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
STATE_FILE = DATA / "install-state.json"
FIRST_PORT = 8765
UPDATE_EVERY_SECONDS = 20 * 3600
MIN_PYTHON = (3, 11)  # yt-dlp needs 3.11 or newer
# Checked before trusting the install record: a deleted or rebuilt .venv starts empty. The app's
# "run the Start file again" hints (ffmpeg, Claude connector) rely on a missing one forcing a reinstall.
CORE_MODULES = ("yt_dlp", "youtube_transcript_api", "fastapi", "uvicorn", "requests", "anthropic",
                "imageio_ffmpeg")
MAX_TRIES = 3
RETRY_AFTER_SECONDS = 24 * 3600  # after MAX_TRIES failures, try again once a day rather than never
OPTIONAL_PARTS = (
    ("deno", ["deno>=2.5"], "deno", "the YouTube helper (Deno)",
     "Some YouTube downloads may not work."),
    ("ai", ["-r", str(ROOT / "requirements-ai.txt")], "faster_whisper",
     "the free AI transcriber (about 350 MB)",
     "You can still use a free Groq key in Settings for AI transcription."),
)


def say(message: str = "") -> None:
    print(("  " + message) if message else "", flush=True)


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def pip_install(args: list[str], quiet: bool = False, timeout: int | None = None) -> bool:
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"]
    if quiet:
        cmd.append("-q")
    out = subprocess.DEVNULL if quiet else None
    try:
        return subprocess.call(cmd + args, stdout=out, stderr=out, timeout=timeout) == 0
    except subprocess.TimeoutExpired:
        return False


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def this_python() -> dict:
    """Which Python environment the install record describes."""
    return {"prefix": os.path.normcase(sys.prefix), "py": sys.version}  # normcase: C:\ and c:\ are one folder


def ai_python() -> str:
    """Newest Python the AI transcriber's onnxruntime has ready-made packages for (December 2026)."""
    return "3.13" if sys.platform == "darwin" and platform.machine() == "x86_64" else "3.14"


def local_ai_unsupported() -> bool:
    return sys.version_info[:2] > tuple(map(int, ai_python().split(".")))


def ensure_installed() -> bool:
    if sys.version_info < MIN_PYTHON:
        need = ".".join(map(str, MIN_PYTHON))
        say(f"This app needs Python {need} or newer, but it is using Python {sys.version.split()[0]}.")
        say(f"Install Python {ai_python()} from python.org, delete the .venv folder next to the Start file,")
        say("then run the Start file again.")
        return False
    state = load_state()
    # The record lives in data/, which can outlive .venv (deleted, rebuilt, or data/ copied to a new
    # version). Only trust it for this same environment and while the core parts are really there.
    if any(state.get(k) != v for k, v in this_python().items()) or not all(map(installed, CORE_MODULES)):
        state = this_python()
    core = file_hash(ROOT / "requirements.txt")
    if state.get("core") != core:
        say("Installing the app's components. This needs internet and only happens once...")
        say()
        pip_install(["--upgrade", "pip"], quiet=True)
        if not pip_install(["-r", str(ROOT / "requirements.txt")]):
            say()
            say("Installation failed (the lines above say why). Most often it's the internet connection:")
            say("check it, then run the Start file again.")
            return False
        state.update(core=core, last_update=time.time())
        for name, *_ in OPTIONAL_PARTS:  # a new version gets a fresh chance at the optional parts
            state.pop(f"{name}_tries", None)
        save_state(state)
    for name, args, module, label, fallback in OPTIONAL_PARTS:
        if state.get(f"{name}_ok") and installed(module):
            continue
        tries = state.get(f"{name}_tries", 0)
        if tries >= MAX_TRIES and time.time() - state.get(f"{name}_last_try", 0) < RETRY_AFTER_SECONDS:
            say(f"(Not installing {label} this time: it failed on the last few starts.")
            say(f" The app will try again tomorrow. {fallback})")
        else:
            say(f"Installing {label}...")
            ok = pip_install(args, quiet=tries > 0)
            state.update({f"{name}_ok": ok, f"{name}_tries": 0 if ok else tries + 1,
                          f"{name}_last_try": time.time()})
            save_state(state)
            if ok:
                continue
            say(f"(Skipped: {label} couldn't be installed. {fallback})")
        # Shown on waiting days too, or the way out is only shown once a day
        if name == "ai" and local_ai_unsupported():
            say(f"(The free AI transcriber doesn't work with Python {sys.version_info[0]}.{sys.version_info[1]} "
                f"yet. To get it, install Python {ai_python()} from python.org,")
            say(" delete the .venv folder next to the Start file, then run the Start file again.)")
    importlib.invalidate_caches()  # so modules installed just now are found on import
    return True


def update_engine() -> None:
    """Sites change often and yt-dlp keeps up, so fetch its newest version about once a day."""
    state = load_state()
    if time.time() - state.get("last_update", 0) < UPDATE_EVERY_SECONDS:
        return
    say("Checking for video-engine updates...")
    if pip_install(["--upgrade", "--timeout", "10", "--retries", "1",
                    "yt-dlp[default,curl-cffi]", "youtube-transcript-api<2"], quiet=True, timeout=180):
        state["last_update"] = time.time()
        save_state(state)


def _local_get(url: str, timeout: float = 1.5) -> dict | None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never send localhost to a proxy
    try:
        with opener.open(url, timeout=timeout) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":  # like the server itself: a port that was just closed counts as free
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def open_when_ready(url: str) -> None:
    def wait_and_open():
        for _ in range(100):
            if _local_get(url + "/api/status", timeout=1):
                webbrowser.open(url)
                return
            time.sleep(0.2)
    threading.Thread(target=wait_and_open, daemon=True).start()


def main() -> int:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    no_browser = "--no-browser" in sys.argv

    existing = _local_get(f"http://127.0.0.1:{FIRST_PORT}/api/status")
    if existing and existing.get("app") == "Social Toolkit":
        say(f"Social Toolkit is already running at http://127.0.0.1:{FIRST_PORT}")
        if not no_browser:
            webbrowser.open(f"http://127.0.0.1:{FIRST_PORT}")
        return 0

    if "--skip-install" not in sys.argv:
        if not ensure_installed():
            return 1
        update_engine()

    port = next((p for p in range(FIRST_PORT, FIRST_PORT + 40) if port_free(p)), None)
    if port is None:
        say("No free port found to run the app on.")
        return 1
    url = f"http://127.0.0.1:{port}"

    import uvicorn
    from toolkit.server import app

    say()
    say(f"Social Toolkit is running at {url}")
    say("Keep this window open while you use the app. Close it (or press Ctrl+C) to quit.")
    say()
    if not no_browser:
        open_when_ready(url)
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
