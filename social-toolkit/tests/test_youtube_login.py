"""The user's login (when it is sent and how it is read), caption fetching, and the plain-language errors.

Everything runs offline: yt-dlp's own error texts are rebuilt from its code, sites are stand-ins or a tiny web
server on this computer, and browsers' cookie stores are replaced by fakes.
"""

from __future__ import annotations

import errno
import http.server
import io
import json
import sys
import threading
import time
import types
from contextlib import contextmanager
from pathlib import Path

import pytest
import yt_dlp
from yt_dlp.cookies import YoutubeDLCookieJar
from yt_dlp.utils import DownloadError, bug_reports_message

from toolkit import downloader, errors, instagram, jobs, settings, transcripts, ytdlp_utils
from toolkit.errors import ToolkitError
from toolkit.jobs import JobCancelled

YT = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
IG = "https://www.instagram.com/p/ABCdef123/"
TT = "https://www.tiktok.com/@someone/video/7300000000000000000"
FB = "https://www.facebook.com/reel/1234567890"
REPORT = bug_reports_message()  # "; please report this issue on ... yt-dlp -U"
BROWSER_UNREADABLE = "Your browser login couldn't be read, so the link was opened without it."
WITHOUT_BROWSER = "This worked without your browser login."


def yt_login_hint() -> str:
    from yt_dlp.extractor.youtube import YoutubeIE

    return YoutubeIE()._youtube_login_hint


def login_text(reason: str) -> str:
    """A YouTube login request worded exactly as yt-dlp words it."""
    return f"ERROR: [youtube] dQw4w9WgXcQ: {reason}. {yt_login_hint()}"


COOKIES_TXT = "\n".join([
    "# Netscape HTTP Cookie File",
    ".youtube.com\tTRUE\t/\tTRUE\t2000000000\tLOGIN_INFO\tabc",
    ".youtube.com\tTRUE\t/\tTRUE\t2000000000\tSAPISID\tdef",
    ".instagram.com\tTRUE\t/\tTRUE\t2000000000\tsessionid\tghi",
    ".instagram.com\tTRUE\t/\tTRUE\t2000000000\tcsrftoken\ttok",
    ".tiktok.com\tTRUE\t/\tTRUE\t2000000000\tttwid\tnot-a-login",
    "127.0.0.1\tFALSE\t/\tFALSE\t2000000000\tlocal\tyes",
    "",
])


@pytest.fixture(autouse=True)
def fresh_login_state(monkeypatch):
    """Each test reads the login afresh and starts without YouTube's remembered bot check."""
    ytdlp_utils.forget_login()
    monkeypatch.setattr(ytdlp_utils, "_youtube_login_until", 0.0)
    yield
    ytdlp_utils.forget_login()


def write_cookies(text: str = COOKIES_TXT) -> None:
    settings.ensure_dirs()
    settings.COOKIES_FILE.write_text(text, encoding="utf-8")


# ============================================================================= errors in plain words

def test_youtube_login_advice_is_removed_and_bot_check_gets_the_login_hint(monkeypatch):
    monkeypatch.setattr(ytdlp_utils, "js_runtime_available", lambda: True)
    message, hint = errors.friendly(DownloadError(login_text("Sign in to confirm you’re not a bot")))
    assert message == "Sign in to confirm you’re not a bot."
    assert hint == errors.BOT_CHECK_HINT


def test_bot_check_without_the_youtube_helper_says_to_reinstall_it(monkeypatch):
    monkeypatch.setattr(ytdlp_utils, "js_runtime_available", lambda: False)
    assert errors.friendly(DownloadError(login_text("Sign in to confirm you're not a bot")))[1] == \
        errors.JS_RUNTIME_HINT
    # an age check really needs a login, helper or not
    hint = errors.friendly(DownloadError(login_text("Sign in to confirm your age")))[1]
    assert hint.startswith("This video is age-restricted") and errors.COOKIE_HINT in hint


def test_facebook_no_video_found_is_cleaned_and_explained():
    from yt_dlp.extractor.facebook import FacebookIE

    raw = ("ERROR: [facebook] 1234: No video found. Check if this post is accessible in your browser without "
           f"being logged-in. If it is not, then u{FacebookIE()._login_hint()[1:]}. Otherwise, if the post is "
           f"accessible in browser without being logged-in{bug_reports_message(before=',')}")
    message, hint = errors.friendly(DownloadError(raw))
    assert message == "No video found."
    assert hint.startswith("Facebook didn't hand over the video")


def test_instagram_empty_media_response_is_cleaned_and_explained():
    from yt_dlp.extractor.instagram import InstagramIE

    raw = ("ERROR: [Instagram] ABC: Instagram sent an empty media response. Check if this post is accessible in "
           f"your browser without being logged-in. If it is not, then u{InstagramIE()._login_hint()[1:]}. "
           f"Otherwise, if the post is accessible in browser without being logged-in"
           f"{bug_reports_message(before=',')}")
    message, hint = errors.friendly(DownloadError(raw))
    assert message == "Instagram sent an empty media response."
    assert hint.startswith("Instagram didn't send this post")
    assert "github" not in message and "--cookies" not in message


@pytest.mark.parametrize("raw, start", [
    ("ERROR: [TikTok] 73: Video not available, status code 10231", "This video is blocked in your country"),
    ("ERROR: [TikTok] 73: Your IP address is blocked from accessing this post", "TikTok is blocking your network"),
    ("ERROR: [Instagram] AB: There is no video in this post", "This Instagram post is a photo"),
    (f"ERROR: [instagram:user] someone: Unable to extract data{REPORT}", "Whole Instagram profiles"),
    ("ERROR: [youtube] x: Video unavailable. YouTube is requiring a captcha challenge before playback",
     "YouTube wants a robot check"),
    ("ERROR: [youtube] x: This video is unavailable", "The video or page is unavailable"),
])
def test_site_specific_hints(raw, start):
    assert errors.friendly(DownloadError(raw))[1].startswith(start)


def test_tiktok_private_post_keeps_the_sites_words_without_command_line_flags():
    from yt_dlp.extractor.tiktok import TikTokIE

    raw = ("ERROR: [TikTok] 73: You do not have permission to view this post. Log into an account that has "
           f"access. {TikTokIE()._login_hint()}")
    message, hint = errors.friendly(DownloadError(raw))
    assert message == "You do not have permission to view this post. Log into an account that has access."
    assert "logged in" in hint


def test_youtube_rate_limit_is_explained_without_the_command_line_advice():
    raw = ("ERROR: [youtube] x: This content isn't available, try again later. The current session has been "
           "rate-limited by YouTube for up to an hour. It is recommended to use `-t sleep` to add a delay between "
           "video requests to avoid exceeding the rate limit. For more information, refer to  "
           "https://github.com/yt-dlp/yt-dlp/wiki/Extractors#this-content-isnt-available-try-again-later")
    message, hint = errors.friendly(DownloadError(raw))
    assert "-t sleep" not in message and "recommended" not in message and message.endswith("up to an hour.")
    assert hint.startswith("YouTube is limiting this computer") and "about an hour" in hint


@pytest.mark.parametrize("raw", [
    "ERROR: Failed to decrypt with DPAPI. See  https://github.com/yt-dlp/yt-dlp/issues/10927  for more info",
    "ERROR: Could not copy Chrome cookie database. See  https://github.com/yt-dlp/yt-dlp/issues/7271  for more info",
])
def test_windows_chrome_lock_says_use_firefox_not_close_the_browser(raw):
    hint = errors.friendly(DownloadError(raw))[1]
    assert hint == errors.WINDOWS_BROWSER_HINT
    assert "Firefox" in hint and "Close that browser" not in hint


def test_cookie_read_failures_get_the_login_hint():
    for raw in ("failed to load cookies", 'could not find firefox cookies database in "/home/x/.mozilla"'):
        assert errors.friendly(yt_dlp.cookies.CookieLoadError(raw))[1] == errors.COOKIE_READ_HINT
    assert not any("Close that browser" in h for _, h, *_ in errors._HINTS)


@pytest.mark.parametrize("raw, hint", [
    ("ERROR: [Errno 1] Operation not permitted: '/Users/me/Library/Containers/com.apple.Safari/Data/Library/"
     "Cookies/Cookies.binarycookies'", errors.SAFARI_HINT),
    ("ERROR: could not find safari cookies database", errors.SAFARI_HINT),
    ("ERROR: [Errno 1] Operation not permitted: '/Users/me/Downloads/Social Toolkit/a.mp4'", errors.MAC_FOLDER_HINT),
])
def test_mac_privacy_blocks_are_explained(raw, hint):
    assert errors.friendly(DownloadError(raw))[1] == hint


def test_safari_off_a_mac_is_explained():
    assert "only be used on a Mac" in errors.friendly(ValueError("unsupported platform: linux"))[1]


def test_site_changes_say_so_but_login_errors_keep_their_own_hint():
    message, hint = errors.friendly(DownloadError(f"ERROR: [TikTok] 7: Unable to extract universal data for "
                                                  f"rehydration{REPORT}"))
    assert message == "Unable to extract universal data for rehydration" and hint == errors.SITE_CHANGED_HINT
    capital = "ERROR: [x] 1: Unable to extract shared data" + bug_reports_message(before=".")
    message, hint = errors.friendly(DownloadError(capital))
    assert message == "Unable to extract shared data" and hint == errors.SITE_CHANGED_HINT
    # A login problem that also carries the "please report" text still asks for the login.
    assert "logged in" in errors.friendly(DownloadError(f"Login required to view this{REPORT}"))[1]
    assert errors.friendly(DownloadError("Something new went wrong"))[1] is None


# ============================================================================= when the login is sent

def test_cookie_order_without_and_with_a_login():
    assert ytdlp_utils.cookie_order(YT) == [False]
    settings.save({"cookies_browser": "firefox"})
    assert ytdlp_utils.cookie_order(YT) == [False, True]  # YouTube: only when it asks
    assert ytdlp_utils.cookie_order("https://youtu.be/dQw4w9WgXcQ") == [False, True]
    assert ytdlp_utils.cookie_order(IG) == [True, False]
    assert ytdlp_utils.cookie_order(TT) == [True, False]


class FakeYDL:
    def __init__(self, behave, with_login):
        self.behave, self.with_login = behave, with_login
        self.params = {"logger": ytdlp_utils._QuietLogger()}
        if with_login:  # what make_ydl gives yt-dlp with the login
            self.params["cookiefile"] = io.StringIO(COOKIES_TXT)
        self.closed = False

    def extract_info(self, url, download=False):
        return self.behave(self, url, self.with_login)

    @staticmethod
    def sanitize_info(info):
        return info


@pytest.fixture
def fake_ydl(monkeypatch):
    """make_ydl replaced: `behave(ydl, url, with_login)` returns info or raises. Records each try."""
    tries: list[bool] = []
    state = {"behave": None, "unreadable": False}

    @contextmanager
    def fake_make_ydl(extra=None, cookies=True):
        if cookies and state["unreadable"]:
            raise ytdlp_utils.LoginReadError("Your browser login couldn't be read (could not find chrome cookies "
                                             "database).", errors.COOKIE_READ_HINT)
        tries.append(cookies)
        ydl = FakeYDL(state["behave"], cookies)
        try:
            yield ydl
        finally:
            ydl.closed = True

    monkeypatch.setattr(ytdlp_utils, "make_ydl", fake_make_ydl)

    def setup(behave, unreadable=False):
        state.update(behave=behave, unreadable=unreadable)
        return tries
    return setup


def fails_unless_logged_in(message):
    def behave(ydl, url, with_login):
        if not with_login:
            raise DownloadError(message)
        return {"id": "x", "title": "ok"}
    return behave


def test_public_youtube_video_never_gets_the_login(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(lambda ydl, url, with_login: {"id": "x"})
    assert ytdlp_utils.extract(YT) == {"id": "x"}
    assert tries == [False]


def test_youtube_age_check_retries_with_the_login(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(fails_unless_logged_in(login_text("Sign in to confirm your age")))
    notes: list[str] = []
    with ytdlp_utils.open_link(YT, notes=notes) as (ydl, info):
        assert ydl.with_login and info["title"] == "ok" and not ydl.closed
    assert ydl.closed and tries == [False, True] and notes == []
    assert ytdlp_utils.cookie_order(YT) == [False, True]  # one age-restricted video changes nothing else


def test_youtube_bot_check_retries_with_the_login_and_remembers_for_an_hour(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(fails_unless_logged_in(login_text("Sign in to confirm you're not a bot")))
    ytdlp_utils.extract(YT)
    assert tries == [False, True]
    assert ytdlp_utils._youtube_login_until > time.time() + 3500
    assert ytdlp_utils.cookie_order(YT) == [True, False]


def test_youtube_members_only_and_private_retry_with_the_login(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    for reason in ("Join this channel to get access to members-only content like this video",
                   "Private video. Sign in if you've been granted access to this video"):
        tries = fake_ydl(fails_unless_logged_in(login_text(reason)))
        tries.clear()
        ytdlp_utils.extract(YT)
        assert tries == [False, True]


def test_youtube_without_a_login_set_is_not_retried(fake_ydl):
    tries = fake_ydl(fails_unless_logged_in(login_text("Sign in to confirm your age")))
    with pytest.raises(ToolkitError) as caught:
        ytdlp_utils.extract(YT)
    assert tries == [False] and caught.value.hint.startswith("This video is age-restricted")


def test_youtube_unavailable_video_is_not_retried(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(fails_unless_logged_in("ERROR: [youtube] x: Video unavailable"))
    with pytest.raises(ToolkitError, match="Video unavailable"):
        ytdlp_utils.extract(YT)
    assert tries == [False]


def test_youtube_login_retry_with_an_unreadable_login_shows_the_login_problem(fake_ydl):
    settings.save({"cookies_browser": "chrome"})
    tries = fake_ydl(fails_unless_logged_in(login_text("Sign in to confirm your age")), unreadable=True)
    with pytest.raises(ytdlp_utils.LoginReadError) as caught:
        ytdlp_utils.extract(YT)
    assert tries == [False] and caught.value.hint == errors.COOKIE_READ_HINT


def test_unreadable_login_opens_the_link_without_it_and_says_so(fake_ydl):
    settings.save({"cookies_browser": "chrome"})
    tries = fake_ydl(lambda ydl, url, with_login: {"id": "p"}, unreadable=True)
    notes: list[str] = []
    assert ytdlp_utils.extract(IG, notes=notes) == {"id": "p"}
    assert tries == [False] and notes == [BROWSER_UNREADABLE]


def test_any_unreadable_login_is_retried_without_it(monkeypatch):
    settings.save({"cookies_browser": "firefox"})
    tries = []

    @contextmanager
    def fake_make_ydl(extra=None, cookies=True):
        tries.append(cookies)
        if cookies:
            raise ytdlp_utils.LoginReadError("Your browser login couldn't be read (database is locked).")
        yield FakeYDL(lambda ydl, url, with_login: {"id": "r"}, cookies)

    monkeypatch.setattr(ytdlp_utils, "make_ydl", fake_make_ydl)
    notes: list[str] = []
    assert ytdlp_utils.extract("https://www.reddit.com/r/videos/comments/abc/x/", notes=notes) == {"id": "r"}
    assert tries == [True, False] and notes == [BROWSER_UNREADABLE]


def test_unreadable_login_on_a_post_that_needs_one_shows_the_login_problem(fake_ydl):
    settings.save({"cookies_browser": "chrome"})
    fake_ydl(fails_unless_logged_in("ERROR: [Instagram] p: Requested content is not available, rate-limit "
                                     "reached or login required. Use --cookies-from-browser or --cookies"),
             unreadable=True)
    with pytest.raises(ToolkitError) as caught:
        ytdlp_utils.extract(IG)
    assert "couldn't be read" in str(caught.value) and caught.value.hint == errors.COOKIE_READ_HINT


def test_yt_dlp_cookie_load_error_retries_without_the_login(fake_ydl):
    settings.save({"cookies_browser": "firefox"})

    def behave(ydl, url, with_login):
        if with_login:
            ydl.params["logger"].errors.append("ERROR: could not find firefox cookies database in /x")
            raise yt_dlp.cookies.CookieLoadError("failed to load cookies")
        return {"id": "p"}
    tries = fake_ydl(behave)
    notes: list[str] = []
    ytdlp_utils.extract(IG, notes=notes)
    assert tries == [True, False] and notes == [BROWSER_UNREADABLE]


def test_cookie_load_error_shows_the_logged_cause():
    logger = ytdlp_utils._QuietLogger()
    logger.errors.append("ERROR: [Errno 1] Operation not permitted: '/Users/me/Library/Containers/"
                         "com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies'")
    error = ytdlp_utils._as_toolkit_error(yt_dlp.cookies.CookieLoadError("failed to load cookies"), logger)
    assert "Operation not permitted" in str(error) and error.hint == errors.SAFARI_HINT


@pytest.mark.parametrize("url, message", [
    (TT, "ERROR: [TikTok] 73: HTTP Error 403: Forbidden"),
    (FB, "ERROR: [facebook] 12: No video found"),
])
def test_tiktok_and_facebook_retry_without_the_login(fake_ydl, url, message):
    settings.save({"cookies_browser": "firefox"})

    def behave(ydl, url, with_login):
        if with_login:
            raise DownloadError(message)
        return {"id": "v"}
    tries = fake_ydl(behave)
    notes: list[str] = []
    ytdlp_utils.extract(url, notes=notes)
    assert tries == [True, False] and notes == [WITHOUT_BROWSER]


def test_tiktok_private_post_is_not_retried_without_the_login(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(lambda ydl, url, with_login: (_ for _ in ()).throw(DownloadError(
        "ERROR: [TikTok] 73: You do not have permission to view this post. Log into an account that has access")))
    with pytest.raises(ToolkitError):
        ytdlp_utils.extract(TT)
    assert tries == [True]


def test_failed_retry_without_the_login_shows_the_first_error(fake_ydl):
    settings.save({"cookies_browser": "firefox"})

    def behave(ydl, url, with_login):
        raise DownloadError("ERROR: [facebook] 12: No video found" if with_login else
                            "ERROR: [facebook] 12: No video found. Check if this post is accessible in your "
                            "browser without being logged-in.")
    tries = fake_ydl(behave)
    with pytest.raises(ToolkitError) as caught:
        ytdlp_utils.extract(FB)
    assert tries == [True, False] and str(caught.value) == "No video found"


def test_instagram_failures_are_not_retried_without_the_login(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(lambda ydl, url, with_login: (_ for _ in ()).throw(
        DownloadError("ERROR: [Instagram] p: HTTP Error 403: Forbidden")))
    with pytest.raises(ToolkitError):
        ytdlp_utils.extract(IG)
    assert tries == [True]


def test_cancelling_is_never_retried(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(lambda ydl, url, with_login: (_ for _ in ()).throw(JobCancelled()))
    with pytest.raises(JobCancelled):
        ytdlp_utils.extract(TT)
    assert tries == [True]


def test_skipped_playlist_errors_count_as_a_failure_and_are_retried(fake_ydl):
    """With whole playlists allowed, yt-dlp logs a login request instead of raising it."""
    settings.save({"cookies_browser": "firefox"})

    def behave(ydl, url, with_login):
        if not with_login:
            ydl.params["logger"].errors.append(login_text("Sign in to confirm you're not a bot"))
            return None
        return {"id": "x"}
    tries = fake_ydl(behave)
    with ytdlp_utils.open_link(YT, download=True,
                               done=lambda ydl, info: info is not None and not ydl.params["logger"].errors) as (_, info):
        assert info == {"id": "x"}
    assert tries == [False, True]


def test_skipped_errors_without_a_retry_show_the_last_logged_error(fake_ydl):
    def behave(ydl, url, with_login):
        ydl.params["logger"].errors.append("ERROR: [youtube] x: Video unavailable")
        return None
    fake_ydl(behave)
    with pytest.raises(ToolkitError, match="Video unavailable"):
        with ytdlp_utils.open_link(YT, download=True):
            pass


def test_expired_youtube_cookies_get_their_own_hint(fake_ydl):
    settings.save({"cookies_browser": "firefox"})

    def behave(ydl, url, with_login):
        if with_login:
            ydl.params["logger"].warnings.append("The provided YouTube account cookies are no longer valid. They "
                                                 "have likely been rotated in the browser as a security measure.")
        raise DownloadError(login_text("Sign in to confirm you're not a bot"))
    fake_ydl(behave)
    with pytest.raises(ToolkitError) as caught:
        ytdlp_utils.extract(YT)
    assert caught.value.hint == ytdlp_utils.LOGIN_EXPIRED_HINT


def test_downloader_paces_youtube_channels_and_returns_notes(monkeypatch, fake_job):
    seen = {}

    @contextmanager
    def fake_open_link(url, extra=None, download=False, notes=None, done=None):
        seen.update(extra=extra, download=download)
        notes.append(WITHOUT_BROWSER)
        path = settings.download_dir() / "a.mp4"
        path.write_bytes(b"x")
        extra["post_hooks"][0](str(path))
        yield FakeYDL(None, False), {"title": "A", "extractor_key": "Youtube"}

    monkeypatch.setattr(downloader, "open_link", fake_open_link)
    job = fake_job("https://www.youtube.com/@someone", {"allow_playlist": True, "max_items": 5})
    result = downloader.run(job)
    assert seen["extra"]["sleep_interval"] == 5 and seen["extra"]["max_sleep_interval"] == 10
    assert seen["extra"]["sleep_interval_requests"] == 0.75 and seen["download"] is True
    assert "pausing a few seconds" in job.stage
    assert result["notes"] == [WITHOUT_BROWSER] and result["files"][0]["name"] == "a.mp4"

    job = fake_job("https://www.tiktok.com/@someone", {"allow_playlist": True})
    downloader.run(job)
    assert "sleep_interval" not in seen["extra"] and "pausing" not in job.stage


# ============================================================================= reading the login once

def test_cookies_file_login_is_read_once_and_reported():
    write_cookies()
    report = ytdlp_utils.check_login()
    assert report["ok"] and report["source"] == "file" and report["total"] == 6
    assert report["sites"] == {"youtube": True, "instagram": True, "tiktok": False, "facebook": False, "x": False,
                               "reddit": False}
    assert report["summary"] == ("Your cookies.txt file: looks logged in to YouTube, Instagram. "
                                 "Not logged in to TikTok, Facebook, X, Reddit.")


class FakeBrowser:
    """Stands in for yt-dlp's reading of a browser's cookie store."""

    def __init__(self, monkeypatch, jar_text=COOKIES_TXT, fail=None, warnings=()):
        self.calls = 0
        self.jar_text, self.fail, self.warnings = jar_text, fail, warnings
        monkeypatch.setattr(yt_dlp.cookies, "extract_cookies_from_browser", self)

    def __call__(self, browser, profile=None, logger=None, **kwargs):
        self.calls += 1
        if self.fail:
            raise self.fail
        logger.debug('Extracting cookies from: "/home/me/.mozilla/firefox/xtlenso6.default-release/cookies.sqlite"')
        for w in self.warnings:
            logger.warning(w, only_once=True)
        jar = YoutubeDLCookieJar(io.StringIO(self.jar_text))
        jar.load()
        return jar


def test_browser_login_is_read_once_for_many_jobs(monkeypatch):
    browser = FakeBrowser(monkeypatch)
    settings.save({"cookies_browser": "firefox"})
    first = ytdlp_utils.base_options()["cookiefile"]
    second = ytdlp_utils.base_options()["cookiefile"]
    assert browser.calls == 1
    assert isinstance(first, io.StringIO) and first is not second  # yt-dlp writes back into its own copy
    assert "LOGIN_INFO" in first.getvalue() and first.getvalue() == second.getvalue()
    assert "cookiefile" not in ytdlp_utils.base_options(cookies=False)

    settings.save({"cookies_browser": "chrome"})  # another browser: read again
    ytdlp_utils.base_options()
    assert browser.calls == 2
    report = ytdlp_utils.check_login()  # the button always reads afresh
    assert browser.calls == 3 and report["profile"] == "xtlenso6.default-release"
    assert report["summary"].startswith("Chrome (profile xtlenso6.default-release): looks logged in to YouTube")


def test_browser_login_is_read_again_after_ten_minutes(monkeypatch):
    browser = FakeBrowser(monkeypatch)
    settings.save({"cookies_browser": "firefox"})
    ytdlp_utils.load_login()
    ytdlp_utils._login_cache["at"] -= ytdlp_utils._LOGIN_TTL + 1
    ytdlp_utils.load_login()
    assert browser.calls == 2


def test_unreadable_browser_is_explained_and_not_read_again_for_a_minute(monkeypatch):
    browser = FakeBrowser(monkeypatch, fail=FileNotFoundError(
        'could not find chrome cookies database in "/home/me/.config/google-chrome"'))
    settings.save({"cookies_browser": "chrome"})
    with pytest.raises(ytdlp_utils.LoginReadError) as caught:
        ytdlp_utils.base_options()
    assert "couldn't be read" in str(caught.value)
    assert caught.value.hint.startswith("Chrome isn't installed for this user")
    with pytest.raises(ytdlp_utils.LoginReadError):
        ytdlp_utils.load_login()
    assert browser.calls == 1
    report = ytdlp_utils.check_login()
    assert browser.calls == 2 and report["ok"] is False and report["problem"].startswith("Chrome isn't installed")


def test_windows_dpapi_failure_while_reading_points_to_firefox(monkeypatch):
    if sys.platform.startswith("win"):
        pytest.skip("Edge can't be chosen on Windows")
    FakeBrowser(monkeypatch, fail=DownloadError(
        "Failed to decrypt with DPAPI. See  https://github.com/yt-dlp/yt-dlp/issues/10927  for more info"))
    settings.save({"cookies_browser": "edge"})
    report = ytdlp_utils.check_login()
    # Round 5: Check login shows it in the login card itself, between the menu and the steps (a job's note names the
    # card: errors.WINDOWS_BROWSER_HINT, see tests/test_round5_fixes.py)
    assert report["problem"] == "Save your Edge login to a file with the steps below, or pick Firefox in the menu above."


def test_empty_browser_and_mac_keychain_problems(monkeypatch):
    FakeBrowser(monkeypatch, jar_text="# Netscape HTTP Cookie File\n")
    settings.save({"cookies_browser": "firefox"})
    report = ytdlp_utils.check_login()
    assert report["ok"] is False and report["problem"].startswith("No logins were found in Firefox")
    assert report["summary"].startswith("Firefox (profile xtlenso6.default-release): not logged in to any")

    monkeypatch.setattr(sys, "platform", "darwin")
    problem = ytdlp_utils._login_problem("chrome", 0, ["find-generic-password failed"])
    assert "Chrome Safe Storage" in problem and "Always Allow" in problem
    assert "Microsoft Edge Safe Storage" in ytdlp_utils._login_problem(
        "edge", 10, ["cannot decrypt v10 cookies: no key found"])


def test_check_login_without_a_login():
    report = ytdlp_utils.check_login()
    assert report["configured"] is False and report["ok"] is False
    assert report["summary"] == "No browser login or cookies.txt file is set."


def test_login_cookies_reach_the_site_and_the_users_file_is_untouched(tmp_path):
    """Real yt-dlp: the in-memory login is sent, and nothing is written back to the user's cookies.txt."""
    seen = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen["cookie"] = self.headers.get("Cookie")
            body = b"ok"
            self.send_response(200)
            self.send_header("Set-Cookie", "fresh=1; Path=/")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        write_cookies()
        before = settings.COOKIES_FILE.read_text()
        with ytdlp_utils.make_ydl() as ydl:
            assert ydl.urlopen(f"http://127.0.0.1:{server.server_address[1]}/").read() == b"ok"
        assert seen["cookie"] == "local=yes"
        assert settings.COOKIES_FILE.read_text() == before
    finally:
        server.shutdown()


def test_instagram_uses_the_shared_login(monkeypatch):
    browser = FakeBrowser(monkeypatch)
    settings.save({"cookies_browser": "firefox"})
    ytdlp_utils.load_login()
    s, logged_in = instagram.session()
    assert logged_in and s.headers["X-CSRFToken"] == "tok" and browser.calls == 1


def test_instagram_unreadable_login_gets_the_browser_hint(monkeypatch):
    FakeBrowser(monkeypatch, fail=FileNotFoundError("could not find firefox cookies database in /x"))
    settings.save({"cookies_browser": "firefox"})
    with pytest.raises(ToolkitError) as caught:
        instagram.session()
    assert "Close the browser" not in caught.value.hint and "Firefox isn't installed" in caught.value.hint


# ============================================================================= hints that know the login is set

def test_login_hint_is_replaced_when_a_login_is_already_set(monkeypatch):
    hint = "This site wants you to be logged in. " + errors.COOKIE_HINT
    assert ytdlp_utils.explain_login_trouble(IG, hint) == hint  # nothing set: the advice stands
    settings.save({"cookies_browser": "firefox"})
    better = ytdlp_utils.explain_login_trouble(IG, hint)
    assert better.startswith("Your Firefox login is set, but Instagram still wants a login")
    assert "Check login" in better
    assert ytdlp_utils.explain_login_trouble(IG, "Something else.") == "Something else."

    FakeBrowser(monkeypatch, jar_text="# Netscape HTTP Cookie File\n")
    ytdlp_utils.load_login()
    assert ytdlp_utils.explain_login_trouble(YT, errors.BOT_CHECK_HINT).startswith("No logins were found in Firefox")
    assert ytdlp_utils._login_cache == {}  # read afresh next time: the user may log in now

    write_cookies()
    assert ytdlp_utils.explain_login_trouble(YT, errors.BOT_CHECK_HINT).startswith(
        "Your cookies.txt file is set, but YouTube still wants a login")


def wait_for(job, timeout=5):
    end = time.time() + timeout
    while job.status in ("queued", "running") and time.time() < end:
        time.sleep(0.01)
    return job


def test_jobs_use_the_better_hints_and_ask_for_an_engine_update():
    settings.save({"cookies_browser": "firefox"})
    manager = jobs.JobManager(max_workers=1)

    def needs_login(job):
        raise ToolkitError("Instagram wants you to be logged in to see this.", errors.COOKIE_HINT)
    job = wait_for(manager.submit("analytics", IG, {}, needs_login))
    assert job.status == "error" and job.hint.startswith("Your Firefox login is set, but Instagram")

    def site_changed(job):
        raise DownloadError(f"ERROR: [TikTok] 7: Unable to extract universal data for rehydration{REPORT}")
    flag = settings.DATA_DIR / "update-engine-now"
    assert not flag.exists()
    job = wait_for(manager.submit("download", TT, {}, site_changed))
    assert job.hint == errors.SITE_CHANGED_HINT and flag.exists()


# ============================================================================= Settings

def test_windows_refuses_a_new_chrome_login_but_keeps_one_already_saved(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    for browser in ("chrome", "edge", "brave"):
        with pytest.raises(ValueError) as caught:
            settings.save({"cookies_browser": browser})
        assert str(caught.value) == errors.WINDOWS_BROWSER_HINT
    assert settings.save({"cookies_browser": "opera"})["cookies_browser"] == "opera"
    assert settings.save({"cookies_browser": "firefox"})["cookies_browser"] == "firefox"

    stored = json.loads(settings.SETTINGS_FILE.read_text())
    stored["cookies_browser"] = "chrome"  # chosen with an older version
    settings.SETTINGS_FILE.write_text(json.dumps(stored))
    settings._cache = None
    saved = settings.save({"cookies_browser": "chrome", "transcript_language": "de"})
    assert saved["cookies_browser"] == "chrome" and saved["transcript_language"] == "de"


def test_other_systems_still_offer_chrome():
    if sys.platform.startswith("win"):
        pytest.skip("this checks Mac and Linux")
    assert settings.save({"cookies_browser": "chrome"})["cookies_browser"] == "chrome"


def test_mac_privacy_block_on_the_download_folder_is_explained(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")

    def refuse(self, *args, **kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted", str(self))
    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(ValueError) as caught:
        settings._check_folder(str(tmp_path / "Downloads" / "Social Toolkit"))
    assert str(caught.value) == errors.MAC_FOLDER_HINT
    assert settings.is_mac_privacy_block(PermissionError(errno.EPERM, "Operation not permitted"))
    assert not settings.is_mac_privacy_block(PermissionError(errno.EACCES, "Permission denied"))


# ============================================================================= the YouTube helper (JavaScript)

def test_js_runtimes_offered_to_yt_dlp(monkeypatch):
    monkeypatch.setattr(ytdlp_utils, "deno_path", lambda: None)
    monkeypatch.setattr(ytdlp_utils, "node_path", lambda: "/opt/node/bin/node")
    assert ytdlp_utils.base_options()["js_runtimes"] == {"node": {"path": "/opt/node/bin/node"}}
    assert ytdlp_utils.js_runtime_available()
    monkeypatch.setattr(ytdlp_utils, "deno_path", lambda: "/opt/deno")
    assert list(ytdlp_utils.base_options()["js_runtimes"]) == ["deno", "node"]
    monkeypatch.setattr(ytdlp_utils, "deno_path", lambda: None)
    monkeypatch.setattr(ytdlp_utils, "node_path", lambda: None)
    assert "js_runtimes" not in ytdlp_utils.base_options() and not ytdlp_utils.js_runtime_available()


def test_node_path_finds_the_node_package(monkeypatch, tmp_path):
    package = tmp_path / "nodejs_wheel"
    exe = package / ("node.exe" if sys.platform.startswith("win") else "bin/node")
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    (package / "__init__.py").write_text("")
    fake = types.ModuleType("nodejs_wheel")
    fake.__file__ = str(package / "__init__.py")
    monkeypatch.setitem(sys.modules, "nodejs_wheel", fake)
    ytdlp_utils.node_path.cache_clear()
    try:
        assert ytdlp_utils.node_path() == str(exe)
    finally:
        ytdlp_utils.node_path.cache_clear()


def test_old_node_on_the_computer_is_not_used(monkeypatch):
    monkeypatch.setitem(sys.modules, "nodejs_wheel", None)  # the package isn't installed
    monkeypatch.setattr(ytdlp_utils.shutil, "which", lambda name: "/usr/bin/node")
    monkeypatch.setattr(ytdlp_utils, "_node_supported", lambda path: False)
    ytdlp_utils.node_path.cache_clear()
    try:
        assert ytdlp_utils.node_path() is None
    finally:
        ytdlp_utils.node_path.cache_clear()


def test_launcher_installs_node_only_where_deno_cant_be_installed(monkeypatch):
    import run

    monkeypatch.setattr(run, "installed", lambda module: True)
    assert not run.node_needed({"deno_ok": True})
    monkeypatch.setattr(run.sys, "platform", "linux")
    monkeypatch.setattr(run.platform, "machine", lambda: "x86_64")
    assert not run.node_needed({"deno_ok": False, "deno_tries": 1})  # maybe just the internet: try Deno again
    assert run.node_needed({"deno_ok": False, "deno_tries": run.MAX_TRIES})
    monkeypatch.setattr(run.sys, "platform", "win32")
    monkeypatch.setattr(run.platform, "machine", lambda: "ARM64")
    assert run.node_needed({"deno_ok": False, "deno_tries": 1})
    monkeypatch.setattr(run.platform, "machine", lambda: "AMD64")
    assert not run.node_needed({"deno_ok": False, "deno_tries": 1})
    assert any(part[0] == "node" and part[2] == "nodejs_wheel" for part in run.OPTIONAL_PARTS)


# ============================================================================= caption tracks

VTT = "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nHola desde el video.\n"


@pytest.fixture
def caption_server():
    seen: list[dict] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(dict(self.headers))
            body = VTT.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/vtt")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", seen
    server.shutdown()


def test_caption_track_is_fetched_by_yt_dlp_with_the_videos_headers(caption_server, tmp_path):
    base, seen = caption_server
    old = tmp_path / "captions" / "captions.vtt"
    old.parent.mkdir()
    old.write_text("stale captions from an earlier track")
    with ytdlp_utils.make_ydl() as ydl:
        text = transcripts.read_track(ydl, {"url": f"{base}/a.vtt", "ext": "vtt"}, str(tmp_path),
                                      {"http_headers": {"Referer": "https://example.com/video", "X-Video": "1"}})
        assert text == VTT
        assert seen[-1].get("X-Video") == "1" and seen[-1].get("Referer") == "https://example.com/video"
        text = transcripts.read_track(ydl, {"url": f"{base}/b.vtt", "ext": "vtt", "http_headers": {"X-Track": "2"}},
                                      str(tmp_path), {"http_headers": {"X-Video": "1"}})
        assert text == VTT and seen[-1].get("X-Track") == "2" and "X-Video" not in seen[-1]


def test_youtube_caption_track_is_fetched_like_a_browser(caption_server, tmp_path):
    """YouTube's tracks ask for a browser-like connection: yt-dlp's fix for "too many requests" (HTTP 429)."""
    pytest.importorskip("curl_cffi")
    base, seen = caption_server
    with ytdlp_utils.make_ydl() as ydl:
        track = {"url": f"{base}/c.vtt", "ext": "vtt", "impersonate": True}
        assert transcripts.read_track(ydl, track, str(tmp_path), {"http_headers": {"X-Video": "1"}}) == VTT
    assert len(seen) == 1 and seen[0].get("X-Video") == "1"
    assert "Chrome" in seen[0].get("sec-ch-ua", "")


def test_caption_track_falls_back_to_a_plain_request(caption_server, tmp_path, monkeypatch):
    base, seen = caption_server
    with ytdlp_utils.make_ydl() as ydl:
        def broken_dl(*args, **kwargs):
            raise DownloadError("Connection closed abruptly")  # yt-dlp issue 18198
        monkeypatch.setattr(ydl, "dl", broken_dl)
        track = {"url": f"{base}/a.vtt", "ext": "vtt", "impersonate": True}
        assert transcripts.read_track(ydl, track, str(tmp_path), {"http_headers": {"X-Video": "1"}}) == VTT
        assert seen[-1].get("X-Video") == "1"
        with pytest.raises(DownloadError):  # an HLS track has no plain fallback
            transcripts.read_track(ydl, {**track, "url": f"{base}/a.m3u8"}, str(tmp_path))


def test_cancel_during_a_caption_download_is_not_swallowed(tmp_path, monkeypatch):
    with ytdlp_utils.make_ydl() as ydl:
        monkeypatch.setattr(ydl, "dl", lambda *a, **k: (_ for _ in ()).throw(JobCancelled()))
        with pytest.raises(JobCancelled):
            transcripts.read_track(ydl, {"url": "http://127.0.0.1:9/a.vtt", "ext": "vtt"}, str(tmp_path))


def test_caption_progress_is_not_shown_as_the_audio_download():
    assert transcripts.is_caption_download({"status": "downloading", "info_dict": {"ext": "json3"}})
    assert transcripts.is_caption_download({"info_dict": {"ext": "vtt"}})
    assert not transcripts.is_caption_download({"status": "downloading", "info_dict": {"ext": "m4a"}})


def test_youtube_caption_requests_have_a_time_limit(monkeypatch):
    sent = []

    def fake_request(self, method, url, **kwargs):
        sent.append(kwargs.get("timeout"))
        raise RuntimeError("stop")
    monkeypatch.setattr(transcripts.requests.Session, "request", fake_request)
    session = transcripts._TimeoutSession()
    for call in (lambda: session.get("https://www.youtube.com/watch?v=x"),
                 lambda: session.post("https://www.youtube.com/youtubei/v1/player", timeout=5)):
        with pytest.raises(RuntimeError):
            call()
    assert sent == [(10, 30), 5]


# ============================================================================= translated captions

class FakeSnippet:
    def __init__(self, text, start):
        self.text, self.start, self.duration = text, start, 1.0


class FakeFetched:
    def __init__(self, code, language, generated=True):
        self.language_code, self.language, self.is_generated = code, language, generated
        self.snippets = [FakeSnippet("Hola a todos", 0.0), FakeSnippet("y bienvenidos", 1.0)]


class FakeTranscript:
    def __init__(self, blocked_translation=True):
        self.language_code, self.language = "es", "Spanish"
        self.is_generated, self.is_translatable = True, True
        self.translation_languages = [types.SimpleNamespace(language_code=c) for c in ("de", "en")]
        self.blocked = blocked_translation

    def translate(self, lang):
        transcript = FakeTranscript(self.blocked)
        transcript.target = lang
        return transcript

    def fetch(self):
        if getattr(self, "target", None):
            if self.blocked:
                raise RuntimeError("RequestBlocked: YouTube is blocking requests from your IP")
            return FakeFetched(self.target, self.target)
        return FakeFetched("es", "Spanish")


@pytest.fixture
def fake_caption_api(monkeypatch):
    import youtube_transcript_api

    made = []

    class FakeApi:
        def __init__(self, proxy_config=None, http_client=None):
            made.append(http_client)

        def list(self, video_id):
            return [FakeTranscript()]

    monkeypatch.setattr(youtube_transcript_api, "YouTubeTranscriptApi", FakeApi)
    monkeypatch.setattr(transcripts, "youtube_oembed", lambda vid: {"title": "Un video"})
    return made


def test_refused_translation_gives_the_original_captions(fake_caption_api, fake_job):
    result = transcripts.youtube_captions(fake_job(YT), YT, "dQw4w9WgXcQ", "de", True)
    assert result["text"].startswith("Hola a todos") and result["language"] == "es"
    assert "translated" not in result["source"]
    assert result["notes"] == [transcripts.original_language_note("Spanish")]
    assert isinstance(fake_caption_api[0], transcripts._TimeoutSession)


def test_refused_english_translation_goes_to_ai_which_can_translate_into_english(fake_caption_api, fake_job,
                                                                                  monkeypatch):
    with pytest.raises(transcripts.TranslationRefused):
        transcripts.youtube_captions(fake_job(YT), YT, "dQw4w9WgXcQ", "en", True)

    def fake_media(job, url, lang, translate, force_ai, platform, progress=(0.0, 1.0)):
        assert translate is True and lang == "en"
        return {"source": "Groq Whisper", "notes": []}
    monkeypatch.setattr(transcripts, "media_transcript", fake_media)
    result = transcripts.run(fake_job(YT, {"language": "en", "translate": True}))
    assert result["notes"][0] == ("YouTube wouldn't translate the captions, so the audio was translated into "
                                  "English by AI.")


def test_translated_captions_still_work_when_youtube_allows_them(monkeypatch, fake_job):
    import youtube_transcript_api

    class Api:
        def __init__(self, proxy_config=None, http_client=None):
            pass

        def list(self, video_id):
            return [FakeTranscript(blocked_translation=False)]
    monkeypatch.setattr(youtube_transcript_api, "YouTubeTranscriptApi", Api)
    monkeypatch.setattr(transcripts, "youtube_oembed", lambda vid: {"title": "Un video"})
    result = transcripts.youtube_captions(fake_job(YT), YT, "dQw4w9WgXcQ", "de", True)
    assert result["source"].endswith("translated by YouTube") and result["notes"] == []


def test_yt_dlp_fallback_uses_original_captions_when_the_translation_is_refused(monkeypatch, fake_job):
    base = "https://www.youtube.com/api/timedtext?v=x&lang=es"
    entry = {
        "id": "x", "title": "Un video", "extractor_key": "Youtube", "webpage_url": YT,
        "automatic_captions": {
            "de": [{"ext": "vtt", "url": base + "&tlang=de", "name": "German"}],
            "es-orig": [{"ext": "vtt", "url": base, "name": "Spanish (Original)"}],
            "es": [{"ext": "vtt", "url": base, "name": "Spanish"}],
        },
    }

    @contextmanager
    def fake_open_link(url, extra=None, download=False, notes=None, done=None):
        yield types.SimpleNamespace(), entry

    asked = []

    def fake_read_track(ydl, track, workdir, entry=None):
        asked.append(track["url"])
        if "tlang=" in track["url"]:
            raise DownloadError("HTTP Error 429: Too Many Requests")
        return VTT

    monkeypatch.setattr(transcripts, "open_link", fake_open_link)
    monkeypatch.setattr(transcripts, "read_track", fake_read_track)
    monkeypatch.setattr(transcripts.whisper_engine, "transcribe",
                        lambda *a, **k: pytest.fail("the audio must not be transcribed"))
    result = transcripts.media_transcript(fake_job(YT), YT, "de", True, False, "youtube")
    assert asked == [base + "&tlang=de", base]
    assert result["text"].startswith("Hola desde el video") and result["language"] == "es"
    assert result["notes"] == [transcripts.original_language_note("Spanish")]


# ============================================================================= fixes after the independent check

def patch_youtube(monkeypatch, behave):
    """Real yt-dlp with YouTube's page reading replaced: `behave(ie, video_id, logged_in)` gives the info.

    Returns the (video id, logged in) of each time YouTube was opened.
    """
    from yt_dlp.extractor.youtube import YoutubeIE

    seen: list[tuple[str, bool]] = []

    def fake_extract(self, url):
        video_id = self._match_id(url)
        logged_in = bool(self._get_cookies("https://www.youtube.com").get("LOGIN_INFO"))
        seen.append((video_id, logged_in))
        return behave(self, video_id, logged_in)

    monkeypatch.setattr(YoutubeIE, "_real_initialize", lambda self: None)
    monkeypatch.setattr(YoutubeIE, "_real_extract", fake_extract)
    return seen


def bot_checked_unless_logged_in(ie, video_id, logged_in):
    if not logged_in:
        # YouTube's own code; with ignore_no_formats_error (Analytics) yt-dlp only warns about it
        ie.raise_no_formats(f"Sign in to confirm you’re not a bot. {ie._youtube_login_hint}", expected=True)
        return {"id": video_id, "title": video_id, "formats": []}
    return {"id": video_id, "title": "Real title", "view_count": 1234, "like_count": 5,
            "formats": [{"url": "http://127.0.0.1:9/x.mp4", "ext": "mp4", "format_id": "18"}]}


def test_analytics_post_gets_the_login_when_youtube_asks_in_a_warning(monkeypatch, fake_job):
    from toolkit import analytics
    from toolkit.platforms import classify

    write_cookies()
    seen = patch_youtube(monkeypatch, bot_checked_unless_logged_in)
    out = analytics.single_post(fake_job(YT), classify(YT))
    assert seen == [("dQw4w9WgXcQ", False), ("dQw4w9WgXcQ", True)]
    assert out["title"] == "Real title"
    assert {m["label"]: m["value"] for m in out["metrics"]}["Views"] == 1234
    assert ytdlp_utils.cookie_order(YT) == [True, False]  # bot-checked: the login goes first for an hour


def test_analytics_post_without_a_login_keeps_what_youtube_gave(monkeypatch, fake_job):
    """No login to try: the warning stays a warning (a members-only video still shows its title and numbers)."""
    from toolkit import analytics
    from toolkit.platforms import classify

    seen = patch_youtube(monkeypatch, bot_checked_unless_logged_in)
    out = analytics.single_post(fake_job(YT), classify(YT))
    assert seen == [("dQw4w9WgXcQ", False)] and out["title"] == "dQw4w9WgXcQ"


@pytest.fixture
def media_server():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"\0" * 4096
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


PLAYLIST = ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"]  # the last one is age-restricted


def download_playlist(monkeypatch, fake_job, media_server, refused_even_logged_in=False):
    """A real yt-dlp download of a 3-video YouTube playlist; YouTube's pages are stand-ins."""
    from yt_dlp.extractor.common import ExtractorError
    from yt_dlp.extractor.youtube import YoutubeTabIE

    monkeypatch.setattr(YoutubeTabIE, "_real_initialize", lambda self: None)
    monkeypatch.setattr(YoutubeTabIE, "_real_extract", lambda self, url: self.playlist_result(
        [self.url_result(f"https://www.youtube.com/watch?v={v}", "Youtube", v) for v in PLAYLIST], "PLx", "A list"))

    def behave(ie, video_id, logged_in):
        if video_id == PLAYLIST[2] and (refused_even_logged_in or not logged_in):
            raise ExtractorError("Sign in to confirm your age. This video may be inappropriate for some users. "
                                 + ie._youtube_login_hint, expected=True)
        return {"id": video_id, "title": f"Video {video_id[0]}", "uploader": "Someone",
                "formats": [{"url": f"{media_server}/{video_id}.mp4", "ext": "mp4", "format_id": "18",
                             "vcodec": "avc1", "acodec": "mp4a"}]}

    seen = patch_youtube(monkeypatch, behave)
    real_make_ydl = ytdlp_utils.make_ydl

    @contextmanager
    def no_pauses(extra=None, cookies=True):  # the 5-10 s between YouTube videos
        with real_make_ydl({k: v for k, v in (extra or {}).items() if "sleep" not in k}, cookies) as ydl:
            yield ydl

    monkeypatch.setattr(ytdlp_utils, "make_ydl", no_pauses)
    job = fake_job("https://www.youtube.com/playlist?list=PLabcdefabcdefabcdef", {"allow_playlist": True})
    result = downloader.run(job)
    return seen, sorted(f["name"] for f in result["files"]), result["notes"]


def test_youtube_playlist_gets_the_videos_that_need_a_login_with_it(monkeypatch, fake_job, media_server):
    write_cookies()
    before = settings.COOKIES_FILE.read_bytes()
    seen, files, notes = download_playlist(monkeypatch, fake_job, media_server)
    a, b, c = PLAYLIST
    assert seen == [(a, False), (b, False), (c, False), (c, True)]  # only the age-restricted one gets the login
    assert files == [f"Someone - Video {v[0]} [{v}].mp4" for v in PLAYLIST] and notes == []
    assert settings.COOKIES_FILE.read_bytes() == before


def test_youtube_playlist_without_a_login_says_what_was_skipped(monkeypatch, fake_job, media_server):
    seen, files, notes = download_playlist(monkeypatch, fake_job, media_server)
    assert len(seen) == 3 and len(files) == 2
    assert notes == ["Skipped 1 video that YouTube wanted a login for. To get it, set your browser login in "
                     "Settings and try again."]


def test_youtube_playlist_video_refused_even_with_the_login(monkeypatch, fake_job, media_server):
    write_cookies()
    seen, files, notes = download_playlist(monkeypatch, fake_job, media_server, refused_even_logged_in=True)
    assert seen[-1] == (PLAYLIST[2], True) and len(files) == 2
    assert notes == ["Skipped 1 video that YouTube wouldn't give even with your login."]


def test_youtube_playlist_with_the_login_from_the_start_is_not_retried(monkeypatch, fake_job, media_server):
    write_cookies()
    monkeypatch.setattr(ytdlp_utils, "_youtube_login_until", time.time() + 600)  # bot-checked a moment ago
    seen, files, notes = download_playlist(monkeypatch, fake_job, media_server, refused_even_logged_in=True)
    assert seen == [(v, True) for v in PLAYLIST] and len(files) == 2
    assert notes == ["Skipped 1 video that YouTube wouldn't give even with your login."]


def test_youtube_playlist_with_an_unreadable_login_says_so(monkeypatch, fake_job, media_server):
    FakeBrowser(monkeypatch, fail=FileNotFoundError('could not find firefox cookies database in "/x"'))
    settings.save({"cookies_browser": "firefox"})
    seen, files, notes = download_playlist(monkeypatch, fake_job, media_server)
    assert len(seen) == 3 and len(files) == 2
    assert notes == ["Skipped 1 video that YouTube wanted a login for, because your browser login couldn't be "
                     "read. Press Check login in Settings to see why."]


CAPTCHA = "ERROR: [youtube] x: Video unavailable. YouTube is requiring a captcha challenge before playback"


def test_youtube_robot_check_is_retried_with_the_login_and_remembered(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(fails_unless_logged_in(CAPTCHA))
    ytdlp_utils.extract(YT)
    assert tries == [False, True] and ytdlp_utils.cookie_order(YT) == [True, False]


def test_robot_check_hint_once_the_login_was_tried(fake_ydl):
    settings.save({"cookies_browser": "firefox"})
    tries = fake_ydl(lambda ydl, url, with_login: (_ for _ in ()).throw(DownloadError(CAPTCHA)))
    with pytest.raises(ToolkitError) as caught:
        ytdlp_utils.extract(YT)
    assert tries == [False, True] and caught.value.hint == errors.CAPTCHA_HINT
    assert ytdlp_utils.explain_login_trouble(YT, caught.value.hint) == errors.CAPTCHA_LOGIN_SET_HINT
    settings.save({"cookies_browser": ""})
    assert ytdlp_utils.explain_login_trouble(YT, errors.CAPTCHA_HINT) == errors.CAPTCHA_HINT


def facebook_age_error() -> str:
    from yt_dlp.extractor.facebook import FacebookIE

    try:
        FacebookIE().raise_login_required("This video is age-restricted and requires authentication")
    except yt_dlp.utils.ExtractorError as exc:
        return f"ERROR: [facebook] 1234: {exc.msg}"
    raise AssertionError("yt-dlp didn't raise")


@pytest.mark.parametrize("raw, start", [
    (facebook_age_error(), "This video is age-restricted, so the site needs you to be logged in."),
    (login_text("Sign in to confirm your age"), "This video is age-restricted, so YouTube needs a login."),
    ("ERROR: [facebook:reel] 1: No video found", "Facebook didn't hand over the video"),
    ("ERROR: [Steam] 1: No video found", None),
    ("ERROR: [vk] 1: VK is requiring a captcha", "The site wants a robot check"),
    ("ERROR: [Instagram] AB: There is no video in this post", "This Instagram post is a photo"),
    ("ERROR: [vm.tiktok] 1: Your IP address is blocked from accessing this post", "TikTok is blocking"),
    ("ERROR: [twitter] 1: Your IP address is blocked from accessing this post", None),
    ("No video found", "Facebook didn't hand over the video"),  # a text without the site keeps its hint
])
def test_hints_that_name_a_site_only_go_to_that_sites_errors(raw, start):
    hint = errors.friendly(DownloadError(raw))[1]
    assert hint == start if start is None else hint.startswith(start)


def test_age_hint_for_other_sites_is_still_a_login_hint():
    hint = errors.friendly(DownloadError(facebook_age_error()))[1]
    assert errors.COOKIE_HINT in hint and "YouTube" not in hint


def test_login_trouble_on_another_site_reads_well():
    settings.save({"cookies_browser": "firefox"})
    hint = "This site wants you to be logged in. " + errors.COOKIE_HINT
    assert ytdlp_utils.explain_login_trouble("https://example.com/video/1", hint) == (
        "Your Firefox login is set, but the site still wants a login. Press Check login in Settings to see if "
        "Firefox is logged in to the site. If it is, the site may be blocking your internet connection for a "
        "while: try again in an hour.")
    write_cookies()
    assert ytdlp_utils.explain_login_trouble("", hint).startswith(
        "Your cookies.txt file is set, but the site still wants a login. Press Check login in Settings to see if "
        "the file has a login for the site. If it does, the site may")
    assert "has a login for Instagram" in ytdlp_utils.explain_login_trouble(IG, hint)


def test_unreadable_cookies_file_note_names_the_file(monkeypatch):
    write_cookies('{"not": "netscape"}')  # a JSON export: yt-dlp can't read it
    with pytest.raises(ytdlp_utils.LoginReadError) as caught:
        ytdlp_utils.load_login(force=True)
    assert str(caught.value).startswith("Your cookies.txt file couldn't be read")
    tries = []

    @contextmanager
    def reads_the_login(extra=None, cookies=True):
        ytdlp_utils.base_options(cookies=cookies)  # reads the login as make_ydl does
        tries.append(cookies)
        yield FakeYDL(lambda ydl, url, with_login: {"id": "p"}, cookies)

    monkeypatch.setattr(ytdlp_utils, "make_ydl", reads_the_login)
    notes: list[str] = []
    ytdlp_utils.extract(IG, notes=notes)
    assert tries == [False] and notes == ["Your cookies.txt file couldn't be read, so the link was opened without it."]


def test_without_login_note_names_the_cookies_file(fake_ydl):
    write_cookies()
    fake_ydl(lambda ydl, url, with_login: (_ for _ in ()).throw(DownloadError("ERROR: [TikTok] 7: HTTP Error 403"))
             if with_login else {"id": "t"})
    notes: list[str] = []
    ytdlp_utils.extract(TT, notes=notes)
    assert notes == ["This worked without your cookies.txt file."]


def test_check_login_summary_when_the_login_cant_be_read(monkeypatch):
    FakeBrowser(monkeypatch, fail=FileNotFoundError('could not find firefox cookies database in "/x"'))
    settings.save({"cookies_browser": "firefox"})
    report = ytdlp_utils.check_login()
    assert report["summary"] == "Firefox's logins couldn't be read."
    assert report["problem"].startswith("Firefox isn't installed")
    write_cookies('{"not": "netscape"}')
    report = ytdlp_utils.check_login()
    assert report["summary"] == "Your cookies.txt file couldn't be read." and report["ok"] is False
