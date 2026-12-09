"""AI models that can look at pictures: Claude, Gemini, OpenAI, or Ollama running on this computer.

Every provider gets the same request: an instruction, a list of parts (text or a JPEG frame) and a JSON schema
for the answer. Every provider returns (answer as a dict, token usage).
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time

from urllib.parse import urlparse

import requests

from . import settings
from .errors import ToolkitError
from .jobs import JobCancelled

# Claude models offered in Settings: label, $ per million input tokens, $ per million output tokens.
CLAUDE_MODELS = {
    "claude-opus-5-5": ("Claude Opus 5.5", 4.00, 20.00),
    "claude-sonnet-5-5": ("Claude Sonnet 5.5", 2.00, 10.00),
    "claude-haiku-5-5": ("Claude Haiku 5.5", 0.10, 0.50),
}
# $ per million tokens: input, output, cache read (cache writes cost 1.25x input). From Anthropic's price list.
CLAUDE_PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    # Models a declined request can be handed to (server-side fallback); never offered as a choice.
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-opus-4-8": (5.00, 25.00, 0.50),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
}
HAIKU_LONG_PROMPT = 100_000  # Haiku 5.5 costs more when one request's prompt is longer than this
HAIKU_LONG_PRICES = (0.50, 2.50, 0.05)
NO_SERVER_FALLBACK = {"claude-haiku-5-5"}  # models Anthropic can't hand a declined request to
PROVIDERS = {
    "claude": "Claude",
    "gemini": "Gemini",
    "openai": "OpenAI",
    "ollama": "Ollama (on this computer)",
    "none": "No AI",
}
# How many frames go into one request. Local models get small batches: they are slower and see less at once.
BATCH_FRAMES = {"claude": 20, "gemini": 20, "openai": 16, "ollama": 4}
SETTINGS_HINT = "Settings > Describe video."
# Google refuses a mistyped or cut-off AQ. key with the same error as a key it won't take
# (ACCESS_TOKEN_TYPE_UNSUPPORTED), so the advice fits both. Settings' Check key button says the same.
GEMINI_KEY_AGAIN = ("Copy the whole key again from aistudio.google.com/apikey (new keys start with AQ.), or make a "
                    "new one there.")


class Declined(Exception):
    """The model refused this request (a safety filter), so this part is skipped."""


class BadOutput(Exception):
    """The answer was cut off or wasn't valid JSON; the caller retries with fewer frames."""


def _failed(exc: Exception, used: dict) -> Exception:
    """Attach what a failed request used, so it still counts toward the cost shown."""
    exc.usage = used  # type: ignore[attr-defined]
    return exc


def _parse(text: str, used: dict) -> dict:
    try:
        return parse_json(text)
    except BadOutput as exc:
        raise _failed(exc, used) from None


def claude_request_cost(answered_by: str, requested: str, used: dict, one_request: bool = True) -> float:
    """Dollars for one request, at the prices of the model that answered (it can differ after a fallback)."""
    # The exact name, or the name with a date after it (claude-opus-5-20261001). A plain "starts with"
    # would price claude-opus-5-5 as claude-opus-5.
    name = re.sub(r"-\d{8}$", "", str(answered_by or ""))
    model = name if name in CLAUDE_PRICES else None
    if model is None:  # a model this app has no prices for: count it at the chosen model's prices
        model = requested if requested in CLAUDE_PRICES else "claude-opus-5-5"
    price_in, price_out, price_read = CLAUDE_PRICES[model]
    total_in = used.get("input_tokens", 0)
    if one_request and model == "claude-haiku-5-5" and total_in > HAIKU_LONG_PROMPT:
        price_in, price_out, price_read = HAIKU_LONG_PRICES
    write, read = used.get("cache_write_tokens", 0), used.get("cache_read_tokens", 0)
    fresh = max(0, total_in - write - read)
    return (fresh * price_in + write * price_in * 1.25 + read * price_read
            + used.get("output_tokens", 0) * price_out) / 1_000_000


def _proxies() -> dict | None:
    proxy = settings.load().get("proxy") or ""
    return {"http": proxy, "https": proxy} if proxy else None


def _b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode("ascii")


def parse_json(text: str) -> dict:
    """The model's answer as a dict. Tolerates code fences and text around the JSON object."""
    text = (text or "").strip()
    if not text:
        raise BadOutput("empty answer")
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fenced:
        text = fenced.group(1)
    try:
        value = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise BadOutput("not JSON") from None
        try:
            value = json.loads(text[start:end + 1])
        except ValueError:
            raise BadOutput("not JSON") from None
    if not isinstance(value, dict):
        raise BadOutput("not a JSON object")
    return value


class Provider:
    name = ""
    batch_frames = 20
    hears_audio = False  # True when sound clips can be sent along with the pictures

    def __init__(self, model: str):
        self.model = model

    @property
    def label(self) -> str:
        return self.model

    def generate(self, system: str, parts: list[tuple[str, object]], schema: dict, max_tokens: int,
                 job=None) -> tuple[dict, dict]:
        raise NotImplementedError

    def cost(self, usage: dict) -> float | None:
        return None

    def check_ready(self) -> None:
        """Raise a ToolkitError now if the provider can't work, before anything is downloaded."""


# --------------------------------------------------------------------------- Claude (official SDK)

class ClaudeProvider(Provider):
    name = "claude"
    batch_frames = BATCH_FRAMES["claude"]

    def __init__(self, model: str, api_key: str):
        super().__init__(model if model in CLAUDE_MODELS else "claude-opus-5-5")
        self.api_key = api_key

    @property
    def label(self) -> str:
        return CLAUDE_MODELS[self.model][0]

    def _client(self):
        try:
            import anthropic
        except ImportError as exc:
            raise ToolkitError("The Claude connector isn't installed.",
                               "Close the app and run the Start file again so it can finish installing.") from exc
        kwargs: dict = {"max_retries": 3, "timeout": 900.0}
        if self.api_key:
            kwargs["api_key"] = self.api_key
        proxy = (settings.load().get("proxy") or "").strip()
        if proxy:
            if "://" not in proxy:
                proxy = "http://" + proxy  # what the other parts of the app assume too
            try:
                kwargs["http_client"] = anthropic.DefaultHttpxClient(proxy=proxy)
            except (ValueError, ImportError) as exc:  # e.g. socks5:// needs an extra package
                raise ToolkitError("The proxy in Settings can't be used for Claude.",
                                   "Use an address like http://host:port. SOCKS proxies don't work for the AI "
                                   "providers.") from exc
        try:
            # With no key saved, the SDK still finds ANTHROPIC_API_KEY or an `ant auth login` sign-in.
            return anthropic, anthropic.Anthropic(**kwargs)
        except anthropic.AnthropicError as exc:
            raise _no_claude_key() from exc

    def check_ready(self) -> None:
        _, client = self._client()
        # The SDK builds a client even with no key anywhere; it would only fail at the first request.
        if not (client.api_key or client.auth_token or getattr(client, "credentials", None)):
            raise _no_claude_key()

    def generate(self, system, parts, schema, max_tokens, job=None):
        anthropic, client = self._client()
        content = []
        for kind, value in parts:
            if kind == "image":
                content.append({"type": "image",
                                "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(value)}})
            else:
                content.append({"type": "text", "text": str(value)})
        request = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            "messages": [{"role": "user", "content": content}],
        }
        if self.model not in NO_SERVER_FALLBACK:
            # If this model declines for safety reasons, the API retries on its default fallback model.
            request.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        attempt = 0
        while True:
            try:
                with client.beta.messages.stream(**request) as stream:
                    for _event in stream:
                        if job is not None:
                            job.check_cancel()
                    message = stream.get_final_message()
                break
            except TypeError as exc:  # raised before sending when no credentials could be found
                if "authentication" in str(exc).lower():
                    raise _no_claude_key() from exc
                raise
            except anthropic.APIStatusError as exc:
                # The SDK already retried a failed start; an error in the middle of an answer gets two more tries.
                if attempt < 2 and exc.status_code == 200 and exc.type in ("overloaded_error", "api_error"):
                    attempt += 1
                    _wait_again(job, 15 * attempt)
                    continue
                raise _claude_error(exc, self.label, self.model) from exc
            except anthropic.APITimeoutError as exc:
                raise ToolkitError("Claude took too long to answer.",
                                   "Try again, or choose a lower detail level.") from exc
            except anthropic.APIConnectionError as exc:
                if attempt < 1:  # the connection dropped while the answer was coming in
                    attempt += 1
                    _wait_again(job, 10)
                    continue
                raise ToolkitError("Couldn't reach Claude (api.anthropic.com).",
                                   "Check your internet connection, or the proxy in Settings.") from exc
            except AssertionError as exc:  # the stream ended before the answer began (a proxy or filter cut it)
                if attempt < 1:
                    attempt += 1
                    _wait_again(job, 10)
                    continue
                raise ToolkitError("Claude's answer was cut off on the way.",
                                   "Check your internet connection or the proxy in Settings, then try again.") from exc

        used = _claude_usage(message, self.model)
        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            raise _failed(Declined(getattr(details, "category", None) or "safety"), used)
        if message.stop_reason == "max_tokens":
            raise _failed(BadOutput("cut off"), used)
        # After a fallback, only the text written after the last switch is the answer.
        blocks = list(message.content)
        last_switch = max((i for i, b in enumerate(blocks) if b.type == "fallback"), default=-1)
        text = "".join(b.text for b in blocks[last_switch + 1:] if b.type == "text")
        return _parse(text, used), used

    def cost(self, usage):
        if usage.get("cost_usd") is not None:  # added up request by request
            return usage["cost_usd"]
        return claude_request_cost(self.model, self.model, usage, one_request=False)


def _tokens(u) -> dict:
    write = getattr(u, "cache_creation_input_tokens", 0) or 0
    read = getattr(u, "cache_read_input_tokens", 0) or 0
    return {"input_tokens": (getattr(u, "input_tokens", 0) or 0) + write + read,
            "output_tokens": getattr(u, "output_tokens", 0) or 0,
            "cache_write_tokens": write, "cache_read_tokens": read}


def _claude_usage(message, requested: str) -> dict:
    """Tokens and dollars for one answer. After a server-side fallback the top-level usage covers only the
    attempt that answered; the declined attempt is billed too, so every attempt is added at its own model's price."""
    usage = message.usage
    steps = [it for it in (getattr(usage, "iterations", None) or [])
             if getattr(it, "type", "") in ("message", "fallback_message")]
    if not any(getattr(it, "type", "") == "fallback_message" for it in steps):
        used = {**_tokens(usage), "model": message.model}
        used["cost_usd"] = claude_request_cost(message.model, requested, used)
        return used
    used = {"input_tokens": 0, "output_tokens": 0, "cache_write_tokens": 0, "cache_read_tokens": 0,
            "model": message.model, "cost_usd": 0.0}
    for it in steps:
        part = _tokens(it)
        for key, value in part.items():
            used[key] += value
        used["cost_usd"] += claude_request_cost(getattr(it, "model", None) or requested, requested, part)
    return used


def _wait_again(job, seconds: float) -> None:
    if job is not None:
        job.update(stage=f"Claude is busy, trying again in {int(seconds)} s…")
    _sleep(seconds, job)


def _claude_error(exc, label: str, model: str) -> ToolkitError:
    """A plain explanation for an error from the Claude API, by its error type (the status can be 200 mid-answer)."""
    kind = getattr(exc, "type", None) or ""
    code = getattr(exc, "error_code", None) or ""
    status = exc.status_code
    text = str(getattr(exc, "api_message", None) or getattr(exc, "message", None) or exc)
    low = text.lower()
    if kind == "authentication_error" or status == 401:
        return ToolkitError("Claude rejected the API key.", "Check the Claude key in " + SETTINGS_HINT)
    if code == "enforced_spend_limit_reached" or "spend limit" in low:
        return ToolkitError("Your Anthropic account has reached its monthly spend limit.",
                            "Raise the limit at platform.claude.com (Settings > Limits), or wait until it resets.")
    if kind == "billing_error" or status == 402 or "credit balance" in low or (status == 400 and "billing" in low):
        return ToolkitError("Your Anthropic account is out of credit.",
                            "Add credit at platform.claude.com (Billing), then try again.")
    if kind == "permission_error" or status == 403:
        return ToolkitError(f"Your Claude API key isn't allowed to use {label}: {text[:200]}",
                            "Pick another Claude model in " + SETTINGS_HINT)
    if kind == "not_found_error" or status == 404:
        return ToolkitError(f"Claude doesn't offer the model '{model}' to your account.",
                            "Pick another Claude model in " + SETTINGS_HINT)
    if kind == "rate_limit_error" or status == 429:
        return ToolkitError("Claude says you've hit your rate limit.",
                            "Wait a minute and try again, or choose a lower detail level.")
    if kind == "request_too_large" or status == 413:
        return ToolkitError("That was too much to send to Claude at once.", "Choose a lower detail level.")
    if kind in ("overloaded_error", "api_error") or status >= 500:
        return ToolkitError("Claude is busy or having trouble right now.", "Try again in a few minutes.")
    if status == 400 or kind == "invalid_request_error":
        return ToolkitError(f"Claude couldn't take this request: {text[:300]}")
    return ToolkitError(f"Claude returned an error ({status}): {text[:300]}")


def _no_claude_key() -> ToolkitError:
    # A sign-in with Anthropic's own tool works too, but it is a command typed in a terminal: the README tells
    # people who want it how.
    return ToolkitError("No Claude API key is saved.",
                        "Paste your Claude key in Settings > Describe video. You can create one at platform.claude.com "
                        "(Settings > API keys).")


# --------------------------------------------------------------------------- HTTP helpers for the others

def _post(url: str, label: str, job=None, retries: int = 4, **kwargs) -> requests.Response:
    """POST with retries for rate limits and temporary server errors; waits can be cancelled."""
    delay = 5.0
    for attempt in range(retries + 1):
        if job is not None:
            job.check_cancel()
        try:
            r = cancellable(lambda: requests.post(url, proxies=_proxies(), **kwargs), job)
        except (requests.exceptions.ProxyError, requests.exceptions.SSLError) as exc:
            raise ToolkitError(f"Couldn't reach {label}.", "Check your internet connection, or the proxy in "
                               "Settings.") from exc
        except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            if attempt < min(retries, 2):  # a dropped connection: try again rather than lose the whole job
                if job is not None:
                    job.update(stage=f"Lost the connection to {label}, trying again…")
                _sleep(delay, job)
                delay = min(delay * 2, 60.0)
                continue
            raise ToolkitError(f"Couldn't reach {label}.", "Check your internet connection, or the proxy in "
                               "Settings.") from exc
        except requests.Timeout as exc:
            raise ToolkitError(f"{label} took too long to answer.",
                               "Try again, or choose a lower detail level.") from exc
        except requests.RequestException as exc:
            raise ToolkitError(f"Couldn't reach {label}: {exc}") from exc
        retryable = r.status_code in (429, 500, 502, 503, 504)
        if not retryable or attempt == retries or _no_quota(r):
            return r
        wait = _retry_after(r) or delay
        if job is not None:
            job.update(stage=f"{label} asked to slow down, waiting {int(wait)} s…")
        _sleep(min(wait, 90.0), job)
        delay = min(delay * 2, 60.0)
    return r  # pragma: no cover - the loop always returns


def cancellable(work, job, poll: float = 0.5):
    """Run work() (a long request) on its own thread, so Cancel takes effect at once instead of after the answer.

    A cancelled request is left to finish in the background; its answer is thrown away.
    """
    if job is None:
        return work()
    box: dict = {}

    def run():
        try:
            box["value"] = work()
        except BaseException as exc:  # noqa: BLE001 - handed back to the caller below
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(poll)
        if thread.is_alive():
            job.check_cancel()
    if "error" in box:
        raise box["error"]
    return box["value"]


def _sleep(seconds: float, job=None) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if job is not None:
            job.check_cancel()
        time.sleep(min(0.5, max(0.0, end - time.monotonic())))


def _retry_after(r: requests.Response) -> float | None:
    value = r.headers.get("retry-after")
    if value:
        try:
            return float(value)
        except ValueError:
            pass
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', r.text or "")
    return float(m.group(1)) if m else None


def _no_quota(r: requests.Response) -> bool:
    """A 429 that waiting a minute can't fix: no credit left (OpenAI) or a daily limit used up (Gemini)."""
    if r.status_code != 429:
        return False
    text = (r.text or "").lower().replace("_", "")
    return "insufficientquota" in text or "perday" in text


def _error_text(r: requests.Response) -> str:
    try:
        data = r.json()
    except ValueError:
        return (r.text or "")[:300]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err)[:300]
    if isinstance(err, str):
        return err[:300]
    return str(data)[:300]


def _raise_for(r: requests.Response, label: str, model: str, key_hint: str) -> None:
    if r.status_code < 400:
        return
    msg = _error_text(r)
    low = msg.lower()
    if label == "Gemini" and "ACCESS_TOKEN_TYPE_UNSUPPORTED" in (r.text or ""):
        raise ToolkitError("Google didn't accept this Gemini key.",
                           GEMINI_KEY_AGAIN + " Then paste it in " + SETTINGS_HINT)
    if r.status_code == 401 or "api key not valid" in low or "invalid api key" in low or "incorrect api key" in low:
        raise ToolkitError(f"{label} rejected the API key.", key_hint)
    if r.status_code == 404 or "not found" in low and "model" in low:
        raise ToolkitError(f"{label} doesn't know the model '{model}'.",
                           "Check the model name in " + SETTINGS_HINT)
    if r.status_code == 429:
        if re.search(r"limit:\s*0\b", r.text or ""):  # the model has no free use at all, not "used up"
            raise ToolkitError(f"{label} doesn't let this key use '{model}' for free.",
                               "Pick another model in " + SETTINGS_HINT + " (a Flash model works for free), "
                               "or set up billing with " + label + ".")
        if "insufficient_quota" in (r.text or "").lower():
            raise ToolkitError(f"{label} says your account has no quota left: {msg}",
                               "Check your plan or billing with " + label + ".")
        if _no_quota(r):
            raise ToolkitError(f"{label}'s daily limit for this key is used up.",
                               "Try again tomorrow, set up billing with " + label + ", or pick another AI in "
                               + SETTINGS_HINT)
        raise ToolkitError(f"{label} says you've hit your rate limit.",
                           "Wait a minute and try again, or choose a lower detail level.")
    if r.status_code == 403:
        raise ToolkitError(f"{label} refused the request: {msg}", key_hint)
    if r.status_code >= 500:
        raise ToolkitError(f"{label} is having trouble right now ({r.status_code}).", "Try again in a few minutes.")
    raise ToolkitError(f"{label} returned an error ({r.status_code}): {msg}")


def _schema_instruction(schema: dict) -> str:
    return ("\n\nReply with only a JSON object that matches this JSON schema (no other text):\n"
            + json.dumps(schema, separators=(",", ":")))


# --------------------------------------------------------------------------- Gemini

class GeminiProvider(Provider):
    name = "gemini"
    batch_frames = BATCH_FRAMES["gemini"]
    base = "https://generativelanguage.googleapis.com/v1beta"
    hears_audio = True  # takes sound clips in the same request as pictures
    schema_rejected = False  # set when this model refuses responseJsonSchema

    def __init__(self, model: str, api_key: str):
        super().__init__(model)
        if not api_key:
            raise ToolkitError("No Gemini API key is saved.",
                               "Paste your key in " + SETTINGS_HINT + " You can get a free one at "
                               "aistudio.google.com (Get API key).")
        self.api_key = api_key

    @property
    def label(self) -> str:
        return f"Gemini ({self.model})"

    def generate(self, system, parts, schema, max_tokens, job=None):
        gparts = []
        for kind, value in parts:
            if kind == "image":
                gparts.append({"inlineData": {"mimeType": "image/jpeg", "data": _b64(value)}})
            elif kind == "audio":
                gparts.append({"inlineData": {"mimeType": "audio/mp3", "data": _b64(value)}})
            else:
                gparts.append({"text": str(value)})
        config = {"responseMimeType": "application/json", "maxOutputTokens": max_tokens}
        while True:
            # The answer is held to the schema when the model supports it; older models get it as instructions.
            strict = not self.schema_rejected
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": gparts if strict
                              else gparts + [{"text": _schema_instruction(schema)}]}],
                "generationConfig": {**config, "responseJsonSchema": schema} if strict else config,
            }
            r = _post(f"{self.base}/models/{self.model}:generateContent", "Gemini", job,
                      headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                      json=body, timeout=600)
            if strict and r.status_code == 400 and re.search(r"(?i)schema", _error_text(r)):
                self.schema_rejected = True
                continue
            break
        _raise_for(r, "Gemini", self.model, "Check the Gemini key in " + SETTINGS_HINT)
        data = r.json()
        meta = data.get("usageMetadata") or {}
        used = {"input_tokens": meta.get("promptTokenCount") or 0,
                "output_tokens": (meta.get("candidatesTokenCount") or 0) + (meta.get("thoughtsTokenCount") or 0),
                "model": data.get("modelVersion") or self.model}
        blocked = (data.get("promptFeedback") or {}).get("blockReason")
        if blocked:
            raise _failed(Declined(blocked), used)
        cands = data.get("candidates") or []
        if not cands:
            raise _failed(BadOutput("no answer"), used)
        cand = cands[0]
        reason = cand.get("finishReason") or ""
        if reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"):
            raise _failed(Declined(reason), used)
        if reason == "MAX_TOKENS":
            raise _failed(BadOutput("cut off"), used)
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or []
                       if not p.get("thought"))
        return _parse(text, used), used


# --------------------------------------------------------------------------- OpenAI

class OpenAIProvider(Provider):
    name = "openai"
    batch_frames = BATCH_FRAMES["openai"]
    base = "https://api.openai.com/v1"

    def __init__(self, model: str, api_key: str):
        super().__init__(model)
        if not api_key:
            raise ToolkitError("No OpenAI API key is saved.",
                               "Paste your key in " + SETTINGS_HINT + " You can create one at "
                               "platform.openai.com (API keys).")
        self.api_key = api_key

    @property
    def label(self) -> str:
        return f"OpenAI ({self.model})"

    def generate(self, system, parts, schema, max_tokens, job=None):
        content = []
        for kind, value in parts:
            if kind == "image":
                content.append({"type": "image_url",
                                "image_url": {"url": "data:image/jpeg;base64," + _b64(value), "detail": "high"}})
            else:
                content.append({"type": "text", "text": str(value)})
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "video_description", "strict": True, "schema": schema}},
            "max_completion_tokens": max_tokens,
        }
        r = _post(f"{self.base}/chat/completions", "OpenAI", job,
                  headers={"Authorization": f"Bearer {self.api_key}"}, json=body, timeout=600)
        most = re.search(r"supports at most (\d+) completion tokens", r.text or "") if r.status_code == 400 else None
        if most:  # an older model with a lower answer limit (gpt-4o: 16384): ask again within it
            body["max_completion_tokens"] = int(most.group(1))
            r = _post(f"{self.base}/chat/completions", "OpenAI", job,
                      headers={"Authorization": f"Bearer {self.api_key}"}, json=body, timeout=600)
        _raise_for(r, "OpenAI", self.model, "Check the OpenAI key in " + SETTINGS_HINT)
        data = r.json()
        u = data.get("usage") or {}
        used = {"input_tokens": u.get("prompt_tokens") or 0, "output_tokens": u.get("completion_tokens") or 0,
                "model": data.get("model") or self.model}
        choices = data.get("choices") or []
        if not choices:
            raise _failed(BadOutput("no answer"), used)
        choice = choices[0]
        msg = choice.get("message") or {}
        if msg.get("refusal"):
            raise _failed(Declined("refusal"), used)
        if choice.get("finish_reason") == "content_filter":
            raise _failed(Declined("content_filter"), used)
        if choice.get("finish_reason") == "length":
            raise _failed(BadOutput("cut off"), used)
        return _parse(msg.get("content") or "", used), used


# --------------------------------------------------------------------------- Ollama (local)

def ollama_base(url: str | None) -> str:
    """Ollama's address without the /v1 or /api that other tools' docs show after it."""
    base = (url or "http://127.0.0.1:11434").strip().rstrip("/")
    return re.sub(r"/(?:v1|api)(?:/.*)?$", "", base) or "http://127.0.0.1:11434"


def _ollama_session(base: str) -> requests.Session:
    """Ollama on this computer must not go through a proxy set for the internet (system or HTTP_PROXY)."""
    session = requests.Session()
    host = (urlparse(base).hostname or "").lower()
    if host in ("localhost", "::1") or host.startswith("127."):
        session.trust_env = False
    return session


class OllamaProvider(Provider):
    name = "ollama"
    batch_frames = BATCH_FRAMES["ollama"]

    def __init__(self, model: str, base_url: str):
        super().__init__(model)
        self.base = ollama_base(base_url)

    @property
    def label(self) -> str:
        return f"Ollama ({self.model})"

    def generate(self, system, parts, schema, max_tokens, job=None):
        texts, images = [], []
        for kind, value in parts:
            if kind == "image":
                images.append(_b64(value))
                texts.append("[picture]")  # unnumbered, so it can't be mistaken for a frame number
            else:
                texts.append(str(value))
        if images:
            texts.append("The pictures are attached in the same order as they are listed above.")
        body = {
            "model": self.model,
            "stream": False,
            "format": schema,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": "\n".join(texts) + _schema_instruction(schema),
                          "images": images}],
            "options": {"num_ctx": 32768, "num_predict": max_tokens},
        }
        try:
            r = cancellable(lambda: _ollama_session(self.base).post(f"{self.base}/api/chat", json=body,
                                                                   timeout=3600), job)
        except requests.ConnectionError as exc:
            raise ToolkitError(f"Ollama isn't running at {self.base}.",
                               "Install Ollama from ollama.com and start it, then download a vision model, "
                               f"for example: ollama pull {self.model}") from exc
        except requests.RequestException as exc:
            raise ToolkitError(f"Ollama didn't answer: {exc}") from exc
        if r.status_code == 404:
            if "model" in _error_text(r).lower():
                raise ToolkitError(f"Ollama doesn't have the model '{self.model}'.",
                                   f"Download it first: open a terminal and run  ollama pull {self.model}")
            raise ToolkitError(f"Nothing at {self.base} answers like Ollama.",
                               "Check the Ollama address in " + SETTINGS_HINT + " It is usually "
                               "http://127.0.0.1:11434 (without /v1 or /api at the end).")
        if r.status_code >= 400:
            raise ToolkitError(f"Ollama returned an error ({r.status_code}): {_error_text(r)}",
                               "Make sure the model can read pictures (a 'vision' model such as qwen3-vl).")
        data = r.json()
        used = {"input_tokens": data.get("prompt_eval_count") or 0, "output_tokens": data.get("eval_count") or 0,
                "model": data.get("model") or self.model}
        if data.get("done_reason") == "length":
            raise BadOutput("cut off")
        return parse_json((data.get("message") or {}).get("content") or ""), used


def ollama_models(base_url: str) -> list[str]:
    """Models installed in Ollama, for the Settings page. Empty if Ollama isn't running."""
    try:
        base = ollama_base(base_url)
        r = _ollama_session(base).get(base + "/api/tags", timeout=3)
        r.raise_for_status()
        return sorted(m.get("name") for m in r.json().get("models") or [] if m.get("name"))
    except (requests.RequestException, ValueError, AttributeError):
        return []


# --------------------------------------------------------------------------- choosing one

def get_provider(name: str | None = None) -> Provider | None:
    """The provider chosen in Settings (or `name`), ready to use; None means 'no AI'."""
    s = settings.load()
    name = name or s.get("describe_provider") or "claude"
    if name == "none":
        return None
    if name == "claude":
        return ClaudeProvider(s.get("claude_model") or "claude-opus-5-5", s.get("anthropic_api_key") or "")
    if name == "gemini":
        return GeminiProvider(s.get("gemini_model") or settings.DEFAULTS["gemini_model"], s.get("gemini_api_key") or "")
    if name == "openai":
        return OpenAIProvider(s.get("openai_vision_model") or settings.DEFAULTS["openai_vision_model"],
                              s.get("openai_api_key") or "")
    if name == "ollama":
        return OllamaProvider(s.get("ollama_model") or settings.DEFAULTS["ollama_model"],
                              s.get("ollama_url") or settings.DEFAULTS["ollama_url"])
    raise ToolkitError(f"Unknown AI provider '{name}'.", "Pick one in " + SETTINGS_HINT)
