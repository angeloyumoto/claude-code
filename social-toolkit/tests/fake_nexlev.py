"""A stand-in for NexLev's sign-in (OAuth 2.1 with self-registration and PKCE) and its MCP server, shaped like the
real one's discovery documents, for testing "Connect NexLev" without a NexLev account and without the internet.

serve(port) runs it in a thread; FAKE holds knobs and counters the tests read and change (reset() between tests).
Its tools raise ToolError, not ValueError, so their messages reach the app as NexLev's would.

Its tools, as the app asks for them:
- get_video_transcript: a video's captions (FAKE.items, FAKE.language).
- get_channel_analytics: a channel's numbers. NexLev doesn't document this answer, so the stand-in can give it in
  each shape the app reads (FAKE.channel_form): "widget", the default, is NexLev's data as structured content with a
  short sentence as its text (like the widget it shows in Claude); "text" answers only words (CHANNEL_PROSE), no
  data; "json" answers the data as JSON text only; "wrapped" answers {"result": "<the data as JSON text>"} as
  structured content and the JSON as text (what an MCP tool that returns text gives). FAKE.channel replaces the data
  (None: CHANNEL_DATA for the channel asked about), FAKE.channel_text the text.
Every tool: FAKE.tool_delay makes it slow; FAKE.tool_error makes every tool refuse with those words, and
FAKE.refuse(tool, why) one tool only ("rate limit": the allowance is used up, "plan": the plan doesn't include it,
"unknown channel", or NexLev's own words), like the real NexLev, which counts each tool's lookups on their own."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlencode

import anyio
import uvicorn
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

DEFAULT_TRANSCRIPT = [
    {"startMs": "0", "endMs": "1401", "startTime": "0:00", "text": "I just bought this private jet,"},
    {"startMs": "1468", "endMs": "5205", "startTime": "0:01",
     "text": "and whichever one of these\n100 pilots wins this video, keeps it!"},
    {"startMs": "5300", "endMs": "6000", "startTime": "0:05", "text": "[Music]"},
]

# A plausible get_channel_analytics answer (channelId: the channel asked about). Besides the channel's numbers it has
# others the app doesn't read, and its videos, whose dates and lengths aren't the channel's.
CHANNEL_DATA: dict[str, Any] = {
    "channelId": "",
    "title": "Deep Sea Stories",
    "handle": "@deepseastories",
    "channel": {"country": "US", "categories": ["Education", "Science & Technology"], "isMonetized": True,
                "daysSinceStart": 1461, "isFaceless": True, "quality": "high"},
    "metrics": {"subscribers": 482000, "totalViews": 61250000, "totalVideos": 412, "rpm": 4.37, "outlierScore": 2.4,
                "avgMonthlyUploads": 8.5, "avgVideoLength": 754, "avgViewsPerVideo": 148665},
    "revenue": {"monthly": 12450.5, "currency": "USD"},
    "growth": {"subscribersLast30Days": 12000, "viewsLast30Days": 2100000},
    "recentVideos": [
        {"videoId": "a1b2c3d4e5f", "title": "What lives at the bottom of the ocean", "views": 120000,
         "duration": 812, "publishedAt": "2026-11-30T15:00:00Z"},
        {"videoId": "f5e4d3c2b1a", "title": "The deepest dive ever made", "views": 98000, "duration": 640,
         "publishedAt": "2026-11-26T15:00:00Z"},
    ],
}
# The answer in words only (FAKE.channel_form "text")
CHANNEL_PROSE = """## Deep Sea Stories (@deepseastories)

Deep Sea Stories is a faceless education channel from the US that earns an estimated $12,450 a month at an RPM of
$4.37 & uploads about 8 videos a month. It outperforms similar channels (outlier score 2.4) and is monetized.
Recent video: "What lives at the bottom of the ocean" <120K views>."""
# NexLev's refusals, worded like its own (they name rate_limited or access_denied)
REFUSALS = {
    "rate limit": "rate_limited: daily limit reached for {tool}. Your plan allows 2 lookups a day.",
    "plan": "access_denied: your plan doesn't include {tool}. Upgrade to use it.",
    "unknown channel": "Channel not found: {tool} has no data for this channel.",
}
CHANNEL_FORMS = ("widget", "text", "json", "wrapped")


class Fake:
    def __init__(self):
        self.base = ""
        self.reset()

    def reset(self):
        self.clients: dict[str, dict] = {}
        self.codes: dict[str, dict] = {}
        self.access: dict[str, dict] = {}
        self.refresh: dict[str, dict] = {}
        self.access_lifetime = 3600
        self.calls: list[tuple[str, dict]] = []
        self.registrations = 0
        self.refreshes = 0
        self.authorizations = 0
        self.userinfo_requests = 0
        self.refuse_refresh = False
        self.deny = False  # the user presses Deny on the sign-in page
        self.tool_error: str | None = None
        self.tool_delay = 0.0
        self.token_delay = 0.0  # seconds the sign-in service takes to answer (a NexLev that hangs)
        self.refuse_access = False  # NexLev turns every sign-in down at its door (a password changed, access removed)
        self.tool_errors: dict[str, str] = {}  # one tool's refusal (refuse()); tool_error refuses every tool
        self.items: Any = None  # get_video_transcript's answer; None: one item with DEFAULT_TRANSCRIPT
        self.language = "English"
        self.channel: Any = None  # get_channel_analytics's data; None: CHANNEL_DATA for the channel asked about
        self.channel_form = "widget"  # how it answers (CHANNEL_FORMS; the module's docstring says what each is)
        self.channel_text: str | None = None  # its text; None: what the form gives

    def refuse(self, tool: str, why: str) -> None:
        """NexLev turns this tool down from now on: why is a key of REFUSALS or NexLev's own words."""
        self.tool_errors[tool] = REFUSALS.get(why, why).format(tool=tool)

    def error_for(self, tool: str) -> str | None:
        return self.tool_errors.get(tool) or self.tool_error

    def expire_access(self):
        """An hour later: every sign-in handed out so far has run out at NexLev."""
        for info in self.access.values():
            info["expires_at"] = time.time() - 1


FAKE = Fake()


class Verifier:
    async def verify_token(self, token: str) -> AccessToken | None:
        if FAKE.refuse_access:
            return None
        info = FAKE.access.get(token)
        if not info or info["expires_at"] < time.time():
            return None
        return AccessToken(token=token, client_id=info["client_id"], scopes=info["scopes"],
                           expires_at=int(info["expires_at"]), resource=info.get("resource"))


def build(port: int) -> Any:
    base = f"http://127.0.0.1:{port}"
    FAKE.base = base
    server = MCPServer(
        "NexLev",
        token_verifier=Verifier(),
        auth=AuthSettings(issuer_url=base, resource_server_url=f"{base}/api/claude-mcp",
                          validate_token_resource=False, required_scopes=[]),
    )

    @server.tool()
    async def get_video_transcript(videoId: str) -> str:
        FAKE.calls.append(("get_video_transcript", {"videoId": videoId}))
        if FAKE.tool_delay:
            await anyio.sleep(FAKE.tool_delay)
        if FAKE.error_for("get_video_transcript"):
            raise ToolError(FAKE.error_for("get_video_transcript"))
        if FAKE.items is not None:
            return json.dumps(FAKE.items)
        return json.dumps([{"id": videoId, "transcript": DEFAULT_TRANSCRIPT,
                            "selected": {"title": FAKE.language, "params": "x"},
                            "languageMenu": [{"title": FAKE.language, "params": "x"}]}])

    @server.tool()
    async def get_channel_analytics(channelId: str) -> CallToolResult:
        FAKE.calls.append(("get_channel_analytics", {"channelId": channelId}))
        if FAKE.tool_delay:
            await anyio.sleep(FAKE.tool_delay)
        if FAKE.error_for("get_channel_analytics"):
            raise ToolError(FAKE.error_for("get_channel_analytics"))
        data = FAKE.channel if FAKE.channel is not None else {**CHANNEL_DATA, "channelId": channelId}
        as_json = json.dumps(data)
        form = FAKE.channel_form
        if form == "text":
            return CallToolResult(content=[TextContent(type="text", text=_text(CHANNEL_PROSE))])
        if form == "json":
            return CallToolResult(content=[TextContent(type="text", text=_text(as_json))])
        if form == "wrapped":
            return CallToolResult(content=[TextContent(type="text", text=_text(as_json))],
                                  structured_content={"result": as_json})
        if form != "widget":
            raise ToolError(f"the stand-in has no channel_form {form!r}")
        title = data.get("title", "this channel") if isinstance(data, dict) else "this channel"
        return CallToolResult(content=[TextContent(type="text", text=_text(f"Channel analytics for {title}."))],
                              structured_content=data)

    def _text(default: str) -> str:
        return FAKE.channel_text if FAKE.channel_text is not None else default

    @server.tool()
    def youtube_video_details(video_id: str) -> dict[str, Any]:
        FAKE.calls.append(("youtube_video_details", {"video_id": video_id}))
        return {"id": video_id, "title": "Complete Guide", "viewCount": "125430"}

    @server.custom_route("/.well-known/oauth-authorization-server", methods=["GET"])
    async def as_metadata(request: Request) -> Response:
        return JSONResponse({
            "issuer": base,
            "authorization_endpoint": f"{base}/api/mcp/oauth/authorize",
            "token_endpoint": f"{base}/api/mcp/oauth/token",
            "registration_endpoint": f"{base}/api/mcp/oauth/register",
            "userinfo_endpoint": f"{base}/api/mcp/oauth/userinfo",
            "scopes_supported": ["openid", "profile", "email"],
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic", "none"],
            "code_challenge_methods_supported": ["S256"],
        })

    @server.custom_route("/api/mcp/oauth/register", methods=["POST"])
    async def register(request: Request) -> Response:
        body = await request.json()
        FAKE.registrations += 1
        client_id = "client_" + secrets.token_hex(6)
        info = {"client_id": client_id, "client_id_issued_at": int(time.time()),
                "redirect_uris": body.get("redirect_uris") or [],
                "grant_types": body.get("grant_types") or ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": body.get("token_endpoint_auth_method") or "none",
                "client_name": body.get("client_name")}
        FAKE.clients[client_id] = info
        return JSONResponse(info, status_code=201)

    @server.custom_route("/api/mcp/oauth/authorize", methods=["GET"])
    async def authorize(request: Request) -> Response:
        """The real one shows NexLev's sign-in page; this one answers at once (Allow, or Deny with FAKE.deny)."""
        q = request.query_params
        client = FAKE.clients.get(q.get("client_id", ""))
        if not client:
            return JSONResponse({"error": "invalid_client"}, status_code=400)
        if q.get("redirect_uri") not in client["redirect_uris"]:
            return JSONResponse({"error": "invalid_request", "error_description": "redirect_uri"}, status_code=400)
        if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
            return JSONResponse({"error": "invalid_request", "error_description": "PKCE"}, status_code=400)
        if FAKE.deny:
            return RedirectResponse(f"{q['redirect_uri']}?{urlencode({'error': 'access_denied', 'state': q.get('state', '')})}",
                                    status_code=302)
        FAKE.authorizations += 1
        code = secrets.token_urlsafe(16)
        FAKE.codes[code] = {"client_id": client["client_id"], "redirect_uri": q["redirect_uri"],
                            "challenge": q["code_challenge"], "scope": q.get("scope") or "",
                            "resource": q.get("resource")}
        return RedirectResponse(f"{q['redirect_uri']}?{urlencode({'code': code, 'state': q.get('state', '')})}",
                                status_code=302)

    def _issue(client_id: str, scope: str, resource: str | None) -> dict:
        access = "at_" + secrets.token_urlsafe(12)
        refresh = "rt_" + secrets.token_urlsafe(12)
        FAKE.access[access] = {"client_id": client_id, "scopes": scope.split() if scope else [],
                               "expires_at": time.time() + FAKE.access_lifetime, "resource": resource}
        FAKE.refresh[refresh] = {"client_id": client_id, "scope": scope, "resource": resource}
        return {"access_token": access, "token_type": "Bearer", "expires_in": FAKE.access_lifetime,
                "refresh_token": refresh, "scope": scope}

    @server.custom_route("/api/mcp/oauth/token", methods=["POST"])
    async def token(request: Request) -> Response:
        if FAKE.token_delay:
            await anyio.sleep(FAKE.token_delay)
        form = await request.form()
        grant = form.get("grant_type")
        if grant == "authorization_code":
            entry = FAKE.codes.pop(str(form.get("code")), None)
            if not entry or entry["client_id"] != form.get("client_id") or \
                    entry["redirect_uri"] != form.get("redirect_uri"):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            verifier = str(form.get("code_verifier") or "")
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if challenge != entry["challenge"]:
                return JSONResponse({"error": "invalid_grant", "error_description": "PKCE"}, status_code=400)
            return JSONResponse(_issue(entry["client_id"], entry["scope"], entry["resource"]))
        if grant == "refresh_token":
            entry = FAKE.refresh.pop(str(form.get("refresh_token")), None)
            if FAKE.refuse_refresh or not entry or entry["client_id"] != form.get("client_id"):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            FAKE.refreshes += 1
            return JSONResponse(_issue(entry["client_id"], entry["scope"], entry["resource"]))
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    @server.custom_route("/api/mcp/oauth/userinfo", methods=["GET"])
    async def userinfo(request: Request) -> Response:
        FAKE.userinfo_requests += 1
        auth = request.headers.get("authorization", "")
        info = FAKE.access.get(auth.removeprefix("Bearer ").strip())
        if not info:
            return JSONResponse({"error": "invalid_token"}, status_code=401)
        return JSONResponse({"sub": "user_1", "email": "creator@example.com", "name": "Test Creator"})

    return server.streamable_http_app(streamable_http_path="/api/claude-mcp", host="127.0.0.1")


def serve(port: int) -> tuple[threading.Thread, uvicorn.Server]:
    app = build(port)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    return thread, server
