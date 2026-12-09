"""run.py opened with a Python installed for the whole computer (double-clicked as "run", say) hands over to the
Start file, which builds the app's own .venv from the best Python on the computer."""

from __future__ import annotations

import os
import select
import shutil
import subprocess
import sys
import time
import types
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
    monkeypatch.setattr(run, "HERE", folder)
    monkeypatch.delenv(run.HANDED_OVER, raising=False)
    return folder


@pytest.fixture
def system_wide(monkeypatch):
    """Looks like a double-clicked run.py: a system-wide Python, in a terminal, outside IDLE."""
    monkeypatch.delenv(run.HANDED_OVER, raising=False)
    monkeypatch.setattr(run.sys, "argv", ["run.py"])
    monkeypatch.setattr(run, "system_wide_python", lambda: True)
    monkeypatch.setattr(run.os, "isatty", lambda fd: True)
    monkeypatch.delitem(sys.modules, "idlelib", raising=False)


# The rule of run.system_wide_python(), for a Python run in another process
SYSTEM_WIDE_PROBE = ("import sys, pathlib; p = pathlib.Path(sys.prefix); "
                     "print(sys.prefix == sys.base_prefix and ((p / 'condabin').is_dir() "
                     "or not (p / 'conda-meta').is_dir()))")


def test_a_virtual_environment_is_not_system_wide():
    prefix = Path(sys.prefix)
    project_conda = (prefix / "conda-meta").is_dir() and not (prefix / "condabin").is_dir()
    assert run.system_wide_python() is (sys.prefix == sys.base_prefix and not project_conda)


def test_a_conda_environment_made_for_a_project_is_not_system_wide(tmp_path, monkeypatch):
    (tmp_path / "conda-meta").mkdir()
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path))
    assert run.system_wide_python() is False
    (tmp_path / "conda-meta").rmdir()
    assert run.system_wide_python() is True


def test_conda_base_is_system_wide_so_the_app_isnt_installed_into_it(tmp_path, monkeypatch):
    # conda runs from its base environment (condabin holds conda itself): the app's parts don't belong there
    (tmp_path / "conda-meta").mkdir()
    (tmp_path / "condabin").mkdir()
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path))
    assert run.system_wide_python() is True


@pytest.mark.parametrize("windows", [True, False])
def test_a_double_clicked_run_py_hands_over(system_wide, windows):
    assert run.should_hand_over(windows=windows) is True


@pytest.mark.parametrize("windows", [True, False])
def test_skip_install_a_hand_over_already_made_or_a_virtual_environment_run_in_place(system_wide, monkeypatch,
                                                                                      windows):
    monkeypatch.setattr(run.sys, "argv", ["run.py", "--skip-install"])  # the developer looks after the parts
    assert run.should_hand_over(windows=windows) is False
    monkeypatch.setattr(run.sys, "argv", ["run.py"])
    monkeypatch.setenv(run.HANDED_OVER, "1")  # the Start file's own run never hands over again
    assert run.should_hand_over(windows=windows) is False
    monkeypatch.delenv(run.HANDED_OVER)
    monkeypatch.setattr(run, "system_wide_python", lambda: False)
    assert run.should_hand_over(windows=windows) is False


def test_mac_and_linux_hand_over_only_in_a_terminal_and_not_from_idle(system_wide, monkeypatch):
    monkeypatch.setattr(run.os, "isatty", lambda fd: False)  # output piped or sent to a file, or no window
    assert run.should_hand_over(windows=False) is False
    monkeypatch.setattr(run.os, "isatty", lambda fd: True)
    monkeypatch.setitem(sys.modules, "idlelib", types.ModuleType("idlelib"))  # IDLE's Run Module
    assert run.should_hand_over(windows=False) is False
    # On Windows the Start file gets a window of its own when there's none, so it still hands over
    assert run.should_hand_over(windows=True) is True


def test_windows_runs_the_bat_in_this_window_with_its_path_quoted(app, monkeypatch):
    bat = app / "Start-Windows.bat"
    bat.write_text("@echo off\r\n")
    monkeypatch.setattr(run.sys, "argv", ["run.py", "--no-browser", r"C:\a file.txt", "--stable-engine"])
    monkeypatch.setattr(run.sys, "executable", r"C:\Python315\python.exe")
    monkeypatch.setenv("ComSpec", r"C:\Windows\system32\cmd.exe")
    seen = {}

    def call(line, env, cwd):
        seen.update(line=line, env=env, cwd=cwd)
        return 3

    monkeypatch.setattr(run.subprocess, "call", call)
    assert run.hand_over_to_start_file(windows=True) == 3
    # cmd /c drops the outer quotes only: the folder name's spaces and & stay inside the inner ones
    assert seen["line"] == f'"C:\\Windows\\system32\\cmd.exe" /c ""{bat}" --no-browser --stable-engine"'
    assert seen["cwd"] == str(app)  # the folder as opened, which cmd can work in
    assert seen["env"][run.HANDED_OVER] == "1"
    assert seen["env"][run.OPENED_WITH] == r"C:\Python315\python.exe"
    assert run.HANDED_OVER not in os.environ and run.OPENED_WITH not in os.environ  # only the Start file gets them


def test_a_mapped_drive_keeps_its_letter_for_the_bat(monkeypatch):
    # resolve() turns Z:\ into \\server\share\ on Windows; HERE is the folder as it was opened
    assert run.HERE == Path(os.path.abspath(run.__file__)).parent
    assert run.ROOT == Path(run.__file__).resolve().parent


@pytest.mark.parametrize("windows", [True, False])
def test_a_run_py_linked_from_another_folder_finds_the_start_file_in_its_real_folder(tmp_path, monkeypatch,
                                                                                     windows):
    real, link_folder = tmp_path / "Apps" / "social-toolkit", tmp_path / "bin"
    real.mkdir(parents=True)
    link_folder.mkdir()
    name = "Start-Windows.bat" if windows else "start.sh"
    (real / name).write_text("")
    monkeypatch.setattr(run, "ROOT", real)  # resolve() follows the link
    monkeypatch.setattr(run, "HERE", link_folder)  # abspath() doesn't
    monkeypatch.delenv(run.HANDED_OVER, raising=False)
    monkeypatch.setattr(run.shutil, "which", lambda tool: "/usr/bin/bash" if tool == "bash" else None)
    seen = {}
    monkeypatch.setattr(run.subprocess, "call", lambda line, env, cwd: seen.update(line=line, cwd=cwd) or 0)
    monkeypatch.setattr(run.os, "execve", lambda path, args, env: seen.update(args=args))
    assert run.hand_over_to_start_file(windows=windows) == 0
    if windows:
        assert f'""{real / name}"' in seen["line"] and seen["cwd"] == str(real)
    else:
        assert seen["args"][1] == str(real / name)


def test_pythonw_hands_the_start_file_python_exe(tmp_path, monkeypatch):
    (tmp_path / "pythonw.exe").write_text("")
    (tmp_path / "python.exe").write_text("")
    monkeypatch.setattr(run.sys, "executable", str(tmp_path / "pythonw.exe"))
    assert run.opened_with() == str(tmp_path / "python.exe")
    monkeypatch.setattr(run.sys, "executable", "")
    assert run.opened_with() is None


def test_ctrl_c_while_the_bat_runs_ends_quietly(app, monkeypatch):
    (app / "Start-Windows.bat").write_text("@echo off\r\n")

    def call(line, env, cwd):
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
    assert seen["env"][run.HANDED_OVER] == "1" and seen["env"][run.OPENED_WITH] == sys.executable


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


def test_launch_hands_over_instead_of_starting_here(monkeypatch):
    monkeypatch.setattr(run, "should_hand_over", lambda: True)
    monkeypatch.setattr(run, "hand_over_to_start_file", lambda: 5)
    monkeypatch.setattr(run, "main", lambda: pytest.fail("the Start file's copy starts the app"))
    assert run.launch() == 5


def test_launch_starts_here_when_there_is_nothing_to_hand_over_to(monkeypatch):
    monkeypatch.setattr(run, "should_hand_over", lambda: True)
    monkeypatch.setattr(run, "hand_over_to_start_file", lambda: None)
    monkeypatch.setattr(run, "main", lambda: 9)
    assert run.launch() == 9
    monkeypatch.setattr(run, "should_hand_over", lambda: False)
    monkeypatch.setattr(run, "hand_over_to_start_file", lambda: pytest.fail("no hand-over needed"))
    assert run.launch() == 9


def test_main_itself_never_hands_over(monkeypatch):
    """Code (and tests) that call main() must never run a real Start file, whatever Python runs them."""
    monkeypatch.chdir(ROOT)  # main() changes the folder and sys.path: put both back afterwards
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(run, "should_hand_over", lambda *a, **k: pytest.fail("main() must not hand over"))
    monkeypatch.setattr(run, "hand_over_to_start_file", lambda *a, **k: pytest.fail("main() must not hand over"))
    monkeypatch.setattr(run, "take_lock", lambda: False)
    monkeypatch.setattr(run, "wait_for_other", lambda no_browser: 4)
    assert run.main() == 4


def _run_in_a_terminal(args, env, timeout=120):
    """Run args with a pseudo-terminal as their output, as a Terminal window would; return (code, output)."""
    import pty

    master, slave = pty.openpty()
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, env=env)
    os.close(slave)
    out = b""
    deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:  # the terminal closed: the program ended
                    break
                if not chunk:
                    break
                out += chunk
            elif proc.poll() is not None:
                break
    finally:
        os.close(master)
    return proc.wait(timeout=30), out.decode(errors="replace")


@pytest.mark.skipif(os.name == "nt" or not bash or not base_python or base_python == sys.executable,
                    reason="needs bash and the Python this virtual environment was made from")
@pytest.mark.parametrize("linked", [False, True], ids=["in-its-folder", "linked-from-another-folder"])
def test_run_py_from_a_system_wide_python_really_hands_over(tmp_path, linked):
    system_wide = subprocess.run([base_python, "-I", "-c", SYSTEM_WIDE_PROBE],
                                 capture_output=True, text=True, timeout=60).stdout.strip()
    if system_wide != "True":
        pytest.skip("the base Python is itself a virtual environment, or a conda environment made for a project")
    app = tmp_path / "app"
    app.mkdir()
    shutil.copy(ROOT / "run.py", app / "run.py")
    (app / "start.sh").write_text('echo "START.SH $* FROM=$SOCIAL_TOOLKIT_FROM_START_FILE PY=$SOCIAL_TOOLKIT_PYTHON"\n')
    script = app / "run.py"
    if linked:  # say, ~/.local/bin/social-toolkit -> ~/Apps/social-toolkit/run.py
        (tmp_path / "bin").mkdir()
        script = tmp_path / "bin" / "social-toolkit"
        script.symlink_to(app / "run.py")
    env = {k: v for k, v in os.environ.items() if k not in (run.HANDED_OVER, run.OPENED_WITH)}
    env["PIP_NO_INDEX"] = "1"  # if it ever went on here instead, it must not install anything into that Python
    code, out = _run_in_a_terminal([base_python, "-I", str(script), "--no-browser"], env)
    assert code == 0, out
    assert "Starting through start.sh" in out
    assert f"START.SH --no-browser FROM=1 PY={base_python}" in out
    assert not (app / "data").exists()  # nothing installed or locked by the system-wide Python


def test_start_files_say_which_python_the_first_setup_uses():
    bat = (ROOT / "Start-Windows.bat").read_text()
    assert bat.index("First-time setup") < bat.index("print('  Using Python'") < bat.index("-m venv")
    sh = (ROOT / "start.sh").read_text()
    assert sh.index("First-time setup") < sh.index('print("  Using Python"') < sh.index("-m venv --clear")


def test_the_bat_works_from_a_network_folder_and_falls_back_on_the_opening_python():
    bat = (ROOT / "Start-Windows.bat").read_text().replace("\r\n", "\n")
    # cmd can't work in a \\server\share folder: the cd may fail, so nothing below may rely on the current folder
    assert 'cd /d "%~dp0" 2>nul\n' in bat
    assert '"%VPY%" "%~dp0run.py" %*' in bat and '"%VPY%" run.py' not in bat
    # The Python run.py was opened with comes last, after every usual way of finding one
    order = [bat.index('set "PYCMD=python"'), bat.index("if not defined SOCIAL_TOOLKIT_PYTHON goto no_python"),
             bat.index('set PYCMD="%SOCIAL_TOOLKIT_PYTHON%"'), bat.index(":make_venv")]
    assert order == sorted(order)
    sh = (ROOT / "start.sh").read_text()
    assert 'python3.11 python3 "${SOCIAL_TOOLKIT_PYTHON:-}"; do' in sh


def test_the_bat_takes_only_an_exit_code_of_0_for_success():
    """"if errorlevel 1" means "1 or more". The Python install manager says a version is missing with a negative
    exit code (0xA0000006), and a crash ends with a negative one too: "if errorlevel 1" takes both for success."""
    bat = (ROOT / "Start-Windows.bat").read_text().replace("\r\n", "\n")
    code = [line.strip() for line in bat.splitlines() if not line.strip().lower().startswith("rem ")]
    assert not [line for line in code if "errorlevel " in line.lower()]
    for probe in ("py -%%V -c", "py -3 -c", "python -c"):
        line = next(line for line in code if line.startswith(probe))
        assert ' <nul >nul 2>&1 && set "PYCMD=' in line, line
    assert next(line for line in code if line.startswith('"%SOCIAL_TOOLKIT_PYTHON%" -c')).endswith(
        " <nul >nul 2>&1 || goto no_python")
    assert next(line for line in code if " -m venv " in line).endswith(" || goto venv_failed")
    after_run = code[code.index('"%VPY%" "%~dp0run.py" %*') + 1:][:4]
    assert after_run == ['if "%ERRORLEVEL%"=="0" exit /b 0', 'if "%ERRORLEVEL%"=="-1073741510" exit /b 0',
                         'if "%ERRORLEVEL%"=="75" goto switch_python',  # run.py asks for another Python
                         "goto failed"]  # -1073741510 is Ctrl+C
    # A half-made environment is removed, or the next start would use it as if it were whole
    failed = code[code.index(":venv_failed"):]
    assert failed[1] == 'if exist "%~dp0.venv" rmdir /s /q "%~dp0.venv" 2>nul'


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


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_falls_back_on_the_python_run_py_was_opened_with(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    shutil.copy(ROOT / "start.sh", app / "start.sh")
    (app / "run.py").write_text("import sys\nprint('RUNPY', sys.version_info >= (3, 11))\n")
    tools = tmp_path / "bin"  # a PATH with no Python on it at all
    tools.mkdir()
    for tool in ("dirname", "uname"):
        if shutil.which(tool):
            (tools / tool).symlink_to(shutil.which(tool))
    env = {"PATH": str(tools), "HOME": str(tmp_path)}
    found = subprocess.run([bash, str(app / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=300, env={**env, run.OPENED_WITH: sys.executable})
    assert found.returncode == 0, found.stdout + found.stderr
    assert "Using Python 3." in found.stdout and "RUNPY True" in found.stdout
    shutil.rmtree(app / ".venv")
    missing = subprocess.run([bash, str(app / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=300, env=env)
    assert missing.returncode != 0 and "Python 3.11 or newer is needed" in missing.stdout
