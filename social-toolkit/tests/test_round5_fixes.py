"""Round 5, after the review: the saved logins (cookies.txt), the Start file and NexLev's Connect.

1. Only the lines yt-dlp and Python's cookie reader can both use are saved: 7 fields split by tabs, a site's name,
   an expiry they read, no control characters. yt-dlp writes any other line, cookie value and all, to the black
   window each time it reads the file, and Python's reader refuses the whole file over one line. A cookie marked for
   its site's subdomains but without the dot before the name is saved with it, the way Python reads it. A file in
   UTF-16 (Notepad's "Unicode") is read. A file an older version saved is read the same way, and the next upload
   writes it back without the lines it left out.
2. A file exported while logged out doesn't replace a saved login, and the page learns which of the app's sites are
   saved without a login.
3. Remove all also removes a copy that a save cut short left next to the file, and so does the app's start.
4. A save or a removal that fails says what to do in plain words; the details go to the app log.
5. The Windows hint for a job names the login card once; Check login says it the card's way.
6. The Start file: a slow check of the Claude part says what the wait is for, and its error line has no colour
   codes in it.
7. NexLev: a Connect that fails because the part didn't start is remembered, so What's set up says it too.

Every cookie here is made up (MadeUp... values), and nothing leaves this computer: the requests are to the app
itself, in this process, and the only new Python started imports a module that doesn't exist."""

from __future__ import annotations

import errno
import os
import subprocess
import sys
import time

import pytest
from yt_dlp.utils import DownloadError

import run
from test_launcher_fixes import _good_state, launcher  # noqa: F401 - the fixture
from test_round5_cookies import FB, H, HEADER, IG, REDDIT, client, export, row, saved_lines, upload  # noqa: F401
from test_round5_launcher import checks, leave_note  # noqa: F401 - the fixture
from test_round5_nexlev_part import loads  # noqa: F401 - the fixture
from test_youtube_login import FakeBrowser
from toolkit import applog, errors, nexlev, server, settings, ytdlp_utils

TIKTOK = ".tiktok.com"
# Lines that look like cookies but that yt-dlp or Python can't use, each with a made-up value of its own
ODD = [
    row(TIKTOK, "sessionid", "MadeUpOdd1") + "\textra",  # 8 fields
    "\t".join([TIKTOK, "TRUE", "/", "TRUE", "-1", "sessionid", "MadeUpOdd2"]),  # an expiry yt-dlp doesn't take
    "\t".join([TIKTOK, "TRUE", "/", "TRUE", "never", "sessionid", "MadeUpOdd3"]),
    "\t".join([TIKTOK, "TRUE", "/", "TRUE", "9" * 400, "sessionid", "MadeUpOdd4"]),  # too big for Python's reader
    row(TIKTOK, "sessionid", "MadeUp\tOdd5"),  # a tab in the value: 8 fields
    row(TIKTOK, "sessionid", "MadeUpOdd6") + "\t",  # a tab at the end: 8 fields too
    "\t".join(["www tiktok com", "FALSE", "/", "TRUE", "0", "sessionid", "MadeUpOdd7"]),  # spaces in the site's name
    row(TIKTOK, "sessionid", "MadeUp\x01Odd8"),  # a control character
]
# A table copied from Chrome's DevTools (Application > Cookies): a header line, then a cookie's name first
TABLE = ["Name\tValue\tDomain\tPath\tExpires / Max-Age\tSize\tHttpOnly\tSecure\tSameSite\tPartition Key\tPriority",
         "sessionid\tMadeUpTable1\t.instagram.com\t/\t2027-12-10T09:00:00.000Z\t48\t✓\t✓\tLax\t\tMedium",
         "csrftoken\tMadeUpTable2\t.instagram.com\t/\t2027-12-10T09:00:00.000Z\t41\t\t✓\tLax\t\tMedium"]
# Exported while logged out: the site's other cookies, but no login
IG_OUT = [row(".instagram.com", "csrftoken", "MadeUpOut1"), row("www.instagram.com", "ig_did", "MadeUpOut2")]
REDDIT_OUT = [row(".reddit.com", "csv", "MadeUpOut3")]
MINE = [f"MadeUpOdd{i}" for i in range(1, 9)] + ["MadeUpTable1", "MadeUpTable2", "MadeUpOut1", "MadeUpOut2",
                                                  "MadeUpOut3", "MadeUpFlag1", "MadeUpFlag2", "MadeUpFlag3"]
NOT_COOKIES = "This doesn't look like a cookies.txt file (Netscape format)."
BUSY = "another program is using the file. Wait a moment and try again."


def send(client, body: bytes, name: str = "cookies.txt"):
    r = upload(client, body, name)  # (the cookies of test_round5_cookies.py never come back either)
    for value in MINE:  # the page never gets anything from the file but the names of its sites
        assert value not in r.text, value
    return r


def flagged(domain: str, subdomains: str, name: str, value: str, expires: str = "2000000000") -> str:
    return "\t".join([domain, subdomains, "/", "TRUE", expires, name, value])


def save_as_an_older_version(lines: list[str]) -> None:
    """data/cookies.txt as an older version saved an upload: all of it, as it came."""
    settings.COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    settings.COOKIES_FILE.write_bytes(export(lines))


# ----------------------------------------------------------------------------- 1. only lines that can be read

def test_lines_yt_dlp_cant_use_are_left_out_and_never_shown(client, capfd):
    capfd.readouterr()
    r = send(client, export([*IG, *ODD]))
    assert r.status_code == 200
    got = r.json()
    assert (got["added"], got["replaced"], got["skipped"]) == (["Instagram"], [], len(ODD))  # TikTok had no cookie
    assert (got["cookies_sites"], got["login"]["ok"]) == (["Instagram"], True)
    assert saved_lines() == [HEADER, *IG, ""]
    # A job reads the login, and Check login: nothing of the file in the black window
    ytdlp_utils.load_login(force=True)
    assert client.post("/api/cookies/check", headers=H).json()["ok"] is True
    out, err = capfd.readouterr()
    assert all(value not in out + err for value in MINE) and "skipping cookie file entry" not in err


@pytest.mark.parametrize("line, why", [
    (row(".instagram.com"), "a cookie"),
    ("#HttpOnly_" + row(".instagram.com"), "a cookie scripts can't read"),
    (flagged(".instagram.com", "TRUE", "sessionid", "v", expires=""), "no expiry: a session cookie"),
    (flagged(".instagram.com", "TRUE", "sessionid", "v", expires="2000000000.5"), "an expiry with a fraction"),
    (flagged(".instagram.com", "TRUE", "sessionid", "", expires="0"), "no value"),
    (flagged("[::1]", "FALSE", "sessionid", "v"), "an address"),
    (flagged("localhost:8765", "FALSE", "sessionid", "v"), "a name with a port"),
])
def test_what_counts_as_a_cookie(line, why):
    assert settings.read_cookies(line) == ([line], 0), why


@pytest.mark.parametrize("line", [
    *ODD, *TABLE,
    flagged("", "FALSE", "sessionid", "v"), flagged("...", "TRUE", "sessionid", "v"),  # no site's name
    flagged("$.instagram.com", "TRUE", "sessionid", "v"), flagged("ïnstagram.com\x00", "FALSE", "sessionid", "v"),
])
def test_what_doesnt(line):
    assert settings.read_cookies(line) == ([], 1)
    # A line with # first is a comment, for yt-dlp too: not counted
    assert settings.read_cookies("#" + line) == ([], 0)


def test_a_table_copied_from_chrome_is_not_a_cookies_file(client):
    r = send(client, "\n".join(TABLE).encode())
    assert (r.status_code, r.json()["detail"]) == (400, NOT_COOKIES)
    assert not settings.COOKIES_FILE.exists()


def test_a_utf16_file_is_read(client):
    """Notepad's "Unicode" and Windows PowerShell 5's ">" save files in UTF-16, with a BOM first."""
    text = "﻿" + "\r\n".join([HEADER, *IG, ""])
    for body in (text.encode("utf-16-le"), text.encode("utf-16-be")):
        r = send(client, body)
        assert r.status_code == 200
        assert (r.json()["cookies_sites"], r.json()["login"]["sites"]["instagram"]) == (["Instagram"], True)
        assert saved_lines() == [HEADER, *IG, ""]
    # Without its BOM it can't be told from a broken file: nothing in it is a cookie then
    r = send(client, text[1:].encode("utf-16-le"))
    assert (r.status_code, r.json()["detail"]) == (400, NOT_COOKIES)


def test_a_cookie_python_would_refuse_is_saved_the_way_python_reads_it(client):
    """Python's reader refuses a whole file when a cookie marked for its site's subdomains has no dot before the
    site's name (or the other way round), or has spaces around the name or the expiry, as some tools write them."""
    spaces = flagged(" .reddit.com ", "TRUE", "reddit_session", "MadeUpFlag3", expires=" 2000000000 ")
    r = send(client, export([flagged("www.instagram.com", "TRUE", "sessionid", "MadeUpFlag1"),
                             flagged(".facebook.com", "FALSE", "c_user", "MadeUpFlag2"), spaces]))
    assert r.status_code == 200
    login = r.json()["login"]
    assert login["ok"] is True
    assert {site for site, yes in login["sites"].items() if yes} == {"instagram", "facebook", "reddit"}
    assert saved_lines() == [HEADER, flagged(".www.instagram.com", "TRUE", "sessionid", "MadeUpFlag1"),
                             flagged(".facebook.com", "TRUE", "c_user", "MadeUpFlag2"),
                             flagged(".reddit.com", "TRUE", "reddit_session", "MadeUpFlag3"), ""]
    # The other sites saved with them still work: one site's file can't stop the others any more
    got = send(client, export(FB)).json()
    assert (got["replaced"], got["login"]["ok"]) == (["Facebook"], True)


@pytest.mark.filterwarnings("ignore:http.cookiejar bug")  # Python's own note about the line it refused
def test_an_upload_yt_dlp_still_refuses_is_not_saved(client, monkeypatch):
    """A last look, with yt-dlp's own reader, before the file is saved."""
    assert ytdlp_utils.cookies_load(IG) is True
    assert ytdlp_utils.cookies_load([flagged("www.instagram.com", "TRUE", "sessionid", "MadeUpFlag1")]) is False
    send(client, export(IG))
    before = settings.COOKIES_FILE.read_bytes()
    monkeypatch.setattr(ytdlp_utils, "cookies_load", lambda rows: False)
    r = send(client, export(FB))
    assert (r.status_code, r.json()["detail"]) == (
        400, "This file has a line Social Toolkit can't read. Export the file again and upload it.")
    assert settings.COOKIES_FILE.read_bytes() == before


def test_a_file_an_older_version_saved_is_read_without_its_odd_lines(client, capfd):
    reddit = flagged("www.reddit.com", "TRUE", "reddit_session", "MadeUpFlag3")  # Python would refuse the file
    save_as_an_older_version([*IG, ODD[0], reddit])
    capfd.readouterr()
    report = ytdlp_utils.check_login()
    assert report["ok"] is True and report["sites"]["instagram"] and report["sites"]["reddit"]
    assert settings.public_view()["cookies_sites"] == ["Instagram", "Reddit"]
    out, err = capfd.readouterr()
    assert all(value not in out + err for value in MINE)
    # The next upload writes it back as the app reads it
    got = send(client, export(FB)).json()
    assert got["added"] == ["Facebook"]
    assert saved_lines() == [HEADER, *IG, flagged(".www.reddit.com", "TRUE", "reddit_session", "MadeUpFlag3"), *FB, ""]


def test_a_saved_file_with_no_line_the_app_can_use(client, capfd):
    save_as_an_older_version(TABLE)
    view = settings.public_view()
    assert (view["cookies_file"], view["cookies_sites"], view["cookies_unreadable"]) == (True, [], True)
    capfd.readouterr()
    report = ytdlp_utils.check_login()
    assert (report["ok"], report["summary"]) == (False, "Your cookies.txt file couldn't be read.")
    assert report["error"] == ("Your cookies.txt file couldn't be read (none of its lines are in the cookies.txt "
                               "format).")
    assert report["problem"] == "Upload a fresh cookies.txt file in Settings, or remove it."
    out, err = capfd.readouterr()
    assert all(value not in out + err for value in MINE)
    # A new upload takes its place
    got = send(client, export(IG)).json()
    assert (got["added"], got["cookies_unreadable"], got["login"]["ok"]) == (["Instagram"], False, True)
    assert saved_lines() == [HEADER, *IG, ""]


# ----------------------------------------------------------------------------- 2. files without a login

def test_a_file_without_a_login_doesnt_replace_a_saved_login(client):
    send(client, export(IG))
    got = send(client, export(IG_OUT)).json()
    assert (got["added"], got["replaced"], got["kept"], got["no_login"]) == ([], [], ["Instagram"], [])
    assert saved_lines() == [HEADER, *IG, ""]
    assert (got["login"]["sites"]["instagram"], got["cookies_logged_out"]) == (True, [])
    # With a site that wasn't saved, or was saved without a login too: saved, and the page learns it isn't logged in
    got = send(client, export([*REDDIT_OUT, *IG_OUT])).json()
    assert (got["added"], got["kept"], got["no_login"], got["cookies_logged_out"]) == (
        ["Reddit"], ["Instagram"], ["Reddit"], ["Reddit"])
    got = send(client, export(REDDIT_OUT)).json()
    assert (got["replaced"], got["kept"], got["no_login"]) == (["Reddit"], [], ["Reddit"])
    # Logged in this time
    got = send(client, export(REDDIT)).json()
    assert (got["replaced"], got["no_login"], got["cookies_logged_out"]) == (["Reddit"], [], [])
    assert saved_lines() == [HEADER, *IG, *REDDIT, ""]


def test_only_the_apps_own_sites_can_be_not_logged_in():
    done = settings.add_cookies([row(".patreon.com", "session_id", "MadeUpOut1"), *REDDIT_OUT])
    assert (done["added"], done["no_login"]) == (["Reddit", "patreon.com"], ["Reddit"])
    assert settings.public_view()["cookies_logged_out"] == ["Reddit"]


# ----------------------------------------------------------------------------- 3. copies left behind

def test_remove_all_and_the_apps_start_remove_a_copy_a_save_cut_short_left(client):
    send(client, export(IG))
    folder = settings.COOKIES_FILE.parent
    copy, other = folder / ".cookies-abc123.tmp", folder / "keep-me.txt"
    copy.write_text("\n".join([HEADER, *IG, ""]), encoding="utf-8")
    other.write_text("not the logins", encoding="utf-8")
    assert client.delete("/api/cookies", headers=H).status_code == 200
    assert not settings.COOKIES_FILE.exists() and not copy.exists() and other.exists()
    copy.write_text("\n".join([HEADER, *IG, ""]), encoding="utf-8")  # the app closed during a save
    server._clean_temp()  # the app's next start
    assert not copy.exists() and other.exists()


# ----------------------------------------------------------------------------- 4. plain words

def test_a_save_or_removal_that_fails_says_what_to_do(client, monkeypatch):
    send(client, export(IG))
    applog.note("A line of our own, so the log exists")

    def busy(*args, **kwargs):
        raise PermissionError(errno.EACCES, "Access is denied", str(settings.COOKIES_FILE))

    monkeypatch.setattr(os, "replace", busy)
    r = send(client, export(FB))
    assert (r.status_code, r.json()["detail"]) == (500, f"Couldn't save your logins: {BUSY}")
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, "Input/output error")))
    r = send(client, export(FB))
    assert (r.status_code, r.json()["detail"]) == (500, "Couldn't save your logins. Try again in a moment.")
    monkeypatch.setattr(type(settings.COOKIES_FILE), "unlink", busy)
    r = client.delete("/api/cookies", headers=H)
    assert (r.status_code, r.json()["detail"]) == (500, f"Couldn't remove your saved logins: {BUSY}")
    # The details are in the app log (it stays on this computer); the file's cookies are not
    log = applog.log_path().read_text(encoding="utf-8")
    assert "Couldn't save your logins" in log and "Couldn't remove your saved logins" in log
    assert "Access is denied" in log and "Input/output error" in log
    assert all(value not in log for value in ("MadeUpSession123", "MadeUpUser100"))


# ----------------------------------------------------------------------------- 5. the Windows hint

def test_the_windows_hint_names_the_card_once():
    hint = errors.WINDOWS_BROWSER_HINT
    assert hint.count("Settings") == 1 and hint.count("Use my browser login") == 1
    assert hint.count("Firefox") == 1


def test_check_login_says_it_the_cards_way_and_a_job_names_the_card(monkeypatch):
    if sys.platform.startswith("win"):
        pytest.skip("Chrome can't be chosen on Windows")
    FakeBrowser(monkeypatch, fail=DownloadError("Failed to decrypt with DPAPI. See  "
                                                "https://github.com/yt-dlp/yt-dlp/issues/10927  for more info"))
    settings.save({"cookies_browser": "chrome"})
    report = ytdlp_utils.check_login()
    assert report["problem"] == ("Save your Chrome login to a file with the steps below, or pick Firefox in the menu "
                                 "above.")
    with pytest.raises(ytdlp_utils.LoginReadError) as caught:
        ytdlp_utils.load_login(force=True)
    assert caught.value.hint == errors.WINDOWS_BROWSER_HINT


def test_the_sites_are_named_in_one_order():
    """The saved logins line and Check login's line list the app's sites the same way."""
    report = {"configured": True, "source": "file", "sites": {site: False for site in ytdlp_utils.LOGIN_COOKIES}}
    assert ytdlp_utils.login_summary(report) == ("Your cookies.txt file: not logged in to any of YouTube, Instagram, "
                                                 "TikTok, Facebook, X, Reddit.")
    sites = ["reddit.com", "x.com", "facebook.com", "tiktok.com", "instagram.com", "youtube.com"]
    assert settings.site_names(sites) == ["YouTube", "Instagram", "TikTok", "Facebook", "X", "Reddit"]


# ----------------------------------------------------------------------------- 6. the Start file

def test_a_slow_check_says_what_the_black_window_waits_for(checks, launcher, monkeypatch):
    leave_note()
    monkeypatch.setattr(run, "CHECK_QUIET_SECONDS", 0.05)

    def slow(cmd, **kwargs):
        time.sleep(0.6)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(run.subprocess, "run", slow)
    assert run.ensure_installed() is True
    assert launcher.output() == "  Checking the Claude app connection (this can take a minute)...\n"


def test_a_quick_check_says_nothing(checks, launcher, monkeypatch):
    leave_note()
    monkeypatch.setattr(run, "CHECK_QUIET_SECONDS", 0.3)
    assert run.ensure_installed() is True
    time.sleep(0.5)  # longer than the wait: it was called off
    assert launcher.output() == "" and len(checks.ran) == 1


def test_the_error_line_has_no_colour_codes(checks, launcher):
    leave_note()
    checks.answer = subprocess.CompletedProcess([], 1, b"", b"Traceback (most recent call last):\n  ...\n"
                                                b"\x1b[1;35mModuleNotFoundError\x1b[0m: \x1b[35mNo module named "
                                                b"'pywintypes'\x1b[0m\n")
    assert run.ensure_installed() is True
    [(cmd, kwargs)] = checks.ran
    assert kwargs["env"]["PYTHON_COLORS"] == "0"  # asked for none: it beats FORCE_COLOR and PYTHON_COLORS=1
    out = launcher.output()
    assert "  ModuleNotFoundError: No module named 'pywintypes'\n" in out and "\x1b" not in out


def test_a_real_new_python_asked_for_colours_answers_without_them(launcher, monkeypatch):
    launcher.state(**_good_state())
    leave_note()
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setenv("PYTHON_COLORS", "1")
    monkeypatch.setattr(run, "CLAUDE_PART_IMPORTS", "import json, round5_no_such_module")
    assert run.ensure_installed() is True
    out = launcher.output()
    assert "  ModuleNotFoundError: No module named 'round5_no_such_module'\n" in out and "\x1b" not in out


# ----------------------------------------------------------------------------- 7. NexLev's Connect

def test_a_connect_that_fails_because_the_part_didnt_start_is_remembered(loads, monkeypatch):
    monkeypatch.setattr(nexlev, "_last_error", None)  # (put back after the test)
    monkeypatch.setattr(sys, "platform", "win32")
    loads.append(ModuleNotFoundError("No module named 'pywintypes'"))
    with pytest.raises(nexlev.NotStarted) as caught:
        nexlev.start_sign_in("http://127.0.0.1:8765/nexlev/done")
    # What's set up shows the card's words (it reads them from here), as for a sign-in that failed
    assert nexlev.status()["error"] == f"{caught.value.message} {caught.value.hint}"
    assert nexlev.status()["error"].startswith("The part of Social Toolkit that connects to NexLev is installed but "
                                               "didn't start (ModuleNotFoundError: No module named 'pywintypes').")
