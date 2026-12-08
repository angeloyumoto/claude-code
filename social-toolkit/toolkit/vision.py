"""AI models that can look at pictures: Claude, Gemini, OpenAI, or Ollama running on this computer.

Every provider gets the same request: an instruction, a list of parts (text or a JPEG frame) and a JSON schema
for the answer. Every provider returns (answer as a dict, token usage).
"""

from __future__ import annotations

import base64
import json
import re
import time

import requests

from . import settings
from .errors import ToolkitError

# Claude models offered in Settings: label, $ per million input tokens, $ per million output tokens.
CLAUDE_MODELS = {
    "claude-opus-5-5": ("Claude Opus 5.5", 4.00, 20.00),
    "claude-sonnet-5-5": ("Claude Sonnet 5.5", 2.00, 10.00),
    "claude-haiku-5-5": ("Claude Haiku 5.5", 0.10, 0.50),
}
PROVIDERS = {
    "claude": "Claude",
    "gemini": "Gemini",
    "openai": "OpenAI",
    "ollama": "Ollama (on this computer)",
    "none": "No AI",
}
# How many frames go into one request. Local models get small batches: they are slower and see less at once.
BATCH_FRAMES = {"claude": 20, "gemini": 20, "openai": 16, "ollama": 4}
SETTINGS_HINT = "Settings > Video descriptions."


class Declined(Exception):
    """The model refused this request (a safety filter), so this part is skipped."""


class BadOutput(Exception):
    """The answer was cut off or wasn't valid JSON; the caller retries with fewer frames."""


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
        proxy = settings.load().get("proxy") or ""
        if proxy:
            kwargs["http_client"] = anthropic.DefaultHttpxClient(proxy=proxy)
        try:
            # With no key saved, the SDK still finds ANTHROPIC_API_KEY or an `ant auth login` sign-in.
            return anthropic, anthropic.Anthropic(**kwargs)
        except anthropic.AnthropicError as exc:
            raise _no_claude_key() from exc

    def generate(self, system, parts, schema, max_tokens, job=None):
        anthropic, client = self._client()
        content = []
        for kind, value in parts:
            if kind == "image":
                content.append({"type": "image",
                                "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(value)}})
            else:
                content.append({"type": "text", "text": str(value)})
        try:
            with client.beta.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                # If this model declines for safety reasons, the API retries on its default fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": content}],
            ) as stream:
                for _event in stream:
                    if job is not None:
                        job.check_cancel()
                message = stream.get_final_message()
        except TypeError as exc:  # raised before sending when no credentials could be found
            if "authentication" in str(exc).lower():
                raise _no_claude_key() from exc
            raise
        except anthropic.AuthenticationError as exc:
            raise ToolkitError("Claude rejected the API key.", "Check the Claude key in " + SETTINGS_HINT) from exc
        except anthropic.PermissionDeniedError as exc:
            raise ToolkitError(f"Your Claude API key isn't allowed to use {self.label}: {exc.message}",
                               "Pick another Claude model in " + SETTINGS_HINT) from exc
        except anthropic.NotFoundError as exc:
            raise ToolkitError(f"Claude doesn't offer the model '{self.model}' to your account.",
                               "Pick another Claude model in " + SETTINGS_HINT) from exc
        except anthropic.RateLimitError as exc:
            raise ToolkitError("Claude says you've hit your rate limit.",
                               "Wait a minute and try again, or choose a lower detail level.") from exc
        except anthropic.BadRequestError as exc:
            text = str(exc.message or exc)
            if "credit" in text.lower() or "billing" in text.lower():
                raise ToolkitError("Your Anthropic account is out of credit.",
                                   "Add credit at platform.claude.com (Billing), then try again.") from exc
            raise ToolkitError(f"Claude couldn't take this request: {text[:300]}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise ToolkitError("Claude is busy or having trouble right now.",
                                   "Try again in a few minutes.") from exc
            raise ToolkitError(f"Claude returned an error ({exc.status_code}): {str(exc.message)[:300]}") from exc
        except anthropic.APIConnectionError as exc:
            raise ToolkitError("Couldn't reach Claude (api.anthropic.com).",
                               "Check your internet connection, or the proxy in Settings.") from exc

        usage = message.usage
        used = {
            "input_tokens": (usage.input_tokens or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
            + (getattr(usage, "cache_read_input_tokens", 0) or 0),
            "output_tokens": usage.output_tokens or 0,
            "cache_write_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
            "cache_read_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
            "model": message.model,
        }
        if message.stop_reason == "refusal":
            details = getattr(message, "stop_details", None)
            raise Declined(getattr(details, "category", None) or "safety")
        if message.stop_reason == "max_tokens":
            raise BadOutput("cut off")
        # After a fallback, only the text written after the last switch is the answer.
        blocks = list(message.content)
        last_switch = max((i for i, b in enumerate(blocks) if b.type == "fallback"), default=-1)
        text = "".join(b.text for b in blocks[last_switch + 1:] if b.type == "text")
        return parse_json(text), used

    def cost(self, usage):
        _, price_in, price_out = CLAUDE_MODELS[self.model]
        fresh = usage.get("input_tokens", 0) - usage.get("cache_write_tokens", 0) - usage.get("cache_read_tokens", 0)
        return (fresh * price_in + usage.get("cache_write_tokens", 0) * price_in * 1.25
                + usage.get("cache_read_tokens", 0) * price_in * 0.1
                + usage.get("output_tokens", 0) * price_out) / 1_000_000


def _no_claude_key() -> ToolkitError:
    return ToolkitError("No Claude API key is saved.",
                        "Paste your key in Settings > Video descriptions, or sign in with Anthropic's "
                        "`ant auth login` tool. You can create a key at platform.claude.com (Settings > API keys).")


# --------------------------------------------------------------------------- HTTP helpers for the others

def _post(url: str, label: str, job=None, retries: int = 4, **kwargs) -> requests.Response:
    """POST with retries for rate limits and temporary server errors; waits can be cancelled."""
    delay = 5.0
    for attempt in range(retries + 1):
        if job is not None:
            job.check_cancel()
        try:
            r = requests.post(url, proxies=_proxies(), **kwargs)
        except requests.ConnectionError as exc:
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
    text = (r.text or "").lower()
    return r.status_code == 429 and ("insufficient_quota" in text or "billing" in text)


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
    if r.status_code == 401 or "api key not valid" in low or "invalid api key" in low or "incorrect api key" in low:
        raise ToolkitError(f"{label} rejected the API key.", key_hint)
    if r.status_code == 404 or "not found" in low and "model" in low:
        raise ToolkitError(f"{label} doesn't know the model '{model}'.",
                           "Check the model name in " + SETTINGS_HINT)
    if r.status_code == 429:
        if "quota" in low or "billing" in low:
            raise ToolkitError(f"{label} says your account has no quota left: {msg}",
                               "Check your plan or billing with " + label + ".")
        raise ToolkitError(f"{label} says you've hit your rate limit.", "Wait a minute and try again.")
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
            else:
                gparts.append({"text": str(value)})
        gparts.append({"text": _schema_instruction(schema)})
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": gparts}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens},
        }
        r = _post(f"{self.base}/models/{self.model}:generateContent", "Gemini", job,
                  headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                  json=body, timeout=600)
        _raise_for(r, "Gemini", self.model, "Check the Gemini key in " + SETTINGS_HINT)
        data = r.json()
        meta = data.get("usageMetadata") or {}
        used = {"input_tokens": meta.get("promptTokenCount") or 0,
                "output_tokens": (meta.get("candidatesTokenCount") or 0) + (meta.get("thoughtsTokenCount") or 0),
                "model": data.get("modelVersion") or self.model}
        blocked = (data.get("promptFeedback") or {}).get("blockReason")
        if blocked:
            raise Declined(blocked)
        cands = data.get("candidates") or []
        if not cands:
            raise BadOutput("no answer")
        cand = cands[0]
        reason = cand.get("finishReason") or ""
        if reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"):
            raise Declined(reason)
        if reason == "MAX_TOKENS":
            raise BadOutput("cut off")
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or []
                       if not p.get("thought"))
        return parse_json(text), used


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
        _raise_for(r, "OpenAI", self.model, "Check the OpenAI key in " + SETTINGS_HINT)
        data = r.json()
        u = data.get("usage") or {}
        used = {"input_tokens": u.get("prompt_tokens") or 0, "output_tokens": u.get("completion_tokens") or 0,
                "model": data.get("model") or self.model}
        choices = data.get("choices") or []
        if not choices:
            raise BadOutput("no answer")
        choice = choices[0]
        msg = choice.get("message") or {}
        if msg.get("refusal"):
            raise Declined("refusal")
        if choice.get("finish_reason") == "content_filter":
            raise Declined("content_filter")
        if choice.get("finish_reason") == "length":
            raise BadOutput("cut off")
        return parse_json(msg.get("content") or ""), used


# --------------------------------------------------------------------------- Ollama (local)

class OllamaProvider(Provider):
    name = "ollama"
    batch_frames = BATCH_FRAMES["ollama"]

    def __init__(self, model: str, base_url: str):
        super().__init__(model)
        self.base = (base_url or "http://127.0.0.1:11434").rstrip("/")

    @property
    def label(self) -> str:
        return f"Ollama ({self.model})"

    def generate(self, system, parts, schema, max_tokens, job=None):
        texts, images = [], []
        for kind, value in parts:
            if kind == "image":
                images.append(_b64(value))
                texts.append(f"[picture {len(images)}]")
            else:
                texts.append(str(value))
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
            r = requests.post(f"{self.base}/api/chat", json=body, timeout=3600)
        except requests.ConnectionError as exc:
            raise ToolkitError(f"Ollama isn't running at {self.base}.",
                               "Install Ollama from ollama.com and start it, then download a vision model, "
                               f"for example: ollama pull {self.model}") from exc
        except requests.RequestException as exc:
            raise ToolkitError(f"Ollama didn't answer: {exc}") from exc
        if r.status_code == 404:
            raise ToolkitError(f"Ollama doesn't have the model '{self.model}'.",
                               f"Download it first: open a terminal and run  ollama pull {self.model}")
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
        r = requests.get((base_url or "http://127.0.0.1:11434").rstrip("/") + "/api/tags", timeout=3)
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
