"""AI provider behaviour found missing in review: Cancel during a request, dropped connections, odd limits, costs."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
import requests

from toolkit import settings, vision
from toolkit.errors import ToolkitError
from toolkit.jobs import JobCancelled


class Resp:
    def __init__(self, status=200, data=None, text=None):
        self.status_code, self._data = status, data or {}
        self.text = text if text is not None else str(data)
        self.headers = {}

    def json(self):
        return self._data


def test_cancel_works_during_a_long_request(fake_job):
    job = fake_job()

    def slow():
        time.sleep(3)
        return "late answer"

    import threading
    threading.Timer(0.3, job.cancel).start()
    start = time.time()
    with pytest.raises(JobCancelled):
        vision.cancellable(slow, job)
    assert time.time() - start < 1.5


def test_a_dropped_connection_is_tried_again(monkeypatch, fake_job):
    calls = []

    def post(url, **kw):
        calls.append(url)
        if len(calls) == 1:
            raise requests.ConnectionError("connection reset by peer")
        return Resp(200, {"ok": True})

    monkeypatch.setattr(vision.requests, "post", post)
    monkeypatch.setattr(vision, "_sleep", lambda s, job=None: None)
    r = vision._post("https://example.com/x", "Gemini", fake_job())
    assert r.status_code == 200 and len(calls) == 2


def test_a_model_with_no_free_tier_is_named_as_such():
    body = ('{"error": {"code": 429, "message": "Quota exceeded for metric: generate_content_free_tier_requests, '
            'limit: 0, model: gemini-3.8-pro", "details": [{"quotaId": '
            '"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}')
    r = Resp(429, {"error": {"message": "Quota exceeded … limit: 0, model: gemini-3.8-pro"}}, body)
    with pytest.raises(ToolkitError, match="for free") as err:
        vision._raise_for(r, "Gemini", "gemini-3.8-pro", "key hint")
    assert "Flash" in err.value.hint


def test_openai_retries_within_an_older_models_answer_limit(monkeypatch):
    sent = []

    def post(url, label, job=None, **kw):
        sent.append(kw["json"]["max_completion_tokens"])
        if len(sent) == 1:
            return Resp(400, {"error": {"message": "max_tokens is too large"}},
                        '{"error": {"message": "max_tokens is too large: 32000. This model supports at most 16384 '
                        'completion tokens, whereas you provided 32000."}}')
        return Resp(200, {"model": "gpt-4o", "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                          "choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "stop"}]})

    monkeypatch.setattr(vision, "_post", post)
    p = vision.OpenAIProvider("gpt-4o", "sk-test")
    result, used = p.generate("sys", [("text", "hi")], {"type": "object"}, 32000)
    assert sent == [32000, 16384] and result == {"a": 1}


@pytest.mark.parametrize("proxy", ["127.0.0.1:8080", "http://127.0.0.1:8080"])
def test_claude_accepts_a_proxy_without_http(proxy):
    settings.save({"proxy": proxy})
    _, client = vision.ClaudeProvider("claude-opus-5-5", "sk-ant-test")._client()
    assert client is not None


def test_claude_reports_an_unusable_proxy(monkeypatch):
    import anthropic

    def refuse(proxy):
        raise ImportError("Using SOCKS proxy, but the 'socksio' package is not installed.")

    monkeypatch.setattr(anthropic, "DefaultHttpxClient", refuse)
    settings.save({"proxy": "socks5://127.0.0.1:1080"})
    with pytest.raises(ToolkitError, match="proxy in Settings can't be used"):
        vision.ClaudeProvider("claude-opus-5-5", "sk-ant-test")._client()


def test_claude_cost_counts_every_attempt_after_a_fallback():
    def it(kind, model, inp, out):
        return SimpleNamespace(type=kind, model=model, input_tokens=inp, output_tokens=out,
                               cache_creation_input_tokens=0, cache_read_input_tokens=0)

    usage = SimpleNamespace(input_tokens=20_000, output_tokens=3_000, cache_creation_input_tokens=0,
                            cache_read_input_tokens=0,
                            iterations=[it("message", "claude-opus-5-5", 20_000, 800),
                                        it("fallback_message", "claude-opus-4-8", 20_000, 3_000)])
    message = SimpleNamespace(usage=usage, model="claude-opus-4-8")
    used = vision._claude_usage(message, "claude-opus-5-5")
    declined = (20_000 * 4 + 800 * 20) / 1e6
    served = (20_000 * 5 + 3_000 * 25) / 1e6
    assert used["cost_usd"] == pytest.approx(declined + served)
    assert used["input_tokens"] == 40_000 and used["output_tokens"] == 3_800


def test_claude_cost_without_a_fallback_uses_the_top_level_usage():
    usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=0,
                            cache_read_input_tokens=0, iterations=None)
    used = vision._claude_usage(SimpleNamespace(usage=usage, model="claude-opus-5-5"), "claude-opus-5-5")
    assert used["cost_usd"] == pytest.approx((1000 * 4 + 100 * 20) / 1e6)


def test_claude_empty_stream_is_tried_again_then_explained(monkeypatch):
    import anthropic

    tries = []

    class Stream:
        def __enter__(self):
            tries.append(1)
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            return iter(())

        def get_final_message(self):
            raise AssertionError()

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: Stream())))
    p = vision.ClaudeProvider("claude-opus-5-5", "sk-ant-test")
    monkeypatch.setattr(p, "_client", lambda: (anthropic, client))
    monkeypatch.setattr(vision, "_sleep", lambda s, job=None: None)
    with pytest.raises(ToolkitError, match="cut off on the way"):
        p.generate("sys", [("text", "hi")], {"type": "object"}, 100)
    assert len(tries) == 2


def test_prices_match_whole_model_names():
    one = {"input_tokens": 1_000_000, "output_tokens": 0}
    assert vision.claude_request_cost("claude-opus-5-5", "claude-opus-5-5", one) == 4.0
    assert vision.claude_request_cost("claude-opus-5", "claude-opus-5-5", one) == 5.0
    assert vision.claude_request_cost("claude-opus-5-20261001", "claude-opus-5-5", one) == 5.0


def test_local_ollama_skips_internet_proxies_and_extra_paths(monkeypatch):
    import http.server
    import json
    import threading

    class Ollama(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps({"models": [{"name": "qwen3-vl:latest"}]}).encode() if self.path == "/api/tags" else b""
            self.send_response(200 if body else 404)
            self.end_headers()
            self.wfile.write(body or b"404 page not found")

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        assert vision.ollama_models(base) == ["qwen3-vl:latest"]
        assert vision.ollama_models(base + "/v1") == ["qwen3-vl:latest"]
        assert vision.OllamaProvider("qwen3-vl", base + "/api/").base == base
    finally:
        httpd.shutdown()


def test_ollama_404_without_a_model_message_points_at_the_address(monkeypatch):
    monkeypatch.setattr(vision, "cancellable", lambda work, job: Resp(404, {}, "404 page not found"))
    with pytest.raises(ToolkitError, match="answers like Ollama"):
        vision.OllamaProvider("qwen3-vl", "http://127.0.0.1:11434").generate("s", [("text", "x")], {}, 10)
    monkeypatch.setattr(vision, "cancellable",
                        lambda work, job: Resp(404, {"error": "model 'qwen3-vl' not found"}))
    with pytest.raises(ToolkitError, match="doesn't have the model"):
        vision.OllamaProvider("qwen3-vl", "http://127.0.0.1:11434").generate("s", [("text", "x")], {}, 10)


def test_googles_error_for_some_new_aq_keys_says_what_to_do():
    body = ('{"error": {"code": 401, "message": "API keys are not supported by this API. Expected OAuth2 access '
            'token or other authentication credentials that assert a principal.", "status": "UNAUTHENTICATED", '
            '"details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", '
            '"reason": "ACCESS_TOKEN_TYPE_UNSUPPORTED"}]}}')
    r = Resp(401, {"error": {"message": "API keys are not supported by this API."}}, body)
    with pytest.raises(ToolkitError, match="Google didn't accept this Gemini key") as err:
        vision._raise_for(r, "Gemini", "gemini-3.8-flash", "key hint")
    # Google answers the same for a mistyped or cut-off AQ. key, so the advice fits both and blames no key type
    assert "AQ." in err.value.hint and "aistudio.google.com/apikey" in err.value.hint
    assert "Copy the whole key again" in err.value.hint and "make a new one" in err.value.hint
    assert "newer keys" not in err.value.hint and "Settings > Describe video." in err.value.hint
    # Other providers' 401s keep the usual message
    with pytest.raises(ToolkitError, match="rejected the API key"):
        vision._raise_for(Resp(401, {"error": {"message": "bad key"}}), "OpenAI", "gpt-5.4", "key hint")
