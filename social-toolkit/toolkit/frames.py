"""Look inside a video file with ffmpeg: its length and picture size, and still frames at the moments that matter.

Frames are the first frame, one every few seconds, and the first frame after every cut. Cuts are found in a quick
first pass over a tiny copy of the video, the way PySceneDetect's adaptive detector does it: each frame's colours
are compared with the frame before, and a cut is a change that stands out from the changes around it. That finds
cuts between dark shots and ignores shaky handheld footage, which a fixed threshold gets wrong. Without numpy,
ffmpeg's own scene score with a fixed threshold is used instead. Long videos get a wider spacing so the total
stays under a limit, and frames that look exactly like the one before can be left out.
"""

from __future__ import annotations

import bisect
import heapq
import os
import re
import subprocess
import threading

try:
    import numpy as _np
except ImportError:  # numpy comes with the core install; without it the fixed scene threshold is used
    _np = None

from .errors import ToolkitError
from .jobs import JobCancelled
from .ytdlp_utils import ffmpeg_path

# interval: seconds between regular frames; min_gap: closest two frames may be (at cuts);
# max_frames: upper limit for the whole video; edge: longest side of each frame in pixels.
DETAIL_LEVELS = {
    "standard": {"interval": 2.0, "min_gap": 1.0, "max_frames": 150, "edge": 1024},
    "high": {"interval": 1.0, "min_gap": 0.5, "max_frames": 300, "edge": 1024},
    "max": {"interval": 0.5, "min_gap": 0.25, "max_frames": 600, "edge": 1280},
}
SCENE_THRESHOLD = 0.3  # only without numpy

# Cut finding: frames per second and size of the tiny copy, how far a frame's change must stand out from the
# average change of the CUT_WINDOW frames on each side, the smallest change that can be a cut (0-255 colour
# levels) and the shortest shot in seconds (a flash or a fade can't make two cuts in a row).
AN_FPS, AN_W, AN_H = 10, 128, 72
CUT_RATIO, CUT_WINDOW, CUT_MIN_SCORE, MIN_SHOT = 3.0, 2, 15.0, 0.6
MAX_CUT_TERMS = 400  # cut frames asked of ffmpeg by time; keeps its command line short enough for Windows
# A frame "looks the same" as the last one kept when no patch of a grey copy THUMB px on its long side (4 px
# square in a 1024 px frame, never smaller) changed by SAME_LEVELS grey levels, ocr.py's rule: a changed digit
# in small on-screen text moves a patch by 10 or more, a still picture's compression noise by about 1. A frame
# is kept at least every KEEP_ALIVE seconds anyway.
THUMB, SAME_LEVELS, KEEP_ALIVE = 256, 4, 12.0
# ffmpeg can "play" text files as ANSI art (and a few other text-art formats); those are not videos.
_TEXT_FORMATS = {"tty", "bin", "xbin", "adf", "idf"}
_TEXT_CODECS = {"ansi", "bintext", "xbin", "idf"}

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _ffmpeg() -> str:
    path = ffmpeg_path()
    if not path:
        raise ToolkitError("ffmpeg is missing.", "Close the app and run the Start file again.")
    return path


def _seconds(text: str) -> float | None:
    m = re.match(r"(\d+):(\d+):(\d+(?:\.\d+)?)", text.strip())
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def probe(path: str) -> dict:
    """Duration, picture size and whether there is sound, read from ffmpeg's description of the file."""
    proc = subprocess.run([_ffmpeg(), "-hide_banner", "-i", path], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    text = proc.stderr or ""
    if "Invalid data found" in text or ("Stream #" not in text):
        raise ToolkitError("This file isn't a video or audio file the app can read.",
                           "Try another file, or download the video again.")
    fmt = re.search(r"Input #0, ([\w,]+), from", text)
    if fmt and set(fmt.group(1).split(",")) & _TEXT_FORMATS:
        raise ToolkitError("This file isn't a video or audio file the app can read.",
                           "Try another file, or download the video again.")
    info = {"duration": None, "start": 0.0, "width": None, "height": None, "has_video": False, "has_audio": False,
            "hdr": False}
    m = re.search(r"Duration:\s*([\d:.]+)(?:,\s*start:\s*(-?[\d.]+))?", text)
    if m:
        info["duration"] = _seconds(m.group(1))
        if m.group(2):
            try:
                info["start"] = float(m.group(2))
            except ValueError:
                pass
    rotated = re.search(r"rotation of (-?\d+(?:\.\d+)?) degrees", text) or re.search(r"rotate\s*:\s*(-?\d+)", text)
    for line in text.splitlines():
        if "Stream #" not in line:
            continue
        if ": Video:" in line and not info["has_video"]:
            if "attached pic" in line:  # cover art inside an audio file is not a video picture
                continue
            codec = re.search(r": Video:\s*(\w+)", line)
            if codec and codec.group(1).lower() in _TEXT_CODECS:
                continue
            info["has_video"] = True
            size = re.search(r",\s*(\d{2,5})x(\d{2,5})", line)
            if size:
                info["width"], info["height"] = int(size.group(1)), int(size.group(2))
                sar = re.search(r"SAR (\d+):(\d+)", line)
                if sar and int(sar.group(1)) and int(sar.group(2)) and sar.group(1) != sar.group(2):
                    # Non-square pixels (camcorder, DVD): report the size the picture is shown at.
                    info["width"] = round(info["width"] * int(sar.group(1)) / int(sar.group(2)) / 2) * 2
            # HDR (iPhone HLG, HDR10): needs tone mapping or the frames come out grey and flat
            info["hdr"] = bool(re.search(r"smpte2084|arib-std-b67", line))
        elif ": Audio:" in line:
            info["has_audio"] = True
    if rotated and info["width"] and abs(round(float(rotated.group(1)))) % 180 == 90:
        info["width"], info["height"] = info["height"], info["width"]
    return info


def plan(duration: float | None, detail: str, cuts: int | None = None) -> dict:
    """Spacing for regular frames and cut frames, so a long video stays within the frame limit.

    `cuts` is how many cuts were found, when that's known: their frames come off the budget first (at most
    half of it) and the regular frames share the rest. Without it the regular frames get the whole budget, and
    thin() trims whatever the cut frames add.
    """
    level = DETAIL_LEVELS.get(detail) or DETAIL_LEVELS["standard"]
    interval = level["interval"]
    if duration and duration > 0:
        reserved = min(cuts or 0, level["max_frames"] // 2)
        interval = max(interval, duration / max(1, level["max_frames"] - reserved))
    min_gap = max(level["min_gap"], interval / 4)
    return {"interval": round(interval, 3), "min_gap": round(min_gap, 3), "max_frames": level["max_frames"],
            "edge": level["edge"]}


def _even(items: list, n: int) -> list:
    """n items spread evenly over the list, always with the first and the last."""
    if n >= len(items):
        return list(items)
    if n < 2:
        return list(items[:n])
    step = (len(items) - 1) / (n - 1)
    return [items[i] for i in sorted({round(i * step) for i in range(n)})]


def thin(frames: list[dict], limit: int) -> list[dict]:
    """Keep `limit` frames: the first, the last and the cuts, then more frames where the gaps are widest.

    The cut frames get at most half of the limit, the share plan() set aside for them, so a fast montage can't
    push the regular frames out of the long shots. The rest fill the widest gaps, with a cut frame when the gap
    has one, so a montage gets more of its cuts once the long shots are covered. Without cut marks this is an
    even spread over the whole video.
    """
    if len(frames) <= limit:
        return frames
    if limit < 2:
        return frames[:1]
    last = len(frames) - 1
    cuts = [i for i in range(1, last) if frames[i].get("cut")]
    if not cuts:
        return [frames[i] for i in _even(list(range(len(frames))), limit)]
    keep = set(_even([0, *cuts, last], min(limit // 2 + 2, limit)))
    # Fill the widest gap first, with the frame nearest its middle (a cut frame if there is one in the gap).
    ordered = sorted(keep)
    heap = [(-(frames[b]["t"] - frames[a]["t"]), a, b) for a, b in zip(ordered, ordered[1:])]
    heapq.heapify(heap)
    while len(keep) < limit and heap:
        _, a, b = heapq.heappop(heap)
        inside = range(a + 1, b)  # neighbours in `keep`, so nothing between them is kept yet
        if not inside:
            continue
        mid = (frames[a]["t"] + frames[b]["t"]) / 2
        i = min([k for k in inside if frames[k].get("cut")] or inside, key=lambda k: abs(frames[k]["t"] - mid))
        keep.add(i)
        heapq.heappush(heap, (-(frames[i]["t"] - frames[a]["t"]), a, i))
        heapq.heappush(heap, (-(frames[b]["t"] - frames[i]["t"]), i, b))
    return [frames[i] for i in sorted(keep)]


# Tone mapping for HDR video, run only on the frames that were picked.
_TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
_filters: set[str] | None = None


def _has_filter(name: str) -> bool:
    global _filters
    if _filters is None:
        proc = subprocess.run([_ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
        _filters = {parts[1] for parts in (ln.split() for ln in (proc.stdout or "").splitlines()) if len(parts) > 2}
    return name in _filters


def _file_clock(path: str) -> list[str]:
    """What to add after a run's picture output so that its times count from the file's start, like the sound's.

    In MPEG-TS, MPEG-PS and Ogg files ffmpeg counts from the first stream it reads: with only the picture read, a
    picture that starts after the sound would start at 0:00 and every frame would be early against the sound and
    the transcript. Copying the sound along (into nothing) keeps the file's own 0:00. Other files need nothing.
    """
    from .sounds import OWN_CLOCK_FORMATS

    proc = subprocess.run([_ffmpeg(), "-hide_banner", "-i", path], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    text = proc.stderr or ""
    fmt = re.search(r"Input #0, ([\w,]+), from", text)
    if not fmt or not set(fmt.group(1).split(",")) & OWN_CLOCK_FORMATS or ": Audio:" not in text:
        return []
    return ["-map", "0:a:0?", "-c", "copy", "-f", "null", "-"]


def measure_duration(path: str) -> float | None:
    """Length of a file whose header doesn't say (browser and screen recordings), by reading it through once."""
    proc = subprocess.run([_ffmpeg(), "-hide_banner", "-nostats", "-progress", "pipe:1", "-i", path,
                           "-map", "0:v:0", "-c", "copy", "-f", "null", "-", *_file_clock(path)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    found = re.findall(r"out_time_(?:us|ms)=(\d+)", proc.stdout or "")
    seconds = int(found[-1]) / 1_000_000 if found else 0
    return seconds if seconds > 0 else None


# --------------------------------------------------------------------------- cuts

def _hsv(rgb):
    """Hue (0-180), saturation and value (0-255) like OpenCV's, for an array of RGB pictures."""
    np = _np
    x = rgb.astype(np.float32)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    v = x.max(-1)
    d = v - x.min(-1)
    s = np.where(v > 0, d * 255.0 / np.maximum(v, 1.0), 0.0)
    safe = np.maximum(d, 1e-6)
    h = np.where(v == r, (g - b) / safe, np.where(v == g, 2.0 + (b - r) / safe, 4.0 + (r - g) / safe))
    h = np.where(d > 0, (h * 30.0) % 180.0, 0.0)
    return np.stack([h, s, v], -1)


def _changes(prev, hsv) -> list[float]:
    """How much each picture's colours differ from the one before it (the first from `prev`), 0-255."""
    np = _np
    before = np.concatenate([prev[None], hsv[:-1]]) if prev is not None else np.concatenate([hsv[:1], hsv[:-1]])
    dh = np.abs(hsv[..., 0] - before[..., 0])
    dh = np.minimum(dh, 180.0 - dh)  # hue goes round: 179 and 1 are close
    diff = (dh.mean((1, 2)) + np.abs(hsv[..., 1] - before[..., 1]).mean((1, 2))
            + np.abs(hsv[..., 2] - before[..., 2]).mean((1, 2))) / 3
    return [float(x) for x in diff]


def analyse(path: str, duration: float | None, job=None, progress=(0.0, 1.0)) -> dict | None:
    """Read a tiny copy of the video (AN_FPS pictures a second) and measure how much each picture changes.

    Returns {"scores": [...]} with picture k at k / AN_FPS seconds,
    or None when numpy is missing or ffmpeg can't read the pictures (the caller then uses ffmpeg's scene score).
    """
    if _np is None:
        return None
    np = _np
    lo, hi = progress
    cmd = [_ffmpeg(), "-hide_banner", "-nostats", "-loglevel", "error", "-i", path, "-map", "0:v:0", "-an", "-sn",
           "-dn", "-vf", f"fps={AN_FPS}:start_time=0,scale={AN_W}:{AN_H}:flags=area,format=rgb24",
           "-f", "rawvideo", "pipe:1", *_file_clock(path)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            creationflags=_NO_WINDOW)
    stop = threading.Event()

    def watch_cancel():
        while not stop.wait(0.5):
            if job is not None and job.cancelled:
                proc.kill()
                return

    threading.Thread(target=watch_cancel, daemon=True).start()
    size, batch = AN_W * AN_H * 3, 50
    scores: list[float] = []
    prev = None
    try:
        assert proc.stdout is not None
        while True:
            data = proc.stdout.read(size * batch)
            count = len(data) // size
            if not count:
                break
            rgb = np.frombuffer(data[:count * size], np.uint8).reshape(count, AN_H, AN_W, 3)
            hsv = _hsv(rgb)
            scores += _changes(prev, hsv)  # the very first picture compares with itself: 0
            prev = hsv[-1]
            if job is not None:
                t = len(scores) / AN_FPS
                if duration:
                    frac = min(t / duration, 1.0)
                    job.update(lo + (hi - lo) * frac, f"Finding the cuts in the video… {int(frac * 100)}%")
                else:
                    job.update(stage=f"Finding the cuts in the video… {int(t // 60)}:{int(t % 60):02d} in")
            if count < batch:
                break
        code = proc.wait()
    finally:
        stop.set()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if job is not None and job.cancelled:
        raise JobCancelled()
    if code != 0 or not scores:
        return None
    return {"scores": scores}


def adaptive_cuts(scores: list[float], fps: float = AN_FPS, ratio: float = CUT_RATIO, window: int = CUT_WINDOW,
                  min_score: float = CUT_MIN_SCORE, min_shot: float = MIN_SHOT) -> list[int]:
    """Indexes of the pictures that start a new shot: a change that is big and stands out from its neighbours."""
    cuts: list[int] = []
    gap = max(1, round(min_shot * fps))
    for i in range(1, len(scores)):
        if scores[i] < min_score:
            continue
        around = [scores[j] for j in range(max(1, i - window), min(len(scores), i + window + 1)) if j != i]
        average = sum(around) / len(around) if around else 0.0
        if (average <= 0 or scores[i] / average >= ratio) and (not cuts or i - cuts[-1] >= gap):
            cuts.append(i)
    return cuts


def _cut_from(k: int) -> float:
    return round((k + 0.5) / AN_FPS - 0.0005, 4)


def _thumbs(pattern: str):
    """Grey copies of the saved frames, in file order, padded to THUMB px square with the picture's shape kept.

    Each patch averages at least 4x4 of the frame's pixels, so a still picture's compression noise stays small
    even in a tiny video, while a changed digit still moves a patch a lot.
    """
    np = _np
    box = f"'min({THUMB},trunc(max(iw,ih)/4))'"
    vf = (f"scale=w={box}:h={box}:force_original_aspect_ratio=decrease:flags=area,pad={THUMB}:{THUMB},"
          "format=gray")
    proc = subprocess.Popen([_ffmpeg(), "-hide_banner", "-nostats", "-loglevel", "error", "-f", "image2",
                             "-start_number", "1", "-i", pattern, "-vf", vf, "-f", "rawvideo", "pipe:1"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            creationflags=_NO_WINDOW)
    try:
        assert proc.stdout is not None
        while len(data := proc.stdout.read(THUMB * THUMB)) == THUMB * THUMB:
            yield np.frombuffer(data, np.uint8).reshape(THUMB, THUMB).astype(np.int16)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def _skip_same(frames: list[dict], pattern: str, count: int) -> tuple[list[dict], int]:
    """Leave out frames that look just like the last frame kept (a still picture, a slide, a paused screen).

    The count saved files are read back as small grey copies, one at a time, so a long video needs little memory.
    """
    np = _np
    by_name = {os.path.basename(f["path"]): f for f in frames}
    drop: set[int] = set()
    last, read = None, 0
    for read, thumb in enumerate(_thumbs(pattern), 1):
        f = by_name.get(f"f_{read:05d}.jpg")
        if f is None:
            continue
        if (last is not None and not f.get("cut") and f["t"] - last[0] < KEEP_ALIVE
                and int(np.abs(thumb - last[1]).max()) < SAME_LEVELS):
            drop.add(id(f))
            continue
        last = (f["t"], thumb)
    if read != count:  # a picture couldn't be read, so the copies may not match the files: keep every frame
        return frames, 0
    kept = [f for f in frames if id(f) not in drop]
    return kept, len(frames) - len(kept)


# --------------------------------------------------------------------------- frames

def extract(path: str, outdir: str, duration: float | None, detail: str, job=None,
            progress=(0.0, 1.0), hdr: bool = False, skip_same: bool = False) -> tuple[list[dict], dict]:
    """Save frames as JPEG files in outdir. Returns ([{t, path, cut}], the plan that was used).

    Times start at 0 like the transcript's: ffmpeg already moves a file's start (1.4 s in .ts files) to 0, and
    in .ts, .mpg and .ogg files the sound is read along so a picture that starts after the sound keeps its place.
    The plan also says where the cuts are ("cuts": seconds, or None when they couldn't be measured), how many
    frames were found ("found") and, with skip_same, how many were left out for looking the same.
    """
    lo, hi = progress
    analysis = analyse(path, duration, job, (lo, lo + (hi - lo) * 0.4))
    if analysis is not None:
        lo += (hi - lo) * 0.4
    cut_idx = adaptive_cuts(analysis["scores"]) if analysis is not None else None
    p = plan(duration, detail, len(cut_idx) if cut_idx is not None else None)
    edge = p["edge"]
    # Non-square pixels are stretched to their shown shape first, then big pictures are shrunk.
    square = "scale=w='trunc(iw*if(gt(sar,0),sar,1)/2)*2':h=ih,setsar=1"
    scale = (f"scale=w='if(gte(iw,ih),min({edge},iw),-2)':h='if(gte(iw,ih),-2,min({edge},ih))'")
    # (less a hair, or 9.1 - 7.1 = 1.9999… waits a frame too long)
    rule = f"isnan(prev_selected_t)+gte(t-prev_selected_t,{round(p['interval'] - 0.0005, 4)})"
    if cut_idx is None:
        rule += f"+gt(scene,{SCENE_THRESHOLD})*gte(t-prev_selected_t,{p['min_gap']})"
    else:
        # Picture k of the tiny copy is the last frame before (k + 0.5) / AN_FPS s, so the first frame from then
        # on is surely in the new shot: at most 1/AN_FPS s and one frame after the cut itself.
        asked = _even(cut_idx, MAX_CUT_TERMS)
        rule += "".join(f"+gte(t,{_cut_from(k)})*lt(prev_selected_t,{_cut_from(k)})" for k in asked)
    select = f"select='{rule}'"
    os.makedirs(outdir, exist_ok=True)
    pattern = os.path.join(outdir.replace("%", "%%"), "f_%05d.jpg")  # '%' in a folder name isn't a number slot
    chains = [f"{square},{scale},{select},showinfo"]
    if hdr and _has_filter("zscale") and _has_filter("tonemap"):
        chains.insert(0, f"{square},{scale},{select},{_TONEMAP},showinfo")
    for i, vf in enumerate(chains):
        try:
            times = _run_select(path, vf, pattern, duration, job, (lo, hi))
            break
        except ToolkitError:
            if i + 1 == len(chains):
                raise
            for name in os.listdir(outdir):  # the plain chain starts again from frame 1
                os.remove(os.path.join(outdir, name))
    files = sorted(f for f in os.listdir(outdir) if f.startswith("f_") and f.endswith(".jpg"))
    frames = [{"t": max(0.0, t), "path": os.path.join(outdir, name)} for t, name in zip(times, files)]
    if not frames:
        raise ToolkitError("No pictures could be read from this video.",
                           "The file may be damaged. Try downloading it again.")
    p["cuts"] = None
    if cut_idx is not None:
        cuts, ts, asked_set = [], [f["t"] for f in frames], set(asked)
        for k in cut_idx:
            at = bisect.bisect_left(ts, _cut_from(k) - 1e-6)
            if k in asked_set and at < len(frames):
                frames[at]["cut"] = True
                cuts.append(round(frames[at]["t"], 3))
            else:  # more cuts than MAX_CUT_TERMS: its time from the tiny copy
                cuts.append(round(k / AN_FPS, 3))
        p["cuts"] = sorted(set(cuts))
        # A regular frame a moment before a cut frame shows the end of the old shot or the cut itself: either
        # way the frames around it already cover it.
        frames = [f for i, f in enumerate(frames)
                  if not (i and not f.get("cut") and i + 1 < len(frames) and frames[i + 1].get("cut")
                          and frames[i + 1]["t"] - f["t"] < 1.5 / AN_FPS)]
    p["same_skipped"] = 0
    if skip_same and _np is not None:
        frames, p["same_skipped"] = _skip_same(frames, pattern, len(files))
    p["found"] = len(frames)
    frames = thin(frames, p["max_frames"])
    return frames, p


def _run_select(path, vf, pattern, duration, job, progress) -> list[float]:
    lo, hi = progress
    base = [_ffmpeg(), "-hide_banner", "-nostats", "-loglevel", "info", "-y", "-i", path, "-map", "0:v:0",
            "-an", "-sn", "-dn", "-vf", vf, "-q:v", "3"]
    clock = _file_clock(path)
    # -fps_mode is the modern spelling (ffmpeg 5.1+); older ffmpeg builds only know -vsync.
    for sync in (["-fps_mode", "vfr"], ["-vsync", "vfr"]):
        times, err, code = _stream(base + sync + [pattern] + clock, duration, job, lo, hi)
        if code == 0:
            return times
        if "Unrecognized option" not in err and "fps_mode" not in err:
            break
    raise ToolkitError("ffmpeg couldn't read the video's pictures: " + err.strip()[-300:],
                       "The file may be damaged or in an unusual format. Try downloading it again.")


def _stream(cmd, duration, job, lo, hi) -> tuple[list[float], str, int]:
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    times: list[float] = []
    tail: list[str] = []
    stop = threading.Event()

    def watch_cancel():  # a long stretch without a selected frame must not delay Cancel
        while not stop.wait(0.5):
            if job is not None and job.cancelled:
                proc.kill()
                return

    watcher = threading.Thread(target=watch_cancel, daemon=True)
    watcher.start()
    try:
        assert proc.stderr is not None
        for line in proc.stderr:
            if "Parsed_showinfo" in line:
                m = re.search(r"pts_time:\s*(-?[\d.]+)", line)
                if m:
                    t = float(m.group(1))
                    times.append(t)
                    if job is not None and duration:
                        frac = min(max(t / duration, 0.0), 1.0)
                        job.update(lo + (hi - lo) * frac, f"Taking frames from the video… {int(frac * 100)}%")
                    elif job is not None:
                        job.update(stage=f"Taking frames from the video… {int(t // 60)}:{int(t % 60):02d} in")
            else:
                tail.append(line)
                del tail[:-20]
        code = proc.wait()
    finally:
        stop.set()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if job is not None and job.cancelled:
        raise JobCancelled()
    return times, "".join(tail), code
