"""Download videos (or just the audio) from any site yt-dlp supports."""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import quote

from yt_dlp.utils import sanitize_filename

from . import reddit, settings
from .errors import ToolkitError
from .jobs import JobCancelled
from .platforms import PLATFORM_NAMES, classify, ytdlp_url
from .ytdlp_utils import (LoginReadError, login_configured, login_words, open_link, platform_from_info, sent_login,
                          site_options, skipped_for_login)

# Each preset: (format, format_sort, audio_codec_or_None)
# H.264 MP4 is preferred because it opens everywhere (Windows, Mac, CapCut, Premiere, phones).
QUALITY_PRESETS = {
    "best": ("bv*+ba/b", ["vcodec:h264", "res", "acodec:aac"], None),
    "max": ("bv*+ba/b", [], None),
    "1080": ("bv*+ba/b", ["res:1080", "vcodec:h264", "acodec:aac"], None),
    "720": ("bv*+ba/b", ["res:720", "vcodec:h264", "acodec:aac"], None),
    "480": ("bv*+ba/b", ["res:480", "vcodec:h264", "acodec:aac"], None),
    "mp3": ("ba/b", [], "mp3"),
    "m4a": ("ba[ext=m4a]/ba/b", [], "m4a"),
}
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
SLIDESHOW_NOTE = "This TikTok is a photo slideshow, so only its sound was saved."


def _human_size(n: float | None) -> str:
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _eta(seconds) -> str:
    if not seconds:
        return ""
    seconds = int(seconds)
    return f"{seconds // 60}m {seconds % 60:02d}s left" if seconds >= 60 else f"{seconds}s left"


def file_entry(path: str, base: Path) -> dict:
    p = Path(path)
    rel = p.resolve().relative_to(base.resolve()).as_posix()
    return {
        "name": p.name,
        "path": rel,
        "size": p.stat().st_size if p.exists() else None,
        "url": "/api/files/" + quote(rel),
        "kind": "image" if p.suffix.lower() in IMAGE_EXTS else
                "audio" if p.suffix.lower() in (".mp3", ".m4a", ".opus", ".ogg", ".wav", ".aac") else "video",
    }


def split_stream(d: dict) -> bool:
    """Whether a progress hook's file is the video or the audio half of a download joined afterwards.

    yt-dlp names only those halves <name>.f<format_id>.<ext>. The codecs can't tell: a link that has only a
    silent video, or only the sound, downloads that one stream as a single file.
    """
    format_id = (d.get("info_dict") or {}).get("format_id")
    return bool(format_id) and os.path.splitext(d.get("filename") or "")[0].endswith(f".f{format_id}")


def stream_share(d: dict) -> tuple[str, float, float]:
    """What a progress hook's file is ("video" or "audio") and its stretch of the bar (start, span).

    The two halves of a split download come one after the other, so each gets its own stretch.
    """
    part = "audio" if (d.get("info_dict") or {}).get("vcodec") == "none" else "video"
    if not split_stream(d):
        return part, 0.02, 0.93
    return part, *((0.87, 0.08) if part == "audio" else (0.02, 0.85))


def _videos(count: int) -> str:
    return f"{count} video" + ("" if count == 1 else "s")


# One video of a whole playlist or profile that yt-dlp skipped (and logged): "ERROR: [site] <id>: <reason>".
_SKIPPED_ENTRY = re.compile(r"(?:ERROR:\s*)?\[([\w:]+)\]\s+([\w-]+):\s*(.*)", re.I | re.S)
# Errors about a playlist, channel or profile page itself (youtube:tab, tiktok:user…) are never a skipped video.
_PAGE_EXTRACTOR = re.compile(r":tab$|playlist|user|channel", re.I)
# A skip a login could fix, on any site ("login required", "Log in for access", "rate-limit reached or login…").
_LOGIN_REASON = re.compile(r"--cookies|sign in|members.only|join this channel|login required|log ?in (?:to|for)|"
                           r"private video|rate.?limit|captcha", re.I)


def _skipped(ydl, info, login_ids: list[str]) -> list[tuple[str, bool]]:
    """(id, a login could help) for each video a whole-playlist download skipped and logged, each id once."""
    seen, out = set(login_ids), []
    own_id = (info or {}).get("id")  # an error about the playlist page itself isn't a skipped video
    for error in getattr(ydl.params.get("logger"), "errors", None) or []:
        found = _SKIPPED_ENTRY.match(error.strip())
        if not found or _PAGE_EXTRACTOR.search(found.group(1)) or found.group(2) in seen or found.group(2) == own_id:
            continue
        seen.add(found.group(2))
        out.append((found.group(2), bool(_LOGIN_REASON.search(found.group(3)))))
    return out


def skipped_other(ydl, info, login_ids: list[str]) -> list[str]:
    """The videos a whole-playlist download skipped for other reasons than a login (deleted, private, blocked
    in the user's country, not out yet). The YouTube login ones are counted by skipped_for_login."""
    return [vid for vid, login in _skipped(ydl, info, login_ids) if not login]


def skipped_needing_login(ydl, info, login_ids: list[str]) -> list[str]:
    """The videos a whole-playlist download skipped because the site wanted a login (any site)."""
    return [vid for vid, login in _skipped(ydl, info, login_ids) if login]


def skipped_note(ids: list[str], youtube: bool) -> str:
    """A plain note on the videos skipped_other found. YouTube ones are named (up to 3) as links the user can
    open; other sites' bare ids wouldn't help."""
    names = ""
    if youtube:
        more = f" and {len(ids) - 3} more" if len(ids) > 3 else ""
        names = ": " + ", ".join(f"youtu.be/{i}" for i in ids[:3]) + more
    return (f"Skipped {_videos(len(ids))} that couldn't be downloaded (deleted, private, not out yet or not "
            f"available in your country){names}.")


def _download_with_login(job, ids: list[str], extra: dict, notes: list[str]) -> None:
    """Get, with the login, the videos of a YouTube playlist that YouTube wanted a login for.

    A whole playlist goes without the login (see cookie_order), and yt-dlp skips the videos that need one.
    """
    single = {**extra, "noplaylist": True, "ignoreerrors": False}
    job.update(stage=f"Downloading {_videos(len(ids))} with your login…")
    failed = 0
    for index, video_id in enumerate(ids):
        job.check_cancel()
        try:
            with open_link(f"https://www.youtube.com/watch?v={video_id}", single, download=True, order=[True]):
                pass
        except LoginReadError:
            notes.append(f"Skipped {_videos(len(ids) - index)} that YouTube wanted a login for, because your "
                         f"{login_words()} couldn't be read. Press Check login in Settings to see why.")
            break
        except ToolkitError:
            failed += 1
    if failed:
        notes.append(f"Skipped {_videos(failed)} that YouTube wouldn't give even with your login.")


def _reddit_playlist_download(job, url: str, extra: dict, notes: list, done, error: ToolkitError):
    """yt-dlp couldn't read a Reddit post: download its video from the video's own playlist instead, found
    through the app's Reddit connection (gallery-dl's way since its issue 8657). Returns (ydl, info), or raises
    the first error when this doesn't work either."""
    try:
        post = reddit.fetch_thread(url, 0, job=job)["post"]
    except JobCancelled:
        raise
    except ToolkitError:
        raise error from None
    playlists = reddit.video_playlists(post)
    if not playlists:  # never the fallback_url file, which has no sound
        raise error
    job.update(stage="Downloading the video straight from Reddit's video server…")
    author = post.get("author") or "Unknown"
    name = sanitize_filename(f"{author[:50]} - {(post.get('title') or 'Reddit video')[:90]} [{post.get('id')}]")
    options = {**extra, **site_options(playlists[0]), "outtmpl": {"default": name.replace("%", "%%") + ".%(ext)s"}}
    try:
        with open_link(playlists[0], options, download=True, notes=notes, done=done) as (ydl, info):
            pass
    except ToolkitError:
        raise error from None
    info = {**(info or {}), "title": post.get("title"), "uploader": f"u/{author}", "channel": None,
            "thumbnail": post.get("thumbnail"), "duration": post.get("video_duration")}
    return ydl, info


def run(job) -> dict:
    opts = job.options or {}
    quality = opts.get("quality") or "best"
    if quality not in QUALITY_PRESETS:
        quality = "best"
    fmt, sort, audio_codec = QUALITY_PRESETS[quality]
    allow_playlist = bool(opts.get("allow_playlist"))
    try:
        max_items = max(1, min(int(opts.get("max_items") or 25), 500))
    except (TypeError, ValueError):
        max_items = 25

    link = classify(job.url)
    if link.platform in ("instagram", "facebook") and link.kind == "channel":  # yt-dlp can't list these
        raise ToolkitError(
            f"Whole {link.platform_name} profiles can't be downloaded in one go.",
            "Open the profile in the Analytics tab, tick the posts you want and press \"Download selected\"."
            if link.platform == "instagram" else "Paste links to the single videos or reels you want.")
    if link.kind in ("channel", "playlist", "subreddit", "reddit_user") and not allow_playlist:
        raise ToolkitError(
            "That's a channel, profile or playlist link.",
            "Tick \"Allow whole playlists / profiles\" to download several videos from it, or paste links to "
            "single videos.")

    out_dir = settings.download_dir()
    settings.ensure_dirs()
    finished: list[str] = []
    state = {"item": 0, "title": ""}
    # YouTube allows a guest about 300 videos an hour, then blocks for up to an hour: pause between videos.
    paced = allow_playlist and link.platform == "youtube"

    def progress_hook(d):
        job.check_cancel()
        info = d.get("info_dict") or {}
        index = info.get("playlist_index")
        prefix = f"Video {index}: " if allow_playlist and index else ""
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            part, start, span = stream_share(d)
            bits = [f"{prefix}Downloading {part}"]
            if total:
                frac = min(done / total, 1.0)
                bits[0] += f"… {int(frac * 100)}%"
                bits.append(f"{_human_size(done)} of {_human_size(total)}")
                if not allow_playlist:
                    job.update(start + span * frac)
            else:
                bits[0] += "…"
                if done:
                    bits.append(_human_size(done))
            if d.get("speed"):
                bits.append(f"{_human_size(d['speed'])}/s")
            if d.get("eta"):
                bits.append(_eta(d["eta"]))
            job.update(stage=" · ".join(bits))
        elif d.get("status") == "finished":
            job.update(stage=f"{prefix}Finishing…")

    def pp_hook(d):
        job.check_cancel()
        if d.get("status") == "started":
            name = d.get("postprocessor") or ""
            label = {"Merger": "Joining video and audio…", "ExtractAudio": "Converting audio…",
                     "FFmpegThumbnailsConvertor": "Saving thumbnail…"}.get(name, "Processing…")
            job.update(stage=label)

    def done_hook(filename):
        finished.append(filename)
        if allow_playlist:
            state["item"] += 1
            stage = f"Downloaded {state['item']} file(s)…"
            if paced:
                stage += " pausing a few seconds between videos so YouTube doesn't block this computer"
            job.update(min(0.98, state["item"] / max_items), stage)

    extra = {
        "format": fmt,
        "outtmpl": {"default": "%(uploader,channel,creator,uploader_id|Unknown).50B - %(title).90B [%(id)s].%(ext)s"},
        "paths": {"home": str(out_dir), "temp": str(settings.TEMP_DIR)},
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [pp_hook],
        "post_hooks": [done_hook],
        "noplaylist": not allow_playlist,
        "overwrites": False,
        "continuedl": True,
        "ignoreerrors": "only_download" if allow_playlist else False,
        "postprocessors": [],
    }
    if sort:
        extra["format_sort"] = sort
    if audio_codec:
        extra["postprocessors"].append({"key": "FFmpegExtractAudio", "preferredcodec": audio_codec,
                                        "preferredquality": "192"})
    else:
        extra["merge_output_format"] = "mp4"
    if allow_playlist:
        extra["playlistend"] = max_items
    if paced:  # yt-dlp's advice for many YouTube videos: 5-10 s between downloads
        extra.update(sleep_interval_requests=0.75, sleep_interval=5, max_sleep_interval=10)
    if opts.get("thumbnail"):
        extra["writethumbnail"] = True
        extra["postprocessors"].append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})

    job.update(0.01, "Reading the page…")
    notes: list[str] = []
    url = ytdlp_url(job.url, settings.load().get("proxy") or "")  # TikTok slideshows, Reddit share links
    extra.update(site_options(url))

    def got_something(ydl, info) -> bool:
        # With whole playlists allowed, yt-dlp logs errors instead of raising; open_link shows the last one.
        return bool(finished) or (info is not None and not ydl.params["logger"].errors)

    try:
        with open_link(url, extra, download=True, notes=notes, done=got_something) as (ydl, info):
            skipped = skipped_for_login(ydl) if allow_playlist and link.platform == "youtube" else []
            others = skipped_other(ydl, info, skipped) if allow_playlist else []
            need_login = (skipped_needing_login(ydl, info, skipped)
                          if allow_playlist and link.platform != "youtube" else [])
    except ToolkitError as exc:
        target = classify(url)
        if not (target.platform == "reddit" and target.kind == "post"):
            raise
        ydl, info = _reddit_playlist_download(job, url, extra, notes, got_something, exc)
        skipped, others, need_login = [], [], []
    if skipped:
        if sent_login(ydl):
            notes.append(f"Skipped {_videos(len(skipped))} that YouTube wouldn't give even with your login.")
        elif login_configured():
            _download_with_login(job, skipped, extra, notes)
        else:
            notes.append(f"Skipped {_videos(len(skipped))} that YouTube wanted a login for. To get "
                         f"{'it' if len(skipped) == 1 else 'them'}, set your browser login in Settings and try again.")
    if need_login:
        them = "it" if len(need_login) == 1 else "them"
        notes.append(f"Skipped {_videos(len(need_login))} that wouldn't download even with your login. Press "
                     "Check login in Settings to see if it still works." if login_configured() else
                     f"Skipped {_videos(len(need_login))} that the site wanted a login for. To get {them}, set "
                     "your browser login in Settings and try again.")
    if others:
        notes.append(skipped_note(others, link.platform == "youtube"))

    files, seen = [], set()
    for path in finished:
        if not path or not os.path.exists(path) or path in seen:
            continue
        seen.add(path)
        files.append(file_entry(path, out_dir))
        stem = os.path.splitext(path)[0]
        for ext in IMAGE_EXTS:
            thumb = stem + ext
            if os.path.exists(thumb) and thumb not in seen:
                seen.add(thumb)
                files.append(file_entry(thumb, out_dir))
    if not files:
        raise ToolkitError("The download finished but no file was saved.",
                           "The video may be private, a photo post, or blocked in your country.")
    info = info or {}
    platform = platform_from_info(info, link.platform)
    media = [f for f in files if f["kind"] != "image"]
    if platform == "tiktok" and not audio_codec and media and all(f["kind"] == "audio" for f in media):
        notes.append(SLIDESHOW_NOTE)
    return {
        "url": job.url,
        "platform": platform,
        "platform_name": PLATFORM_NAMES.get(platform, "Web"),
        "title": info.get("title") or files[0]["name"],
        "author": info.get("uploader") or info.get("channel"),
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "quality": quality,
        "folder": str(out_dir),
        "files": files,
        "notes": notes,
    }
