"""User settings, stored as JSON in the app's data folder (never sent anywhere)."""

from __future__ import annotations

import errno
import ipaddress
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

from .errors import MAC_FOLDER_HINT, WINDOWS_BROWSER_HINT

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SETTINGS_FILE = DATA_DIR / "settings.json"
COOKIES_FILE = DATA_DIR / "cookies.txt"
MODELS_DIR = DATA_DIR / "models"
TEMP_DIR = DATA_DIR / "tmp"
CACHE_DIR = DATA_DIR / "cache"


def _default_download_dir() -> str:
    home = Path.home()
    downloads = home / "Downloads"
    return str((downloads if downloads.is_dir() else home) / "Social Toolkit")


DEFAULTS: dict = {
    "download_dir": _default_download_dir(),
    "transcribe_engine": "local",  # local | groq | openai
    "whisper_model": "small",
    "groq_api_key": "",
    "openai_api_key": "",
    "youtube_api_key": "",
    "cookies_browser": "",  # "" or one of BROWSERS
    "transcript_language": "en",
    "proxy": "",
    # Describe video (its tab and its card in Settings)
    "describe_provider": "claude",  # claude | gemini | openai | ollama | none
    "anthropic_api_key": "",
    "claude_model": "claude-opus-5-5",
    "gemini_api_key": "",
    "gemini_model": "gemini-3.8-flash",
    "openai_vision_model": "gpt-5.4-mini",
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen3-vl",
    "describe_language": "English",
    "gemini_listen": True,  # Gemini also gets each part's sound
    # Using Social Toolkit in the Claude app (its card in Settings)
    "claude_can_spend": False,  # Claude may start jobs that are paid from the user's own keys
    "claude_describe_per_day": 10,  # the most videos Claude may describe in one day
    # When the app asks NexLev for YouTube captions, if NexLev is connected: "blocked" (only when YouTube won't
    # give them to the app), "first" (before YouTube) or "off" (never)
    "nexlev_captions": "blocked",
    # Folders used for downloads before the current one, so files saved there can still be opened.
    # Kept by the app itself; never taken from the browser.
    "past_download_dirs": [],
}
INTERNAL_KEYS = ("past_download_dirs",)
MAX_PAST_DIRS = 10

BOOL_KEYS = ("gemini_listen", "claude_can_spend")
INT_KEYS = {"claude_describe_per_day": (1, 100)}  # key: (lowest, highest)
NEXLEV_CAPTIONS = ("blocked", "first", "off")
SECRET_KEYS = ("groq_api_key", "openai_api_key", "youtube_api_key", "anthropic_api_key", "gemini_api_key")
DESCRIBE_PROVIDERS = ("claude", "gemini", "openai", "ollama", "none")
CLAUDE_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
ENGINES = ("local", "groq", "openai")
WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3-turbo")
BROWSERS = ("chrome", "firefox", "edge", "safari", "brave", "opera", "vivaldi", "chromium")
# Since Chrome 127 (2024) these lock their logins on Windows with App-Bound Encryption, which no other app can
# undo, even with the browser closed (yt-dlp issues 10927 and 7271). Opera, Vivaldi and Chromium don't yet.
WINDOWS_BLOCKED_BROWSERS = ("chrome", "edge", "brave")

if sys.platform.startswith("win"):
    _FOLDER_EXAMPLE = r"C:\Users\Name\Videos"
elif sys.platform == "darwin":
    _FOLDER_EXAMPLE = "/Users/name/Movies"
else:
    _FOLDER_EXAMPLE = "/home/name/Videos"

_lock = threading.Lock()  # the settings file and the copy of it kept in memory
# One save at a time, from reading the settings to writing them: Settings saves each change on its own, and two
# quick saves read at the same time would each write back the other's field unchanged, so one change would be lost.
# A lock of its own, so a slow folder check in one save doesn't hold up everything that only reads the settings.
_save_lock = threading.Lock()
_cache: dict | None = None
_cache_mtime: float | None = None


def ensure_dirs() -> None:
    for d in (DATA_DIR, MODELS_DIR, TEMP_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load() -> dict:
    """Return the current settings merged over the defaults."""
    global _cache, _cache_mtime
    with _lock:
        try:
            mtime = SETTINGS_FILE.stat().st_mtime
        except OSError:
            mtime = None
        if _cache is not None and mtime == _cache_mtime:
            return dict(_cache)
        data = dict(DEFAULTS)
        if mtime is not None:
            try:
                stored = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    data.update({k: v for k, v in stored.items() if k in DEFAULTS})
                    # A hand-edited file may hold "yes", 0, "lots" or 500: a value that can't be used counts as unset
                    for k in (*BOOL_KEYS, *INT_KEYS, "nexlev_captions"):
                        try:
                            data[k] = _clean(k, data[k])
                        except ValueError:
                            data[k] = DEFAULTS[k]
            except (OSError, ValueError):
                pass
        _cache, _cache_mtime = data, mtime
        return dict(data)


def _clean(key: str, value) -> str | bool | int:
    if key in BOOL_KEYS:
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in ("true", "1", "yes", "on"):
            return True
        if str(value).strip().lower() in ("false", "0", "no", "off", ""):
            return False
        raise ValueError(f"{key} must be on or off")
    if key in INT_KEYS:
        return _whole_number(value, *INT_KEYS[key])
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    value = value.strip()
    if key == "transcribe_engine" and value not in ENGINES:
        raise ValueError("Unknown transcription engine")
    if key == "whisper_model" and value not in WHISPER_MODELS:
        raise ValueError("Unknown Whisper model")
    if key == "cookies_browser" and value and value not in BROWSERS:
        raise ValueError("Unsupported browser")
    if key == "transcript_language":
        value = value.lower() or "en"
        if len(value) > 12:
            raise ValueError("Language code is too long")
    if key in SECRET_KEYS and (len(value) > 400 or any(c.isspace() for c in value)):
        raise ValueError("That doesn't look like an API key (it has spaces or is too long)")
    if key == "describe_provider" and value not in DESCRIBE_PROVIDERS:
        raise ValueError("Unknown AI choice for video descriptions")
    if key == "claude_model" and value not in CLAUDE_MODELS:
        raise ValueError("Unknown Claude model")
    if key in ("gemini_model", "openai_vision_model", "ollama_model"):
        value = value or DEFAULTS[key]
        if not re.fullmatch(r"[\w.:/@+-]{1,100}", value):
            raise ValueError("A model name can only have letters, numbers and . : / - _")
    if key == "ollama_url":
        value = (value or DEFAULTS[key]).rstrip("/")
        if not re.fullmatch(r"https?://[\w.\-\[\]:]+(:\d+)?(/[\w.\-/]*)?", value):
            raise ValueError("The Ollama address should look like http://127.0.0.1:11434")
    if key == "describe_language":
        value = value or "English"
        if len(value) > 40:
            raise ValueError("The description language is too long")
    if key == "download_dir":
        value = _folder_text(value)
        if not os.path.isabs(value):
            raise ValueError(f"Type the full folder path, for example {_FOLDER_EXAMPLE}")
    if key == "nexlev_captions" and value not in NEXLEV_CAPTIONS:
        raise ValueError("Unknown choice for YouTube captions through NexLev")
    return value


def _whole_number(value, low: int, high: int) -> int:
    """A number typed in a box arrives as text ("10") or a number (10 or 10.0); true and false are no number."""
    problem = f"Type a whole number from {low} to {high}."
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(problem)
    try:
        number = float(value.strip()) if isinstance(value, str) else float(value)
    except (ValueError, OverflowError):  # OverflowError: a whole number too long for a float (300 digits, say)
        raise ValueError(problem) from None
    if not number.is_integer() or not low <= number <= high:
        raise ValueError(problem)
    return int(number)


def _folder_text(value: str) -> str:
    """A folder path as typed or pasted. Windows' "Copy as path" wraps it in quotes, so those are dropped."""
    value = value.strip() if isinstance(value, str) else ""  # a hand-edited settings file may hold anything
    while len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return os.path.expanduser(value or DEFAULTS["download_dir"])


def _check_folder(path: str) -> None:
    """Make sure downloads can go into this folder (it is created if needed)."""
    folder = Path(path)
    try:
        is_file = folder.exists() and not folder.is_dir()
        if not is_file:
            folder.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as exc:  # no permission, a drive that isn't connected, a bad character…
        if is_mac_privacy_block(exc):
            raise ValueError(MAC_FOLDER_HINT) from exc
        reason = getattr(exc, "strerror", None) or str(exc)
        raise ValueError(f"That folder can't be used ({reason}). Check the path, "
                         "and that the drive is connected.") from exc
    if is_file:
        raise ValueError("That is a file, not a folder. Choose a folder for downloads.")


def is_mac_privacy_block(exc: BaseException) -> bool:
    """macOS refused the app a protected folder (Downloads, Desktop, Documents): a privacy setting, not a drive."""
    return sys.platform == "darwin" and isinstance(exc, PermissionError) and exc.errno == errno.EPERM


def save(updates: dict) -> dict:
    """Validate and store the given settings. Unknown keys are ignored."""
    with _save_lock:
        return _save(updates)


def _save(updates: dict) -> dict:
    global _cache, _cache_mtime
    current = load()
    old_browser = current["cookies_browser"]
    # Compared as cleaned paths, so a folder saved with quotes by an older version doesn't count as a change.
    old_folder = _folder_text(current["download_dir"])
    for key, value in updates.items():
        if key in DEFAULTS and key not in INTERNAL_KEYS:
            current[key] = _clean(key, value)
    # Only a new choice is refused: one saved before must not block saving the other settings.
    if (sys.platform.startswith("win") and current["cookies_browser"] in WINDOWS_BLOCKED_BROWSERS
            and current["cookies_browser"] != old_browser):
        raise ValueError(WINDOWS_BROWSER_HINT)
    new_folder = _folder_text(current["download_dir"])
    if new_folder != old_folder:
        # Checked only when it changes, so an unplugged drive doesn't block saving other settings.
        _check_folder(new_folder)
        past = [d for d in _past_dirs(current) if _folder_text(d) not in (old_folder, new_folder)]
        current["past_download_dirs"] = [old_folder, *past][:MAX_PAST_DIRS]
    ensure_dirs()
    with _lock:
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
        _cache, _cache_mtime = None, None
    return load()


def public_view(data: dict | None = None) -> dict:
    """Settings safe to show in the browser: secrets are replaced by a hint."""
    data = dict(data or load())
    for key in SECRET_KEYS:
        value = data.get(key) or ""
        data[key] = ""
        data[key + "_set"] = bool(value)
        data[key + "_hint"] = ("…" + value[-4:]) if len(value) >= 8 else ("saved" if value else "")
    data["cookies_file"] = COOKIES_FILE.exists()
    # The saved logins: the names of their sites only, never anything else from the file
    (data["cookies_sites"], data["cookies_site_count"], data["cookies_logged_out"],
     data["cookies_unreadable"]) = cookie_sites()
    data.pop("past_download_dirs", None)
    return data


def download_dir() -> Path:
    path = Path(_folder_text(load()["download_dir"]))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _past_dirs(data: dict) -> list[str]:
    past = data.get("past_download_dirs")
    return [d for d in past if isinstance(d, str) and d] if isinstance(past, list) else []


def download_folders() -> list[Path]:
    """The current download folder, then earlier ones. Nothing is created here."""
    data = load()
    return [Path(_folder_text(d)) for d in [data["download_dir"], *_past_dirs(data)]]


# --------------------------------------------------------------------------- the saved logins (cookies.txt)
# Each cookies.txt file uploaded in Settings adds its sites to data/cookies.txt, and one uploaded again for a site
# replaces that site's cookies: on Windows the way to use a Chrome login is a file per site (Chrome locks its own away).
# The file works like a password: nothing from it is logged or sent to the page, except the names of its sites.

COOKIES_HEADER = "# Netscape HTTP Cookie File"  # yt-dlp reads no cookies file without a first line like this
MAX_COOKIES_BYTES = 5 * 1024 * 1024  # an upload bigger than this isn't a cookies.txt file
HTTPONLY = "#HttpOnly_"  # browsers and curl write the cookies a page's scripts can't read like this
# After these, a site's name has three parts when the ending is a country's (bbc.co.uk, abc.net.au)
_SECOND_LEVEL = frozenset("co com net org gov edu ac or ne go gob nic mil ltd plc sch nom".split())
# The sites whose login the app can tell apart (Check login, the saved logins), in the order the page lists them:
# site -> (cookie domains, cookies that must all be there, cookies of which one must be there). Sites rename cookies
# now and then, so this says "looks logged in", never more.
LOGIN_COOKIES = {
    "youtube": (("youtube.com",), ("LOGIN_INFO",), ("SAPISID", "__Secure-3PAPISID")),
    "instagram": (("instagram.com",), ("sessionid",), ()),
    "tiktok": (("tiktok.com",), ("sessionid",), ()),
    "facebook": (("facebook.com",), ("c_user",), ()),
    "x": (("x.com", "twitter.com"), ("auth_token",), ()),
    "reddit": (("reddit.com",), ("reddit_session",), ()),
}
_LOGIN_NAMES = {"youtube": "YouTube", "instagram": "Instagram", "tiktok": "TikTok", "facebook": "Facebook", "x": "X",
                "reddit": "Reddit"}
# Their domains, by the names the page uses (x.com and twitter.com are both X), in the same order
KNOWN_SITES = {domain: _LOGIN_NAMES[site] for site, (domains, _, _) in LOGIN_COOKIES.items() for domain in domains}
SITES_SHOWN = 12
# What yt-dlp's reader and Python's (yt_dlp/cookies.py YoutubeDLCookieJar.load, http.cookiejar.MozillaCookieJar) take
# from a cookie's line. yt-dlp leaves out a line of another length or with another expiry, and writes it, cookie and
# all, to the black window each time it reads the file; Python refuses the whole file over one it can't read.
_EXPIRES = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_DOMAIN = re.compile(r"[\w.:\[\]-]+")  # a site's name or address (a table copied from Chrome has a cookie's name here)
_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")  # a file of another encoding, read as UTF-8, is full of these
# The cookies.txt file, from reading it to writing it back: two uploads at once must each keep the other's sites
_cookies_lock = threading.Lock()
# (which file, as it was then), (its sites' names, the ones without a login, whether none of its lines is a cookie)
_SITES_UNKNOWN = ([], [], False)
_sites_seen: tuple = (None, _SITES_UNKNOWN)


def cookie_text(raw: bytes) -> str:
    """A cookies.txt file as text, each line ending in \\n: UTF-8 without a BOM (a bad byte doesn't stop it), or UTF-16
    when it starts with that BOM (Notepad's "Unicode" and Windows PowerShell 5's ">" save files so)."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", "replace")
    else:
        text = raw.decode("utf-8-sig", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def cookie_row(line: str) -> str | None:
    """The line as a cookie the app can use, or None. A cookie is 7 fields split by tabs: a site's name or address,
    TRUE when it is for the site's subdomains too, path, https only, expiry (empty or a number), name, value; one that
    starts with #HttpOnly_ is a cookie too. The second field is set to match the dot before the site's name (TRUE with
    one), as some tools get it wrong; spaces around the name and the expiry go."""
    prefix = HTTPONLY if line.startswith(HTTPONLY) else ""
    fields = line[len(prefix):].split("\t")
    if len(fields) != 7 or _CONTROL.search(line):
        return None
    domain, subdomains, path, secure, expires, name, value = fields
    domain, expires = domain.strip(), expires.strip()
    if not _DOMAIN.fullmatch(domain) or not domain.strip("."):
        return None
    if expires and not (_EXPIRES.fullmatch(expires) and math.isfinite(float(expires))):  # Python can't read 1e400
        return None
    if domain.startswith("."):
        subdomains = "TRUE"
    elif subdomains.strip().upper() == "TRUE":  # meant for its subdomains too: that is what the dot says
        domain, subdomains = "." + domain, "TRUE"
    else:
        subdomains = "FALSE"
    return prefix + "\t".join((domain, subdomains, path, secure, expires, name, value))


def read_cookies(text: str) -> tuple[list[str], int]:
    """The cookies in a cookies.txt file (see cookie_row), and how many of its other lines aren't blank or comments:
    lines the app can't use, which are left out."""
    rows: list[str] = []
    other = 0
    for line in text.split("\n"):
        if not line.strip() or (line.lstrip().startswith("#") and not line.startswith(HTTPONLY)):
            continue
        row = cookie_row(line)
        if row is None:
            other += 1
        else:
            rows.append(row)
    return rows, other


def cookie_rows(text: str) -> list[str]:
    """The cookies in a cookies.txt file, each as cookie_row gives it."""
    return read_cookies(text)[0]


def saved_cookies() -> tuple[list[str], int]:
    """The cookies of the saved cookies.txt and how many of its other lines aren't blank or comments (see
    read_cookies). Only the cookies reach yt-dlp, so a line in it that yt-dlp couldn't read (saved by an older version,
    or changed by hand) never does. Raises OSError, FileNotFoundError when there is none."""
    return read_cookies(cookie_text(_patiently(COOKIES_FILE.read_bytes)))


def saved_cookie_rows() -> list[str]:
    """The cookies of the saved cookies.txt (see saved_cookies)."""
    return saved_cookies()[0]


def cookie_site(row: str) -> str:
    """The site a cookie belongs to, from its domain: "instagram.com" for .www.instagram.com, "bbc.co.uk" for
    .news.bbc.co.uk; an address like 192.168.1.20, or a name without dots, as it is. A guess, but close enough to
    tell a file's sites apart."""
    domain = row.split("\t", 1)[0]
    if domain.startswith(HTTPONLY):
        domain = domain[len(HTTPONLY):]
    domain = domain.strip().lstrip(".").lower()
    try:
        ipaddress.ip_address(domain.strip("[]"))
        return domain
    except ValueError:
        pass
    labels = domain.split(".")
    if len(labels) < 2:
        return domain
    country = len(labels[-1]) == 2 and labels[-1].isalpha()
    return ".".join(labels[-3:] if country and labels[-2] in _SECOND_LEVEL else labels[-2:])


def logged_in(rows) -> set[str]:
    """The sites of LOGIN_COOKIES these cookies (see cookie_row) look logged in to, as cookie_site names them
    ("instagram.com"). A cookie without a value counts for nothing, as when yt-dlp reads it."""
    names: dict[str, set] = {}
    for row in rows:
        fields = row.split("\t")
        if len(fields) == 7 and fields[5] and fields[6]:
            names.setdefault(cookie_site(row), set()).add(fields[5])
    return {domain for domains, need, one_of in LOGIN_COOKIES.values() for domain in domains
            if all(n in names.get(domain, ()) for n in need)
            and (not one_of or any(n in names.get(domain, ()) for n in one_of))}


def site_names(sites) -> list[str]:
    """The sites as the page names them, each name once: the ones the app knows first (YouTube, Instagram...), then
    the others (as "patreon.com") from A to Z."""
    order = list(dict.fromkeys(KNOWN_SITES.values()))
    names = {KNOWN_SITES.get(site, site) for site in sites if site}
    return sorted(names, key=lambda name: (order.index(name), "") if name in order else (len(order), name))


def _no_login(sites, logins) -> list[str]:
    """The names of the app's own sites among `sites` that none of `logins` (see logged_in) is a login for."""
    known = {KNOWN_SITES[site] for site in logins if site in KNOWN_SITES}
    return [name for name in site_names(site for site in sites if site in KNOWN_SITES) if name not in known]


def cookie_sites() -> tuple[list[str], int, list[str], bool]:
    """The names of the sites in the saved cookies.txt (at most SITES_SHOWN, see site_names), how many there are, the
    names of the app's own sites in it without a login (a file exported while logged out), and whether none of its
    lines is a cookie the app can use (a file an older version saved). The page asks often: the file is read again
    only when it changed."""
    global _sites_seen
    try:
        st = COOKIES_FILE.stat()
    except OSError:
        return [], 0, [], False
    key = (str(COOKIES_FILE), st.st_size, st.st_mtime_ns, st.st_ino)
    seen, (names, logged_out, unreadable) = _sites_seen
    if seen != key:
        try:
            rows, other = saved_cookies()
        except OSError:  # gone meanwhile, or Windows still won't let it be read: the next look reads it again
            return [], 0, [], False
        sites = {cookie_site(row) for row in rows}
        names, logged_out, unreadable = site_names(sites), _no_login(sites, logged_in(rows)), bool(other and not rows)
        _sites_seen = (key, (names, logged_out, unreadable))
    return names[:SITES_SHOWN], len(names), list(logged_out), unreadable


def add_cookies(rows: list[str]) -> dict:
    """Add an uploaded file's cookies (see cookie_row) to the saved ones. The saved cookies of the sites in the upload
    are replaced and the other sites' stay; but a site whose saved cookies are a login keeps them when the upload's
    aren't one (a file exported while logged out, or from another browser profile).

    Returns the names of the upload's sites (see site_names): {"added": not saved before, "replaced": saved before,
    "kept": saved before and kept as they were, "no_login": the app's own sites saved now without a login}. Raises
    OSError when the file can't be written; it is then left as it was."""
    global _sites_seen
    sites, logins = {cookie_site(row) for row in rows}, logged_in(rows)
    with _cookies_lock:
        try:
            saved = saved_cookie_rows()
        except FileNotFoundError:
            saved = []
        before = {cookie_site(row) for row in saved}
        kept = {site for site in sites & logged_in(saved) if site not in logins}
        gone = sites - kept
        _write_cookies([COOKIES_HEADER, *(row for row in saved if cookie_site(row) not in gone),
                        *(row for row in rows if cookie_site(row) in gone)])
        _sites_seen = (None, _SITES_UNKNOWN)
    replaced = site_names(gone & before)
    kept_names = [name for name in site_names(kept) if name not in replaced]
    # x.com and twitter.com are both X: a name already counted isn't counted again
    added = [name for name in site_names(gone - before) if name not in replaced and name not in kept_names]
    no_login = [name for name in _no_login(gone, logins) if name not in kept_names]
    return {"added": added, "replaced": replaced, "kept": kept_names, "no_login": no_login}


def remove_cookies() -> None:
    """Forget every saved login: Remove all in Settings. A copy left by a save cut short goes too."""
    global _sites_seen
    with _cookies_lock:
        try:
            _patiently(COOKIES_FILE.unlink)
        except FileNotFoundError:
            pass
        _sites_seen = (None, _SITES_UNKNOWN)
        _remove_cookie_copies()


def remove_cookie_copies() -> None:
    """When the app starts: delete the copies a save of cookies.txt cut short by the app closing left behind."""
    with _cookies_lock:
        _remove_cookie_copies()


def _remove_cookie_copies() -> None:
    try:
        copies = list(COOKIES_FILE.parent.glob(".cookies-*.tmp"))
    except OSError:
        return
    for copy in copies:
        try:
            copy.unlink()
        except OSError:  # Windows may hold it a moment: the next start tries again
            pass


def _write_cookies(lines: list[str]) -> None:
    """Replace cookies.txt in one step, never half written: a new file next to it (readable by this computer's user
    only, like a password), which then takes its place."""
    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cookies-", suffix=".tmp", dir=str(COOKIES_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
            f.flush()
            os.fsync(f.fileno())
        _patiently(lambda: os.replace(tmp, COOKIES_FILE))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _patiently(step, tries: int = 5):
    """Windows refuses to replace, remove or open a file for a moment while another thread (or a virus scanner) has
    it open: try again a few times."""
    for attempt in range(tries):
        try:
            return step()
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.1)
