"""Get a transcript for any supported link.

Order of attempts:
  YouTube  -> YouTube's caption tracks -> captions via yt-dlp -> AI transcription of the audio
              With NexLev connected (Settings > NexLev): its captions before YouTube's ("first"), or when YouTube
              blocks the app ("blocked", before the backup ways)
  Reddit   -> post text + top comments (+ AI/captions transcript if the post is a video)
  Others   -> the site's own captions (TikTok often has them) -> AI transcription of the audio
"""

from __future__ import annotations

import datetime as dt
import errno
import json
import math
import os
import re
import shutil
import tempfile
import threading
from pathlib import Path

import requests
import yt_dlp
from yt_dlp.networking import Request

from . import applog, captions, reddit, settings, uploads, whisper_engine
from .downloader import file_entry
from .errors import MAC_FOLDER_HINT, NOT_SAVED_MARK, ToolkitError, friendly
from .jobs import JobCancelled
from .platforms import BROWSER_UA, PLATFORM_NAMES, classify, ytdlp_url
from .ytdlp_utils import first_media_entry, meta_from_info, open_link, platform_from_info, site_options

# NexLev's part has its own files. Transcripts (and the app, which needs this file) work without them, whatever goes
# wrong in them; the app log says why.
try:
    from . import nexlev
except Exception:  # noqa: BLE001
    applog.exception("NexLev's part of the app couldn't be loaded")
    nexlev = None

PROFILE_KINDS = ("channel", "playlist", "subreddit", "reddit_user")
# The sites whose channels and profiles the Analytics tab can list (analytics.run): not Facebook pages or X profiles
ANALYTICS_SITES = ("youtube", "tiktok", "instagram", "reddit")
NO_AUDIO_MESSAGE = "The audio couldn't be downloaded from this link."
NEXLEV_SOURCE = "YouTube captions (through NexLev)"
NEXLEV_USED = "That used one NexLev lookup from your allowance."
# youtube-transcript-api's errors for a video that isn't there (deleted, private, a wrong link): NexLev can't have
# its captions either, so none of the user's NexLev allowance is spent on it.
VIDEO_GONE = ("VideoUnavailable", "InvalidVideoId")


class NoCaptions(Exception):
    pass


class TranslationRefused(Exception):
    """YouTube wouldn't hand over its translated captions (it limits them far more than the originals)."""


class PaidTranscriptionRefused(ToolkitError):
    """A job Claude started would need AI transcription billed to the user's own account, which they haven't
    allowed (Settings: "Let Claude use paid services")."""


def refuse_paid_for_claude(job, what: str = "no captions", lead: str | None = None) -> None:
    """Jobs started from Claude may use the paid Groq or OpenAI transcription only when the user allows Claude to
    spend money. Checked before the sound is downloaded for it, so nothing is sent to them. Transcribing on this
    computer is free, so it is always allowed. lead: the start of the message, when `what` doesn't say it."""
    if not (getattr(job, "options", None) or {}).get("from_claude"):
        return
    s = settings.load()
    engine = s.get("transcribe_engine")
    if engine not in whisper_engine.API_ENGINES or s.get("claude_can_spend") is True:
        return
    lead = lead or {"ai": "Transcribing this video with AI",
                    "file": "Transcribing this file"}.get(what, "This video has no captions, and transcribing it")
    raise PaidTranscriptionRefused(
        f"{lead} would use your {whisper_engine.API_ENGINES[engine]['label']} account, which costs money.",
        "To let Claude do that, turn on \"Let Claude use paid services\" in Social Toolkit's Settings, or switch "
        "Settings to free transcription on this computer.")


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
            "Paste a link to one video or post." + (
                " For many videos at once, open the channel in the Analytics tab, tick the videos you want and "
                "press \"Transcribe selected\"." if link.platform in ANALYTICS_SITES else ""))

    if link.platform == "reddit":
        return reddit_transcript(job, job.url, opts, lang, translate, force_ai)

    if link.platform == "youtube" and link.kind == "video" and not force_ai:
        return youtube_video(job, link.id, lang, translate)

    return media_transcript(job, job.url, lang, translate, force_ai, link.platform)


def youtube_video(job, video_id: str, lang: str, translate: bool) -> dict:
    """A YouTube video's transcript: its captions (from NexLev too, when it's connected and Settings say so), then
    the backup ways (captions through yt-dlp, then AI transcription)."""
    url = job.url
    # NexLev hands out the captions in the video's own language, so it can't help with a translation
    mode = "off" if translate else _nexlev_mode()
    before: list[str] = []  # notes on what was tried before YouTube
    why = ""  # what went wrong with YouTube's captions, when it was more than "there are none"
    if mode == "first":
        result, why_not = _nexlev_captions(job, url, video_id, lang)
        if result:
            result["notes"].insert(0, f"The captions came through NexLev. {NEXLEV_USED}")
            return result
        before.append(why_not)
    try:
        result = youtube_captions(job, url, video_id, lang, translate)
        result["notes"][:0] = before
        return result
    except JobCancelled:
        raise
    except NoCaptions:
        note, blocked = "This video has no YouTube captions, so it was transcribed another way.", False
    except TranslationRefused:
        note = "YouTube wouldn't translate the captions, so the audio was translated into English by AI."
        blocked = False
    except Exception as exc:  # noqa: BLE001 - fall back to NexLev, yt-dlp or AI
        name = type(exc).__name__
        if name in ("RequestBlocked", "IpBlocked"):
            why = "YouTube blocked the caption request from your network"
        else:
            why = "YouTube's caption service didn't work for this video"
        note, blocked = why + ", so a backup method was used.", name not in VIDEO_GONE
    after: list[str] = []
    if blocked and mode == "blocked":  # before the slow backup ways: download the sound, transcribe it
        result, why_not = _nexlev_captions(job, url, video_id, lang)
        if result:
            result["notes"].insert(0, f"{why}, so the captions came through NexLev. {NEXLEV_USED}")
            return result
        after.append(why_not)
    try:
        result = media_transcript(job, url, lang, translate, False, "youtube")
    except JobCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - said together with what went wrong before it
        better = _backup_failed(job, exc, why, [*before, *after])
        if better is None:
            raise
        raise better from exc
    if note.endswith("by AI.") and "captions" in result["source"].lower():
        note = "YouTube's caption service wouldn't translate the captions, so they were fetched another way."
    result["notes"][:0] = [*before, note, *after]
    return result


def _backup_failed(job, exc: Exception, why: str, tried: list) -> ToolkitError | None:
    """The backup ways failed too. Their error alone can mislead: it doesn't say that YouTube blocked the captions
    (rather than having none), nor why NexLev didn't help, which may be the one thing to fix (Connect NexLev
    again). The error with that added, or None when there's nothing to add."""
    changed = None
    if isinstance(exc, PaidTranscriptionRefused) and why:  # YouTube didn't say the video has no captions
        try:
            refuse_paid_for_claude(job, lead=f"{why}, and transcribing the video instead")
        except PaidTranscriptionRefused as better:
            changed = exc = better
    notes = [note for note in tried if note]
    if not notes:
        return changed
    message, hint = friendly(exc)
    kind = PaidTranscriptionRefused if isinstance(exc, PaidTranscriptionRefused) else ToolkitError
    return kind(" ".join([message, *notes]), hint)


def _nexlev_mode() -> str:
    """When to ask NexLev for a YouTube video's captions: "first", "blocked" or "off". Off while NexLev isn't
    connected: then nothing changes, and nothing is said about it."""
    try:
        return nexlev.captions_mode() if nexlev is not None and nexlev.status_brief()["connected"] else "off"
    except Exception:  # noqa: BLE001 - the transcript works without NexLev
        return "off"


def _nexlev_captions(job, url: str, video_id: str, lang: str) -> tuple[dict | None, str | None]:
    """The video's captions from NexLev (one lookup from the user's NexLev allowance), as a transcript result. If
    NexLev can't help: (None, a note saying why), and the caller goes on the usual way."""
    job.update(0.1, "Asking NexLev for the captions…")
    try:
        got = nexlev.transcript(video_id, stop=lambda: bool(job.cancelled))
    except JobCancelled:
        raise
    except nexlev.NoCaptions:
        job.check_cancel()
        return None, "NexLev has no captions for this video."
    except ToolkitError as exc:
        job.check_cancel()  # Cancel stops the lookup; that ends the job here
        message, hint = friendly(exc)
        return None, " ".join(part for part in ("NexLev couldn't get the captions.", message, hint) if part)
    except Exception:  # noqa: BLE001 - a fault here mustn't cost the transcript
        job.check_cancel()
        applog.exception(f"NexLev's captions for {video_id} couldn't be read")
        return None, "NexLev couldn't get the captions: something went wrong in Social Toolkit."
    raw = got["segments"]
    segments = captions.clean_segments(raw)
    if not segments:  # only sound notes like [Music]
        return None, "NexLev has no captions for this video."
    job.check_cancel()
    job.update(0.85, "Getting video details…")
    meta = youtube_oembed(video_id)
    language, code = got.get("language") or "", got.get("language_code")
    notes = []
    if code and not captions.lang_matches(code, lang):
        notes.append(f"NexLev's captions are in {language or code}, not in your language.")
    result = build_result(url, "youtube", meta, segments, NEXLEV_SOURCE, code or language or None, notes)
    result["sound_tags"] = captions.sound_tags(raw)  # [Music] and the like, as with YouTube's own captions
    return result, None


def build_result(url, platform, meta, segments, source, language, notes=None, extra=None, text=None) -> dict:
    """A transcript result. paragraphs: the clean paragraphs of the timed lines, each with the time it starts
    ({start, end, text}); only when there are timed lines (a Reddit post's are its video's)."""
    text = text if text is not None else captions.to_plain_text(segments)
    duration = meta.get("duration") or (segments[-1]["end"] if segments else None)
    result = {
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
    }
    if segments:
        result["paragraphs"] = captions.to_paragraphs(segments)
    result.update({"stats": captions.text_stats(text, duration), "notes": notes or [], "extra": extra or {}})
    return result


# --------------------------------------------------------------------------- a copy in the Transcripts folder

TRANSCRIPTS_FOLDER = "Transcripts"  # in the download folder, next to describe.py's "Video descriptions"
# Windows refuses a whole path of 260 characters or more (as it counts them: _units): with " (2)" and ".json" added,
# names stay under this
MAX_PATH = 239
NAME_BYTES = 200  # most disks allow 255 bytes for a name, and an emoji takes 4
MIN_NAME = 12  # in a download folder too deep for the rule above, the shortest name that still says what it is
_save_lock = threading.Lock()  # jobs run side by side: two copies of one video mustn't pick the same name
NOT_SAVED = f"this transcript {NOT_SAVED_MARK}"  # the Claude app connection leaves these notes out
KEEP_IT = "Press .txt to keep a copy."


def _clock(seconds) -> str:
    """1:05 or 1:02:03, rounded like the page's own (web/app.js fmt.dur)."""
    total = math.floor(float(seconds) + 0.5)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _number(value) -> bool:
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:  # a whole number too big to be a count of words or seconds
        return False


def file_text(result: dict) -> str:
    """The transcript as the card's .txt button saves it: the title, the link, the details, where the words came
    from, then the text (the page's transcriptHeader, without what only the page knows: Analytics' numbers)."""
    text = result.get("text") if isinstance(result.get("text"), str) else ""
    stats = result.get("stats") if isinstance(result.get("stats"), dict) else {}
    words = stats.get("words") if _number(stats.get("words")) else captions.count_words(text)
    duration = result.get("duration")
    bits = [result.get("author"), result.get("platform_name"),
            _clock(duration) if _number(duration) and duration > 0 else None,
            f"{round(words):,} words", f"{stats['wpm']} words a minute" if stats.get("wpm") else None]
    lines = [result.get("title") or "Untitled", result.get("url"),
             " · ".join(str(b) for b in bits if b), f"Source: {result['source']}" if result.get("source") else None]
    return "\n".join(str(line) for line in lines if line) + "\n\n" + text


def _units(text: str) -> int:
    """How long Windows counts a text to be (UTF-16): an emoji or a "fancy letter" (𝐁𝐞𝐞𝐬, common in TikTok and
    Instagram captions) is one character here but two there."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _cut(text: str, chars: int) -> str:
    """At most `chars` characters as Windows counts them (_units) and NAME_BYTES bytes, without a space or a dot at
    the end (Windows drops those)."""
    text = text[:max(chars, 1)]
    while text and (_units(text) > max(chars, 1) or len(text.encode("utf-8", "surrogatepass")) > NAME_BYTES):
        text = text[:-1]
    return text.rstrip(" .")


def file_stem(result: dict, folder: Path) -> str:
    """The saved files' name without ".txt": "<Channel> - <Title> [<video id>]", or a file's own name for a file from
    the computer. Safe on Windows, Mac and Linux (uploads.safe_name), and cut so that the whole path stays under 240
    characters as Windows counts them (_units), with " (2)" and ".json" added (in a download folder too deep for that,
    the title alone, cut short)."""
    def plain(value) -> str:
        # Slashes would cut the name short in safe_name (it keeps the last part of a path): "AC/DC", "u/someone"
        value = str(value or "").encode("utf-8", "replace").decode("utf-8")  # no half emoji a disk would refuse
        return " ".join(value.replace("/", "_").replace("\\", "_").split())

    title, channel = plain(result.get("title")) or "Untitled", plain(result.get("author"))
    url, ident = result.get("url"), ""
    if isinstance(url, str) and url:
        try:
            ident = re.sub(r"[^\w-]", "", classify(url).id or "")[:24]
        except Exception:  # noqa: BLE001 - a name without the id is fine
            ident = ""
    tail = f" [{ident}]" if ident else ""
    base = uploads.safe_name(f"{_cut(channel, 50)} - {title}" if channel else title, "Transcript")
    room = MAX_PATH - _units(os.path.abspath(folder)) - len(os.sep) - len(" (99).json")
    if room - len(tail) < MIN_NAME:  # a download folder so deep there's no room for both: the title without the id
        tail = ""
    # safe_name again after the cut: it can end in a name Windows keeps for itself ("CON . . ." cut to "CON")
    return uploads.safe_name(_cut(base, max(room - len(tail), MIN_NAME)), "Transcript") + tail


def save_result(result, job=None):
    """Keep a copy of a finished transcript in <download folder>/Transcripts: "<name>.txt" (file_text) and
    "<name>.json" (the whole result), with " (2)" on a name clash. The result gains saved: {folder: the .txt's path
    in its download folder (what POST /api/open-folder takes for Show in folder), folder_path: the folder in full,
    txt and json: file entries (downloader.file_entry), saved_at: ISO time}. Saving never fails the transcript: when
    it can't be done, the result gets a note instead. Anything that isn't a transcript (no text) is left as it is."""
    if not isinstance(result, dict) or not isinstance(result.get("text"), str):
        return result
    if job is not None:
        job.update(stage="Saving the transcript…")
    made: list[Path] = []
    try:
        base = settings.download_dir()
        folder = base / TRANSCRIPTS_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        if base.resolve() not in folder.resolve().parents:  # nothing is written outside the download folder
            raise LinkedAway(folder)
        stem = file_stem(result, folder)
        result.pop("saved", None)  # a stand-in result made from a saved one: these files are new
        text = file_text(result)
        with _save_lock:
            for n in range(1, 1000):
                name = stem if n == 1 else f"{stem} ({n})"
                txt, js = folder / f"{name}.txt", folder / f"{name}.json"
                if js.exists():
                    continue
                try:
                    with open(txt, "x", encoding="utf-8", errors="replace", newline="") as fh:  # "x": no overwriting
                        made.append(txt)
                        fh.write(text)
                    with open(js, "x", encoding="utf-8") as fh:
                        made.append(js)
                except FileExistsError:
                    for path in made:
                        path.unlink(missing_ok=True)
                    made.clear()
                    continue
                break
            else:
                raise FileExistsError(errno.EEXIST, "Too many transcripts with this name")
        saved = {"folder": None, "folder_path": str(folder.resolve()), "txt": file_entry(str(txt), base),
                 "json": file_entry(str(js), base),
                 "saved_at": dt.datetime.now().astimezone().isoformat("T", "seconds")}
        saved["folder"] = saved["txt"]["path"]
        saved["json"]["size"] = None  # its own size is only known once it's written
        result["saved"] = saved
        js.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8", errors="replace")
        saved["json"]["size"] = js.stat().st_size
    except Exception as exc:  # noqa: BLE001 - the transcript itself is done: a disk problem only adds a note
        result.pop("saved", None)
        for path in made:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        applog.exception(f"The transcript of {result.get('url') or result.get('title')} couldn't be saved")
        notes = result.get("notes")
        if not isinstance(notes, list):
            notes = result["notes"] = []
        notes.append(_not_saved_note(exc))
    return result


class LinkedAway(Exception):
    """The Transcripts folder is a link (symlink) to a folder outside the download folder."""


def _not_saved_note(exc: Exception) -> str:
    """Why the copy couldn't be saved, and what to do, in plain words (the card shows it as a note)."""
    if isinstance(exc, LinkedAway):
        return f"Your Transcripts folder is a link to another folder, so {NOT_SAVED}. {KEEP_IT}"
    code = getattr(exc, "errno", None)
    if code in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        return f"Your disk is full, so {NOT_SAVED}. Free some space, or press .txt to keep a copy."
    if settings.is_mac_privacy_block(exc):
        return f"{NOT_SAVED[0].upper()}{NOT_SAVED[1:]}: {MAC_FOLDER_HINT} {KEEP_IT}"
    if isinstance(exc, PermissionError) or code in (errno.EACCES, errno.EPERM, errno.EROFS):
        return (f"Social Toolkit isn't allowed to save in your download folder, so {NOT_SAVED}. Choose another "
                f"download folder in Settings, or press .txt to keep a copy.")
    if isinstance(exc, FileNotFoundError) or code == errno.ENOENT:
        return f"Your download folder can't be used right now (is its drive connected?), so {NOT_SAVED}. {KEEP_IT}"
    return f"Something went wrong on this computer, so {NOT_SAVED}. {KEEP_IT}"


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
            refuse_paid_for_claude(job, "ai" if force_ai else "no captions")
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
    refuse_paid_for_claude(job, "file")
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
    message, hint = friendly(error)
    if isinstance(error, PaidTranscriptionRefused) and hint:  # how to allow it, as the job's own error would say
        message = f"{message} {hint}"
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
