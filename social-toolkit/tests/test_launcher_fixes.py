"""The launcher: install record tied to its .venv, retries of optional parts, Python versions, Start files."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import run

ROOT = Path(run.__file__).resolve().parent
CORE_HASH = run.file_hash(ROOT / "requirements.txt")


@pytest.fixture
def launcher(tmp_path, monkeypatch, capsys):
    """run.ensure_installed() with its state file in a temp folder and pip replaced by a recorder."""
    data = tmp_path / "data"
    monkeypatch.setattr(run, "DATA", data)
    monkeypatch.setattr(run, "STATE_FILE", data / "install-state.json")
    monkeypatch.setattr(run, "CHECK_CLAUDE_FILE", data / "check-claude-part")  # round 5: never the real data folder

    class Fake:
        calls: list[list[str]] = []
        results: dict[str, bool] = {}  # first pip argument -> result, default True
        missing: set[str] = set()      # modules find_spec should not find

        @staticmethod
        def state(**values) -> None:
            data.mkdir(exist_ok=True)
            run.STATE_FILE.write_text(json.dumps(values), encoding="utf-8")

        @staticmethod
        def saved() -> dict:
            return json.loads(run.STATE_FILE.read_text(encoding="utf-8"))

        @staticmethod
        def installs() -> list[str]:
            """Which parts pip was asked for: 'core', 'ai', 'deno' (pip's own upgrade left out)."""
            names = []
            for args in Fake.calls:
                if args[:2] == ["--upgrade", "pip"]:
                    continue
                if args[0] == "-r":
                    names.append("ai" if args[1].endswith("requirements-ai.txt") else "core")
                else:
                    names.append(args[0].split(">")[0])
            return names

        @staticmethod
        def output() -> str:
            return capsys.readouterr().out

    def fake_pip(args, quiet=False, timeout=None):
        Fake.calls.append(list(args))
        key = "ai" if args[-1].endswith("requirements-ai.txt") else \
              "core" if args[-1].endswith("requirements.txt") else args[0].split(">")[0]
        return Fake.results.get(key, True)

    monkeypatch.setattr(run, "pip_install", fake_pip)
    monkeypatch.setattr(run, "installed", lambda module: module not in Fake.missing)
    Fake.calls, Fake.results, Fake.missing = [], {}, set()
    return Fake


def _good_state(**extra) -> dict:
    return {**run.this_python(), "core": CORE_HASH, "last_update": time.time(),
            "deno_ok": True, "deno_tries": 1, "ai_ok": True, "ai_tries": 1, "ocr_ok": True, "ocr_tries": 1,
            "claude_ok": True, "claude_tries": 1, **extra}


# ----------------------------------------------------------------------------- record tied to the .venv

def test_nothing_reinstalled_when_record_matches_this_environment(launcher):
    launcher.state(**_good_state())
    assert run.ensure_installed() is True
    assert launcher.installs() == []


def test_record_from_another_environment_is_not_trusted(launcher):
    # data/ copied from an older copy of the app, or a .venv rebuilt with another Python
    launcher.state(**_good_state(prefix="/old/social-toolkit/.venv", py="3.12.1 (main)"))
    assert run.ensure_installed() is True
    assert launcher.installs() == ["core", "deno", "ai", "rapidocr", "mcp"]
    saved = launcher.saved()
    assert saved["prefix"] == os.path.normcase(sys.prefix) and saved["py"] == sys.version
    assert saved["core"] == CORE_HASH
    assert saved["ai_ok"] is True and saved["deno_ok"] is True


def test_old_record_without_environment_is_not_trusted(launcher):
    # Written by the previous launcher, which did not record the environment
    launcher.state(core=CORE_HASH, last_update=time.time(), deno_ok=True, deno_tries=1, ai_ok=False, ai_tries=3)
    assert run.ensure_installed() is True
    assert launcher.installs() == ["core", "deno", "ai", "rapidocr", "mcp"]


def test_deleted_venv_rebuilt_in_place_reinstalls_core(launcher):
    # Same folder and same Python, so the record matches, but the new .venv is empty
    launcher.state(**_good_state())
    launcher.missing = {"uvicorn", "fastapi", "yt_dlp", "faster_whisper", "deno"}
    assert run.ensure_installed() is True
    assert launcher.installs() == ["core", "deno", "ai", "rapidocr", "mcp"]


def test_ai_marked_ok_but_missing_is_installed_again(launcher):
    launcher.state(**_good_state())
    launcher.missing = {"faster_whisper"}
    assert run.ensure_installed() is True
    assert launcher.installs() == ["ai"]


# ----------------------------------------------------------------------------- optional parts are not given up for good

def test_optional_part_waits_a_day_after_three_failures_then_tries_again(launcher):
    launcher.state(**_good_state(ai_ok=False, ai_tries=3, ai_last_try=time.time() - 3600))
    launcher.results["ai"] = False
    assert run.ensure_installed() is True
    assert launcher.installs() == []
    assert "try again tomorrow" in launcher.output()

    launcher.state(**_good_state(ai_ok=False, ai_tries=3, ai_last_try=time.time() - run.RETRY_AFTER_SECONDS - 60))
    assert run.ensure_installed() is True
    assert launcher.installs() == ["ai"]
    assert launcher.saved()["ai_tries"] == 4


def test_optional_part_success_after_retry_is_remembered(launcher):
    launcher.state(**_good_state(ai_ok=False, ai_tries=5, ai_last_try=0))
    assert run.ensure_installed() is True
    saved = launcher.saved()
    assert saved["ai_ok"] is True and saved["ai_tries"] == 0
    launcher.calls.clear()
    assert run.ensure_installed() is True
    assert launcher.installs() == []


def test_new_app_version_gives_failed_parts_a_fresh_chance(launcher):
    launcher.state(**_good_state(core="older-version", ai_ok=False, ai_tries=3, ai_last_try=time.time()))
    assert run.ensure_installed() is True
    assert launcher.installs() == ["core", "ai"]


def test_first_failures_are_retried_on_the_next_start(launcher):
    launcher.state(**_good_state(ai_ok=False, ai_tries=1, ai_last_try=time.time()))
    launcher.results["ai"] = False
    assert run.ensure_installed() is True
    assert launcher.installs() == ["ai"]
    assert launcher.saved()["ai_tries"] == 2


# ----------------------------------------------------------------------------- Python versions and messages

def test_too_old_python_is_explained_before_any_install(launcher, monkeypatch):
    monkeypatch.setattr(run, "MIN_PYTHON", (99, 0))
    assert run.ensure_installed() is False
    assert launcher.calls == []
    out = launcher.output()
    assert "needs Python 99.0 or newer" in out and ".venv" in out


def test_core_install_failure_does_not_only_blame_the_internet(launcher):
    launcher.results["core"] = False
    assert run.ensure_installed() is False
    out = launcher.output()
    assert "lines above say why" in out
    assert not run.STATE_FILE.exists()  # nothing recorded, so the next start tries again


def test_ai_failure_on_too_new_python_says_which_python_to_install(launcher, monkeypatch):
    launcher.state(**_good_state(ai_ok=False, ai_tries=0))
    launcher.results["ai"] = False
    monkeypatch.setattr(run, "ai_python", lambda: "3.0")
    assert run.ensure_installed() is True
    out = launcher.output()
    assert "doesn't work with Python" in out and "install Python 3.0" in out


def test_ai_note_on_too_new_python_is_shown_on_waiting_days_too(launcher, monkeypatch):
    # After 3 failures the launcher only retries once a day; the way out must still be shown every start
    launcher.state(**_good_state(ai_ok=False, ai_tries=3, ai_last_try=time.time()))
    monkeypatch.setattr(run, "ai_python", lambda: "3.0")
    assert run.ensure_installed() is True
    assert launcher.installs() == []
    out = launcher.output()
    assert "try again tomorrow" in out and "doesn't work with Python" in out and "install Python 3.0" in out


def test_missing_ffmpeg_or_requests_forces_a_core_reinstall(launcher):
    # The app tells users to "run the Start file again" when ffmpeg is missing; that must reinstall it
    for module in ("imageio_ffmpeg", "requests", "anthropic"):
        launcher.calls.clear()
        launcher.state(**_good_state())
        launcher.missing = {module}
        assert run.ensure_installed() is True
        assert launcher.installs()[0] == "core", module


def test_import_caches_refreshed_after_installing(launcher, monkeypatch):
    # main() imports uvicorn right after the install; a stale finder cache must not hide it
    calls = []
    monkeypatch.setattr(run.importlib, "invalidate_caches", lambda: calls.append(1))
    launcher.state(**_good_state(core="older-version"))
    assert run.ensure_installed() is True
    assert calls


def test_ai_failure_on_supported_python_has_no_version_note(launcher, monkeypatch):
    launcher.state(**_good_state(ai_ok=False, ai_tries=0))
    launcher.results["ai"] = False
    monkeypatch.setattr(run, "ai_python", lambda: "99.0")
    assert run.ensure_installed() is True
    assert "doesn't work with Python" not in launcher.output()


def test_ai_python_matches_onnxruntime_wheels(monkeypatch):
    monkeypatch.setattr(run.sys, "platform", "darwin")
    monkeypatch.setattr(run.platform, "machine", lambda: "x86_64")
    assert run.ai_python() == "3.13"  # no Intel Mac onnxruntime packages after 3.13
    monkeypatch.setattr(run.platform, "machine", lambda: "arm64")
    assert run.ai_python() == "3.14"
    monkeypatch.setattr(run.sys, "platform", "win32")
    monkeypatch.setattr(run.platform, "machine", lambda: "AMD64")
    assert run.ai_python() == "3.14"


# ----------------------------------------------------------------------------- Start files

def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _min_python_checks(text: str) -> set[str]:
    return set(re.findall(r"sys\.version_info >= \((\d+), (\d+)\)", text))


def test_launchers_and_readme_agree_on_the_minimum_python():
    want = {tuple(map(str, run.MIN_PYTHON))}
    assert run.MIN_PYTHON == (3, 11)
    for name in ("Start-Windows.bat", "start.sh", "Start-Mac.command"):
        text = _read(name)
        assert _min_python_checks(text) == want, name
        assert "3.10" not in text, name
        assert "Python 3.11 or newer is needed" in text, name
    assert "python3.10" not in _read("start.sh")
    assert "**Python 3.11 or newer**" in _read("README.md")


def test_windows_launcher_prefers_versions_the_ai_transcriber_supports():
    text = _read("Start-Windows.bat")
    loop = re.search(r"for %%V in \(([^)]*)\) do", text)
    assert loop and loop.group(1).split() == ["3.13", "3.12", "3.14", "3.11"]
    assert text.index("for %%V") < text.index("py -3 -c") < text.index("python -c")
    # Every probe reads from nul, so a "install this version?" question can't hang the window
    for line in text.splitlines():
        if re.match(r"\s*(py|python) -", line):
            assert "<nul" in line, line


def test_windows_launcher_stops_when_opened_from_inside_the_zip():
    text = _read("Start-Windows.bat")
    check = text.index('if not exist "%~dp0run.py" goto not_unzipped')
    assert check < text.index("-m venv")
    assert "Extract All" in text[text.index(":not_unzipped"):]


def test_windows_launcher_keeps_crlf_and_plain_cmd_syntax():
    raw = (ROOT / "Start-Windows.bat").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n") > 0
    text = raw.decode("ascii")
    assert "powershell" not in text.lower() and "$(" not in text
    depth = 0
    for line in text.splitlines():
        if re.match(r"\s*(rem|echo)\b", line, re.I):
            continue
        unquoted = re.sub(r'"[^"]*"', "", line)
        depth += unquoted.count("(") - unquoted.count(")")
        assert depth >= 0, line
    assert depth == 0
    for label in re.findall(r"goto (\w+)", text):
        assert f"\n:{label}" in text.replace("\r\n", "\n"), label


def test_mac_and_linux_launchers_are_the_same_script():
    assert _read("start.sh") == _read("Start-Mac.command")
    text = _read("start.sh")
    assert "-m venv --clear .venv" in text
    # The .venv counts as usable only if its Python runs, has pip and is new enough
    assert ".venv/bin/python -c 'import pip, sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'" in text
    assert "delete the" in text and ".venv" in text
    # On Linux "open" can be openvt, which prints a console error instead of opening a browser
    assert "command -v open" not in text
    assert text.index('[ "$(uname)" = "Darwin" ]') < text.index('open "https://www.python.org/downloads/"')
    assert "sudo apt install $PY-venv" in text


bash = shutil.which("bash")
python3 = next((p for p in (shutil.which(f"python3.{v}") for v in (13, 12, 14, 11)) if p), None)


@pytest.mark.skipif(os.name == "nt" or not bash or not python3, reason="needs bash and Python 3.11+ on PATH")
def test_start_sh_repairs_a_venv_whose_python_was_removed(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    shutil.copy(ROOT / "start.sh", app / "start.sh")
    (app / "run.py").write_text("import sys\nprint('RUNPY', sys.prefix)\n")
    (app / ".venv" / "bin").mkdir(parents=True)
    (app / ".venv" / "bin" / "python").symlink_to("/nonexistent/python3.12")  # dangling link
    result = subprocess.run([bash, str(app / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RUNPY" in result.stdout and str(app / ".venv") in result.stdout
    assert (app / ".venv" / "bin" / "python").resolve().exists()


@pytest.mark.skipif(os.name == "nt" or not bash or not python3, reason="needs bash and Python 3.11+ on PATH")
def test_start_sh_rebuilds_a_venv_made_by_a_too_old_python(tmp_path):
    app = tmp_path / "app"
    (app / ".venv" / "bin").mkdir(parents=True)
    shutil.copy(ROOT / "start.sh", app / "start.sh")
    (app / "run.py").write_text("import sys\nprint('RUNPY', sys.prefix)\n")
    # Stands in for a Python 3.10 .venv: it runs and has pip, but fails the version check
    fake = app / ".venv" / "bin" / "python"
    fake.write_text(f'#!/bin/sh\ncase "$*" in *version_info*) exit 1;; esac\nexec "{python3}" "$@"\n')
    fake.chmod(0o755)
    result = subprocess.run([bash, str(app / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    # Not the first time: the one there didn't do any more
    assert "Setting up again: creating a new private Python environment..." in result.stdout
    assert "First-time setup" not in result.stdout and "RUNPY" in result.stdout
    assert fake.is_symlink()  # replaced by a real environment


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_outside_the_unzipped_folder_says_to_unzip(tmp_path):
    shutil.copy(ROOT / "start.sh", tmp_path / "start.sh")
    result = subprocess.run([bash, str(tmp_path / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 1
    assert "Unzip the whole social-toolkit folder first" in result.stdout
    assert not (tmp_path / ".venv").exists()
