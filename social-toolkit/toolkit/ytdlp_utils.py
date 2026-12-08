"""Shared yt-dlp setup: ffmpeg, the JavaScript runtime YouTube needs, cookies and proxy."""

from __future__ import annotations

import os
import shutil
import tempfile
from contextlib import contextmanager
from functools import lru_cache

import yt_dlp

from . import settings
from .errors import ToolkitError, friendly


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

    def warning(self, msg):
        self.warnings.append(str(msg))

    def error(self, msg):
        self.errors.append(str(msg))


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
    if deno := deno_path():
        opts["js_runtimes"] = {"deno": {"path": deno}}
    if s.get("proxy"):
        opts["proxy"] = s["proxy"]
    if cookies:
        if settings.COOKIES_FILE.exists():
            opts["cookiefile"] = str(settings.COOKIES_FILE)
        elif s.get("cookies_browser"):
            opts["cookiesfrombrowser"] = (s["cookies_browser"],)
    return opts


@contextmanager
def make_ydl(extra: dict | None = None, cookies: bool = True):
    """A YoutubeDL instance with the app's settings applied.

    yt-dlp writes cookies back to the cookie file when it closes, so each instance gets its own
    copy; this keeps parallel jobs from overwriting each other's copy of the user's cookies.txt.
    """
    opts = base_options(cookies=cookies)
    temp_cookie = None
    if "cookiefile" in opts:
        fd, temp_cookie = tempfile.mkstemp(prefix="cookies-", suffix=".txt", dir=settings.TEMP_DIR)
        os.close(fd)
        shutil.copyfile(opts["cookiefile"], temp_cookie)
        opts["cookiefile"] = temp_cookie
    if extra:
        opts.update(extra)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            yield ydl
    finally:
        if temp_cookie:
            try:
                os.remove(temp_cookie)
            except OSError:
                pass


def extract(url: str, extra: dict | None = None, download: bool = False) -> dict:
    """Run yt-dlp on one link and return its info dict, raising ToolkitError on failure."""
    try:
        with make_ydl(extra) as ydl:
            info = ydl.extract_info(url, download=download)
            return ydl.sanitize_info(info) if not download else info
    except yt_dlp.utils.DownloadError as exc:
        message, hint = friendly(exc)
        raise ToolkitError(message, hint) from exc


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
