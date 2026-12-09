"""What can be heard in a video besides the words: music, sound effects, silences and sudden loud sounds.

Everything is measured on this computer, in one pass over the soundtrack:
- levels (numpy only): silences, and sudden loud sounds (a hit, a boom, a scream) from how loud the audio is.
- tags: what kind of sound it is (music and its genre or mood, applause, laughter, a whoosh, a doorbell…) from a
  small sound classifier, CED-mini (10 MB, downloaded once from the sherpa-onnx releases on GitHub), run with
  onnxruntime, which comes with the local speech-to-text install. Without it only the levels are measured.

The result is a list of cues: {"start", "end", "kind": music | sound | silence | loud, "label"}.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import os
import re
import subprocess
import tarfile
import tempfile
import threading
from pathlib import Path

from . import applog, settings
from .errors import ToolkitError
from .ytdlp_utils import ffmpeg_path

try:
    import numpy as np
except ImportError:  # the app still runs; there's just no sound timeline
    np = None

SR = 16000
# Puts sample 0 at the video's 0:00, where the frames count from. The sound can start after the picture (a
# trimmed copy, some phone and screen recordings): ffmpeg would start at the first sound, so every time would be
# early by that gap. This fills the gap (and any gap later on) with silence.
SYNC_TO_VIDEO = "aresample=async=1:first_pts=0"
# Kinds of file where ffmpeg's 0:00 is the start of the first stream it reads, not of the whole file (MPEG-TS:
# .ts .m2ts .mts; MPEG-PS: .mpg .vob; Ogg): see keep_video_clock().
OWN_CLOCK_FORMATS = {"mpegts", "mpeg", "ogg"}
BLOCK = 0.1  # seconds per loudness block
SILENCE_DB, SILENCE_MIN = -45.0, 0.7  # quieter than this (dB below full scale) for this long is a silence
# A sudden loud sound: the loudness over 0.4 s jumps this much above the usual level of the sound in the 2 s
# before it, to at least HIT_MIN_DB, after sound (not when half of those 2 s or more were silent: that's just the
# sound starting again).
HIT_RISE_DB, HIT_MIN_DB, HIT_LOOKBACK, HIT_GAP = 10.0, -30.0, 2.0, 1.0
TAG_WINDOW, TAG_HOP, TAG_BATCH = 2.0, 1.0, 32  # the classifier hears 2 s at a time, every second, 32 at once
# Music counts from this likelihood (lower under speech, where the classifier hears it less), genre and mood from
# MUSIC_DETAIL_P, other sounds from EVENT_P. Cues of the same kind less than MERGE_GAP apart are joined.
MUSIC_P, MUSIC_UNDER_SPEECH_P, MUSIC_DETAIL_P, EVENT_P, SPEECH_P = 0.2, 0.15, 0.2, 0.3, 0.5
MERGE_GAP = 2.0

MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/audio-tagging-models/"
             "sherpa-onnx-ced-mini-audio-tagging-2024-04-19.tar.bz2")
MODEL_SHA256 = "ff29f39f9fbe637f72535160e9d006d61d872fdab0fce838672265b9b38cf946"
MODEL_NAME, LABELS_NAME = "model.int8.onnx", "class_labels_indices.csv"
MODEL_MB = 48  # the download; 10 MB is kept

# AudioSet classes (the classifier's 527 labels) by number.
CLASSES = 527
# Speech, Male/Female/Child speech, Conversation, Narration, Babbling, Speech synthesizer (it fires on human
# readers too), Whispering and Hubbub: the transcript covers the words.
SPEECH = {*range(0, 8), 15, 70}
MUSIC_ALL = set(range(137, 283))  # Music, instruments, genres and moods
MUSIC_GENERIC = {137, 138}  # "Music", "Musical instrument": said already
# Not worth telling: measured better from the levels (Silence), test tones, and the sound of the room or the
# recording itself (reverb, hum, static, noise, "Television", "Field recording"…).
# Group names that come with the specific sound and say less ("Animal" and "Domestic animals" next to "Cat"):
# Hands, Animal, Domestic animals, Livestock, Fowl, Wild animals, Vehicle, Motor vehicle, Mechanisms, Tools.
IGNORE = {500, 501, 502, 503, 496, *range(505, 527), 61, 72, 73, 86, 98, 108, 300, 306, 404, 418}

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def model_dir() -> Path:
    return settings.MODELS_DIR / "sound-tagger-ced-mini"


def tagger_installed() -> bool:
    """onnxruntime is there (it comes with faster-whisper, the local speech-to-text)."""
    return np is not None and importlib.util.find_spec("onnxruntime") is not None


def model_ready() -> bool:
    d = model_dir()
    return (d / MODEL_NAME).is_file() and (d / LABELS_NAME).is_file()


_model_lock = threading.Lock()  # Describe jobs run side by side: only one of them downloads the classifier


def ensure_model(job=None, progress=(0.0, 1.0)) -> Path:
    """Download the sound classifier once (48 MB) and keep only the two files it needs (10 MB)."""
    d = model_dir()
    if model_ready():
        return d
    if not _model_lock.acquire(blocking=False):
        if job is not None:
            job.update(stage="Waiting for the sound recognizer, which another video is getting…")
        while not _model_lock.acquire(timeout=0.5):
            if job is not None:
                job.check_cancel()
    try:
        if not model_ready():  # the other video may have got it while this one waited
            _download_model(d, job, progress)
    finally:
        _model_lock.release()
    return d


def _download_model(d: Path, job, progress) -> None:
    import requests

    settings.ensure_dirs()
    d.mkdir(parents=True, exist_ok=True)
    lo, hi = progress
    proxy = settings.load().get("proxy") or None
    fd, tmp_name = tempfile.mkstemp(prefix="sound-tagger-", suffix=".tar.bz2.part", dir=settings.TEMP_DIR)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with requests.get(MODEL_URL, stream=True, timeout=30,
                          proxies={"http": proxy, "https": proxy} if proxy else None) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0) or MODEL_MB * 1_000_000
            got = 0
            with open(tmp, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    if job is not None:
                        job.check_cancel()
                    fh.write(chunk)
                    got += len(chunk)
                    if job is not None:
                        job.update(lo + (hi - lo) * min(got / total, 1.0),
                                   f"Getting the sound recognizer ({MODEL_MB} MB, only once)… "
                                   f"{int(min(got / total, 1.0) * 100)}%")
        wanted = {MODEL_NAME, LABELS_NAME}
        try:
            with tarfile.open(tmp, "r:bz2") as tar:
                for member in tar:
                    name = member.name.rsplit("/", 1)[-1]
                    if name not in wanted or not member.isfile():
                        continue
                    src = tar.extractfile(member)
                    if src is None:
                        continue
                    part = d / (name + ".part")  # written under our own name: nothing in the archive picks the path
                    with open(part, "wb") as out:
                        out.write(src.read())
                    if name == MODEL_NAME and hashlib.sha256(part.read_bytes()).hexdigest() != MODEL_SHA256:
                        part.unlink()
                        raise ToolkitError("What arrived wasn't the expected file.", "Try again later.")
                    os.replace(part, d / name)
                    wanted.discard(name)
                    if not wanted:  # what's left (the 39 MB full-size model) isn't needed: don't unpack it
                        break
        # What arrived can't be unpacked: the download's problem, not this computer's (the note would send the user
        # looking for one). Unpacking says "Invalid data stream" with no error number; this computer's own errors
        # (a full disk, a folder it may not write to) have one.
        except (tarfile.TarError, EOFError) as exc:
            raise _not_unpacked(tmp) from exc
        except OSError as exc:
            if exc.errno is not None:
                raise
            raise _not_unpacked(tmp) from exc
        if wanted:
            raise ToolkitError("The download arrived incomplete.", "Try again later.")
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _not_unpacked(download: Path) -> ToolkitError:
    """Why the download couldn't be unpacked, in plain words: damaged on the way, or not the archive at all (a
    Wi-Fi sign-in page or a web filter's page answers instead of the file on some networks)."""
    try:
        with open(download, "rb") as fh:
            archive = fh.read(3) == b"BZh"  # how every file of its kind starts
    except OSError:
        archive = True
    if archive:
        return ToolkitError("The download arrived damaged or cut short.", "Try again later.")
    return ToolkitError("What arrived wasn't the sound recognizer: a Wi-Fi sign-in page or a web filter may have "
                        "answered instead.", "Try again later.")


# --------------------------------------------------------------------------- the classifier

def _mel_banks(n_fft: int = 512, bins: int = 64, low: float = 0.0, high: float = 8000.0):
    mel = lambda f: 1127.0 * np.log(1.0 + f / 700.0)  # noqa: E731
    fft_mel = mel(np.arange(n_fft // 2) * SR / n_fft)
    lo_m, hi_m = mel(low), mel(high)
    step = (hi_m - lo_m) / (bins + 1)
    banks = np.zeros((bins, n_fft // 2))
    for b in range(bins):
        left, centre, right = lo_m + b * step, lo_m + (b + 1) * step, lo_m + (b + 2) * step
        up = (fft_mel - left) / (centre - left)
        down = (right - fft_mel) / (right - centre)
        banks[b] = np.maximum(0.0, np.minimum(up, down)) * ((fft_mel > left) & (fft_mel < right))
    return banks


_BANKS = None


def features(x):
    """The classifier's input for 16 kHz mono samples: 64 mel bands every 10 ms, in dB, shape (1, 64, frames).

    The same recipe as kaldi-native-fbank with CED's settings (32 ms Hann window, no dither, no pre-emphasis,
    frames centred on every 10 ms with the edges mirrored, power spectrum, 64 bands from 0 to 8000 Hz).
    """
    global _BANKS
    if _BANKS is None:
        _BANKS = _mel_banks()
    flen, shift = 512, 160
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    frames = (n + shift // 2) // shift
    if frames < 1:
        return np.zeros((1, 64, 0), dtype=np.float32)
    idx = (np.arange(frames) * shift + shift // 2 - flen // 2)[:, None] + np.arange(flen)[None, :]
    idx = np.where(idx < 0, -idx - 1, idx)
    idx = np.where(idx >= n, 2 * n - 1 - idx, idx)
    idx = np.clip(idx, 0, n - 1)
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(flen) / (flen - 1))
    power = np.abs(np.fft.rfft(x[idx] * window, n=flen)) ** 2
    fb = power[:, : flen // 2] @ _BANKS.T
    return (10.0 * np.log10(np.clip(fb, 1e-10, None))).T[None].astype(np.float32)


class Tagger:
    def __init__(self, folder: Path):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(folder / MODEL_NAME), opts, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        self.labels = _labels(folder)

    def __call__(self, x):
        return self.batch(features(x))[0]

    def batch(self, feats):
        """Likelihoods of the 527 sounds for each window: feats (windows, 64, frames) -> (windows, 527)."""
        return self.session.run(None, {self.input: feats})[0]


def _labels(folder: Path) -> list[str]:
    """The classifier's sound names, in the order of its answers; an error when the list isn't whole."""
    with open(folder / LABELS_NAME, encoding="utf-8", newline="") as fh:
        labels = [r[2] for r in list(csv.reader(fh))[1:]]
    if len(labels) != CLASSES:
        raise ValueError(f"{LABELS_NAME} has {len(labels)} sound names instead of {CLASSES}")
    return labels


def _start_tagger():
    """(the classifier, None), or (None, why it couldn't start): the levels are measured without it."""
    try:
        return Tagger(model_dir()), None
    except Exception:  # noqa: BLE001 - e.g. "DLL load failed" on Windows, or a damaged model file
        applog.exception("The sound recognizer couldn't start")
        if not _model_intact():
            _forget_model()
            return None, "the sound recognizer's files were damaged (they'll be downloaded again next time)"
        return None, "the sound recognizer couldn't start on this computer (restarting the app may fix it)"


def _model_intact() -> bool:
    """The model is the file that was downloaded and the list of sound names is whole."""
    d = model_dir()
    try:
        _labels(d)
        return hashlib.sha256((d / MODEL_NAME).read_bytes()).hexdigest() == MODEL_SHA256
    except (OSError, ValueError, IndexError, csv.Error):
        return False


def _forget_model() -> None:
    """Remove a damaged model: model_ready() then says no, and the next video downloads it again."""
    for name in (MODEL_NAME, LABELS_NAME):
        try:
            (model_dir() / name).unlink(missing_ok=True)
        except OSError:
            pass


# --------------------------------------------------------------------------- one pass over the soundtrack

def keep_video_clock(path: str) -> list[str]:
    """What to add after a soundtrack decode's own output (with SYNC_TO_VIDEO) so that its 0:00 is the video's.

    In OWN_CLOCK_FORMATS ffmpeg counts from the first stream it reads, so with only the sound read, a sound that
    starts after the picture would start at 0:00. Reading the picture along (into nothing) keeps the video's 0:00.
    Other kinds of file need nothing, and reading their picture would only cost time.
    """
    return ["-map", "0:v:0?", "-c", "copy", "-f", "null", "-"] if _formats(path) & OWN_CLOCK_FORMATS else []


def _formats(path: str) -> set[str]:
    """ffmpeg's names for the kind of file ({"mpegts"}, {"mov", "mp4", "m4a", …}); empty when it can't tell."""
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        return set()
    try:
        proc = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-i", path], capture_output=True, timeout=60,
                              creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return set()
    m = re.search(rb"Input #0, ([\w,]+), from", proc.stderr or b"")
    return set(m.group(1).decode("ascii").split(",")) if m else set()


def _block_db(x):
    blocks = len(x) // int(SR * BLOCK)
    if blocks < 1:
        return []
    b = x[: blocks * int(SR * BLOCK)].astype(np.float64).reshape(blocks, -1)
    return list(10 * np.log10(np.mean(b * b, axis=1) + 1e-12))


def analyse(path: str, duration: float | None = None, job=None, progress=(0.0, 1.0), tag: bool = True) -> dict:
    """{"sounds": cues sorted by time, "tagged": whether the classifier ran over all of it, "tag_problem": why it
    didn't although it's installed (or None)}. Empty without numpy. Times count from the video's 0:00."""
    if np is None:
        return {"sounds": [], "tagged": False, "tag_problem": None}
    tagger, problem = None, None
    if tag and tagger_installed() and model_ready():
        tagger, problem = _start_tagger()
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise ToolkitError("ffmpeg is missing, so the sound can't be measured.")
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-i", path, "-map", "0:a:0", "-vn",
           "-af", SYNC_TO_VIDEO, "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1", *keep_video_clock(path)]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            creationflags=_NO_WINDOW)
    stop = threading.Event()

    def watch_cancel():
        while not stop.wait(0.5):
            if job is not None and job.cancelled:
                proc.kill()
                return

    def drain():  # an unread error pipe that fills up would stall ffmpeg
        err.extend(proc.stderr.read().splitlines()[-5:])

    err: list[bytes] = []
    threading.Thread(target=watch_cancel, daemon=True).start()
    drainer = threading.Thread(target=drain, daemon=True)
    drainer.start()
    levels: list[float] = []
    windows: list[tuple[float, float, object]] = []
    lo, hi = progress
    second = SR * 4  # bytes in a second of 32-bit samples
    window, hop = int(TAG_WINDOW * SR), int(TAG_HOP * SR)
    span = (TAG_BATCH - 1) * hop + window  # the samples a batch of windows covers
    win_frames, hop_frames = window // 160, hop // 160
    buf = np.zeros(0, dtype=np.float32)
    buf_start, carry, read_s, ran_to = 0.0, np.zeros(0, dtype=np.float32), 0.0, 0.0

    def tag_windows(samples, count):
        """Run `count` full windows from the start of `samples`: the features are worked out once for all."""
        nonlocal tagger, problem
        feats = features(samples[: (count - 1) * hop + window])[0]
        batch = np.stack([feats[:, k * hop_frames: k * hop_frames + win_frames] for k in range(count)])
        try:
            probs = tagger.batch(batch)
        except Exception:  # noqa: BLE001 - e.g. out of memory: the levels go on without it
            applog.exception("The sound recognizer stopped")
            tagger, problem = None, "the sound recognizer stopped partway through (describing the video again may work)"
            windows.clear()  # half a video's music would read as no music in the rest
            return
        for k, p in enumerate(probs):
            windows.append((buf_start + k * TAG_HOP, buf_start + k * TAG_HOP + TAG_WINDOW, p))

    try:
        assert proc.stdout is not None
        while True:
            data = proc.stdout.read(second)
            if not data:
                break
            x = np.frombuffer(data[: len(data) // 4 * 4], dtype="<f4")
            joined = np.concatenate([carry, x])
            usable = len(joined) // int(SR * BLOCK) * int(SR * BLOCK)
            levels += _block_db(joined[:usable])
            carry = joined[usable:]
            read_s += len(x) / SR
            if tagger is not None:
                buf = np.concatenate([buf, x])
                if len(buf) >= span:
                    tag_windows(buf, TAG_BATCH)
                    ran_to = buf_start + (TAG_BATCH - 1) * TAG_HOP + TAG_WINDOW
                    buf = buf[TAG_BATCH * hop:]
                    buf_start += TAG_BATCH * TAG_HOP
            if job is not None:
                job.check_cancel()
                if duration:
                    frac = min(read_s / duration, 1.0)
                    job.update(lo + (hi - lo) * frac, f"Listening to the sound… {int(frac * 100)}%")
        if tagger is not None:
            full = (len(buf) - window) // hop + 1 if len(buf) >= window else 0
            if full:
                tag_windows(buf, full)
                ran_to = buf_start + (full - 1) * TAG_HOP + TAG_WINDOW
            tail = buf[full * hop:] if full else buf
            tail_start = buf_start + full * TAG_HOP
            if tagger is not None and len(tail) >= SR // 2 and tail_start + len(tail) / SR > ran_to + 0.3:
                try:  # the last stretch, shorter than a full window
                    windows.append((tail_start, tail_start + len(tail) / SR, tagger(tail)))
                except Exception:  # noqa: BLE001 - a very short tail may be too short for the classifier
                    pass
        code = proc.wait()
    finally:
        stop.set()
        if proc.poll() is None:  # left early (Cancel or an error): ffmpeg may be stuck writing to the full pipe
            proc.kill()
            proc.wait()
        proc.stdout.close()
        drainer.join(timeout=5)
    if job is not None:
        job.check_cancel()
    if code != 0 and not levels:
        raise ToolkitError("The sound couldn't be read: " + b" ".join(err).decode("utf-8", "replace")[-300:])
    total = read_s or duration or 0.0
    cues = level_cues(levels) + (tag_cues(windows, tagger.labels, total) if tagger is not None else [])
    cues.sort(key=lambda c: (c["start"], c["end"]))
    return {"sounds": cues, "tagged": tagger is not None, "tag_problem": problem}


def level_cues(levels: list[float]) -> list[dict]:
    """Silences and sudden loud sounds from the loudness of every 0.1 s."""
    cues: list[dict] = []
    run_start = None
    for i, db in enumerate([*levels, 0.0]):  # the extra loud block closes a silence at the very end
        if db < SILENCE_DB and i < len(levels):
            run_start = i if run_start is None else run_start
            continue
        if run_start is not None and (i - run_start) * BLOCK >= SILENCE_MIN:
            cues.append({"start": round(run_start * BLOCK, 1), "end": round(i * BLOCK, 1), "kind": "silence",
                         "label": "Silence"})
        run_start = None
    # Loudness over 0.4 s (four blocks), as a sound meter's "momentary" reading.
    power = [10 ** (db / 10) for db in levels]
    momentary = [10 * np.log10(sum(power[max(0, i - 3): i + 1]) / len(power[max(0, i - 3): i + 1]) + 1e-12)
                 for i in range(len(power))]
    back = int(HIT_LOOKBACK / BLOCK)
    last_hit = -1e9
    for i in range(back, len(momentary)):
        # The silent moments aren't part of the usual level: a median of half silence and half sound lands in
        # between, and the sound itself would then look like a jump a second after it starts.
        heard = [m for m in momentary[i - back: i] if m > SILENCE_DB]
        if len(heard) * 2 <= back or momentary[i] < HIT_MIN_DB or momentary[i] - np.median(heard) < HIT_RISE_DB:
            continue
        t = max(0.0, (i - 3) * BLOCK)
        if t - last_hit >= HIT_GAP:
            cues.append({"start": round(t, 1), "end": round(t + 0.5, 1), "kind": "loud",
                         "label": "Sudden loud sound"})
        last_hit = t
    return cues


def _short(label: str) -> str:
    return label.split(", ")[0]


def tag_cues(windows: list, labels: list[str], total: float) -> list[dict]:
    """Merge the classifier's guesses for each window into music and sound cues."""
    cues: list[dict] = []
    if not windows:
        return cues
    probs = np.stack([p for _, _, p in windows])
    # Music under a voice comes and goes in the classifier's eyes: decide on the best of each window and its
    # neighbours, and accept it a little less sure when someone is speaking.
    padded = np.pad(probs, ((1, 1), (0, 0)))
    smooth = np.maximum(np.maximum(padded[:-2], padded[1:-1]), padded[2:])
    speech = [bool(smooth[k, sorted(SPEECH)].max() >= SPEECH_P) for k in range(len(windows))]
    music = [bool(smooth[k, 137] >= (MUSIC_UNDER_SPEECH_P if speech[k] else MUSIC_P)
                  or smooth[k, sorted(MUSIC_ALL)].max() >= 0.5) for k in range(len(windows))]

    def runs(flags):
        """(first, last) window of each stretch where the flag is on; stretches a short gap apart are one."""
        found = []
        start = None
        for i, on in enumerate([*flags, False]):
            if on and start is None:
                start = i
            elif not on and start is not None:
                if found and windows[start][0] - windows[found[-1][1]][1] <= MERGE_GAP:
                    found[-1] = (found[-1][0], i - 1)
                else:
                    found.append((start, i - 1))
                start = None
        return found

    def span(a, b):
        return round(windows[a][0], 1), round(min(windows[b][1], total or windows[b][1]), 1)

    for a, b in runs(music):
        counts: dict[int, int] = {}
        for _, _, p in windows[a: b + 1]:
            for i in MUSIC_ALL - MUSIC_GENERIC:
                if p[i] >= MUSIC_DETAIL_P:
                    counts[i] = counts.get(i, 0) + 1
        need = max(1, int(0.3 * (b - a + 1)))
        detail = [_short(labels[i]) for i, c in sorted(counts.items(), key=lambda kv: -kv[1]) if c >= need][:2]
        label = "Music" + (": " + ", ".join(detail) if detail else "")
        if sum(speech[a: b + 1]) * 2 >= b - a + 1:
            label += " (under the speech)"
        start, end = span(a, b)
        cues.append({"start": start, "end": end, "kind": "music", "label": label})
    others = sorted({i for _, _, p in windows for i in range(len(labels))
                     if p[i] >= EVENT_P and i not in SPEECH and i not in MUSIC_ALL and i not in IGNORE})
    for i in others:
        for a, b in runs([p[i] >= EVENT_P for _, _, p in windows]):
            start, end = span(a, b)
            cues.append({"start": start, "end": end, "kind": "sound", "label": _short(labels[i])})
    return cues


def name_hits(cues: list[dict], speech_starts: list[float]) -> list[dict]:
    """Sudden loud sounds get the name of a sound heard at the same time ("Sudden loud sound: Boom"). One that
    is only someone starting to speak (within 0.3 s of a transcript line's start, with no other sound) goes."""
    sounds_heard = [c for c in cues if c["kind"] == "sound"]
    out = []
    for c in cues:
        if c["kind"] == "loud":
            names = [s["label"] for s in sounds_heard if s["start"] <= c["start"] + 0.5 and s["end"] >= c["start"]]
            if names:
                c = {**c, "label": "Sudden loud sound: " + ", ".join(dict.fromkeys(names))}
            elif any(abs(c["start"] - t) <= 0.3 for t in speech_starts):
                continue
        out.append(c)
    return out


def from_captions(tags: list[dict]) -> list[dict]:
    """Sound notes the site's captions had ([Music], [Applause], ♪…) as cues."""
    return [{"start": round(t["start"], 1), "end": round(max(t["end"], t["start"]), 1), "kind": "captions",
             "label": f"{t['label']} (in the captions)"} for t in tags or []]
