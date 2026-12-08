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
from yt_dlp.networking import Request

from . import captions, reddit, settings, uploads, whisper_engine
from .errors import ToolkitError, friendly
from .jobs import JobCancelled
from .platforms import BROWSER_UA, PLATFORM_NAMES, classify, ytdlp_url
from .ytdlp_utils import first_media_entry, meta_from_info, open_link, platform_from_info, site_options

PROFILE_KINDS = ("channel", "playlist", "subreddit", "reddit_user")
NO_AUDIO_MESSAGE = "The audio couldn't be downloaded from this link."


class NoCaptions(Exception):
    pass


class TranslationRefused(Exception):
    """YouTube wouldn't hand over its translated captions (it limits them far more than the originals)."""


def _is_english(lang: str) -> bool:
    return lang.split("-")[0].lower() == "en"


def original_language_note(language: str) -> str:
    return (f"YouTube wouldn't translate the captions right now (it limits translated captions heavily), so "
            f"they're in the original language ({language}). AI transcription can only translate into English.")


class _TimeoutSession(requests.Session):
    """youtube-transcript-api sends its requests without a time limit; a stalled connection would hang the job."""

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (10, 30))
        return super().request(method, url, **kwargs)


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
        except TranslationRefused:
            note = "YouTube wouldn't translate the captions, so the audio was translated into English by AI."
        except Exception as exc:  # noqa: BLE001 - fall back to yt-dlp / AI
            name = type(exc).__name__
            if name in ("RequestBlocked", "IpBlocked"):
                note = "YouTube blocked the caption request from your network, so a backup method was used."
            else:
                note = "YouTube's caption service didn't work for this video, so a backup method was used."
        result = media_transcript(job, job.url, lang, translate, False, "youtube")
        if note.endswith("by AI.") and "captions" in result["source"].lower():
            note = "YouTube's caption service wouldn't translate the captions, so they were fetched another way."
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
    # A new session each time: the library's client isn't thread-safe, and jobs run side by side.
    api = YouTubeTranscriptApi(proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy) if proxy else None,
                               http_client=_TimeoutSession())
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
    refused_note = None
    try:
        fetched = pick.fetch()
    except Exception as exc:  # noqa: BLE001 - YouTube refuses translated captions far more often (HTTP 429)
        if not translated:
            raise
        if _is_english(lang):  # AI transcription can translate the audio into English instead
            raise TranslationRefused() from exc
        fetched = base.fetch()  # the original language isn't limited the same way
        translated = False
        refused_note = original_language_note(fetched.language)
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
    if refused_note:
        notes.append(refused_note)
    elif not translated and not captions.lang_matches(fetched.language_code, lang):
        notes.append(f"No captions in your language; showing the original ({fetched.language}).")
    result = build_result(url, "youtube", meta, segments, source, fetched.language_code, notes)
    result["sound_tags"] = captions.sound_tags(raw)  # [Music] and the like, for describing the video
    return result


# --------------------------------------------------------------------------- captions from yt-dlp

_SUB_EXT_ORDER = ("json3", "vtt", "srt", "json")
_SKIP_SUB_LANGS = {"live_chat", "danmaku", "rechat", "comments"}
_CAPTION_EXTS = ("json3", "vtt", "srv1", "srv2", "srv3", "ttml", "srt", "json")


def is_caption_download(d: dict) -> bool:
    """True when a yt-dlp progress report is about a caption file, not the video or its sound."""
    return ((d.get("info_dict") or {}).get("ext") or "").lower() in _CAPTION_EXTS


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


def read_track(ydl, track: dict, workdir: str, entry: dict | None = None) -> str:
    """The text of a caption track, fetched the way yt-dlp itself does.

    That means the video's own headers and, for YouTube, a browser-like connection (yt-dlp's fix for YouTube
    answering caption requests with "too many requests"). HLS tracks are downloaded and joined by yt-dlp.
    """
    if track.get("data"):
        return track["data"]
    headers = track.get("http_headers") or (entry or {}).get("http_headers")
    info = {**track, "http_headers": headers}  # None: yt-dlp fills in its usual ones
    hls = _is_hls(track)
    if hls:
        info["protocol"] = track.get("protocol") or "m3u8_native"
    folder = os.path.join(workdir, "captions")  # kept out of workdir itself, where the audio goes
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "captions." + (track.get("ext") or "vtt"))
    try:
        if os.path.exists(path):  # yt-dlp would take an old file for this one, already downloaded
            os.remove(path)
        ydl.dl(path, info, subtitle=True)
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except JobCancelled:
        raise
    except Exception:  # noqa: BLE001 - the browser-like connection fails on some networks (yt-dlp issue 18198)
        if hls:
            raise
    return ydl.urlopen(Request(track["url"], headers=headers or {})).read().decode("utf-8", "replace")


def _read_segments(ydl, track: dict, workdir: str, entry: dict) -> list[dict]:
    """A caption track as clean segments; [] when it can't be read."""
    try:
        raw = read_track(ydl, track, workdir, entry)
        return captions.clean_segments(captions.parse_any(raw, track.get("ext")))
    except JobCancelled:
        raise
    except Exception:  # noqa: BLE001 - the caller falls back to AI transcription
        return []


def _caption_tracks(info: dict) -> tuple[dict, dict]:
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if v and k not in _SKIP_SUB_LANGS}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v and k not in _SKIP_SUB_LANGS}
    return manual, auto


def _first_track(tracks: dict, test, kind):
    for code, lst in tracks.items():
        if test(code) and (fmt := _best_format(lst)):
            return fmt, code, kind
    return None


def _spoken_languages(auto: dict) -> list[str]:
    """The spoken language, from the auto track YouTube marks as the original (es-orig)."""
    return [c[:-5] for c in auto if c.lower().endswith("-orig")]


def pick_original(info: dict):
    """The captions in the spoken language (the creator's own first), untranslated; like pick_subtitle."""
    manual, auto = _caption_tracks(info)
    spoken = _spoken_languages(auto)
    return (_first_track(manual, lambda c: any(captions.lang_matches(c, s.split("-")[0]) for s in spoken), "manual")
            or _first_track(auto, lambda c: c.lower().endswith("-orig"), "auto"))


def pick_subtitle(info: dict, lang: str, translate: bool):
    """Choose the best caption track. Returns (track, language_code, 'manual'|'auto') or None."""
    manual, auto = _caption_tracks(info)
    first = _first_track

    def same_lang(code):
        return captions.lang_matches(code, lang)

    def orig_same_lang(code):
        return code.lower().endswith("-orig") and same_lang(code)

    def orig_any(code):
        return code.lower().endswith("-orig")

    def any_code(code):
        return True

    spoken = _spoken_languages(auto)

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
        if is_caption_download(d):
            return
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
        **site_options(url),
    }
    notes: list[str] = []
    try:
        # The link the user gave stays the result's link; yt-dlp may need another form of it.
        with open_link(ytdlp_url(url, settings.load().get("proxy") or ""), extra, notes=notes) as (ydl, info):
            job.check_cancel()
            entry = first_media_entry(info)
            meta = meta_from_info(entry)
            platform = platform_from_info(entry, platform)
            if len([e for e in (info.get("entries") or []) if e]) > 1:
                notes.append("This post has several videos; the first one was transcribed.")

            if not force_ai:
                picked = pick_subtitle(entry, lang, translate)
                if picked:
                    track, code, kind = picked
                    job.update(at(0.2), "Downloading captions…")
                    segments = _read_segments(ydl, track, workdir, entry)
                    original = None
                    if (not segments and translate and not _is_english(lang)
                            and "tlang=" in str(track.get("url") or "") and (original := pick_original(entry))):
                        # YouTube limits translated captions; the original ones beat AI that can't translate.
                        track, code, kind = original
                        segments = _read_segments(ydl, track, workdir, entry)
                        if segments:
                            language = str(track.get("name") or code).replace(" (Original)", "")
                            notes.append(original_language_note(language))
                    if segments:
                        name = PLATFORM_NAMES.get(platform, "Site")
                        source = f"{name} captions" + (" (auto-generated)" if kind == "auto" else "")
                        if (not original and not captions.lang_matches(code, lang)
                                and not code.lower().endswith("-orig")):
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
            raise ToolkitError(NO_AUDIO_MESSAGE)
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

def _media_unreachable(exc: BaseException) -> bool:
    """yt-dlp couldn't open or download the link, so another link to the same video may work."""
    cause = exc.__cause__
    return (isinstance(exc, yt_dlp.utils.YoutubeDLError) or isinstance(cause, yt_dlp.utils.YoutubeDLError)
            or str(exc) == NO_AUDIO_MESSAGE)


def _reddit_video_transcript(job, post: dict, lang: str, translate: bool, force_ai: bool, notes: list) -> dict | None:
    """The video's transcript: from its own playlists first (no second ask to Reddit), then from the post link,
    which also covers videos from other sites. None (with a note) when nothing worked."""
    error = None
    for link in [*reddit.video_playlists(post), post["permalink"]]:
        try:
            return media_transcript(job, link, lang, translate, force_ai, "reddit", progress=(0.15, 1.0))
        except JobCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - the post text is still useful
            error = exc
            if not _media_unreachable(exc):
                break  # the video was there but transcribing it failed: another link to it would fail too
    message, _ = friendly(error)
    notes.append(f"The video in this post couldn't be transcribed: {message}")
    return None


def reddit_transcript(job, url: str, opts: dict, lang: str, translate: bool, force_ai: bool) -> dict:
    job.update(0.05, "Fetching the Reddit post…")
    try:
        limit = max(0, min(int(opts.get("reddit_comments", 20)), 100))
    except (TypeError, ValueError):
        limit = 20
    thread = reddit.fetch_thread(url, comment_limit=limit, job=job)
    post = thread["post"]
    text = reddit.thread_to_text(thread)
    segments, notes, duration, video_text = [], [], None, ""
    if reddit.login_note():
        notes.append(reddit.login_note())
    if post.get("crosspost_from") and thread["comments"]:
        notes.append("This is a crosspost: the comments are from this copy of the post, not the original.")
    source = "Reddit post" + (" + top comments" if thread["comments"] else "")
    if post["is_video"] and post.get("has_audio") is False:
        notes.append("This Reddit video has no sound, so there was nothing to transcribe.")
    elif post["is_video"]:
        video = _reddit_video_transcript(job, post, lang, translate, force_ai, notes)
        if video:
            video_text = video["text"]
            text += "\n\n──────── Video transcript ────────\n\n" + video_text
            segments, duration = video["segments"], video["duration"]
            source += " + video (" + video["source"] + ")"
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
