"""Settings' "Use Social Toolkit in Claude": finding Claude, the extension file, Claude's settings file, the Test
button, what Claude may do (paid services, videos described a day), and keys kept out of what Claude reads. The keys
here are made up, and nothing reaches the internet."""

from __future__ import annotations

import datetime as dt
import json
import shlex
import shutil
import stat
import sys
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import run
from toolkit import __version__, applog, claude_setup, jobs, server, settings, youtube_api
from toolkit.errors import ToolkitError

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Toolkit": "1"}
TODAY = dt.date.today().isoformat
WIN_PYTHON = r"C:\Users\José María\Social Toolkit\.venv\Scripts\python.exe"
WIN_SCRIPT = r"C:\Users\José María\Social Toolkit\toolkit_mcp.py"


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def stand_in_jobs(monkeypatch):
    """Jobs that finish at once without going anywhere; the options each one got."""
    seen = []

    def run_job(job):
        seen.append((job.kind, job.url, dict(job.options)))
        return {}

    for kind in ("transcript", "download", "analytics", "describe"):
        monkeypatch.setitem(server.RUNNERS, kind, run_job)
    monkeypatch.setattr(claude_setup, "_ollama_ready", lambda s: False)  # never ask an Ollama on this computer
    return seen


@pytest.fixture
def venv_here(monkeypatch):
    """This checkout has no .venv: the Python running the tests stands in for the app's own."""
    monkeypatch.setattr(claude_setup, "venv_python", lambda platform=None: Path(sys.executable))


def usage() -> dict | None:
    file = settings.DATA_DIR / "claude_usage.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else None


# --------------------------------------------------------------------------- the new settings

def test_new_settings_defaults_and_checks(client):
    s = client.get("/api/settings").json()
    assert (s["claude_can_spend"], s["claude_describe_per_day"], s["nexlev_captions"]) == (False, 10, "blocked")
    ok = client.post("/api/settings", json={"claude_can_spend": True, "claude_describe_per_day": "25",
                                            "nexlev_captions": "first"}, headers=H)
    assert ok.status_code == 200
    assert (ok.json()["claude_can_spend"], ok.json()["claude_describe_per_day"], ok.json()["nexlev_captions"]) == \
        (True, 25, "first")
    assert client.post("/api/settings", json={"claude_describe_per_day": 7.0}, headers=H).json()[
        "claude_describe_per_day"] == 7
    for bad in ({"claude_describe_per_day": 0}, {"claude_describe_per_day": 101}, {"claude_describe_per_day": 2.5},
                {"claude_describe_per_day": "ten"}, {"claude_describe_per_day": True},
                {"claude_describe_per_day": None}, {"claude_can_spend": "maybe"}, {"nexlev_captions": "always"},
                {"nexlev_captions": 1}):
        r = client.post("/api/settings", json=bad, headers=H)
        assert r.status_code == 400, bad
    assert "whole number from 1 to 100" in client.post("/api/settings", json={"claude_describe_per_day": 0},
                                                       headers=H).json()["detail"]
    assert settings.load()["claude_describe_per_day"] == 7  # a refused change keeps the saved one


def test_a_hand_edited_settings_file_falls_back_to_the_defaults():
    settings.ensure_dirs()
    settings.SETTINGS_FILE.write_text(json.dumps({"claude_can_spend": "lots", "claude_describe_per_day": 500,
                                                  "nexlev_captions": "sometimes"}), encoding="utf-8")
    s = settings.load()
    assert (s["claude_can_spend"], s["claude_describe_per_day"], s["nexlev_captions"]) == (False, 10, "blocked")
    settings.SETTINGS_FILE.write_text(json.dumps({"claude_can_spend": "yes", "claude_describe_per_day": "3"}))
    settings._cache_mtime = None
    s = settings.load()
    assert s["claude_can_spend"] is True and s["claude_describe_per_day"] == 3


def test_a_number_too_long_for_the_settings_file_falls_back_too(client):
    """A whole number of 300 digits can't become a float (OverflowError): it mustn't make every settings read fail,
    or Settings couldn't even be opened to fix it."""
    settings.ensure_dirs()
    settings.SETTINGS_FILE.write_text('{"transcribe_engine": "local", "claude_describe_per_day": ' + "9" * 320 + "}",
                                      encoding="utf-8")
    settings._cache_mtime = None
    assert settings.load()["claude_describe_per_day"] == 10 and settings.load()["transcribe_engine"] == "local"
    assert client.get("/api/status").json()["folder_ok"] is True
    assert client.get("/api/settings").json()["claude_describe_per_day"] == 10
    refused = client.post("/api/settings", json={"claude_describe_per_day": int("9" * 320)}, headers=H)
    assert refused.status_code == 400 and refused.json()["detail"] == "Type a whole number from 1 to 100."
    assert client.post("/api/settings", json={"claude_describe_per_day": 12}, headers=H).status_code == 200
    assert settings.load()["claude_describe_per_day"] == 12


# --------------------------------------------------------------------------- Claude's settings file

def desktop_at(folder: Path, found: bool = True) -> dict:
    return {"found": found, "where": "Claude app" if found else None, "config_file": folder / claude_setup.CONFIG_NAME,
            "home": folder if found else None}


def backups(file: Path) -> list[Path]:
    return sorted(file.parent.glob(file.name + ".bak-*"))


def change(action: str, folder: Path, python: str = WIN_PYTHON, script: str = WIN_SCRIPT, found: bool = True):
    return claude_setup.change_config(action, desktop_at(folder, found), python, script)


def test_adding_keeps_everything_else_and_reads_a_bom(tmp_path):
    file = tmp_path / claude_setup.CONFIG_NAME
    before = {"mcpServers": {"NexLev": {"command": "npx", "args": ["-y", "nexlev"]},
                             "other": {"command": "C:\\Tools\\other.exe", "args": [], "env": {"A": "1"}}},
              "globalShortcut": "Ctrl+Space", "preferences": {"theme": "dark", "nested": [1, 2, {"x": None}]}}
    original = b"\xef\xbb\xbf" + json.dumps(before, indent=4).encode("utf-8")  # Notepad's BOM
    file.write_bytes(original)
    r = change("add", tmp_path)
    assert r["ok"] is True and r["file"] == str(file) and "quit Claude completely" in r["message"]
    after = json.loads(file.read_text(encoding="utf-8"))
    assert after["mcpServers"]["social-toolkit"] == {"command": WIN_PYTHON, "args": [WIN_SCRIPT],
                                                     "env": {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}}
    assert {k: v for k, v in after["mcpServers"].items() if k != "social-toolkit"} == before["mcpServers"]
    assert {k: v for k, v in after.items() if k != "mcpServers"} == {k: v for k, v in before.items()
                                                                     if k != "mcpServers"}
    raw = file.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and "José María".encode() in raw  # ensure_ascii=False
    assert b'"C:\\\\Users\\\\Jos' in raw and raw.endswith(b"}\n") and b'\n  "mcpServers"' in raw  # indent=2
    assert Path(r["backup"]).read_bytes() == original and backups(file) == [Path(r["backup"])]
    assert not list(tmp_path.glob("*.tmp")) and not list(tmp_path.glob(".*.tmp"))
    assert claude_setup.in_config(file, WIN_PYTHON, WIN_SCRIPT)
    assert claude_setup.in_config(file, WIN_PYTHON, WIN_SCRIPT.replace("toolkit_mcp", "other")) is False

    again = change("add", tmp_path)
    assert again["ok"] is True and "already" in again["message"] and again["backup"] is None
    assert len(backups(file)) == 1


def test_a_settings_file_with_a_mistake_is_left_alone(tmp_path):
    file = tmp_path / claude_setup.CONFIG_NAME
    for broken in (b'{"mcpServers": {"x": 1},}', b"[1, 2]", b'{"mcpServers": []}', b"\xff\xfe{}"):
        file.write_bytes(broken)
        r = change("add", tmp_path)
        assert r["ok"] is False and "mistake" in r["message"] and r["backup"] is None
        assert file.read_bytes() == broken and backups(file) == []


@pytest.mark.skipif(sys.platform == "win32", reason="who may read a file works differently on Windows")
def test_a_private_settings_file_and_its_backups_stay_private(tmp_path):
    """Claude's settings file often holds other programs' keys: a file only its owner may read stays so, and so do
    the copies of it."""
    file = tmp_path / claude_setup.CONFIG_NAME
    file.write_text('{"mcpServers": {}}', encoding="utf-8")
    file.chmod(0o600)
    r = change("add", tmp_path)
    assert r["ok"] is True
    assert stat.S_IMODE(file.stat().st_mode) == 0o600 and stat.S_IMODE(Path(r["backup"]).stat().st_mode) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra rights on Windows")
def test_a_settings_file_kept_elsewhere_stays_a_link(tmp_path):
    real = tmp_path / "dotfiles" / claude_setup.CONFIG_NAME
    real.parent.mkdir()
    real.write_text('{"mcpServers": {}, "globalShortcut": "Ctrl+Space"}', encoding="utf-8")
    folder = tmp_path / "Claude"
    folder.mkdir()
    link = folder / claude_setup.CONFIG_NAME
    link.symlink_to(real)
    r = change("add", folder)
    assert r["ok"] is True and link.is_symlink()
    assert json.loads(real.read_text(encoding="utf-8"))["mcpServers"]["social-toolkit"]["args"] == [WIN_SCRIPT]
    assert not list(real.parent.glob(".*.tmp")) and not list(folder.glob(".*.tmp"))
    assert change("remove", folder)["ok"] is True and link.is_symlink()
    assert json.loads(real.read_text(encoding="utf-8")) == {"mcpServers": {}, "globalShortcut": "Ctrl+Space"}


def test_a_read_only_settings_file_is_left_alone(tmp_path):
    file = tmp_path / claude_setup.CONFIG_NAME
    file.write_text('{"mcpServers": {}}', encoding="utf-8")
    file.chmod(stat.S_IREAD)
    try:
        r = change("add", tmp_path)
        assert r["ok"] is False and r["backup"] is None and r["message"].startswith(
            "Claude's settings file is read-only, so Social Toolkit left it as it is.")
        assert file.read_text(encoding="utf-8") == '{"mcpServers": {}}' and backups(file) == []
        assert not stat.S_IMODE(file.stat().st_mode) & stat.S_IWUSR
    finally:
        file.chmod(stat.S_IREAD | stat.S_IWRITE)  # so the test folder can be cleaned up on Windows


def test_backups_keep_the_last_five(tmp_path):
    file = tmp_path / claude_setup.CONFIG_NAME
    file.write_text('{"mcpServers": {}}', encoding="utf-8")
    made = []
    for i in range(8):
        r = change("add", tmp_path, python=WIN_PYTHON.replace("python.exe", f"python{i}.exe"))
        made.append(Path(r["backup"]))
        assert r["ok"] is True
    kept = backups(file)
    assert len(kept) == 5 and set(kept) == set(made[-5:])
    assert json.loads(made[-1].read_text())["mcpServers"]["social-toolkit"]["command"].endswith("python6.exe")
    (tmp_path / "claude_desktop_config.json.bak-old-by-hand").write_text("keep me")  # not one of ours
    newest = Path(change("remove", tmp_path)["backup"])
    assert (tmp_path / "claude_desktop_config.json.bak-old-by-hand").exists() and len(backups(file)) == 6
    assert newest.exists() and newest not in made

    # A copy just made is never the one cleaned up, even when the clock was put back
    for path in backups(file):
        if path.name.endswith("by-hand"):
            continue
        path.rename(path.with_name(file.name + ".bak-29991231-235959" + path.name[len(file.name) + 20:]))
    back = Path(change("add", tmp_path)["backup"])
    assert back.exists() and len([p for p in backups(file) if not p.name.endswith("by-hand")]) == 5


def test_removing_takes_out_only_social_toolkit(tmp_path):
    file = tmp_path / claude_setup.CONFIG_NAME
    file.write_text(json.dumps({"mcpServers": {"NexLev": {"url": "https://example.com"},
                                               "social-toolkit": {"command": "old", "args": ["old"]}},
                                "other": True}), encoding="utf-8")
    r = change("remove", tmp_path)
    assert r["ok"] is True and "Took Social Toolkit out" in r["message"] and r["backup"]
    assert json.loads(file.read_text()) == {"mcpServers": {"NexLev": {"url": "https://example.com"}}, "other": True}
    again = change("remove", tmp_path)
    assert again["ok"] is True and "nothing to remove" in again["message"] and again["backup"] is None
    assert claude_setup.change_config("move", desktop_at(tmp_path))["ok"] is False


def test_a_number_claude_couldnt_read_back_leaves_its_settings_file_alone(tmp_path):
    """Written back, 1e400 would become Infinity (and NaN would stay NaN): a file Claude can't read, which would stop
    every server in it. Such a file is left exactly as it was; ordinary numbers, however long, are kept."""
    file = tmp_path / claude_setup.CONFIG_NAME
    for text in ('{"mcpServers": {}, "preferences": {"zoom": 1e400}}',
                 '{"mcpServers": {}, "preferences": {"zoom": NaN}}',
                 '{"mcpServers": {}, "preferences": {"zoom": -Infinity}}'):
        file.write_text(text, encoding="utf-8")
        r = change("add", tmp_path)
        assert r["ok"] is False and "left it as it is" in r["message"], text
        assert file.read_text(encoding="utf-8") == text
        assert not list(tmp_path.glob("*.bak-*"))  # not even a backup was needed
    file.write_text('{"mcpServers": {}, "preferences": {"zoom": 1.5e3, "id": 123456789012345678901234567890}}',
                    encoding="utf-8")
    assert change("add", tmp_path)["ok"] is True
    assert json.loads(file.read_text(encoding="utf-8"))["preferences"] == {"zoom": 1500.0,
                                                                          "id": 123456789012345678901234567890}


def test_a_change_made_while_claude_was_open_is_made_again_with_claude_closed(tmp_path, monkeypatch):
    """Claude can write over its settings file while it's open, so the change could be gone once it quits: the
    message says to quit Claude, press the same button again, then open Claude."""
    file = tmp_path / claude_setup.CONFIG_NAME
    file.write_text('{"mcpServers": {}}', encoding="utf-8")
    added = change("add", tmp_path)["message"]
    assert added == ("Added Social Toolkit to Claude's settings file. Now open Claude. If Claude was open when you "
                     "pressed Add, quit Claude completely first, press Add again, then open Claude.")
    monkeypatch.setattr(claude_setup, "_windows", lambda platform=None: True)
    removed = change("remove", tmp_path)["message"]
    assert removed == ("Took Social Toolkit out of Claude's settings file. Now open Claude. If Claude was open when "
                       "you pressed Remove, quit Claude completely first (right-click Claude's icon near the clock, "
                       "bottom right of the screen, and choose Quit: closing its window isn't enough), press Remove "
                       "again, then open Claude.")


def test_the_settings_file_is_made_only_where_claude_is(tmp_path):
    folder = tmp_path / "Claude"
    folder.mkdir()
    r = change("add", folder)
    assert r["ok"] is True and r["backup"] is None
    assert json.loads((folder / claude_setup.CONFIG_NAME).read_text())["mcpServers"]["social-toolkit"]["args"] == \
        [WIN_SCRIPT]
    empty = tmp_path / "Empty"
    empty.mkdir()
    (empty / claude_setup.CONFIG_NAME).write_text("  \n")  # nothing in it to lose
    assert change("add", empty)["ok"] is True
    missing = tmp_path / "NoClaude"
    r = change("add", missing, found=False)
    assert r["ok"] is False and "claude.ai/download" in r["message"] and not missing.exists()


def test_windows_paths_with_spaces_survive_the_round_trip(tmp_path):
    python = r"D:\My Apps\Social Toolkit (2)\.venv\Scripts\python.exe"
    script = r"D:\My Apps\Social Toolkit (2)\toolkit_mcp.py"
    change("add", tmp_path, python, script)
    entry = json.loads((tmp_path / claude_setup.CONFIG_NAME).read_text(encoding="utf-8"))["mcpServers"]
    assert entry["social-toolkit"]["command"] == python and entry["social-toolkit"]["args"] == [script]
    command = claude_setup.code_command(python, script, "win32")
    assert command == (f'claude mcp add --scope user social-toolkit -- "{python}" "{script}"')
    posix = claude_setup.code_command("/Users/ana/It's Mine/.venv/bin/python", "/Users/ana/It's Mine/toolkit_mcp.py",
                                      "darwin")
    assert shlex.split(posix)[-2:] == ["/Users/ana/It's Mine/.venv/bin/python", "/Users/ana/It's Mine/toolkit_mcp.py"]
    assert shlex.split(posix)[:6] == ["claude", "mcp", "add", "--scope", "user", "social-toolkit"]


# --------------------------------------------------------------------------- finding Claude

def test_finding_the_claude_app_on_windows(tmp_path):
    local, roaming = tmp_path / "Local", tmp_path / "Roaming"
    env = {"LOCALAPPDATA": str(local), "APPDATA": str(roaming)}
    assert claude_setup.find_desktop("win32", env, tmp_path)["found"] is False

    classic = roaming / "Claude" / claude_setup.CONFIG_NAME
    classic.parent.mkdir(parents=True)
    found = claude_setup.find_desktop("win32", env, tmp_path)
    assert (found["found"], found["where"], found["config_file"]) == (True, "Claude app", classic)

    package = local / "Packages" / claude_setup.MSIX_PACKAGE
    own = package / "LocalCache" / "Roaming" / "Claude" / claude_setup.CONFIG_NAME
    package.mkdir(parents=True)
    found = claude_setup.find_desktop("win32", env, tmp_path)
    # The packaged app with no file of its own yet reads the AppData one; with none anywhere, its own
    assert found["where"] == "Claude app" and found["config_file"] == own
    classic.write_text("{}")
    assert claude_setup.find_desktop("win32", env, tmp_path)["config_file"] == classic
    own.parent.mkdir(parents=True)
    own.write_text("{}")
    assert claude_setup.find_desktop("win32", env, tmp_path)["config_file"] == own

    old_installer = {"LOCALAPPDATA": str(tmp_path / "L2"), "APPDATA": str(tmp_path / "R2")}
    (tmp_path / "L2" / "AnthropicClaude").mkdir(parents=True)
    found = claude_setup.find_desktop("win32", old_installer, tmp_path)
    assert found["found"] is True and found["config_file"] == tmp_path / "R2" / "Claude" / claude_setup.CONFIG_NAME


def test_newer_claude_apps_on_windows_keep_their_settings_in_claude_data(tmp_path):
    """Newer Windows versions of the Claude app read %LOCALAPPDATA%\\Claude-Data\\<package name>\\
    claude_desktop_config.json; the package folder then holds only a note that the settings moved (as reported on
    Claude Code's issue tracker, 2026)."""
    local, roaming = tmp_path / "Local", tmp_path / "Roaming"
    roaming.mkdir()
    env = {"LOCALAPPDATA": str(local), "APPDATA": str(roaming)}
    package = local / "Packages" / claude_setup.MSIX_PACKAGE / "LocalCache" / "Roaming" / "Claude"
    package.mkdir(parents=True)
    (package / f".user-data-left.{claude_setup.MSIX_PACKAGE}").write_text("{}")
    live = local / "Claude-Data" / claude_setup.MSIX_PACKAGE.lower() / claude_setup.CONFIG_NAME
    live.parent.mkdir(parents=True)
    live.write_text('{"preferences": {"menuBarEnabled": false}}', encoding="utf-8")
    found = claude_setup.find_desktop("win32", env, tmp_path)
    assert (found["found"], found["where"], found["config_file"], found["home"]) == (True, "Claude app", live,
                                                                                     live.parent)
    assert claude_setup.change_config("add", found, WIN_PYTHON, WIN_SCRIPT)["ok"] is True
    assert claude_setup.in_config(live, WIN_PYTHON, WIN_SCRIPT)
    assert json.loads(live.read_text(encoding="utf-8"))["preferences"] == {"menuBarEnabled": False}
    assert not (package / claude_setup.CONFIG_NAME).exists()  # no second file the Claude app doesn't read

    live.unlink()  # its folder with no settings file yet: that's where one goes
    assert claude_setup.find_desktop("win32", env, tmp_path)["config_file"] == live
    other = local / "Claude-Data" / "AnthropicPBC.Claude_madeup" / claude_setup.CONFIG_NAME
    other.parent.mkdir()
    other.write_text("{}")
    shutil.rmtree(live.parent)  # only a package name it doesn't know, with a settings file in it
    assert claude_setup.find_desktop("win32", env, tmp_path)["config_file"] == other


def test_finding_the_claude_app_on_a_mac_and_claude_code(tmp_path, monkeypatch):
    found = claude_setup.find_desktop("darwin", {}, tmp_path)
    assert found["config_file"] == tmp_path / "Library/Application Support/Claude" / claude_setup.CONFIG_NAME
    if not Path("/Applications/Claude.app").is_dir():
        assert found["found"] is False
    (tmp_path / "Library/Application Support/Claude").mkdir(parents=True)
    assert claude_setup.find_desktop("darwin", {}, tmp_path)["found"] is True
    assert claude_setup.find_desktop("linux", {}, tmp_path)["found"] is False

    monkeypatch.setattr(claude_setup.shutil, "which", lambda name: None)
    assert claude_setup.find_code(tmp_path) is False
    (tmp_path / ".claude.json").write_text("{}")
    assert claude_setup.find_code(tmp_path) is True


# --------------------------------------------------------------------------- the extension file

def test_the_extension_file(tmp_path):
    target = tmp_path / "out" / claude_setup.BUNDLE_NAME
    claude_setup.write_bundle(target, WIN_PYTHON, WIN_SCRIPT, "win32")
    with zipfile.ZipFile(target) as z:
        assert sorted(z.namelist()) == ["manifest.json", "server/README.txt"]
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
    assert manifest["manifest_version"] == "0.3" and manifest["name"] == "social-toolkit"
    assert manifest["version"] == claude_setup.bundle_version(__version__)
    assert manifest["server"]["type"] == "binary" and manifest["server"]["entry_point"] == "server/README.txt"
    assert manifest["server"]["mcp_config"] == {"command": WIN_PYTHON, "args": [WIN_SCRIPT],
                                                "env": claude_setup.BRIDGE_ENV}
    assert manifest["compatibility"]["platforms"] == ["win32"]
    assert [t["name"] for t in manifest["tools"]] == [name for name, _ in claude_setup.TOOLS]
    assert not list(target.parent.glob("*.tmp"))
    mac = claude_setup.manifest("/Users/ana/Social Toolkit/.venv/bin/python",
                                "/Users/ana/Social Toolkit/toolkit_mcp.py", "darwin")
    assert mac["compatibility"]["platforms"] == ["darwin"] and Path(mac["server"]["mcp_config"]["command"]).is_absolute()
    assert claude_setup.bundle_version("2.1") == "2.1.0" and claude_setup.bundle_version("1.4.2b3") == "1.4.2"


def test_add_to_claude_app_route(client, venv_here, monkeypatch):
    r = client.post("/api/claude/bundle", headers=H).json()
    path = Path(r["path"])
    assert r["ok"] is True and path == settings.DATA_DIR / "claude" / claude_setup.BUNDLE_NAME and path.is_file()
    with zipfile.ZipFile(path) as z:
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["server"]["mcp_config"]["command"] == sys.executable
    assert manifest["server"]["mcp_config"]["args"] == [str(ROOT / "toolkit_mcp.py")]
    assert r["opened"] is False and claude_setup.BUNDLE_NAME in r["message"]  # Linux: nothing opens it
    # Claude's install window asks to confirm after Install: until then nothing is installed
    assert r["message"].endswith("then click Install and confirm.")

    opened = []
    monkeypatch.setattr(claude_setup, "_open_file", lambda p: opened.append(p) or True)
    r = client.post("/api/claude/bundle", headers=H).json()
    assert r["opened"] is True and opened == [path]
    assert r["message"].startswith("Claude is opening its install window. Click Install there and confirm, then start "
                                   "a new chat in Claude.")
    assert client.post("/api/claude/bundle").status_code == 403  # the page's header is needed

    monkeypatch.setattr(claude_setup, "venv_python", lambda platform=None: Path("/nowhere/python"))
    r = client.post("/api/claude/bundle", headers=H).json()
    assert r == {"ok": False, "message": claude_setup.NOT_INSTALLED, "opened": False, "path": ""}


# --------------------------------------------------------------------------- the card's routes

def test_setup_and_config_routes(client, venv_here, monkeypatch, tmp_path):
    folder = tmp_path / "Claude"
    folder.mkdir()
    monkeypatch.setattr(claude_setup, "find_desktop", lambda *a, **k: desktop_at(folder))
    monkeypatch.setattr(claude_setup, "find_code", lambda home=None: True)
    info = client.get("/api/claude/setup").json()
    script = str(ROOT / "toolkit_mcp.py")
    assert info["ready"] is True and info["python"] == sys.executable and info["script"] == script
    assert info["desktop"] == {"found": True, "where": "Claude app",
                               "config_file": str(folder / claude_setup.CONFIG_NAME), "in_config": False}
    assert info["code"] == {"found": True, "command": claude_setup.code_command(sys.executable, script)}
    assert info["examples"] == claude_setup.EXAMPLES and len(info["examples"]) >= 4
    assert info["describes_left_today"] == 10

    r = client.post("/api/claude/config", json={"action": "add"}, headers=H).json()
    assert r["ok"] is True and r["file"] == str(folder / claude_setup.CONFIG_NAME) and r["backup"] is None
    assert client.get("/api/claude/setup").json()["desktop"]["in_config"] is True
    r = client.post("/api/claude/config", json={"action": "remove"}, headers=H).json()
    assert r["ok"] is True and r["backup"] and client.get("/api/claude/setup").json()["desktop"]["in_config"] is False
    assert client.post("/api/claude/config", json={"action": "delete"}, headers=H).status_code == 422
    assert client.post("/api/claude/config", json={"action": "add"}).status_code == 403

    monkeypatch.setattr(claude_setup, "mcp_installed", lambda: False)
    r = client.post("/api/claude/config", json={"action": "add"}, headers=H).json()
    assert r["ok"] is False and r["message"] == claude_setup.NOT_INSTALLED
    assert client.get("/api/claude/setup").json()["ready"] is False
    assert client.get("/api/status").json()["mcp"] is False


def test_the_test_button_starts_it_as_claude_would(client, venv_here):
    r = client.post("/api/claude/test", headers=H).json()
    assert r == {"ok": True, "tools": len(claude_setup.TOOLS),
                 "message": f"It works: Claude can use {len(claude_setup.TOOLS)} Social Toolkit tools."}


def test_the_test_button_says_what_went_wrong(tmp_path):
    def stub(name: str, code: str) -> str:
        path = tmp_path / name
        path.write_text(code, encoding="utf-8")
        return str(path)

    missing = stub("no_mcp.py", "raise ModuleNotFoundError(\"No module named 'mcp'\")\n")
    assert claude_setup.self_test(sys.executable, missing)["message"] == claude_setup.NOT_INSTALLED
    broken = stub("broken.py", "import sys\nprint('Something broke at https://x.example/?key=MadeUpKey123456', "
                               "file=sys.stderr)\nsys.exit(1)\n")
    r = claude_setup.self_test(sys.executable, broken)
    assert r["ok"] is False and r["tools"] == 0 and "Something broke" in r["message"]
    assert "MadeUpKey123456" not in r["message"] and "[hidden]" in r["message"]
    slow = stub("slow.py", "import time\ntime.sleep(60)\n")
    started = time.monotonic()
    r = claude_setup.self_test(sys.executable, slow, timeout=2)
    assert r["ok"] is False and "within 2 seconds" in r["message"] and time.monotonic() - started < 20
    assert "own Python" in claude_setup.self_test(str(tmp_path / "python"), broken)["message"]
    assert "missing" in claude_setup.self_test(sys.executable, str(tmp_path / "gone.py"))["message"]


def test_describe_plan_route(client, stand_in_jobs):
    plan = client.get("/api/claude/describe-plan", params={"url": "https://youtu.be/dQw4w9WgXcQ",
                                                           "provider": "none"}).json()
    assert plan["costs_money"] is False and plan["may_start_now"] is True and plan["model_name"] == "No AI"
    assert plan["describes_left_today"] == 10 and plan["transcription"]["free"] is True
    channel = client.get("/api/claude/describe-plan", params={"url": "https://www.youtube.com/@someone",
                                                              "provider": "none"}).json()
    assert "one video" in channel["link_problem"] and channel["may_start_now"] is False
    r = client.get("/api/claude/describe-plan", params={"provider": "bard"})
    assert r.status_code == 400 and "Unknown AI" in r.json()["detail"]

    settings.save({"gemini_api_key": "AIzaMadeUpForTestsOnly_0123456789abcdefg", "transcribe_engine": "groq",
                   "groq_api_key": "gsk_MadeUpForTestsOnly0123456789abcdef"})
    plan = client.get("/api/claude/describe-plan", params={"provider": "gemini", "detail": "max"}).json()
    assert plan["costs_money"] is True and "Google" in plan["billed_to"] and plan["needs_user_ok"] is True
    assert plan["may_start_now"] is False and "Let Claude use paid services" in plan["why_not"][0]
    assert plan["transcription"]["free"] is False and plan["transcription"]["claude_may_use"] is False
    assert "AIza" not in json.dumps(plan) and "gsk_" not in json.dumps(plan)
    settings.save({"claude_can_spend": True})
    plan = client.get("/api/claude/describe-plan", params={"provider": "gemini"}).json()
    assert plan["may_start_now"] is True and plan["why_not"] == []


def test_the_plan_says_when_whats_said_costs_money(client, stand_in_jobs):
    """Describing with no AI is free, but what's said in a video without captions is transcribed the way Settings
    say: with Groq or OpenAI that's billed, so the plan says so (and leaves it out while Claude may not spend)."""
    def plan():
        return client.get("/api/claude/describe-plan", params={"url": "https://youtu.be/dQw4w9WgXcQ",
                                                               "provider": "none"}).json()

    free = plan()  # Whisper on this computer
    assert free["free_choices"][0]["what"].endswith("Nothing is written about the pictures, and it costs nothing.")
    assert free["transcription"]["note"] == "Free, but slow for long videos."
    settings.save({"transcribe_engine": "groq", "groq_api_key": "gsk_MadeUpForTestsOnly0123456789abcdef"})
    off = plan()
    assert off["costs_money"] is False and off["free_choices"][0]["what"].endswith("and it costs nothing.")
    assert off["transcription"]["claude_may_use"] is False and "leaves out what's said" in off["transcription"]["note"]
    settings.save({"claude_can_spend": True})
    on = plan()
    assert on["costs_money"] is False and on["may_start_now"] is True
    assert on["free_choices"][0]["what"].endswith(
        "Nothing is written about the pictures. Describing costs nothing. Only what's said in a video without "
        "captions is billed: it's transcribed with Groq, on the user's own account.")
    assert on["transcription"]["note"] == ("Videos without captions are transcribed with Groq, billed to the user's own "
                                           "Groq account, also for what's said in a description.")


# --------------------------------------------------------------------------- what Claude may do

def claude_describe(client, urls, provider=None, **options):
    if provider is not None:
        options["provider"] = provider
    return client.post("/api/jobs", json={"type": "describe", "urls": urls,
                                          "options": {**options, "from_claude": True}}, headers=H)


def test_describe_from_claude_paid_only_when_allowed(client, stand_in_jobs):
    r = claude_describe(client, "https://youtu.be/a1", "claude")
    assert r.status_code == 403 and "Let Claude use paid services" in r.json()["detail"]
    assert claude_describe(client, "https://youtu.be/a1", "gemini").status_code == 403
    assert usage() is None and stand_in_jobs == []

    assert claude_describe(client, "https://youtu.be/a1", "none").status_code == 200
    assert claude_describe(client, "https://youtu.be/a2", "ollama").status_code == 200
    assert usage() == {"date": TODAY(), "describes": 2}
    settings.save({"describe_provider": "none"})
    assert claude_describe(client, "https://youtu.be/a3").status_code == 200  # Settings' own choice: free
    assert claude_describe(client, "https://youtu.be/a1", "bard").status_code == 400

    settings.save({"claude_can_spend": True})
    assert claude_describe(client, "https://youtu.be/a4", "claude").status_code == 200
    assert usage()["describes"] == 4

    # The page's own describes are never refused or counted
    page = client.post("/api/jobs", json={"type": "describe", "urls": "https://youtu.be/p",
                                          "options": {"provider": "claude"}}, headers=H)
    assert page.status_code == 200 and usage()["describes"] == 4


def test_describes_a_day(client, stand_in_jobs):
    settings.save({"claude_describe_per_day": 3})
    r = claude_describe(client, "https://youtu.be/a1 https://youtu.be/a2", "none")
    assert r.status_code == 200 and usage()["describes"] == 2
    r = claude_describe(client, "https://youtu.be/a3 https://youtu.be/a4", "none")
    assert r.status_code == 403 and "1 more video today, not 2" in r.json()["detail"] and usage()["describes"] == 2
    assert claude_describe(client, "https://youtu.be/a3", "none").status_code == 200
    r = claude_describe(client, "https://youtu.be/a5", "none")
    assert r.status_code == 403 and "already described 3 videos today" in r.json()["detail"]
    assert claude_setup.describes_left() == 0 and client.get("/api/claude/setup").json()["describes_left_today"] == 0

    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    (settings.DATA_DIR / "claude_usage.json").write_text(json.dumps({"date": yesterday, "describes": 99}))
    assert claude_setup.describes_today() == 0
    assert claude_describe(client, "https://youtu.be/a6", "none").status_code == 200
    assert usage() == {"date": TODAY(), "describes": 1}
    (settings.DATA_DIR / "claude_usage.json").write_text("not json")
    assert claude_setup.describes_today() == 0


def test_the_daily_count_holds_when_requests_come_at_once():
    settings.save({"claude_describe_per_day": 10})
    results = []

    def ask():
        try:
            claude_setup.allow_describes("none", 1)
            results.append("ok")
        except claude_setup.Refused:
            results.append("refused")

    threads = [threading.Thread(target=ask) for _ in range(25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 10 and results.count("refused") == 15 and usage()["describes"] == 10


# --------------------------------------------------------------------------- status, NexLev and support details

def test_status_says_whether_the_claude_part_and_nexlev_are_there(client, monkeypatch):
    s = client.get("/api/status").json()
    assert s["mcp"] is True  # the tests' Python has it (requirements-dev.txt)
    monkeypatch.setattr(server, "nexlev", None)
    assert client.get("/api/status").json()["nexlev"] == {"connected": False, "account": None, "needs_sign_in": False,
                                                          "captions": "blocked"}
    monkeypatch.setattr(server, "nexlev", SimpleNamespace(status_brief=lambda: {
        "connected": True, "account": "made-up-account@example.com", "access_token": "eyJmadeup.madeup.madeup"},
        captions_mode=lambda: "first"))
    assert client.get("/api/status").json()["nexlev"] == {"connected": True, "account": "made-up-account@example.com",
                                                          "needs_sign_in": False, "captions": "first"}

    def broken():
        raise OSError("the file can't be read")

    monkeypatch.setattr(server, "nexlev", SimpleNamespace(status_brief=broken, captions_mode=lambda: "first"))
    assert client.get("/api/status").json()["nexlev"] == {"connected": False, "account": None, "needs_sign_in": False,
                                                          "captions": "blocked"}


def test_support_details_never_include_nexlev(client, monkeypatch):
    monkeypatch.setattr(server, "nexlev", SimpleNamespace(status_brief=lambda: {
        "connected": True, "account": "made-up-account@example.com"}))
    settings.ensure_dirs()
    (settings.DATA_DIR / "nexlev.json").write_text(json.dumps({"account": "made-up-account@example.com",
                                                               "refresh_token": "made-up-refresh-token"}))
    text = client.get("/api/support-details").json()["text"]
    assert "made-up" not in text and "nexlev" not in text.lower()


def test_nexlev_routes_are_included_when_that_part_is_there(client):
    if server.nexlev_api is None:
        pytest.skip("toolkit/nexlev_api.py isn't there (yet)")
    assert client.get("/api/nexlev/status").status_code != 404


# --------------------------------------------------------------------------- no key in what Claude reads

def test_job_errors_never_hold_a_saved_key():
    settings.save({"youtube_api_key": "MadeUpYoutubeKey123456", "proxy": "http://ana:MadeUpPass99@proxy.example:8080"})
    manager = jobs.JobManager(max_workers=1)

    def fails(job):
        raise ToolkitError("YouTube said no to https://www.googleapis.com/youtube/v3/videos?id=1&key="
                           "MadeUpYoutubeKey123456 (through http://ana:MadeUpPass99@proxy.example:8080)",
                           f"The file is in {Path.home() / 'Downloads'}. Bearer sk-ant-MadeUpForTests0123456789xyz")

    job = manager.submit("analytics", "https://www.youtube.com/@x", {"from_claude": True}, fails)
    for _ in range(200):
        if job.status == "error":
            break
        time.sleep(0.02)
    assert job.status == "error"
    shown = job.error + " " + job.hint
    assert "MadeUpYoutubeKey123456" not in shown and "MadeUpPass99" not in shown and "sk-ant-Made" not in shown
    assert "[hidden]" in job.error and "YouTube said no" in job.error
    assert str(Path.home() / "Downloads") in job.hint  # the page shows real folders: no "~" here


def test_youtube_api_errors_never_quote_the_address(monkeypatch):
    import requests

    key = "AIzaMadeUpForTestsOnly_0123456789abcdefg"

    def refuse(url, params=None, **kwargs):
        raise requests.ConnectionError(f"Max retries exceeded with url: /youtube/v3/videos?id=1&key={params['key']}")

    monkeypatch.setattr(youtube_api.requests, "get", refuse)
    with pytest.raises(ToolkitError) as caught:
        youtube_api._get("videos", {"id": "1"}, key)
    assert key not in str(caught.value) and key not in (caught.value.hint or "")
    assert applog.hide_keys(f"https://x/?key={key}", saved=False) == "https://x/?key=[hidden]"


# --------------------------------------------------------------------------- the optional part

def test_the_claude_part_is_optional_and_named_plainly():
    names = [part[0] for part in run.OPTIONAL_PARTS]
    assert names.index("claude") == names.index("ocr") + 1
    name, args, module, label, fallback = run.OPTIONAL_PARTS[names.index("claude")]
    assert (args, module, label) == (["mcp>=2.3,<3"], "mcp", "the Claude app connection")
    assert "Everything else works" in fallback
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "mcp" not in [line.split("#")[0].strip().split(">")[0].split("=")[0] for line in requirements.splitlines()]
    assert "mcp>=2.3,<3" in (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")


def test_the_extension_lists_the_tools_the_program_has():
    pytest.importorskip("mcp")
    import anyio

    import toolkit_mcp

    async def names():
        return [t.name for t in await toolkit_mcp.mcp.list_tools()]

    assert anyio.run(names) == [name for name, _ in claude_setup.TOOLS]
    assert all(len(text) < 80 for _, text in claude_setup.TOOLS)
