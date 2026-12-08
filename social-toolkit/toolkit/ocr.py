"""Read the text shown on screen in video frames, word for word, on this computer.

AI vision models read on-screen text well but tend to "fix" it into something plausible: a price, a date or an
@handle comes out slightly wrong. An OCR program copies what is written, so its lines go to the AI as hints with
each frame, and without an AI they are the on-screen text itself.

It uses RapidOCR (PP-OCR models run with onnxruntime), an optional part the Start file installs. It reads English
and other Latin-alphabet text best; other scripts come out as low-score guesses, which are dropped.
"""

from __future__ import annotations

import threading
from functools import lru_cache

MIN_SCORE = 0.8  # lines read with less confidence than this are left out (other scripts score about 0.5)
MAX_LINES, MAX_CHARS = 40, 300  # per frame and per line, so a page of small print can't flood the AI request
# A frame is only given the last frame's reading when it is practically the same picture: no patch of a grey copy
# THUMB px on its long side (5 px square in a 1280 px frame) changed by SAME_LEVELS grey levels. Measured on video:
# a one-digit change in 14-16 px text ("$09" to "$89") moves a patch by 10 or more, a still picture by 0 to 3. A
# copied reading must never hide a changed number, so film grain (4 to 12) just means the frame is read again.
# (An average over the whole picture would miss a changed caption: it is a tiny part of the frame.)
THUMB, SAME_LEVELS = 256, 4
# A line that drops out of one frame read and is back in the next is one line on screen, not two.
MISSES_ALLOWED = 1

_lock = threading.Lock()  # one frame at a time: the engine isn't made for parallel calls, and each uses all cores
_engine = None


@lru_cache(maxsize=1)
def available() -> bool:
    """The on-screen text reader is installed and loads."""
    try:
        import cv2  # noqa: F401
        import onnxruntime  # noqa: F401
        import rapidocr  # noqa: F401
        return True
    except Exception:  # noqa: BLE001 - not installed, or a broken install: the AI reads the text alone
        return False


def _get_engine():
    global _engine
    if _engine is None:
        from rapidocr import RapidOCR

        # The direction classifier turns some long upright lines upside down and garbles them (RapidOCR #744);
        # video text is upright anyway.
        engine = RapidOCR(params={"Global.use_cls": False, "Global.log_level": "error", "Global.text_score": 0.6})
        _faster_detector(engine)
        _engine = engine
    return _engine


def _faster_detector(engine) -> None:
    """Load the text finder with tiny numbers rounded to zero, which is about 20% faster on a CPU.

    Its model has about 256,000 such tiny weights, which processors handle slowly (RapidOCR #743). This reaches
    into RapidOCR's insides, so anything unexpected just keeps the normal text finder.
    """
    try:
        import onnxruntime as ort

        wrapper = engine._load_det_model().session
        old = wrapper.session
        opts = ort.SessionOptions()
        opts.log_severity_level = 4
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.add_session_config_entry("session.set_denormal_as_zero", "1")
        wrapper.session = ort.InferenceSession(str(old._model_path), opts, providers=old.get_providers())
    except Exception:  # noqa: BLE001
        pass


def _load(path: str):
    """The frame as a picture for OpenCV (read as bytes: cv2.imread can't open paths with accents on Windows)."""
    import cv2
    import numpy as np

    with open(path, "rb") as fh:
        data = np.frombuffer(fh.read(), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read the picture {path}")
    return img


def _thumb(img):
    import cv2
    import numpy as np

    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = grey.shape
    scale = min(1.0, THUMB / max(h, w))  # the frame's own shape: a squashed copy blurs one direction more
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return cv2.resize(grey, size, interpolation=cv2.INTER_AREA).astype(np.int16)


def _keep(text: str, score) -> str | None:
    """The line, tidied, if it's worth keeping: read with confidence, and more than one letter or digit."""
    text = " ".join(str(text or "").split())[:MAX_CHARS]
    try:
        sure = float(score) >= MIN_SCORE
    except (TypeError, ValueError):
        sure = False
    if not sure or len(text) < 2 or not any(ch.isalnum() for ch in text):
        return None
    return text


def _reading_order(found: list[tuple[list, str]]) -> list[str]:
    """Lines top to bottom, and left to right within a row. found: (box as 4 corner points, text)."""
    placed = []
    for box, text in found:
        ys = [float(p[1]) for p in box]
        placed.append((min(ys), max(ys), min(float(p[0]) for p in box), text))
    placed.sort()
    rows: list[list[tuple]] = []
    for line in placed:
        middle = (line[0] + line[1]) / 2
        if rows and rows[-1][0][0] <= middle <= rows[-1][0][1]:  # beside the first line of the row
            rows[-1].append(line)
        else:
            rows.append([line])
    return [line[3] for row in rows for line in sorted(row, key=lambda x: x[2])]


def read_image(img) -> list[str]:
    """The lines of text in one picture (an OpenCV image), in reading order."""
    with _lock:
        result = _get_engine()(img)
    boxes = getattr(result, "boxes", None)
    texts = getattr(result, "txts", None) or ()
    scores = getattr(result, "scores", None) or ()
    if boxes is None:
        return []
    found = []
    for box, text, score in zip(boxes, texts, scores):
        kept = _keep(text, score)
        if kept:
            found.append((box, kept))
    return _reading_order(found)[:MAX_LINES]


def read_frames(frames: list[dict], job=None, progress=(0.0, 1.0), every: int = 1) -> int:
    """Read the text in each frame into frame["ocr"]: its lines in reading order. Returns how many were read.

    A frame that looks the same as the last frame read gets that frame's lines. With every=2, only every 2nd
    frame is looked at, plus each frame that starts a new shot and the last frame; a frame passed over gets the
    lines that are in both frames around it. (Maximum detail has up to 600 frames: this keeps the wait near
    that of High detail, which has up to 300.)
    """
    lo, hi = progress
    read = 0
    last = None  # (thumbnail, lines) of the last frame really read
    passed = every  # frames passed over since the last one looked at
    for i, fr in enumerate(frames):
        if job is not None:
            job.check_cancel()
            job.update(lo + (hi - lo) * i / max(1, len(frames)),
                       f"Reading the text on screen… {int(100 * i / max(1, len(frames)))}%")
        if passed + 1 < every and not fr.get("cut") and i != len(frames) - 1:
            passed += 1
            continue
        try:
            img = _load(fr["path"])
        except (OSError, ValueError):  # a damaged frame: it gets the lines around it, like a frame passed over
            continue
        passed = 0
        thumb = _thumb(img)
        # Compared with the frame really read, not the last copy: a slow fade must not creep past the check.
        if last is not None and thumb.shape == last[0].shape and int(abs(thumb - last[0]).max()) < SAME_LEVELS:
            fr["ocr"] = list(last[1])
            continue
        fr["ocr"] = read_image(img)
        read += 1
        last = (thumb, fr["ocr"])
    _fill_between(frames)
    if job is not None:
        job.update(hi)
    return read


def _fill_between(frames: list[dict]) -> None:
    """Frames that weren't read get the lines on screen both just before and just after them."""
    before = None
    gap: list[dict] = []
    for fr in frames:
        if "ocr" not in fr:
            gap.append(fr)
            continue
        if gap:
            after = {_key(line) for line in fr["ocr"]}
            common = [line for line in (before or []) if _key(line) in after]
            for g in gap:
                g["ocr"] = list(common)
            gap = []
        before = fr["ocr"]


def _key(line: str) -> str:
    """What two readings of one line have in common: OCR drops or adds spaces and stray marks from frame to frame
    ("5 GROCERY HACKS", "5 GROCERYHACKS", "5 GROCERY'HACKS")."""
    return "".join(ch for ch in line.casefold() if ch.isalnum()) or line


def text_track(frames: list[dict], duration: float | None = None) -> list[dict]:
    """The on-screen text as a timeline: [{start, end, text}], one entry for each stretch a line stays on screen.

    A line starts at the first frame it is read in and ends at the first frame it's gone from (the end of the video
    for the last frames). It may be missed in one frame without being split in two. When it was read in slightly
    different ways, the reading seen most often is kept.
    """
    seen = [fr for fr in frames if "ocr" in fr]
    track: list[dict] = []
    showing: dict[str, dict] = {}  # line -> its entry, while it's on screen
    for fr in seen:
        here: dict[str, str] = {}
        for line in fr["ocr"]:
            here.setdefault(_key(line), line)
        for key in list(showing):
            entry = showing[key]
            if key in here:
                entry["_missed"], entry["_gone"] = 0, None
                continue
            entry["_missed"] += 1
            if entry["_gone"] is None:
                entry["_gone"] = fr["t"]
            if entry["_missed"] > MISSES_ALLOWED:
                entry["end"] = entry["_gone"]
                del showing[key]
        for key, line in here.items():
            if key not in showing:
                showing[key] = {"start": fr["t"], "end": None, "_readings": {}, "_missed": 0, "_gone": None}
                track.append(showing[key])
            readings = showing[key]["_readings"]
            readings[line] = readings.get(line, 0) + 1
    if seen:
        end = max(float(duration or 0), seen[-1]["t"])
        for entry in showing.values():
            entry["end"] = entry["_gone"] if entry["_gone"] is not None else end
    out = []
    for entry in track:
        start, end = round(float(entry["start"]), 3), round(float(entry["end"]), 3)
        text = max(entry["_readings"], key=entry["_readings"].get)  # ties: the first one read
        out.append({"start": start, "end": max(start, end), "text": text})
    out.sort(key=lambda e: e["start"])  # stable: lines that appear together stay in reading order
    return out
