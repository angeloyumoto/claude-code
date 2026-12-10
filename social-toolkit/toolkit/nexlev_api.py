"""Settings' NexLev card: connect (sign in in the browser), the page NexLev sends the browser back to, the status
and disconnect. And the Analytics tab's "NexLev numbers" for a YouTube channel. server.py includes this router.

The page only ever learns whether NexLev is connected and as which account: never the sign-in itself.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import threading
from concurrent.futures import Future
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from . import applog, nexlev
from .platforms import classify

router = APIRouter()

# The callback page reflects text from its address: it may run nothing and load nothing, wherever that text came
# from, and the sign-in in its address is never passed on.
CALLBACK_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
                               "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}
GO_BACK = "Go back to Social Toolkit and press Connect again."
# A check, a clock and an alert sign, drawn like the app's own icons; colors from style.css (light, dark)
MARKS = {
    "ok": '<path d="M20 6 9 17l-5-5"/>',
    "wait": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "error": '<circle cx="12" cy="12" r="9"/><path d="M12 8v5"/><path d="M12 16.5v.01"/>',
}
MARK_COLORS = {"ok": ("#006c10", "#53c556"), "wait": ("#666666", "#9c9c9c"), "error": ("#b42324", "#ff7b7b")}


@router.get("/api/nexlev/status")
def nexlev_status():
    """{"connected", "account", "signing_in", "error", "captions"}: the card polls this while the user signs in."""
    try:
        state = nexlev.status()
    except Exception:  # noqa: BLE001 - the card must always get an answer
        state = {**nexlev.status_brief(), "signing_in": False, "error": None}
    return {**state, "captions": nexlev.captions_mode()}


def callback_address(request: Request) -> str:
    """Where NexLev sends the browser back: this app, on the port the page uses. Always 127.0.0.1, the address
    NexLev is told about, whatever name the page was opened with."""
    port = request.url.port
    if port is None:
        server = request.scope.get("server") or ()
        port = server[1] if len(server) > 1 else None
    return f"http://127.0.0.1:{port}{nexlev.CALLBACK_PATH}" if port else f"http://127.0.0.1{nexlev.CALLBACK_PATH}"


@router.post("/api/nexlev/connect")
def nexlev_connect(request: Request):
    """{"url"}: NexLev's sign-in page, for the page to open in a new tab. Waits up to about 25 seconds for it."""
    try:
        url = nexlev.start_sign_in(callback_address(request))
    except nexlev.NexLevError as exc:
        raise HTTPException(502, " ".join(part for part in (exc.message, exc.hint) if part)) from None
    except Exception:  # noqa: BLE001 - never a bare error page; the error's text could name NexLev's addresses
        raise HTTPException(502, "Couldn't start the NexLev sign-in. Press Connect NexLev again in a "
                                 "minute.") from None
    return {"url": url}


@router.get(nexlev.CALLBACK_PATH, response_class=HTMLResponse)
def nexlev_callback(code: str | None = None, state: str | None = None, error: str | None = None,
                    iss: str | None = None):
    """The page NexLev sends the browser back to after the sign-in. Waits up to 30 seconds for the sign-in to
    finish, then says how it went."""
    try:
        outcome = nexlev.finish_sign_in(code, state, error=error, iss=iss)
    except Exception:  # noqa: BLE001 - the browser must get a page either way
        outcome = {"ok": False, "message": "Something went wrong while finishing the sign-in.", "account": None}
    if outcome.get("ok"):
        lines = ["You can close this tab and go back to Social Toolkit."]
        if outcome.get("account"):
            lines.append(f"Signed in as {outcome['account']}.")
        return callback_page("NexLev is connected", lines, "ok")
    if outcome.get("waiting"):
        return callback_page("NexLev is still finishing the sign-in", [outcome.get("hint") or ""], "wait")
    return callback_page("NexLev didn't connect", [outcome.get("message") or "The sign-in didn't work.", GO_BACK],
                         "error")


@router.post("/api/nexlev/disconnect")
def nexlev_disconnect():
    nexlev.disconnect()
    return {"ok": True}


# --------------------------------------------------------------------------- the Analytics tab's NexLev numbers

# What the page shows under the button when the request can't be for this analysis (NexLev isn't asked then)
NOT_A_CHANNEL = "NexLev numbers work only for a YouTube channel."
# The app keeps the newest jobs while it runs (jobs.MAX_KEPT_JOBS), and none once it's closed
GONE = "Social Toolkit doesn't have this analysis any more. Analyze the channel again, then press NexLev numbers."
NOT_YET = "This analysis isn't finished yet. Wait for it, then press NexLev numbers."
NOT_THIS = ("NexLev numbers work only with a finished analysis of this YouTube channel. Analyze the channel again, "
            "then press NexLev numbers.")
TROUBLE = "Something went wrong while asking NexLev. Try again in a minute."
TOO_LONG = nexlev.TOO_LONG
_CHANNEL_LINK = re.compile(r"(?i:youtube\.com/channel/)(UC[A-Za-z0-9_-]{22})(?![A-Za-z0-9_-])")
_running: dict[str, Future] = {}  # channel id -> its lookup on the way
_running_lock = threading.Lock()


@router.post("/api/nexlev/channel")
async def nexlev_channel(request: Request):
    """The "NexLev numbers" button for a finished analysis of a YouTube channel: {"channel_id": "UC...", "job_id":
    "<the analysis's job>"}. Asks NexLev once (one of the user's NexLev channel lookups) and answers {"fields",
    "text", "fetched"} (nexlev.channel_numbers, and the time in UTC), which the analysis's result keeps too, as
    result["nexlev"], so the numbers are there after a reload. An analysis that has them already (a page reloaded
    while NexLev was asked, or open twice, may still show the button) gets those, and NexLev isn't asked again.

    Otherwise a plain message ({"detail"}), with 400: not a finished analysis of this channel (NexLev isn't asked);
    409: NexLev isn't connected, or wants a new sign-in; 429: the allowance is used up; 403: the user's plan doesn't
    include it; 502: NexLev had trouble or didn't answer; 503: the part that connects to NexLev isn't installed, or
    is installed but didn't start."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - not JSON at all
        body = None
    body = body if isinstance(body, dict) else {}
    channel_id = body.get("channel_id")
    if not isinstance(channel_id, str) or not nexlev.CHANNEL_ID.fullmatch(channel_id):
        raise HTTPException(400, NOT_A_CHANNEL)
    job = _analysis(body.get("job_id"), channel_id)
    try:
        return await run_in_threadpool(_look_up, job, channel_id)  # a minute or two at most (nexlev.CALL_SECONDS)
    except nexlev.NexLevError as exc:
        raise HTTPException(_status_of(exc), " ".join(part for part in (exc.message, exc.hint) if part)) from None
    except Exception:  # noqa: BLE001 - never a bare error page, nor the error's own text
        applog.exception("NexLev's numbers for a channel failed")
        raise HTTPException(502, TROUBLE) from None


def _analysis(job_id: Any, channel_id: str):
    """The job of the finished analysis of this YouTube channel; 400 with a plain message for any other."""
    from . import server  # here: server.py includes these routes, so it's loaded after this file

    job = server.jobs.get(job_id) if isinstance(job_id, str) and job_id else None
    if job is None:  # the app was closed and opened again since, or it was never there
        raise HTTPException(400, GONE)
    if job.kind == "analytics" and job.status in ("queued", "running"):
        raise HTTPException(400, NOT_YET)
    result = job.result
    if job.kind != "analytics" or job.status != "done" or not isinstance(result, dict) \
            or result.get("kind") != "profile" or result.get("platform") != "youtube" or _is_playlist(job.url) \
            or channel_id not in _channels_of(job.url, result):
        raise HTTPException(400, NOT_THIS)
    return job


def _is_playlist(url: str) -> bool:
    try:
        return classify(url).kind == "playlist"
    except Exception:  # noqa: BLE001 - a link the app analyzed is one it can read
        return False


def _channels_of(url: Any, result: dict) -> set[str]:
    """The channel ids an analysis names: in its result (where the page finds one too), or in the link analyzed."""
    profile = result.get("profile") if isinstance(result.get("profile"), dict) else {}
    found = {value for value in (result.get("channel_id"), profile.get("channel_id"), profile.get("channelId"),
                                 profile.get("id"))
             if isinstance(value, str) and nexlev.CHANNEL_ID.fullmatch(value)}
    for link in (profile.get("url"), url):
        match = _CHANNEL_LINK.search(link) if isinstance(link, str) else None
        if match:
            found.add(match.group(1))
    return found


def _look_up(job, channel_id: str) -> dict:
    """NexLev's numbers for the channel, with the time they came, kept with the analysis (job). Another lookup of
    the user's (2 a day on NexLev's Free plan) is never spent where it isn't needed: an analysis that has the
    numbers already gets those, and a request for a channel whose lookup is on its way (the page was reloaded
    meanwhile, or is open twice) waits for that one."""
    with _running_lock:
        kept = _kept(job)
        if kept is not None:
            return kept
        running = _running.get(channel_id)
        mine = running is None
        if mine:
            running = _running[channel_id] = Future()
    if not mine:
        try:
            numbers = running.result(timeout=nexlev.CALL_SECONDS + 30)
        except TimeoutError:
            raise nexlev.NexLevError(*TOO_LONG) from None
        _keep(job, numbers)
        return numbers
    try:
        found = nexlev.channel_numbers(channel_id)
        numbers = {"fields": dict(found.get("fields") or {}),
                   "text": str(found.get("text") or "")[:nexlev.CHANNEL_TEXT_CHARS], "fetched": _utc_now()}
        _keep(job, numbers)  # before the lookup counts as finished: a request from then on finds the numbers
        running.set_result(numbers)
        return numbers
    except BaseException as exc:
        running.set_exception(exc)
        raise
    finally:
        with _running_lock:
            _running.pop(channel_id, None)


def _kept(job) -> dict | None:
    """The NexLev numbers the analysis keeps, if it has them."""
    numbers = job.result.get("nexlev") if isinstance(job.result, dict) else None
    return numbers if isinstance(numbers, dict) and isinstance(numbers.get("fields"), dict) else None


def _keep(job, numbers: dict) -> None:
    # A new result rather than a change to the old one, which a poll of the jobs may be reading right now
    job.result = {**job.result, "nexlev": numbers}


def _utc_now() -> str:
    """Like 2026-12-09T20:45:12Z."""
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _status_of(exc: Any) -> int:
    if isinstance(exc, nexlev.NeedsSignIn):
        return 409
    if isinstance(exc, nexlev.AllowanceUsed):
        return 429
    if isinstance(exc, nexlev.NotInPlan):
        return 403
    # Not installed, or installed but it didn't start: with the same hint as the NexLev card's Connect button
    if exc.message == nexlev.NOT_INSTALLED or isinstance(exc, nexlev.NotStarted):
        return 503
    return 502


def callback_page(title: str, lines: list[str], kind: str) -> HTMLResponse:
    """A small page in the app's colors (light and dark like the computer), with nothing to run or load. Every
    piece of text is escaped: some of it comes from the address, which anyone can write."""
    body = "".join(f"<p>{html.escape(line)}</p>" for line in lines if line)
    mark = MARKS.get(kind, MARKS["error"])
    light, dark = MARK_COLORS.get(kind, MARK_COLORS["error"])
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · Social Toolkit</title>
<style>
:root {{ color-scheme: light; --page: #f9f9f9; --surface: #ffffff; --text: #191919; --text-2: #666666;
  --border: rgba(11, 11, 11, 0.10); --mark: {light}; }}
@media (prefers-color-scheme: dark) {{
  :root {{ color-scheme: dark; --page: #0b0b0b; --surface: #191919; --text: #efefef; --text-2: #9c9c9c;
    --border: rgba(255, 255, 255, 0.10); --mark: {dark}; }}
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 24px;
  background: var(--page); color: var(--text); font: 15px/1.5 system-ui, -apple-system, "Segoe UI", Roboto,
  sans-serif; }}
main {{ max-width: 480px; width: 100%; background: var(--surface); border: 1px solid var(--border);
  border-radius: 12px; padding: 28px; }}
svg {{ width: 32px; height: 32px; stroke: var(--mark); fill: none; stroke-width: 2; stroke-linecap: round;
  stroke-linejoin: round; }}
h1 {{ font-size: 22px; font-weight: 650; line-height: 1.25; margin: 12px 0 8px; }}
p {{ margin: 8px 0 0; overflow-wrap: anywhere; }}
p + p {{ color: var(--text-2); }}
</style>
</head>
<body>
<main>
<svg viewBox="0 0 24 24" aria-hidden="true">{mark}</svg>
<h1>{html.escape(title)}</h1>
{body}
</main>
</body>
</html>
"""
    return HTMLResponse(page, headers=CALLBACK_HEADERS)
