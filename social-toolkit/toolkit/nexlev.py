"""NexLev in Social Toolkit: sign in once in the browser (the same way Claude connects to NexLev), then the app can
ask NexLev for things YouTube won't always give the app itself, such as a video's captions, and for NexLev's own
estimates of a channel (its earnings, RPM, outlier score...).

Every NexLev lookup counts toward the user's NexLev allowance (shared with their own Claude use of NexLev), so the
app only ever asks for the tools in ALLOWED_TOOLS, and only when the user has turned that on (captions) or pressed
the button for it (a channel's numbers). The sign-in is kept in data/nexlev.json (readable by this computer's user
only), next to the API keys in data/settings.json. The page never receives it and nothing from it is logged:
/api/status and Settings only learn whether NexLev is connected and as which account.

The sign-in is the standard one for connections like this (OAuth with PKCE and self-registration). The MCP SDK
does that part. It can't renew a stored sign-in after the app restarts (it doesn't know when the stored one runs
out, nor NexLev's renewal address until NexLev has refused it), so this file renews it itself, with the addresses
it kept at sign-in. Tests run against a stand-in NexLev (tests/fake_nexlev.py), never the real one.
"""

from __future__ import annotations

import datetime as dt
import hmac
import importlib.util
import json
import logging
import math
import os
import re
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from . import __version__, applog, python_rule, settings
from .errors import ToolkitError

SERVER_URL = "https://prod.dashboard.nexlev.io/api/claude-mcp"
CALLBACK_PATH = "/api/nexlev/callback"
SIGN_IN_SECONDS = 600  # how long the user may take on NexLev's sign-in page
URL_WAIT_SECONDS = 25  # how long Connect waits for NexLev to hand out its sign-in page
FINISH_WAIT_SECONDS = 30  # how long the page NexLev sends the browser back to waits for the sign-in to finish
CALL_SECONDS = 90  # one lookup, all in
HTTP_SECONDS = 30  # one request to NexLev
RENEW_EARLY_SECONDS = 120  # renew the sign-in this long before it runs out
# Once NexLev says a tool's allowance is used up, the app stops asking for that tool for this long: a batch of
# transcripts would otherwise knock on NexLev's door for every video, to hear the same answer. NexLev counts each
# tool's lookups on their own (on the Free plan, 5 caption lookups but 2 channel lookups a day), so the other tools
# are still asked.
ALLOWANCE_REST_SECONDS = 600
# Once a lookup has waited for NexLev in vain (HTTP_SECONDS or more, then failed), the app stops asking for this long,
# for every tool (a NexLev that doesn't answer answers no tool): the lookups waiting their turn would otherwise each
# wait as long, one after another
NO_ANSWER_REST_SECONDS = 60
CLIENT_NAME = "Social Toolkit"
# The scopes NexLev's sign-in offers (its discovery document); with them the app can show which account is connected
SCOPES = "openid profile email"
# When the app asks NexLev for YouTube captions (Settings > NexLev, the nexlev_captions setting). The first is the
# default: only when YouTube won't give them to the app.
CAPTION_MODES = ("blocked", "first", "off")
# Every NexLev tool the app may call. Each call spends the user's NexLev allowance, so nothing else is ever sent.
ALLOWED_TOOLS = ("get_video_transcript", "get_channel_analytics")
# A YouTube channel's id, the only thing get_channel_analytics is ever sent
CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")
CHANNEL_TEXT_CHARS = 4000  # the most of NexLev's own text kept with a channel's numbers

CONNECT_AGAIN = "Open Settings > NexLev and press Connect NexLev."
# NexLev turned down the sign-in the app keeps: the card still says connected (nothing was removed), so the
# button to press is the one shown then.
NOT_ACCEPTED = "NexLev didn't accept your sign-in."
SIGN_IN_AGAIN = "Open Settings > NexLev and press Connect NexLev again."
TURNED_DOWN = ("NexLev didn't accept your sign-in the last time Social Toolkit asked it for something. "
               "Press Connect NexLev again and sign in on NexLev's page.")
SIGN_IN_MARGIN_SECONDS = 90  # past SIGN_IN_SECONDS, how long the steps around the sign-in page may take in all
NOT_INSTALLED = "The part of Social Toolkit that connects to NexLev isn't installed yet."
# It is installed, but this run of the app couldn't load it; the reason follows in brackets
NOT_STARTED = "The part of Social Toolkit that connects to NexLev is installed but didn't start"
REASON_CHARS = 160
UNKNOWN_ANSWER = "NexLev sent an answer Social Toolkit doesn't understand."
UNKNOWN_ANSWER_HINT = "NexLev may have changed something. Try again later; an update of Social Toolkit may be needed."


class NexLevError(ToolkitError):
    """Something NexLev-related didn't work. The message and hint are plain sentences, fit for the page."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message, hint)
        self.message = message


class NeedsSignIn(NexLevError):
    """NexLev isn't connected (any more): the user has to press Connect NexLev."""


class NoCaptions(NexLevError):
    """NexLev answered, but it has no captions for the video."""


class Stopped(NexLevError):
    """The job that asked was cancelled, so the lookup was stopped."""


class AllowanceUsed(NexLevError):
    """NexLev's daily or weekly allowance of lookups is used up: for one tool (NexLev counts each tool's lookups on
    their own), so the message names the channel lookups when those are the ones used up."""

    def __init__(self, tool: str = "get_video_transcript"):
        channel = tool == "get_channel_analytics"
        super().__init__(f"You've used up your NexLev {'channel lookups' if channel else 'allowance'} for now.",
                         f"NexLev allows a set number of {'channel lookups' if channel else 'lookups'} each day and "
                         "each week, shared with your Claude use of NexLev. Try again later, or check your plan on "
                         "nexlev.io.")


class NotInPlan(NexLevError):
    """The user's NexLev plan doesn't include the tool."""

    def __init__(self):
        super().__init__("Your NexLev plan doesn't include this.", "Check your plan on nexlev.io.")


class NotStarted(NexLevError):
    """The part that connects to NexLev (the Claude part, one of run.py's optional parts) is installed, but this run of
    the app couldn't load it. Starting the app again usually fixes it, and the Start file checks the part then."""


class _Refused(Exception):
    """NexLev turned the stored sign-in down and asked for a new one, which can't happen without the user."""


TOO_LONG = ("NexLev took too long to answer.", "Try again in a minute.")


def _no_answer() -> NexLevError:
    return NexLevError("NexLev took too long to answer just now.", "Try again in a minute.")


def not_installed_hint() -> str:
    return f"Close Social Toolkit and open it again with {python_rule.start_file()} to finish installing it."


def not_started_hint() -> str:
    """What to do when the part is installed but didn't start. On Windows the Claude app's own copy of Social Toolkit
    keeps the part's files in use, so Claude is quit too; a Mac has no such trouble (and no icon near the clock)."""
    start = python_rule.start_file()
    if sys.platform.startswith("win"):
        steps = ("Close Social Toolkit (the black window). If you added Social Toolkit to the Claude app, quit Claude "
                 f"too (right-click its icon near the clock and choose Quit). Then open Social Toolkit again with "
                 f"{start}.")
    else:
        steps = f"Close Social Toolkit (the black window), then open it again with {start}."
    return steps + " If this message comes back, send a picture of it to whoever helps you."


# The HTTP libraries log every request at INFO and the SDK logs a full traceback when a sign-in is needed; the black
# window shouldn't fill with NexLev's addresses, and the app says what went wrong in plain words instead.
for _name in ("httpx2", "httpcore2", "httpx", "httpcore", "mcp.client"):
    logging.getLogger(_name).setLevel(logging.WARNING)
logging.getLogger("mcp.client.auth").setLevel(logging.CRITICAL)

# data/nexlev.json is read and written from several threads. Reads take the lock too: on Windows a file can't be
# replaced while another thread has it open.
_file_lock = threading.RLock()
# One NexLev conversation at a time: two renewing the sign-in at once would each spend the same renewal pass, and
# NexLev accepts it only once.
_call_lock = threading.Lock()
_flow_lock = threading.Lock()  # the sign-in in progress (_pending) and the last sign-in error


# --------------------------------------------------------------------------- the file

def auth_file() -> Path:
    return settings.DATA_DIR / "nexlev.json"


def _read() -> dict:
    with _file_lock:
        try:
            data = json.loads(auth_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    """Replace the file in one step, readable by this computer's user only (like an SSH key)."""
    path = auth_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".nexlev-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:  # Windows: a virus scanner can hold the file for a moment
                if attempt == 4:
                    raise
                time.sleep(0.1)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _change(connection: str | None, **changes: Any) -> bool:
    """Change data/nexlev.json, but only while it still holds the same connection: a lookup that renews the
    sign-in must not bring back a connection the user has just removed, or overwrite a newer sign-in.
    A value of None removes that entry. Returns whether it changed anything."""
    with _file_lock:
        data = _read()
        if not data or data.get("connection") != connection:
            return False
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        _write(data)
        return True


def _kept_secrets() -> list[str]:
    """The sign-in the app keeps. NexLev's own error text, which goes to the log for support, may quote it: the log
    hides these like the keys saved in Settings."""
    data = _read()
    tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    client = data.get("client") if isinstance(data.get("client"), dict) else {}
    return [value for value in (tokens.get("access_token"), tokens.get("refresh_token"), tokens.get("id_token"),
                                client.get("client_secret")) if isinstance(value, str)]


applog.keep_hidden(_kept_secrets)


def _is_connected(data: dict) -> bool:
    tokens = data.get("tokens")
    return isinstance(tokens, dict) and isinstance(tokens.get("access_token"), str) and bool(tokens["access_token"])


def _account_of(data: dict) -> str | None:
    account = data.get("account")
    if not isinstance(account, dict):
        return None
    for key in ("email", "name"):
        value = account.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return None


def _expiry(expires_in: Any) -> float | None:
    try:
        seconds = float(expires_in)
    except (TypeError, ValueError):
        return None
    return time.time() + seconds if seconds > 0 else None


# --------------------------------------------------------------------------- what Settings shows

def status_brief() -> dict:
    """{"connected", "account", "needs_sign_in"} for /api/status. Reads data/nexlev.json only (no network) and never
    fails. needs_sign_in: still connected, but NexLev turned the sign-in down the last time it was asked."""
    try:
        data = _read()
        connected = _is_connected(data)
        return {"connected": connected, "account": _account_of(data) if connected else None,
                "needs_sign_in": connected and data.get("turned_down") is True}
    except Exception:  # noqa: BLE001 - the status must always answer
        return {"connected": False, "account": None, "needs_sign_in": False}


def captions_mode() -> str:
    """Settings' "Use NexLev for YouTube captions": blocked (the default), first or off."""
    try:
        value = settings.load().get("nexlev_captions")
    except Exception:  # noqa: BLE001 - a damaged settings file: the default
        return CAPTION_MODES[0]
    return value if value in CAPTION_MODES else CAPTION_MODES[0]


def status() -> dict:
    """For Settings' NexLev card: {"connected", "account", "signing_in", "needs_sign_in", "error"}. Never the
    sign-in itself. needs_sign_in: still connected, but NexLev turned the sign-in down the last time it was asked,
    so the card offers Connect NexLev again."""
    brief = status_brief()
    with _flow_lock:
        pending, error = _pending, _last_error
    signing_in = bool(pending and not pending.finished.is_set() and not pending.stopped
                      and time.time() - pending.started < SIGN_IN_SECONDS)
    needs_sign_in = brief["needs_sign_in"]
    if needs_sign_in and not error:
        error = TURNED_DOWN
    return {**brief, "signing_in": signing_in, "needs_sign_in": needs_sign_in and not signing_in,
            "error": None if signing_in else error}


# --------------------------------------------------------------------------- what the SDK needs

_SDK: dict | None = None


def _sdk() -> dict:
    """The MCP SDK, imported only when NexLev is used: it is one of the app's optional parts (run.py), and the app
    starts without it."""
    global _SDK
    if _SDK is None:
        try:
            _SDK = _load_sdk()
        except Exception as exc:  # noqa: BLE001 - missing, or installed but broken
            raise _load_failed(exc) from None
    return _SDK


def _load_failed(exc: Exception) -> NexLevError:
    """Why the part that connects to NexLev can't be used: not installed (yet), or installed but it didn't load. Called
    while exc is handled: the app log gets its traceback (it stays on this computer). The second case also leaves
    check_part_file() for the Start file, which checks the part again at the next start (run.py)."""
    applog.exception("The part that connects to NexLev couldn't be loaded")
    if not _mcp_found():
        return NexLevError(NOT_INSTALLED, not_installed_hint())
    reason = _one_line(exc)
    _leave_check_note(reason)
    return NotStarted(f"{NOT_STARTED} ({reason}).", not_started_hint())


def _mcp_found() -> bool:
    """The "mcp" package is installed: the same test as the NexLev card's "isn't installed yet" note (/api/status's
    mcp, claude_setup.mcp_installed)."""
    try:
        return importlib.util.find_spec("mcp") is not None
    except (ImportError, ValueError):
        return False


def _one_line(exc: BaseException) -> str:
    """The error's type and message on one line, like "ModuleNotFoundError: No module named 'pywintypes'", cut to
    about REASON_CHARS and cleaned like the app's other error text (it can't hold a key, but it is shown)."""
    message = " ".join(str(exc).split())
    text = applog.hide_keys(f"{type(exc).__name__}: {message}" if message else type(exc).__name__)
    return text if len(text) <= REASON_CHARS else text[:REASON_CHARS - 1].rstrip() + "…"


def check_part_file() -> Path:
    """Asks the Start file to check the Claude part at the next start (run.py, CHECK_CLAUDE_FILE)."""
    return settings.DATA_DIR / "check-claude-part"


def _leave_check_note(reason: str) -> None:
    try:
        path = check_part_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        when = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        path.write_text(json.dumps({"reason": reason, "time": when}), encoding="utf-8")
    except Exception:  # noqa: BLE001 - only a note: the message on the page still says what to do
        pass


def _load_sdk() -> dict:
    import anyio
    import httpx2
    from mcp.client.auth import (AuthorizationCodeResult, OAuthClientProvider, OAuthFlowError, OAuthRegistrationError,
                                 OAuthTokenError)
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
    from mcp.shared.exceptions import MCPError
    try:
        from mcp.types import Implementation
        client_info = Implementation(name=CLIENT_NAME, version=__version__)
    except Exception:  # noqa: BLE001 - only a courtesy to NexLev: the SDK's own name does too
        client_info = None
    return dict(anyio=anyio, httpx2=httpx2, AuthorizationCodeResult=AuthorizationCodeResult,
                OAuthClientProvider=OAuthClientProvider, OAuthFlowError=OAuthFlowError,
                OAuthRegistrationError=OAuthRegistrationError, OAuthTokenError=OAuthTokenError,
                ClientSession=ClientSession, streamable_http_client=streamable_http_client,
                OAuthClientInformationFull=OAuthClientInformationFull, OAuthClientMetadata=OAuthClientMetadata,
                OAuthToken=OAuthToken, MCPError=MCPError, client_info=client_info)


def _proxy() -> str:
    """The proxy from Settings > Advanced: NexLev is reached the same way as the rest of the internet."""
    try:
        proxy = str(settings.load().get("proxy") or "").strip()
    except Exception:  # noqa: BLE001
        return ""
    if proxy and "://" not in proxy:
        proxy = "http://" + proxy  # what the other parts of the app assume too
    return proxy


def _http_client(sdk: dict, **kwargs: Any):
    kwargs.setdefault("timeout", HTTP_SECONDS)
    limit = sdk["httpx2"].Timeout(kwargs["timeout"]).as_dict()

    async def time_limit(request) -> None:
        # The SDK builds its sign-in requests (discovery, registration, the code exchange) itself, without the
        # client's time limit: a NexLev that never answers one would hold the sign-in up for good
        request.extensions.setdefault("timeout", limit)

    kwargs["event_hooks"] = {"request": [time_limit]}
    proxy = _proxy()
    if proxy:
        kwargs["proxy"] = proxy
    try:
        return sdk["httpx2"].AsyncClient(**kwargs)
    except (ValueError, ImportError, TypeError):  # e.g. socks5:// needs an extra package
        raise NexLevError("The proxy in Settings can't be used for NexLev.",
                          "Use an address like http://host:port in Settings > Advanced, or clear it.") from None


class _Storage:
    """The SDK's token storage, kept in data/nexlev.json.

    During a sign-in (sign_in_redirect set) nothing is written: what NexLev hands out is kept here until the sign-in
    has worked, so an existing connection stays as it was if the user gives up halfway, and no old sign-in is sent
    to NexLev in place of the new one. A registration made for another address (the app on another port) isn't
    reused. Otherwise (a lookup) it reads and writes the file, as long as it holds the same connection."""

    def __init__(self, sdk: dict, sign_in_redirect: str | None = None, connection: str | None = None):
        self.sdk = sdk
        self.sign_in_redirect = sign_in_redirect
        self.connection = connection
        self.new_tokens = None
        self.new_client = None

    async def get_tokens(self):
        if self.sign_in_redirect:
            return self.new_tokens
        data = _read()
        if data.get("connection") != self.connection or not _is_connected(data):
            return None
        try:
            return self.sdk["OAuthToken"].model_validate(data["tokens"])
        except Exception:  # noqa: BLE001 - a damaged file reads as not signed in (its text is never shown)
            return None

    async def set_tokens(self, tokens) -> None:
        if self.sign_in_redirect:
            self.new_tokens = tokens
            return
        _change(self.connection, tokens=tokens.model_dump(mode="json", exclude_none=True),
                expires_at=_expiry(tokens.expires_in))

    async def get_client_info(self):
        if self.new_client is not None:
            return self.new_client
        info = _read().get("client")
        if not isinstance(info, dict):
            return None
        if self.sign_in_redirect and self.sign_in_redirect not in (info.get("redirect_uris") or []):
            return None  # registered for another address: register again
        try:
            return self.sdk["OAuthClientInformationFull"].model_validate(info)
        except Exception:  # noqa: BLE001 - a damaged entry: register again
            return None

    async def set_client_info(self, client_info) -> None:
        if self.sign_in_redirect:
            self.new_client = client_info
            return
        _change(self.connection, client=client_info.model_dump(mode="json", exclude_none=True))


def _provider(sdk: dict, storage: _Storage, redirect_uri: str, redirect_handler=None, callback_handler=None):
    metadata = sdk["OAuthClientMetadata"](
        client_name=CLIENT_NAME,
        redirect_uris=[redirect_uri],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
        scope=SCOPES,
    )
    return sdk["OAuthClientProvider"](server_url=SERVER_URL, client_metadata=metadata, storage=storage,
                                      redirect_handler=redirect_handler, callback_handler=callback_handler)


def _first_cause(exc: BaseException) -> BaseException:
    """The error inside the SDK's task groups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


async def _session(sdk: dict, provider, work):
    async with _http_client(sdk, auth=provider) as http:
        async with sdk["streamable_http_client"](SERVER_URL, http_client=http) as streams:
            read, write = streams[0], streams[1]
            async with sdk["ClientSession"](read, write, client_info=sdk["client_info"]) as session:
                await session.initialize()
                return await work(session)


def _safe_address(url: Any) -> bool:
    """Where the app may send the sign-in: NexLev's own addresses are https (the stand-in in the tests runs on this
    computer)."""
    if not isinstance(url, str):
        return False
    parts = urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost"))


# --------------------------------------------------------------------------- signing in

_REPLACED, _STOPPED, _GAVE_UP = "\x00replaced", "\x00stopped", "\x00gave-up"


@dataclass
class _SignIn:
    redirect_uri: str
    started: float = field(default_factory=time.time)
    url: str | None = None
    state: str | None = None  # the one in url: the browser must come back with it
    url_ready: threading.Event = field(default_factory=threading.Event)
    code: str | None = None
    returned_state: str | None = None
    iss: str | None = None
    denied: str | None = None  # NexLev's error code, or one of the reasons above
    answered: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)
    stopped: bool = False  # Disconnect, a newer sign-in, or Connect gave up waiting: never keep this one
    error: str | None = None
    hint: str | None = None


_pending: _SignIn | None = None
_last_error: str | None = None
_rest_until = 0.0  # NexLev didn't answer: no lookups of any tool before this time (NO_ANSWER_REST_SECONDS)
_used_up: dict[str, float] = {}  # tool -> its allowance is used up: none of its lookups before this time


def _stop(sign_in: _SignIn | None, reason: str) -> None:
    """Make a sign-in in progress give up (callers hold _flow_lock)."""
    if sign_in is None or sign_in.finished.is_set():
        return
    sign_in.stopped = True
    if not sign_in.answered.is_set():
        sign_in.denied = reason
        sign_in.answered.set()


def start_sign_in(redirect_uri: str) -> str:
    """Begin connecting: returns NexLev's sign-in page, to open in the browser. NexLev sends the browser back to
    redirect_uri (the app's CALLBACK_PATH), where finish_sign_in takes over. A sign-in left half done gives way to
    this one."""
    global _pending, _last_error
    try:
        sdk = _sdk()  # before anything starts: says plainly when the part isn't installed
    except NotStarted as exc:  # Settings' "What's set up" says it too, as for a sign-in that failed
        with _flow_lock:
            _last_error = f"{exc.message} {exc.hint}"
        raise
    sign_in = _SignIn(redirect_uri=redirect_uri)
    with _flow_lock:
        _stop(_pending, _REPLACED)
        _pending = sign_in
        _last_error = None
    threading.Thread(target=_run_sign_in, args=(sign_in, sdk), daemon=True, name="nexlev-sign-in").start()
    got_url = sign_in.url_ready.wait(URL_WAIT_SECONDS) and sign_in.url
    if not got_url:
        with _flow_lock:
            _stop(sign_in, _GAVE_UP)  # so it can't finish later by surprise
        sign_in.finished.wait(2)
        problem = NexLevError(sign_in.error or "NexLev didn't answer in time.",
                              sign_in.hint or "Check your internet connection, then press Connect NexLev again.")
        with _flow_lock:
            if _pending is sign_in:  # Settings shows it too
                _last_error = f"{problem.message} {problem.hint}"
        raise problem
    if sign_in.stopped:  # Connect was pressed again meanwhile: that one's page is the one to open
        raise NexLevError("A newer sign-in replaced this one.", "Use the newest NexLev tab.")
    return sign_in.url


def finish_sign_in(code: str | None, state: str | None, error: str | None = None, iss: str | None = None,
                   wait: float = FINISH_WAIT_SECONDS) -> dict:
    """The browser came back from NexLev. Hand its answer to the sign-in waiting for it, and wait for that to finish.

    Returns {"ok", "message", "hint", "account"} for the page the browser shows. An answer that doesn't carry the
    check value the sign-in sent (state) is not this sign-in's, and leaves the one in progress alone. A page
    loaded again after the sign-in finished shows how it ended."""
    with _flow_lock:
        sign_in = _pending
        if sign_in is None or not sign_in.state:
            return _stray()
        # Any web page can send the browser to this address, with a code or an error of its choice. Only NexLev
        # knows the check value, so without it nothing here is used: neither a code nor an error ends the sign-in
        if not state or not hmac.compare_digest(str(state).encode("utf-8"), sign_in.state.encode("utf-8")):
            return _stray()
        if not sign_in.answered.is_set() and not sign_in.finished.is_set():
            sign_in.code, sign_in.returned_state, sign_in.iss = code, state, iss
            sign_in.denied = _error_code(error) if error else None
            sign_in.answered.set()
    sign_in.finished.wait(wait)
    if not sign_in.finished.is_set():
        return {"ok": False, "waiting": True, "message": "NexLev is still finishing the sign-in.",
                "hint": "Go back to Social Toolkit: it shows there when NexLev is connected.", "account": None}
    if sign_in.error:
        return {"ok": False, "message": sign_in.error, "hint": sign_in.hint, "account": None}
    return {"ok": True, "message": "NexLev is connected.", "hint": None, "account": status_brief()["account"]}


def _stray() -> dict:
    return {"ok": False, "message": "This sign-in has already finished or expired.", "hint": None, "account": None}


def _error_code(error: str) -> str:
    """NexLev's error code from the address (like access_denied), as text that can be shown anywhere: anyone can
    write that address, so only letters, digits and _ . - are kept (the pages escape it as well)."""
    text = re.sub(r"[^A-Za-z0-9_.-]", "", str(error))[:60]
    return text or "unknown"


def _query_value(url: str, name: str) -> str | None:
    values = parse_qs(urlsplit(url).query).get(name)
    return values[0] if values else None


# What NexLev's sign-in page can send back instead of a sign-in (the standard error codes), in plain words.
# Anything else gets the last line; its code goes to the log for support, never to the page.
_NOT_ALLOWED = ("The connection wasn't allowed on NexLev's page.",
                "Press Connect NexLev again and choose Allow on NexLev's page.")
_NEXLEV_TROUBLE = ("NexLev had a problem on its side.", "Try Connect NexLev again in a few minutes.")
_REQUEST_REFUSED = ("NexLev didn't accept Social Toolkit's sign-in request.",
                    "Press Connect NexLev again. If it keeps happening, NexLev may have changed something.")
_SIGN_IN_THERE = ("NexLev needs you to finish signing in on its page.",
                  "Press Connect NexLev again and sign in on NexLev's page.")
_DENIALS = {
    "access_denied": _NOT_ALLOWED,
    "server_error": _NEXLEV_TROUBLE, "temporarily_unavailable": _NEXLEV_TROUBLE,
    **dict.fromkeys(("invalid_scope", "invalid_request", "unauthorized_client", "unsupported_response_type",
                     "invalid_client"), _REQUEST_REFUSED),
    **dict.fromkeys(("login_required", "consent_required", "interaction_required"), _SIGN_IN_THERE),
}
_DIDNT_FINISH = ("NexLev didn't finish the sign-in.", "Press Connect NexLev again.")


def _denial(code: str) -> NexLevError:
    if code == _REPLACED:
        return NexLevError("A newer sign-in replaced this one.", "Use the newest NexLev tab.")
    if code == _STOPPED:
        return NexLevError("The sign-in was stopped.", None)
    if code == _GAVE_UP:
        return NexLevError("NexLev didn't answer in time.",
                           "Check your internet connection, then press Connect NexLev again.")
    if code not in _DENIALS:
        applog.note(f"NexLev's sign-in page sent back the error code {code!r}.")
    return NexLevError(*_DENIALS.get(code, _DIDNT_FINISH))


def _sign_in_problem(sdk: dict, cause: BaseException) -> tuple[str, str]:
    """A failed sign-in in plain words. The error's own text is never shown: it can hold parts of the sign-in."""
    if isinstance(cause, sdk["OAuthRegistrationError"]):
        return ("NexLev didn't accept Social Toolkit's request to connect.",
                "Try again later. If it keeps happening, NexLev may not let apps like this one connect yet.")
    if isinstance(cause, (sdk["OAuthFlowError"], sdk["OAuthTokenError"])):
        return "The NexLev sign-in didn't finish properly.", "Press Connect NexLev again."
    # Before the connection errors: a timeout is one of them (TimeoutError is an OSError)
    if isinstance(cause, (TimeoutError, sdk["httpx2"].TimeoutException)):
        return "NexLev took too long to answer.", "Try Connect NexLev again in a minute."
    if isinstance(cause, (sdk["httpx2"].TransportError, OSError)):
        return "Couldn't reach NexLev.", "Check your internet connection, then press Connect NexLev again."
    return "Couldn't connect to NexLev.", "Press Connect NexLev again in a minute."


def _run_sign_in(sign_in: _SignIn, sdk: dict) -> None:
    global _last_error
    anyio = sdk["anyio"]

    async def on_redirect(url: str) -> None:
        if not _safe_address(url):
            raise NexLevError("NexLev's sign-in page has an address Social Toolkit doesn't trust.",
                              "Try again later.")
        sign_in.state = _query_value(url, "state")
        sign_in.url = url
        sign_in.url_ready.set()

    async def on_callback():
        left = max(1.0, SIGN_IN_SECONDS - (time.time() - sign_in.started))
        answered = await anyio.to_thread.run_sync(sign_in.answered.wait, left, abandon_on_cancel=True)
        if not answered:
            raise NexLevError("The NexLev sign-in wasn't finished in time.", "Press Connect NexLev again.")
        if sign_in.denied:
            raise _denial(sign_in.denied)
        return sdk["AuthorizationCodeResult"](code=sign_in.code or "", state=sign_in.returned_state,
                                              iss=sign_in.iss)

    async def flow():
        storage = _Storage(sdk, sign_in_redirect=sign_in.redirect_uri)
        provider = _provider(sdk, storage, sign_in.redirect_uri, on_redirect, on_callback)

        async def check(session):
            return True

        # The new sign-in works with NexLev's tools (no lookup is spent). All of it has a time limit: the user's
        # time on NexLev's page, and some for the steps around it; NexLev slow to answer can't keep it going
        with anyio.fail_after(SIGN_IN_SECONDS + SIGN_IN_MARGIN_SECONDS):
            await _session(sdk, provider, check)
        connection = await anyio.to_thread.run_sync(_commit, sign_in, storage, _endpoints_from(provider))
        await _remember_account(sdk, connection)

    try:
        anyio.run(flow)
    except BaseException as exc:  # noqa: BLE001 - whatever went wrong, the page must hear about it
        cause = _first_cause(exc)
        if isinstance(cause, NexLevError):
            sign_in.error, sign_in.hint = cause.message, cause.hint
        else:
            sign_in.error, sign_in.hint = _sign_in_problem(sdk, cause)
        with _flow_lock:
            if sign_in is _pending:
                _last_error = " ".join(part for part in (sign_in.error, sign_in.hint) if part)
    finally:
        sign_in.url_ready.set()
        sign_in.finished.set()


def _commit(sign_in: _SignIn, storage: _Storage, endpoints: dict | None) -> str:
    """The sign-in worked: keep it (and the registration it used) in place of the old one. Returns the new
    connection's id. (A sign-in NexLev turned down before goes with the old one.)"""
    tokens = storage.new_tokens
    if tokens is None:
        raise NexLevError("NexLev didn't finish the sign-in.", "Press Connect NexLev again.")
    with _call_lock:  # not while a lookup renews the old sign-in
        with _flow_lock:  # and not after Disconnect, or once a newer sign-in has taken over
            if sign_in.stopped:
                raise _denial(sign_in.denied if sign_in.denied in (_REPLACED, _GAVE_UP) else _STOPPED)
            with _file_lock:
                old = _read()
                if storage.new_client is not None:
                    client = storage.new_client.model_dump(mode="json", exclude_none=True)
                else:
                    client = old.get("client")  # the registration the SDK reused
                data = {
                    "connection": uuid.uuid4().hex,
                    "tokens": tokens.model_dump(mode="json", exclude_none=True),
                    "expires_at": _expiry(tokens.expires_in),
                    "connected_at": time.time(),
                    "client": client,
                    # NexLev's addresses as the SDK found them; older ones only if it found none
                    "endpoints": endpoints or old.get("endpoints"),
                }
                _write({k: v for k, v in data.items() if v is not None})
                _end_rests()  # another account, or a new plan: its allowance is its own
    return data["connection"]


def _endpoints_from(provider) -> dict | None:
    """NexLev's renewal address and resource name, as the SDK found them while signing in (checked by the SDK
    against NexLev's published addresses)."""
    try:
        ctx = provider.context
        if not ctx.oauth_metadata:
            return None
        found = {"token": str(ctx.oauth_metadata.token_endpoint)}
        if ctx.should_include_resource_param(ctx.protocol_version):
            found["resource"] = ctx.get_resource_url()
    except Exception:  # noqa: BLE001 - SDK internals may change: _discover finds them too
        return None
    return found if _safe_address(found["token"]) else None


async def _remember_account(sdk: dict, connection: str) -> None:
    """After signing in: NexLev's account address and which account signed in (shown in Settings, since NexLev's
    limits follow the account). Neither is needed for lookups, so a failure here changes nothing."""
    async with _http_client(sdk, timeout=15.0) as http:
        data = _read()
        endpoints = dict(data.get("endpoints") or {})
        if not endpoints.get("userinfo") or not endpoints.get("token"):
            try:
                found = await _discover(http)
            except Exception:  # noqa: BLE001 - without them the sign-in still works until it expires
                found = {}
            for key, value in found.items():
                endpoints.setdefault(key, value)  # the SDK's findings first
            if endpoints:
                _change(connection, endpoints=endpoints)
        access = (data.get("tokens") or {}).get("access_token")
        if not _safe_address(endpoints.get("userinfo")) or not access:
            return
        try:
            r = await http.get(endpoints["userinfo"],
                               headers={"Authorization": f"Bearer {access}", "Accept": "application/json"})
            info = r.json() if r.status_code == 200 else None
        except Exception:  # noqa: BLE001 - the account's name is a nicety
            return
    if isinstance(info, dict):
        account = {k: info[k].strip()[:200] for k in ("email", "name")
                   if isinstance(info.get(k), str) and info[k].strip()}
        if account:
            _change(connection, account=account)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _resource_metadata_urls() -> list[str]:
    path = urlsplit(SERVER_URL).path.rstrip("/")
    base = _origin(SERVER_URL) + "/.well-known/oauth-protected-resource"
    return [base + path, base] if path else [base]


def _server_metadata_urls(issuer: str) -> list[str]:
    """Where an issuer publishes its addresses (RFC 8414 and OpenID Connect; a path goes after the well-known
    part)."""
    path = urlsplit(issuer).path.rstrip("/")
    origin = _origin(issuer)
    if not path:
        return [origin + "/.well-known/oauth-authorization-server", origin + "/.well-known/openid-configuration"]
    return [origin + "/.well-known/oauth-authorization-server" + path,
            origin + "/.well-known/openid-configuration" + path,
            origin + path + "/.well-known/openid-configuration"]


async def _first_json(http, urls: list[str]) -> dict:
    for url in urls:
        try:
            r = await http.get(url, headers={"Accept": "application/json"})
            data = r.json() if r.status_code == 200 else None
        except Exception:  # noqa: BLE001 - try the next address
            continue
        if isinstance(data, dict):
            return data
    raise NexLevError("Couldn't reach NexLev.", "Check your internet connection, then try again.")


async def _discover(http) -> dict:
    """NexLev's sign-in addresses, from its public discovery documents (the ones the SDK reads too)."""
    prm = await _first_json(http, _resource_metadata_urls())
    servers = prm.get("authorization_servers") if isinstance(prm.get("authorization_servers"), list) else []
    issuer = str(servers[0] if servers else _origin(SERVER_URL)).rstrip("/")
    meta = await _first_json(http, _server_metadata_urls(issuer))
    found = {"token": meta.get("token_endpoint"), "userinfo": meta.get("userinfo_endpoint"),
             "resource": prm.get("resource") or SERVER_URL}
    return {k: v for k, v in found.items() if isinstance(v, str) and (k == "resource" or _safe_address(v))}


async def _renew(sdk: dict, http, connection: str | None, force: bool = False) -> None:
    """NexLev's sign-in lasts a short while and comes with a renewal pass. Renew it before it runs out (or when
    NexLev has just turned it down: force), so the user signs in only once. (The SDK renews only within one
    session; the app asks NexLev in many short ones.)"""
    data = _read()
    if data.get("connection") != connection or not _is_connected(data):
        raise NeedsSignIn("NexLev isn't connected.", CONNECT_AGAIN)
    tokens = data["tokens"]
    expires_at = data.get("expires_at")
    if not force and (not isinstance(expires_at, (int, float)) or time.time() < expires_at - RENEW_EARLY_SECONDS):
        return  # still good (or NexLev didn't say how long it lasts: used until NexLev turns it down)
    refresh = tokens.get("refresh_token")
    client_id = (data.get("client") or {}).get("client_id")
    if not refresh or not client_id:
        _change(connection, tokens=None, expires_at=None)
        _note_ended()
        raise NeedsSignIn("Your NexLev sign-in has run out.", CONNECT_AGAIN)
    endpoints = dict(data.get("endpoints") or {})
    if not _safe_address(endpoints.get("token")):
        endpoints.update(await _discover(http))
        if not _safe_address(endpoints.get("token")):
            raise NexLevError("Couldn't find NexLev's sign-in service.", "Try again later.")
        _change(connection, endpoints=endpoints)
    form = {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id}
    if endpoints.get("resource"):
        form["resource"] = endpoints["resource"]  # RFC 8707, as at sign-in
    try:
        r = await http.post(endpoints["token"], data=form, headers={"Accept": "application/json"})
        if r.status_code == 400 and "invalid_target" in r.text and "resource" in form:
            form.pop("resource")  # a server that doesn't take resource names on renewal
            r = await http.post(endpoints["token"], data=form, headers={"Accept": "application/json"})
    except Exception:  # noqa: BLE001 - its text may name the address; the user needs to know what to do
        raise NexLevError("Couldn't reach NexLev.", "Check your internet connection, then try again.") from None
    if r.status_code in (400, 401):
        _change(connection, tokens=None, expires_at=None)
        _note_ended()
        raise NeedsSignIn("NexLev ended your sign-in.", CONNECT_AGAIN)
    if r.status_code != 200:
        raise NexLevError(f"NexLev's sign-in service isn't working right now (error {r.status_code}).",
                          "Try again in a few minutes.")
    try:
        fresh = r.json()
        fresh = dict(fresh) if isinstance(fresh, dict) else {}
        fresh.setdefault("refresh_token", refresh)  # kept when NexLev doesn't hand out a new one
        fresh.setdefault("token_type", "Bearer")
        token = sdk["OAuthToken"].model_validate(fresh)
    except Exception:  # noqa: BLE001 - the validation error would quote the answer, sign-in and all
        raise NexLevError(UNKNOWN_ANSWER, UNKNOWN_ANSWER_HINT) from None
    if token.scope is None and tokens.get("scope"):
        token.scope = tokens["scope"]
    _change(connection, tokens=token.model_dump(mode="json", exclude_none=True), expires_at=_expiry(token.expires_in))


def _note_ended() -> None:
    """Settings says why NexLev shows as not connected any more."""
    global _last_error
    with _flow_lock:
        _last_error = "NexLev ended your sign-in. Press Connect NexLev to sign in again."


def _rest_every_tool(seconds: float) -> None:
    """NexLev stopped answering: ask it for nothing, whatever the tool, for this long."""
    global _rest_until
    _rest_until = time.time() + seconds


def _end_rests() -> None:
    """Ask NexLev again from now on, for every tool."""
    global _rest_until
    _rest_until = 0.0
    _used_up.clear()


def _resting(tool: str) -> NexLevError | None:
    """Why this tool isn't asked for right now, if it isn't: NexLev didn't answer a moment ago (no tool is asked then),
    or it said that this tool's allowance is used up."""
    now = time.time()
    if now < _rest_until:
        return _no_answer()
    if now < _used_up.get(tool, 0.0):
        return AllowanceUsed(tool)
    return None


def disconnect() -> None:
    """Forget the sign-in, and stop one in progress. (NexLev keeps no connection open; Connect makes a new one.)"""
    global _pending, _last_error
    with _flow_lock:
        _stop(_pending, _STOPPED)
        _pending = None
        _last_error = None
        _end_rests()
        with _file_lock:
            try:
                auth_file().unlink()
            except FileNotFoundError:
                pass


# --------------------------------------------------------------------------- asking NexLev

@dataclass
class Answer:
    text: str
    data: Any
    structured: Any = None  # NexLev's structured part as it came, before data unwrapped it


async def _refuse_redirect(url: str) -> None:
    raise _Refused()


async def _refuse_callback():
    raise _Refused()


def call(tool: str, arguments: dict, timeout: float = CALL_SECONDS,
         stop: Callable[[], bool] | None = None) -> Answer:
    """Run one NexLev tool and return its answer. Raises NeedsSignIn when the user must connect (again), Stopped
    when stop() turned true (the job was cancelled), and NexLevError for everything else, NexLev's own refusals
    included (a used-up allowance, a plan without the tool)."""
    if tool not in ALLOWED_TOOLS:  # never sent: every call costs the user part of their allowance
        raise NexLevError("Social Toolkit doesn't use that NexLev tool.", None)
    if not _is_connected(_read()):
        raise NeedsSignIn("NexLev isn't connected.", CONNECT_AGAIN)
    resting = _resting(tool)
    if resting:  # NexLev said a moment ago that this tool's allowance is used up (or didn't answer at all)
        raise resting
    sdk = _sdk()
    while not _call_lock.acquire(timeout=0.25):  # wait for the lookup before this one, but let Cancel work
        if stop and stop():
            raise Stopped("Stopped.")
    try:
        resting = _resting(tool)
        if resting:  # the lookup this one waited for heard so
            raise resting
        connection = _read().get("connection")
        began = time.monotonic()
        try:
            result = _ask_with_renewal(sdk, tool, arguments, timeout, stop)
        except NeedsSignIn:
            _note_turned_down(connection, True)
            raise
        except NexLevError as failed:
            if type(failed) is NexLevError and time.monotonic() - began >= HTTP_SECONDS:
                # NexLev stopped answering. Whatever the failure came as in the end (the SDK may report a request
                # that waited in vain as a failed one), it says so, as the lookups asked during the rest will.
                _rest_every_tool(NO_ANSWER_REST_SECONDS)
                raise NexLevError(*TOO_LONG) from None
            raise
        text = "\n".join(getattr(part, "text", "") for part in (result.content or []) if getattr(part, "text", None))
        refusal = _refusal(text, tool) if getattr(result, "is_error", False) else None
        if isinstance(refusal, AllowanceUsed):  # said before the next lookup in line may ask
            _used_up[tool] = time.time() + ALLOWANCE_REST_SECONDS
    finally:
        _call_lock.release()
    if refusal is not None:
        _note_turned_down(connection, isinstance(refusal, NeedsSignIn))
        raise refusal
    _note_turned_down(connection, False)
    structured = getattr(result, "structured_content", None)
    return Answer(text=text, data=_data_of(structured, text), structured=structured)


def _note_turned_down(connection: str | None, turned_down: bool) -> None:
    """Remember whether NexLev just turned down this connection's sign-in: Settings offers Connect NexLev again
    while it has, also once the app is opened again (data/nexlev.json keeps it, with the sign-in it is about).
    An answer of any other kind, a refusal included, means NexLev accepted the sign-in: the offer goes, and so does
    what a sign-in that didn't work in the meantime left on the card (the one the app keeps works)."""
    global _last_error
    with _file_lock:
        data = _read()
        if data.get("connection") != connection or not _is_connected(data):
            return  # Disconnect, a newer sign-in, or one NexLev ended: the card says what that needs
        if turned_down:
            if data.get("turned_down") is not True:
                _change(connection, turned_down=True)
            return
        if "turned_down" in data:
            _change(connection, turned_down=None)
    with _flow_lock:
        _last_error = None


def _ask_with_renewal(sdk: dict, tool: str, arguments: dict, timeout: float, stop):
    """The lookup, once more with a renewed sign-in if NexLev turned the stored one down. That is safe: NexLev
    refuses at the door, before it looks anything up or counts it."""
    anyio = sdk["anyio"]
    for attempt in (1, 2):
        data = _read()
        if not _is_connected(data):
            raise NeedsSignIn("NexLev isn't connected.", CONNECT_AGAIN)
        connection = data.get("connection")
        # The SDK wants the address the sign-in used; a lookup never sends the browser there
        uris = (data.get("client") or {}).get("redirect_uris") if isinstance(data.get("client"), dict) else None
        redirect = uris[0] if isinstance(uris, list) and uris and isinstance(uris[0], str) \
            else "http://127.0.0.1" + CALLBACK_PATH
        try:
            return anyio.run(_ask, sdk, connection, redirect, tool, arguments, timeout, stop, attempt == 2)
        except BaseException as exc:  # noqa: BLE001 - every failure becomes a plain message
            cause = _first_cause(exc)
            if not isinstance(cause, Exception):
                raise  # the app is stopping
            if isinstance(cause, _Refused) and attempt == 1:
                continue
            raise _call_problem(sdk, cause) from None
    raise AssertionError("unreachable")


async def _ask(sdk: dict, connection, redirect: str, tool: str, arguments: dict, timeout: float, stop, force: bool):
    anyio = sdk["anyio"]
    with anyio.fail_after(timeout):
        async with _http_client(sdk) as http:
            await _renew(sdk, http, connection, force)
        provider = _provider(sdk, _Storage(sdk, connection=connection), redirect, _refuse_redirect, _refuse_callback)

        async def work(session):
            return await session.call_tool(tool, arguments)

        return await _until_stopped(anyio, lambda: _session(sdk, provider, work), stop)


async def _until_stopped(anyio, work, stop):
    """Run work(), but give up as soon as stop() is true (a cancelled job shouldn't wait for NexLev)."""
    if stop is None:
        return await work()
    if stop():
        raise Stopped("Stopped.")
    box: dict = {}
    async with anyio.create_task_group() as group:
        async def run():
            box["result"] = await work()
            group.cancel_scope.cancel()

        async def watch():
            while not stop():
                await anyio.sleep(0.2)
            group.cancel_scope.cancel()

        group.start_soon(run)
        group.start_soon(watch)
    if "result" not in box:
        raise Stopped("Stopped.")
    return box["result"]


def _call_problem(sdk: dict, cause: BaseException) -> NexLevError:
    """A failed lookup in plain words. The error's own text is never shown: it can name addresses or quote the
    sign-in."""
    if isinstance(cause, NexLevError):
        return cause
    if isinstance(cause, _Refused):
        return NeedsSignIn(NOT_ACCEPTED, SIGN_IN_AGAIN)
    if isinstance(cause, (sdk["OAuthFlowError"], sdk["OAuthTokenError"])):
        return NexLevError("NexLev didn't accept the sign-in just now.",
                           "Try again in a few minutes. If it keeps happening, " + CONNECT_AGAIN[0].lower()
                           + CONNECT_AGAIN[1:])
    # Before the connection errors: a timeout is one of them (TimeoutError is an OSError)
    if isinstance(cause, (TimeoutError, sdk["httpx2"].TimeoutException)):
        return NexLevError(*TOO_LONG)
    if isinstance(cause, (sdk["httpx2"].TransportError, OSError)):
        return NexLevError("Couldn't reach NexLev.", "Check your internet connection, then try again.")
    if isinstance(cause, sdk["httpx2"].HTTPStatusError):
        return NexLevError("NexLev had a problem answering.", "Try again in a few minutes.")
    if isinstance(cause, sdk["MCPError"]):
        return NexLevError("NexLev couldn't do that right now.", "Try again in a few minutes.")
    return NexLevError("Something went wrong while asking NexLev.", "Try again in a minute.")


def _data_of(structured: Any, text: str) -> Any:
    """NexLev's answer as data: its structured part, else its text read as JSON. An answer wrapped as
    {"result": "<JSON text>"} is unwrapped."""
    if isinstance(structured, dict) and set(structured) == {"result"}:
        structured = structured["result"]
        if isinstance(structured, str):
            parsed = _json_or_none(structured)
            return parsed if parsed is not None else structured
    if structured is not None:
        return structured
    return _json_or_none(text)


def _json_or_none(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError, RecursionError):  # RecursionError: nested thousands deep
        return None


_NO_TRANSCRIPT = re.compile(r"no (?:transcript|captions|subtitles)|(?:transcript|captions|subtitles)s? "
                            r"(?:is |are )?(?:not available|unavailable|disabled|not found)", re.I)
_NO_CHANNEL = re.compile(r"channel (?:was |is )?(?:not found|unknown|not available|unavailable)|no (?:such )?channel|"
                         r"unknown channel|channel (?:does not|doesn't) exist|no (?:data|analytics) (?:found |"
                         r"available )?for (?:this|the) channel", re.I)
NO_CHANNEL_NUMBERS = "NexLev has no numbers for this channel."
NO_CHANNEL_NUMBERS_HINT = "NexLev may not know this channel yet."


def _refusal(text: str, tool: str = "get_video_transcript") -> NexLevError:
    """NexLev's own refusal, in plain words."""
    low = text.lower()
    if any(word in low for word in ("rate_limited", "rate limit", "quota", "limit reached", "too many requests",
                                    "usage limit", "limit exceeded")):
        return AllowanceUsed(tool)
    if "access_denied" in low or "upgrade" in low or "your plan" in low:
        return NotInPlan()
    if "unauthorized" in low or "invalid_token" in low:
        return NeedsSignIn(NOT_ACCEPTED, SIGN_IN_AGAIN)
    if tool == "get_video_transcript" and _NO_TRANSCRIPT.search(text):
        return NoCaptions("NexLev has no captions for this video.")
    if tool == "get_channel_analytics" and _NO_CHANNEL.search(text):
        return NexLevError(NO_CHANNEL_NUMBERS, NO_CHANNEL_NUMBERS_HINT)
    # Anything else is NexLev's own trouble, in its own words: a programming error, an error number, a check of
    # what the app sent. Those words go to the log for support; the user (and Claude) get a plain sentence.
    reason = re.sub(r"\s+", " ", text).strip()[:500]
    applog.note("NexLev turned a lookup down: " + (reason or "(it gave no reason)"))
    return NexLevError("NexLev had a problem on its side.", None)


# --------------------------------------------------------------------------- what the app asks for

# YouTube's caption menu names languages in English ("English (auto-generated)", "Portuguese (Brazil)"); the app
# speaks in codes (en, pt), like YouTube's own captions do.
_LANGUAGE_CODES = {
    "afrikaans": "af", "arabic": "ar", "bangla": "bn", "bengali": "bn", "bulgarian": "bg", "catalan": "ca",
    "chinese": "zh", "croatian": "hr", "czech": "cs", "danish": "da", "dutch": "nl", "english": "en",
    "estonian": "et", "filipino": "fil", "finnish": "fi", "french": "fr", "german": "de", "greek": "el",
    "gujarati": "gu", "hebrew": "he", "hindi": "hi", "hungarian": "hu", "indonesian": "id", "italian": "it",
    "japanese": "ja", "kannada": "kn", "korean": "ko", "latvian": "lv", "lithuanian": "lt", "malay": "ms",
    "malayalam": "ml", "marathi": "mr", "norwegian": "no", "persian": "fa", "polish": "pl", "portuguese": "pt",
    "punjabi": "pa", "romanian": "ro", "russian": "ru", "serbian": "sr", "slovak": "sk", "slovenian": "sl",
    "spanish": "es", "swahili": "sw", "swedish": "sv", "tagalog": "tl", "tamil": "ta", "telugu": "te", "thai": "th",
    "turkish": "tr", "ukrainian": "uk", "urdu": "ur", "vietnamese": "vi",
}


def language_code(name: str) -> str | None:
    """"English (auto-generated)" -> "en"; None when the language isn't known."""
    base = re.sub(r"\(.*?\)", "", str(name or "")).strip().lower()
    return _LANGUAGE_CODES.get(base)


def transcript(video_id: str, stop: Callable[[], bool] | None = None) -> dict:
    """A YouTube video's captions from NexLev (one lookup): {"segments": [{"start", "end", "text"}], "language":
    "English", "language_code": "en" or None, "auto": bool}. The segments are as NexLev sent them; tidy them with
    captions.clean_segments. Raises NoCaptions when NexLev has none."""
    answer = call("get_video_transcript", {"videoId": video_id}, stop=stop)
    data = answer.data
    if data is None:
        if _NO_TRANSCRIPT.search(answer.text or ""):
            raise NoCaptions("NexLev has no captions for this video.")
        raise NexLevError(UNKNOWN_ANSWER, UNKNOWN_ANSWER_HINT)
    if data in ([], {}):  # NexLev's way of saying the video has no captions
        raise NoCaptions("NexLev has no captions for this video.")
    item = _first_item(data, video_id)
    raw = item.get("transcript") if isinstance(item, dict) else None
    if not isinstance(raw, list):
        said = json.dumps(item)[:2000] if isinstance(item, (dict, list)) else str(item or "")
        if _NO_TRANSCRIPT.search(said):
            raise NoCaptions("NexLev has no captions for this video.")
        raise NexLevError(UNKNOWN_ANSWER, UNKNOWN_ANSWER_HINT)
    segments = []
    for seg in raw:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or seg.get("snippet") or "").replace("\n", " ").strip()
        if not text:
            continue
        start = _seconds_of(seg, "start")
        if start is None:
            start = segments[-1]["end"] if segments else 0.0
        end = _seconds_of(seg, "end")
        if end is None:
            duration = _seconds(seg.get("duration", seg.get("dur")))
            end = round(start + duration, 3) if duration is not None else start
        segments.append({"start": start, "end": max(end, start), "text": text})
    if not segments:
        raise NoCaptions("NexLev has no captions for this video.")
    selected = item.get("selected") if isinstance(item.get("selected"), dict) else {}
    language = str(selected.get("title") or item.get("language") or "").strip()
    code = item.get("languageCode") or item.get("language_code")
    code = code if isinstance(code, str) and re.fullmatch(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*", code) else None
    plain = re.sub(r"\s*\(.*?\)", "", language).strip()
    return {"segments": segments, "language": plain or language, "language_code": code or language_code(language),
            "auto": "auto-generated" in language.lower()}


def _first_item(data: Any, video_id: str) -> Any:
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("id") == video_id:
                return item
        return data[0] if data else None
    if isinstance(data, dict):
        if isinstance(data.get(video_id), dict):
            return data[video_id]
        for key in ("data", "results", "items"):  # a list wrapped in an object
            if isinstance(data.get(key), list):
                return _first_item(data[key], video_id)
        return data
    return None


def _seconds_of(seg: dict, which: str) -> float | None:
    """A segment's start or end in seconds, from milliseconds, seconds, or a clock time like "1:02"."""
    if seg.get(which + "Ms") is not None:
        return _seconds(seg.get(which + "Ms"), 1000)
    if seg.get(which) is not None:
        return _seconds(seg.get(which))
    clock = seg.get(which + "Time")
    if isinstance(clock, str) and re.fullmatch(r"\d+(?::\d{1,2}){0,2}", clock.strip()):
        total = 0
        for part in clock.strip().split(":"):
            total = total * 60 + int(part)
        return float(total)
    return None


def _seconds(value: Any, scale: float = 1) -> float | None:
    try:
        number = float(value) / scale
    except (TypeError, ValueError):
        return None
    return round(number, 3) if number >= 0 else None


# --------------------------------------------------------------------------- a channel's numbers

def channel_numbers(channel_id: str, stop: Callable[[], bool] | None = None) -> dict:
    """NexLev's estimates for one YouTube channel (one of the user's NexLev channel lookups): {"fields": {...},
    "text": "..."}.

    fields holds what NexLev gave that could be read, under the app's own names and nothing else: monthly_revenue
    and rpm (US dollars), outlier_score, monetized (true or false), avg_monthly_uploads, avg_video_length_seconds,
    country, categories (a list of names) and channel_age_days. text is NexLev's own answer as text, at most
    CHANNEL_TEXT_CHARS long, for the page to show when nothing could be read: NexLev doesn't document its answer, so
    it's read tolerantly (CHANNEL_FIELDS) and may still change.

    Raises like call(), and NexLevError for an id that isn't a channel's (nothing is asked then) or an empty answer."""
    if not isinstance(channel_id, str) or not CHANNEL_ID.fullmatch(channel_id):
        raise NexLevError("NexLev numbers work only for a YouTube channel.", None)
    answer = call("get_channel_analytics", {"channelId": channel_id}, stop=stop)
    fields: dict = {}
    for raw in (answer.structured, answer.text):  # the structured part first, then the text read as JSON
        data = _unwrapped(raw)
        fields = channel_fields(data, channel_id) if data is not None else {}
        if fields:
            break
    text = (answer.text or "").strip()
    if not text and answer.structured not in (None, {}, []):
        text = json.dumps(answer.structured, ensure_ascii=False)
    if not fields and not text:
        raise NexLevError("NexLev sent an empty answer for this channel.", "Try again later.")
    if not fields:  # for support: what the answer looked like (its names, never its values)
        applog.note("NexLev's channel numbers couldn't be read. Its answer: " + _shape_of(answer))
    return {"fields": fields, "text": text[:CHANNEL_TEXT_CHARS]}


def _unwrapped(value: Any) -> dict | list | None:
    """NexLev's answer as an object or a list: text read as JSON, {"result": ...} opened (a few times over)."""
    for _ in range(4):
        if isinstance(value, str):
            value = _json_in(value)
        elif isinstance(value, dict) and set(value) == {"result"}:
            value = value["result"]
        else:
            break
    return value if isinstance(value, (dict, list)) and value else None


def _json_in(text: str) -> Any:
    """Text read as JSON: all of it, else from its first { to its last } (a few words around the data, or the data in
    a code block)."""
    parsed = _json_or_none(text)
    if parsed is None:
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            parsed = _json_or_none(text[start:end + 1])
    return parsed


def _shape_of(answer: Answer) -> str:
    for label, raw in (("structured part", answer.structured), ("text", answer.text)):
        data = _unwrapped(raw)
        if isinstance(data, dict):
            return f"{label} with the names " + ", ".join(sorted(str(k)[:40] for k in data)[:40])
        if isinstance(data, list):
            return f"{label} with a list of {len(data)}"
    return f"text only, {len(answer.text or '')} characters"


# How the numbers are found. Every key is compared in lower case without spaces, dashes or underscores, so
# monthlyRevenue, monthly_revenue and "Monthly revenue" are all monthlyrevenue, and a value inside an object counts
# under the joined keys ({"revenue": {"monthly": 1234}} is revenuemonthly). Before those names only these may come
# (the objects an answer may keep a channel's numbers in), so a video's date, say, is never taken for the channel's:
_CONTAINERS = frozenset((
    "data", "result", "results", "item", "items", "channel", "channels", "channeldata", "channelinfo", "channeldetails",
    "channelstats", "channelstatistics", "channelmetrics", "channelanalytics", "channeloverview", "analytics",
    "overview", "summary", "details", "info", "about", "profile", "snippet", "statistics", "stats", "metrics",
    "keymetrics", "kpis", "performance", "insights", "estimates", "estimated", "monetization", "monetisation",
    "revenue", "earnings"))
# ...and after them one of these ({"rpm": {"value": 4.37}})
_HOLDERS = frozenset(("value", "amount", "usd", "estimate", "estimated", "average", "avg", "mean", "current"))
# Lists that may hold the channel itself (else a list is a value: the categories, or the channel's videos)
_LIST_HOLDERS = frozenset(("", "data", "result", "results", "items", "channels", "channel"))
_MAX_DEPTH = 6
_MAX_VALUES = 5000
WEEKS_A_MONTH = 365.25 / 12 / 7
DATE = "date"  # a name for the channel's start date, not a number of days
_YOUTUBE_BEGAN = dt.datetime(2005, 2, 14, tzinfo=dt.timezone.utc).timestamp()  # no channel is older


def _key(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _values(data: Any, channel_id: str) -> list[tuple[tuple[str, ...], Any]]:
    """Every value in the answer with the keys that lead to it."""
    found: list[tuple[tuple[str, ...], Any]] = []

    def walk(node: Any, path: tuple[str, ...]) -> None:
        if len(found) >= _MAX_VALUES or len(path) > _MAX_DEPTH:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, path + (_key(key),))
        elif isinstance(node, list) and (path[-1] if path else "") in _LIST_HOLDERS:
            entry = _entry_for(node, channel_id)
            if entry is not None:
                walk(entry, path)
        else:
            found.append((path, node))

    walk(data, ())
    return found


def _entry_for(items: list, channel_id: str) -> dict | None:
    """In a list of channels, this channel's entry, else the first."""
    entries = [item for item in items if isinstance(item, dict)]
    for entry in entries:
        if any(_key(k) in ("channelid", "id", "ucid", "youtubechannelid") and v == channel_id for k, v in entry.items()):
            return entry
    return entries[0] if entries else None


def _named(path: tuple[str, ...], name: str, containers: frozenset) -> bool:
    """Whether the keys to a value end in name, with only containers before it and maybe a holder after it."""
    for keys in ((path, path[:-1]) if len(path) > 1 and path[-1] in _HOLDERS else (path,)):
        for i in range(len(keys)):
            if "".join(keys[i:]) == name and all(key in containers for key in keys[:i]):
                return True
    return False


def _pick(values: list, names: dict, read: Callable[[Any, Any], Any], containers: frozenset) -> Any:
    """The first value read() can read among those found under one of names: the likeliest name first (they're in
    that order), then the one least deep in the answer."""
    found = []
    for position, (path, value) in enumerate(values):
        for rank, name in enumerate(names):
            if _named(path, name, containers):
                found.append((rank, len(path), position, name, value))
                break
    for *_, name, value in sorted(found, key=lambda entry: entry[:3]):
        got = read(value, names[name])
        if got is not None:
            return got
    return None


# One number in a text, and the word after it: "1,234", "12.5k", "12 min" (commas only between thousands)
_PART = re.compile(r"\s*(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?![\d,.])\s*([a-z×]*)\s*")


def _amount(value: Any, units: dict, signed: bool = False) -> float | None:
    """A number from NexLev: a number, or text such as "1,234", "12.5", "1.2k" or "12 min 34 s". units: the words
    that may follow the number, and what each multiplies it by ("": none, also for a plain number)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value) * units[""]
        except OverflowError:
            return None
    elif isinstance(value, str) and len(value) <= 60:
        text = value.strip().lower()
        sign = 1.0
        if signed and text[:1] in ("-", "+"):
            sign, text = (-1.0 if text[0] == "-" else 1.0), text[1:]
        parts, at = [], 0
        while at < len(text):
            part = _PART.match(text, at)
            if part is None:
                return None
            parts.append(part.groups())
            at = part.end()
        if not parts or (len(parts) > 1 and not all(unit for _, unit in parts)):  # "12 34" is no number
            return None
        if any(unit not in units for _, unit in parts):
            return None
        number = sign * sum(float(digits.replace(",", "")) * units[unit] for digits, unit in parts)
    else:
        return None
    if not math.isfinite(number) or (number < 0 and not signed):
        return None
    return number


def _tidy(number: float | None, places: int = 2) -> int | float | None:
    if number is None:
        return None
    number = round(number, places)
    return int(number) if number.is_integer() else number


_PER_MONTH = re.compile(r"\s*(?:/|per|a)\s*(?:month|mo)\.?$")


def _money(value: Any, scale: Any) -> int | float | None:
    """US dollars: 1234.5, "$1,234", "US$ 12.5K", "1,234 USD", "$1.2K/mo"."""
    if isinstance(value, str):
        text = _PER_MONTH.sub("", value.strip().lower())
        text = re.sub(r"^(?:us\s*)?\$\s*|^usd\s*|\s*(?:usd|dollars?)$", "", text)
        value = text
    return _tidy(_amount(value, {"": scale, "k": 1e3, "m": 1e6, "b": 1e9, "mn": 1e6, "bn": 1e9}))


def _score(value: Any, scale: Any) -> int | float | None:
    """2.4, "2.4", "2.4x" (it may be below zero: 0 is a typical channel)."""
    return _tidy(_amount(value, {"": scale, "x": 1, "×": 1}, signed=True))


def _count(value: Any, scale: Any) -> int | float | None:
    """8.5, "8.5", "8 videos", "8 a month" (scale: 1 a month, WEEKS_A_MONTH for a weekly count)."""
    if isinstance(value, str):
        value = _PER_MONTH.sub("", value.strip().lower()) if scale == 1 else value
    words = dict.fromkeys(("", "video", "videos", "upload", "uploads"), scale)
    return _tidy(_amount(value, words))


_LENGTH_UNITS = {**dict.fromkeys(("s", "sec", "secs", "second", "seconds"), 1),
                 **dict.fromkeys(("m", "min", "mins", "minute", "minutes"), 60),
                 **dict.fromkeys(("h", "hr", "hrs", "hour", "hours"), 3600)}


def _length(value: Any, scale: Any) -> int | None:
    """Seconds: 754 (or minutes when the name says so), "12:34", "1:02:03", "PT12M34S", "12 min 34 s"."""
    if isinstance(value, str):
        text = value.strip().upper()
        clock = re.fullmatch(r"(\d+):(\d{1,2})(?::(\d{1,2}))?", text)
        if clock:
            parts = [int(part) for part in clock.groups() if part is not None]
            if any(part > 59 for part in parts[1:]):
                return None
            return _tidy(float(parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3
                               else parts[0] * 60 + parts[1]), 0)
        iso = re.fullmatch(r"PT?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", text)
        if iso and any(iso.groups()):
            hours, minutes, seconds = (float(part or 0) for part in iso.groups())
            return _tidy(hours * 3600 + minutes * 60 + seconds, 0)
    return _tidy(_amount(value, {**_LENGTH_UNITS, "": scale}), 0)


def _yes_no(value: Any, scale: Any) -> bool | None:
    """true, 1, "yes", "Monetized", "not monetized"..."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        word = _key(value)
        if word in ("true", "yes", "y", "1", "monetized", "monetised", "enabled", "active", "on", "eligible"):
            return True
        if word in ("false", "no", "n", "0", "notmonetized", "notmonetised", "demonetized", "demonetised",
                    "unmonetized", "unmonetised", "nonmonetized", "disabled", "inactive", "off", "none",
                    "noteligible", "notenabled"):
            return False
    return None


def _place(value: Any, scale: Any) -> str | None:
    """A country's name or code, as NexLev wrote it."""
    if isinstance(value, list):
        value = next((item for item in value if isinstance(item, str) and item.strip()), None)
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or len(text) > 60 or text.isdigit() or _key(text) in ("unknown", "na", "none", "null", ""):
        return None
    return text


def _names(value: Any, scale: Any) -> list[str] | None:
    """Category names: a list of names (or of objects with a name), or names in one text with commas between."""
    if isinstance(value, str):
        items: list = re.split(r"\s*[,;|]\s*", value)
    elif isinstance(value, list):
        items = value
    else:
        return None
    names: list[str] = []
    for item in items:
        if isinstance(item, dict):
            item = next((v for k, v in item.items() if _key(k) in ("name", "title", "label", "category", "value", "text")
                         and isinstance(v, str)), None)
        if not isinstance(item, str):
            continue
        text = " ".join(item.split())[:80]
        if text and not text.isdigit() and text.lower() not in (name.lower() for name in names):
            names.append(text)
        if len(names) == 20:
            break
    return names or None


_AGE_UNITS = {**dict.fromkeys(("d", "day", "days"), 1), **dict.fromkeys(("w", "wk", "wks", "week", "weeks"), 7),
              **dict.fromkeys(("mo", "mos", "month", "months"), 30.44),
              **dict.fromkeys(("y", "yr", "yrs", "year", "years"), 365.25)}


def _age_days(value: Any, scale: Any) -> int | None:
    """Days since the channel started: a number of days (or "3 years"), or for the names marked DATE its start date
    (ISO text, or seconds or milliseconds since 1970)."""
    oldest = (time.time() - _YOUTUBE_BEGAN) / 86400
    if scale == DATE:
        start = _moment(value)
        days = (time.time() - start) / 86400 if start is not None and start >= _YOUTUBE_BEGAN else None
        return int(days) if days is not None and 0 <= days <= oldest + 1 else None
    days = _amount(value, {**_AGE_UNITS, "": scale})
    return _tidy(days, 0) if days is not None and days <= oldest + 1 else None


def _moment(value: Any) -> float | None:
    """A time as seconds since 1970: ISO text ("2021-03-04", "2021-03-04T10:00:00Z"), or seconds or milliseconds."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and re.fullmatch(r"\d{9,13}", value.strip()):
        value = int(value.strip())
    try:
        if isinstance(value, (int, float)):
            stamp = float(value) / (1000 if value > 1e11 else 1)
            return stamp if math.isfinite(stamp) else None
        if not isinstance(value, str) or len(value) > 40:
            return None
        moment = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return (moment if moment.tzinfo else moment.replace(tzinfo=dt.timezone.utc)).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _names_for(*groups: tuple[tuple[str, ...], Any]) -> dict:
    """{name: what a plain number under it is in}, the likeliest names first."""
    return {name: unit for names, unit in groups for name in names}


# The app's name for each number NexLev may give, how it's read, and the names NexLev may give it, likeliest first
CHANNEL_FIELDS: tuple[tuple[str, Callable[[Any, Any], Any], dict], ...] = (
    ("monthly_revenue", _money, _names_for((
        ("monthlyrevenue", "revenuemonthly", "estimatedmonthlyrevenue", "monthlyrevenueestimate",
         "estimatedrevenuemonthly", "avgmonthlyrevenue", "averagemonthlyrevenue", "monthlyearnings", "earningsmonthly",
         "estimatedmonthlyearnings", "monthlyincome", "revenuepermonth", "earningspermonth", "revenuelast30days",
         "last30daysrevenue"), 1))),
    ("rpm", _money, _names_for((
        ("rpm", "estimatedrpm", "rpmestimate", "avgrpm", "averagerpm", "revenuepermille"), 1))),
    ("outlier_score", _score, _names_for((
        ("outlierscore", "channeloutlierscore", "avgoutlierscore", "averageoutlierscore"), 1))),
    ("monetized", _yes_no, _names_for((
        ("ismonetized", "monetized", "ismonetizationenabled", "monetizationenabled", "monetizationstatus",
         "monetization", "ismonetised", "monetised", "monetisationstatus", "monetisation"), 1))),
    ("avg_monthly_uploads", _count, _names_for(
        (("avgmonthlyuploads", "averagemonthlyuploads", "monthlyuploads", "uploadspermonth", "avguploadspermonth",
          "averageuploadspermonth", "videospermonth", "avgvideospermonth", "monthlyvideos"), 1),
        (("uploadsperweek", "avguploadsperweek", "averageuploadsperweek", "weeklyuploads", "videosperweek"),
         WEEKS_A_MONTH))),
    ("avg_video_length_seconds", _length, _names_for(
        (("avgvideolength", "averagevideolength", "avgvideoduration", "averagevideoduration", "avgvideolengthseconds",
          "avgvideolengthsec", "avgvideolengthinseconds", "avgvideodurationseconds", "avgduration", "averageduration",
          "avglength", "averagelength"), 1),
        (("avgvideolengthminutes", "avgvideolengthmins", "avgvideolengthinminutes", "averagevideolengthminutes",
          "avgvideodurationminutes"), 60))),
    ("country", _place, _names_for((
        ("country", "countryname", "channelcountry", "countrycode", "location"), 1))),
    ("categories", _names, _names_for((
        ("categories", "category", "channelcategories", "contentcategories", "categoryname", "maincategory",
         "primarycategory", "niches", "niche"), 1))),
    ("channel_age_days", _age_days, _names_for(
        (("dayssincestart", "channelagedays", "channelageindays", "agedays", "ageindays", "dayssincecreation",
          "dayssincecreated", "dayssincejoined", "dayssincefirstupload", "channelage"), 1),
        (("createdat", "channelcreatedat", "creationdate", "channelcreationdate", "datecreated", "publishedat",
          "startdate", "channelstartdate", "joineddate", "joinedat", "created", "channelcreated", "firstuploaddate"),
         DATE))),
)


def channel_fields(data: Any, channel_id: str = "") -> dict:
    """The numbers in NexLev's answer about a channel, under the app's names (CHANNEL_FIELDS): only those found and
    readable, in that order."""
    values = _values(data, channel_id)
    containers = _CONTAINERS | {_key(channel_id)} if channel_id else _CONTAINERS
    fields = {}
    for name, read, names in CHANNEL_FIELDS:
        value = _pick(values, names, read, containers)
        if value is not None:
            fields[name] = value
    return fields
