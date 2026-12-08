"""AI vision providers against fake API servers on this computer: what each request looks like, how answers,
refusals and errors are read, and when requests are retried. Nothing here goes to the internet."""

from __future__ import annotations

import base64
import http.server
import json
import socket
import threading

import pytest

from toolkit import settings, vision
from toolkit.errors import ToolkitError
from toolkit.jobs import JobCancelled

REAL_SLEEP = vision._sleep
JPEG_1 = b"\xff\xd8\xff\xe0 first fake frame"
JPEG_2 = b"\xff\xd8\xff\xe0 second fake frame"
SYSTEM = "You describe frames."
SCHEMA = {
    "type": "object",
    "properties": {"moments": {"type": "array", "items": {"type": "object"}}, "summary": {"type": "string"}},
    "required": ["moments", "summary"],
    "additionalProperties": False,
}
PARTS = [("text", "Intro text"), ("text", "Frame 1 at 00:00 (0.0 s)"), ("image", JPEG_1),
         ("text", "Frame 2 at 00:02 (2.0 s)"), ("image", JPEG_2)]
ANSWER = {"moments": [{"first_frame": 1, "shot": "wide shot"}], "summary": "A test."}


def b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode("ascii")


class FakeAPI:
    """A tiny HTTP server that records every request and plays back queued responses in order."""

    def __init__(self):
        self.requests: list[dict] = []
        self.responses: list[tuple[int, dict, bytes]] = []
        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = raw
                api.requests.append({"method": self.command, "path": self.path, "body": body,
                                     "headers": {k.lower(): v for k, v in self.headers.items()}})
                if api.responses:
                    status, headers, payload = api.responses.pop(0)
                else:  # 501 is not retried by our code, and the header stops the Anthropic SDK from retrying
                    status, headers, payload = 501, {"x-should-retry": "false"}, b'{"error": "nothing queued"}'
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = _serve

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def reply(self, status: int = 200, body=None, headers: dict | None = None,
              content_type: str = "application/json") -> None:
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.responses.append((status, {"Content-Type": content_type, **(headers or {})}, payload))

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def dead_port_url() -> str:
    """An address on this computer where nothing listens."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}"


@pytest.fixture
def api(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):  # talk to 127.0.0.1 directly
        monkeypatch.delenv(name, raising=False)
    server = FakeAPI()
    yield server
    server.close()


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """Retry waits are recorded instead of slept."""
    recorded: list[float] = []
    monkeypatch.setattr(vision, "_sleep", lambda seconds, job=None: recorded.append(seconds))
    return recorded


# --------------------------------------------------------------------------- reading the model's JSON

def test_parse_json_plain_fenced_and_surrounded():
    assert vision.parse_json('{"a": 1}') == {"a": 1}
    assert vision.parse_json('  ```json\n{"a": [1, 2]}\n```  ') == {"a": [1, 2]}
    assert vision.parse_json('```\n{"a": 2}\n```') == {"a": 2}
    assert vision.parse_json('Here you go: {"a": {"b": 3}} Hope this helps!') == {"a": {"b": 3}}


@pytest.mark.parametrize("text", ["", "   ", "no json here", '{"a": 1', '{"a": }', "[1, 2, 3]", '"text"',
                                  "```json\n[{\"a\": 1}]\n```"])
def test_parse_json_rejects_garbage_and_non_objects(text):
    with pytest.raises(vision.BadOutput):
        vision.parse_json(text)


# --------------------------------------------------------------------------- choosing a provider

def test_get_provider_follows_settings():
    assert isinstance(vision.get_provider(), vision.ClaudeProvider)  # the default
    assert vision.get_provider("none") is None
    settings.save({"describe_provider": "none"})
    assert vision.get_provider() is None
    settings.save({"describe_provider": "ollama", "ollama_url": "http://localhost:1234/", "ollama_model": "llava:7b"})
    p = vision.get_provider()
    assert isinstance(p, vision.OllamaProvider) and p.base == "http://localhost:1234" and p.model == "llava:7b"
    assert p.label == "Ollama (llava:7b)" and p.batch_frames == vision.BATCH_FRAMES["ollama"]
    with pytest.raises(ToolkitError, match="Unknown AI provider"):
        vision.get_provider("skynet")


def test_missing_keys_are_reported_when_the_provider_is_made():
    with pytest.raises(ToolkitError, match="No Gemini API key") as err:
        vision.get_provider("gemini")
    assert "aistudio.google.com" in err.value.hint
    with pytest.raises(ToolkitError, match="No OpenAI API key"):
        vision.get_provider("openai")
    with pytest.raises(ToolkitError, match="No Gemini API key"):
        vision.GeminiProvider("gemini-3.8-flash", "")
    with pytest.raises(ToolkitError, match="No OpenAI API key"):
        vision.OpenAIProvider("gpt-5.4-mini", "")
    settings.save({"gemini_api_key": "AIzaTest123", "gemini_model": "gemini-3.8-pro",
                   "openai_api_key": "sk-test-123", "openai_vision_model": "gpt-5.4"})
    g, o = vision.get_provider("gemini"), vision.get_provider("openai")
    assert (g.model, g.api_key, g.label) == ("gemini-3.8-pro", "AIzaTest123", "Gemini (gemini-3.8-pro)")
    assert (o.model, o.api_key, o.label) == ("gpt-5.4", "sk-test-123", "OpenAI (gpt-5.4)")


def test_claude_model_choice():
    assert vision.get_provider("claude").model == "claude-opus-5-5"
    settings.save({"claude_model": "claude-haiku-5-5", "anthropic_api_key": "sk-ant-test-1234"})
    p = vision.get_provider("claude")
    assert (p.model, p.api_key, p.label) == ("claude-haiku-5-5", "sk-ant-test-1234", "Claude Haiku 5.5")
    assert vision.ClaudeProvider("gpt-4o", "k").model == "claude-opus-5-5"  # unknown models fall back to Opus


# --------------------------------------------------------------------------- Claude (official SDK, streamed)

def sse(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def claude_stream(blocks: list[dict], stop_reason: str = "end_turn", stop_details: dict | None = None,
                  model: str = "claude-opus-5-5", usage: dict | None = None, output_tokens: int = 50) -> bytes:
    """A streamed Messages API answer (server-sent events) with the given content blocks."""
    usage = usage or {"input_tokens": 1000, "cache_creation_input_tokens": 200, "cache_read_input_tokens": 300}
    events = [{"type": "message_start", "message": {
        "id": "msg_test", "type": "message", "role": "assistant", "model": model, "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {**usage, "output_tokens": 1}}}]
    for i, block in enumerate(blocks):
        if block["type"] == "text":
            events.append({"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
            text = block["text"]
            for piece in (text[: len(text) // 2], text[len(text) // 2:]):
                events.append({"type": "content_block_delta", "index": i,
                               "delta": {"type": "text_delta", "text": piece}})
        elif block["type"] == "thinking":
            events.append({"type": "content_block_start", "index": i,
                           "content_block": {"type": "thinking", "thinking": "", "signature": ""}})
            events.append({"type": "content_block_delta", "index": i,
                           "delta": {"type": "thinking_delta", "thinking": block["thinking"]}})
            events.append({"type": "content_block_delta", "index": i,
                           "delta": {"type": "signature_delta", "signature": "c2lnbmF0dXJl"}})
        else:  # blocks such as "fallback" arrive whole in content_block_start and have no deltas
            events.append({"type": "content_block_start", "index": i, "content_block": block})
        events.append({"type": "content_block_stop", "index": i})
    delta = {"stop_reason": stop_reason, "stop_sequence": None}
    if stop_details is not None:
        delta["stop_details"] = stop_details
    events.append({"type": "message_delta", "delta": delta, "usage": {"output_tokens": output_tokens}})
    events.append({"type": "message_stop"})
    return sse(events)


def fallback_block(from_model: str, to_model: str) -> dict:
    return {"type": "fallback", "from": {"model": from_model}, "to": {"model": to_model},
            "trigger": {"type": "refusal", "category": "cyber"}}


def claude_error(status: int, kind: str, message: str) -> bytes:
    return json.dumps({"type": "error", "error": {"type": kind, "message": message}}).encode()


@pytest.fixture
def claude_api(api, monkeypatch, tmp_path):
    """The SDK talks to the fake server, and can't find a sign-in profile saved on this computer."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(home))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", api.url)
    return api


def claude_reply(api, body: bytes, status: int = 200, headers: dict | None = None):
    api.reply(status, body, headers=headers,
              content_type="text/event-stream" if status == 200 else "application/json")


def test_claude_request_shape_and_answer(claude_api):
    claude_reply(claude_api, claude_stream([{"type": "text", "text": json.dumps(ANSWER)}]))
    p = vision.ClaudeProvider("claude-opus-5-5", "sk-ant-test-key-1234")
    answer, used = p.generate(SYSTEM, PARTS, SCHEMA, 1234)
    assert answer == ANSWER
    cost = used.pop("cost_usd")
    assert used == {"input_tokens": 1500, "output_tokens": 50, "cache_write_tokens": 200,
                    "cache_read_tokens": 300, "model": "claude-opus-5-5"}
    # 1000 fresh input at $4, 200 cache writes at 1.25x, 300 cache reads at $0.20, 50 output at $20 (per million)
    assert cost == pytest.approx((1000 * 4 + 200 * 5 + 300 * 0.20 + 50 * 20) / 1e6)

    [req] = claude_api.requests
    # anthropic 2.x sends the beta endpoint as plain /v1/messages (older SDKs added ?beta=true)
    assert req["method"] == "POST" and req["path"].split("?")[0] == "/v1/messages"
    h = req["headers"]
    assert "server-side-fallback-2026-07-01" in h["anthropic-beta"].split(",")
    assert h.get("x-api-key") == "sk-ant-test-key-1234" or h.get("authorization") == "Bearer sk-ant-test-key-1234"
    assert h["anthropic-version"]
    body = req["body"]
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 1234 and body["stream"] is True
    assert body["fallbacks"] == "default"
    assert body["output_config"] == {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert body["system"] == [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    assert "thinking" not in body and "temperature" not in body
    assert body["messages"] == [{"role": "user", "content": [
        {"type": "text", "text": "Intro text"},
        {"type": "text", "text": "Frame 1 at 00:00 (0.0 s)"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64(JPEG_1)}},
        {"type": "text", "text": "Frame 2 at 00:02 (2.0 s)"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64(JPEG_2)}},
    ]}]


def test_claude_model_from_settings_is_sent(claude_api):
    settings.save({"claude_model": "claude-sonnet-5-5", "anthropic_api_key": "sk-ant-test-key-1234"})
    claude_reply(claude_api, claude_stream([{"type": "text", "text": '```json\n{"ok": true}\n```'}],
                                           model="claude-sonnet-5-5"))
    answer, used = vision.get_provider("claude").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert answer == {"ok": True} and used["model"] == "claude-sonnet-5-5"
    assert claude_api.requests[0]["body"]["model"] == "claude-sonnet-5-5"


@pytest.mark.parametrize("details, reason", [
    ({"type": "refusal", "category": "cyber", "explanation": "Not allowed."}, "cyber"),
    ({"type": "refusal", "category": None, "explanation": None}, "safety"),
    (None, "safety"),
])
def test_claude_refusal_is_declined(claude_api, details, reason):
    claude_reply(claude_api, claude_stream([{"type": "text", "text": "I can't"}], stop_reason="refusal",
                                           stop_details=details))
    with pytest.raises(vision.Declined) as err:
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert str(err.value) == reason


def test_claude_cut_off_answer_is_bad_output(claude_api):
    claude_reply(claude_api, claude_stream([{"type": "text", "text": '{"moments": [{"first_fr'}],
                                           stop_reason="max_tokens"))
    with pytest.raises(vision.BadOutput):
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)


def test_claude_garbled_answer_is_bad_output(claude_api):
    claude_reply(claude_api, claude_stream([{"type": "text", "text": "Sorry, here is a description: none"}]))
    with pytest.raises(vision.BadOutput):
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)


def test_claude_only_text_after_the_last_fallback_counts(claude_api):
    """A thinking block, then the declining model's partial text, then fallback hops: the answer is the text
    written by the model that finished."""
    claude_reply(claude_api, claude_stream([
        {"type": "thinking", "thinking": ""},
        {"type": "text", "text": '{"moments": [{"first_frame": 1, "shot": "half-written by the first model'},
        fallback_block("claude-opus-5-5", "claude-opus-5"),
        {"type": "text", "text": "not JSON either"},
        fallback_block("claude-opus-5", "claude-opus-4-8"),
        {"type": "thinking", "thinking": ""},
        {"type": "text", "text": '{"moments": [], '},
        {"type": "text", "text": '"summary": "from the fallback model"}'},
    ]))
    answer, used = vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert answer == {"moments": [], "summary": "from the fallback model"}
    assert used["model"] == "claude-opus-4-8"  # the SDK names the model that served the answer


def test_claude_thinking_block_before_text(claude_api):
    claude_reply(claude_api, claude_stream([{"type": "thinking", "thinking": "Looking at frames"},
                                            {"type": "text", "text": json.dumps(ANSWER)}]))
    answer, _ = vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert answer == ANSWER


@pytest.mark.parametrize("status, kind, message, expected", [
    (401, "authentication_error", "invalid x-api-key", "Claude rejected the API key"),
    (403, "permission_error", "Your key can't use this model", "isn't allowed to use Claude Opus 5.5"),
    (404, "not_found_error", "model: claude-opus-5-5", "doesn't offer the model 'claude-opus-5-5'"),
    (400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API.", "out of credit"),
    (400, "invalid_request_error", "messages: image too large", "couldn't take this request: "),
    (429, "rate_limit_error", "Number of requests has exceeded your rate limit", "rate limit"),
    (500, "api_error", "Internal server error", "busy or having trouble"),
    (529, "overloaded_error", "Overloaded", "busy or having trouble"),
    (418, "teapot_error", "I'm a teapot", "returned an error (418)"),
])
def test_claude_http_errors(claude_api, status, kind, message, expected):
    # x-should-retry: false keeps the SDK from retrying 429/5xx (it would wait between tries)
    claude_reply(claude_api, claude_error(status, kind, message), status=status,
                 headers={"x-should-retry": "false"})
    with pytest.raises(ToolkitError) as err:
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert expected in str(err.value)
    assert len(claude_api.requests) == 1
    if status == 401:
        assert "key" in err.value.hint.lower() and "Settings" in err.value.hint
    if status == 404:
        assert "model" in err.value.hint


def test_claude_401_is_not_retried(claude_api):
    claude_reply(claude_api, claude_error(401, "authentication_error", "invalid x-api-key"), status=401)
    with pytest.raises(ToolkitError, match="rejected the API key"):
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-wrong").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert len(claude_api.requests) == 1


def test_claude_overloaded_in_the_middle_of_a_stream(claude_api):
    events = sse([
        {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
                                              "model": "claude-opus-5-5", "content": [], "stop_reason": None,
                                              "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 1}}},
        {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
    ])
    claude_reply(claude_api, events)
    with pytest.raises(ToolkitError) as err:
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert "busy" in str(err.value)


def test_claude_overload_mid_answer_is_tried_again(claude_api, waits):
    overloaded = sse([
        {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
                                              "model": "claude-opus-5-5", "content": [], "stop_reason": None,
                                              "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 1}}},
        {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
    ])
    claude_reply(claude_api, overloaded)
    claude_reply(claude_api, claude_stream([{"type": "text", "text": json.dumps(ANSWER)}]))
    answer, _ = vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert answer == ANSWER and len(claude_api.requests) == 2 and waits == [15]


def test_haiku_requests_have_no_server_side_fallback(claude_api):
    """Anthropic has no fallback model for Claude Haiku 5.5, so the option isn't sent."""
    claude_reply(claude_api, claude_stream([{"type": "text", "text": json.dumps(ANSWER)}], model="claude-haiku-5-5"))
    vision.ClaudeProvider("claude-haiku-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    [req] = claude_api.requests
    assert "fallbacks" not in req["body"]
    assert "server-side-fallback" not in req["headers"].get("anthropic-beta", "")


@pytest.mark.parametrize("status, body, expected", [
    (402, {"type": "error", "error": {"type": "billing_error", "message": "Payment required"}}, "out of credit"),
    (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "Spend limit reached",
                                      "details": {"error_code": "enforced_spend_limit_reached"}}},
     "monthly spend limit"),
    (413, {"type": "error", "error": {"type": "request_too_large", "message": "Request too large"}},
     "too much to send"),
])
def test_claude_account_errors(claude_api, status, body, expected):
    claude_reply(claude_api, json.dumps(body).encode(), status=status, headers={"x-should-retry": "false"})
    with pytest.raises(ToolkitError, match=expected):
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)


def test_claude_refusal_carries_what_it_used(claude_api):
    claude_reply(claude_api, claude_stream([], stop_reason="refusal", stop_details={"type": "refusal", "category": "cyber"}))
    with pytest.raises(vision.Declined) as err:
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)
    assert err.value.usage["input_tokens"] == 1500 and err.value.usage["cost_usd"] > 0


def test_claude_cost_uses_the_model_that_answered():
    used = {"input_tokens": 1_000_000, "output_tokens": 0}
    assert vision.claude_request_cost("claude-opus-5-5", "claude-sonnet-5-5", used) == pytest.approx(4.0)
    assert vision.claude_request_cost("claude-unknown-9", "claude-sonnet-5-5", used) == pytest.approx(2.0)


def test_claude_cost_haiku_long_prompt():
    """Claude Haiku 5.5 costs $0.50 / $2.50 per million when one request's prompt is over 100K tokens."""
    short = {"input_tokens": 100_000, "output_tokens": 1_000}
    long = {"input_tokens": 100_001, "output_tokens": 1_000}
    assert vision.claude_request_cost("claude-haiku-5-5", "claude-haiku-5-5", short) == pytest.approx(0.0105)
    assert vision.claude_request_cost("claude-haiku-5-5", "claude-haiku-5-5", long) == pytest.approx(
        (100_001 * 0.50 + 1_000 * 2.50) / 1e6)


def test_claude_unreachable(claude_api, monkeypatch):
    import anthropic

    class NoRetries(anthropic.Anthropic):  # the SDK would otherwise back off between three retries
        def __init__(self, **kwargs):
            super().__init__(**{**kwargs, "max_retries": 0})

    monkeypatch.setattr(anthropic, "Anthropic", NoRetries)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", dead_port_url())
    with pytest.raises(ToolkitError, match="Couldn't reach Claude"):
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100)


def test_claude_without_any_key(claude_api):
    """No key in Settings, no ANTHROPIC_API_KEY / AUTH_TOKEN / PROFILE, no sign-in saved: a clear message."""
    p = vision.get_provider("claude")
    assert p.api_key == ""
    with pytest.raises(ToolkitError, match="No Claude API key") as err:
        p.generate(SYSTEM, PARTS, SCHEMA, 100)
    assert "Settings" in err.value.hint and "key" in err.value.hint.lower()
    assert claude_api.requests == []


def test_claude_key_from_environment_is_used_when_none_is_saved(claude_api, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    claude_reply(claude_api, claude_stream([{"type": "text", "text": json.dumps(ANSWER)}]))
    answer, _ = vision.get_provider("claude").generate(SYSTEM, PARTS, SCHEMA, 100)
    h = claude_api.requests[0]["headers"]
    assert answer == ANSWER and claude_api.requests[0]["body"]["model"] == "claude-opus-5-5"  # the default model
    assert h.get("x-api-key") == "sk-ant-from-env" or h.get("authorization") == "Bearer sk-ant-from-env"


def test_claude_cancel_while_streaming(claude_api, fake_job):
    claude_reply(claude_api, claude_stream([{"type": "text", "text": json.dumps(ANSWER)}]))
    job = fake_job()
    job.cancel()
    with pytest.raises(JobCancelled):
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-k").generate(SYSTEM, PARTS, SCHEMA, 100, job)


def test_claude_cost_opus():
    p = vision.ClaudeProvider("claude-opus-5-5", "k")
    # 1M fresh input at $4, 200k cache writes at 1.25 x $4, 100k output at $20
    usage = {"input_tokens": 1_200_000, "cache_write_tokens": 200_000, "cache_read_tokens": 0,
             "output_tokens": 100_000}
    assert p.cost(usage) == pytest.approx(4.0 + 1.0 + 2.0)
    assert p.cost({"input_tokens": 0, "output_tokens": 0}) == 0
    assert vision.Provider("x").cost(usage) is None


def test_claude_cost_haiku_cache_reads():
    p = vision.ClaudeProvider("claude-haiku-5-5", "k")
    usage = {"input_tokens": 2_000_000, "cache_write_tokens": 0, "cache_read_tokens": 1_000_000,
             "output_tokens": 1_000_000}
    assert p.cost(usage) == pytest.approx(1.0 * 0.10 + 1.0 * 0.10 * 0.1 + 0.50)


@pytest.mark.parametrize("model, per_million", [("claude-opus-5-5", 0.20), ("claude-sonnet-5-5", 0.10)])
def test_claude_cost_cache_reads_on_5_5_models(model, per_million):
    p = vision.ClaudeProvider(model, "k")
    usage = {"input_tokens": 1_000_000, "cache_write_tokens": 0, "cache_read_tokens": 1_000_000,
             "output_tokens": 0}
    assert p.cost(usage) == pytest.approx(per_million)


# --------------------------------------------------------------------------- Gemini

@pytest.fixture
def gemini(api, monkeypatch):
    monkeypatch.setattr(vision.GeminiProvider, "base", api.url + "/v1beta")
    return vision.GeminiProvider("gemini-3.8-flash", "AIzaTestKey")


def gemini_answer(parts, finish="STOP", **extra):
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30, "thoughtsTokenCount": 20},
            "modelVersion": "gemini-3.8-flash-001", **extra}


def test_gemini_request_shape_and_answer(api, gemini):
    api.reply(body=gemini_answer([{"text": "Let me think about the frames...", "thought": True},
                                  {"text": "```json\n" + json.dumps(ANSWER) + "\n```"}]))
    answer, used = gemini.generate(SYSTEM, PARTS, SCHEMA, 1234)
    assert answer == ANSWER
    assert used == {"input_tokens": 120, "output_tokens": 50, "model": "gemini-3.8-flash-001"}
    [req] = api.requests
    assert req["path"] == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert req["headers"]["x-goog-api-key"] == "AIzaTestKey" and "key=" not in req["path"]
    body = req["body"]
    assert body["systemInstruction"] == {"parts": [{"text": SYSTEM}]}
    # the answer is held to the schema by Gemini itself, so it isn't repeated as an instruction
    assert body["generationConfig"] == {"responseMimeType": "application/json", "maxOutputTokens": 1234,
                                        "responseJsonSchema": SCHEMA}
    [content] = body["contents"]
    assert content["role"] == "user"
    parts = content["parts"]
    assert parts == [{"text": "Intro text"}, {"text": "Frame 1 at 00:00 (0.0 s)"},
                     {"inlineData": {"mimeType": "image/jpeg", "data": b64(JPEG_1)}},
                     {"text": "Frame 2 at 00:02 (2.0 s)"},
                     {"inlineData": {"mimeType": "image/jpeg", "data": b64(JPEG_2)}}]


def test_gemini_model_without_schema_support_gets_it_as_instructions(api, gemini):
    api.reply(400, {"error": {"code": 400, "message": "Invalid JSON payload received. Unknown name "
                              "\"responseJsonSchema\" at 'generation_config': Cannot find field.",
                              "status": "INVALID_ARGUMENT"}})
    api.reply(body=gemini_answer([{"text": json.dumps(ANSWER)}]))
    api.reply(body=gemini_answer([{"text": json.dumps(ANSWER)}]))
    assert gemini.generate(SYSTEM, PARTS, SCHEMA, 99)[0] == ANSWER
    assert gemini.generate(SYSTEM, PARTS, SCHEMA, 99)[0] == ANSWER  # remembered: no second refusal
    strict, loose, again = (r["body"] for r in api.requests)
    assert "responseJsonSchema" in strict["generationConfig"]
    for body in (loose, again):
        assert body["generationConfig"] == {"responseMimeType": "application/json", "maxOutputTokens": 99}
        assert json.dumps(SCHEMA, separators=(",", ":")) in body["contents"][0]["parts"][-1]["text"]


def test_gemini_other_bad_requests_are_not_retried(api, gemini):
    api.reply(400, {"error": {"code": 400, "message": "Request contains an invalid argument.",
                              "status": "INVALID_ARGUMENT"}})
    with pytest.raises(ToolkitError):
        gemini.generate(SYSTEM, PARTS, SCHEMA, 99)
    assert len(api.requests) == 1


def test_gemini_takes_sound_clips(api, gemini):
    api.reply(body=gemini_answer([{"text": json.dumps(ANSWER)}]))
    gemini.generate(SYSTEM, [("text", "Listen"), ("audio", b"ID3fake")], SCHEMA, 99)
    parts = api.requests[0]["body"]["contents"][0]["parts"]
    assert parts[1] == {"inlineData": {"mimeType": "audio/mp3", "data": b64(b"ID3fake")}}
    assert vision.GeminiProvider.hears_audio and not vision.ClaudeProvider.hears_audio


def test_gemini_thought_parts_are_skipped(api, gemini):
    api.reply(body=gemini_answer([{"text": '{"thinking": "not the answer"}', "thought": True},
                                  {"text": '{"moments": [],'}, {"text": ' "summary": "two parts"}'}]))
    assert gemini.generate(SYSTEM, PARTS, SCHEMA, 100)[0] == {"moments": [], "summary": "two parts"}


@pytest.mark.parametrize("reason", ["SAFETY", "PROHIBITED_CONTENT", "IMAGE_SAFETY", "RECITATION"])
def test_gemini_safety_stops_are_declined(api, gemini, reason):
    api.reply(body=gemini_answer([], finish=reason))
    with pytest.raises(vision.Declined, match=reason):
        gemini.generate(SYSTEM, PARTS, SCHEMA, 100)


def test_gemini_blocked_prompt_is_declined(api, gemini):
    api.reply(body={"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}, "usageMetadata": {}})
    with pytest.raises(vision.Declined, match="PROHIBITED_CONTENT"):
        gemini.generate(SYSTEM, PARTS, SCHEMA, 100)


def test_gemini_cut_off_or_empty_is_bad_output(api, gemini):
    api.reply(body=gemini_answer([{"text": '{"moments": ['}], finish="MAX_TOKENS"))
    api.reply(body={"candidates": [], "usageMetadata": {}})
    api.reply(body=gemini_answer([{"text": "I see a red screen."}]))
    for _ in range(3):
        with pytest.raises(vision.BadOutput):
            gemini.generate(SYSTEM, PARTS, SCHEMA, 100)


def test_gemini_bad_key_and_unknown_model(api, gemini):
    api.reply(400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.",
                              "status": "INVALID_ARGUMENT"}})
    with pytest.raises(ToolkitError, match="Gemini rejected the API key") as err:
        gemini.generate(SYSTEM, PARTS, SCHEMA, 100)
    assert "Gemini key" in err.value.hint
    api.reply(404, {"error": {"code": 404, "message": "models/gemini-3.8-flash is not found for API version "
                              "v1beta", "status": "NOT_FOUND"}})
    with pytest.raises(ToolkitError, match="doesn't know the model 'gemini-3.8-flash'"):
        gemini.generate(SYSTEM, PARTS, SCHEMA, 100)


def test_gemini_retry_delay_in_the_body(api, gemini, waits):
    api.reply(429, {"error": {"code": 429, "message": "Too many requests, slow down.",
                              "status": "RESOURCE_EXHAUSTED",
                              "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo",
                                           "retryDelay": "7s"}]}})
    api.reply(body=gemini_answer([{"text": json.dumps(ANSWER)}]))
    assert gemini.generate(SYSTEM, PARTS, SCHEMA, 100)[0] == ANSWER
    assert waits == [7.0] and len(api.requests) == 2


def test_gemini_per_minute_rate_limit_is_retried(api, gemini, waits):
    api.reply(429, {"error": {
        "code": 429,
        "message": "You exceeded your current quota, please check your plan and billing details. For more "
                   "information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits.\n"
                   "* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_"
                   "requests, limit: 10, model: gemini-3.8-flash\nPlease retry in 12.5s.",
        "status": "RESOURCE_EXHAUSTED",
        "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
                        {"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                         "quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]},
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "12s"}]}})
    api.reply(body=gemini_answer([{"text": json.dumps(ANSWER)}]))
    assert gemini.generate(SYSTEM, PARTS, SCHEMA, 100)[0] == ANSWER
    assert waits == [12.0]


def test_gemini_daily_limit_is_not_retried(api, gemini, waits):
    api.reply(429, {"error": {
        "code": 429,
        "message": "You exceeded your current quota, please check your plan and billing details.",
        "status": "RESOURCE_EXHAUSTED",
        "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
                        {"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                         "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "30s"}]}})
    with pytest.raises(ToolkitError, match="daily limit"):
        gemini.generate(SYSTEM, PARTS, SCHEMA, 100)
    assert waits == [] and len(api.requests) == 1


# --------------------------------------------------------------------------- OpenAI

@pytest.fixture
def openai(api, monkeypatch):
    monkeypatch.setattr(vision.OpenAIProvider, "base", api.url + "/v1")
    return vision.OpenAIProvider("gpt-5.4-mini", "sk-test-openai")


def openai_answer(content=None, finish="stop", refusal=None):
    return {"id": "chatcmpl-1", "model": "gpt-5.4-mini-2026-03-01",
            "choices": [{"index": 0, "finish_reason": finish,
                         "message": {"role": "assistant", "content": content, "refusal": refusal}}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 80, "total_tokens": 980}}


def test_openai_request_shape_and_answer(api, openai):
    api.reply(body=openai_answer(json.dumps(ANSWER)))
    answer, used = openai.generate(SYSTEM, PARTS, SCHEMA, 1234)
    assert answer == ANSWER
    assert used == {"input_tokens": 900, "output_tokens": 80, "model": "gpt-5.4-mini-2026-03-01"}
    [req] = api.requests
    assert req["path"] == "/v1/chat/completions"
    assert req["headers"]["authorization"] == "Bearer sk-test-openai"
    body = req["body"]
    assert body["model"] == "gpt-5.4-mini" and body["max_completion_tokens"] == 1234 and "max_tokens" not in body
    assert body["response_format"] == {"type": "json_schema", "json_schema": {
        "name": "video_description", "strict": True, "schema": SCHEMA}}
    assert body["messages"][0] == {"role": "system", "content": SYSTEM}
    assert body["messages"][1] == {"role": "user", "content": [
        {"type": "text", "text": "Intro text"},
        {"type": "text", "text": "Frame 1 at 00:00 (0.0 s)"},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64(JPEG_1), "detail": "high"}},
        {"type": "text", "text": "Frame 2 at 00:02 (2.0 s)"},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64(JPEG_2), "detail": "high"}},
    ]}


def test_openai_refusals_and_cut_off_answers(api, openai):
    api.reply(body=openai_answer(None, refusal="I'm sorry, I can't help with that."))
    with pytest.raises(vision.Declined):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)
    api.reply(body=openai_answer(None, finish="content_filter"))
    with pytest.raises(vision.Declined):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)
    api.reply(body=openai_answer('{"moments": [{"first_', finish="length"))
    with pytest.raises(vision.BadOutput):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)
    api.reply(body={"choices": [], "usage": {}})
    with pytest.raises(vision.BadOutput):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)


def test_openai_retry_after_header(api, openai, waits, fake_job):
    api.reply(429, {"error": {"message": "Rate limit reached for gpt-5.4-mini on tokens per min (TPM).",
                              "type": "tokens", "code": "rate_limit_exceeded"}}, headers={"Retry-After": "3"})
    api.reply(body=openai_answer(json.dumps(ANSWER)))
    job = fake_job()
    assert openai.generate(SYSTEM, PARTS, SCHEMA, 100, job)[0] == ANSWER
    assert waits == [3.0] and len(api.requests) == 2
    assert any("asked to slow down" in s for s in job.stages)


def test_openai_server_errors_back_off_then_give_up(api, openai, waits):
    for _ in range(5):
        api.reply(503, {"error": {"message": "The server is overloaded"}})
    with pytest.raises(ToolkitError, match=r"OpenAI is having trouble right now \(503\)"):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)
    assert waits == [5.0, 10.0, 20.0, 40.0] and len(api.requests) == 5


def test_openai_no_quota_is_not_retried(api, openai, waits):
    api.reply(429, {"error": {"message": "You exceeded your current quota, please check your plan and billing "
                                         "details.", "type": "insufficient_quota", "code": "insufficient_quota"}},
              headers={"Retry-After": "1"})
    with pytest.raises(ToolkitError, match="no quota left") as err:
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)
    assert "billing" in err.value.hint
    assert waits == [] and len(api.requests) == 1


def test_openai_bad_key(api, openai):
    api.reply(401, {"error": {"message": "Incorrect API key provided: sk-test-****", "type": "invalid_request_error",
                              "code": "invalid_api_key"}})
    with pytest.raises(ToolkitError, match="OpenAI rejected the API key"):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)


def test_cancel_stops_before_sending_and_during_waits(api, openai, fake_job):
    job = fake_job()
    job.cancel()
    with pytest.raises(JobCancelled):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100, job)
    assert api.requests == []
    with pytest.raises(JobCancelled):
        REAL_SLEEP(30.0, job)  # a long wait ends at once when the job is cancelled
    REAL_SLEEP(0.01)  # and a short one without a job just waits


def test_unreachable_server(openai, monkeypatch):
    monkeypatch.setattr(vision.OpenAIProvider, "base", dead_port_url() + "/v1")
    with pytest.raises(ToolkitError, match="Couldn't reach OpenAI"):
        openai.generate(SYSTEM, PARTS, SCHEMA, 100)


# --------------------------------------------------------------------------- Ollama (local)

def ollama_answer(content, done_reason="stop"):
    return {"model": "qwen3-vl", "created_at": "2026-12-08T10:00:00Z",
            "message": {"role": "assistant", "content": content}, "done": True, "done_reason": done_reason,
            "prompt_eval_count": 700, "eval_count": 60}


def test_ollama_request_shape_and_answer(api):
    p = vision.OllamaProvider("qwen3-vl", api.url + "/")
    api.reply(body=ollama_answer(json.dumps(ANSWER)))
    answer, used = p.generate(SYSTEM, PARTS, SCHEMA, 1234)
    assert answer == ANSWER
    assert used == {"input_tokens": 700, "output_tokens": 60, "model": "qwen3-vl"}
    [req] = api.requests
    assert req["path"] == "/api/chat"
    body = req["body"]
    assert body["model"] == "qwen3-vl" and body["stream"] is False and body["format"] == SCHEMA
    assert body["options"]["num_predict"] == 1234
    assert body["messages"][0] == {"role": "system", "content": SYSTEM}
    user = body["messages"][1]
    assert user["role"] == "user" and user["images"] == [b64(JPEG_1), b64(JPEG_2)]
    assert user["content"].startswith("Intro text\nFrame 1 at 00:00 (0.0 s)\n[picture]\n"
                                      "Frame 2 at 00:02 (2.0 s)\n[picture]\nThe pictures are attached in the same order")
    assert json.dumps(SCHEMA, separators=(",", ":")) in user["content"]


def test_ollama_errors(api):
    p = vision.OllamaProvider("qwen3-vl", api.url)
    api.reply(body=ollama_answer('{"moments": [', done_reason="length"))
    with pytest.raises(vision.BadOutput):
        p.generate(SYSTEM, PARTS, SCHEMA, 100)
    api.reply(404, {"error": "model 'qwen3-vl' not found, try pulling it first"})
    with pytest.raises(ToolkitError, match="doesn't have the model 'qwen3-vl'") as err:
        p.generate(SYSTEM, PARTS, SCHEMA, 100)
    assert "ollama pull qwen3-vl" in err.value.hint
    api.reply(500, {"error": "model does not support images"})
    with pytest.raises(ToolkitError, match=r"Ollama returned an error \(500\): model does not support images"):
        p.generate(SYSTEM, PARTS, SCHEMA, 100)


def test_ollama_not_running():
    p = vision.OllamaProvider("qwen3-vl", dead_port_url())
    with pytest.raises(ToolkitError, match="Ollama isn't running") as err:
        p.generate(SYSTEM, PARTS, SCHEMA, 100)
    assert "ollama pull qwen3-vl" in err.value.hint


def test_ollama_models(api):
    api.reply(body={"models": [{"name": "qwen3-vl:latest", "size": 1}, {"name": "llava:7b"}, {"model": "nameless"}]})
    assert vision.ollama_models(api.url + "/") == ["llava:7b", "qwen3-vl:latest"]
    assert api.requests[0]["method"] == "GET" and api.requests[0]["path"] == "/api/tags"
    api.reply(body=b"not json")
    assert vision.ollama_models(api.url) == []
    api.reply(body=["a", "list"])
    assert vision.ollama_models(api.url) == []
    api.reply(500, {"error": "broken"})
    assert vision.ollama_models(api.url) == []
    assert vision.ollama_models(dead_port_url()) == []
