#!/usr/bin/env python3
"""Start Social Toolkit.

Installs anything missing (first run only), checks for video-engine updates about once a day,
then starts the app on this computer and opens it in your browser.
Run it with the Start file for your system rather than directly.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import site
import socket
import subprocess
import sys
import textwrap
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# The same folder as it was opened. resolve() turns a mapped network drive (Z:\...) into \\server\share\...,
# which cmd.exe can't work in; the Start file is run from this one instead (see hand_over_to_start_file).
HERE = Path(os.path.abspath(__file__)).parent
DATA = ROOT / "data"
STATE_FILE = DATA / "install-state.json"
LOCK_FILE = DATA / "app.lock"  # held while this copy of the app runs (see take_lock)
RUNNING_FILE = DATA / "running.json"  # where it runs: {"port", "pid", "browser"}
UPDATE_NOW_FILE = DATA / "update-engine-now"  # left by the app when a site changed: update at the next start
STABLE_FILE = DATA / "stable-engine"  # if it exists, stay on yt-dlp's stable releases (like --stable-engine)
# Left by the app when the Claude part is installed but didn't load (toolkit/nexlev.py): checked at the next start
CHECK_CLAUDE_FILE = DATA / "check-claude-part"
# What the app loads from the Claude part to connect to NexLev (toolkit/nexlev.py, _load_sdk)
CLAUDE_PART_IMPORTS = "import mcp.client.auth, mcp.client.session, mcp.client.streamable_http"
CHECK_QUIET_SECONDS = 5  # a check of that part that takes longer says what the black window is waiting for
ANSI_CODES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FIRST_PORT = 8765
UPDATE_EVERY_SECONDS = 20 * 3600
WAIT_FOR_OTHER_SECONDS = 600  # a second copy waits this long for the first to finish starting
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
    # Only where Deno can't be installed (see node_needed): the Deno package has no Windows-on-ARM version.
    ("node", ["nodejs-wheel-binaries>=22"], "nodejs_wheel", "the YouTube helper (Node)",
     "Some YouTube downloads may not work."),
    ("ai", ["-r", str(ROOT / "requirements-ai.txt")], "faster_whisper",
     "the free AI transcriber (about 350 MB)",
     "You can still use a free Groq key in Settings for AI transcription."),
    # Its own part, so existing installs get it and a failure here can't hold back the transcriber
    ("ocr", ["rapidocr>=3.10.1", "onnxruntime"], "rapidocr", "the on-screen text reader (about 190 MB)",
     "On-screen text will be read by the AI only."),
    # The Claude app connection (toolkit_mcp.py). Not in requirements.txt: on Windows mcp brings pywin32 and other
    # packages built separately for each Python version, which may not exist yet for a brand-new Python, and
    # anything in requirements.txt that fails to install stops the whole app from starting.
    ("claude", ["mcp>=2.3,<3"], "mcp", "the Claude app connection",
     "Everything else works; only using Social Toolkit in the Claude app has to wait."),
)
# Parts that need onnxruntime, which has ready-made packages only up to ai_python()
NEEDS_ONNXRUNTIME = {"ai": "the free AI transcriber", "ocr": "the on-screen text reader"}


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


def python_rule():
    """toolkit/python_rule.py: which Pythons the free AI parts work with, the rule the app itself uses too.
    Imported when first needed, from this folder: run.py may be opened from anywhere, with -I (which leaves this
    folder off the import path), or copied out of its folder (where it only hands over to the Start file)."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from toolkit import python_rule as rule

    return rule


def ai_python() -> str:
    """Newest Python the free AI transcriber's onnxruntime has ready-made packages for."""
    return python_rule().ai_python()


def local_ai_unsupported() -> bool:
    return python_rule().too_new(newest=ai_python())


def node_needed(state: dict) -> bool:
    """Node stands in for Deno where Deno can't be installed, not after a passing network problem."""
    if state.get("deno_ok") and installed("deno"):
        return False
    no_deno_package = sys.platform == "win32" and platform.machine().lower() not in ("amd64", "x86_64")
    return no_deno_package or state.get("deno_tries", 0) >= MAX_TRIES


def ensure_installed() -> bool:
    if sys.version_info < MIN_PYTHON:
        need = ".".join(map(str, MIN_PYTHON))
        say(f"This app needs Python {need} or newer, but it is using Python {sys.version.split()[0]}.")
        say(f"Install Python {ai_python()} from python.org, delete the .venv folder next to the Start file,")
        say("then run the Start file again.")
        return False
    pth_before = pth_files()  # to read the ones the installs below add (see read_new_pth_files)
    state = load_state()
    # The record lives in data/, which can outlive .venv (deleted, rebuilt, or data/ copied to a new
    # version). Only trust it for this same environment and while the core parts are really there.
    if any(state.get(k) != v for k, v in this_python().items()) or not all(map(installed, CORE_MODULES)):
        state = this_python()
    core = file_hash(ROOT / "requirements.txt")
    if state.get("core") != core:
        # Not "only once": after an update of the app or a switch to another Python it happens again
        say("Installing the app's components. This needs internet and takes a few minutes...")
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
    too_new: list[str] = []
    for name, args, module, label, fallback in OPTIONAL_PARTS:
        if state.get(f"{name}_ok") and installed(module):
            continue
        if name == "node" and not node_needed(state):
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
        if name in NEEDS_ONNXRUNTIME and local_ai_unsupported():
            too_new.append(NEEDS_ONNXRUNTIME[name])
    if too_new:
        say_python_too_new(too_new)
    read_new_pth_files(pth_before)
    importlib.invalidate_caches()  # so modules installed just now are found on import
    with contextlib.suppress(Exception):  # only a check: it never stops the app from starting
        check_claude_part(state)
    return True


# --------------------------------------------------------------------------- what was installed works right away

def site_folders() -> list[str]:
    """The folders whose .pth files Python reads when it starts, in its order: the user's own one first (only where
    this Python uses it), then this environment's site-packages."""
    folders: list[str] = []
    with contextlib.suppress(Exception):  # an unusual Python (an old virtualenv's site.py) has no folders to give
        user = site.getusersitepackages()
        on_path = {os.path.normcase(os.path.abspath(p)) for p in sys.path if isinstance(p, str) and p}
        if site.ENABLE_USER_SITE and os.path.normcase(os.path.abspath(user)) in on_path:
            folders.append(user)
    with contextlib.suppress(Exception):
        folders += [folder for folder in site.getsitepackages() if os.path.isdir(folder)]
    return list(dict.fromkeys(folders))  # Windows lists the environment's own folder too, but never twice


def pth_files() -> dict:
    """The .pth files Python would read at its next start, with their size and time:
    {(folder, name): (size, modified)}, folder by folder in Python's order. Never fails: at worst it finds none."""
    found: dict = {}
    for folder in site_folders():
        try:
            names = sorted(name for name in os.listdir(folder) if name.endswith(".pth") and not name.startswith("."))
        except Exception:  # noqa: BLE001 - an unreadable folder: Python can't read it either
            continue
        for name in names:  # the ones site.py reads
            try:
                st = os.stat(os.path.join(folder, name))
            except Exception:  # noqa: BLE001
                continue
            found[(folder, name)] = (st.st_size, st.st_mtime_ns)
    return found


def read_new_pth_files(before: dict) -> None:
    """Python reads .pth files only when it starts. Read the ones the installs just added or changed, the way Python
    will at the next start, so what was installed works in this start too.

    On Windows the Claude part (which NexLev uses too) needs pywin32, whose modules are found only through the lines
    of its pywin32.pth: without this, connecting NexLev failed until the app was started again. Path lines are added
    when their folder exists and isn't on the path yet, and "import" lines run once; files that didn't change aren't
    read again. Nothing here may stop the app: a problem is passed over without a word.

    Not done: the <name>.start files of Python 3.15 and newer (PEP 829), whose entry points then take the place of a
    .pth file's import lines. None of the app's parts uses one; if one does, it runs from the next start.
    """
    try:
        now = pth_files()
        folders = list(dict.fromkeys(folder for folder, _ in now))
        changed = sorted((key for key, stamp in now.items() if before.get(key) != stamp),
                         key=lambda key: (folders.index(key[0]), key[1]))
    except Exception:  # noqa: BLE001
        return
    for folder, name in changed:
        try:
            # Python's own reader (with known_paths None it starts from the path as it is now). It writes a line that
            # fails to the black window; that goes nowhere here.
            with contextlib.redirect_stderr(io.StringIO()):
                site.addpackage(folder, name, None)
        except Exception:  # noqa: BLE001
            pass


# --------------------------------------------------------------------------- the Claude part, checked again

def check_claude_part(state: dict) -> None:
    """The app left CHECK_CLAUDE_FILE: the Claude app connection (which NexLev uses too) is installed, but the app
    couldn't load it. See whether it loads now, in a new Python as the app's next start would.

    If it does, nothing is said. If not, the black window says so and what to do, and the install record lets the
    next start ask pip for it again (its tries counted as usual). Never with --force-reinstall: on Windows pip
    replacing files the Claude app's copy of Social Toolkit has open can leave things more broken. Nothing here may
    stop the app from starting.
    """
    if not CHECK_CLAUDE_FILE.exists():
        return
    # A quick check says nothing; a slow one says what the wait is for, so the black window doesn't look stuck
    slow = threading.Timer(CHECK_QUIET_SECONDS, say, ["Checking the Claude app connection (this can take a minute)..."])
    slow.daemon = True
    slow.start()
    try:
        # Its error in plain text: a Python 3.13 or newer colours it when FORCE_COLOR or PYTHON_COLORS is set
        done = subprocess.run([sys.executable, "-c", CLAUDE_PART_IMPORTS], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=60,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHON_COLORS": "0"})
        error = None if done.returncode == 0 else last_line(done.stderr) or f"it stopped with code {done.returncode}"
    except subprocess.TimeoutExpired:
        error = "it took more than a minute to load"
    except Exception:  # noqa: BLE001 - couldn't check now (the marker stays, so the next start checks)
        return
    finally:
        slow.cancel()
    if error and installed("mcp"):  # not installed at all: the optional-part step above has said so already
        try:
            state["claude_ok"] = False  # the optional-part step installs it again next time
            save_state(state)
        except Exception:  # noqa: BLE001 - a read-only data folder: still say what's wrong
            pass
        say_claude_part_broken(error)
    with contextlib.suppress(OSError):
        CHECK_CLAUDE_FILE.unlink()


def last_line(output: bytes | str | None) -> str:
    """The last line of an error's output ("ModuleNotFoundError: No module named 'pywintypes'"), cut to 160
    characters."""
    text = output.decode("utf-8", "replace") if isinstance(output, bytes) else output or ""
    text = ANSI_CODES.sub("", text)  # colours, which a console that doesn't read them shows as odd characters
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    last = lines[-1] if lines else ""
    return last if len(last) <= 160 else last[:159].rstrip() + "…"


def say_claude_part_broken(error: str) -> None:
    quit_claude = {"win32": " (right-click its icon near the clock and choose Quit)",
                   "darwin": " (press Cmd+Q in Claude)"}.get(sys.platform, "")
    say()
    say("The Claude app connection (NexLev uses it too) is installed but doesn't start:")
    say("  " + error)
    text = (f"If you added Social Toolkit to the Claude app, quit Claude{quit_claude}. Then close this window and "
            "start Social Toolkit again. If this message comes back, send a picture of this window to whoever "
            "helps you.")
    for line in textwrap.wrap(text, 104):
        say(line)
    say()


def say_python_too_new(parts: list[str]) -> None:
    """Starting again can't fix these, only another Python: say which one. The app's transcript error says the same
    (toolkit/whisper_engine.py). Right after a switch to that Python failed (see switch_pending), it is installed
    already, so it isn't asked for again."""
    rule = python_rule()
    names = " and ".join(parts)
    text = (f"{names[0].upper() + names[1:]} {'don' if len(parts) > 1 else 'doesn'}'t work with Python "
            f"{rule.this_version()} {rule.yet()}. ")
    groq = NEEDS_ONNXRUNTIME["ai"] in parts  # transcripts have a quicker way out
    pending = switch_pending()
    if pending:
        text += (f"Python {pending} is installed, but the app couldn't switch over to it just now, as the lines "
                 "above say. It tries again the next time the app starts.")
        if groq:
            text += " Meanwhile you can use a free Groq key (Settings > AI transcription)."
    elif groq:
        text += "Quickest fix: use a free Groq key (Settings > AI transcription). Or " + rule.switch_advice(ai_python())
    else:
        text += f"To get {'them' if len(parts) > 1 else 'it'}, " + rule.switch_advice(ai_python())
    for number, line in enumerate(textwrap.wrap(f"({text})", 104)):
        say(line if number == 0 else " " + line)


def engine_spec(deno: bool, nightly: bool, leave: str | None = None) -> str:
    """What pip is asked for. ">=0.0.dev0" allows pre-releases for yt-dlp alone (unlike --pre): its nightly
    builds. The deno extra moves Deno up only when yt-dlp needs a newer one.

    leave: the nightly build installed now, when moving to the stable releases. pip keeps an installed nightly
    that is newer than the newest stable release; ruling it out gets that release, older or newer.
    """
    spec = f"yt-dlp[default,curl-cffi{',deno' if deno else ''}]"
    return spec + (">=0.0.dev0" if nightly else f"!={leave}" if leave else "")


def stable_engine() -> bool:
    """The user chose yt-dlp's stable releases instead of its nightly builds."""
    return "--stable-engine" in sys.argv or STABLE_FILE.exists()


def nightly_build(version: str | None) -> bool:
    """A nightly build or other test version ("2026.12.07.232651dev"), not a stable release."""
    return bool(re.search(r"(dev|a|b|c|rc|alpha|beta|pre|preview)[-_.]?\d*$", (version or "").split("+")[0], re.I))


def package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def engine_starts() -> bool:
    """The newly installed yt-dlp can be loaded (checked in a fresh Python: this one may have old copies)."""
    try:
        return subprocess.call([sys.executable, "-c", "import yt_dlp"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=60) == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def update_engine() -> bool:
    """Sites change often and yt-dlp keeps up, so fetch its newest version about once a day.

    It comes from yt-dlp's nightly builds, the channel yt-dlp recommends to regular users: its stable releases
    can go two or three months without the fix for a site that changed. The app asks for an update at the next
    start, whatever the time, when a site's page couldn't be read (UPDATE_NOW_FILE). Choosing the stable
    releases (in case a nightly broke a site) takes effect at the next start too.

    False only when the video engine was left unable to start, so the app can't run.
    """
    state = load_state()
    asked = UPDATE_NOW_FILE.exists()
    nightly = not stable_engine()
    before = package_version("yt-dlp")
    leave = before if not nightly and nightly_build(before) else None
    switching = leave is not None and state.get("engine_channel") != "stable"
    if not asked and not switching and time.time() - state.get("last_update", 0) < UPDATE_EVERY_SECONDS:
        return True
    say("Switching the video engine to its stable version..." if switching else "Checking for video-engine updates...")
    deno = bool(state.get("deno_ok")) and installed("deno")

    def upgrade(with_deno: bool) -> bool:
        return pip_install(["--upgrade", "--timeout", "10", "--retries", "1", engine_spec(with_deno, nightly, leave),
                            "youtube-transcript-api<2"], quiet=True, timeout=180)

    ok = upgrade(deno) or (deno and upgrade(False))  # a slow Deno download must not hold back yt-dlp
    if ok and not engine_starts() and before:
        if pip_install(["--timeout", "10", "--retries", "1", f"yt-dlp=={before}"], quiet=True, timeout=180):
            say("(The newest video engine didn't start on this computer, so the one you had was put back.")
            say(" The app will try a newer one tomorrow.)")
        else:
            ok = False  # nothing recorded, so the next start tries again
            if not engine_starts():
                say("The newest video engine didn't start on this computer, and the one you had couldn't be")
                say("put back. Check the internet connection, then run the Start file again.")
                return False
    if ok:  # after a put-back too: the next nightly will likely have the fix, no point retrying today
        state.update(last_update=time.time(), engine_channel="nightly" if nightly else "stable")
        save_state(state)
    if asked:
        try:
            UPDATE_NOW_FILE.unlink()
        except OSError:
            pass
    return True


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


_lock_handle = None  # the open lock file: the lock lasts while it stays open


def take_lock() -> bool:
    """True when no other copy of the app is starting or running from this folder.

    Two copies at once would run two installs into the same .venv (pip doesn't guard against that), which can
    leave it broken. The system lets go of the lock when the process ends, however it ends, so it can't go stale.
    """
    global _lock_handle
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        handle = open(LOCK_FILE, "a+")
    except OSError:
        return True  # nowhere to keep a lock (a read-only folder): that mustn't stop the app
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        # Only "another copy has it" counts: a drive that can't lock files at all mustn't stop the app.
        return not (isinstance(exc, BlockingIOError) or exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK))
    _lock_handle = handle
    return True


def note_running(port: int, browser: bool) -> None:
    """Tell a second copy where this one runs, and whether this one opens the browser itself."""
    try:
        RUNNING_FILE.write_text(json.dumps({"port": port, "pid": os.getpid(), "browser": browser}),
                                encoding="utf-8")
    except OSError:
        pass


def _running() -> dict:
    try:
        info = json.loads(RUNNING_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def wait_for_other(no_browser: bool) -> int:
    """Another copy of the app holds the lock: open that one in the browser rather than start a second one.

    If it's still starting (a first install can take minutes), wait for it, so this window says what's going on.
    """
    deadline = time.time() + WAIT_FOR_OTHER_SECONDS
    waited = False
    while True:
        info = _running()
        port = info.get("port") if isinstance(info.get("port"), int) else FIRST_PORT
        url = f"http://127.0.0.1:{port}"
        status = _local_get(url + "/api/status")
        if status and status.get("app") == "Social Toolkit":
            if waited:
                say(f"It's ready at {url}")
            else:
                say(f"Social Toolkit is already running at {url}")
            # Once it has finished starting, the other window opens the browser itself (unless told not to).
            if not no_browser and (not waited or info.get("browser") is False):
                webbrowser.open(url)
            return 0
        if not waited:
            say("Social Toolkit is already starting in another window. It will open in your browser when it's "
                "ready; you can close this window.")
            waited = True
        if time.time() >= deadline:
            return 0
        time.sleep(2)


def quick_edit_off() -> None:
    """Windows: stop a click in the black window from pausing the app.

    With QuickEdit on (the old console's default), a click starts selecting text and anything written to the window
    waits until the selection ends, so the app seems frozen until a key is pressed. Text can still be copied with
    Mark in the window's right-click menu. Windows Terminal doesn't pause and ignores this.
    """
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = wintypes.HANDLE
        handle = k32.GetStdHandle(-10)  # the window's input
        mode = wintypes.DWORD()
        if k32.GetConsoleMode(handle, ctypes.byref(mode)):
            k32.SetConsoleMode(handle, (mode.value & ~0x0040) | 0x0080)  # QuickEdit off; 0x80 makes it stick
    except Exception:  # noqa: BLE001 - no console (started some other way): nothing to change
        pass


# Set by the Start files when they run run.py: they can make the app's .venv again when asked. run.py asks by ending
# with SWITCH_PYTHON (75, "try again" in the usual list of exit codes); the Start file then deletes the .venv and
# looks for a Python again. Older Start files don't set it, so they are never asked. The Start files set it for their
# first run of run.py only, so they are asked at most once per start.
CAN_REBUILD = "SOCIAL_TOOLKIT_CAN_REBUILD"
SWITCH_PYTHON = 75


def switch_file() -> Path:
    """Notes the too-new Python the app last switched away from (see python_to_switch_to)."""
    return DATA / "python-switch.json"


def own_environment() -> bool:
    """This Python is the app's own .venv, the one next to the Start file, which the Start file makes."""
    try:
        here, own = Path(sys.prefix).resolve(), (ROOT / ".venv").resolve()
    except (OSError, RuntimeError):
        return False
    return os.path.normcase(str(here)) == os.path.normcase(str(own))


def start_file_python(windows: bool = os.name == "nt") -> str | None:
    """The Python the Start file would make the .venv with now, as "3.13": the first of its usual versions that runs
    (see python_rule.START_FILE_VERSIONS). Asked the way the Start file asks, so the answer is the one it will find:
    Start-Windows.bat runs "py -3.13" and so on with the Python install manager's automatic installs off and no
    input, and only an exit code of exactly 0 counts; start.sh runs python3.13 and so on from the PATH. None when it
    would find none of them: it then takes the newest Python, too new again."""
    launcher = shutil.which("py") if windows else None
    if windows and not launcher:
        return None
    show = "import sys; print('%d.%d' % sys.version_info[:2])"
    for version in python_rule().START_FILE_VERSIONS:
        if windows:
            command = [launcher, f"-{version}", "-c", show]
        else:
            found = shutil.which(f"python{version}")
            if not found:
                continue
            # start.sh's first choice: one that can also make the app's environment (on Debian and Ubuntu that
            # takes a package of its own, python3.X-venv). Asking for one that can't would lose the .venv for nothing.
            command = [found, "-c",
                       show + "; import venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 11) else 1)"]
        try:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  env={**os.environ, "PYTHON_MANAGER_AUTOMATIC_INSTALL": "false"}, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            shown = re.findall(r"^(\d+\.\d+)\s*$", (done.stdout or b"").decode(errors="replace"), re.M)
            return shown[-1] if shown else version
    return None


def venv_stamp() -> str | None:
    """Which .venv this is: when its pyvenv.cfg was written, which is new each time the Start file makes the .venv.
    None when that can't be read."""
    try:
        return str((Path(sys.prefix) / "pyvenv.cfg").stat().st_mtime_ns)
    except OSError:
        return None


def _switch_note() -> dict:
    try:
        note = json.loads(switch_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return note if isinstance(note, dict) else {}


def switch_pending() -> str | None:
    """The Python this same .venv asked to be switched over to just now (as "3.14"), when the switch didn't happen:
    the Start file couldn't move the .venv (a program still used a file in it, say) or make the new one, said why,
    and started run.py again in the same window, without the variable (see python_to_switch_to). None otherwise:
    when the Start file starts run.py with the variable, run.py asks again instead."""
    if os.environ.get(CAN_REBUILD) == "1":
        return None
    note, stamp = _switch_note(), venv_stamp()
    to = note.get("to")
    if stamp and note.get("venv") == stamp and note.get("from") == python_rule().this_version() and isinstance(to, str):
        return to
    return None


def forget_switch() -> None:
    """This Python suits the AI parts (after a switch, say), so a .venv made later with a too-new one may switch."""
    try:
        switch_file().unlink()
    except OSError:
        pass


def python_to_switch_to() -> str | None:
    """The Python to move the app over to, as "3.14", or None to start as usual.

    The app's .venv is made once, with the Python the Start file found then. When that Python is too new for the
    free AI parts and a Python they work with is installed later, only a new .venv helps; the Start file makes it
    when asked. Asked only when all of these hold: a current Start file started run.py and can make the .venv again;
    this is that .venv; its Python is too new for the AI parts, which aren't installed in it; --skip-install wasn't
    given; the Start file would now find a Python they work with; and the app hasn't switched away from this same
    Python before. The switch is noted in data/ before asking, so one that ends on the same Python again can never
    go round in circles; without the note, nothing is asked. The note names the .venv that asked: while that same
    .venv is still here, the Start file couldn't move it (a program still used a file in it, say) or make the new
    one and put it back, so the switch never happened and the next start asks again.
    """
    rule = python_rule()
    if not local_ai_unsupported():
        forget_switch()
        return None
    if ("--skip-install" in sys.argv or os.environ.get(CAN_REBUILD) != "1" or not own_environment()
            or (installed("faster_whisper") and installed("rapidocr"))):  # newer packages came out: they work here
        return None
    this = rule.this_version()
    note, stamp = _switch_note(), venv_stamp()
    if note.get("from") == this and not (stamp and note.get("venv") == stamp):
        return None
    found = start_file_python()
    if not found or rule.too_new(rule.as_tuple(found), ai_python()) or rule.as_tuple(found) < MIN_PYTHON:
        return None
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        switch_file().write_text(json.dumps({"from": this, "to": found, "venv": stamp}), encoding="utf-8")
    except OSError:
        return None
    return found


# Given to the Start file when run.py hands over to it (see launch): the first so that run.py never hands over
# twice, the second so the Start file can fall back on the Python run.py was opened with when it finds no other
HANDED_OVER = "SOCIAL_TOOLKIT_FROM_START_FILE"
OPENED_WITH = "SOCIAL_TOOLKIT_PYTHON"


def system_wide_python() -> bool:
    """A Python installed for the whole computer: not a virtual environment such as the Start file's .venv, nor
    a conda environment made for a project (both made on purpose). Conda's base environment counts as installed
    for the whole computer: conda itself runs from it (its condabin folder), and the app's parts don't belong in
    it."""
    prefix = Path(sys.prefix)
    if (prefix / "conda-meta").is_dir() and not (prefix / "condabin").is_dir():
        return False
    return sys.prefix == getattr(sys, "base_prefix", sys.prefix)


def should_hand_over(windows: bool = os.name == "nt") -> bool:
    """run.py was opened with a system-wide Python: double-clicked, say, as "run" on a Windows that hides the
    .py. Going on would install the app's parts into that Python, whatever its version, rather than into the
    app's own .venv, which the Start file makes from the best Python on this computer."""
    if not system_wide_python() or "--skip-install" in sys.argv or os.environ.get(HANDED_OVER):
        return False
    if windows:
        return True  # the Start file runs in this window, or in a window of its own when there is none
    # On a Mac or Linux this process turns into start.sh: only in a terminal, where its messages can be read, and
    # not under IDLE (Run Module), which ends a run whose process turns into another program
    return os.isatty(1) and "idlelib" not in sys.modules


def opened_with() -> str | None:
    """The Python running run.py, for the Start file's last resort: python.exe rather than pythonw.exe, which has
    no window for the setup's messages."""
    if not sys.executable:
        return None
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        return str(exe.parent / "python.exe")
    return str(exe)


def hand_over_to_start_file(windows: bool = os.name == "nt") -> int | None:
    """Run this system's Start file in this window instead. None when there's no Start file to run."""
    name = "Start-Windows.bat" if windows else "start.sh"
    # The folder as opened first (see HERE), then the real one: a run.py linked from another folder
    start = next((folder / name for folder in (HERE, ROOT) if (folder / name).is_file()), None)
    bash = None if windows else shutil.which("bash")
    if start is None or not (windows or bash):
        return None
    flags = [arg for arg in sys.argv[1:] if re.fullmatch(r"--[a-z][a-z-]*", arg)]  # the app's own options
    env = {**os.environ, HANDED_OVER: "1"}
    if opened_with():
        env[OPENED_WITH] = opened_with()
    say(f"Starting through {start.name}, which gives the app its own copy of the best Python on this computer...")
    say()
    if windows:
        # cmd /c drops the outer pair of quotes and keeps the ones around the path, so a folder name with
        # spaces or & in it stays whole. The folder as opened: a mapped drive's letter, which cmd can work in.
        comspec = os.environ.get("ComSpec") or "cmd.exe"
        extra = "".join(f" {flag}" for flag in flags)
        try:
            return subprocess.call(f'"{comspec}" /c ""{start}"{extra}"', env=env, cwd=str(start.parent))
        except KeyboardInterrupt:  # Ctrl+C also reaches the app in this window, which stops
            return 0
    os.execve(bash, [bash, str(start), *flags], env)
    return 0  # not reached: the Start file takes over this process


def launch() -> int:
    """What running run.py does: hand over to the Start file when that's needed (see should_hand_over), or else
    start the app here. Separate from main(), so code that calls main() never runs a Start file."""
    if should_hand_over():
        handed = hand_over_to_start_file()
        if handed is not None:
            return handed
    return main()


def main() -> int:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    no_browser = "--no-browser" in sys.argv
    quick_edit_off()

    if not take_lock():
        return wait_for_other(no_browser)
    # This is the only copy started from this folder, so it doesn't look for a copy on the first port: one that
    # answers there runs from another folder (an older version, say), and this one starts on the next free port.

    newer = python_to_switch_to()
    if newer:  # before installing anything into a .venv that is about to go
        say(f"Python {newer} is installed on this computer now. Switching the app over to it, so the free AI")
        say("transcriber can be installed. This takes a few minutes.")
        say()
        return SWITCH_PYTHON

    if "--skip-install" not in sys.argv:
        if not ensure_installed() or not update_engine():
            return 1

    port = next((p for p in range(FIRST_PORT, FIRST_PORT + 40) if port_free(p)), None)
    if port is None:
        say("No free port found to run the app on.")
        return 1
    url = f"http://127.0.0.1:{port}"
    note_running(port, not no_browser)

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
    sys.exit(launch())
