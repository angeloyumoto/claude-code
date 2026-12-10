"""Describe a whole video in words, moment by moment, with timestamps.

For each moment: the shot and setting, what happens, every person's appearance and expression, the items on screen,
all on-screen text, the editing, and what is said. Steps:
  1. get the video (download a link, or use an uploaded file)
  2. get what is said (the site's captions, else AI transcription)
  3. take still frames: regularly and at every cut, read the text in them (OCR, when installed), and measure
     the sound (music, silence, loud moments)
  4. show the frames and the transcript to an AI vision model, a part of the video at a time
  5. ask for an overall summary, then save .txt / .md / .json / .srt files and the frames
With "No AI", steps 4-5 are skipped: you get the frames on a timeline with the transcript.
"""

from __future__ import annotations

import bisect
import csv
import html
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

import requests
import yt_dlp

from . import applog, captions, ocr, python_rule, settings, sounds, transcripts, uploads, vision, whisper_engine
from . import frames as framelib
from .downloader import file_entry, split_stream
from .errors import ToolkitError, friendly
from .jobs import JobCancelled
from .platforms import PLATFORM_NAMES, classify, ytdlp_url
from .ytdlp_utils import (ffmpeg_path, first_media_entry, meta_from_info, open_link, platform_from_info,
                          site_options)

MAX_TOKENS = 32000
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # no console window pops up for ffmpeg on Windows
OUTPUT_FOLDER = "Video descriptions"
DETAIL_NAMES = {"standard": "Standard", "high": "High", "max": "Maximum"}
FIELDS = (  # (key, label) in the order they are shown and saved
    ("shot", "Shot"),
    ("action", "What happens"),
    ("people", "People"),
    ("objects", "Items"),
    ("on_screen_text", "On-screen text"),
    ("editing", "Editing"),
    ("sound", "Sound"),
)

SYSTEM_PROMPT = """You turn a video into a complete written description for a scriptwriter who needs to know \
exactly what is on screen at every moment without watching it.

You receive still frames from one part of the video, in time order. Each frame is labeled with its number and \
timestamp. Frames were taken at a regular spacing and right after cuts (each part says which), so you can't \
see what happens between two frames: describe what the frames show and don't invent motion or events you can't see. A frame labeled "new \
shot" comes right after a cut that was measured in the video. You also get what is said during this part (from \
the transcript), any sounds measured in the audio, and notes about earlier parts of the video, including the \
last moment before this part. Sometimes you also get the audio of this part itself.

Group the frames into moments. Start a new moment whenever the shot changes (a cut, a new camera angle, a new \
scene, a new graphic) or something important changes inside the shot (new on-screen text, a person enters or \
leaves, a new action). Frames that look the same belong to the same moment. Every frame belongs to exactly one \
moment, so the moments cover the whole part with no gaps. Identify each moment by the number of its first frame.

For every moment fill in every field. Be concrete: give exact colors, counts, brands, positions and sizes rather \
than vague words. Write "none" when a field has nothing in it.
- shot: the kind of shot and camera (close-up, medium, wide, overhead, handheld, screen recording, animation, \
stock footage, slideshow, talking head...), then the setting or location, lighting and main colors. When the \
setting, lighting and colors are the same as in the moment before, say only the kind of shot and "same setting".
- action: what happens and what changes across this moment's frames.
- people: everyone visible, by their label, with their facial expression and emotion, pose and gestures, where \
they are in the frame and what they are doing. Describe a person's appearance (approximate age range, gender \
presentation, skin tone, hair, facial hair, eyes and glasses, makeup, clothing and accessories) only the first \
time they appear in the video or when it changes (other clothes, glasses on, a new prop); "People seen so far" \
already has it.
- objects: every notable item: products, food, vehicles, animals, furniture, devices, documents, props, logos and \
brands, maps, charts, screens.
- on_screen_text: all readable text exactly as written, in reading order: captions and subtitles, titles, \
labels, numbers, watermarks, usernames, app or website text, signs, text on clothing or products. Separate \
pieces with " | ". Write [unclear] for text you can't read fully. Some frames come with the text an OCR program \
read in them: use it to copy on-screen text exactly (spelling, numbers, prices, @handles, dates). It can miss \
stylized or tiny text and can be wrong for non-Latin scripts; when it clearly disagrees with the picture, write \
what you see.
- editing: cuts and transitions, zooms, pans, slow motion, split screen, picture-in-picture, overlays, stickers, \
emojis, arrows, highlights, filters, borders, progress bars, b-roll.
- sound: music (mood, tempo, instruments, vocals), sound effects, silence, and how the words are spoken (tone, \
pace, emotion, emphasis). Use only the audio if you have it, the measured sounds, sound notes in the transcript \
such as [Music], and how the transcript reads; never guess sounds from the pictures. Write "none" when nothing \
is known about the sound.

Never identify a person from their face or looks. Use a real name only if it is shown on screen or said in the \
transcript, and then say where it came from, for example "Mark (named in the caption)". Otherwise use labels such \
as "Person A (man with a gray beard)". Use the same label for the same person throughout the video: reuse the \
labels in "People seen so far".

Also return "people": everyone visible in this part, with their label and a full description of their \
appearance; "summary": two or three sentences about what happens in this part, so the description of the next \
part can continue the story; and "continues_previous_moment": true only when the first frame of this part is \
not a new shot and shows the same shot and the same action as the last moment before this part, so the two \
belong together (always false for the first part).

Write all descriptions in {language}. Copy on-screen text exactly as written, in its original language."""

SUMMARY_PROMPT = """You get a moment-by-moment description of a video (made from still frames), the people in \
it, and its transcript. Write an overall description for a scriptwriter studying the video. Be concrete and \
complete; don't invent anything the material doesn't support. Never identify people from their looks; use the \
labels and any names given in the material. Write in {language}.

- overview: a full paragraph: what kind of video this is, what happens from start to finish, its format and purpose.
- hook: what the viewer sees, reads and hears in the first few seconds, and how it grabs attention.
- people: everyone who appears, with their label, a full description of their appearance and role, and when they \
appear (timestamps in mm:ss).
- settings: the places and backgrounds shown.
- visual_style: camera work, editing pace, caption style (font, color, position, animation), colors, graphics \
and effects.
- key_moments: the most important moments, each with its time in seconds and what happens.
- b_roll: every distinct kind of visual a video editor would need footage for (stock-style shots, locations, \
objects, graphics, screen recordings), each with the time in seconds it first appears, what it shows, and 3 to 6 \
search words to find similar stock footage (in English).
- items: the main products, props, devices, vehicles and brands shown, each with the time in seconds it first \
appears.
- sound: the music, sound effects, silences and voice style across the video, as far as the material tells \
("none" when nothing is known)."""

MOMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "moments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"first_frame": {"type": "integer"}, **{k: {"type": "string"} for k, _ in FIELDS}},
                "required": ["first_frame", *[k for k, _ in FIELDS]],
                "additionalProperties": False,
            },
        },
        "people": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"label": {"type": "string"}, "description": {"type": "string"}},
                "required": ["label", "description"],
                "additionalProperties": False,
            },
        },
        "summary": {"type": "string"},
        "continues_previous_moment": {"type": "boolean"},
    },
    "required": ["moments", "people", "summary", "continues_previous_moment"],
    "additionalProperties": False,
}

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "hook": {"type": "string"},
        "people": MOMENT_SCHEMA["properties"]["people"],
        "settings": {"type": "string"},
        "visual_style": {"type": "string"},
        "key_moments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"time": {"type": "number"}, "what": {"type": "string"}},
                "required": ["time", "what"],
                "additionalProperties": False,
            },
        },
        "b_roll": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"time": {"type": "number"}, "shows": {"type": "string"},
                               "search_terms": {"type": "string"}},
                "required": ["time", "shows", "search_terms"],
                "additionalProperties": False,
            },
        },
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"time": {"type": "number"}, "item": {"type": "string"}},
                "required": ["time", "item"],
                "additionalProperties": False,
            },
        },
        "sound": {"type": "string"},
    },
    "required": ["overview", "hook", "people", "settings", "visual_style", "key_moments", "b_roll", "items",
                 "sound"],
    "additionalProperties": False,
}


class _Part:
    """A job seen through a progress window, so a step's 0-100% fills only its share of the bar."""

    def __init__(self, job, lo: float, hi: float):
        self.job, self.lo, self.hi = job, lo, hi

    def update(self, progress=..., stage=None):
        if progress is ... or progress is None:
            self.job.update(progress, stage)
        else:
            self.job.update(self.lo + (self.hi - self.lo) * max(0.0, min(1.0, progress)), stage)

    def check_cancel(self):
        self.job.check_cancel()

    @property
    def cancelled(self):
        return self.job.cancelled


def clock(seconds: float | None, millis: bool = False, tenths: bool = False) -> str:
    """00:05 (cut to the second), 00:05.5 with tenths (only when it isn't a whole second) or 00:00:05,500."""
    seconds = max(0.0, float(seconds or 0))
    if tenths:
        whole, tenth = divmod(int(round(seconds * 10)), 10)
        return clock(whole) + (f".{tenth}" if tenth else "")
    if millis:
        total = int(round(seconds * 1000))
        h, rem = divmod(total, 3_600_000)
        m, rem = divmod(rem, 60_000)
        s, ms = divmod(rem, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    whole = int(seconds)
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _clean_language(value: str) -> str:
    value = re.sub(r"[^\w \-()'.]", "", str(value or ""), flags=re.UNICODE).strip()[:40]
    return value or "English"


# --------------------------------------------------------------------------- 1-2. the video and its words

def _stream_share(d: dict) -> tuple[float, float, str]:
    """The stretch of the download bar for a progress hook's file, and what it is.

    The two halves of a split download come one after the other, so each gets its own stretch (see split_stream).
    """
    audio = (d.get("info_dict") or {}).get("vcodec") == "none"
    if not split_stream(d):
        return 0.1, 1.0, "the audio" if audio else "the video"
    return (0.85, 1.0, "the audio") if audio else (0.1, 0.85, "the video")


def _download(job, url: str, workdir: str, lang: str, force_ai: bool) -> dict:
    """Download a link (at most 720p is plenty for frames) and grab captions on the way if there are any."""
    part = _Part(job, 0.02, 0.25)
    link = classify(url)
    if link.kind in transcripts.PROFILE_KINDS:
        raise ToolkitError("That's a channel or profile link, not a single video.",
                           "Paste a link to one video." + (" To pick videos from a channel, use the Analytics tab."
                                                           if link.platform in transcripts.ANALYTICS_SITES else ""))

    def hook(d):
        job.check_cancel()
        if transcripts.is_caption_download(d):
            return
        if d.get("status") == "downloading":
            lo, hi, what = _stream_share(d)
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                frac = min((d.get("downloaded_bytes") or 0) / total, 1.0)
                part.update(lo + (hi - lo) * frac, f"Downloading {what}… {int(frac * 100)}%")
            else:
                part.update(stage=f"Downloading {what}…")

    extra = {
        "format": "bv*+ba/b",
        "format_sort": ["res:720"],
        "outtmpl": {"default": "video.%(ext)s"},
        "paths": {"home": workdir, "temp": workdir},
        "progress_hooks": [hook],
        "overwrites": True,
        **site_options(url),
    }
    notes: list[str] = []
    transcript = None
    part.update(0.0, "Reading the video page…")
    with open_link(ytdlp_url(url, settings.load().get("proxy") or ""), extra, notes=notes) as (ydl, info):
        job.check_cancel()
        entry = first_media_entry(info)
        transcripts.refuse_live(entry, "described")
        meta = meta_from_info(entry)
        platform = platform_from_info(entry, link.platform)
        if len([e for e in (info.get("entries") or []) if e]) > 1:
            notes.append("This post has several videos; the first one was described.")

        if not force_ai:
            transcript = _site_captions(job, ydl, url, link, entry, platform, lang, workdir)

        part.update(0.1, "Downloading the video…")
        try:
            ydl.process_ie_result(ydl.sanitize_info(entry, True), download=True)
        except JobCancelled:
            raise
        except yt_dlp.utils.YoutubeDLError as exc:
            if not entry.get("webpage_url"):
                raise ToolkitError(*friendly(exc)) from exc
            ydl.params["playlist_items"] = "1"  # a post with several videos: only the first, as above
            try:
                ydl.extract_info(entry["webpage_url"], download=True)
            except yt_dlp.utils.DownloadError as exc2:
                raise ToolkitError(*friendly(exc2)) from exc2
    path = transcripts._downloaded_file(workdir)
    if not path:
        raise ToolkitError("The video couldn't be downloaded from this link.")
    return {"path": path, "meta": meta, "platform": platform, "transcript": transcript, "notes": notes,
            "video_id": entry.get("id")}


def _site_captions(job, ydl, url, link, entry, platform, lang, workdir) -> dict | None:
    """Captions the site already has: faster and usually better than transcribing. None if there are none."""
    if platform == "youtube" and link.kind == "video" and link.id:
        try:
            r = transcripts.youtube_captions(_Part(job, 0.02, 0.05), url, link.id, lang, False)
            return {"segments": r["segments"], "source": r["source"], "language": r["language"],
                    "sound_tags": r.get("sound_tags") or []}
        except JobCancelled:
            raise
        except Exception:  # noqa: BLE001 - try the captions yt-dlp found instead
            pass
    picked = transcripts.pick_subtitle(entry, lang, False)
    if not picked:
        return None
    track, code, kind = picked
    try:
        raw = transcripts.read_track(ydl, track, workdir, entry)
        parsed = captions.parse_any(raw, track.get("ext"))
        segments = captions.clean_segments(parsed)
    except JobCancelled:
        raise
    except Exception:  # noqa: BLE001 - fall back to AI transcription
        return None
    if not segments:
        return None
    name = PLATFORM_NAMES.get(platform, "Site")
    return {"segments": segments, "source": f"{name} captions" + (" (auto-generated)" if kind == "auto" else ""),
            "language": code.replace("-orig", ""), "sound_tags": captions.sound_tags(parsed)}


def _transcribe(job, path: str, notes: list[str], what: str = "no captions") -> dict | None:
    """What's said, by AI transcription. what: why it's needed ("no captions", "ai" when asked for, "file")."""
    try:
        # A description Claude started may not spend money on Groq or OpenAI unless the user allows Claude to: the
        # same rule as for its transcripts. The pictures are still described, without what's said.
        transcripts.refuse_paid_for_claude(job, what)
        r = whisper_engine.transcribe(path, job=job, progress_range=(0.26, 0.42))
    except JobCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - the pictures can still be described
        message, hint = friendly(exc)
        notes.append(f"What's said couldn't be transcribed: {message}" + (f" {hint}" if hint else ""))
        return None
    segments = captions.clean_segments(r["segments"])
    if not segments:
        notes.append("No speech was found in the video.")
    return {"segments": segments, "source": r["engine"], "language": r.get("language")}


def _measure_sounds(job, path: str, duration: float | None, notes: list[str]) -> tuple[list[dict], bool]:
    """The sound timeline (see sounds.py) and whether music and sound effects were identified."""
    tag = sounds.tagger_installed()
    if not tag and python_rule.too_new():  # starting again can't install it: only another Python can
        notes.append(f"Music and sound effects weren't identified: the sound labels don't work with Python "
                     f"{python_rule.this_version()} {python_rule.yet()}. To get them, {python_rule.switch_advice()} "
                     "Silences and sudden loud sounds were still measured.")
    elif not tag:
        notes.append("Music and sound effects weren't identified because the local AI add-on isn't installed "
                     "(restart the app so it can finish installing). Silences and sudden loud sounds were still "
                     "measured.")
    elif not sounds.model_ready():
        try:
            sounds.ensure_model(job, (0.42, 0.44))
        except JobCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - the pictures and words matter more
            tag = False
            if isinstance(exc, ToolkitError):  # already in plain words
                reason = str(exc).rstrip(".")
                reason = reason[:1].lower() + reason[1:]
            else:  # the download's own error names addresses and proxies: that goes to the log for support
                applog.exception("The sound recognizer couldn't be downloaded")
                if isinstance(exc, requests.HTTPError):  # it answered, without the file (moved, or refused)
                    reason = "github.com, where it's kept, didn't hand it over"
                elif isinstance(exc, requests.RequestException):
                    reason = "github.com, where it's kept, couldn't be reached"
                else:
                    reason = "it couldn't be saved on this computer"
            notes.append(f"The sound recognizer couldn't be downloaded ({reason}), so music and sound effects "
                         "weren't identified. Silences and sudden loud sounds were still measured.")
    job.update(0.44, "Listening to the sound…")
    try:
        r = sounds.analyse(path, duration, job, (0.44, 0.46), tag=tag)
    except JobCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        message, _ = friendly(exc)
        notes.append(f"The sound couldn't be measured: {message}")
        return [], False
    if r.get("tag_problem"):
        notes.append(f"Music and sound effects weren't identified because {r['tag_problem']}. Silences and sudden "
                     "loud sounds were still measured.")
    return r["sounds"], r["tagged"]


def _attach_sounds(moments: list[dict], cues: list[dict]) -> None:
    """Without AI, a moment's Sound lists the measured sounds during it."""
    for m in moments:
        names = []
        for c in cues:
            if c["end"] > m["start"] and c["start"] < max(m["end"], m["start"] + 0.1) and c["label"] not in names:
                names.append(c["label"])
        m["sound"] = "; ".join(names)


def _read_on_screen_text(job, frames: list[dict], detail: str, duration: float | None, no_ai: bool,
                         notes: list[str]) -> list[dict] | None:
    """Read the text in every frame with OCR (into frame["ocr"]) and return it as a timeline.

    None when the text reader isn't installed or failed: then the AI reads the text by itself.
    """
    if not ocr.available():
        if no_ai and python_rule.too_new():  # starting again can't install it: only another Python can
            notes.append(f"On-screen text wasn't read: the text reader doesn't work with Python "
                         f"{python_rule.this_version()} {python_rule.yet()}. To get it, {python_rule.switch_advice()}")
        elif no_ai:
            notes.append("On-screen text wasn't read: the text reader isn't installed on this computer. Running "
                         "the Start file again tries to install it (if it can't, the Start window says why).")
        return None
    try:
        # Maximum detail (up to 600 frames): every 2nd frame is read, plus every cut
        ocr.read_frames(frames, job, (0.47, 0.5), every=2 if detail == "max" else 1)
    except JobCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - the pictures and words matter more
        for fr in frames:
            fr.pop("ocr", None)
        message, _ = friendly(exc)
        notes.append(f"The on-screen text reader failed ({message}), so "
                     + ("on-screen text is missing." if no_ai else "the AI read the on-screen text by itself."))
        return None
    return ocr.text_track(frames, duration)


# --------------------------------------------------------------------------- 4. the AI pass

def _said_between(segments: list[dict], start: float, end: float) -> list[dict]:
    return [s for s in segments if s["end"] > start and s["start"] < end]


# Thai, Lao, Myanmar, Khmer, Japanese kana and Chinese characters: written without spaces between words.
_NO_SPACES = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def _speech_tokens(text: str) -> list[str]:
    """A transcript line in the pieces that can go to different moments: its words, and in a language written
    without spaces each character (with its accent marks). Joined together they give the line back."""
    tokens: list[str] = []
    for space, word in re.findall(r"(\s*)(\S+)", text):
        if not _NO_SPACES.search(word):
            tokens.append(space + word)
            continue
        tokens.append(space + word[0])
        for before, ch in zip(word, word[1:]):
            # (Myanmar and Khmer stack the letter after U+1039 and U+17D2 under the one before)
            if unicodedata.category(ch)[0] != "M" and before not in "\u1039\u17d2" and (
                    _NO_SPACES.match(ch) or (ch.isalnum() and _NO_SPACES.match(before))):
                tokens.append(ch)
            else:  # an accent mark, punctuation or the rest of a word in another alphabet stays with what's before
                tokens[-1] += ch
    return tokens


def _attach_speech(moments: list[dict], segments: list[dict]) -> None:
    """Give each moment the words said during it.

    A transcript line that runs over several moments (speech-to-text lines are often 5-15 s long) is split
    between them by time: each moment gets the share of the words that matches its share of the line, with "…"
    where the line goes on in the next moment. A line that can't be split (one word) goes where most of it is.
    """
    for m in moments:
        m["speech"] = []
    if not moments:
        return
    starts = [m["start"] for m in moments]
    for seg in sorted(segments, key=lambda s: s["start"]):
        a, b = seg["start"], max(seg["end"], seg["start"])
        first = max(0, bisect.bisect_right(starts, a) - 1)
        over = []
        for j in range(first, len(moments)):
            m = moments[j]
            if j > first and m["start"] >= b:
                break
            share = min(b, m["end"]) - max(a, m["start"])
            if share > 0 or j == first:
                over.append((j, max(share, 0.0)))
        words = _speech_tokens(seg["text"])
        total = sum(x for _, x in over)
        if len(over) < 2 or total <= 0 or len(words) < 2:
            moments[max(over, key=lambda o: o[1])[0]]["speech"].append(seg["text"])  # a tie: the earlier one
            continue
        done, cut = 0.0, 0
        pieces = []
        for j, x in over:
            done += x
            end = round(len(words) * done / total)
            if end > cut:
                pieces.append((j, "".join(words[cut:end]).strip()))
                cut = end
        for n, (j, text) in enumerate(pieces):
            text = ("…" if n else "") + text + ("…" if n + 1 < len(pieces) else "")
            moments[j]["speech"].append(text)
    for m in moments:
        m["speech"] = " ".join(m["speech"]).strip()


def _ask(provider, system: str, parts: list, schema: dict, job, usage: dict) -> dict:
    try:
        result, used = provider.generate(system, parts, schema, MAX_TOKENS, job)
    except (vision.Declined, vision.BadOutput) as exc:
        _add_usage(usage, getattr(exc, "usage", None) or {})  # a refused or cut-off answer can still be billed
        raise
    _add_usage(usage, used)
    return result


def _add_usage(usage: dict, used: dict) -> None:
    for key in ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens"):
        usage[key] = usage.get(key, 0) + int(used.get(key) or 0)
    if used.get("cost_usd") is not None:
        usage["cost_usd"] = usage.get("cost_usd", 0.0) + float(used["cost_usd"])
    if used.get("model"):
        models = usage.setdefault("models", [])
        if used["model"] not in models:
            models.append(used["model"])


class _Context:
    """What the next part of the video needs to know about the earlier parts."""

    MAX_PEOPLE = 40  # sent with each part: the people seen most recently

    def __init__(self):
        self.people: dict[str, str] = {}
        self.seen: dict[str, int] = {}  # label -> the part it was last seen in
        self.part = 0
        self.summaries: list[tuple[float, str]] = []
        self.last: str | None = None  # the last moment described, so the next part can tell whether it continues

    def add_people(self, people) -> None:
        self.part += 1
        for p in _entries(people):
            if isinstance(p, str) and ":" in p:  # "Person A: man in a grey hoodie"
                p = dict(zip(("label", "description"), (x.strip() for x in p.split(":", 1))))
            if not isinstance(p, dict):
                continue
            label = _text(p.get("label"))[:120]
            desc = _text(p.get("description"))
            if label and (label not in self.people or len(desc) > len(self.people[label])):
                self.people[label] = desc[:1500]
            if label:
                self.seen[label] = self.part

    def mark_seen(self, text: str) -> None:
        """People named in this part's moments were seen in it too, even if the AI didn't list them again."""
        for label in self.people:
            short = label.split(" (")[0].strip()
            if short and re.search(r"(?<!\w)" + re.escape(short) + r"(?!\w)", text or ""):
                self.seen[label] = self.part

    def people_text(self, limit: int | None = MAX_PEOPLE, max_chars: int = 1500) -> str:
        """The people seen so far, most recently seen first (all of them with limit=None)."""
        order = sorted(self.people, key=lambda k: -self.seen.get(k, 0))  # sorted() keeps first-seen order on ties
        shown = order if limit is None else order[:limit]
        lines = [f"- {k}: {self.people[k][:max_chars]}" for k in shown]
        if len(order) > len(shown):
            lines.append(f"- (and {len(order) - len(shown)} more people seen earlier in the video)")
        return "\n".join(lines)


class _Run:
    """Everything a request for one part of the video needs besides its frames."""

    def __init__(self, provider, frames_total, parts_total, duration, meta, segments, language, job):
        self.provider, self.frames_total, self.parts_total = provider, frames_total, parts_total
        self.duration, self.meta, self.segments, self.job = duration, meta, segments, job
        self.system = SYSTEM_PROMPT.format(language=language)
        self.ctx = _Context()
        self.usage: dict = {}
        self.notes: list[str] = []
        self.interval: float | None = None  # seconds between regular frames
        self.cuts_covered = "each cut"  # the cuts with a frame of their own, from _cuts_covered()
        self.sounds: list[dict] = []  # measured in the audio: {start, end, label}
        self.audio_path: str | None = None  # the soundtrack, for an AI that can listen to it
        self.audio_refused: set[int] = set()  # parts the AI wouldn't take with their sound but described without it


def _batch_parts(run: _Run, batch, first_index: int, part_no: int, span, audio: bool = True) -> list:
    meta, ctx = run.meta, run.ctx
    lines = [f"Video: {meta.get('title') or 'Untitled'}" + (f" by {meta['author']}" if meta.get("author") else ""),
             f"Length: {clock(run.duration)}. This is part {part_no} of {run.parts_total}: {clock(span[0])} to "
             f"{clock(span[1])}, frames {first_index} to {first_index + len(batch) - 1} of {run.frames_total}."]
    if run.interval:
        lines.append(f"Frames: one every {run.interval:g} s, plus one right after {run.cuts_covered}."
                     + ("" if run.cuts_covered == "each cut" else
                        " The other cuts have no frame of their own, so a new shot can also start between frames."))
    if ctx.summaries:
        lines.append("\nEarlier in the video:\n" + "\n".join(f"[{clock(t)}] {s}" for t, s in ctx.summaries[-4:]))
    lines.append("\nPeople seen so far:\n" + (ctx.people_text() or "- nobody yet"))
    if ctx.last:
        lines.append("\nThe last moment before this part (already described):\n" + ctx.last)
    said = _said_between(run.segments, span[0] - 1, span[1] + 1)
    lines.append("\nSaid during this part (transcript):\n"
                 + ("\n".join(f"[{clock(s['start'], tenths=True)}] {s['text']}" for s in said) or "(nothing)"))
    heard = [x for x in run.sounds if x["end"] > span[0] - 1 and x["start"] < span[1] + 1]
    if heard:
        lines.append("\nSounds measured in the audio during this part:\n" + "\n".join(
            f"[{clock(x['start'], tenths=True)}–{clock(x['end'], tenths=True)}] {x['label']}" for x in heard))
    lines.append("\nThe frames:")
    parts: list[tuple[str, object]] = [("text", "\n".join(lines))]
    for i, fr in enumerate(batch):
        parts.append(("text", f"Frame {first_index + i} at {clock(fr['t'])} ({fr['t']:.1f} s)"
                              + (" – new shot" if fr.get("cut") else "")))
        hint = _ocr_hint(fr, batch[i - 1] if i else None)
        if hint:
            parts.append(("text", hint))
        with open(fr["path"], "rb") as fh:
            parts.append(("image", fh.read()))
    clip = _audio_clip(run.audio_path, span) if audio and run.audio_path else None
    if clip:
        parts.append(("text", f"The sound of this part: 0:00 in this clip is {clock(span[0], tenths=True)} "
                              "in the video. Describe what you hear in each moment's sound field (don't write out "
                              "song lyrics)."))
        parts.append(("audio", clip))
    return parts


def _ocr_hint(fr: dict, before: dict | None) -> str | None:
    """The text OCR read in this frame, to go with its picture (shorter when it's the same as the frame before)."""
    lines = fr.get("ocr")
    if not lines:
        return None
    if before is not None and before.get("ocr") == lines:
        return "Text read by OCR in this frame: the same as in the frame before."
    return "Text read by OCR in this frame: " + " | ".join(f'"{line}"' for line in lines)


def _soundtrack(path: str, workdir: str) -> str | None:
    """The sound as a small MP3 (16 kHz mono, about 240 KB a minute), for an AI that can listen. Its 0:00 is the
    video's, so a part's clip is cut at the part's own times."""
    out = os.path.join(workdir, "sound.mp3")
    try:
        subprocess.run([ffmpeg_path() or "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", path, "-map", "0:a:0",
                        "-vn", "-af", sounds.SYNC_TO_VIDEO, "-ac", "1", "-ar", "16000", "-b:a", "32k", out,
                        *sounds.keep_video_clock(path)],
                       check=True, capture_output=True, timeout=1800, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return out if os.path.getsize(out) > 0 else None


def _audio_clip(path: str, span) -> bytes | None:
    """The stretch of the soundtrack this part covers."""
    try:
        r = subprocess.run([ffmpeg_path() or "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, span[0]):.2f}",
                            "-to", f"{max(span[1], span[0] + 0.5):.2f}", "-i", path, "-c", "copy", "-f", "mp3",
                            "pipe:1"], check=True, capture_output=True, timeout=120, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout or None


def _placeholder(first_index: int, reason: str) -> dict:
    return {"first_frame": first_index, **{k: "" for k, _ in FIELDS}, "shot": f"Not described: {reason}",
            "_missing": True}


def _describe_batch(run: _Run, batch, first_index: int, part_no: int, span, depth: int = 0,
                    audio: bool = True) -> list[dict]:
    """Moments for these frames. Splits the batch in two when an answer comes back cut off or garbled."""
    parts = _batch_parts(run, batch, first_index, part_no, span, audio)
    try:
        answer = _ask(run.provider, run.system, parts, MOMENT_SCHEMA, run.job, run.usage)
    except vision.Declined as exc:
        if any(kind == "audio" for kind, _ in parts):  # e.g. Gemini won't take some songs: try without the sound
            moments = _describe_batch(run, batch, first_index, part_no, span, depth, audio=False)
            if not all(m.get("_missing") for m in moments):  # declined again: its own note says so
                run.audio_refused.add(part_no)  # a part split in two still counts once
            return moments
        run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: the AI declined it ({exc}).")
        run.ctx.last = None
        return [_placeholder(first_index, "the AI declined this part.")]
    except vision.BadOutput:
        if len(batch) > 1 and depth < 3:
            half = len(batch) // 2
            mid = batch[half]["t"]
            return (_describe_batch(run, batch[:half], first_index, part_no, (span[0], mid), depth + 1, audio)
                    + _describe_batch(run, batch[half:], first_index + half, part_no, (mid, span[1]), depth + 1,
                                      audio))
        run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: the AI's answer couldn't be read.")
        run.ctx.last = None
        return [_placeholder(first_index, "the AI's answer couldn't be read.")]
    run.ctx.add_people(answer.get("people"))
    run.ctx.mark_seen(" ".join(_text(m.get("people")) for m in answer.get("moments") or [] if isinstance(m, dict)))
    if _text(answer.get("summary")):
        run.ctx.summaries.append((span[0], _text(answer["summary"])[:1200]))
    moments = _clean_moments(answer.get("moments"), first_index, len(batch))
    if moments[0].get("_missing"):
        run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: the AI's answer had no usable moments.")
        run.ctx.last = None
        return moments
    if _yes(answer.get("continues_previous_moment")) and not batch[0].get("cut"):
        moments[0]["_continues"] = True
    last = moments[-1]
    start = batch[last["first_frame"] - first_index]["t"]
    bits = [f"{k}: {last[k]}" for k in ("shot", "action", "on_screen_text") if last.get(k)]
    run.ctx.last = (f"frames {last['first_frame']} to {first_index + len(batch) - 1}, {clock(start)} to "
                    f"{clock(span[1])}: " + " / ".join(bits))[:1500]
    return moments


def _yes(value) -> bool:
    return value is True or str(value).strip().lower() in ("true", "yes", "1")


def _merge(into: dict, more: dict) -> None:
    """One moment carried on across two parts of the video: add what the second half says that's new."""
    for key, _ in FIELDS:
        new = more.get(key) or ""
        old = into.get(key) or ""
        if new and new not in old:
            into[key] = f"{old}{' | ' if key == 'on_screen_text' else ' '}{new}" if old else new


def _text(value) -> str:
    """Plain text from whatever the AI put in a field: lists and objects become readable lines, not code."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_text(v)}" for k, v in value.items() if _text(v))
    if isinstance(value, (list, tuple)):
        return "; ".join(t for t in (_text(v) for v in value) if t)
    text = str(value).strip()
    return "" if text.lower().rstrip(".") in ("none", "n/a", "-", "nothing", "null") else text


def _seconds(value) -> float | None:
    """A time the AI gave as 75, 75.5, "75", "1:15" or "0:01:15"."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value or "").strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    m = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{1,2}(?:\.\d+)?)", text)
    if m:
        return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return None


def _clean_moments(raw, first_index: int, count: int) -> list[dict]:
    """Keep moments that point at a frame of this batch, in order, one per frame at most, starting at the first."""
    last_index = first_index + count - 1
    picked = []
    for m in raw or []:
        if not isinstance(m, dict):
            continue
        try:
            picked.append((int(m.get("first_frame")), m))
        except (TypeError, ValueError):
            continue
    numbers = [n for n, _ in picked]
    if first_index > 1 and numbers and not any(first_index <= n <= last_index for n in numbers) \
            and all(1 <= n <= count for n in numbers):
        # Some models count the frames of each part from 1: move them to the real frame numbers.
        picked = [(n + first_index - 1, m) for n, m in picked]
    by_frame: dict[int, dict] = {}
    for n, m in picked:
        if not first_index <= n <= last_index or n in by_frame:
            continue
        clean = {"first_frame": n}
        for key, _ in FIELDS:
            clean[key] = _text(m.get(key))
        by_frame[n] = clean
    if not by_frame:
        return [_placeholder(first_index, "the AI returned nothing for this part.")]
    ordered = [by_frame[n] for n in sorted(by_frame)]
    ordered[0]["first_frame"] = first_index  # cover the start of the batch
    return ordered


def _batches(frames: list[dict], size: int) -> list[tuple[int, list[dict]]]:
    """(number of the first frame, frames) for each part sent to the AI: about `size` frames each.

    A part ends just before a new shot in its last third when there is one, so a shot isn't split in two.
    """
    out: list[tuple[int, list[dict]]] = []
    i = 0
    while i < len(frames):
        end = min(i + size, len(frames))
        if end < len(frames):
            for j in range(end, i + max(1, int(size * 0.7)) - 1, -1):
                if frames[j].get("cut"):
                    end = j
                    break
        out.append((i + 1, frames[i:end]))
        i = end
    return out


def _ai_moments(run: _Run, frames: list[dict]) -> list[dict]:
    batches = _batches(frames, run.provider.batch_frames)
    moments: list[dict] = []
    described = failed_in_a_row = 0
    for b, (first, batch) in enumerate(batches):
        run.job.check_cancel()
        end = batches[b + 1][1][0]["t"] if b + 1 < len(batches) else max(run.duration or 0, batch[-1]["t"])
        span = (batch[0]["t"], end)
        if failed_in_a_row >= 2:  # the AI keeps failing: keep what was paid for instead of failing the whole job
            moments.append(_placeholder(first, "stopped after the AI failed twice in a row."))
            continue
        run.job.update(0.5 + 0.42 * b / len(batches),
                       f"Describing the video with {run.provider.label}… part {b + 1} of {len(batches)}")
        try:
            for m in _describe_batch(run, batch, first, b + 1, span):
                if m.pop("_continues", False) and moments and not moments[-1].get("_missing"):
                    _merge(moments[-1], m)  # the same shot went on across the edge between two parts
                else:
                    moments.append(m)
        except JobCancelled:
            raise
        except ToolkitError as exc:
            if not described:
                raise  # nothing done yet (wrong key, no credit…): just show the error
            failed_in_a_row += 1
            run.ctx.last = None
            run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: {exc}")
            moments.append(_placeholder(first, "the AI service failed for this part."))
            if failed_in_a_row == 2:
                run.notes.append("The AI failed twice in a row, so the rest of the video wasn't sent. "
                                 "What was described is saved; try again later for the full description.")
            continue
        described += 1
        failed_in_a_row = 0
    return moments


def _summary(run: _Run, moments: list[dict], language: str) -> dict | None:
    provider, meta, ctx = run.provider, run.meta, run.ctx
    run.job.update(0.93, f"Writing the overall summary with {provider.label}…")
    lines = [f"Video: {meta.get('title') or 'Untitled'}" + (f" by {meta['author']}" if meta.get("author") else ""),
             f"Length: {clock(run.duration)}", "", "People seen:",
             ctx.people_text(None, 1500 if len(ctx.people) <= ctx.MAX_PEOPLE else 300) or "- nobody", ""]
    if provider.name == "ollama":  # small local models have a small memory: send the part summaries instead
        lines.append("What happens, part by part:")
        lines += [f"[{clock(t)}] {s}" for t, s in ctx.summaries]
    else:
        lines.append("Moments:")
        for m in moments:
            if m.get("_missing"):
                continue
            bits = [m.get("shot"), m.get("action")]
            for key, label in (("people", "People"), ("objects", "Items"), ("on_screen_text", "Text"),
                               ("editing", "Editing"), ("sound", "Sound")):
                if m.get(key):
                    bits.append(f"{label}: {m[key]}")
            lines.append(f"[{clock(m['start'], tenths=True)}–{clock(m['end'], tenths=True)}] "
                         + " / ".join(b for b in bits if b))
    if run.sounds:
        lines += ["", "Sounds measured in the audio:"]
        lines += [f"[{clock(x['start'], tenths=True)}–{clock(x['end'], tenths=True)}] {x['label']}"
                  for x in run.sounds]
    lines += ["", "Transcript:"]
    lines += [f"[{clock(s['start'], tenths=True)}] {s['text']}" for s in run.segments] or ["(no speech)"]
    try:
        return _ask(provider, SUMMARY_PROMPT.format(language=language), [("text", "\n".join(lines))],
                    SUMMARY_SCHEMA, run.job, run.usage)
    except (vision.Declined, vision.BadOutput, ToolkitError) as exc:  # the moments are paid for: keep them
        run.notes.append(f"The overall summary couldn't be written ({exc}).")
        return None


def _entries(value) -> list:
    """The entries of a list the AI was asked for, whatever it sent instead: one entry, or a text with one entry
    per line or between semicolons (a text isn't taken letter by letter)."""
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    if isinstance(value, str):  # not split at commas: "a red mug, white" is one item
        return [x.strip() for x in re.split(r"[\n;]+", value) if x.strip()]
    return []


def _clean_summary(raw: dict | None) -> dict | None:
    if not raw:
        return None
    people = []
    for p in _entries(raw.get("people")):
        if isinstance(p, dict) and _text(p.get("label")):
            people.append({"label": _text(p.get("label")), "description": _text(p.get("description"))})
        elif isinstance(p, str) and ":" in p:  # "Person A: man in a grey hoodie"
            label, _, description = p.partition(":")
            if label.strip():
                people.append({"label": label.strip(), "description": description.strip()})
    key = []
    for k in _entries(raw.get("key_moments")):
        if not isinstance(k, dict):
            continue
        t = _seconds(k.get("time"))
        if t is None:
            continue
        key.append({"time": max(0.0, t), "what": _text(k.get("what"))})
    key.sort(key=lambda k: k["time"])
    b_roll = []
    for b in _entries(raw.get("b_roll")):
        if not isinstance(b, dict) or not _text(b.get("shows")):
            continue
        t = _seconds(b.get("time"))
        b_roll.append({"time": max(0.0, t) if t is not None else None, "shows": _text(b.get("shows")),
                       "search_terms": _text(b.get("search_terms"))})
    b_roll.sort(key=lambda b: b["time"] if b["time"] is not None else float("inf"))
    items = []
    for it in _entries(raw.get("items")):
        if isinstance(it, str):
            it = {"item": it}
        if not isinstance(it, dict) or not _text(it.get("item")):
            continue
        t = _seconds(it.get("time"))
        items.append({"time": max(0.0, t) if t is not None else None, "item": _text(it.get("item"))})
    items.sort(key=lambda i: i["time"] if i["time"] is not None else float("inf"))
    return {
        "overview": _text(raw.get("overview")),
        "hook": _text(raw.get("hook")),
        "people": people,
        "settings": _text(raw.get("settings")),
        "visual_style": _text(raw.get("visual_style")),
        "key_moments": key,
        "b_roll": b_roll,
        "items": items,
        "sound": _text(raw.get("sound")),
    }


# --------------------------------------------------------------------------- 5. saving

def _transcript_part(transcript: dict, segments: list[dict], duration: float | None) -> dict:
    """What's said, as in a transcript result of the Transcripts tab: the timed lines, the clean text, its numbers
    (words, words a minute) and its paragraphs with their times (only when there are timed lines)."""
    text = captions.to_plain_text(segments)
    part = {"source": transcript["source"], "language": transcript.get("language"), "segments": segments,
            "text": text, "stats": captions.text_stats(text, duration)}
    if segments:
        part["paragraphs"] = captions.to_paragraphs(segments)
    return part


def _output_dir(title: str, ident: str | None) -> Path:
    base = settings.download_dir() / OUTPUT_FOLDER
    stem = uploads.safe_name(title or "Video", "Video")
    stem = os.path.splitext(stem)[0] if os.path.splitext(stem)[1].lower() in (
        ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v") else stem
    stem = stem[:70].rstrip(". ")
    if ident:
        stem += " [" + re.sub(r"[^\w-]", "", ident)[:20] + "]"
    folder = base / stem
    n = 2
    while folder.exists():
        folder = base / f"{stem} ({n})"
        n += 1
    folder.mkdir(parents=True)
    return folder


_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>|~&$])")
# Web links and email addresses: Markdown viewers link them by themselves, and a backslash in one would show and
# break the link. Not in the middle of a word ("awww.so"): viewers don't link that.
_MD_LINK = re.compile(r"(?<![A-Za-z])(?i:https?://)[^\s<>]+|(?<![^\s*_~(])www\.[^\s<>]+"
                      r"|(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _md(text) -> str:
    """AI-written text, safe to put in Markdown: its * _ < [ ~ & and so on show as themselves, links stay links."""
    # One line: a line of its own inside a field could start a code block, a rule or a heading ("~~~", "---", "===").
    text = re.sub(r"\s*[\r\n]\s*", " / ", str(text or "").strip())
    out, last = [], 0
    for link in _MD_LINK.finditer(text):
        out += [_MD_SPECIAL.sub(r"\\\1", text[last:link.start()]), link.group()]
        last = link.end()
    text = "".join(out) + _MD_SPECIAL.sub(r"\\\1", text[last:])
    # Text that starts like a heading, a list item or a numbered list ("1. ") stays plain text.
    text = re.sub(r"^([#+\-=])", r"\\\1", text)
    return re.sub(r"^(\d+)([.)])(?=\s|$)", r"\1\\\2", text)


def to_text(r: dict, markdown: bool = False) -> str:
    h1 = "# " if markdown else ""
    h2 = "## " if markdown else ""
    bullet = "- "
    t = (lambda v: _md(v)) if markdown else (lambda v: "" if v is None else str(v))
    tc = lambda sec: clock(sec, tenths=True)  # noqa: E731
    out = [f"{h1}{t(r['title'])}", ""]
    facts = []
    if r.get("url"):
        facts.append(f"Link: {r['url']}")
    if r.get("author"):
        facts.append(f"By: {t(r['author'])}")
    facts.append(f"Length: {clock(r.get('duration'))}")
    facts.append(f"Described by: {t(r['described_by'])}")
    facts.append(f"Transcript: {t(r['transcript']['source']) if r.get('transcript') else 'none'}")
    out += [(bullet if markdown else "") + f for f in facts] + [""]

    def heading(title: str) -> str:
        return f"{h2}{title}" if markdown else title.upper()

    s = r.get("summary")
    if s:
        for key, title in (("overview", "Summary"), ("hook", "Hook (first seconds)"), ("settings", "Settings"),
                           ("visual_style", "Visual style"), ("sound", "Sound")):
            if s.get(key):
                out += [heading(title), t(s[key]), ""]
    people = (s or {}).get("people") or r.get("people")
    if people:
        out.append(heading("People"))
        out += [f"{bullet}{t(p['label'])}: {t(p['description'])}" for p in people] + [""]
    if s and s.get("key_moments"):
        out.append(heading("Key moments"))
        out += [f"{bullet}{tc(k['time'])} {t(k['what'])}" for k in s["key_moments"]] + [""]
    if s and s.get("items"):
        out.append(heading("Items and products"))
        out += [f"{bullet}{(tc(i['time']) + ' ') if i['time'] is not None else ''}{t(i['item'])}"
                for i in s["items"]] + [""]
    pace = r.get("pacing")
    if pace:
        out.append(heading("Pacing"))
        out += [f"{bullet}{line}" for line in pacing_lines(pace)] + [""]
    if s and s.get("b_roll"):
        out.append(heading("B-roll and stock footage search words"))
        out += [f"{bullet}{(tc(b['time']) + ' ') if b['time'] is not None else ''}{t(b['shows'])}"
                + (f" (search: {t(b['search_terms'])})" if b["search_terms"] else "") for b in s["b_roll"]] + [""]
    if r.get("sounds"):
        out.append(heading("Sounds measured in the audio"))
        out += [f"{bullet}{tc(x['start'])}–{tc(x['end'])} {t(x['label'])}" for x in r["sounds"]] + [""]
    if r.get("on_screen_text"):
        out.append(heading("On-screen text (read by OCR)"))
        out += [f"{bullet}{tc(x['start'])}–{tc(x['end'])} {t(x['text'])}" for x in r["on_screen_text"]] + [""]
    out.append(heading("Timeline"))
    out.append("")
    for m in r["moments"]:
        out.append(("### " if markdown else "") + f"[{tc(m['start'])} – {tc(m['end'])}]")
        # In Markdown each field is a list item: plain lines would run together into one paragraph.
        lead = bullet if markdown else ""
        for key, label in FIELDS:
            if m.get(key):
                out.append(f"{lead}{'**' + label + ':**' if markdown else label + ':'} {t(m[key])}")
        if m.get("speech"):
            out.append(f"{lead}{'**Said:**' if markdown else 'Said:'} \"{t(m['speech'])}\"")
        out.append("")
    if r.get("transcript") and r["transcript"].get("segments"):
        out.append(heading("Full transcript"))
        out.append("")
        out += [f"[{tc(x['start'])}] {t(x['text'])}" + ("  " if markdown else "") for x in r["transcript"]["segments"]]
        out.append("")
    if r.get("notes"):
        out.append(heading("Notes"))
        out += [f"{bullet}{t(n)}" for n in r["notes"]]
    return "\n".join(out).rstrip() + "\n"


def pacing(cuts: list[float] | None, moments: list[dict], duration: float | None) -> dict | None:
    """How fast the video is edited: cuts a minute, shot lengths, the longest shots and how fast the hook cuts.

    From the cuts measured in the video, or (without them) from where the described moments start.
    """
    if not duration or duration <= 0:
        return None
    measured = cuts is not None
    times = cuts if measured else [m["start"] for m in moments[1:]]
    starts = sorted({round(t, 3) for t in times if 0 < t < duration})
    bounds = [0.0, *starts, float(duration)]
    shots = [(a, b) for a, b in zip(bounds, bounds[1:]) if b > a]
    lengths = [b - a for a, b in shots]
    return {
        "measured": measured,
        "cuts": len(starts),
        "cuts_per_minute": round(len(starts) / (duration / 60), 1),
        "average_shot": round(sum(lengths) / len(lengths), 1),
        "median_shot": round(statistics.median(lengths), 1),
        "longest": [{"start": round(a, 2), "end": round(b, 2), "seconds": round(b - a, 1)}
                    for a, b in sorted(shots, key=lambda x: x[0] - x[1])[:3]],
        "first_5s": sum(1 for t in starts if t < 5),
        "first_10s": sum(1 for t in starts if t < 10),
        "first_30s": sum(1 for t in starts if t < 30),
    }


def pacing_lines(p: dict) -> list[str]:
    how = "cuts measured in the video" if p["measured"] else "approximate: counted from where the moments start"
    return [f"{p['cuts']} cuts ({how}): {p['cuts_per_minute']} a minute. A shot lasts {p['average_shot']} s on "
            f"average (median {p['median_shot']} s).",
            f"Cuts in the first 5, 10 and 30 seconds: {p['first_5s']}, {p['first_10s']} and {p['first_30s']}.",
            "Longest shots: " + ", ".join(f"{clock(x['start'], tenths=True)}–{clock(x['end'], tenths=True)} "
                                          f"({x['seconds']} s)"
                                          for x in p["longest"]) + "."]


def _hms(seconds: float) -> str:
    """0:01:05, or 0:01:05.5 between whole seconds (spreadsheets read 01:05 as five past one)."""
    whole, tenth = divmod(int(round(max(0.0, seconds or 0) * 10)), 10)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}" + (f".{tenth}" if tenth else "")


def _cell(value) -> str:
    text = str(value or "")
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text  # not run as a spreadsheet formula


def to_csv(r: dict) -> str:
    """The shot list: one row per moment, for Excel or Google Sheets."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["#", "Start", "End", "Seconds", *[label for _, label in FIELDS], "Said"])
    for i, m in enumerate(r["moments"], 1):
        w.writerow([i, _hms(m["start"]), _hms(m["end"]), round(m["end"] - m["start"], 1),
                    *[_cell(m.get(k)) for k, _ in FIELDS], _cell(m.get("speech"))])
    return "\ufeff" + buf.getvalue()  # the mark tells Excel it's UTF-8


def to_av_script(r: dict) -> str:
    """A two-column A/V script (what's seen beside what's heard), as a web page to open, print or paste."""
    esc = html.escape
    rows = []
    for m in r["moments"]:
        seen = [esc(m.get("shot") or "")]
        if m.get("action"):
            seen.append(esc(m["action"]))
        for key, label in FIELDS:
            if key not in ("shot", "action", "sound") and m.get(key):
                seen.append(f"<b>{esc(label)}:</b> {esc(m[key])}")
        heard = [f"“{esc(m['speech'])}”" if m.get("speech") else "<i>(no speech)</i>"]
        if m.get("sound"):
            heard.append(f"<b>Sound:</b> {esc(m['sound'])}")
        rows.append(f"<tr><td class=t>{clock(m['start'], tenths=True)}<br>–{clock(m['end'], tenths=True)}</td>"
                    f"<td>{'<br>'.join(x for x in seen if x)}</td><td>{'<br>'.join(heard)}</td></tr>")
    source = (f'<p><a href="{esc(r["url"])}">{esc(r["url"])}</a></p>' if r.get("url") else "")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>A/V script: {esc(r['title'])}</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#111}}h1{{font-size:20px}}
table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #bbb;padding:6px 8px;vertical-align:top;text-align:left}}
th{{background:#eee}}td.t{{white-space:nowrap;width:5em}}</style></head><body>
<h1>A/V script: {esc(r['title'])}</h1>{source}
<p>Length {clock(r.get('duration'))}. Described by {esc(r.get('described_by') or '')}. Select the table to copy it into
Google Docs or Word.</p>
<table><thead><tr><th>Time</th><th>Visual (what's seen)</th><th>Audio (what's heard)</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody></table></body></html>
"""


def to_srt(moments: list[dict]) -> str:
    cues = []
    for i, m in enumerate(moments, 1):
        bits = [m.get("action") or m.get("shot") or ""]
        if m.get("on_screen_text"):
            bits.append(f"[Text: {m['on_screen_text']}]")
        text = "\n".join(b for b in bits if b).strip() or "(no description)"
        end = m["end"] if m["end"] > m["start"] else m["start"] + 1
        cues.append(f"{i}\n{clock(m['start'], True)} --> {clock(end, True)}\n{text}\n")
    return "\n".join(cues)


# --------------------------------------------------------------------------- the job

def _cuts_covered(plan: dict, frames: list[dict], duration: float | None = None) -> str:
    """Which cuts have a frame of their own: "each cut", or "112 of the 300 cuts" when there wasn't room for all."""
    cuts = plan.get("cuts")
    if cuts is None:  # ffmpeg's scene changes aren't marked, but thinning may have left some out
        return "each cut" if plan.get("found", 0) <= len(frames) else "some of the cuts"
    marked = {round(f["t"], 3) for f in frames if f.get("cut")}
    last = max((f["t"] for f in frames), default=0.0)
    # A cut in the video's very last instant has no frame after it: count only cuts that could have had one.
    possible = [c for c in cuts if c in marked or (c < last and not (duration and c >= duration - 0.1))]
    got = sum(1 for c in possible if c in marked)
    return "each cut" if got >= len(possible) else f"{got} of the {len(possible)} cuts"


def run(job) -> dict:
    opts = job.options or {}
    s = settings.load()
    detail = opts.get("detail") if opts.get("detail") in framelib.DETAIL_LEVELS else "standard"
    provider_name = opts.get("provider") or s.get("describe_provider") or "claude"
    if provider_name not in vision.PROVIDERS:
        raise ToolkitError("Unknown AI choice.", "Pick one in the Describe tab or in Settings.")
    language = _clean_language(opts.get("language") or s.get("describe_language") or "English")
    force_ai = bool(opts.get("force_ai"))
    provider = vision.get_provider(provider_name)  # complains about a missing key before downloading anything
    if provider is not None:
        provider.check_ready()
    upload_id = opts.get("upload_id")
    settings.ensure_dirs()
    workdir = tempfile.mkdtemp(prefix="describe-", dir=settings.TEMP_DIR)
    started = time.time()
    try:
        notes: list[str] = []
        if upload_id:
            src = uploads.path_for(upload_id)
            if not src:
                raise ToolkitError("The uploaded file isn't there any more.", "Upload it again.")
            video_path, url, platform, ident, transcript = str(src), None, "upload", None, None
            meta = {"title": src.stem, "author": None, "thumbnail": None, "duration": None, "timestamp": None}
        else:
            got = _download(job, job.url, workdir, s["transcript_language"], force_ai)
            video_path, meta, platform, transcript = got["path"], got["meta"], got["platform"], got["transcript"]
            url, ident = job.url, got.get("video_id")
            notes += got["notes"]

        job.check_cancel()
        job.update(0.25, "Checking the video…")
        info = framelib.probe(video_path)
        if not info["has_video"]:
            if platform == "tiktok":  # opened as a video, a slideshow gives only its sound
                raise ToolkitError("This TikTok is a photo slideshow (pictures with sound), so there's no video "
                                   "to describe.", "Use the Transcripts tab to get what's said.")
            raise ToolkitError("This file has sound but no picture, so there's nothing to see.",
                               "Use the Transcripts tab to get what's said.")
        duration = info["duration"] or meta.get("duration") or None

        speech_status = "captions" if transcript is not None else None
        if transcript is None:
            if info["has_audio"]:
                job.update(0.26, "Transcribing what's said…")
                transcript = _transcribe(job, video_path, notes,
                                         "file" if upload_id else "ai" if force_ai else "no captions")
                speech_status = "transcribed" if transcript is not None else "failed"
            else:
                notes.append("The video has no sound.")
                speech_status = "no_audio"
        segments = (transcript or {}).get("segments") or []
        if speech_status in ("captions", "transcribed") and not segments:
            speech_status = "none_found"

        frame_dir = os.path.join(workdir, "frames")
        if not duration:  # browser and screen recordings often don't say how long they are
            job.update(0.42, "Measuring the video…")
            duration = framelib.measure_duration(video_path)
        sound_cues, tagged = ([], False)
        if info["has_audio"]:
            sound_cues, tagged = _measure_sounds(job, video_path, duration, notes)
        sound_cues = sounds.name_hits(sound_cues, [seg["start"] for seg in segments])
        sound_cues = sorted(sound_cues + sounds.from_captions((transcript or {}).get("sound_tags")),
                            key=lambda c: (c["start"], c["end"]))
        job.update(0.46, "Taking frames from the video…")
        read_text = ocr.available()
        frame_list, plan = framelib.extract(video_path, frame_dir, duration, detail, job,
                                            (0.46, 0.47 if read_text else 0.5), hdr=bool(info.get("hdr")),
                                            skip_same=True)
        if not duration:
            duration = frame_list[-1]["t"] + plan["interval"]
        if plan.get("same_skipped"):
            notes.append(f"{plan['same_skipped']} frames looked just like the one before them (a still picture, "
                         "slide or paused screen) and were left out.")
        level = framelib.DETAIL_LEVELS[detail]
        level_name = DETAIL_NAMES.get(detail, detail)
        more = " Choose a higher detail level for more." if detail != "max" else ""
        cuts_covered = _cuts_covered(plan, frame_list, duration)
        if plan["interval"] > level["interval"] * 1.01:
            notes.append(f"To stay within the {level_name} limit of {level['max_frames']} frames, this "
                         f"{clock(duration)} video got a frame about every {plan['interval']:.1f} s (instead of "
                         f"every {level['interval']:g} s), plus one at {cuts_covered}.{more}")
        elif plan["found"] > len(frame_list):
            notes.append(f"{plan['found']} frames were found; {len(frame_list)} spread over the whole video were "
                         f"used to stay within the {level_name} limit.{more}")
        text_track = _read_on_screen_text(job, frame_list, detail, duration, provider is None, notes)

        summary = None
        run_info = None
        if provider is None:
            moments = [{"first_frame": i + 1, **{k: "" for k, _ in FIELDS},
                        "on_screen_text": " | ".join(fr.get("ocr") or [])} for i, fr in enumerate(frame_list)]
            described_by = "No AI (frames and transcript only)"
        else:
            run_info = _Run(provider, len(frame_list), len(_batches(frame_list, provider.batch_frames)), duration,
                            meta, segments, language, job)
            run_info.interval, run_info.cuts_covered, run_info.sounds = plan["interval"], cuts_covered, sound_cues
            if provider.hears_audio and info["has_audio"] and s.get("gemini_listen", True):
                job.update(0.5, "Getting the sound ready for the AI…")
                run_info.audio_path = _soundtrack(video_path, workdir)
            moments = _ai_moments(run_info, frame_list)
            described_by = provider.label
        for m in moments:
            m["start"] = frame_list[m["first_frame"] - 1]["t"]
        for i, m in enumerate(moments):
            m["end"] = moments[i + 1]["start"] if i + 1 < len(moments) else max(duration, m["start"])
        _attach_speech(moments, segments)
        if provider is None:
            _attach_sounds(moments, sound_cues)
        if run_info is not None:
            summary = _clean_summary(_summary(run_info, moments, language))
            notes += run_info.notes
        usage = run_info.usage if run_info is not None else {}

        job.check_cancel()
        job.update(0.97, "Saving the description…")
        folder = _output_dir(meta.get("title") or "Video", ident)
        base = settings.download_dir()
        (folder / "frames").mkdir()
        frame_urls = []
        for i, fr in enumerate(frame_list, 1):
            target = folder / "frames" / f"frame {i:04d} at {clock(fr['t']).replace(':', '-')}.jpg"
            shutil.copyfile(fr["path"], target)
            frame_urls.append(file_entry(str(target), base)["url"])
        for i, m in enumerate(moments):
            last = moments[i + 1]["first_frame"] - 1 if i + 1 < len(moments) else len(frame_list)
            m["frames"] = [{"url": frame_urls[n - 1], "t": frame_list[n - 1]["t"],
                            **({"ocr": frame_list[n - 1]["ocr"]} if "ocr" in frame_list[n - 1] else {})}
                           for n in range(m["first_frame"], last + 1)]
            m.pop("first_frame", None)
            m["missing"] = bool(m.pop("_missing", False))

        cost = provider.cost(usage) if provider is not None and usage else None
        if run_info is not None and run_info.audio_path:
            if run_info.audio_refused:
                notes.append(f"{provider.label} wouldn't take the sound of {len(run_info.audio_refused)} part(s) "
                             "(this happens with some songs), so those parts were described without hearing it.")
        elif provider is not None and info["has_audio"]:
            notes.append("The AI didn't hear the sound itself: " + (
                "music and sound effects were named by a sound recognizer on this computer (its names are best "
                "guesses), and silences and sudden loud sounds were measured." if tagged else
                "it got the silences and sudden loud sounds measured on this computer, and the transcript."
                if sound_cues else "it read the transcript."))
        result = {
            "kind": "describe",
            "url": url,
            "platform": platform,
            "platform_name": "Your file" if platform == "upload" else PLATFORM_NAMES.get(platform, "Web"),
            "title": meta.get("title") or "Untitled",
            "author": meta.get("author"),
            "author_url": meta.get("author_url"),
            "thumbnail": frame_urls[0] if frame_urls else meta.get("thumbnail"),
            "timestamp": meta.get("timestamp"),
            "duration": duration,
            "width": info.get("width"),
            "height": info.get("height"),
            "detail": detail,
            "provider": provider_name,
            "described_by": described_by,
            "language": language,
            "frames_used": len(frame_list),
            "summary": summary,
            "people": ([{"label": k, "description": v} for k, v in run_info.ctx.people.items()]
                       if run_info is not None else []),
            "pacing": pacing(plan.get("cuts"), moments, duration),
            "cuts": plan.get("cuts"),
            "frame_interval": plan["interval"],
            "sounds": sound_cues,
            "on_screen_text": text_track,  # read by OCR: [{start, end, text}], or None when it wasn't read
            "moments": moments,
            "transcript": _transcript_part(transcript, segments, duration) if transcript else None,
            "speech_status": speech_status,  # captions | transcribed | none_found | no_audio | failed
            "usage": ({**usage, "cost_usd": round(cost, 4) if cost is not None else None} if usage else None),
            "notes": notes,
            "seconds": round(time.time() - started, 1),
        }
        files = {}
        for key, name, text in (("txt", "description.txt", to_text(result)),
                                ("md", "description.md", to_text(result, True)),
                                ("srt", "description.srt", to_srt(moments)),
                                ("csv", "shot list.csv", to_csv(result)),
                                ("av", "A-V script.html", to_av_script(result))):
            (folder / name).write_text(text, encoding="utf-8", newline="")
            files[key] = file_entry(str(folder / name), base)
        files["json"] = file_entry(str(folder / "description.json"), base)
        result["files"] = files
        result["folder"] = folder.resolve().relative_to(base.resolve()).as_posix()
        # The full folder too: the download folder in Settings may change later, and the files stay where they are
        result["folder_path"] = str(folder.resolve())
        (folder / "description.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        files["json"]["size"] = (folder / "description.json").stat().st_size
        if upload_id:
            uploads.remove(upload_id)
        return result
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
