"""Get a transcript for any supported link.

Order of attempts:
  YouTube  -> YouTube's caption tracks -> captions via yt-dlp -> AI transcription of the audio
  Reddit   -> post text + top comments (+ AI/captions transcript if the post is a video)
  Others   -> the site's own captions (TikTok often has them) -> AI transcription of the audio
"""

from __future__ import annotations

import os
import shutil
import tempfile

import requests
import yt_dlp

from . import captions, reddit, settings, uploads, whisper_engine
from .errors import ToolkitError, friendly
from .jobs import JobCancelled
from .platforms import BROWSER_UA, PLATFORM_NAMES, classify
from .ytdlp_utils import first_media_entry, make_ydl, meta_from_info, platform_from_info

PROFILE_KINDS = ("channel", "playlist", "subreddit", "reddit_user")


class NoCaptions(Exception):
    pass


def run(job) -> dict:
    opts = job.options or {}
    lang = (opts.get("language") or settings.load()["transcript_language"] or "en").lower()
    translate = bool(opts.get("translate"))
    force_ai = bool(opts.get("force_ai"))
    if opts.get("upload_id"):
        return file_transcript(job, opts["upload_id"], translate, lang)
    link = classify(job.url)

    if link.kind in PROFILE_KINDS:
        raise ToolkitError(
            "That's a channel or profile link, not a single video.",
            "Paste a link to one video or post. For many videos at once, open the channel in the Analytics "
            "tab, tick the videos you want and press \"Transcribe selected\".")

    if link.platform == "reddit":
        return reddit_transcript(job, job.url, opts, lang, translate, force_ai)

    if link.platform == "youtube" and link.kind == "video" and not force_ai:
        try:
            return youtube_captions(job, job.url, link.id, lang, translate)
        except JobCancelled:
            raise
        except NoCaptions:
            note = "This video has no YouTube captions, so it was transcribed another way."
        except Exception as exc:  # noqa: BLE001 - fall back to yt-dlp / AI
            name = type(exc).__name__
            if name in ("RequestBlocked", "IpBlocked"):
                note = "YouTube blocked the caption request from your network, so a backup method was used."
            else:
                note = "YouTube's caption service didn't work for this video, so a backup method was used."
        result = media_transcript(job, job.url, lang, translate, False, "youtube")
        result["notes"].insert(0, note)
        return result

    return media_transcript(job, job.url, lang, translate, force_ai, link.platform)


def build_result(url, platform, meta, segments, source, language, notes=None, extra=None, text=None) -> dict:
    text = text if text is not None else captions.to_plain_text(segments)
    duration = meta.get("duration") or (segments[-1]["end"] if segments else None)
    return {
        "url": url,
        "platform": platform,
        "platform_name": PLATFORM_NAMES.get(platform, "Web"),
        "title": meta.get("title") or "Untitled",
        "author": meta.get("author"),
        "author_url": meta.get("author_url"),
        "thumbnail": meta.get("thumbnail"),
        "timestamp": meta.get("timestamp"),
        "duration": duration,
        "views": meta.get("views"),
        "likes": meta.get("likes"),
        "comments": meta.get("comments"),
        "language": language,
        "source": source,
        "segments": segments,
        "text": text,
        "stats": captions.text_stats(text, duration),
        "notes": notes or [],
        "extra": extra or {},
    }


# --------------------------------------------------------------------------- YouTube captions

def youtube_oembed(video_id: str) -> dict:
    proxy = settings.load().get("proxy")
    try:
        r = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            headers={"User-Agent": BROWSER_UA},
            timeout=10,
            proxies={"http": proxy, "https": proxy} if proxy else None,
        )
        if r.ok:
            d = r.json()
            return {"title": d.get("title"), "author": d.get("author_name"), "author_url": d.get("author_url"),
                    "thumbnail": d.get("thumbnail_url")}
    except (requests.RequestException, ValueError):
        pass
    return {"title": f"YouTube video {video_id}", "thumbnail": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}


def youtube_captions(job, url: str, video_id: str, lang: str, translate: bool) -> dict:
    from youtube_transcript_api import NoTranscriptFound, TranscriptsDisabled, YouTubeTranscriptApi
    from youtube_transcript_api.proxies import GenericProxyConfig

    job.update(0.1, "Fetching YouTube captions…")
    proxy = settings.load().get("proxy")
    api = YouTubeTranscriptApi(proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy) if proxy else None)
    try:
        available = list(api.list(video_id))
    except (TranscriptsDisabled, NoTranscriptFound) as exc:
        raise NoCaptions() from exc
    if not available:
        raise NoCaptions()
    job.check_cancel()

    def wanted(t):
        return captions.lang_matches(t.language_code, lang)

    pick = next((t for t in available if not t.is_generated and wanted(t)), None) \
        or next((t for t in available if t.is_generated and wanted(t)), None)
    translated = False
    if pick is None:
        # Nothing in the wanted language: take the spoken-language track, translating it if asked.
        spoken = next((t for t in available if t.is_generated), None)
        base = spoken or available[0]
        if spoken:  # the creator's own captions in the spoken language are better than the auto ones
            code = spoken.language_code.split("-")[0].lower()
            base = next((t for t in available if not t.is_generated
                         and t.language_code.split("-")[0].lower() == code), spoken)
        pick = base
        if translate and base.is_translatable and any(
                tl.language_code == lang for tl in base.translation_languages):
            pick = base.translate(lang)
            translated = True

    job.update(0.5, "Downloading captions…")
    fetched = pick.fetch()
    raw = [{"start": s.start, "end": s.start + s.duration, "text": s.text} for s in fetched.snippets]
    segments = captions.clean_segments(raw)
    if not segments:
        raise NoCaptions()
    job.update(0.85, "Getting video details…")
    meta = youtube_oembed(video_id)
    source = "YouTube captions " + ("(auto-generated)" if fetched.is_generated else "(added by the creator)")
    if translated:
        source += ", translated by YouTube"
    notes = []
    if not translated and not captions.lang_matches(fetched.language_code, lang):
        notes.append(f"No captions in your language; showing the original ({fetched.language}).")
    result = build_result(url, "youtube", meta, segments, source, fetched.language_code, notes)
    result["sound_tags"] = captions.sound_tags(raw)  # [Music] and the like, for describing the video
    return result


# --------------------------------------------------------------------------- captions from yt-dlp

_SUB_EXT_ORDER = ("json3", "vtt", "srt", "json")
_SKIP_SUB_LANGS = {"live_chat", "danmaku", "rechat", "comments"}


def _is_hls(track: dict) -> bool:
    return str(track.get("protocol") or "").startswith("m3u8") or ".m3u8" in str(track.get("url") or "").split("?")[0]


def _best_format(tracks: list[dict]) -> dict | None:
    # A caption track can be a plain file or an HLS playlist of pieces (Reddit, X); plain files first.
    for hls in (False, True):
        for ext in _SUB_EXT_ORDER:
            for t in tracks:
                if (t.get("ext") or "").lower() == ext and (t.get("url") or t.get("data")) and _is_hls(t) == hls:
                    return t
    return None


def read_track(ydl, track: dict, workdir: str) -> str:
    """The text of a caption track; HLS tracks are downloaded and joined by yt-dlp."""
    if track.get("data"):
        return track["data"]
    if _is_hls(track):
        folder = os.path.join(workdir, "captions")  # kept out of workdir itself, where the audio goes
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "captions." + (track.get("ext") or "vtt"))
        info = {**track, "protocol": track.get("protocol") or "m3u8_native"}
        info.setdefault("http_headers", {})
        ydl.dl(path, info, subtitle=True)
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    return ydl.urlopen(track["url"]).read().decode("utf-8", "replace")


def pick_subtitle(info: dict, lang: str, translate: bool):
    """Choose the best caption track. Returns (track, language_code, 'manual'|'auto') or None."""
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if v and k not in _SKIP_SUB_LANGS}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v and k not in _SKIP_SUB_LANGS}

    def first(tracks: dict, test, kind):
        for code, lst in tracks.items():
            if test(code) and (fmt := _best_format(lst)):
                return fmt, code, kind
        return None

    def same_lang(code):
        return captions.lang_matches(code, lang)

    def orig_same_lang(code):
        return code.lower().endswith("-orig") and same_lang(code)

    def orig_any(code):
        return code.lower().endswith("-orig")

    def any_code(code):
        return True

    # The spoken language, from the auto track YouTube marks as the original (es-orig)
    spoken = [c[:-5] for c in auto if c.lower().endswith("-orig")]

    def manual_spoken(code):
        return any(captions.lang_matches(code, s.split("-")[0]) for s in spoken)

    return (first(manual, same_lang, "manual")
            or first(auto, orig_same_lang, "auto")
            or (None if translate else first(manual, manual_spoken, "manual") or first(auto, orig_any, "auto"))
            or first(auto, lambda c: same_lang(c) and not c.lower().endswith("-orig"), "auto")
            or first(manual, any_code, "manual")
            or first(auto, orig_any, "auto")
            or first(auto, any_code, "auto"))


def refuse_live(entry: dict, doing: str) -> None:
    """A stream that is still live would be recorded until it ends, which may be never."""
    if entry.get("is_live") or entry.get("live_status") in ("is_live", "is_upcoming"):
        raise ToolkitError(f"This is a live stream, so it can't be {doing} yet.",
                           "Try again after the stream has ended.")


def _downloaded_file(workdir: str) -> str | None:
    files = []
    for name in os.listdir(workdir):
        path = os.path.join(workdir, name)
        if os.path.isfile(path) and not name.endswith((".part", ".ytdl", ".txt", ".json")):
            files.append(path)
    return max(files, key=os.path.getsize) if files else None


def media_transcript(job, url: str, lang: str, translate: bool, force_ai: bool, platform: str,
                     progress=(0.0, 1.0)) -> dict:
    lo, hi = progress

    def at(x: float) -> float:
        return lo + (hi - lo) * x

    job.update(at(0.03), "Reading the video page…")
    settings.ensure_dirs()
    workdir = tempfile.mkdtemp(prefix="media-", dir=settings.TEMP_DIR)

    def hook(d):
        job.check_cancel()
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                frac = min((d.get("downloaded_bytes") or 0) / total, 1.0)
                job.update(at(0.05 + 0.25 * frac), f"Downloading audio… {int(frac * 100)}%")
            else:
                job.update(stage="Downloading audio…")

    extra = {
        "format": "bestaudio/best",
        "outtmpl": {"default": "media.%(ext)s"},
        "paths": {"home": workdir, "temp": workdir},
        "progress_hooks": [hook],
        "overwrites": True,
    }
    try:
        with make_ydl(extra) as ydl:
            try:
                info = ydl.extract_info(url, download=False)
            except yt_dlp.utils.DownloadError as exc:
                raise ToolkitError(*friendly(exc)) from exc
            job.check_cancel()
            entry = first_media_entry(info)
            meta = meta_from_info(entry)
            platform = platform_from_info(entry, platform)
            notes = []
            if len([e for e in (info.get("entries") or []) if e]) > 1:
                notes.append("This post has several videos; the first one was transcribed.")

            if not force_ai:
                picked = pick_subtitle(entry, lang, translate)
                if picked:
                    track, code, kind = picked
                    job.update(at(0.2), "Downloading captions…")
                    try:
                        raw = read_track(ydl, track, workdir)
                        segments = captions.clean_segments(captions.parse_any(raw, track.get("ext")))
                    except Exception:  # noqa: BLE001 - fall through to AI transcription
                        segments = []
                    if segments:
                        name = PLATFORM_NAMES.get(platform, "Site")
                        source = f"{name} captions" + (" (auto-generated)" if kind == "auto" else "")
                        if not captions.lang_matches(code, lang) and not code.lower().endswith("-orig"):
                            notes.append(f"Captions are in '{code}'.")
                        return build_result(url, platform, meta, segments, source, code.replace("-orig", ""), notes)

            refuse_live(entry, "transcribed")  # captions of a live stream are fine; recording it is not
            job.update(at(0.05), "No captions here, downloading the audio for AI transcription…")
            try:
                ydl.process_ie_result(ydl.sanitize_info(entry, True), download=True)
            except JobCancelled:
                raise
            except yt_dlp.utils.YoutubeDLError as exc:
                if not entry.get("webpage_url"):
                    raise ToolkitError(*friendly(exc)) from exc
                ydl.params["playlist_items"] = "1"  # a post with several videos: only the first, as noted
                try:
                    ydl.extract_info(entry["webpage_url"], download=True)
                except yt_dlp.utils.DownloadError as exc2:
                    raise ToolkitError(*friendly(exc2)) from exc2

        audio = _downloaded_file(workdir)
        if not audio:
            raise ToolkitError("The audio couldn't be downloaded from this link.")
        result = whisper_engine.transcribe(audio, job=job, translate=translate, progress_range=(at(0.32), at(0.98)),
                                           target_lang=lang)
        notes += result.get("notes") or []
        segments = captions.clean_segments(result["segments"])
        if not segments:
            raise ToolkitError("No speech was found in this video.", "It may only contain music or no talking.")
        meta["duration"] = meta.get("duration") or result.get("duration")
        return build_result(url, platform, meta, segments, result["engine"], result.get("language"), notes)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# --------------------------------------------------------------------------- a file from this computer

def file_transcript(job, upload_id: str, translate: bool, lang: str = "en") -> dict:
    from .frames import probe  # imported here: frames needs ffmpeg only when a file is used

    path = uploads.path_for(upload_id)
    if not path:
        raise ToolkitError("The uploaded file isn't there any more.", "Choose the file again.")
    job.update(0.03, "Reading the file…")
    info = probe(str(path))
    if not info["has_audio"]:
        raise ToolkitError("This file has no sound, so there's nothing to transcribe.")
    result = whisper_engine.transcribe(str(path), job=job, translate=translate, progress_range=(0.05, 0.98),
                                       target_lang=lang)
    segments = captions.clean_segments(result["segments"])
    if not segments:
        raise ToolkitError("No speech was found in this file.", "It may only contain music or no talking.")
    meta = {"title": path.stem, "duration": info["duration"] or result.get("duration")}
    out = build_result(None, "upload", meta, segments, result["engine"], result.get("language"),
                       list(result.get("notes") or []))
    uploads.remove(upload_id)
    return out


# --------------------------------------------------------------------------- Reddit

def reddit_transcript(job, url: str, opts: dict, lang: str, translate: bool, force_ai: bool) -> dict:
    job.update(0.05, "Fetching the Reddit post…")
    try:
        limit = max(0, min(int(opts.get("reddit_comments", 20)), 100))
    except (TypeError, ValueError):
        limit = 20
    thread = reddit.fetch_thread(url, comment_limit=limit)
    post = thread["post"]
    text = reddit.thread_to_text(thread)
    segments, notes, duration, video_text = [], [], None, ""
    source = "Reddit post" + (" + top comments" if thread["comments"] else "")
    if post["is_video"]:
        try:
            video = media_transcript(job, post["permalink"], lang, translate, force_ai, "reddit", progress=(0.15, 1.0))
            video_text = video["text"]
            text += "\n\n──────── Video transcript ────────\n\n" + video_text
            segments, duration = video["segments"], video["duration"]
            source += " + video (" + video["source"] + ")"
        except JobCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - the post text is still useful
            message, _ = friendly(exc)
            notes.append(f"The video in this post couldn't be transcribed: {message}")
    meta = {
        "title": post["title"],
        "author": f"u/{post['author']}" if post.get("author") else None,
        "author_url": f"https://www.reddit.com/user/{post['author']}/" if post.get("author") else None,
        "thumbnail": post.get("thumbnail"),
        "timestamp": post.get("created"),
        "duration": duration,
        "likes": post.get("score"),
        "comments": post.get("num_comments"),
    }
    result = build_result(url, "reddit", meta, segments, source, None, notes, text=text,
                          extra={"subreddit": post.get("subreddit")})
    result["stats"]["post_words"] = captions.count_words(post["title"] + "\n" + post["body"])
    # Speaking pace is about the video alone, not the post and comments around it.
    result["stats"]["wpm"] = captions.text_stats(video_text, duration)["wpm"] if segments else None
    return result
