"""Describe a whole video in words, moment by moment, with timestamps.

For each moment: the shot and setting, what happens, every person's appearance and expression, the items on screen,
all on-screen text, the editing, and what is said. Steps:
  1. get the video (download a link, or use an uploaded file)
  2. get what is said (the site's captions, else AI transcription)
  3. take still frames: every few seconds and at every cut
  4. show the frames and the transcript to an AI vision model, a part of the video at a time
  5. ask for an overall summary, then save .txt / .md / .json / .srt files and the frames
With "No AI", steps 4-5 are skipped: you get the frames on a timeline with the transcript.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import yt_dlp

from . import captions, settings, transcripts, uploads, vision, whisper_engine
from . import frames as framelib
from .downloader import file_entry
from .errors import ToolkitError, friendly
from .jobs import JobCancelled
from .platforms import PLATFORM_NAMES, classify
from .ytdlp_utils import first_media_entry, make_ydl, meta_from_info, platform_from_info

MAX_TOKENS = 32000
OUTPUT_FOLDER = "Video descriptions"
FIELDS = (  # (key, label) in the order they are shown and saved
    ("shot", "Shot"),
    ("action", "What happens"),
    ("people", "People"),
    ("objects", "Items"),
    ("on_screen_text", "On-screen text"),
    ("editing", "Editing"),
)

SYSTEM_PROMPT = """You turn a video into a complete written description for a scriptwriter who needs to know \
exactly what is on screen at every moment without watching it.

You receive still frames from one part of the video, in time order. Each frame is labeled with its number and \
timestamp. Frames were taken every few seconds and at every cut, so you can't see what happens between two \
frames: describe what the frames show and don't invent motion or events you can't see. You also get what is said \
during this part (from the transcript) and notes about earlier parts of the video.

Group the frames into moments. Start a new moment whenever the shot changes (a cut, a new camera angle, a new \
scene, a new graphic) or something important changes inside the shot (new on-screen text, a person enters or \
leaves, a new action). Frames that look the same belong to the same moment. Every frame belongs to exactly one \
moment, so the moments cover the whole part with no gaps. Identify each moment by the number of its first frame.

For every moment fill in every field. Be concrete: give exact colors, counts, brands, positions and sizes rather \
than vague words. Write "none" when a field has nothing in it.
- shot: the kind of shot and camera (close-up, medium, wide, overhead, handheld, screen recording, animation, \
stock footage, slideshow, talking head...), the setting or location, lighting and main colors.
- action: what happens and what changes across this moment's frames.
- people: everyone visible, each with their label: approximate age range, gender presentation, skin tone, hair, \
facial hair, eyes and glasses, makeup, clothing and accessories, facial expression and emotion, pose and gestures, \
where they are in the frame and what they are doing.
- objects: every notable item: products, food, vehicles, animals, furniture, devices, documents, props, logos and \
brands, maps, charts, screens.
- on_screen_text: all readable text exactly as written, in reading order: captions and subtitles, titles, \
labels, numbers, watermarks, usernames, app or website text, signs, text on clothing or products. Separate \
pieces with " | ". Write [unclear] for text you can't read fully.
- editing: cuts and transitions, zooms, pans, slow motion, split screen, picture-in-picture, overlays, stickers, \
emojis, arrows, highlights, filters, borders, progress bars, b-roll.

Never identify a person from their face or looks. Use a real name only if it is shown on screen or said in the \
transcript, and then say where it came from, for example "Mark (named in the caption)". Otherwise use labels such \
as "Person A (man with a gray beard)". Use the same label for the same person throughout the video: reuse the \
labels in "People seen so far".

Also return "people": everyone visible in this part, with their label and a full description of their \
appearance; and "summary": two or three sentences about what happens in this part, so the description of the \
next part can continue the story.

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
- key_moments: the most important moments, each with its time in seconds and what happens."""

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
    },
    "required": ["moments", "people", "summary"],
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
    },
    "required": ["overview", "hook", "people", "settings", "visual_style", "key_moments"],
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


def clock(seconds: float | None, millis: bool = False) -> str:
    seconds = max(0.0, float(seconds or 0))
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

def _download(job, url: str, workdir: str, lang: str, force_ai: bool) -> dict:
    """Download a link (at most 720p is plenty for frames) and grab captions on the way if there are any."""
    part = _Part(job, 0.02, 0.25)
    link = classify(url)
    if link.kind in transcripts.PROFILE_KINDS:
        raise ToolkitError("That's a channel or profile link, not a single video.",
                           "Paste a link to one video. To pick videos from a channel, use the Analytics tab.")

    def hook(d):
        job.check_cancel()
        if d.get("status") == "downloading":
            info = d.get("info_dict") or {}
            # Separate video and audio files download one after the other: give each its own stretch of the bar.
            two = len(info.get("requested_formats") or []) > 1
            audio = two and info.get("vcodec") == "none"
            lo, hi = (0.85, 1.0) if audio else (0.1, 0.85 if two else 1.0)
            what = "the audio" if audio else "the video"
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
    }
    notes: list[str] = []
    transcript = None
    part.update(0.0, "Reading the video page…")
    with make_ydl(extra) as ydl:
        try:
            info = ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as exc:
            raise ToolkitError(*friendly(exc)) from exc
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
            return {"segments": r["segments"], "source": r["source"], "language": r["language"]}
        except JobCancelled:
            raise
        except Exception:  # noqa: BLE001 - try the captions yt-dlp found instead
            pass
    picked = transcripts.pick_subtitle(entry, lang, False)
    if not picked:
        return None
    track, code, kind = picked
    try:
        raw = transcripts.read_track(ydl, track, workdir)
        segments = captions.clean_segments(captions.parse_any(raw, track.get("ext")))
    except JobCancelled:
        raise
    except Exception:  # noqa: BLE001 - fall back to AI transcription
        return None
    if not segments:
        return None
    name = PLATFORM_NAMES.get(platform, "Site")
    return {"segments": segments, "source": f"{name} captions" + (" (auto-generated)" if kind == "auto" else ""),
            "language": code.replace("-orig", "")}


def _transcribe(job, path: str, notes: list[str]) -> dict | None:
    try:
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


# --------------------------------------------------------------------------- 4. the AI pass

def _said_between(segments: list[dict], start: float, end: float) -> list[dict]:
    return [s for s in segments if s["end"] > start and s["start"] < end]


def _attach_speech(moments: list[dict], segments: list[dict]) -> None:
    """Give every transcript line to the one moment its middle falls in."""
    for m in moments:
        m["speech"] = []
    if not moments:
        return
    starts = [m["start"] for m in moments]
    j = 0
    for seg in sorted(segments, key=lambda s: s["start"]):
        mid = (seg["start"] + seg["end"]) / 2
        while j + 1 < len(starts) and starts[j + 1] <= mid:
            j += 1
        while j > 0 and starts[j] > mid:
            j -= 1
        moments[j]["speech"].append(seg["text"])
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

    def __init__(self):
        self.people: dict[str, str] = {}
        self.summaries: list[tuple[float, str]] = []

    def add_people(self, people) -> None:
        for p in people or []:
            if isinstance(p, str) and ":" in p:  # "Person A: man in a grey hoodie"
                p = dict(zip(("label", "description"), (x.strip() for x in p.split(":", 1))))
            if not isinstance(p, dict):
                continue
            label = _text(p.get("label"))[:120]
            desc = _text(p.get("description"))
            if label and (label not in self.people or len(desc) > len(self.people[label])):
                self.people[label] = desc[:1500]

    def people_text(self) -> str:
        return "\n".join(f"- {k}: {v}" for k, v in list(self.people.items())[:40])


class _Run:
    """Everything a request for one part of the video needs besides its frames."""

    def __init__(self, provider, frames_total, parts_total, duration, meta, segments, language, job):
        self.provider, self.frames_total, self.parts_total = provider, frames_total, parts_total
        self.duration, self.meta, self.segments, self.job = duration, meta, segments, job
        self.system = SYSTEM_PROMPT.format(language=language)
        self.ctx = _Context()
        self.usage: dict = {}
        self.notes: list[str] = []


def _batch_parts(run: _Run, batch, first_index: int, part_no: int, span) -> list:
    meta, ctx = run.meta, run.ctx
    lines = [f"Video: {meta.get('title') or 'Untitled'}" + (f" by {meta['author']}" if meta.get("author") else ""),
             f"Length: {clock(run.duration)}. This is part {part_no} of {run.parts_total}: {clock(span[0])} to "
             f"{clock(span[1])}, frames {first_index} to {first_index + len(batch) - 1} of {run.frames_total}."]
    if ctx.summaries:
        lines.append("\nEarlier in the video:\n" + "\n".join(f"[{clock(t)}] {s}" for t, s in ctx.summaries[-4:]))
    lines.append("\nPeople seen so far:\n" + (ctx.people_text() or "- nobody yet"))
    said = _said_between(run.segments, span[0] - 1, span[1] + 1)
    lines.append("\nSaid during this part (transcript):\n"
                 + ("\n".join(f"[{clock(s['start'])}] {s['text']}" for s in said) or "(nothing)"))
    lines.append("\nThe frames:")
    parts: list[tuple[str, object]] = [("text", "\n".join(lines))]
    for i, fr in enumerate(batch):
        parts.append(("text", f"Frame {first_index + i} at {clock(fr['t'])} ({fr['t']:.1f} s)"))
        with open(fr["path"], "rb") as fh:
            parts.append(("image", fh.read()))
    return parts


def _placeholder(first_index: int, reason: str) -> dict:
    return {"first_frame": first_index, "shot": f"Not described: {reason}", "action": "", "people": "",
            "objects": "", "on_screen_text": "", "editing": "", "_missing": True}


def _describe_batch(run: _Run, batch, first_index: int, part_no: int, span, depth: int = 0) -> list[dict]:
    """Moments for these frames. Splits the batch in two when an answer comes back cut off or garbled."""
    parts = _batch_parts(run, batch, first_index, part_no, span)
    try:
        answer = _ask(run.provider, run.system, parts, MOMENT_SCHEMA, run.job, run.usage)
    except vision.Declined as exc:
        run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: the AI declined it ({exc}).")
        return [_placeholder(first_index, "the AI declined this part.")]
    except vision.BadOutput:
        if len(batch) > 1 and depth < 3:
            half = len(batch) // 2
            mid = batch[half]["t"]
            return (_describe_batch(run, batch[:half], first_index, part_no, (span[0], mid), depth + 1)
                    + _describe_batch(run, batch[half:], first_index + half, part_no, (mid, span[1]), depth + 1))
        run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: the AI's answer couldn't be read.")
        return [_placeholder(first_index, "the AI's answer couldn't be read.")]
    run.ctx.add_people(answer.get("people"))
    if _text(answer.get("summary")):
        run.ctx.summaries.append((span[0], _text(answer["summary"])[:1200]))
    moments = _clean_moments(answer.get("moments"), first_index, len(batch))
    if moments[0].get("_missing"):
        run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: the AI's answer had no usable moments.")
    return moments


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


def _ai_moments(run: _Run, frames: list[dict]) -> list[dict]:
    size = run.provider.batch_frames
    batches = [frames[i:i + size] for i in range(0, len(frames), size)]
    moments: list[dict] = []
    described = failed_in_a_row = 0
    for b, batch in enumerate(batches):
        run.job.check_cancel()
        end = batches[b + 1][0]["t"] if b + 1 < len(batches) else max(run.duration or 0, batch[-1]["t"])
        span = (batch[0]["t"], end)
        if failed_in_a_row >= 2:  # the AI keeps failing: keep what was paid for instead of failing the whole job
            moments.append(_placeholder(b * size + 1, "stopped after the AI failed twice in a row."))
            continue
        run.job.update(0.5 + 0.42 * b / len(batches),
                       f"Describing the video with {run.provider.label}… part {b + 1} of {len(batches)}")
        try:
            moments.extend(_describe_batch(run, batch, b * size + 1, b + 1, span))
        except JobCancelled:
            raise
        except ToolkitError as exc:
            if not described:
                raise  # nothing done yet (wrong key, no credit…): just show the error
            failed_in_a_row += 1
            run.notes.append(f"{clock(span[0])}–{clock(span[1])} wasn't described: {exc}")
            moments.append(_placeholder(b * size + 1, "the AI service failed for this part."))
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
             f"Length: {clock(run.duration)}", "", "People seen:", ctx.people_text() or "- nobody", ""]
    if provider.name == "ollama":  # small local models have a small memory: send the part summaries instead
        lines.append("What happens, part by part:")
        lines += [f"[{clock(t)}] {s}" for t, s in ctx.summaries]
    else:
        lines.append("Moments:")
        for m in moments:
            if m.get("_missing"):
                continue
            bits = [m.get("shot"), m.get("action")]
            for key, label in (("people", "People"), ("on_screen_text", "Text"), ("editing", "Editing")):
                if m.get(key):
                    bits.append(f"{label}: {m[key]}")
            lines.append(f"[{clock(m['start'])}–{clock(m['end'])}] " + " / ".join(b for b in bits if b))
    lines += ["", "Transcript:"]
    lines += [f"[{clock(s['start'])}] {s['text']}" for s in run.segments] or ["(no speech)"]
    try:
        return _ask(provider, SUMMARY_PROMPT.format(language=language), [("text", "\n".join(lines))],
                    SUMMARY_SCHEMA, run.job, run.usage)
    except (vision.Declined, vision.BadOutput, ToolkitError) as exc:  # the moments are paid for: keep them
        run.notes.append(f"The overall summary couldn't be written ({exc}).")
        return None


def _clean_summary(raw: dict | None) -> dict | None:
    if not raw:
        return None
    people = []
    for p in raw.get("people") or []:
        if isinstance(p, dict) and _text(p.get("label")):
            people.append({"label": _text(p.get("label")), "description": _text(p.get("description"))})
        elif isinstance(p, str) and ":" in p:  # "Person A: man in a grey hoodie"
            label, _, description = p.partition(":")
            people.append({"label": label.strip(), "description": description.strip()})
    key = []
    for k in raw.get("key_moments") or []:
        if not isinstance(k, dict):
            continue
        t = _seconds(k.get("time"))
        if t is None:
            continue
        key.append({"time": max(0.0, t), "what": _text(k.get("what"))})
    key.sort(key=lambda k: k["time"])
    return {
        "overview": _text(raw.get("overview")),
        "hook": _text(raw.get("hook")),
        "people": people,
        "settings": _text(raw.get("settings")),
        "visual_style": _text(raw.get("visual_style")),
        "key_moments": key,
    }


# --------------------------------------------------------------------------- 5. saving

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


def to_text(r: dict, markdown: bool = False) -> str:
    h1 = "# " if markdown else ""
    h2 = "## " if markdown else ""
    bullet = "- "
    out = [f"{h1}{r['title']}", ""]
    facts = []
    if r.get("url"):
        facts.append(f"Link: {r['url']}")
    if r.get("author"):
        facts.append(f"By: {r['author']}")
    facts.append(f"Length: {clock(r.get('duration'))}")
    facts.append(f"Described by: {r['described_by']}")
    facts.append(f"Transcript: {r['transcript']['source'] if r.get('transcript') else 'none'}")
    out += [(bullet if markdown else "") + f for f in facts] + [""]
    s = r.get("summary")
    if s:
        for key, title in (("overview", "Summary"), ("hook", "Hook (first seconds)"), ("settings", "Settings"),
                           ("visual_style", "Visual style")):
            if s.get(key):
                out += [f"{h2}{title.upper() if not markdown else title}", s[key], ""]
        if s.get("people"):
            out.append(f"{h2}{'PEOPLE' if not markdown else 'People'}")
            out += [f"{bullet}{p['label']}: {p['description']}" for p in s["people"]] + [""]
        if s.get("key_moments"):
            out.append(f"{h2}{'KEY MOMENTS' if not markdown else 'Key moments'}")
            out += [f"{bullet}{clock(k['time'])} {k['what']}" for k in s["key_moments"]] + [""]
    out.append(f"{h2}{'TIMELINE' if not markdown else 'Timeline'}")
    out.append("")
    for m in r["moments"]:
        out.append(("### " if markdown else "") + f"[{clock(m['start'])} – {clock(m['end'])}]")
        for key, label in FIELDS:
            if m.get(key):
                out.append(f"{'**' + label + ':**' if markdown else label + ':'} {m[key]}")
        if m.get("speech"):
            out.append(f"{'**Said:**' if markdown else 'Said:'} \"{m['speech']}\"")
        out.append("")
    if r.get("transcript") and r["transcript"].get("segments"):
        out.append(f"{h2}{'FULL TRANSCRIPT' if not markdown else 'Full transcript'}")
        out.append("")
        out += [f"[{clock(s['start'])}] {s['text']}" + ("  " if markdown else "") for s in r["transcript"]["segments"]]
        out.append("")
    if r.get("notes"):
        out.append(f"{h2}{'NOTES' if not markdown else 'Notes'}")
        out += [f"{bullet}{n}" for n in r["notes"]]
    return "\n".join(out).rstrip() + "\n"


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
            raise ToolkitError("This file has sound but no picture, so there's nothing to see.",
                               "Use the Transcripts tab to get what's said.")
        duration = info["duration"] or meta.get("duration") or None

        if transcript is None:
            if info["has_audio"]:
                job.update(0.26, "Transcribing what's said…")
                transcript = _transcribe(job, video_path, notes)
            else:
                notes.append("The video has no sound.")
        segments = (transcript or {}).get("segments") or []

        frame_dir = os.path.join(workdir, "frames")
        if not duration:  # browser and screen recordings often don't say how long they are
            job.update(0.42, "Measuring the video…")
            duration = framelib.measure_duration(video_path)
        job.update(0.42, "Taking frames from the video…")
        frame_list, plan = framelib.extract(video_path, frame_dir, duration, detail, job, (0.42, 0.5),
                                            hdr=bool(info.get("hdr")))
        if not duration:
            duration = frame_list[-1]["t"] + plan["interval"]
        if plan["found"] > len(frame_list):
            notes.append(f"{plan['found']} frames were found; {len(frame_list)} spread over the whole video were "
                         f"used to stay within the '{detail}' detail limit."
                         + (" Choose a higher detail level for more." if detail != "max" else ""))

        summary = None
        run_info = None
        if provider is None:
            moments = [{"first_frame": i + 1, **{k: "" for k, _ in FIELDS}} for i in range(len(frame_list))]
            described_by = "No AI (frames and transcript only)"
        else:
            run_info = _Run(provider, len(frame_list), -(-len(frame_list) // provider.batch_frames), duration, meta,
                            segments, language, job)
            moments = _ai_moments(run_info, frame_list)
            described_by = provider.label
        for m in moments:
            m["start"] = frame_list[m["first_frame"] - 1]["t"]
        for i, m in enumerate(moments):
            m["end"] = moments[i + 1]["start"] if i + 1 < len(moments) else max(duration, m["start"])
        _attach_speech(moments, segments)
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
            m["frames"] = [{"url": frame_urls[n - 1], "t": frame_list[n - 1]["t"]}
                           for n in range(m["first_frame"], last + 1)]
            m.pop("first_frame", None)
            m["missing"] = bool(m.pop("_missing", False))

        cost = provider.cost(usage) if provider is not None and usage else None
        if provider is not None:
            notes.append("Sounds and music aren't described: the AI sees still frames and reads the transcript, "
                         "it doesn't listen to the audio.")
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
            "moments": moments,
            "transcript": ({"source": transcript["source"], "language": transcript.get("language"),
                            "segments": segments} if transcript else None),
            "usage": ({**usage, "cost_usd": round(cost, 4) if cost is not None else None} if usage else None),
            "notes": notes,
            "seconds": round(time.time() - started, 1),
        }
        files = {}
        for name, text in (("description.txt", to_text(result)), ("description.md", to_text(result, True)),
                           ("description.srt", to_srt(moments))):
            (folder / name).write_text(text, encoding="utf-8")
            files[name.split(".")[-1]] = file_entry(str(folder / name), base)
        files["json"] = file_entry(str(folder / "description.json"), base)
        result["files"] = files
        result["folder"] = folder.resolve().relative_to(base.resolve()).as_posix()
        (folder / "description.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        files["json"]["size"] = (folder / "description.json").stat().st_size
        if upload_id:
            uploads.remove(upload_id)
        return result
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
