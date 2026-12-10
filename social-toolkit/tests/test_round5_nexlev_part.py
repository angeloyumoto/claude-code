"""Round 5, B: when the part that connects to NexLev can't be loaded, the app says why.

On Windows the first start after the Claude part was installed couldn't load it (pywin32's modules are found only
through pywin32.pth, which Python reads when it starts), and the app said the part "isn't installed yet" although it
was. Now it tells the two cases apart: not installed (as before), or installed but it didn't start, with the reason,
a note in the app log (with the traceback) and data/check-claude-part for the Start file (see
test_round5_launcher.py). The answers of POST /api/nexlev/channel and /api/nexlev/connect are in
test_nexlev_channel.py.

Nothing here reaches NexLev or any other server: the loading itself is replaced."""

from __future__ import annotations

import datetime as dt
import json
import sys

import pytest

from toolkit import applog, nexlev, settings

PYWINTYPES = "ModuleNotFoundError: No module named 'pywintypes'"


@pytest.fixture
def loads(monkeypatch):
    """nexlev._sdk() with its loading replaced: `answers` is what each load does in turn (an exception or a dict)."""
    answers: list = []

    def load():
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(nexlev, "_SDK", None)
    monkeypatch.setattr(nexlev, "_load_sdk", load)
    monkeypatch.setattr(nexlev, "_mcp_found", lambda: True)
    return answers


def failure(answers: list, exc: BaseException) -> nexlev.NexLevError:
    answers.append(exc)
    with pytest.raises(nexlev.NexLevError) as caught:
        nexlev._sdk()
    return caught.value


def log() -> str:
    path = applog.log_path()
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_installed_but_it_didnt_start(loads, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    err = failure(loads, ModuleNotFoundError("No module named 'pywintypes'"))
    assert isinstance(err, nexlev.NotStarted)
    assert err.message == ("The part of Social Toolkit that connects to NexLev is installed but didn't start "
                           f"({PYWINTYPES}).")
    assert err.hint == ("Close Social Toolkit (the black window). If you added Social Toolkit to the Claude app, quit "
                        "Claude too (right-click its icon near the clock and choose Quit). Then open Social Toolkit "
                        "again with Start-Windows. If this message comes back, send a picture of it to whoever helps "
                        "you.")
    # The Start file checks the part at its next start
    note = json.loads(nexlev.check_part_file().read_text(encoding="utf-8"))
    assert note["reason"] == PYWINTYPES
    when = dt.datetime.fromisoformat(note["time"].replace("Z", "+00:00"))
    assert abs((dt.datetime.now(dt.timezone.utc) - when).total_seconds()) < 60
    assert nexlev.check_part_file() == settings.DATA_DIR / "check-claude-part"
    # The app log has the whole story (it stays on this computer); the page has the reason
    text = log()
    assert "The part that connects to NexLev couldn't be loaded" in text and "Traceback" in text
    assert PYWINTYPES in text


@pytest.mark.parametrize("system, hint", [
    ("darwin", "Close Social Toolkit (the black window), then open it again with Start-Mac. If this message comes "
               "back, send a picture of it to whoever helps you."),
    ("linux", "Close Social Toolkit (the black window), then open it again with start.sh. If this message comes back, "
              "send a picture of it to whoever helps you."),
])
def test_on_a_mac_or_linux_there_is_no_icon_near_the_clock(loads, monkeypatch, system, hint):
    monkeypatch.setattr(sys, "platform", system)
    err = failure(loads, ImportError("cannot import name 'x' from 'mcp.client.auth'"))
    assert err.hint == hint == nexlev.not_started_hint()
    assert "clock" not in err.hint and "Start-Windows" not in err.hint


def test_not_installed_says_what_it_said_before(loads, monkeypatch):
    monkeypatch.setattr(nexlev, "_mcp_found", lambda: False)
    err = failure(loads, ModuleNotFoundError("No module named 'mcp'"))
    assert type(err) is nexlev.NexLevError
    assert (err.message, err.hint) == (nexlev.NOT_INSTALLED, nexlev.not_installed_hint())
    assert not nexlev.check_part_file().exists()  # the Start file installs it anyway: nothing to check
    assert "No module named 'mcp'" in log()  # logged too


def test_the_mcp_test_is_the_one_the_card_uses(monkeypatch):
    from toolkit import claude_setup

    assert nexlev._mcp_found() is claude_setup.mcp_installed()

    def odd(name):
        raise ValueError("mcp.__spec__ is None")

    monkeypatch.setattr(nexlev.importlib.util, "find_spec", odd)
    assert nexlev._mcp_found() is False


def test_each_failed_load_is_logged_once_and_a_later_load_can_work(loads):
    failure(loads, ModuleNotFoundError("No module named 'pywintypes'"))
    failure(loads, ImportError("DLL load failed while importing win32api: The specified module could not be found."))
    text = log()
    assert text.count("The part that connects to NexLev couldn't be loaded") == 2
    assert json.loads(nexlev.check_part_file().read_text(encoding="utf-8"))["reason"] == (
        "ImportError: DLL load failed while importing win32api: The specified module could not be found.")
    sdk = {"made": "up"}
    loads.append(sdk)
    assert nexlev._sdk() is sdk and nexlev._sdk() is sdk  # loaded once, then kept
    assert log().count("couldn't be loaded") == 2


def test_the_reason_is_one_short_clean_line():
    assert nexlev._one_line(ModuleNotFoundError("No module named 'pywintypes'")) == PYWINTYPES
    assert nexlev._one_line(RuntimeError()) == "RuntimeError"
    assert nexlev._one_line(OSError("first line\n  second line\r\n\tthird")) == "OSError: first line second line third"
    long = nexlev._one_line(ImportError("x" * 400))
    assert len(long) == nexlev.REASON_CHARS == 160 and long.endswith("…") and long.startswith("ImportError: xxx")
    # It can't hold a key, but it goes through the same cleaning as the app's other error text
    made_up = "sk-ant-api03-MadeUpKey0123456789MadeUpKey0123456789"
    assert nexlev._one_line(ValueError(f"bad value {made_up}")) == "ValueError: bad value [hidden]"


def test_a_note_that_cant_be_written_changes_nothing(loads, monkeypatch, tmp_path):
    blocked = tmp_path / "a-file"
    blocked.write_text("not a folder", encoding="utf-8")
    monkeypatch.setattr(settings, "DATA_DIR", blocked)  # data/ can't be made: the note can't be left
    err = failure(loads, ModuleNotFoundError("No module named 'pywintypes'"))
    assert isinstance(err, nexlev.NotStarted) and PYWINTYPES in err.message


def test_the_card_still_shows_its_own_note_only_when_the_part_isnt_installed():
    """The NexLev card's "isn't installed yet" note follows /api/status's mcp (find_spec), as before."""
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")
    assert "STATUS.mcp === false" in js
