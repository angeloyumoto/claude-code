#!/usr/bin/env python3
"""Start Social Toolkit.

Installs anything missing (first run only), checks for video-engine updates about once a day,
then starts the app on this computer and opens it in your browser.
Run it with the Start file for your system rather than directly.
"""

from __future__ import annotations

import hashlib
import json
import os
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
OPTIONAL_PARTS = (
    ("deno", ["deno>=2.5"], "the YouTube helper (Deno)",
     "Some YouTube downloads may not work."),
    ("ai", ["-r", str(ROOT / "requirements-ai.txt")], "the free AI transcriber (about 350 MB)",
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


def ensure_installed() -> bool:
    state = load_state()
    core = file_hash(ROOT / "requirements.txt")
    if state.get("core") != core:
        say("Installing the app's components. This needs internet and only happens once...")
        say()
        pip_install(["--upgrade", "pip"], quiet=True)
        if not pip_install(["-r", str(ROOT / "requirements.txt")]):
            say()
            say("Installation failed. Check your internet connection, then run the Start file again.")
            return False
        state.update(core=core, last_update=time.time())
        save_state(state)
    for name, args, label, fallback in OPTIONAL_PARTS:
        tries = state.get(f"{name}_tries", 0)
        if state.get(f"{name}_ok") or tries >= 3:
            continue
        say(f"Installing {label}...")
        ok = pip_install(args, quiet=tries > 0)
        state[f"{name}_ok"], state[f"{name}_tries"] = ok, tries + 1
        save_state(state)
        if not ok:
            say(f"(Skipped: {label} couldn't be installed. {fallback})")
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
