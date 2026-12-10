"""Caption parsing (WebVTT, SRT, YouTube json3, TikTok json) and transcript text helpers."""

from __future__ import annotations

import html
import json
import re

Segment = dict  # {"start": float, "end": float, "text": str}

_TAG_RE = re.compile(r"<[^>]+>")
_SOUND_RE = re.compile(
    r"[\[(](?:music|applause|laughter|laughs|laughing|cheering|cheers|inaudible|silence|noise|foreign|"
    r"sound|sounds|music playing|upbeat music|background music|instrumental|__|♪+)[\])]|♪+",
    re.I,
)
_TIME_RE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?")
_WORD_RE = re.compile(r"[\w'’]+(?:[-–][\w'’]+)*", re.UNICODE)


def _ts(value: str) -> float:
    m = _TIME_RE.search(value)
    if not m:
        return 0.0
    hours, minutes, seconds, frac = m.groups()
    total = int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    if frac:
        total += int(frac.ljust(3, "0")) / 1000
    return float(total)


def _cue_blocks(text: str):
    """Yield (start, end, [lines]) for every cue in a VTT/SRT file.

    A cue's text runs from its timing line to the next blank line. Files that leave out the blank
    lines still split correctly, because every timing line starts a new cue.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").split("\n")
    cue, closed = None, False
    for i, line in enumerate(lines):
        if "-->" in line:
            if cue:
                yield cue
            start_s, _, end_s = line.partition("-->")
            cue, closed = (_ts(start_s), _ts(end_s.strip().split(" ")[0]), []), False
            continue
        if cue is None or closed:
            continue  # header, NOTE/STYLE blocks, cue numbers and ids between cues
        if not line.strip():
            closed = True
            continue
        if line.strip().isdigit() and i + 1 < len(lines) and "-->" in lines[i + 1]:
            continue  # the next cue's number, in an SRT file without blank lines
        cue[2].append(line)
    if cue:
        yield cue


def _clean_line(line: str) -> str:
    line = _TAG_RE.sub("", line)
    line = html.unescape(line)
    return re.sub(r"\s+", " ", line).strip()


def parse_vtt(text: str) -> list[Segment]:
    """Parse WebVTT, collapsing YouTube's 'rolling' auto-captions where each line repeats."""
    segments: list[Segment] = []
    last_line = None
    for start, end, body in _cue_blocks(text):
        if end - start < 0.05:  # YouTube's 10ms transition cues
            continue
        for raw in body:
            line = _clean_line(raw)
            if not line or line == last_line:
                continue
            segments.append({"start": start, "end": end, "text": line})
            last_line = line
    return segments


def parse_srt(text: str) -> list[Segment]:
    segments = []
    for start, end, body in _cue_blocks(text):
        line = " ".join(_clean_line(b) for b in body)
        if line:
            segments.append({"start": start, "end": end, "text": line})
    return segments


def parse_json3(data) -> list[Segment]:
    """YouTube's json3 caption format."""
    if isinstance(data, str):
        data = json.loads(data)
    segments = []
    for event in data.get("events") or []:
        segs = event.get("segs")
        if not segs:
            continue
        line = _clean_line("".join(s.get("utf8", "") for s in segs))
        if not line:
            continue
        start = (event.get("tStartMs") or 0) / 1000
        end = start + (event.get("dDurationMs") or 0) / 1000
        segments.append({"start": start, "end": end, "text": line})
    return segments


def parse_tiktok_json(data) -> list[Segment]:
    if isinstance(data, str):
        data = json.loads(data)
    segments = []
    for item in data.get("utterances") or []:
        line = _clean_line(item.get("text") or "")
        if line:
            segments.append({"start": (item.get("start_time") or 0) / 1000,
                             "end": (item.get("end_time") or 0) / 1000, "text": line})
    return segments


def parse_any(text: str, ext: str | None = None) -> list[Segment]:
    ext = (ext or "").lower()
    stripped = text.lstrip("﻿ \n\r\t")
    if ext in ("json3", "json") or stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except ValueError:
            return []
        if isinstance(data, dict) and "events" in data:
            return parse_json3(data)
        if isinstance(data, dict) and "utterances" in data:
            return parse_tiktok_json(data)
        return []
    if ext == "vtt" or stripped.startswith("WEBVTT"):
        return parse_vtt(text)
    return parse_srt(text)


_NOT_SOUNDS = ("inaudible", "foreign", "__")  # "[Foreign]" is speech in another language


def sound_tags(segments: list[Segment]) -> list[dict]:
    """The sound notes in captions ([Music], [Applause], ♪…) with their times: {start, end, label}.

    Run it on the parsed captions, before clean_segments() takes the notes out of the text.
    """
    tags: list[dict] = []
    for seg in segments:
        text = _clean_line(str(seg.get("text") or ""))
        start = float(seg.get("start") or 0)
        end = max(float(seg.get("end") or start), start)
        for m in _SOUND_RE.finditer(text):
            inner = m.group(0).strip("[]() ").strip()
            if not inner or inner.lower() in _NOT_SOUNDS:
                continue
            label = "Music" if set(inner) <= {"♪"} else inner[:1].upper() + inner[1:].lower()
            if tags and tags[-1]["label"] == label and start - tags[-1]["end"] < 1.0:
                tags[-1]["end"] = max(tags[-1]["end"], end)
            elif not (tags and tags[-1]["label"] == label and tags[-1]["start"] == start):
                tags.append({"start": round(start, 3), "end": round(end, 3), "label": label})
    return tags


def clean_segments(segments: list[Segment], remove_sound_tags: bool = True) -> list[Segment]:
    """Tidy text, drop empty pieces and sound tags like [Music], and fix overlapping times."""
    cleaned: list[Segment] = []
    for seg in segments:
        text = _clean_line(str(seg.get("text") or ""))
        if remove_sound_tags:
            text = re.sub(r"\s+", " ", _SOUND_RE.sub(" ", text)).strip()
        if not text or re.fullmatch(r"[\W_]+", text):
            continue
        start = float(seg.get("start") or 0)
        end = float(seg.get("end") or start)
        if cleaned and cleaned[-1]["text"] == text and start - cleaned[-1]["end"] < 1.0:
            cleaned[-1]["end"] = max(cleaned[-1]["end"], end)
            continue
        cleaned.append({"start": round(start, 3), "end": round(max(end, start), 3), "text": text})
    for current, nxt in zip(cleaned, cleaned[1:]):
        if current["end"] > nxt["start"] >= current["start"]:
            current["end"] = nxt["start"]
    return cleaned


def _ends_sentence(text: str) -> bool:
    return text.rstrip().endswith((".", "!", "?", "…", '."', '!"', '?"', ".”", "!”", "?”"))


def _paragraph_groups(segments: list[Segment]) -> list[list[Segment]]:
    """The caption pieces of each paragraph: a new paragraph on long pauses or every ~120 words."""
    groups: list[list[Segment]] = []
    current: list[Segment] = []
    length = 0
    prev_end = None
    for seg in segments:
        gap = (seg["start"] - prev_end) if prev_end is not None else 0
        if current and (
            (gap >= 2.5 and _ends_sentence(current[-1]["text"]))
            or gap >= 6
            or (length >= 550 and _ends_sentence(current[-1]["text"]))
            or length >= 1100
        ):
            groups.append(current)
            current, length = [], 0
        current.append(seg)
        length += len(seg["text"]) + 1
        prev_end = seg["end"]
    if current:
        groups.append(current)
    return groups


def _paragraph_text(group: list[Segment]) -> str:
    return re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", " ".join(seg["text"] for seg in group))).strip()


def to_paragraphs(segments: list[Segment]) -> list[dict]:
    """The readable paragraphs of to_plain_text, each with the time it starts and ends: [{start, end, text}]."""
    out = []
    for group in _paragraph_groups(segments):
        text = _paragraph_text(group)
        if text:  # caption pieces that are only spaces (never after clean_segments)
            out.append({"start": round(float(group[0]["start"]), 3),
                        "end": round(max(float(seg["end"]) for seg in group), 3), "text": text})
    return out


def to_plain_text(segments: list[Segment]) -> str:
    """Join caption pieces into readable paragraphs (new paragraph on long pauses or every ~120 words): the texts of
    to_paragraphs, one blank line between them."""
    return "\n\n".join(_paragraph_text(group) for group in _paragraph_groups(segments))


def count_words(text: str) -> int:
    return len(_WORD_RE.findall(text or ""))


def text_stats(text: str, duration: float | None) -> dict:
    words = count_words(text)
    duration = float(duration or 0)
    return {
        "words": words,
        "characters": len(text or ""),
        "duration": round(duration, 1) if duration else None,
        "wpm": round(words / (duration / 60)) if duration >= 5 and words else None,
        "read_minutes": round(words / 150, 1) if words else 0,
    }


def lang_matches(code: str, wanted: str) -> bool:
    """Does a caption language code (en, en-US, eng-US, en-orig...) match the wanted language (en)?"""
    code = (code or "").lower().replace("_", "-")
    wanted = (wanted or "").lower()
    if not code or not wanted:
        return False
    base = code.split("-")[0]
    return base == wanted or base == ISO639_2.get(wanted) or code == wanted


ISO639_2 = {
    "en": "eng", "es": "spa", "fr": "fra", "de": "deu", "pt": "por", "it": "ita", "ja": "jpn",
    "ko": "kor", "zh": "zho", "ar": "ara", "hi": "hin", "ru": "rus", "id": "ind", "tl": "fil",
    "fil": "fil", "tr": "tur", "vi": "vie", "th": "tha", "nl": "nld", "pl": "pol", "sv": "swe",
    "ms": "msa", "uk": "ukr", "ro": "ron", "el": "ell", "he": "heb", "cs": "ces", "hu": "hun",
    "da": "dan", "fi": "fin", "no": "nor", "bn": "ben", "ur": "urd", "fa": "fas",
}
