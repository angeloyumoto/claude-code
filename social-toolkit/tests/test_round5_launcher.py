"""Round 5, the Start file's Python side (run.py):

A. What the Start file installs works in the same start. Python reads .pth files only when it starts, and on Windows
   the Claude part (which NexLev uses too) needs pywin32, whose modules are found only through pywin32.pth. So
   ensure_installed() reads the .pth files the installs added or changed, the way Python does at its next start.
B'. (toolkit/nexlev.py, see test_round5_nexlev_part.py) The app leaves data/check-claude-part when the part is
   installed but didn't load.
C. The next start checks that part in a new Python: quiet when it loads, a plain message in the black window when it
   doesn't (and pip is asked for it again on the start after).

Nothing here reaches the network or runs pip: pip is replaced by a recorder, the site folder is a temporary one, and
the only new Pythons started import modules of the standard library (or one that doesn't exist)."""

from __future__ import annotations

import importlib
import importlib.util
import json
import site
import subprocess
import sys
from pathlib import Path

import pytest

import run
from test_launcher_fixes import _good_state, launcher  # noqa: F401 - the fixture, shared with the older tests


# ----------------------------------------------------------------------------- A: a temporary site folder

@pytest.fixture
def site_dir(tmp_path, monkeypatch):
    """A site-packages folder of its own, the only one run.py looks at, and sys.path and the imported modules put
    back as they were after the test."""
    folder = tmp_path / "site-packages"
    folder.mkdir()
    monkeypatch.setattr(run, "site_folders", lambda: [str(folder)])
    monkeypatch.setattr(sys, "path", list(sys.path))
    before = set(sys.modules)
    yield folder
    for name in set(sys.modules) - before:
        if name.startswith("round5_"):
            del sys.modules[name]
    importlib.invalidate_caches()


def hidden_package(site_dir: Path, name: str = "round5_pthdemo") -> Path:
    """A module in a folder of its own inside the site folder: importable only once that folder is on sys.path, as
    pywin32's modules are (site-packages/win32, put there by pywin32.pth)."""
    inner = site_dir / "hidden"
    inner.mkdir(exist_ok=True)
    (inner / f"{name}.py").write_text("VALUE = 42\n", encoding="utf-8")
    return inner


def counting_line(marks: Path, mark: str = "x") -> str:
    """A .pth "import" line with an effect that can be seen: each run adds `mark` to the file `marks`."""
    return (f"import pathlib; f = pathlib.Path({str(marks)!r}).open('a', encoding='utf-8'); f.write({mark!r}); "
            "f.close()")


def importable(name: str) -> bool:
    importlib.invalidate_caches()
    return importlib.util.find_spec(name) is not None


def runs(marks: Path) -> str:
    return marks.read_text(encoding="utf-8") if marks.exists() else ""


def test_a_package_reachable_only_through_a_new_pth_file_imports_in_the_same_start(site_dir, tmp_path, capsys):
    inner, marks = hidden_package(site_dir), tmp_path / "marks.txt"
    before = run.pth_files()  # what ensure_installed() notes before its installs
    assert before == {}
    # pip installs a package whose modules sit in their own folder, with a .pth that points there (like pywin32)
    (site_dir / "round5_demo.pth").write_text("\n".join([
        "# a comment line is passed over",
        "hidden",  # a folder next to the .pth file
        "does-not-exist",  # not there: not added
        counting_line(marks),
        "",
    ]), encoding="utf-8")
    assert not importable("round5_pthdemo")  # what happened before round 5: found only at the next start
    run.read_new_pth_files(before)
    assert importable("round5_pthdemo")
    assert importlib.import_module("round5_pthdemo").VALUE == 42
    assert str(inner) in sys.path and str(site_dir / "does-not-exist") not in sys.path
    assert runs(marks) == "x"  # the import line ran once
    assert capsys.readouterr() == ("", "")  # nothing in the black window

    # Unchanged: not read again (its import line doesn't run twice, its folder isn't added twice)
    run.read_new_pth_files(before | run.pth_files())
    run.read_new_pth_files(run.pth_files())
    assert runs(marks) == "x" and sys.path.count(str(inner)) == 1

    # Changed by a later install: read again; a folder already on the path isn't added again
    (site_dir / "round5_demo.pth").write_text("hidden\n" + counting_line(marks, "y") + "\n", encoding="utf-8")
    run.read_new_pth_files(before)
    assert runs(marks) == "xy" and sys.path.count(str(inner)) == 1


def test_the_files_are_read_in_order_and_only_the_new_or_changed_ones(site_dir, tmp_path):
    marks = tmp_path / "marks.txt"
    (site_dir / "b-old.pth").write_text(counting_line(marks, "O") + "\n", encoding="utf-8")
    before = run.pth_files()
    for name, mark in (("c.pth", "C"), ("a.pth", "A"), (".hidden.pth", "H")):  # site.py skips names with a dot first
        (site_dir / name).write_text(counting_line(marks, mark) + "\n", encoding="utf-8")
    (site_dir / "notes.txt").write_text(counting_line(marks, "T") + "\n", encoding="utf-8")  # not a .pth file
    run.read_new_pth_files(before)
    assert runs(marks) == "AC"


def test_a_bad_pth_file_never_stops_the_start(site_dir, tmp_path, monkeypatch, capsys):
    marks = tmp_path / "marks.txt"
    before = run.pth_files()
    (site_dir / "a-broken.pth").write_text("import round5_no_such_module\n", encoding="utf-8")
    (site_dir / "b-bytes.pth").write_bytes(b"\xff\xfe\x00 not text \x00\n")
    (site_dir / "c-good.pth").write_text(counting_line(marks) + "\n", encoding="utf-8")
    run.read_new_pth_files(before)
    assert runs(marks) == "x"  # the good file after the broken ones still counts
    assert capsys.readouterr() == ("", "")  # Python's own reader writes the failing line to stderr: not here

    def broken(*args, **kwargs):
        raise RuntimeError("site.py of an unusual Python")

    (site_dir / "d-new.pth").write_text(counting_line(marks, "y") + "\n", encoding="utf-8")
    monkeypatch.setattr(site, "addpackage", broken)
    run.read_new_pth_files(before)  # says nothing, raises nothing
    monkeypatch.setattr(run, "pth_files", lambda: 1 / 0)
    run.read_new_pth_files(before)
    assert capsys.readouterr() == ("", "")


def test_the_folders_python_reads_at_its_start(tmp_path, monkeypatch):
    env, other, user = tmp_path / "env", tmp_path / "gone", tmp_path / "user"
    env.mkdir()
    user.mkdir()
    monkeypatch.setattr(site, "getsitepackages", lambda: [str(env), str(other), str(env)])
    monkeypatch.setattr(site, "getusersitepackages", lambda: str(user))
    monkeypatch.setattr(sys, "path", [str(env), str(user)])
    monkeypatch.setattr(site, "ENABLE_USER_SITE", True)
    assert run.site_folders() == [str(user), str(env)]  # Python's order; only folders that exist; each once
    monkeypatch.setattr(site, "ENABLE_USER_SITE", False)  # a venv (like the app's .venv) leaves it out
    assert run.site_folders() == [str(env)]
    monkeypatch.setattr(site, "ENABLE_USER_SITE", True)
    monkeypatch.setattr(sys, "path", [str(env)])  # turned on, but not on the path (python -s)
    assert run.site_folders() == [str(env)]

    def missing():
        raise AttributeError("an old virtualenv's site.py has no getsitepackages")

    monkeypatch.setattr(site, "getsitepackages", missing)
    assert run.site_folders() == []
    assert run.pth_files() == {}


def test_ensure_installed_reads_what_the_installs_added_and_nothing_when_nothing_was_installed(
        launcher, site_dir, tmp_path, monkeypatch):
    marks = tmp_path / "marks.txt"
    (site_dir / "already.pth").write_text(counting_line(marks, "O") + "\n", encoding="utf-8")
    # Nothing to install: the .pth that was there already isn't read again (Python read it when it started)
    launcher.state(**_good_state())
    assert run.ensure_installed() is True
    assert launcher.installs() == [] and runs(marks) == ""

    # The Claude part is installed in this start: its .pth (pywin32's, on Windows) is read before the app starts
    inner = hidden_package(site_dir, "round5_win32ish")
    record = run.pip_install

    def pip_that_adds_a_pth(args, quiet=False, timeout=None):
        if args and args[0].startswith("mcp"):
            (site_dir / "round5_pywin32.pth").write_text("hidden\n" + counting_line(marks, "P") + "\n",
                                                         encoding="utf-8")
        return record(args, quiet, timeout)

    monkeypatch.setattr(run, "pip_install", pip_that_adds_a_pth)
    launcher.state(**_good_state(claude_ok=False, claude_tries=0))
    assert not importable("round5_win32ish")
    assert run.ensure_installed() is True
    assert launcher.installs() == ["mcp"]
    assert runs(marks) == "P" and str(inner) in sys.path and importable("round5_win32ish")


# ----------------------------------------------------------------------------- C: the next start checks the part

class Checks:
    """subprocess.run, replaced: what was run, and what the new Python answers."""

    def __init__(self):
        self.ran: list[tuple] = []
        self.answer: object = subprocess.CompletedProcess([], 0, b"", b"")

    def __call__(self, cmd, **kwargs):
        self.ran.append((cmd, kwargs))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


@pytest.fixture
def checks(launcher, monkeypatch):
    fake = Checks()
    monkeypatch.setattr(run.subprocess, "run", fake)
    launcher.state(**_good_state())
    return fake


def leave_note(reason: str = "ModuleNotFoundError: No module named 'pywintypes'") -> None:
    run.CHECK_CLAUDE_FILE.parent.mkdir(parents=True, exist_ok=True)
    run.CHECK_CLAUDE_FILE.write_text(json.dumps({"reason": reason, "time": "2026-12-10T09:00:00Z"}), encoding="utf-8")


PYWINTYPES = (b"Traceback (most recent call last):\n  File \"<string>\", line 1, in <module>\n"
              b"  File \"C:\\Users\\me\\social-toolkit\\.venv\\Lib\\site-packages\\mcp\\os\\win32\\utilities.py\", "
              b"line 18, in <module>\n    import pywintypes\nModuleNotFoundError: No module named 'pywintypes'\r\n")


def test_no_note_no_check(checks, launcher):
    assert run.ensure_installed() is True
    assert checks.ran == [] and launcher.output() == ""


def test_the_part_loads_now_the_note_goes_and_nothing_is_said(checks, launcher):
    leave_note()
    assert run.ensure_installed() is True
    [(cmd, kwargs)] = checks.ran
    # A new Python, as the app's next start would be: the same imports as the app's NexLev code
    assert cmd == [sys.executable, "-c", "import mcp.client.auth, mcp.client.session, mcp.client.streamable_http"]
    assert kwargs["capture_output"] is True and kwargs["timeout"] == 60
    assert not run.CHECK_CLAUDE_FILE.exists()
    assert launcher.output() == ""
    assert launcher.saved()["claude_ok"] is True


@pytest.mark.parametrize("system, quit_claude", [
    ("win32", "quit Claude (right-click its icon near the clock and choose Quit)."),
    ("darwin", "quit Claude (press Cmd+Q in Claude)."),
    ("linux", "quit Claude."),
])
def test_the_part_still_doesnt_load_the_black_window_says_so(checks, launcher, monkeypatch, system, quit_claude):
    leave_note()
    checks.answer = subprocess.CompletedProcess([], 1, b"", PYWINTYPES)
    monkeypatch.setattr(sys, "platform", system)
    assert run.ensure_installed() is True  # the app still starts
    out = launcher.output()
    lines = [line.strip() for line in out.splitlines()]
    at = lines.index("The Claude app connection (NexLev uses it too) is installed but doesn't start:")
    assert lines[at + 1] == "ModuleNotFoundError: No module named 'pywintypes'"  # the last line of the error
    advice = " ".join(lines[at + 2:]).strip()
    assert advice == (f"If you added Social Toolkit to the Claude app, {quit_claude} Then close this window and start "
                      "Social Toolkit again. If this message comes back, send a picture of this window to whoever "
                      "helps you.")
    assert max(map(len, out.splitlines())) <= 110  # wrapped for the black window
    assert not run.CHECK_CLAUDE_FILE.exists()
    saved = launcher.saved()
    assert saved["claude_ok"] is False and saved["claude_tries"] == 1  # tries counted as before: not reset here
    assert "--force-reinstall" not in out


def test_the_next_start_asks_pip_for_the_part_again(checks, launcher):
    leave_note()
    checks.answer = subprocess.CompletedProcess([], 1, b"", PYWINTYPES)
    assert run.ensure_installed() is True
    assert launcher.installs() == []  # this start only checks (the part counted as installed when it started)
    checks.answer = subprocess.CompletedProcess([], 0, b"", b"")
    assert run.ensure_installed() is True
    assert launcher.installs() == ["mcp"]  # the usual optional-part step, as for a part that failed to install
    assert all("--force-reinstall" not in call for call in launcher.calls)
    saved = launcher.saved()
    assert saved["claude_ok"] is True and saved["claude_tries"] == 0
    assert len(checks.ran) == 1  # the note went after the first check


def test_a_check_that_takes_too_long_counts_as_not_starting(checks, launcher):
    leave_note()
    checks.answer = subprocess.TimeoutExpired(["python"], 60)
    assert run.ensure_installed() is True
    assert "  it took more than a minute to load" in launcher.output()
    assert launcher.saved()["claude_ok"] is False and not run.CHECK_CLAUDE_FILE.exists()


def test_a_check_that_couldnt_run_is_tried_at_the_next_start(checks, launcher):
    leave_note()
    checks.answer = OSError("no Python there")
    assert run.ensure_installed() is True
    assert launcher.output() == "" and launcher.saved()["claude_ok"] is True
    assert run.CHECK_CLAUDE_FILE.exists()  # the next start checks again


def test_nothing_about_a_part_that_isnt_installed_at_all(checks, launcher):
    """Not installed: the optional-part step says so in its own words (it tried to install it in this start)."""
    leave_note()
    checks.answer = subprocess.CompletedProcess([], 1, b"", b"ModuleNotFoundError: No module named 'mcp'\n")
    launcher.missing.add("mcp")
    launcher.results["mcp"] = False
    assert run.ensure_installed() is True
    out = launcher.output()
    assert "doesn't start" not in out and "Skipped: the Claude app connection couldn't be installed" in out
    assert not run.CHECK_CLAUDE_FILE.exists()


def test_the_check_never_stops_the_start(checks, launcher, monkeypatch):
    leave_note()

    def broken(state):
        raise RuntimeError("anything at all")

    monkeypatch.setattr(run, "check_claude_part", broken)
    assert run.ensure_installed() is True


def test_an_error_without_output_and_a_long_last_line():
    assert run.last_line(b"") == "" and run.last_line(None) == ""
    assert run.last_line(b"first\n\n  ImportError: DLL load failed while importing win32api  \r\n\r\n") == \
        "ImportError: DLL load failed while importing win32api"
    assert run.last_line("ünïcödé\n") == "ünïcödé"
    long = run.last_line(b"E" * 400)
    assert len(long) == 160 and long.endswith("…")
    assert run.last_line(b"\xff\xfe bad bytes") == "\ufffd\ufffd bad bytes"


def test_the_check_runs_a_real_new_python(launcher, monkeypatch):
    """The plumbing, for real: a new Python with modules that exist, then with one that doesn't."""
    launcher.state(**_good_state())
    leave_note()
    monkeypatch.setattr(run, "CLAUDE_PART_IMPORTS", "import json, email.message")
    assert run.ensure_installed() is True
    assert launcher.output() == "" and not run.CHECK_CLAUDE_FILE.exists()
    leave_note()
    monkeypatch.setattr(run, "CLAUDE_PART_IMPORTS", "import json, round5_no_such_module")
    assert run.ensure_installed() is True
    assert "  ModuleNotFoundError: No module named 'round5_no_such_module'" in launcher.output()


def test_the_check_imports_what_the_app_loads():
    """The same modules as toolkit/nexlev.py's _load_sdk (the ones that fail on Windows without pywin32)."""
    source = (Path(run.__file__).resolve().parent / "toolkit" / "nexlev.py").read_text(encoding="utf-8")
    load = source[source.index("def _load_sdk"):source.index("\ndef ", source.index("def _load_sdk") + 1)]
    for module in run.CLAUDE_PART_IMPORTS.removeprefix("import ").split(", "):
        assert f"from {module} import" in load, module
    assert run.CHECK_CLAUDE_FILE.name == "check-claude-part" and run.CHECK_CLAUDE_FILE.parent == run.DATA


def test_the_note_is_where_the_app_leaves_it():
    from toolkit import nexlev, settings

    assert nexlev.check_part_file() == settings.DATA_DIR / run.CHECK_CLAUDE_FILE.name
    assert run.CHECK_CLAUDE_FILE.name == "check-claude-part"
    # The app's real data folder is the Start file's (each test has a data folder of its own: see conftest.py)
    assert settings.ROOT / "data" == run.DATA
