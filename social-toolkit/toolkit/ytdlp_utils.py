"""Shared yt-dlp setup: ffmpeg, the JavaScript runtime YouTube needs, the user's login and proxy."""

from __future__ import annotations

import io
import os
import re
import shutil
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp

from . import settings
from .errors import (CAPTCHA_HINT, CAPTCHA_LOGIN_SET_HINT, COOKIE_HINT, COOKIE_READ_HINT, WINDOWS_BROWSER_HINT,
                     ToolkitError, clean_message, friendly, hint_for)
from .platforms import PLATFORM_NAMES, classify


@lru_cache(maxsize=1)
def ffmpeg_path() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        path = imageio_ffmpeg.get_ffmpeg_exe()
        return path if path and os.path.exists(path) else None
    except Exception:  # noqa: BLE001 - optional dependency
        return None


@lru_cache(maxsize=1)
def deno_path() -> str | None:
    try:
        import deno

        path = deno.find_deno_bin()
        if path and os.path.exists(path):
            return str(path)
    except Exception:  # noqa: BLE001 - optional dependency
        pass
    return shutil.which("deno")


def _node_supported(path: str) -> bool:
    """yt-dlp needs Node 22 or newer; an older one on the computer is ignored."""
    try:
        from yt_dlp.globals import supported_js_runtimes

        info = supported_js_runtimes.value["node"](path=path).info
        return bool(info and info.supported)
    except Exception:  # noqa: BLE001 - treat an unreadable version as unusable
        return False


@lru_cache(maxsize=1)
def node_path() -> str | None:
    """Node.js: the YouTube helper where the Deno package can't be installed (Windows on ARM)."""
    try:
        import nodejs_wheel

        base = os.path.dirname(nodejs_wheel.__file__)
        exe = os.path.join(base, "node.exe") if os.name == "nt" else os.path.join(base, "bin", "node")
        if os.path.exists(exe):
            return exe
    except Exception:  # noqa: BLE001 - optional dependency
        pass
    found = shutil.which("node")
    return found if found and _node_supported(found) else None


def js_runtime_available() -> bool:
    """Whether YouTube's JavaScript helper (Deno or Node) is there. Without it YouTube bot-checks more."""
    return bool(deno_path() or node_path())


def ytdlp_version() -> str:
    return yt_dlp.version.__version__


class _QuietLogger:
    """Swallow yt-dlp's console chatter; errors still surface as exceptions."""

    def __init__(self):
        self.warnings: list[str] = []
        self.errors: list[str] = []  # kept for when yt-dlp is told to skip errors instead of raising

    def debug(self, msg):  # noqa: D401 - yt-dlp logger interface
        pass

    def info(self, msg):
        pass

    def warning(self, msg, only_once=False):
        self.warnings.append(str(msg))

    def error(self, msg):
        self.errors.append(str(msg))


# --------------------------------------------------------------------------- the user's login

BROWSER_NAMES = {"chrome": "Chrome", "firefox": "Firefox", "edge": "Edge", "safari": "Safari", "brave": "Brave",
                 "opera": "Opera", "vivaldi": "Vivaldi", "chromium": "Chromium"}
# The name a Chromium browser's key has in the Mac keychain ("<name> Safe Storage").
_MAC_KEYCHAIN_NAMES = {"chrome": "Chrome", "edge": "Microsoft Edge", "brave": "Brave", "opera": "Opera",
                       "vivaldi": "Vivaldi", "chromium": "Chromium"}
# site -> (cookie domains, cookies that must all be there, cookies of which one must be there), kept with the saved
# logins' code (settings.py), which tells a file exported while logged out by them too.
LOGIN_COOKIES = settings.LOGIN_COOKIES
LOGIN_EXPIRED_HINT = ("Your saved YouTube login has expired. Export a fresh cookies.txt (log in from a private "
                      "window) or use your browser login.")
_LOGIN_TTL = 600  # seconds a login that was read is reused
_LOGIN_FAIL_TTL = 60  # seconds a login that couldn't be read isn't tried again
_login_lock = threading.Lock()
_login_cache: dict = {}


class LoginReadError(ToolkitError):
    """The browser login (or cookies.txt) set in Settings couldn't be read."""


class _CaptureLogger:
    """Keeps what yt-dlp says while reading a browser's cookies, for the login report."""

    def __init__(self):
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.database: str | None = None

    def debug(self, msg):
        found = re.match(r'Extracting cookies from: "(.*)"', str(msg))
        if found:
            self.database = found.group(1)

    def info(self, msg):
        pass

    def warning(self, msg, only_once=False):  # yt-dlp's cookie code passes only_once
        self.warnings.append(str(msg))

    def error(self, msg):
        self.errors.append(str(msg))


def login_configured() -> bool:
    """True when Settings has a browser login or a cookies.txt file."""
    return settings.COOKIES_FILE.exists() or bool(settings.load().get("cookies_browser"))


def _login_key() -> tuple:
    try:
        stat = settings.COOKIES_FILE.stat()
        file_key = (str(settings.COOKIES_FILE), stat.st_mtime_ns, stat.st_size)
    except OSError:
        file_key = None
    return file_key, None if file_key else (settings.load().get("cookies_browser") or None)


def _profile_name(database: str | None) -> str | None:
    if not database:
        return None
    folder = Path(database).parent
    if folder.name.lower() == "network":  # newer Chrome keeps its Cookies file one level down
        folder = folder.parent
    return folder.name or None


def _logged_in_sites(jar) -> dict:
    names: dict[str, set] = {site: set() for site in LOGIN_COOKIES}
    for cookie in jar:
        domain = (cookie.domain or "").lstrip(".").lower()
        for site, (domains, _, _) in LOGIN_COOKIES.items():
            if cookie.value and any(domain == d or domain.endswith("." + d) for d in domains):
                names[site].add(cookie.name)
    return {site: all(n in names[site] for n in need) and (not one_of or any(n in names[site] for n in one_of))
            for site, (_, need, one_of) in LOGIN_COOKIES.items()}


def _login_problem(browser: str | None, total: int, warnings: list[str]) -> str | None:
    label = BROWSER_NAMES.get(browser or "", browser or "")
    text = " ".join(warnings).lower()
    if browser and sys.platform == "darwin" and (
            "find-generic-password failed" in text or "cannot decrypt v10 cookies: no key found" in text):
        name = _MAC_KEYCHAIN_NAMES.get(browser, label)
        return (f"Your Mac didn't let the app unlock {label}'s saved logins. Press Check login again and, when "
                f"your Mac asks for your password for \"{name} Safe Storage\", type your Mac password and click "
                "Always Allow.")
    if total == 0:
        if not browser:
            return "This cookies.txt file has no logins in it. Export it again while logged in to the site."
        return f"No logins were found in {label}. Open the site in {label}, log in, then press Check login again."
    return None


def _read_error_problem(browser: str | None, text: str) -> str:
    if browser and re.search(r"could not find .* cookies database", text, re.I) and browser != "safari":
        label = BROWSER_NAMES.get(browser, browser)
        return (f"{label} isn't installed for this user, or hasn't been opened yet. Pick the browser you use "
                "under \"Use my browser login\", or upload a cookies.txt file.")
    return hint_for(text) or COOKIE_READ_HINT


# Python's cookie reader quotes the line it couldn't read, with its folder: a cookie's line holds its value, which
# works like a password, so the page (and the log) only hear that a line is wrong.
_BAD_COOKIE_LINE = re.compile(r"invalid Netscape format cookies file\b.*", re.I | re.S)


def _cookies_file_text(rows: list[str]) -> str:
    return "\n".join([settings.COOKIES_HEADER, *rows, ""])


def cookies_load(rows: list[str]) -> bool:
    """Whether yt-dlp's reader takes these cookies.txt lines (settings.cookie_row checked them one by one: this is a
    last look before they are saved, so a file that can't be read is never saved)."""
    from yt_dlp.cookies import YoutubeDLCookieJar

    try:
        YoutubeDLCookieJar(io.StringIO(_cookies_file_text(rows))).load()
    except Exception:  # noqa: BLE001 - whatever it is, the file isn't saved
        return False
    return True


def _read_login(file_key, browser) -> tuple[str | None, dict]:
    """Read the login now. Returns (cookies.txt text, report); raises LoginReadError."""
    report = {"configured": bool(file_key or browser), "source": "file" if file_key else "browser" if browser else None,
              "browser": None if file_key else browser, "profile": None, "total": 0,
              "sites": {site: False for site in LOGIN_COOKIES}, "problem": None, "warnings": []}
    if not file_key and not browser:
        return None, report
    from yt_dlp.cookies import YoutubeDLCookieJar, extract_cookies_from_browser

    logger = _CaptureLogger()
    try:
        if file_key:  # only its lines yt-dlp can read: it would write the others, cookie and all, to the black window
            rows, other = settings.saved_cookies()
            if other and not rows:  # saved by an older version, which kept any file with a line like a cookie's
                raise ValueError("none of its lines are in the cookies.txt format")
            jar = YoutubeDLCookieJar(io.StringIO(_cookies_file_text(rows)))
            jar.load()
        else:
            jar = extract_cookies_from_browser(browser, logger=logger)
        text = io.StringIO()
        jar.save(text)
    except Exception as exc:  # noqa: BLE001 - every way of failing gets explained the same way
        raw = str(exc) or exc.__class__.__name__
        quoted = bool(file_key) and _BAD_COOKIE_LINE.search(raw) is not None
        if quoted:
            raw = _BAD_COOKIE_LINE.sub("a line in it isn't in the cookies.txt format", raw)
        what = "Your cookies.txt file" if file_key else "Your browser login"
        hint = ("Upload a fresh cookies.txt file in Settings, or remove it." if file_key
                else _read_error_problem(browser, raw))
        error = LoginReadError(f"{what} couldn't be read ({clean_message(raw)}).", hint)
        if quoted:  # nor in the traceback a failed job writes to the log
            raise error from None
        raise error from exc
    report.update(total=len(jar), sites=_logged_in_sites(jar), profile=_profile_name(logger.database),
                  warnings=logger.warnings[:10], problem=_login_problem(browser if not file_key else None,
                                                                         len(jar), logger.warnings))
    return text.getvalue(), report


def load_login(force: bool = False) -> tuple[str | None, dict]:
    """The login set in Settings as cookies.txt text (None when there is none), and a report on it.

    Reading a browser's cookies is slow (a profile can hold many thousands of files, and a Mac may ask for its
    password), so the result is reused for 10 minutes; a failure is retried after a minute. Changing the
    browser or the cookies.txt file reads it afresh. Raises LoginReadError when the login can't be read.
    """
    with _login_lock:  # parallel jobs wait for one read instead of each reading the browser
        key = _login_key()
        cached = _login_cache
        if not force and cached.get("key") == key:
            age = time.time() - cached["at"]
            if cached.get("error") and age < _LOGIN_FAIL_TTL:
                message, hint = cached["error"]
                raise LoginReadError(message, hint)
            if not cached.get("error") and age < _LOGIN_TTL:
                return cached["text"], dict(cached["report"])
        _login_cache.clear()
        try:
            text, report = _read_login(*key)
        except LoginReadError as exc:
            _login_cache.update(key=key, at=time.time(), error=(str(exc), exc.hint))
            raise
        _login_cache.update(key=key, at=time.time(), text=text, report=report)
        return text, dict(report)


def forget_login() -> None:
    """Read the login afresh next time (the user may have logged in since)."""
    with _login_lock:
        _login_cache.clear()


def login_jar():
    """The login set in Settings as a cookie jar, for the app's own requests (None without one).

    The same read as yt-dlp's (see load_login). Raises LoginReadError, with a hint for the browser that failed.
    """
    from yt_dlp.cookies import YoutubeDLCookieJar

    text, _ = load_login()
    if text is None:
        return None
    jar = YoutubeDLCookieJar(io.StringIO(text))
    jar.load()
    return jar


def _cached_report() -> dict | None:
    with _login_lock:
        if _login_cache.get("key") == _login_key() and "report" in _login_cache:
            return dict(_login_cache["report"])
    return None


def login_summary(report: dict) -> str:
    """One plain sentence about the login, e.g. "Firefox (profile abc.default): looks logged in to YouTube."."""
    if not report.get("configured"):
        return "No browser login or cookies.txt file is set."
    if report.get("source") == "file":
        who = "Your cookies.txt file"
    else:
        who = BROWSER_NAMES.get(report.get("browser") or "", report.get("browser") or "Your browser")
        if report.get("profile"):
            who += f" (profile {report['profile']})"
    if report.get("error"):  # nothing was read, so nothing is known about the sites
        return f"{who} couldn't be read." if report.get("source") == "file" else f"{who}'s logins couldn't be read."
    names = {site: PLATFORM_NAMES.get(site, site).split(" /")[0] for site in LOGIN_COOKIES}
    yes = [names[s] for s, ok in (report.get("sites") or {}).items() if ok]
    no = [names[s] for s, ok in (report.get("sites") or {}).items() if not ok]
    if not yes:
        return f"{who}: not logged in to any of {', '.join(no)}."
    return f"{who}: looks logged in to {', '.join(yes)}." + (f" Not logged in to {', '.join(no)}." if no else "")


def check_login() -> dict:
    """For Settings' "Check login" button: read the login now and say what it covers. Never raises."""
    try:
        _, report = load_login(force=True)
        report["ok"] = report["configured"] and not report.get("problem")
    except LoginReadError as exc:
        key = _login_key()
        report = {"configured": True, "source": "file" if key[0] else "browser", "browser": key[1],
                  "profile": None, "total": 0, "sites": {site: False for site in LOGIN_COOKIES},
                  "problem": exc.hint or str(exc), "warnings": [], "ok": False, "error": str(exc)}
    if report.get("problem") == WINDOWS_BROWSER_HINT:  # shown in that card, between the menu and the steps
        name = BROWSER_NAMES.get(report.get("browser") or "", "browser")
        report["problem"] = f"Save your {name} login to a file with the steps below, or pick Firefox in the menu above."
    report["summary"] = login_summary(report)
    return report


def explain_login_trouble(url: str, hint: str | None) -> str | None:
    """A better hint when a site still asks for a login (or a robot check) although one is set in Settings."""
    if not hint or (COOKIE_HINT not in hint and hint != CAPTCHA_HINT) or not login_configured():
        return hint
    report = _cached_report()
    forget_login()  # the user may log in now; read the browser again on the next try
    if report and report.get("problem"):
        return report["problem"]
    if hint == CAPTCHA_HINT:  # the login was tried too (see _retry_kind)
        return CAPTCHA_LOGIN_SET_HINT
    name = PLATFORM_NAMES.get(classify(url).platform, "").split(" /")[0] if url else ""
    site = name if name and name not in ("Web", "Your file") else "the site"
    if settings.COOKIES_FILE.exists():
        return (f"Your cookies.txt file is set, but {site} still wants a login. Press Check login in Settings to "
                f"see if the file has a login for {site}. If it does, {site} may be blocking your internet "
                "connection for a while: try again in an hour.")
    browser = BROWSER_NAMES.get(settings.load().get("cookies_browser") or "", "browser")
    return (f"Your {browser} login is set, but {site} still wants a login. Press Check login in Settings to see "
            f"if {browser} is logged in to {site}. If it is, {site} may be blocking your internet connection for "
            "a while: try again in an hour.")


# --------------------------------------------------------------------------- yt-dlp instances

def base_options(cookies: bool = True) -> dict:
    s = settings.load()
    settings.ensure_dirs()
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "no_color": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "extractor_retries": 2,
        "windowsfilenames": True,
        "cachedir": str(settings.CACHE_DIR / "yt-dlp"),
        "logger": _QuietLogger(),
    }
    if ffmpeg := ffmpeg_path():
        opts["ffmpeg_location"] = ffmpeg
    runtimes = {}
    if deno := deno_path():
        runtimes["deno"] = {"path": deno}
    if node := node_path():
        runtimes["node"] = {"path": node}
    if runtimes:
        opts["js_runtimes"] = runtimes
    if s.get("proxy"):
        opts["proxy"] = s["proxy"]
    if cookies and login_configured():
        text, _ = load_login()  # raises LoginReadError
        if text is not None:
            # Read once and kept in memory: each instance gets its own copy, as yt-dlp writes it back on close.
            opts["cookiefile"] = io.StringIO(text)
    return opts


_REDDIT_HOSTS = ("reddit.com", "redd.it", "redditmedia.com")


def impersonate_target(default: str = "chrome") -> str:
    """The browser the app's own requests are made to look like: the one the login in Settings comes from
    (a login sent with another browser's look can be refused). `default` when that isn't known."""
    browser = settings.load().get("cookies_browser") or ""
    if settings.COOKIES_FILE.exists() or browser not in BROWSER_NAMES:
        return default
    return browser if browser in ("firefox", "safari") else "chrome"


def reddit_target() -> str:
    """The browser Reddit requests are made to look like. Firefox when the login's browser isn't known: Reddit
    sent a robot check to a Chrome look-alike but let Firefox through (yt-dlp 17856, gallery-dl 9917)."""
    return impersonate_target("firefox")


@lru_cache(maxsize=8)
def _impersonate_available(target: str) -> bool:
    """Whether yt-dlp can look like this browser (it refuses to start with a target it can't use)."""
    try:
        from yt_dlp.networking.impersonate import ImpersonateTarget

        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "logger": _QuietLogger()}) as ydl:
            return bool(ydl._impersonate_target_available(ImpersonateTarget.from_str(target)))
    except Exception:  # noqa: BLE001 - curl_cffi missing or outside the versions yt-dlp supports
        return False


def site_options(url: str) -> dict:
    """yt-dlp options a site needs. Reddit, v.redd.it included, sends a robot page unless the connection looks
    like a browser's (yt-dlp issues 17965 and 17775). Nothing when that can't be done."""
    host = (urlparse(url).hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in _REDDIT_HOSTS):
        return {}
    target = reddit_target()
    if not _impersonate_available(target):
        return {}
    from yt_dlp.networking.impersonate import ImpersonateTarget

    return {"impersonate": ImpersonateTarget.from_str(target)}


@contextmanager
def make_ydl(extra: dict | None = None, cookies: bool = True):
    """A YoutubeDL instance with the app's settings applied (and the user's login unless cookies=False)."""
    opts = base_options(cookies=cookies)
    if extra:
        opts.update(extra)
    with yt_dlp.YoutubeDL(opts) as ydl:
        yield ydl


# --------------------------------------------------------------------------- when to send the login

LOGIN_UNREADABLE_NOTE = "Your {login} couldn't be read, so the link was opened without it."
WITHOUT_LOGIN_NOTE = "This worked without your {login}."
# YouTube asking for a login: every such yt-dlp message ends with "Use --cookies-from-browser or --cookies…".
_NEEDS_LOGIN = re.compile(r"--cookies|sign in|members.only|join this channel|login required|log ?in to|"
                          r"private video", re.I)
# What a YouTube try without the login is retried for: a login request, or a robot check a login may get past.
_LOGIN_MAY_HELP = re.compile(_NEEDS_LOGIN.pattern + r"|captcha", re.I)
_BOT_CHECK = re.compile(r"not a bot|captcha", re.I)
# One video of a whole YouTube playlist that yt-dlp skipped (and logged): "ERROR: [youtube] <id>: <reason>".
_SKIPPED_VIDEO = re.compile(r"(?:ERROR:\s*)?\[youtube\]\s+([\w-]+):\s*(.*)", re.S)
# The login itself couldn't be read (a locked, encrypted or missing cookie store).
_COOKIE_READ = re.compile(r"failed to load cookies|could not find .* cookies|failed to decrypt|could not copy .* "
                          r"cookie|cookie database|keyring|unsupported platform|operation not permitted.*cookie",
                          re.I)
# TikTok and Facebook failures that a login explains, or that won't change without one.
_NO_RETRY = re.compile(r"private|permission to view|login required|log ?in|age.?restricted|unsupported url|"
                       r"does not exist|not available from your location|status code 10231|removed", re.I)
_youtube_login_until = 0.0  # after YouTube's bot check, YouTube gets the login first until then


def _site(url: str) -> str:
    """The site of a link handed to yt-dlp. Its own "tiktokuser:<secUid>" (a TikTok profile's videos) is TikTok."""
    return "tiktok" if url.lower().startswith("tiktokuser:") else classify(url).platform


def cookie_order(url: str) -> list[bool]:
    """With or without the login, for the first try and the retry.

    YouTube gets the login only when it asks for one: yt-dlp warns that using an account risks a ban, and
    logged-in YouTube offers fewer formats. Other sites get it first.
    """
    if not login_configured():
        return [False]
    if _site(url) == "youtube" and time.time() >= _youtube_login_until:
        return [False, True]
    return [True, False]


def _retry_kind(with_login: bool, platform: str, text: str) -> str | None:
    """Why the next try (with the login switched) may work, or None when it won't."""
    if not with_login:
        return "login" if platform == "youtube" and _LOGIN_MAY_HELP.search(text) else None
    if _COOKIE_READ.search(text):
        return "unreadable"
    if platform in ("tiktok", "facebook") and not _NO_RETRY.search(text):
        return "without"  # yt-dlp issues 18045 (TikTok) and 17720 (Facebook): fails only when logged in
    return None


def _as_toolkit_error(exc: BaseException, logger) -> ToolkitError:
    if isinstance(exc, ToolkitError):
        return exc
    errors = list(getattr(logger, "errors", None) or [])
    if isinstance(exc, yt_dlp.cookies.CookieLoadError) and errors:
        exc = yt_dlp.utils.DownloadError(errors[-1])  # "failed to load cookies": the cause is only in the log
    message, hint = friendly(exc)
    if any("cookies are no longer valid" in w for w in getattr(logger, "warnings", None) or []):
        hint = LOGIN_EXPIRED_HINT
    error = ToolkitError(message, hint)
    error.__cause__ = exc
    return error


def _try_link(url, extra, download, with_login, done):
    """One go at the link: (stack, ydl, info, None) when it worked, or (None, ydl, info, error) when not."""
    stack = ExitStack()
    ydl = info = None
    try:
        ydl = stack.enter_context(make_ydl(extra, cookies=with_login))
        info = ydl.extract_info(url, download=download)
    except yt_dlp.utils.DownloadCancelled:  # also the app's own JobCancelled
        stack.close()
        raise
    except (yt_dlp.utils.YoutubeDLError, ToolkitError) as exc:
        stack.close()
        return None, ydl, None, exc
    except BaseException:
        stack.close()
        raise
    if done(ydl, info):
        return stack, ydl, info, None
    stack.close()  # yt-dlp skipped the errors (whole playlists) and nothing came of it: the reasons are logged
    errors = ydl.params["logger"].errors
    reason = errors[-1] if errors else _login_warning(ydl) or "Nothing could be downloaded from this link."
    return None, ydl, info, yt_dlp.utils.DownloadError(reason)


def _login_warning(ydl) -> str | None:
    """YouTube's login request when yt-dlp was told to go on without video formats: it's only a warning then."""
    for warning in getattr(ydl.params.get("logger"), "warnings", None) or []:
        if warning.startswith("[youtube]") and _LOGIN_MAY_HELP.search(warning):
            return warning
    return None


def _unless_login_warning(done):
    """`done`, but a YouTube login request that came as a warning counts as a failure (so the login is tried)."""
    def check(ydl, info):
        return done(ydl, info) and not _login_warning(ydl)
    return check


def _attempt_text(ydl, exc) -> str:
    logger = ydl.params.get("logger") if ydl else None
    return " ".join([str(exc), *(getattr(logger, "errors", None) or [])])


@contextmanager
def open_link(url: str, extra: dict | None = None, download: bool = False, notes: list | None = None,
              done=None, order: list[bool] | None = None):
    """make_ydl plus extract_info(url): yields (ydl, info), sending the user's login only when it helps.

    See cookie_order (or pass `order`). A YouTube login request is retried with the login; a login that can't
    be read, or a TikTok/Facebook failure with it, is retried without it, and `notes` says so. Failures raise
    ToolkitError. `done(ydl, info)` says whether it worked (by default: any info). When yt-dlp is told to skip
    errors (whole playlists), pass a test that also checks something was downloaded.
    """
    global _youtube_login_until
    done = done or (lambda ydl, info: info is not None)
    platform = _site(url)
    order = order or cookie_order(url)
    first = None  # (ydl, error, kind) of a first try that is worth retrying
    for index, with_login in enumerate(order):
        check = done
        if (platform == "youtube" and not with_login and index + 1 < len(order)
                and (extra or {}).get("ignore_no_formats_error")):
            check = _unless_login_warning(done)
        stack, ydl, info, error = _try_link(url, extra, download, with_login, check)
        if error is None:
            break
        text = _attempt_text(ydl, error)
        kind = None
        if first is None and index + 1 < len(order):
            kind = "unreadable" if isinstance(error, LoginReadError) else _retry_kind(with_login, platform, text)
        if kind:
            first = (ydl, error, kind)
            continue
        if first is not None:  # the retry failed too: show the more useful of the two errors
            first_ydl, first_error, first_kind = first
            if first_kind == "without" or (first_kind == "unreadable" and _NEEDS_LOGIN.search(text)):
                ydl, error = first_ydl, first_error
        raise _as_toolkit_error(error, ydl and ydl.params.get("logger")) from error
    if first is not None:
        first_ydl, first_error, kind = first
        if kind == "login" and _BOT_CHECK.search(_attempt_text(first_ydl, first_error)):
            _youtube_login_until = time.time() + 3600  # this connection is bot-checked: log in straight away
        elif kind in ("unreadable", "without") and notes is not None:
            note = LOGIN_UNREADABLE_NOTE if kind == "unreadable" else WITHOUT_LOGIN_NOTE
            notes.append(note.format(login=login_words()))
    with stack:
        yield ydl, info


def login_words() -> str:
    """The login set in Settings, as the user knows it (a cookies.txt file wins over a browser)."""
    return "cookies.txt file" if settings.COOKIES_FILE.exists() else "browser login"


def skipped_for_login(ydl) -> list[str]:
    """The YouTube videos a whole-playlist download skipped because YouTube wanted a login for them."""
    ids: list[str] = []
    for error in getattr(ydl.params.get("logger"), "errors", None) or []:
        found = _SKIPPED_VIDEO.match(error.strip())
        if found and _LOGIN_MAY_HELP.search(found.group(2)) and found.group(1) not in ids:
            ids.append(found.group(1))
    return ids


def sent_login(ydl) -> bool:
    """Whether this yt-dlp instance had the user's login."""
    return bool(ydl.params.get("cookiefile"))


def extract(url: str, extra: dict | None = None, download: bool = False, notes: list | None = None) -> dict:
    """Run yt-dlp on one link and return its info dict, raising ToolkitError on failure."""
    with open_link(url, extra, download, notes) as (ydl, info):
        return ydl.sanitize_info(info) if not download else info


def first_media_entry(info: dict) -> dict:
    """Carousels and multi-video posts come back as playlists; use the first real video."""
    if info.get("_type") == "playlist" or info.get("entries") is not None:
        entries = [e for e in (info.get("entries") or []) if e]
        for entry in entries:
            if entry.get("formats") or entry.get("url") or entry.get("subtitles"):
                merged = {k: v for k, v in info.items() if k != "entries" and v is not None}
                merged.update({k: v for k, v in entry.items() if v is not None})
                # Processed entries carry no _type, so the playlist's would stay and make yt-dlp
                # treat this one video as an empty playlist ("There are no entries").
                merged["_type"] = entry.get("_type") or "video"
                return merged
        if entries:
            return entries[0]
    return info


def best_thumbnail(info: dict) -> str | None:
    if info.get("thumbnail"):
        return info["thumbnail"]
    thumbs = [t for t in (info.get("thumbnails") or []) if t.get("url")]
    if not thumbs:
        return None
    thumbs.sort(key=lambda t: (t.get("preference") or 0, (t.get("width") or 0) * (t.get("height") or 0)))
    return thumbs[-1]["url"]


def platform_from_info(info: dict, fallback: str = "other") -> str:
    key = (info.get("extractor_key") or info.get("ie_key") or "").lower()
    for name in ("youtube", "tiktok", "instagram", "reddit", "facebook"):
        if key.startswith(name):
            return name
    if key.startswith("twitter"):
        return "x"
    return fallback


def meta_from_info(info: dict) -> dict:
    """The common fields every result shows (title, author, numbers...)."""
    timestamp = info.get("timestamp") or info.get("release_timestamp")
    upload_date = info.get("upload_date")
    if not timestamp and upload_date and len(upload_date) == 8:
        import datetime as _dt

        try:
            timestamp = int(_dt.datetime.strptime(upload_date, "%Y%m%d").replace(
                tzinfo=_dt.timezone.utc).timestamp())
        except ValueError:
            timestamp = None
    title = info.get("title") or info.get("fulltitle") or ""
    if title and info.get("description") and info.get("extractor_key", "").lower().startswith(("tiktok", "instagram")):
        title = info["description"].split("\n")[0][:140] or title
    return {
        "title": title or "Untitled",
        "author": info.get("uploader") or info.get("channel") or info.get("creator") or info.get("uploader_id"),
        "author_url": info.get("uploader_url") or info.get("channel_url"),
        "followers": info.get("channel_follower_count"),
        "duration": info.get("duration"),
        "thumbnail": best_thumbnail(info),
        "timestamp": timestamp,
        "views": info.get("view_count"),
        "likes": info.get("like_count"),
        "comments": info.get("comment_count"),
        "shares": info.get("repost_count"),
        "saves": info.get("save_count"),
        "webpage_url": info.get("webpage_url") or info.get("original_url"),
    }
