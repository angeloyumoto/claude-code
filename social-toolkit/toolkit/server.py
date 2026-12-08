"""The local web server. It only listens on this computer (127.0.0.1)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import requests
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import APP_NAME, __version__, analytics, downloader, settings, transcripts, whisper_engine
from .jobs import JobManager
from .platforms import BROWSER_UA, split_urls
from .ytdlp_utils import deno_path, ffmpeg_path, ytdlp_version

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
RUNNERS = {"transcript": transcripts.run, "download": downloader.run, "analytics": analytics.run}
MAX_URLS = 50



def _clean_temp() -> None:
    settings.ensure_dirs()
    cutoff = time.time() - 86400
    for entry in settings.TEMP_DIR.iterdir():
        try:
            if entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
        except OSError:
            pass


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
    type: Literal["transcript", "download", "analytics"]
    urls: list[str] | str
    options: dict = Field(default_factory=dict)


@app.post("/api/jobs")
def create_jobs(req: JobRequest):
    text = req.urls if isinstance(req.urls, str) else "\n".join(req.urls)
    urls = split_urls(text, limit=MAX_URLS)
    if not urls:
        raise HTTPException(400, "Paste at least one link (starting with https://).")
    if req.type == "analytics":
        urls = urls[:1] if not req.options.get("multi") else urls
    created = [jobs.submit(req.type, url, dict(req.options), RUNNERS[req.type]) for url in urls]
    return {"jobs": [j.to_dict() for j in created]}


@app.get("/api/jobs")
def get_jobs(ids: str = ""):
    wanted = [i for i in ids.split(",") if i][:200]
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
    return settings.public_view()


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
    return {
        "app": APP_NAME,
        "version": __version__,
        "ytdlp": ytdlp_version(),
        "ffmpeg": bool(ffmpeg_path()),
        "js_runtime": bool(deno_path()),
        "local_ai": whisper_engine.local_available(),
        "model_cached": whisper_engine.model_cached(s["whisper_model"]),
        "engine": s["transcribe_engine"],
        "download_dir": str(settings.download_dir()),
        "python": sys.version.split()[0],
    }


def _safe_file(rel: str) -> Path:
    base = settings.download_dir().resolve()
    target = (base / rel).resolve()
    if target == base or base not in target.parents or not target.is_file():
        raise HTTPException(404, "File not found")
    return target


@app.get("/api/files/{rel:path}")
def get_file(rel: str, download: int = 0):
    target = _safe_file(rel)
    return FileResponse(target, filename=target.name,
                        content_disposition_type="attachment" if download else "inline")


# Image hosts the thumbnail relay may fetch from (some block images shown on other sites).
THUMB_HOSTS = ("ytimg.com", "ggpht.com", "googleusercontent.com", "cdninstagram.com", "fbcdn.net",
               "tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "ibyteimg.com", "byteimg.com",
               "muscdn.com", "redd.it", "redditmedia.com", "redditstatic.com", "twimg.com")
MAX_THUMB_BYTES = 5 * 1024 * 1024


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
        ctype = r.headers.get("content-type", "").split(";")[0].strip()
        if r.status_code != 200 or not ctype.startswith("image/"):
            raise HTTPException(404, "Image not available")
        data = r.raw.read(MAX_THUMB_BYTES + 1, decode_content=True)
    if len(data) > MAX_THUMB_BYTES:
        raise HTTPException(413, "Image too large")
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})


class OpenRequest(BaseModel):
    path: str | None = None


@app.post("/api/open-folder")
def open_folder(req: OpenRequest):
    folder = settings.download_dir()
    target = _safe_file(req.path) if req.path else None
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
