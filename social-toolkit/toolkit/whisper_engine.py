"""Speech-to-text for videos without captions: Whisper on this computer, or the Groq / OpenAI API."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import tempfile
import threading
from functools import lru_cache

import requests

from . import python_rule, settings
from .errors import ToolkitError
from .sounds import SYNC_TO_VIDEO, keep_video_clock
from .ytdlp_utils import ffmpeg_path

API_ENGINES = {
    "groq": {
        "label": "Groq",
        "base": "https://api.groq.com/openai/v1",
        "model": "whisper-large-v3-turbo",
        "translate_model": "whisper-large-v3",
        "key": "groq_api_key",
    },
    "openai": {
        "label": "OpenAI",
        "base": "https://api.openai.com/v1",
        "model": "whisper-1",
        "translate_model": "whisper-1",
        "key": "openai_api_key",
    },
}
API_CHUNK_SECONDS = 20 * 60
API_MAX_BYTES = 24 * 1024 * 1024

_model_lock = threading.Lock()
_model = None
_model_name = None


@lru_cache(maxsize=1)
def local_available() -> bool:
    try:
        import faster_whisper  # noqa: F401 - only checking that it installed and loads
        return True
    except Exception:  # noqa: BLE001
        return False


def model_cached(name: str) -> bool:
    pattern = os.path.join(str(settings.MODELS_DIR), f"models--*--faster-whisper-{name}", "snapshots", "*",
                           "model.bin")
    return bool(glob.glob(pattern))


def engine_label() -> str:
    s = settings.load()
    if s["transcribe_engine"] in API_ENGINES:
        return f"AI transcription ({API_ENGINES[s['transcribe_engine']]['label']} Whisper)"
    return f"AI transcription (Whisper {s['whisper_model']}, on this computer)"


def transcribe(path: str, job=None, translate: bool = False, progress_range=(0.3, 0.98),
               target_lang: str | None = None) -> dict:
    """Transcribe an audio/video file. Returns {segments, language, duration, engine, notes}.

    Whisper can only translate into English, so translate is ignored when another language is wanted.
    """
    notes: list[str] = []
    if translate and target_lang and target_lang.lower().split("-")[0] not in ("en", "eng"):
        translate = False
        notes.append("AI transcription can only translate into English, so the text is in the language "
                     "spoken in the video.")
    result = _transcribe(path, job, translate, progress_range)
    if translate:
        if result.get("language") and str(result["language"]).lower() not in ("en", "english"):
            notes.append(f"Translated into English from '{result['language']}' by the AI transcriber.")
        result["language"] = "en"
    result["notes"] = notes
    return result


def _transcribe(path: str, job, translate: bool, progress_range) -> dict:
    s = settings.load()
    engine = s["transcribe_engine"]
    if engine in API_ENGINES:
        key = s.get(API_ENGINES[engine]["key"]) or ""
        if not key:
            raise ToolkitError(
                f"No {API_ENGINES[engine]['label']} API key is saved.",
                "Open Settings > AI transcription and paste your key, or switch to 'On this computer'.")
        return _transcribe_api(path, engine, key, job, translate, progress_range, s.get("proxy") or "")
    if not local_available():
        if python_rule.too_new():  # starting again can't help: it needs an older Python (run.py's rule)
            raise ToolkitError(
                f"The free AI transcriber doesn't work with Python {python_rule.this_version()} {python_rule.yet()}.",
                "Quickest fix: use a free Groq key (Settings > AI transcription). Or " + python_rule.switch_advice())
        raise ToolkitError(
            "The free on-computer AI transcriber isn't installed.",
            f"Close the black window, then start the app again with {python_rule.start_file()} so it can finish "
            "installing (if it can't, the black window says why). Meanwhile you can add a free Groq API key in "
            "Settings > AI transcription.")
    return _transcribe_local(path, s["whisper_model"], job, translate, progress_range)


def _set(job, progress=..., stage=None):
    if job is not None:
        job.check_cancel()
        job.update(progress, stage)


def _get_model(name: str):
    global _model, _model_name
    if _model is None or _model_name != name:
        from faster_whisper import WhisperModel

        settings.ensure_dirs()
        _model = None
        _model = WhisperModel(name, device="cpu", compute_type="int8", download_root=str(settings.MODELS_DIR))
        _model_name = name
    return _model


def _transcribe_local(path, name, job, translate, progress_range) -> dict:
    lo, hi = progress_range
    _set(job, stage="Waiting for the AI transcriber (one video at a time)…")
    while not _model_lock.acquire(timeout=0.5):  # wait for the other video, but let Cancel work meanwhile
        _set(job)
    try:
        return _transcribe_locked(path, name, job, translate, lo, hi)
    finally:
        _model_lock.release()


def _transcribe_locked(path, name, job, translate, lo, hi) -> dict:
    if not (_model is not None and _model_name == name):
        if model_cached(name):
            _set(job, stage=f"Loading the AI model ({name})…")
        else:
            _set(job, None, f"Downloading the AI model '{name}' (one time only, can take a few minutes)…")
    try:
        model = _get_model(name)
    except Exception as exc:  # noqa: BLE001
        raise ToolkitError(f"Couldn't load the AI model: {exc}",
                           "Check your internet connection (the model downloads once), or pick a smaller "
                           "model in Settings.") from exc
    _set(job, lo, "Transcribing…")
    segments_iter, info = model.transcribe(
        _samples(path, job),
        task="translate" if translate else "transcribe",
        vad_filter=True,
        beam_size=5,
    )
    duration = float(info.duration or 0)
    segments = []
    for seg in segments_iter:
        segments.append({"start": float(seg.start), "end": float(seg.end), "text": seg.text.strip()})
        if duration:
            frac = min(seg.end / duration, 1.0)
            _set(job, lo + (hi - lo) * frac, f"Transcribing… {int(frac * 100)}%")
        else:
            _set(job)
    return {
        "segments": segments,
        "language": info.language,
        "duration": duration,
        "engine": f"AI transcription (Whisper {name}, on this computer)",
    }


def _samples(path: str, job=None):
    """The sound as 16 kHz mono samples for Whisper on this computer, with 0:00 at the video's 0:00 like the sound
    timeline and the frames (Whisper's own reader starts at the first sound, which can come after the picture)."""
    import numpy as np  # comes with faster-whisper

    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise ToolkitError("ffmpeg is missing.", "Close the app and run the Start file again.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.Popen([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", path, "-map", "0:a:0",
                             "-vn", "-af", SYNC_TO_VIDEO, "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
                             *keep_video_clock(path)],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            creationflags=flags)
    data = bytearray()
    try:
        while chunk := proc.stdout.read(1 << 20):
            data += chunk
            _set(job)
        proc.wait()
    finally:
        if proc.poll() is None:  # Cancel: ffmpeg would be left waiting to write to the full pipe
            proc.kill()
            proc.wait()
        proc.stdout.close()
    if len(data) < 4:
        raise ToolkitError("The sound in this file couldn't be read.",
                           "The file may be damaged. Try downloading it again.")
    return np.frombuffer(data, dtype="<f4", count=len(data) // 4)


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise ToolkitError("ffmpeg is missing.", "Close the app and run the Start file again.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *args],
                          capture_output=True, text=True, creationflags=flags)
    if proc.returncode != 0:
        raise ToolkitError(f"ffmpeg couldn't convert the audio: {proc.stderr.strip()[-300:]}")


def compress_for_api(path: str, workdir: str) -> list[str]:
    """Shrink audio to small mono MP3 chunks the APIs accept (25 MB limit per request). Like the sound timeline,
    0:00 is the video's, even when the sound starts after the picture."""
    small = os.path.join(workdir, "speech.mp3")
    _run_ffmpeg(["-i", path, "-vn", "-af", SYNC_TO_VIDEO, "-ac", "1", "-ar", "16000", "-b:a", "32k", small,
                 *keep_video_clock(path)])
    if os.path.getsize(small) <= API_MAX_BYTES:
        return [small]
    pattern = os.path.join(workdir, "chunk%03d.mp3")
    _run_ffmpeg(["-i", small, "-f", "segment", "-segment_time", str(API_CHUNK_SECONDS), "-c", "copy", pattern])
    return sorted(glob.glob(os.path.join(workdir, "chunk*.mp3")))


def _transcribe_api(path, engine, key, job, translate, progress_range, proxy) -> dict:
    cfg = API_ENGINES[engine]
    lo, hi = progress_range
    proxies = {"http": proxy, "https": proxy} if proxy else None
    workdir = tempfile.mkdtemp(prefix="api-", dir=settings.TEMP_DIR)
    try:
        _set(job, lo, "Preparing audio…")
        chunks = compress_for_api(path, workdir)
        segments, language, duration = [], None, 0.0
        endpoint = "translations" if translate else "transcriptions"
        model = cfg["translate_model"] if translate else cfg["model"]
        for i, chunk in enumerate(chunks):
            _set(job, lo + (hi - lo) * (i / len(chunks)),
                 f"Transcribing with {cfg['label']}…" + (f" (part {i + 1} of {len(chunks)})" if len(chunks) > 1 else ""))
            offset = i * API_CHUNK_SECONDS
            with open(chunk, "rb") as fh:
                try:
                    r = requests.post(
                        f"{cfg['base']}/audio/{endpoint}",
                        headers={"Authorization": f"Bearer {key}"},
                        files={"file": (os.path.basename(chunk), fh, "audio/mpeg")},
                        data={"model": model, "response_format": "verbose_json"},
                        timeout=900,
                        proxies=proxies,
                    )
                except requests.RequestException as exc:
                    raise ToolkitError(f"Couldn't reach {cfg['label']}: {exc}") from exc
            if r.status_code == 401:
                raise ToolkitError(f"{cfg['label']} rejected the API key.",
                                   "Check the key in Settings > AI transcription.")
            if r.status_code == 429:
                raise ToolkitError(f"{cfg['label']} says you've hit your usage limit.",
                                   "Wait a bit, or switch to 'On this computer' in Settings.")
            if r.status_code >= 400:
                raise ToolkitError(f"{cfg['label']} returned an error ({r.status_code}): {r.text[:300]}")
            data = r.json()
            language = language or data.get("language")
            parts = data.get("segments") or []
            for seg in parts:
                segments.append({"start": float(seg.get("start", 0)) + offset,
                                 "end": float(seg.get("end", 0)) + offset,
                                 "text": (seg.get("text") or "").strip()})
            if not parts and data.get("text"):
                segments.append({"start": float(offset), "end": offset + float(data.get("duration") or 0),
                                 "text": data["text"].strip()})
            duration = max(duration, offset + float(data.get("duration") or 0))
        return {
            "segments": segments,
            "language": language,
            "duration": duration,
            "engine": f"AI transcription ({cfg['label']} Whisper)",
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
