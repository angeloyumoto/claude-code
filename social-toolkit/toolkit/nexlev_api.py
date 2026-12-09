"""Settings' NexLev card: connect (sign in in the browser), the page NexLev sends the browser back to, the status
and disconnect. server.py includes this router.

The page only ever learns whether NexLev is connected and as which account: never the sign-in itself.
"""

from __future__ import annotations

import html

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import nexlev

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
