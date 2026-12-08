"""Look inside a video file with ffmpeg: its length and picture size, and still frames at the moments that matter.

Frames are picked in one pass over the video: the first frame, one every few seconds, and one at every cut or big
visual change (ffmpeg's scene score). Long videos get a wider spacing so the total stays under a limit.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading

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
SCENE_THRESHOLD = 0.3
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


def plan(duration: float | None, detail: str) -> dict:
    """Spacing for regular frames and cut frames, so a long video stays within the frame limit."""
    level = DETAIL_LEVELS.get(detail) or DETAIL_LEVELS["standard"]
    interval = level["interval"]
    if duration and duration > 0:
        # Leave about 40% of the budget for frames at cuts.
        interval = max(interval, duration / (level["max_frames"] * 0.6))
    min_gap = max(level["min_gap"], interval / 4)
    return {"interval": round(interval, 3), "min_gap": round(min_gap, 3), "max_frames": level["max_frames"],
            "edge": level["edge"]}


def thin(frames: list[dict], limit: int) -> list[dict]:
    """Keep `limit` frames spread evenly over the video (always the first and the last)."""
    if len(frames) <= limit:
        return frames
    if limit < 2:
        return frames[:1]
    step = (len(frames) - 1) / (limit - 1)
    keep = sorted({round(i * step) for i in range(limit)})
    return [frames[i] for i in keep]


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


def measure_duration(path: str) -> float | None:
    """Length of a file whose header doesn't say (browser and screen recordings), by reading it through once."""
    proc = subprocess.run([_ffmpeg(), "-hide_banner", "-nostats", "-progress", "pipe:1", "-i", path,
                           "-map", "0:v:0", "-c", "copy", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    found = re.findall(r"out_time_(?:us|ms)=(\d+)", proc.stdout or "")
    seconds = int(found[-1]) / 1_000_000 if found else 0
    return seconds if seconds > 0 else None


def extract(path: str, outdir: str, duration: float | None, detail: str, job=None,
            progress=(0.0, 1.0), hdr: bool = False) -> tuple[list[dict], dict]:
    """Save frames as JPEG files in outdir. Returns ([{t, path}], the plan that was used).

    Times start at 0 like the transcript's: ffmpeg already moves a file's start (1.4 s in .ts files) to 0.
    """
    p = plan(duration, detail)
    edge = p["edge"]
    # Non-square pixels are stretched to their shown shape first, then big pictures are shrunk.
    square = "scale=w='trunc(iw*if(gt(sar,0),sar,1)/2)*2':h=ih,setsar=1"
    scale = (f"scale=w='if(gte(iw,ih),min({edge},iw),-2)':h='if(gte(iw,ih),-2,min({edge},ih))'")
    select = (f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{p['interval']})"
              f"+gt(scene,{SCENE_THRESHOLD})*gte(t-prev_selected_t,{p['min_gap']})'")
    os.makedirs(outdir, exist_ok=True)
    pattern = os.path.join(outdir.replace("%", "%%"), "f_%05d.jpg")  # '%' in a folder name isn't a number slot
    chains = [f"{square},{scale},{select},showinfo"]
    if hdr and _has_filter("zscale") and _has_filter("tonemap"):
        chains.insert(0, f"{square},{scale},{select},{_TONEMAP},showinfo")
    for i, vf in enumerate(chains):
        try:
            times = _run_select(path, vf, pattern, duration, job, progress)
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
    p["found"] = len(frames)
    frames = thin(frames, p["max_frames"])
    return frames, p


def _run_select(path, vf, pattern, duration, job, progress) -> list[float]:
    lo, hi = progress
    base = [_ffmpeg(), "-hide_banner", "-nostats", "-loglevel", "info", "-y", "-i", path, "-map", "0:v:0",
            "-an", "-sn", "-dn", "-vf", vf, "-q:v", "3"]
    # -fps_mode is the modern spelling (ffmpeg 5.1+); older ffmpeg builds only know -vsync.
    for sync in (["-fps_mode", "vfr"], ["-vsync", "vfr"]):
        times, err, code = _stream(base + sync + [pattern], duration, job, lo, hi)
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
