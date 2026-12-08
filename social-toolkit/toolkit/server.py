"""The local web server. It only listens on this computer (127.0.0.1)."""

from __future__ import annotations

import errno
import mimetypes
import os
import shutil
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

import requests
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect

from . import APP_NAME, __version__, analytics, applog, describe, downloader, ocr, settings, transcripts, uploads, \
    vision, whisper_engine, ytdlp_utils
from .jobs import JobManager
from .platforms import BROWSER_UA, split_urls
from .ytdlp_utils import ffmpeg_path, ytdlp_version

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
RUNNERS = {"transcript": transcripts.run, "download": downloader.run, "analytics": analytics.run,
           "describe": describe.run}
MAX_URLS = 50
MAX_DESCRIBE = 10  # each one downloads a video and makes many AI requests
MAX_POLL_IDS = 200  # the page asks about its jobs in groups of this many (web/app.js poll)



def _clean_temp() -> None:
    settings.ensure_dirs()
    cutoff = time.time() - 86400
    for entry in settings.TEMP_DIR.iterdir():
        if entry == uploads.upload_root():
            continue  # each upload is checked on its own below
        try:
            if entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
        except OSError:
            pass
    # Kept for a day, so a page left open across a restart can still use "Try again".
    uploads.remove_old(cutoff)


@asynccontextmanager
async def lifespan(_app):
    _clean_temp()
    yield


app = FastAPI(title=APP_NAME, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
# Reject requests addressed to any other host name (protects against DNS-rebinding tricks).
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
jobs = JobManager(max_workers=3)


@app.middleware("http")
async def require_app_header(request: Request, call_next):
    """Other websites open in your browser can't send this custom header, so they can't control the app."""
    if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-toolkit") != "1":
            return JSONResponse({"detail": "Forbidden"}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/") and not request.url.path.startswith(("/api/thumb", "/api/files/")):
        response.headers["Cache-Control"] = "no-store"
    return response



class JobRequest(BaseModel):
    type: Literal["transcript", "download", "analytics", "describe"]
    urls: list[str] | str = ""
    uploads: list[str] = Field(default_factory=list)  # ids from /api/upload (Transcripts and Describe only)
    options: dict = Field(default_factory=dict)


@app.post("/api/jobs")
def create_jobs(req: JobRequest):
    text = req.urls if isinstance(req.urls, str) else "\n".join(req.urls)
    urls = split_urls(text, limit=10 ** 6)  # count them all, so extra links are never dropped without a word
    if req.type == "analytics" and not req.options.get("multi"):
        urls = urls[:1]
    elif req.type != "describe" and len(urls) > MAX_URLS:  # Describe has its own, lower limit below
        raise HTTPException(400, f"Paste up to {MAX_URLS} links at a time (you pasted {len(urls)}).")
    files = []
    if req.uploads:
        if req.type not in ("transcript", "describe"):
            raise HTTPException(400, "Files can only be used for transcripts and descriptions.")
        if len(req.uploads) > MAX_URLS:
            raise HTTPException(400, f"Choose up to {MAX_URLS} files at a time.")
        for upload_id in req.uploads:
            path = uploads.path_for(upload_id)
            if not path:
                raise HTTPException(400, "An uploaded file is missing. Please upload it again.")
            files.append((upload_id, path.name))
    if not urls and not files:
        raise HTTPException(400, "Paste at least one link (starting with https://)" +
                            (" or choose a file." if req.type in ("transcript", "describe") else "."))
    if req.type == "describe" and len(urls) + len(files) > MAX_DESCRIBE:
        raise HTTPException(400, f"Describe up to {MAX_DESCRIBE} videos at a time.")
    options = {k: v for k, v in req.options.items() if k != "upload_id"}
    created = [jobs.submit(req.type, url, dict(options), RUNNERS[req.type]) for url in urls]
    created += [jobs.submit(req.type, name, {**options, "upload_id": upload_id}, RUNNERS[req.type])
                for upload_id, name in files]
    return {"jobs": [j.to_dict() for j in created]}


def _save_failed(exc: OSError) -> HTTPException:
    if exc.errno == errno.ENOSPC:  # Windows' "disk full" errors arrive as this too
        return HTTPException(507, "Your disk is full, so the file couldn't be saved. Free some space and try again.")
    return HTTPException(500, f"Couldn't save the file: {exc}")


@app.post("/api/upload")
async def upload_file(request: Request):
    """Save a video or audio file. The app sends the file itself as the body, with its name in X-File-Name,
    so even very large files are written straight to disk. A normal form upload (field "file") also works."""
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        try:
            form = await request.form()
        except ClientDisconnect:
            return _upload_stopped()
        file = form.get("file")
        if not hasattr(file, "read"):
            raise HTTPException(400, "No file was sent.")
        try:
            return await run_in_threadpool(uploads.save, file.file, file.filename or "video")
        except uploads.TooBig as exc:
            raise HTTPException(413, "That file is too big (the limit is 20 GB).") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise _save_failed(exc) from exc
        finally:
            await form.close()

    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > uploads.MAX_BYTES:
        raise HTTPException(413, "That file is too big (the limit is 20 GB).")
    name = unquote(request.headers.get("x-file-name") or "") or "video"
    try:
        writer = await run_in_threadpool(uploads.Writer, name)
    except OSError as exc:
        raise _save_failed(exc) from exc
    buffer = bytearray()
    try:
        async for chunk in request.stream():
            buffer += chunk
            if len(buffer) >= 4 * 1024 * 1024:
                await run_in_threadpool(writer.write, bytes(buffer))
                buffer.clear()
        if buffer:
            await run_in_threadpool(writer.write, bytes(buffer))
        return await run_in_threadpool(writer.finish)
    except uploads.TooBig as exc:
        writer.abort()
        raise HTTPException(413, "That file is too big (the limit is 20 GB).") from exc
    except ValueError as exc:  # empty file; finish() already cleaned up
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        writer.abort()
        raise _save_failed(exc) from exc
    except ClientDisconnect:  # the user stopped the upload or closed the page: nothing went wrong
        writer.abort()
        return _upload_stopped()
    except BaseException:  # the app is stopping
        writer.abort()
        raise


def _upload_stopped() -> JSONResponse:
    """Nobody receives this answer (the browser has gone); it ends the request without an error in the log."""
    return JSONResponse({"detail": "The upload was stopped."}, status_code=400)


@app.delete("/api/upload/{upload_id}")
def delete_upload(upload_id: str):
    uploads.remove(upload_id)
    return {"ok": True}


@app.get("/api/ollama-models")
def list_ollama_models():
    return {"models": vision.ollama_models(settings.load().get("ollama_url") or "")}


@app.get("/api/jobs")
def get_jobs(ids: str = ""):
    wanted = [i for i in ids.split(",") if i][:MAX_POLL_IDS]
    return {"jobs": [j.to_dict() for j in jobs.get_many(wanted)]}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "No such job")
    job.cancel()
    return job.to_dict()


@app.get("/api/settings")
def get_settings():
    return settings.public_view()


@app.post("/api/settings")
def update_settings(body: dict):
    try:
        return settings.public_view(settings.save(body))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/cookies")
async def upload_cookies(file: UploadFile = File(...)):
    raw = await file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(400, "That file is too big to be a cookies.txt file.")
    text = raw.decode("utf-8", "replace").replace("\r\n", "\n")
    rows = [ln for ln in text.split("\n") if ln.count("\t") >= 6]
    if not rows:
        raise HTTPException(400, "This doesn't look like a cookies.txt file (Netscape format).")
    if not text.startswith("# Netscape HTTP Cookie File") and not text.startswith("# HTTP Cookie File"):
        text = "# Netscape HTTP Cookie File\n" + text
    settings.ensure_dirs()
    settings.COOKIES_FILE.write_text(text, encoding="utf-8")
    return {**settings.public_view(), "login": await run_in_threadpool(ytdlp_utils.check_login)}


@app.post("/api/cookies/check")
async def check_cookies():
    """Settings' "Check login" button: read the login now and say which sites it looks logged in to."""
    return await run_in_threadpool(ytdlp_utils.check_login)


@app.delete("/api/cookies")
def delete_cookies():
    try:
        settings.COOKIES_FILE.unlink()
    except FileNotFoundError:
        pass
    return settings.public_view()


@app.get("/api/status")
def status():
    s = settings.load()
    folder_problem = None
    try:
        folder, folder_ok = str(settings.download_dir()), True
    except (OSError, ValueError) as exc:  # a drive that isn't connected, a file in the way…: the app still runs
        folder, folder_ok = s["download_dir"], False
        if settings.is_mac_privacy_block(exc):
            folder_problem = "mac_privacy"
    return {
        "app": APP_NAME,
        "version": __version__,
        "platform": sys.platform,
        "ytdlp": ytdlp_version(),
        "ffmpeg": bool(ffmpeg_path()),
        "js_runtime": ytdlp_utils.js_runtime_available(),
        "local_ai": whisper_engine.local_available(),
        "ocr": ocr.available(),
        "model_cached": whisper_engine.model_cached(s["whisper_model"]),
        "engine": s["transcribe_engine"],
        "claude_connector": _has_module("anthropic"),
        "claude_ready": _claude_ready(s),
        "describe_provider": s.get("describe_provider"),
        "download_dir": folder,
        "folder_ok": folder_ok,
        "folder_problem": folder_problem,
        "python": sys.version.split()[0],
    }


@app.get("/api/support-details")
def support_details():
    """Settings' "Copy details for support" button: versions and the end of the log, without keys or passwords."""
    return {"text": applog.support_details(status())}


def _claude_ready(s: dict) -> bool:
    """True when Claude would accept its credentials: a saved key, ANTHROPIC_API_KEY or an `ant auth login`
    sign-in. It only builds the client (nothing is sent), and never fails: the status must always answer."""
    if not _has_module("anthropic"):
        return False
    try:
        model, key = s.get("claude_model") or "claude-opus-5-5", s.get("anthropic_api_key") or ""
        vision.ClaudeProvider(model, key).check_ready()
        return True
    except Exception:  # noqa: BLE001 - no key, a proxy Claude can't use, a broken sign-in file…
        return False


def _has_module(name: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(name) is not None


def _safe_file(rel: str) -> Path:
    # Earlier download folders count too, so files listed before a folder change still open.
    for folder in settings.download_folders():
        try:
            base = folder.resolve()
            target = (base / rel).resolve()
            if target != base and base in target.parents and target.is_file():
                return target
        except (OSError, ValueError):  # e.g. a drive that is no longer connected
            continue
    raise HTTPException(404, "File not found")


# Downloaded files are untrusted. Only types a browser can't run code from are shown in the browser; anything
# else (an .html or .svg file, say) is always saved instead, so it can never act as a page of this app.
INLINE_TYPES = ("video/", "audio/", "image/jpeg", "image/png", "image/gif", "image/webp", "image/avif",
                "text/plain", "text/vtt", "application/json")
SAFE_HEADERS = {"X-Content-Type-Options": "nosniff"}


@app.get("/api/files/{rel:path}")
def get_file(rel: str, download: int = 0):
    target = _safe_file(rel)
    ctype = (mimetypes.guess_type(target.name)[0] or "application/octet-stream").lower()
    inline = not download and ctype.startswith(INLINE_TYPES)
    return FileResponse(target, filename=target.name, headers=SAFE_HEADERS,
                        content_disposition_type="inline" if inline else "attachment")


# Image hosts the thumbnail relay may fetch from (some block images shown on other sites).
THUMB_HOSTS = ("ytimg.com", "ggpht.com", "googleusercontent.com", "cdninstagram.com", "fbcdn.net",
               "tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "ibyteimg.com", "byteimg.com",
               "muscdn.com", "redd.it", "redditmedia.com", "redditstatic.com", "twimg.com")
MAX_THUMB_BYTES = 5 * 1024 * 1024
THUMB_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp", "image/avif", "image/heic")


@app.get("/api/thumb")
def thumbnail(url: str):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(host == h or host.endswith("." + h) for h in THUMB_HOSTS):
        raise HTTPException(400, "Not an allowed image host")
    headers = {"User-Agent": BROWSER_UA, "Accept": "image/*"}
    if "tiktok" in host or "byteimg" in host or "muscdn" in host:
        headers["Referer"] = "https://www.tiktok.com/"
    proxy = settings.load().get("proxy")
    try:
        r = requests.get(url, headers=headers, timeout=15, stream=True,
                         proxies={"http": proxy, "https": proxy} if proxy else None)
    except requests.RequestException as exc:
        raise HTTPException(502, "Couldn't fetch the image") from exc
    with r:
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        # Plain picture formats only: an SVG (or anything else) could carry a script.
        if r.status_code != 200 or ctype not in THUMB_TYPES:
            raise HTTPException(404, "Image not available")
        data = r.raw.read(MAX_THUMB_BYTES + 1, decode_content=True)
    if len(data) > MAX_THUMB_BYTES:
        raise HTTPException(413, "Image too large")
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400",
                                                     "Content-Security-Policy": "default-src 'none'; sandbox",
                                                     **SAFE_HEADERS})


class OpenRequest(BaseModel):
    path: str | None = None


@app.post("/api/open-folder")
def open_folder(req: OpenRequest):
    target = _safe_file(req.path) if req.path else None
    try:
        folder = target.parent if target else settings.download_dir()
    except (OSError, ValueError) as exc:
        raise HTTPException(400, "The download folder can't be used. Choose another one in Settings.") from exc
    try:
        if sys.platform.startswith("win"):
            if target:
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(target)] if target else ["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(target.parent if target else folder)])
    except OSError as exc:
        raise HTTPException(500, f"Couldn't open the folder: {exc}") from exc
    return {"ok": True, "folder": str(folder)}


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
