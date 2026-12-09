"""Using Social Toolkit in the Claude app: finding Claude on this computer, adding Social Toolkit to it (as a
desktop extension, in Claude's settings file, or with Claude Code's command), checking that Claude can start it,
and the limits on what Claude may do (paid services, videos described a day).

Claude starts toolkit_mcp.py (next to run.py) with the app's own Python. That program talks to the open app at
127.0.0.1, the way the page does, and never reads the settings file, so Claude never gets a key.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from . import __version__, settings, vision
from .analytics import PROFILE_KINDS
from .errors import ToolkitError
from .platforms import classify, split_urls

SERVER_NAME = "social-toolkit"  # the name Claude knows it by, in its settings file and in Claude Code
BUNDLE_NAME = "Social Toolkit.mcpb"
CONFIG_NAME = "claude_desktop_config.json"
MSIX_PACKAGE = "Claude_pzs8sxrjxfjjc"  # the Claude app's package on Windows (Microsoft Store and claude.ai/download)
KEEP_BACKUPS = 5
TEST_SECONDS = 30  # Claude Code gives a program this long to start
# What Claude starts the program with, wherever it's added: Windows may otherwise read and write in another code page
BRIDGE_ENV = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
FREE_DESCRIBE = ("none", "ollama")  # Describe video without a bill: No AI, and Ollama on this computer
PAID_ENGINES = ("groq", "openai")  # transcription billed to the user's own account
CARD = "Use Social Toolkit in Claude"  # the Settings card, and the names of its switch and its number:
SPEND_SWITCH = "Let Claude use paid services"
PER_DAY_LABEL = "Most videos Claude may describe a day"
NOT_INSTALLED = ("The Claude app connection isn't installed yet. Close Social Toolkit and open it again with the "
                 "Start file to finish installing this part.")
DOWNLOAD_CLAUDE = "The Claude app isn't on this computer yet. Install it from claude.ai/download"

EXAMPLES = [
    "Get the transcript of this video with Social Toolkit: [paste a YouTube link]",
    "Use Social Toolkit to show this channel's best videos and how far above its usual views they did: "
    "[paste a channel link]",
    "Get the transcripts of that channel's 3 best videos and tell me what their first 30 seconds have in common.",
    "Download this video's sound as an MP3 with Social Toolkit: [paste a link]",
    "Describe this video scene by scene with Social Toolkit, and tell me what it costs before you start: "
    "[paste a link]",
    "Find outlier videos in my niche with NexLev, then get their transcripts with Social Toolkit.",
]
# For the extension's page in Claude: the tools toolkit_mcp.py offers (a test checks the two lists match)
TOOLS = [
    ("toolkit_status", "Whether Social Toolkit is open and what it's set up to do"),
    ("get_transcript", "The transcript of a video or post"),
    ("start_transcripts", "Transcripts of up to 10 videos at once"),
    ("check_jobs", "Wait for long jobs and see how far they got"),
    ("get_result", "Read a long result a page at a time"),
    ("cancel_job", "Stop a job"),
    ("download_media", "Save a video or its sound to your download folder"),
    ("channel_stats", "A channel's or profile's numbers and its best videos"),
    ("describe_plan", "Who would describe a video, and whether that costs money"),
    ("describe_video", "Describe a video scene by scene"),
]


def _windows(platform: str | None = None) -> bool:
    return (platform or sys.platform).startswith("win")


# --------------------------------------------------------------------------- what Claude runs

def venv_python(platform: str | None = None) -> Path:
    """The app's own Python, which the Start file makes: Claude starts the program with it (never "python" or "py":
    the Claude app on Windows sees only the computer-wide PATH)."""
    venv = settings.ROOT / ".venv"
    return venv / "Scripts" / "python.exe" if _windows(platform) else venv / "bin" / "python"


def bridge_script() -> Path:
    return settings.ROOT / "toolkit_mcp.py"


def mcp_installed() -> bool:
    """The "mcp" package, one of run.py's optional parts (OPTIONAL_PARTS), is in this Python."""
    try:
        return importlib.util.find_spec("mcp") is not None
    except (ImportError, ValueError):
        return False


def ready() -> bool:
    return mcp_installed() and venv_python().is_file() and bridge_script().is_file()


def server_entry(python: str, script: str) -> dict:
    """Social Toolkit's entry in Claude's settings file: absolute paths only, as the Claude app starts programs in
    another folder (System32 on Windows, / on a Mac)."""
    return {"command": python, "args": [script], "env": dict(BRIDGE_ENV)}


# --------------------------------------------------------------------------- finding Claude

def find_desktop(platform: str | None = None, env: dict | None = None, home: Path | None = None) -> dict:
    """Where the Claude app keeps its settings file here: {"found", "where", "config_file", "home"}.

    home is Claude's own folder, which must exist before its settings file may be made. On Windows the Claude app is
    a packaged app: newer versions keep their settings in a Claude-Data folder of their own (as reported on Claude
    Code's issue tracker in 2026; Anthropic doesn't document it). Before that, once it has its own copy of the
    settings file (in its package folder), it reads only that copy; until then it reads the one in AppData, which a
    new copy in the package would hide, other servers and all.
    """
    platform = platform or sys.platform
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    if _windows(platform):
        local, roaming = env.get("LOCALAPPDATA"), env.get("APPDATA")
        classic = Path(roaming) / "Claude" / CONFIG_NAME if roaming else None
        data = _claude_data(Path(local)) if local else None
        if data is not None:
            return _desktop(True, "Claude app", data / CONFIG_NAME, data)
        package = Path(local) / "Packages" / MSIX_PACKAGE if local else None
        if package is not None and package.is_dir():
            own = package / "LocalCache" / "Roaming" / "Claude" / CONFIG_NAME
            file = own if own.exists() or classic is None or not classic.exists() else classic
            return _desktop(True, "Claude app", file, package)
        if classic is not None and classic.parent.is_dir():
            return _desktop(True, "Claude app", classic, classic.parent)
        old = Path(local) / "AnthropicClaude" if local else None  # the installer before the packaged app
        if old is not None and old.is_dir() and classic is not None:
            return _desktop(True, "Claude app", classic, old)
        return _desktop(False, None, classic, None)
    if platform == "darwin":
        support = home / "Library" / "Application Support" / "Claude"
        app = next((folder / "Claude.app" for folder in (Path("/Applications"), home / "Applications")
                    if (folder / "Claude.app").is_dir()), None)
        if support.is_dir() or app is not None:
            return _desktop(True, "Claude app", support / CONFIG_NAME, support if support.is_dir() else app)
        return _desktop(False, None, support / CONFIG_NAME, None)
    folder = home / ".config" / "Claude"  # Linux: only unofficial builds of the Claude app
    return _desktop(folder.is_dir(), "Claude app" if folder.is_dir() else None, folder / CONFIG_NAME,
                    folder if folder.is_dir() else None)


def _claude_data(local: Path) -> Path | None:
    """The folder newer Windows versions of the Claude app keep their settings in: %LOCALAPPDATA%\\Claude-Data, then
    the app's package name (in any capitals). None when there's none."""
    try:
        folders = [folder for folder in (local / "Claude-Data").iterdir() if folder.is_dir()]
        ours = [folder for folder in folders if folder.name.lower() == MSIX_PACKAGE.lower()]
        if ours:
            return ours[0]
        with_file = [folder for folder in folders if (folder / CONFIG_NAME).is_file()]  # a package name not known yet
        return max(with_file, key=lambda folder: (folder / CONFIG_NAME).stat().st_mtime, default=None)
    except OSError:
        return None


def _desktop(found: bool, where: str | None, file: Path | None, home: Path | None) -> dict:
    return {"found": found, "where": where, "config_file": file, "home": home}


def find_code(home: Path | None = None) -> bool:
    """Claude Code is here: its command, or the settings file it writes for each user."""
    home = Path.home() if home is None else home
    return bool(shutil.which("claude")) or (home / ".claude.json").is_file()


def code_command(python: str, script: str, platform: str | None = None) -> str:
    """The line that adds Social Toolkit to Claude Code for every folder, quoted for this computer's terminal."""
    if _windows(platform):
        quote = '"{}"'.format  # cmd and PowerShell both take double quotes; Windows paths can't hold one
    else:
        def quote(path: str) -> str:
            return "'" + path.replace("'", "'\"'\"'") + "'"
    return f"claude mcp add --scope user {SERVER_NAME} -- {quote(python)} {quote(script)}"


def _read_config(file: Path) -> dict:
    """Claude's settings file, read the way Claude may have saved it (with or without a BOM). Raises ValueError
    when it isn't a settings file this app can change safely, OSError when it can't be read."""
    text = file.read_bytes().decode("utf-8-sig")
    if not text.strip():
        return {}  # nothing in it to lose
    # A number too large to keep (1e400) or NaN/Infinity: written back, it would make the file one Claude can't read
    data = json.loads(text, parse_float=_finite, parse_constant=_not_a_number)
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise ValueError("not Claude's settings")
    return data


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("a number too large to keep")
    return number


def _not_a_number(name: str) -> float:
    raise ValueError(f"{name} isn't allowed in a settings file")


def in_config(file: Path | None, python: str, script: str) -> bool:
    """Claude's settings file already lists Social Toolkit with these exact paths."""
    if file is None:
        return False
    try:
        entry = _read_config(file).get("mcpServers", {}).get(SERVER_NAME)
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not isinstance(entry, dict) or not isinstance(entry.get("args"), list):
        return False
    same = os.path.normcase  # C:\ and c:\ are one folder on Windows
    return (same(str(entry.get("command") or "")) == same(python)
            and [same(str(a)) for a in entry["args"]] == [same(script)])


def setup_info() -> dict:
    """GET /api/claude/setup: what the card in Settings shows."""
    python, script = str(venv_python()), str(bridge_script())
    desktop = find_desktop()
    file = desktop["config_file"]
    return {
        "ready": ready(),
        "python": python,
        "script": script,
        "desktop": {"found": desktop["found"], "where": desktop["where"],
                    "config_file": str(file) if file is not None and desktop["found"] else None,
                    "in_config": bool(desktop["found"] and in_config(file, python, script))},
        "code": {"found": find_code(), "command": code_command(python, script)},
        "examples": list(EXAMPLES),
        "describes_left_today": describes_left(),
    }


# --------------------------------------------------------------------------- "Add to Claude app": an extension

def bundle_file() -> Path:
    return settings.DATA_DIR / "claude" / BUNDLE_NAME


def bundle_version(version: str = __version__) -> str:
    """The app's version as x.y.z, the form an extension's version must have."""
    parts = [int(p) for p in re.findall(r"\d+", version)[:3]]
    return ".".join(str(p) for p in (parts + [0, 0, 0])[:3])


def manifest(python: str, script: str, platform: str | None = None) -> dict:
    """The extension's manifest.json. Claude runs the app's own Python on toolkit_mcp.py in the app folder, so the
    file is made for this computer and this app folder only ("binary": Claude handles no Python of its own)."""
    platform = platform or sys.platform
    return {
        "manifest_version": "0.3",
        "name": SERVER_NAME,
        "display_name": "Social Toolkit",
        "version": bundle_version(),
        "description": "Transcripts, downloads, channel numbers and video descriptions from the Social Toolkit app "
                       "on this computer.",
        "long_description": "Works while the Social Toolkit app is open on this computer. Claude talks to it here "
                            "only, and your API keys stay in the app. Made for this computer and this Social Toolkit "
                            "folder: if you move the folder, add it to Claude again from Social Toolkit's Settings.",
        "author": {"name": "Social Toolkit"},
        "server": {
            "type": "binary",
            "entry_point": "server/README.txt",
            "mcp_config": {"command": python, "args": [script], "env": dict(BRIDGE_ENV)},
        },
        "tools": [{"name": name, "description": text} for name, text in TOOLS],
        "compatibility": {"platforms": ["win32" if _windows(platform) else "darwin" if platform == "darwin"
                                        else "linux"]},
    }


def write_bundle(target: Path | None = None, python: str | None = None, script: str | None = None,
                 platform: str | None = None) -> Path:
    """Write the extension file (a zip with manifest.json) in one step, so Claude never opens half a file."""
    target = target or bundle_file()
    python = python or str(venv_python(platform))
    script = script or str(bridge_script())
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest(python, script, platform), indent=2, ensure_ascii=False))
            z.writestr("server/README.txt", "Claude runs Social Toolkit's own Python on toolkit_mcp.py in the Social "
                                            "Toolkit folder. This file only marks the extension's server folder.\n")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def _open_file(path: Path) -> bool:
    """Open the file with the program that opens it (here: the Claude app shows its install window)."""
    if _windows():
        os.startfile(str(path))  # type: ignore[attr-defined]  # raises OSError when nothing opens .mcpb files
        return True
    if sys.platform == "darwin":
        done = subprocess.run(["open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30)
        return done.returncode == 0
    return False  # Linux: there is no Claude app to open it with


def add_bundle() -> dict:
    """POST /api/claude/bundle: write data/claude/Social Toolkit.mcpb and open it in the Claude app."""
    if not ready():
        return {"ok": False, "message": NOT_INSTALLED, "opened": False, "path": ""}
    try:
        path = write_bundle()
    except OSError as exc:
        reason = getattr(exc, "strerror", None) or str(exc)
        return {"ok": False, "opened": False, "path": str(bundle_file()),
                "message": f"Couldn't save the file for Claude ({reason}). Close Claude's install window if it's "
                           "open, then try again."}
    desktop = find_desktop()
    try:
        opened = _open_file(path)
    except (OSError, subprocess.SubprocessError):
        opened = False
    if opened:
        message = ("Claude is opening its install window. Click Install there and confirm, then start a new chat in "
                   f"Claude. If nothing opens, double-click \"{BUNDLE_NAME}\" in {path.parent}.")
    elif not desktop["found"] and (_windows() or sys.platform == "darwin"):
        message = f"{DOWNLOAD_CLAUDE}, open it once, then press Add to Claude app again."
    else:
        message = (f"Saved \"{BUNDLE_NAME}\" in {path.parent}. Open that file with the Claude app (or drag it onto "
                   "Claude's window), then click Install and confirm.")
    return {"ok": True, "message": message, "opened": opened, "path": str(path)}


# --------------------------------------------------------------------------- "Other ways": Claude's settings file

def _quit_advice() -> str:
    if _windows():
        return ("Now quit Claude completely and open it again: right-click Claude's icon near the clock (bottom "
                "right of the screen) and choose Quit. Closing its window isn't enough.")
    if sys.platform == "darwin":
        return "Now quit Claude completely (press Cmd+Q in Claude) and open it again."
    return "Now quit Claude completely and open it again."


def _after_change(button: str) -> str:
    """What to do once the file changed. Claude can write over its settings file while it's open (reported for the
    Windows app), so a change made then may be gone once Claude quits: made again with Claude closed, it stays."""
    if _windows():
        how = (" (right-click Claude's icon near the clock, bottom right of the screen, and choose Quit: closing its "
               "window isn't enough)")
    elif sys.platform == "darwin":
        how = " (press Cmd+Q in Claude)"
    else:
        how = ""
    return (f"Now open Claude. If Claude was open when you pressed {button}, quit Claude completely first{how}, "
            f"press {button} again, then open Claude.")


_BACKUP = re.compile(r"\.bak-(\d{8}-\d{6})(?:-(\d+))?")  # after the file's name: when it was made, then a number


def _backups(file: Path) -> list[tuple[tuple[str, int], Path]]:
    """This app's backups of the file, oldest first. Other files next to it (a copy made by hand) don't count."""
    found = []
    for path in file.parent.glob(file.name + ".bak-*"):
        m = _BACKUP.fullmatch(path.name[len(file.name):])
        if m:
            found.append(((m.group(1), int(m.group(2) or 1)), path))
    return sorted(found)


def _backup(file: Path) -> Path:
    """Copy the file next to itself first (claude_desktop_config.json.bak-20261209-142501), keeping the last few.

    Two in the same second get a number after the time, always higher than the last one: a name freed by the
    clean-up must not come back, or the newest copy would count as the oldest."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    n = max((number for (when, number), _ in _backups(file) if when == stamp), default=0) + 1
    target = file.with_name(f"{file.name}.bak-{stamp}" + (f"-{n}" if n > 1 else ""))
    shutil.copyfile(file, target)
    shutil.copymode(file, target)  # as private as the file
    # The copy just made always stays (even if the clock was put back): then the newest of the others
    others = [path for _, path in _backups(file) if path != target]
    for old in others[:max(0, len(others) - (KEEP_BACKUPS - 1))]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def change_config(action: str, desktop: dict | None = None, python: str | None = None,
                  script: str | None = None) -> dict:
    """POST /api/claude/config: add Social Toolkit to Claude's settings file, or take it out.

    Only mcpServers["social-toolkit"] changes; everything else Claude keeps there stays as it was. The file is backed
    up first and replaced in one step, keeping who may read it; a link to a file kept elsewhere stays a link. A file
    that isn't valid, or that is read-only, is left alone, and the file is only made where Claude's own folder already
    exists.
    """
    if action not in ("add", "remove"):
        return {"ok": False, "message": "Unknown change.", "file": "", "backup": None}
    desktop = desktop or find_desktop()
    python = python or str(venv_python())
    script = script or str(bridge_script())
    file = desktop["config_file"]
    shown = str(file) if file is not None else ""
    if not desktop["found"] or file is None:
        return {"ok": False, "file": shown, "backup": None,
                "message": f"{DOWNLOAD_CLAUDE} and open it once, then try again."}
    exists = file.exists()
    try:
        data = _read_config(file) if exists else {}
    except (ValueError, UnicodeDecodeError):
        return {"ok": False, "file": shown, "backup": None,
                "message": "Claude's settings file has a mistake in it, so Social Toolkit left it as it is. Use "
                           "\"Add to Claude app\" instead, or fix the file first."}
    except OSError as exc:
        return {"ok": False, "file": shown, "backup": None,
                "message": f"Couldn't read Claude's settings file ({getattr(exc, 'strerror', None) or exc})."}
    servers = dict(data.get("mcpServers") or {})
    entry = server_entry(python, script)
    if action == "add" and servers.get(SERVER_NAME) == entry:
        return {"ok": True, "file": shown, "backup": None,
                "message": "Social Toolkit is already in Claude's settings file. If Claude doesn't show it yet: "
                           + _quit_advice()}
    if action == "remove" and SERVER_NAME not in servers:
        return {"ok": True, "file": shown, "backup": None,
                "message": "Social Toolkit isn't in Claude's settings file, so there was nothing to remove."}
    if action == "add":
        servers[SERVER_NAME] = entry
    else:
        del servers[SERVER_NAME]
    data["mcpServers"] = servers
    # A link (settings kept in another folder): change the file it points to, and keep the link
    target = Path(os.path.realpath(file)) if exists and file.is_symlink() else file
    try:
        read_only = exists and not stat.S_IMODE(target.stat().st_mode) & stat.S_IWUSR
    except OSError:
        read_only = False  # the write below says what's wrong
    if read_only:
        return {"ok": False, "file": shown, "backup": None,
                "message": "Claude's settings file is read-only, so Social Toolkit left it as it is. Use \"Add to "
                           "Claude app\" instead, or make the file changeable first."}
    backup = None
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        if exists:
            backup = _backup(file)
        else:
            file.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, allow_nan=False)  # only what Claude can read back
            fh.write("\n")
        if exists:
            shutil.copymode(target, tmp)  # it often holds other programs' keys: as private as it was
        os.replace(tmp, target)
    except (OSError, ValueError) as exc:
        reason = getattr(exc, "strerror", None) or str(exc)
        return {"ok": False, "file": shown, "backup": str(backup) if backup else None,
                "message": f"Couldn't change Claude's settings file ({reason}). Quit Claude, then try again."}
    finally:
        tmp.unlink(missing_ok=True)
    done = "Added Social Toolkit to Claude's settings file." if action == "add" else \
        "Took Social Toolkit out of Claude's settings file."
    after = _after_change("Add" if action == "add" else "Remove")
    return {"ok": True, "message": f"{done} {after}", "file": shown,
            "backup": str(backup) if backup else None}


# --------------------------------------------------------------------------- the Test button

def _elsewhere() -> str:
    """A working folder like the one the Claude app starts programs in (System32 on Windows, / on a Mac)."""
    if _windows():
        system32 = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32"
        if system32.is_dir():
            return str(system32)
    return os.path.abspath(os.sep)


def self_test(python: str | None = None, script: str | None = None, timeout: float = TEST_SECONDS) -> dict:
    """POST /api/claude/test: start toolkit_mcp.py exactly as Claude would and ask it for its tools.

    The app's own Python, absolute paths, another working folder and the same few settings Claude passes; then the
    first two steps Claude takes (initialize, tools/list) over the program's input and output, and stop it.
    """
    python = python or str(venv_python())
    script = script or str(bridge_script())
    if not mcp_installed():
        return {"ok": False, "message": NOT_INSTALLED, "tools": 0}
    if not Path(python).is_file():
        return {"ok": False, "tools": 0,
                "message": "Social Toolkit's own Python isn't in its folder, where Claude looks for it. Close Social "
                           "Toolkit and open it again with the Start file."}
    if not Path(script).is_file():
        return {"ok": False, "tools": 0,
                "message": "toolkit_mcp.py is missing from the Social Toolkit folder. Unzip Social Toolkit again "
                           "(your settings and downloads stay)."}
    import anyio
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=python, args=[script], cwd=_elsewhere(), env=dict(BRIDGE_ENV))

    async def ask(errlog) -> int:
        with anyio.fail_after(timeout):
            async with stdio_client(params, errlog=errlog) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return len((await session.list_tools()).tools)

    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as errlog:
        try:
            count = anyio.run(ask, errlog)
        except TimeoutError:
            return {"ok": False, "tools": 0,
                    "message": f"It didn't start within {int(timeout)} seconds, so Claude would give up on it too. "
                               "Close other programs that may slow this computer down, then test again."}
        except Exception:  # noqa: BLE001 - it didn't start: its own words say why
            errlog.seek(0)
            return {"ok": False, "tools": 0, "message": _start_failed(errlog.read())}
    if count <= 0:
        return {"ok": False, "tools": 0, "message": "It started, but offered Claude no tools."}
    return {"ok": True, "tools": count, "message": f"It works: Claude can use {count} Social Toolkit tools."}


def _start_failed(stderr: str) -> str:
    from . import applog

    if "No module named 'mcp" in stderr:
        return NOT_INSTALLED
    lines = [ln.strip() for ln in stderr.splitlines() if ln.strip()]
    last = applog.hide_keys(lines[-1])[:300] if lines else ""
    return "It didn't start, so Claude couldn't use it either." + (f" It said: {last}" if last else "")


# --------------------------------------------------------------------------- what Claude may do

_usage_lock = threading.Lock()


class Refused(Exception):
    """A job Claude asked for that the user's settings don't allow; the message says why and what to change."""


def _usage_file() -> Path:
    return settings.DATA_DIR / "claude_usage.json"


def describes_today() -> int:
    """Videos Claude started describing today (this computer's date)."""
    try:
        data = json.loads(_usage_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict) or data.get("date") != dt.date.today().isoformat():
        return 0
    count = data.get("describes")
    return count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0


def describes_left(s: dict | None = None) -> int:
    s = s or settings.load()
    return max(0, s["claude_describe_per_day"] - describes_today())


def _company(provider: str) -> str:
    return {"claude": "Anthropic", "gemini": "Google", "openai": "OpenAI"}.get(provider, provider)


def paid_refusal(provider: str) -> str:
    name = vision.PROVIDERS.get(provider, provider)
    return (f"Claude isn't allowed to use paid services in Social Toolkit, and describing with {name} is billed to "
            f"your own {_company(provider)} account. To allow it, turn on \"{SPEND_SWITCH}\" in Social Toolkit's "
            f"Settings ({CARD}). Or describe it for free: with No AI (the frames on a timeline with the transcript "
            "and the on-screen text), or with Ollama if it's set up on this computer.")


def limit_refusal(used: int, per_day: int, asked: int) -> str:
    left = max(0, per_day - used)
    if left:
        return (f"Claude may describe {left} more video{'' if left == 1 else 's'} today, not {asked} (the most in one "
                f"day is {per_day}). Describe fewer, or raise \"{PER_DAY_LABEL}\" in Social Toolkit's Settings.")
    return (f"Claude has already described {used} video{'' if used == 1 else 's'} today, the most Social Toolkit "
            f"allows in one day. Try again tomorrow, or raise \"{PER_DAY_LABEL}\" in Social Toolkit's Settings.")


def allow_describes(provider: str, count: int, s: dict | None = None) -> None:
    """Claude asks to describe `count` videos with this provider: raise Refused unless the settings allow it, and
    count them when they do (as the jobs are accepted, so two quick requests can't both slip under the limit)."""
    s = s or settings.load()
    if provider not in FREE_DESCRIBE and not s["claude_can_spend"]:
        raise Refused(paid_refusal(provider))
    with _usage_lock:
        used, per_day = describes_today(), s["claude_describe_per_day"]
        if used + count > per_day:
            raise Refused(limit_refusal(used, per_day, count))
        settings.ensure_dirs()
        file = _usage_file()
        tmp = file.with_name(file.name + ".tmp")
        try:
            tmp.write_text(json.dumps({"date": dt.date.today().isoformat(), "describes": used + count}),
                           encoding="utf-8")
            os.replace(tmp, file)
        except OSError as exc:  # a limit that can't be kept isn't a limit
            raise Refused("Social Toolkit couldn't keep count of the videos Claude describes (its data folder "
                          "can't be written), so it didn't start this one.") from exc


def transcription_info(s: dict) -> dict:
    """The transcription engine for videos without captions, as Claude should know it: for transcripts, and for
    what's said in a video Claude has described (the same rule applies to both, see transcripts.py)."""
    engine = s.get("transcribe_engine") or "local"
    if engine in PAID_ENGINES:
        name = "Groq" if engine == "groq" else "OpenAI"
        allowed = bool(s.get("claude_can_spend"))
        return {"engine": engine, "name": f"{name} (on the internet)", "free": False,
                "billed_to": f"your own {name} account" + (" (Groq's free plan covers light use)"
                                                          if engine == "groq" else ""),
                "claude_may_use": allowed,
                "note": (f"Videos without captions are transcribed with {name}, billed to the user's own {name} "
                         "account, also for what's said in a description." if allowed else
                         f"Videos without captions can't be transcribed for Claude: {name} is billed to the user's "
                         f"account and \"{SPEND_SWITCH}\" is off. A description of such a video leaves out what's "
                         "said.")}
    return {"engine": "local", "name": "Whisper on this computer", "free": True, "billed_to": None,
            "claude_may_use": True, "note": "Free, but slow for long videos."}


CLAUDE_COST_SHARE = {"claude-opus-5-5": 1.0, "claude-sonnet-5-5": 0.5, "claude-haiku-5-5": 0.025}
DETAIL_TIMES = {"standard": 1, "high": 2, "max": 4}  # pictures sent, at most, compared with Standard


def _money(usd: float) -> str:
    return "less than $0.01" if usd < 0.01 else f"${usd:.2f}" if usd < 10 else f"${usd:.0f}"


def _ollama_ready(s: dict) -> bool:
    """Ollama answers here and has the model chosen in Settings (as "name" or "name:latest")."""
    want = s.get("ollama_model") or settings.DEFAULTS["ollama_model"]
    models = vision.ollama_models(s.get("ollama_url") or "")
    return want in models or (":" not in want and f"{want}:latest" in models)


def describe_plan(url: str = "", detail: str = "standard", provider: str = "") -> dict:
    """GET /api/claude/describe-plan: who would describe a video, whether that costs money and who pays, whether
    Claude may start it now, and the free ways. Nothing is downloaded or sent anywhere (Ollama on this computer is
    asked whether it's running)."""
    s = settings.load()
    detail = detail if detail in DETAIL_TIMES else "standard"
    name = provider or s.get("describe_provider") or "claude"
    if name not in vision.PROVIDERS:
        raise ValueError(f"Unknown AI \"{name}\". Choose one of: {', '.join(vision.PROVIDERS)}.")
    link_problem = None
    if url:
        found = split_urls(url)
        if not found:
            link_problem = "That isn't a link. Give a link that starts with https://."
        elif classify(found[0]).kind in PROFILE_KINDS:
            link_problem = "That's a channel, profile or playlist link. A description needs a link to one video."
    paid = name not in FREE_DESCRIBE
    model = {"claude": s.get("claude_model"), "gemini": s.get("gemini_model"),
             "openai": s.get("openai_vision_model"), "ollama": s.get("ollama_model")}.get(name)
    try:
        chosen = vision.get_provider(name)
        if chosen is not None:
            chosen.check_ready()
        provider_problem = None
        model_name = chosen.label if chosen is not None else "No AI"
    except ToolkitError as exc:
        provider_problem = f"{exc} {exc.hint or ''}".strip()
        model_name = vision.CLAUDE_MODELS.get(model, (model,))[0] if name == "claude" else model
    ollama_ok = _ollama_ready(s)  # a free choice when it's set up, whichever AI is chosen
    if name == "ollama" and not provider_problem and not ollama_ok:
        provider_problem = (f"Ollama isn't running on this computer, or it doesn't have the model "
                            f"\"{model}\". Start Ollama, or download the model first: ollama pull {model}")
    rough = None
    if name == "claude":
        share, times = CLAUDE_COST_SHARE.get(str(model), 1.0), DETAIL_TIMES[detail]
        rough = (f"Roughly {_money(0.3 * share * times)} for a 1-minute Short and {_money(1.0 * share * times)} for "
                 f"a 10-minute video" + (" at Standard detail." if detail == "standard" else
                                        f" at most, at {'High' if detail == 'high' else 'Maximum'} detail.")
                 + " The exact cost is shown when it finishes.")
    elif name == "gemini":
        rough = "Google's free tier covers light use; with billing turned on for the key, Google charges your account."
    elif name == "openai":
        rough = "Paid per use from your OpenAI account."
    used, per_day = describes_today(), s["claude_describe_per_day"]
    left, can_spend = max(0, per_day - used), bool(s.get("claude_can_spend"))
    why_not = [r for r in (link_problem, provider_problem, paid_refusal(name) if paid and not can_spend else None,
                           limit_refusal(used, per_day, 1) if left <= 0 else None) if r]
    speech = transcription_info(s)
    # Describing is free with these; what's said in a video without captions costs money only when it's
    # transcribed with Groq or OpenAI, which the user then allowed (else it's left out)
    speech_paid = "" if speech["free"] or not speech["claude_may_use"] else (
        f" Only what's said in a video without captions is billed: it's transcribed with "
        f"{speech['name'].split(' (')[0]}, on the user's own account.")
    free = [{"provider": "none", "name": "No AI",
             "what": "The frames on a timeline with the transcript and the on-screen text. Nothing is written "
                     "about the pictures" + (". Describing costs nothing." + speech_paid if speech_paid
                                             else ", and it costs nothing.")}]
    if ollama_ok:
        free.append({"provider": "ollama", "name": f"Ollama ({s.get('ollama_model')}) on this computer",
                     "what": "A free AI on this computer. Slow without a strong graphics card." + speech_paid})
    return {
        "url": url or None,
        "link_problem": link_problem,
        "detail": detail,
        "provider": name,
        "provider_name": vision.PROVIDERS[name],
        "model": model if name != "none" else None,
        "model_name": model_name,
        "costs_money": paid,
        "billed_to": None if not paid else {
            "claude": "your Anthropic account (the Claude API key in Social Toolkit), separate from any Claude "
                      "subscription",
            "gemini": "your Google account (the Gemini API key in Social Toolkit)",
            "openai": "your OpenAI account (the OpenAI API key in Social Toolkit)"}[name],
        "rough_cost": rough,
        "provider_ready": provider_problem is None,
        "provider_problem": provider_problem,
        "claude_can_spend": can_spend,
        "describes_per_day": per_day,
        "describes_left_today": left,
        "may_start_now": not why_not,
        "why_not": why_not,
        "needs_user_ok": paid,
        "free_choices": free,
        "transcription": speech,
    }
