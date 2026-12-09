"""run.py opened with a Python installed for the whole computer (double-clicked as "run", say) hands over to the
Start file, which builds the app's own .venv from the best Python on the computer."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import run

ROOT = Path(run.__file__).resolve().parent
bash = shutil.which("bash")
base_python = getattr(sys, "_base_executable", None)


@pytest.fixture
def app(tmp_path, monkeypatch):
    folder = tmp_path / "My Apps & Co" / "social-toolkit"
    folder.mkdir(parents=True)
    monkeypatch.setattr(run, "ROOT", folder)
    monkeypatch.delenv(run.HANDED_OVER, raising=False)
    return folder


@pytest.fixture
def no_side_effects(monkeypatch):
    """main() changes the folder and sys.path; put both back afterwards."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "path", list(sys.path))


def test_a_virtual_environment_is_not_system_wide():
    assert run.system_wide_python() is (sys.prefix == sys.base_prefix)


@pytest.mark.parametrize("argv, handed_over, expected", [
    (["run.py"], False, True),
    (["run.py", "--no-browser"], False, True),
    (["run.py", "--skip-install"], False, False),  # the developer looks after the parts
    (["run.py"], True, False),  # the Start file's own run never hands over again
])
def test_only_a_system_wide_python_hands_over(monkeypatch, argv, handed_over, expected):
    monkeypatch.delenv(run.HANDED_OVER, raising=False)
    if handed_over:
        monkeypatch.setenv(run.HANDED_OVER, "1")
    monkeypatch.setattr(run.sys, "argv", argv)
    monkeypatch.setattr(run, "system_wide_python", lambda: True)
    assert run.should_hand_over() is expected
    monkeypatch.setattr(run, "system_wide_python", lambda: False)
    assert run.should_hand_over() is False


def test_windows_runs_the_bat_in_this_window_with_its_path_quoted(app, monkeypatch):
    bat = app / "Start-Windows.bat"
    bat.write_text("@echo off\r\n")
    monkeypatch.setattr(run.sys, "argv", ["run.py", "--no-browser", r"C:\a file.txt", "--stable-engine"])
    monkeypatch.setenv("ComSpec", r"C:\Windows\system32\cmd.exe")
    seen = {}

    def call(line, env):
        seen.update(line=line, env=env)
        return 3

    monkeypatch.setattr(run.subprocess, "call", call)
    assert run.hand_over_to_start_file(windows=True) == 3
    # cmd /c drops the outer quotes only: the folder name's spaces and & stay inside the inner ones
    assert seen["line"] == f'"C:\\Windows\\system32\\cmd.exe" /c ""{bat}" --no-browser --stable-engine"'
    assert seen["env"][run.HANDED_OVER] == "1"
    assert run.HANDED_OVER not in os.environ  # only the Start file gets it


def test_ctrl_c_while_the_bat_runs_ends_quietly(app, monkeypatch):
    (app / "Start-Windows.bat").write_text("@echo off\r\n")

    def call(line, env):
        raise KeyboardInterrupt

    monkeypatch.setattr(run.subprocess, "call", call)
    assert run.hand_over_to_start_file(windows=True) == 0


def test_mac_and_linux_hand_over_to_start_sh_in_this_process(app, monkeypatch):
    (app / "start.sh").write_text("#!/bin/bash\n")
    monkeypatch.setattr(run.sys, "argv", ["run.py", "--no-browser"])
    monkeypatch.setattr(run.shutil, "which", lambda name: "/usr/bin/bash" if name == "bash" else None)
    seen = {}
    monkeypatch.setattr(run.os, "execve", lambda path, args, env: seen.update(path=path, args=args, env=env))
    assert run.hand_over_to_start_file(windows=False) == 0
    assert seen["path"] == "/usr/bin/bash"
    assert seen["args"] == ["/usr/bin/bash", str(app / "start.sh"), "--no-browser"]
    assert seen["env"][run.HANDED_OVER] == "1"


@pytest.mark.parametrize("windows", [True, False])
def test_without_a_start_file_it_goes_on_as_before(app, monkeypatch, windows):
    monkeypatch.setattr(run.subprocess, "call", lambda *a, **k: pytest.fail("nothing to hand over to"))
    monkeypatch.setattr(run.os, "execve", lambda *a: pytest.fail("nothing to hand over to"))
    assert run.hand_over_to_start_file(windows=windows) is None


def test_without_bash_it_goes_on_as_before(app, monkeypatch):
    (app / "start.sh").write_text("#!/bin/bash\n")
    monkeypatch.setattr(run.shutil, "which", lambda name: None)
    monkeypatch.setattr(run.os, "execve", lambda *a: pytest.fail("no bash to run start.sh with"))
    assert run.hand_over_to_start_file(windows=False) is None


def test_main_hands_over_before_taking_the_lock(monkeypatch, no_side_effects):
    monkeypatch.setattr(run, "should_hand_over", lambda: True)
    monkeypatch.setattr(run, "hand_over_to_start_file", lambda: 5)
    monkeypatch.setattr(run, "take_lock", lambda: pytest.fail("the Start file's copy takes the lock"))
    assert run.main() == 5


def test_main_goes_on_when_there_is_nothing_to_hand_over_to(monkeypatch, no_side_effects):
    monkeypatch.setattr(run, "should_hand_over", lambda: True)
    monkeypatch.setattr(run, "hand_over_to_start_file", lambda: None)
    monkeypatch.setattr(run, "take_lock", lambda: False)
    monkeypatch.setattr(run, "wait_for_other", lambda no_browser: 9)
    assert run.main() == 9


@pytest.mark.skipif(os.name == "nt" or not bash or not base_python or base_python == sys.executable,
                    reason="needs bash and the Python this virtual environment was made from")
def test_run_py_from_a_system_wide_python_really_hands_over(tmp_path):
    system_wide = subprocess.run([base_python, "-I", "-c", "import sys; print(sys.prefix == sys.base_prefix)"],
                                 capture_output=True, text=True, timeout=60).stdout.strip()
    if system_wide != "True":
        pytest.skip("the base Python is itself a virtual environment")
    app = tmp_path / "app"
    app.mkdir()
    shutil.copy(ROOT / "run.py", app / "run.py")
    (app / "start.sh").write_text('echo "START.SH $* FROM=$SOCIAL_TOOLKIT_FROM_START_FILE"\n')
    env = {k: v for k, v in os.environ.items() if k != run.HANDED_OVER}
    result = subprocess.run([base_python, "-I", str(app / "run.py"), "--no-browser"], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=120, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Starting through start.sh" in result.stdout
    assert "START.SH --no-browser FROM=1" in result.stdout
    assert not (app / "data").exists()  # nothing installed or locked by the system-wide Python


def test_start_files_say_which_python_the_first_setup_uses():
    bat = (ROOT / "Start-Windows.bat").read_text()
    assert bat.index("First-time setup") < bat.index("print('  Using Python'") < bat.index("-m venv")
    sh = (ROOT / "start.sh").read_text()
    assert sh.index("First-time setup") < sh.index('print("  Using Python"') < sh.index("-m venv --clear")


python3 = next((p for p in (shutil.which(f"python3.{v}") for v in (13, 12, 14, 11)) if p), None)


@pytest.mark.skipif(os.name == "nt" or not bash or not python3, reason="needs bash and Python 3.11+ on PATH")
def test_start_sh_shows_the_python_it_sets_up_with(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    shutil.copy(ROOT / "start.sh", app / "start.sh")
    (app / "run.py").write_text("print('RUNPY')\n")
    result = subprocess.run([bash, str(app / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "  Using Python 3." in result.stdout and "RUNPY" in result.stdout
