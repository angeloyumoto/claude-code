"""The local web server. It only listens on this computer (127.0.0.1)."""

from __future__ import annotations

import errno
import hashlib
import mimetypes
import os
import re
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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect

from . import APP_NAME, __version__, analytics, applog, claude_setup, describe, downloader, ocr, python_rule, \
    settings, sounds, transcripts, uploads, vision, whisper_engine, youtube_api, ytdlp_utils
from .errors import ToolkitError
from .jobs import JobManager
from .platforms import BROWSER_UA, split_urls
from .ytdlp_utils import ffmpeg_path, ytdlp_version

# Connecting NexLev has its own files. The app must start without them, whatever goes wrong in them: everything
# else works either way, and the app log says why the NexLev card can't work.
try:
    from . import nexlev
except Exception:  # noqa: BLE001
    applog.exception("NexLev's part of the app couldn't be loaded")
    nexlev = None
try:
    from . import nexlev_api
except Exception:  # noqa: BLE001
    applog.exception("The NexLev card's part of the app couldn't be loaded")
    nexlev_api = None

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
    elif request.url.path.startswith("/static/"):
        # The browser asks again each time (a quick "not changed" when it wasn't), so after an update it never runs
        # the page's code from an old copy it kept
        response.headers["Cache-Control"] = "no-cache"
    # No other website may show the app inside its own page, where it could lay its own buttons over the app's
    # switches ("Let Claude use paid services", say) and get them clicked
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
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
    if req.type == "describe" and req.options.get("from_claude"):
        _allow_claude_describes(req.options.get("provider"), len(urls) + len(files))
    options = {k: v for k, v in req.options.items() if k != "upload_id"}
    created = [jobs.submit(req.type, url, dict(options), RUNNERS[req.type]) for url in urls]
    created += [jobs.submit(req.type, name, {**options, "upload_id": upload_id}, RUNNERS[req.type])
                for upload_id, name in files]
    return {"jobs": [j.to_dict() for j in created]}


def _allow_claude_describes(provider, count: int) -> None:
    """Describe jobs started by Claude (through toolkit_mcp.py): a paid AI only when the user allowed paid services,
    and no more than the user's number a day. Refused with 403 and what to change; counted when accepted."""
    s = settings.load()
    provider = provider or s.get("describe_provider") or "claude"
    if provider not in vision.PROVIDERS:
        raise HTTPException(400, f"Unknown AI \"{provider}\". Choose one of: {', '.join(vision.PROVIDERS)}.")
    try:
        claude_setup.allow_describes(provider, count, s)
    except claude_setup.Refused as exc:
        raise HTTPException(403, str(exc)) from exc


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
    """What is installed and set up, for the page's header and Settings. The page asks every 15 seconds while
    nothing runs, so this stays quick: it starts no program and sends nothing over the internet (the parts that
    take long to look up are looked up once). And it always answers: a part that can't be looked up counts as
    missing."""
    s = _quietly(settings.load, None) or dict(settings.DEFAULTS)
    folder_problem = None
    try:
        folder, folder_ok = str(settings.download_dir()), True
    except Exception as exc:  # noqa: BLE001 - a drive that isn't connected, a file in the way…: the app still runs
        folder, folder_ok = str(s.get("download_dir") or ""), False
        if settings.is_mac_privacy_block(exc):
            folder_problem = "mac_privacy"
    return {
        "app": APP_NAME,
        "version": __version__,
        "app_folder": str(settings.ROOT),  # toolkit_mcp.py checks that it talks to the app of its own folder
        "platform": sys.platform,
        "ytdlp": _quietly(ytdlp_version, ""),
        "ffmpeg": bool(_quietly(ffmpeg_path, None)),
        "js_runtime": bool(_quietly(ytdlp_utils.js_runtime_available, False)),
        "local_ai": bool(_quietly(whisper_engine.local_available, False)),
        "ocr": bool(_quietly(ocr.available, False)),
        "sounds": bool(_quietly(sounds.tagger_installed, False)),
        # run.py's rule: the free AI parts don't work with this Python yet, only with local_ai_python or older
        "local_ai_too_new": bool(_quietly(python_rule.too_new, False)),
        "local_ai_python": _quietly(python_rule.ai_python, "3.14"),
        # How "doesn't work with Python 3.15 ..." ends: "yet", or "on an Intel Mac" where support stopped
        "local_ai_yet": _quietly(python_rule.yet, "yet"),
        "start_file": _quietly(python_rule.start_file, "the Start file"),
        "model_cached": bool(_quietly(lambda: whisper_engine.model_cached(s["whisper_model"]), False)),
        "engine": s.get("transcribe_engine"),
        "claude_connector": bool(_quietly(lambda: _has_module("anthropic"), False)),
        "claude_ready": bool(_quietly(lambda: _claude_ready(s), False)),
        "describe_provider": s.get("describe_provider"),
        "download_dir": folder,
        "folder_ok": folder_ok,
        "folder_problem": folder_problem,
        "python": sys.version.split()[0],
        # The Claude app connection (run.py's optional part "claude"), not the "claude_connector" above, which is
        # the Anthropic package Describe video uses
        "mcp": bool(_quietly(claude_setup.mcp_installed, False)),
        "nexlev": _quietly(_nexlev_brief, {"connected": False, "account": None, "needs_sign_in": False,
                                           "captions": "blocked"}),
    }


def _nexlev_brief() -> dict:
    """Whether NexLev is connected, and as whom: read from data/nexlev.json only, without asking NexLev.
    needs_sign_in: NexLev turned the sign-in down the last time it was asked (Settings offers Connect NexLev again).
    captions: when YouTube captions come through NexLev (Settings > NexLev; each time uses one of the user's NexLev
    lookups)."""
    brief = nexlev.status_brief() if nexlev is not None else {}
    account = brief.get("account")
    return {"connected": bool(brief.get("connected")),
            "account": account if isinstance(account, str) and account else None,
            "needs_sign_in": bool(brief.get("connected") and brief.get("needs_sign_in")),
            "captions": nexlev.captions_mode() if nexlev is not None else "blocked"}


def _quietly(look_up, fallback):
    """The answer of look_up(), or fallback if it fails: the status must always answer."""
    try:
        return look_up()
    except Exception:  # noqa: BLE001 - a broken install of one part mustn't hide the rest
        return fallback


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


# --------------------------------------------------------------------------- Settings' "Check key" buttons

CHECK_SECONDS = 15
KEY_SETTINGS = {"gemini": "gemini_api_key", "claude": "anthropic_api_key", "openai": "openai_api_key",
                "groq": "groq_api_key", "youtube": "youtube_api_key"}
COMPANIES = {"gemini": "Google", "claude": "Anthropic", "openai": "OpenAI", "groq": "Groq", "youtube": "YouTube"}
# Where each key is made: the same pages as in the README
KEY_PAGES = {
    "gemini": ("Open aistudio.google.com", "https://aistudio.google.com/apikey"),
    "claude": ("Open platform.claude.com", "https://platform.claude.com/settings/keys"),
    "openai": ("Open platform.openai.com", "https://platform.openai.com/api-keys"),
    "groq": ("Open console.groq.com", "https://console.groq.com/keys"),
    "youtube": ("Open Google Cloud Console", "https://console.cloud.google.com/apis/credentials"),
}
YOUTUBE_API_PAGE = ("Turn it on", "https://console.cloud.google.com/apis/library/youtube.googleapis.com")
KEY_WORKS = {
    "gemini": "Works: Google accepted this key.",
    "claude": "Works: Anthropic accepted this key. Each description is paid from your account's credit.",
    "openai": "Works: OpenAI accepted this key. Each use is paid from your account's credit.",
    "groq": "Works: Groq accepted this key.",
    "youtube": "Works: YouTube accepted this key.",
}
KEY_REFUSED = {
    "gemini": "Google didn't accept this key. " + vision.GEMINI_KEY_AGAIN,
    "claude": "Anthropic didn't accept this key. Copy it again from platform.claude.com (Settings > API keys). It "
              "starts with sk-ant-.",
    "openai": "OpenAI didn't accept this key. Copy it again from platform.openai.com/api-keys. It starts with sk-.",
    "groq": "Groq didn't accept this key. Copy it again from console.groq.com/keys. It starts with gsk_.",
    "youtube": "Google didn't accept this key. Copy it again from Google Cloud Console (APIs & Services > "
               "Credentials).",
}
CLAUDE_SIGN_IN_WORKS = ("Works: Anthropic accepted the sign-in on this computer, so no key is needed. Each "
                        "description is paid from your account's credit.")
CLAUDE_SIGN_IN_REFUSED = ("Anthropic didn't accept the sign-in on this computer. Sign in again with Anthropic's "
                          "tool, or paste a key from platform.claude.com (Settings > API keys).")


@app.post("/api/check-key")
def check_key(body: dict):
    """Settings' "Check key" button: ask the company whether a key works, with a request that costs nothing. It
    checks the key typed in the box, or else the saved one (for Claude, also a sign-in with Anthropic's tool).

    Always answers 200 with {ok, message, link, refused, blocked, accepted}, also for a refused key. ok means the key
    works and nothing needs fixing: a limit that passes by itself counts as ok, a missing credit doesn't. refused
    means the company turned the key itself down (for Claude without a key, the sign-in), so it won't work until
    it's pasted again; blocked (with refused) means Google knows the YouTube key, but the key's own restrictions keep
    this app out, so it won't work until they're changed. An answer that says nothing about the key (no internet,
    the company in trouble) is neither. accepted means the company took the key itself, even if something else needs
    fixing ("The key works, but ..."): what was found out about the key before no longer counts. The message is a
    whole sentence for the page to show as it is. The key is never part of the answer, nor of the log: nothing here
    is logged, and no error's own text is passed on (a web address in one can hold the key).
    """
    which = body.get("which")
    if not isinstance(which, str) or which not in KEY_SETTINGS:
        raise HTTPException(400, "Unknown key.")
    typed = body.get("key")
    key = typed.strip() if isinstance(typed, str) else ""
    if not key:
        key = str(_quietly(settings.load, {}).get(KEY_SETTINGS[which]) or "")
    if key and not re.fullmatch(r"[\x21-\x7e]{1,400}", key):  # a space, a line break or a curly quote came along
        return _checked(False, "That doesn't look like a key: it has spaces or other characters keys don't "
                               "have. Copy it again.", KEY_PAGES[which], refused=True)
    if not key and which != "claude":  # Claude can also use a sign-in with Anthropic's tool
        return _checked(False, "Paste a key first.")
    try:
        return _check_claude(key) if which == "claude" else _check_with_requests(which, key)
    except Exception:  # noqa: BLE001 - never a 500, and never an error's text, which could hold the key
        return _checked(False, "The key couldn't be checked: something went wrong on this computer. Try again in "
                               "a minute.")


def _checked(ok: bool, message: str, link: tuple[str, str] | None = None, refused: bool = False,
             blocked: bool = False, accepted: bool | None = None) -> dict:
    return {"ok": ok, "message": message, "link": {"text": link[0], "url": link[1]} if link else None,
            "refused": refused or blocked, "blocked": blocked, "accepted": ok if accepted is None else accepted}


def _works_but(message: str, link: tuple[str, str] | None = None) -> dict:
    """The key itself works, but something else needs fixing first (the model name, the credit...)."""
    return _checked(False, message, link, accepted=True)


def _refused(which: str) -> dict:
    return _checked(False, KEY_REFUSED[which], KEY_PAGES[which], refused=True)


def _limit(company: str) -> dict:
    # The company only counts requests from keys it accepted: the key works.
    return _checked(True, f"The key works, but {company} says it has hit a limit for now. Wait a minute, then check "
                          "again.")


def _trouble(company: str) -> dict:
    return _checked(False, f"{company} is having trouble right now, so the key couldn't be checked. Try again in a "
                           "few minutes.")


def _odd_answer(company: str, status_code: int) -> dict:
    return _checked(False, f"{company} answered with an error ({status_code}), so the key couldn't be checked. Try "
                           "again later.")


def _no_answer(company: str) -> dict:
    return _checked(False, f"{company} didn't answer in time. Check your internet connection, then try again.")


def _unreachable(company: str) -> dict:
    return _checked(False, f"Couldn't reach {company}. Check your internet connection, or the proxy in "
                           "Settings > Advanced.")


def _check_with_requests(which: str, key: str) -> dict:
    """Gemini, OpenAI, Groq and YouTube: one free request, through the proxy from Settings like the rest of the app.
    Gemini and YouTube are asked about something the app uses: the Gemini model picked in Settings, and the list
    of YouTube's languages (1 unit of the free daily quota)."""
    company = COMPANIES[which]
    s = _quietly(settings.load, None) or dict(settings.DEFAULTS)
    model = str(s.get("gemini_model") or settings.DEFAULTS["gemini_model"])
    headers, params = {}, None
    if which == "gemini":
        url, headers = f"{vision.GeminiProvider.base}/models/{model}", {"x-goog-api-key": key}
    elif which == "youtube":
        url, params = f"{youtube_api.BASE}/i18nLanguages", {"part": "snippet", "key": key}
    else:  # OpenAI and Groq answer the same way: the list of models
        url, headers = f"{whisper_engine.API_ENGINES[which]['base']}/models", {"Authorization": f"Bearer {key}"}
    try:
        r = requests.get(url, headers=headers, params=params, timeout=CHECK_SECONDS, proxies=vision._proxies())
    except requests.Timeout:
        return _no_answer(company)
    except requests.RequestException:
        return _unreachable(company)
    code, text = r.status_code, (r.text or "").lower()
    if code == 200:
        return _checked(True, KEY_WORKS[which])
    if which == "youtube":
        problem, _ = youtube_api.error_kind(r)
        if problem == "quota":  # counted against the key: it works
            return _checked(True, f"The key works. {youtube_api.QUOTA_USED_UP} {youtube_api.QUOTA_RESETS}")
        if problem == "off":
            return _works_but(f"{youtube_api.API_OFF} {youtube_api.TURN_API_ON}", YOUTUBE_API_PAGE)
        if problem == "blocked":  # pasting it again can't help: its restrictions must change
            return _checked(False, f"Google knows this key, but its restrictions block this app. "
                                   f"{youtube_api.UNBLOCK}", KEY_PAGES[which], blocked=True)
        if problem == "key" or code in (400, 401, 403):
            return _refused(which)
    if which == "gemini" and code == 404:
        return _works_but(f"The key works, but Google has no model called \"{model}\". Check the model name.")
    if which == "gemini" and code == 400 and "location is not supported" in text:
        return _checked(False, "Google doesn't offer Gemini in your country or region.")
    if which == "openai" and code in (401, 403) and ("insufficient permissions" in text or "missing scopes" in text):
        # A restricted key: OpenAI knows it, but it may not read the list of models
        return _checked(True, "OpenAI accepted this key, but its permissions are limited. If something fails, make "
                              "a key with All permissions at platform.openai.com/api-keys.", KEY_PAGES[which])
    if which == "openai" and code == 403 and ("country" in text or "region" in text or "territory" in text):
        return _checked(False, "OpenAI doesn't offer its service in your country or region.")
    if which == "openai" and code == 429 and "insufficient_quota" in text:
        return _works_but("The key works, but your OpenAI account has no credit left. Add some at "
                          "platform.openai.com (Billing), then check again.")
    if code in (401, 403) or (which == "gemini" and code == 400 and ("api_key" in text or "api key" in text)):
        return _refused(which)
    if code == 429:
        return _limit(company)
    if code >= 500:
        return _trouble(company)
    return _odd_answer(company, code)


def _check_claude(key: str) -> dict:
    """Claude: look up the model picked in Settings through the same client the descriptions use, so the proxy
    from Settings applies, and a sign-in with Anthropic's tool counts when no key is typed or saved."""
    company = COMPANIES["claude"]
    s = _quietly(settings.load, None) or dict(settings.DEFAULTS)
    provider = vision.ClaudeProvider(s.get("claude_model") or settings.DEFAULTS["claude_model"], key)
    try:
        anthropic, client = provider._client()
    except ToolkitError as exc:  # the connector isn't installed, the proxy can't be used for Claude, or no key
        if not key and str(exc) == str(vision._no_claude_key()):  # a sign-in setup that can't be read
            return _checked(False, "Paste a key first.")
        return _checked(False, f"{exc} {exc.hint or ''}".strip())
    if not key and not (client.api_key or client.auth_token or getattr(client, "credentials", None)):
        return _checked(False, "Paste a key first.")
    works, turned_down = (KEY_WORKS["claude"], KEY_REFUSED["claude"]) if key else \
        (CLAUDE_SIGN_IN_WORKS, CLAUDE_SIGN_IN_REFUSED)
    try:
        client.with_options(timeout=CHECK_SECONDS, max_retries=0).models.retrieve(provider.model)
    except anthropic.APITimeoutError:
        return _no_answer(company)
    except anthropic.APIConnectionError:
        return _unreachable(company)
    except anthropic.AuthenticationError:
        return _checked(False, turned_down, KEY_PAGES["claude"], refused=True)
    except (anthropic.PermissionDeniedError, anthropic.NotFoundError):
        return _works_but(f"The key works, but it can't use {provider.label}. Pick another Claude model.")
    except anthropic.RateLimitError:
        return _limit(company)
    except anthropic.APIStatusError as exc:
        if exc.status_code == 402 or getattr(exc, "type", None) == "billing_error":
            return _works_but("The key works, but your Anthropic account is out of credit. Add some at "
                              "platform.claude.com (Billing), then check again.")
        return _trouble(company) if exc.status_code >= 500 else _odd_answer(company, exc.status_code)
    except (anthropic.AnthropicError, TypeError):  # a sign-in that can't be read or renewed
        return _checked(False, turned_down, KEY_PAGES["claude"], refused=True)
    return _checked(True, works)


# --------------------------------------------------------------------------- Settings' "Use Social Toolkit in Claude"
# The Claude app (or Claude Code) starts toolkit_mcp.py, which uses the app through the routes above like the page
# does. These routes set that up; describe-plan is the one toolkit_mcp.py asks itself, so it never reads Settings.

@app.get("/api/claude/setup")
def claude_setup_info():
    return claude_setup.setup_info()


@app.post("/api/claude/bundle")
def claude_bundle():
    """"Add to Claude app": write data/claude/Social Toolkit.mcpb and open it, so Claude shows its install window."""
    return claude_setup.add_bundle()


class ClaudeConfigRequest(BaseModel):
    action: Literal["add", "remove"]


@app.post("/api/claude/config")
def claude_config(req: ClaudeConfigRequest):
    """"Other ways": add Social Toolkit to Claude's settings file, or take it out."""
    if req.action == "add" and not claude_setup.ready():
        file = claude_setup.find_desktop()["config_file"]
        return {"ok": False, "message": claude_setup.NOT_INSTALLED, "file": str(file or ""), "backup": None}
    return claude_setup.change_config(req.action)


@app.post("/api/claude/test")
def claude_test():
    """Start toolkit_mcp.py the way Claude does and ask it for its tools (at most 30 seconds)."""
    return claude_setup.self_test()


@app.get("/api/claude/describe-plan")
def claude_describe_plan(url: str = "", detail: str = "standard", provider: str = ""):
    """Who would describe a video and whether that costs money, for Claude to tell the user before it starts."""
    try:
        return claude_setup.describe_plan(url, detail, provider)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


if nexlev_api is not None:
    app.include_router(nexlev_api.router)  # Settings' NexLev card: /api/nexlev/...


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
    return HTMLResponse(_page(), headers={"Cache-Control": "no-store"})


def _page() -> str:
    """index.html, its script and style links naming the version of those files. After an update the browser loads
    the new ones: a copy it kept from before (without asking, for hours) would leave the page's new buttons doing
    nothing."""
    page = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    for name in ("app.js", "style.css"):
        version = hashlib.sha256((WEB_DIR / name).read_bytes()).hexdigest()[:12]
        page = page.replace(f'"/static/{name}"', f'"/static/{name}?v={version}"')
    return page


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
