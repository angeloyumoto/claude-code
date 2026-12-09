"""Setup and Settings, round 1: one Python rule for run.py and the app, the setup fields of /api/status, Settings'
"Check key" button, two settings saved at the same time, the words when Python is too new, and the switch to a
Python the free AI parts work with (run.py and the Start files).

Every key here is made up, and nothing goes over the internet: requests and the Claude client are stand-ins.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient

import run
from toolkit import (analytics, applog, describe, python_rule, server, settings, sounds, vision, whisper_engine,
                     youtube_api)
from toolkit.errors import ToolkitError

ROOT = Path(run.__file__).resolve().parent
H = {"X-Toolkit": "1"}
bash = shutil.which("bash")

GEMINI_KEY = "AQ.Ab8RN6IxMadeUpGeminiKey00000000000"
CLAUDE_KEY = "sk-ant-api03-MadeUpClaudeKey0000000000000000"
OPENAI_KEY = "sk-proj-MadeUpOpenAIKey00000000000000000000"
GROQ_KEY = "gsk_MadeUpGroqKey000000000000000000000000"
OTHER_GROQ_KEY = "gsk_AnotherMadeUpGroqKey1111111111111111"
YOUTUBE_KEY = "AIzaSyMadeUpYouTubeKey000000000000000"
KEYS = (GEMINI_KEY, CLAUDE_KEY, OPENAI_KEY, GROQ_KEY, OTHER_GROQ_KEY, YOUTUBE_KEY)
KEY_FOR = {"gemini": GEMINI_KEY, "claude": CLAUDE_KEY, "openai": OPENAI_KEY, "groq": GROQ_KEY,
           "youtube": YOUTUBE_KEY}


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


def computer(monkeypatch, system: str, machine: str, version: tuple) -> None:
    """Make the Python rule see another computer: its system, its processor and the Python running."""
    monkeypatch.setattr(python_rule, "sys", types.SimpleNamespace(platform=system, version_info=version))
    monkeypatch.setattr(python_rule, "platform", types.SimpleNamespace(machine=lambda: machine))


# --------------------------------------------------------------------------- one Python rule

COMPUTERS = [
    # system, processor, Python, the newest Python the AI parts work with, too new?, the Start file
    ("win32", "AMD64", (3, 15, 0), "3.14", True, "Start-Windows"),
    ("win32", "ARM64", (3, 14, 2), "3.14", False, "Start-Windows"),
    ("darwin", "arm64", (3, 14, 0), "3.14", False, "Start-Mac"),
    ("darwin", "x86_64", (3, 14, 0), "3.13", True, "Start-Mac"),  # Intel Macs stopped at 3.13
    ("darwin", "x86_64", (3, 13, 9), "3.13", False, "Start-Mac"),
    ("linux", "x86_64", (3, 16, 1), "3.14", True, "start.sh"),
    ("linux", "aarch64", (3, 11, 4), "3.14", False, "start.sh"),
]


@pytest.mark.parametrize("system, machine, version, newest, too_new, start", COMPUTERS)
def test_the_python_rule(monkeypatch, system, machine, version, newest, too_new, start):
    computer(monkeypatch, system, machine, version)
    assert python_rule.ai_python() == newest
    assert python_rule.too_new() is too_new
    assert python_rule.this_version() == "%d.%d" % version[:2]
    assert python_rule.start_file() == start
    assert python_rule.switch_advice() == (f"install Python {newest} from python.org, then close the black window "
                                           f"and start the app again with {start}: it switches over by itself.")


@pytest.mark.parametrize("system, machine, version, newest, too_new, start", COMPUTERS)
def test_run_py_and_the_status_agree(client, monkeypatch, system, machine, version, newest, too_new, start):
    computer(monkeypatch, system, machine, version)
    status = client.get("/api/status").json()
    assert run.ai_python() == status["local_ai_python"] == newest
    assert run.local_ai_unsupported() is status["local_ai_too_new"] is too_new
    assert status["start_file"] == start
    # "... doesn't work with Python 3.14 yet", but not "yet" on an Intel Mac: packages for it stopped there
    assert status["local_ai_yet"] == python_rule.yet() == ("on an Intel Mac" if machine == "x86_64" and system == "darwin"
                                                           else "yet")


def test_the_python_rule_needs_only_the_standard_library():
    """run.py loads it before anything is installed, with whatever Python it was opened with."""
    tree = ast.parse((ROOT / "toolkit" / "python_rule.py").read_text(encoding="utf-8"), feature_version=(3, 7))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported and imported <= set(sys.stdlib_module_names) | {"__future__"}
    # Importing toolkit.python_rule runs toolkit/__init__.py first
    package = ast.parse((ROOT / "toolkit" / "__init__.py").read_text(encoding="utf-8"))
    assert not [node for node in ast.walk(package) if isinstance(node, (ast.Import, ast.ImportFrom))]


def test_run_py_finds_the_rule_from_any_folder_before_anything_is_installed(tmp_path):
    # -I leaves run.py's folder off the import path, -S leaves out every installed package, and it runs elsewhere
    code = ("import runpy, sys; ns = runpy.run_path(sys.argv[1]); "
            "print(ns['ai_python'](), ns['local_ai_unsupported'](), ns['python_rule']().start_file())")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(ROOT / "run.py")], cwd=tmp_path,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == [python_rule.ai_python(), str(python_rule.too_new()), python_rule.start_file()]


# --------------------------------------------------------------------------- /api/status

def test_status_has_the_setup_fields(client, monkeypatch):
    monkeypatch.setattr(sounds, "tagger_installed", lambda: True)
    s = client.get("/api/status").json()
    assert s["sounds"] is True and s["python"] == sys.version.split()[0]
    assert s["local_ai_too_new"] is python_rule.too_new() and s["local_ai_python"] == python_rule.ai_python()
    assert s["start_file"] == python_rule.start_file()
    for old in ("app", "version", "platform", "ytdlp", "ffmpeg", "js_runtime", "local_ai", "ocr", "model_cached",
                "engine", "claude_connector", "claude_ready", "describe_provider", "download_dir", "folder_ok"):
        assert old in s, old
    monkeypatch.setattr(sounds, "tagger_installed", lambda: False)
    assert client.get("/api/status").json()["sounds"] is False


def test_status_starts_no_program_and_sends_nothing(client, monkeypatch):
    """The page asks every 15 seconds while nothing runs: what takes long is looked up once, at the first ask."""
    assert client.get("/api/status").status_code == 200
    done = []

    def no_program(*args, **kwargs):
        done.append(("program", args))
        raise AssertionError("the status started a program")

    def no_connection(sock, address):
        done.append(("connection", address))
        raise AssertionError("the status connected somewhere")

    def no_request(*args, **kwargs):
        done.append(("request", args))
        raise AssertionError("the status sent a request")

    monkeypatch.setattr(subprocess, "Popen", no_program)
    monkeypatch.setattr(socket.socket, "connect", no_connection)
    monkeypatch.setattr(requests.Session, "send", no_request)
    for _ in range(3):
        assert client.get("/api/status").status_code == 200
    assert done == []


def test_status_answers_when_parts_of_the_setup_cant_be_looked_up(client, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("a broken install")

    for module, name in ((settings, "load"), (settings, "download_dir"), (server, "ytdlp_version"),
                         (server, "ffmpeg_path"), (server.ytdlp_utils, "js_runtime_available"),
                         (whisper_engine, "local_available"), (whisper_engine, "model_cached"),
                         (sounds, "tagger_installed"), (python_rule, "too_new"), (python_rule, "ai_python"),
                         (python_rule, "start_file"), (python_rule, "yet"), (vision, "ClaudeProvider"),
                         (server, "_has_module")):
        monkeypatch.setattr(module, name, broken)
    r = client.get("/api/status")
    assert r.status_code == 200
    s = r.json()
    assert s["folder_ok"] is False and s["download_dir"] == settings.DEFAULTS["download_dir"]
    assert s["local_ai"] is s["sounds"] is s["ffmpeg"] is s["claude_ready"] is s["local_ai_too_new"] is False
    assert s["local_ai_python"] == "3.14" and s["start_file"] and s["engine"] == "local"
    assert s["local_ai_yet"] == "yet"


# --------------------------------------------------------------------------- Check key: Gemini, OpenAI, Groq, YouTube

class Answer:
    """What requests.get gives back."""

    def __init__(self, status_code: int, body=None):
        self.status_code = status_code
        self._body = body
        self.text = body if isinstance(body, str) else "" if body is None else json.dumps(body)

    def json(self):
        if isinstance(self._body, (dict, list)):
            return self._body
        raise ValueError("not JSON")


@pytest.fixture
def web(monkeypatch):
    """requests.get as the companies would answer: set .answer to an Answer or an exception. .calls has each ask."""
    state = types.SimpleNamespace(answer=Answer(200, {}), calls=[])

    def get(url, **kwargs):
        state.calls.append({"url": url, **kwargs})
        if isinstance(state.answer, BaseException):
            raise state.answer
        return state.answer

    monkeypatch.setattr(requests, "get", get)
    return state


def check(client, which: str, key: str | None = None) -> dict:
    r = client.post("/api/check-key", json={"which": which} if key is None else {"which": which, "key": key},
                    headers=H)
    assert r.status_code == 200
    for made_up in (*KEYS, *([key.strip()] if key and key.strip() else [])):
        assert made_up not in r.text  # never sent back, not even in part of a message
    got = r.json()
    assert set(got) == {"ok", "message", "link", "refused", "blocked", "accepted"} and isinstance(got["ok"], bool)
    assert isinstance(got["refused"], bool) and not (got["ok"] and got["refused"])
    # blocked: Google knows the YouTube key, but its restrictions keep the app out, so it is refused too. accepted:
    # the key itself works, even when something else needs fixing first ("The key works, but ...")
    assert isinstance(got["blocked"], bool) and (got["refused"] or not got["blocked"])
    assert isinstance(got["accepted"], bool) and not (got["accepted"] and got["refused"])
    assert got["accepted"] or not got["ok"]
    assert got["message"][0].isupper() and got["message"].endswith(".")  # a whole sentence, shown as it is
    assert got["link"] is None or (set(got["link"]) == {"text", "url"} and got["link"]["url"].startswith("https://"))
    return got


def google(code: int, status: str, message: str, reason: str = "", errors: list | None = None) -> dict:
    """An error answer the way Google's APIs give it."""
    error: dict = {"code": code, "message": message, "status": status}
    if reason:
        error["details"] = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}]
    if errors is not None:
        error["errors"] = errors
    return {"error": error}


def openai(message: str, kind: str, code: str | None) -> dict:
    return {"error": {"message": message, "type": kind, "param": None, "code": code}}


AISTUDIO = "https://aistudio.google.com/apikey"
OPENAI_KEYS = "https://platform.openai.com/api-keys"
GROQ_KEYS = "https://console.groq.com/keys"
CREDENTIALS = "https://console.cloud.google.com/apis/credentials"
GEMINI_AGAIN = ("Google didn't accept this key. Copy the whole key again from aistudio.google.com/apikey (new keys "
                "start with AQ.), or make a new one there.")
UNBLOCKED = ("Google knows this key, but its restrictions block this app. In Google Cloud Console (APIs & Services > "
             "Credentials), open the key, set Application restrictions to None, and under API restrictions allow "
             "YouTube Data API v3. Changes take a few minutes to work.")
API_OFF = ("The YouTube Data API v3 isn't switched on for this key. In Google Cloud Console, enable \"YouTube Data API "
           "v3\" for the key's project.")

ANSWERS = [
    # which, the company's answer, ok, the message, the link's address
    ("gemini", Answer(200, {"name": "models/gemini-3.8-flash"}), True, "Works: Google accepted this key.", None),
    # Google's answer for a mistyped or cut-off AQ. key too: the advice fits both and blames no key type
    ("gemini", Answer(401, google(401, "UNAUTHENTICATED", "API keys are not supported by this API.",
                                  "ACCESS_TOKEN_TYPE_UNSUPPORTED")), False, GEMINI_AGAIN, AISTUDIO),
    ("gemini", Answer(400, google(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.",
                                  "API_KEY_INVALID")), False, GEMINI_AGAIN, AISTUDIO),
    ("gemini", Answer(403, google(403, "PERMISSION_DENIED", "Generative Language API has not been used in project "
                                  "123 before or it is disabled.", "SERVICE_DISABLED")), False, GEMINI_AGAIN,
     AISTUDIO),
    ("gemini", Answer(404, google(404, "NOT_FOUND", "models/gemini-9-ultra is not found for API version v1beta.")),
     False, 'The key works, but Google has no model called "gemini-9-ultra". Check the model name.', None),
    ("gemini", Answer(400, google(400, "FAILED_PRECONDITION", "User location is not supported for the API use.")),
     False, "Google doesn't offer Gemini in your country or region.", None),
    ("gemini", Answer(429, google(429, "RESOURCE_EXHAUSTED", "Resource has been exhausted.")), True,
     "The key works, but Google says it has hit a limit for now. Wait a minute, then check again.", None),
    ("gemini", Answer(503, google(503, "UNAVAILABLE", "The service is currently unavailable.")), False,
     "Google is having trouble right now, so the key couldn't be checked. Try again in a few minutes.", None),
    ("gemini", Answer(418, "I'm a teapot"), False,
     "Google answered with an error (418), so the key couldn't be checked. Try again later.", None),
    ("openai", Answer(200, {"object": "list", "data": []}), True,
     "Works: OpenAI accepted this key. Each use is paid from your account's credit.", None),
    # OpenAI quotes the key it got: the message never does
    ("openai", Answer(401, openai(f"Incorrect API key provided: {OPENAI_KEY}.", "invalid_request_error",
                                  "invalid_api_key")), False,
     "OpenAI didn't accept this key. Copy it again from platform.openai.com/api-keys. It starts with sk-.",
     OPENAI_KEYS),
    ("openai", Answer(401, openai("You have insufficient permissions for this operation. Missing scopes: "
                                  "api.model.read.", "invalid_request_error", None)), True,
     "OpenAI accepted this key, but its permissions are limited. If something fails, make a key with All "
     "permissions at platform.openai.com/api-keys.", OPENAI_KEYS),
    ("openai", Answer(403, openai("Country, region, or territory not supported", "request_forbidden",
                                  "unsupported_country_region_territory")), False,
     "OpenAI doesn't offer its service in your country or region.", None),
    ("openai", Answer(429, openai("You exceeded your current quota.", "insufficient_quota", "insufficient_quota")),
     False, "The key works, but your OpenAI account has no credit left. Add some at platform.openai.com (Billing), "
            "then check again.", None),
    ("openai", Answer(429, openai("Rate limit reached.", "requests", "rate_limit_exceeded")), True,
     "The key works, but OpenAI says it has hit a limit for now. Wait a minute, then check again.", None),
    ("openai", Answer(500, openai("The server had an error.", "server_error", None)), False,
     "OpenAI is having trouble right now, so the key couldn't be checked. Try again in a few minutes.", None),
    ("groq", Answer(200, {"object": "list", "data": []}), True, "Works: Groq accepted this key.", None),
    ("groq", Answer(401, openai("Invalid API Key", "invalid_request_error", "invalid_api_key")), False,
     "Groq didn't accept this key. Copy it again from console.groq.com/keys. It starts with gsk_.", GROQ_KEYS),
    ("groq", Answer(429, openai("Rate limit reached.", "requests", "rate_limit_exceeded")), True,
     "The key works, but Groq says it has hit a limit for now. Wait a minute, then check again.", None),
    ("groq", Answer(502, "<html>Bad gateway</html>"), False,
     "Groq is having trouble right now, so the key couldn't be checked. Try again in a few minutes.", None),
    ("youtube", Answer(200, {"kind": "youtube#i18nLanguageListResponse", "items": []}), True,
     "Works: YouTube accepted this key.", None),
    ("youtube", Answer(403, google(403, "", "The request cannot be completed because you have exceeded your quota.",
                                   errors=[{"reason": "quotaExceeded"}])), True,
     "The key works. Your YouTube API key has used up today's free quota. It resets at midnight Pacific time.",
     None),
    ("youtube", Answer(403, google(403, "PERMISSION_DENIED", "YouTube Data API v3 has not been used in project 123 "
                                   "before or it is disabled.", errors=[{"reason": "accessNotConfigured"}])), False,
     API_OFF, "https://console.cloud.google.com/apis/library/youtube.googleapis.com"),
    # Said by the detail alone too
    ("youtube", Answer(403, google(403, "PERMISSION_DENIED", "YouTube Data API v3 is disabled.", "SERVICE_DISABLED")),
     False, API_OFF, "https://console.cloud.google.com/apis/library/youtube.googleapis.com"),
    ("youtube", Answer(400, google(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.",
                                   errors=[{"reason": "badRequest"}])), False,
     "Google didn't accept this key. Copy it again from Google Cloud Console (APIs & Services > Credentials).",
     CREDENTIALS),
    ("youtube", Answer(400, google(400, "INVALID_ARGUMENT", "API key expired. Please renew the API key.",
                                   "API_KEY_INVALID", errors=[{"reason": "badRequest"}])), False,
     "Google didn't accept this key. Copy it again from Google Cloud Console (APIs & Services > Credentials).",
     CREDENTIALS),
    # Restrictions on the key keep the app out (Google Cloud Console suggests them for a new key): pasting the key
    # again can't help, changing them does
    ("youtube", Answer(403, google(403, "PERMISSION_DENIED", "Requests to this API are blocked.",
                                   "API_KEY_SERVICE_BLOCKED", errors=[{"reason": "forbidden"}])), False, UNBLOCKED,
     CREDENTIALS),
    ("youtube", Answer(403, google(403, "PERMISSION_DENIED", "Requests from referer <empty> are blocked.",
                                   "API_KEY_HTTP_REFERRER_BLOCKED", errors=[{"reason": "forbidden"}])), False,
     UNBLOCKED, CREDENTIALS),
    ("youtube", Answer(403, google(403, "PERMISSION_DENIED", "The provided API key has an IP address restriction. "
                                   "The originating IP address of the call (203.0.113.9) violates this restriction.",
                                   "API_KEY_IP_ADDRESS_BLOCKED", errors=[{"reason": "forbidden"}])), False,
     UNBLOCKED, CREDENTIALS),
    ("youtube", Answer(500, google(500, "", "Backend Error", errors=[{"reason": "backendError"}])), False,
     "YouTube is having trouble right now, so the key couldn't be checked. Try again in a few minutes.", None),
]


# The answers where the company turned the key itself down: the page remembers them for a saved key (it isn't
# ready until it's pasted again). An API that is off, a limit, no credit or a company in trouble say nothing about
# the key.
REFUSED = {server.KEY_REFUSED[which] for which in ("gemini", "openai", "groq", "youtube")}


@pytest.mark.parametrize("which, answer, ok, message, url", ANSWERS)
def test_check_key_says_what_the_company_answered(client, web, which, answer, ok, message, url):
    settings.save({"gemini_model": "gemini-9-ultra" if "gemini-9-ultra" in answer.text else "gemini-3.8-flash"})
    web.answer = answer
    got = check(client, which, KEY_FOR[which])
    assert (got["ok"], got["message"]) == (ok, message)
    assert (got["link"] or {}).get("url") == url
    assert got["blocked"] is (message == UNBLOCKED)
    assert got["refused"] is (message in REFUSED or message == UNBLOCKED)
    # The key itself works (the page then drops a "not accepted" mark it showed for it), though something else
    # may need fixing: the model name, the credit, the API switched off
    assert got["accepted"] is (ok or message.startswith("The key works") or message == API_OFF)
    assert len(web.calls) == 1


def test_the_refused_answers_are_the_ones_meant():
    assert GEMINI_AGAIN in REFUSED
    # Gemini's three ways of saying no, OpenAI's, Groq's and YouTube's two (a wrong key, an expired one)
    assert sum(message in REFUSED for _, _, _, message, _ in ANSWERS) == 7
    assert sum(message == UNBLOCKED for _, _, _, message, _ in ANSWERS) == 3


@pytest.mark.parametrize("which, company", [("gemini", "Google"), ("openai", "OpenAI"), ("groq", "Groq"),
                                            ("youtube", "YouTube")])
@pytest.mark.parametrize("problem, message", [
    (requests.Timeout(), "{} didn't answer in time. Check your internet connection, then try again."),
    (requests.ConnectionError(), "Couldn't reach {}. Check your internet connection, or the proxy in Settings > "
                                 "Advanced."),
    (requests.exceptions.ProxyError(), "Couldn't reach {}. Check your internet connection, or the proxy in Settings "
                                       "> Advanced."),
    (requests.exceptions.SSLError(), "Couldn't reach {}. Check your internet connection, or the proxy in Settings > "
                                     "Advanced."),
])
def test_check_key_when_the_company_cant_be_reached(client, web, which, company, problem, message):
    web.answer = type(problem)(f"HTTPSConnectionPool: Max retries exceeded with url: /v1?key={KEY_FOR[which]}")
    got = check(client, which, KEY_FOR[which])
    assert got == {"ok": False, "message": message.format(company), "link": None, "refused": False, "blocked": False,
                   "accepted": False}


@pytest.mark.parametrize("which, url, headers, params", [
    ("gemini", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash",
     {"x-goog-api-key": GEMINI_KEY}, None),
    ("openai", "https://api.openai.com/v1/models", {"Authorization": f"Bearer {OPENAI_KEY}"}, None),
    ("groq", "https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {GROQ_KEY}"}, None),
    ("youtube", "https://www.googleapis.com/youtube/v3/i18nLanguages", {}, {"part": "snippet", "key": YOUTUBE_KEY}),
])
def test_check_key_asks_for_something_free_through_the_proxy(client, web, which, url, headers, params):
    settings.save({"proxy": "http://127.0.0.1:3128", "gemini_model": "gemini-3.8-flash"})
    check(client, which, KEY_FOR[which])
    (call,) = web.calls
    assert call == {"url": url, "headers": headers, "params": params, "timeout": 15,
                    "proxies": {"http": "http://127.0.0.1:3128", "https": "http://127.0.0.1:3128"}}
    settings.save({"proxy": ""})
    check(client, which, KEY_FOR[which])
    assert web.calls[-1]["proxies"] is None


PASTE_FIRST = {"ok": False, "message": "Paste a key first.", "link": None, "refused": False, "blocked": False,
               "accepted": False}


def test_check_key_takes_the_typed_key_then_the_saved_one(client, web):
    assert check(client, "groq") == PASTE_FIRST
    assert check(client, "groq", "   ") == PASTE_FIRST
    assert web.calls == []  # nothing to ask about
    settings.save({"groq_api_key": GROQ_KEY})
    check(client, "groq")
    assert web.calls[-1]["headers"] == {"Authorization": f"Bearer {GROQ_KEY}"}
    check(client, "groq", f"  {OTHER_GROQ_KEY}\n")  # pasted with a space and a line break around it
    assert web.calls[-1]["headers"] == {"Authorization": f"Bearer {OTHER_GROQ_KEY}"}
    check(client, "groq", "")  # an empty box: the saved key
    assert web.calls[-1]["headers"] == {"Authorization": f"Bearer {GROQ_KEY}"}
    assert settings.load()["groq_api_key"] == GROQ_KEY  # checking never saves


def test_a_key_with_spaces_inside_isnt_sent(client, web):
    got = check(client, "gemini", "AQ.Ab8 made up\u201d")
    assert got["ok"] is False and got["message"] == ("That doesn't look like a key: it has spaces or other "
                                                     "characters keys don't have. Copy it again.")
    assert got["link"]["url"] == AISTUDIO and got["refused"] is True and web.calls == []


@pytest.mark.parametrize("body", [{"which": "bing"}, {"which": ""}, {"which": None}, {"which": ["gemini"]},
                                  {"which": "GEMINI"}, {"key": GEMINI_KEY}])
def test_check_key_refuses_a_key_it_doesnt_know(client, web, body):
    r = client.post("/api/check-key", json=body, headers=H)
    assert r.status_code == 400 and GEMINI_KEY not in r.text and web.calls == []


def test_check_key_needs_the_app_header(client, web):
    assert client.post("/api/check-key", json={"which": "gemini", "key": GEMINI_KEY}).status_code == 403
    assert web.calls == []


def test_something_going_wrong_inside_the_check_is_an_answer_too(client, web):
    web.answer = ValueError(f"unexpected, with {GEMINI_KEY} in it")
    assert check(client, "gemini", GEMINI_KEY) == {
        "ok": False, "link": None, "refused": False, "blocked": False, "accepted": False,
        "message": "The key couldn't be checked: something went wrong on this computer. Try again in a minute."}


def test_the_key_is_never_logged(client, web, caplog):
    caplog.set_level(logging.DEBUG)
    for which in ("gemini", "openai", "groq", "youtube"):
        for answer in (Answer(401, {"error": {"message": f"bad key {KEY_FOR[which]}"}}),
                       requests.ConnectionError(f"failed: ?key={KEY_FOR[which]}"), ValueError(KEY_FOR[which])):
            web.answer = answer
            check(client, which, KEY_FOR[which])
    for key in KEYS:
        assert key not in caplog.text
    log = applog.log_path()
    assert not log.exists() or not any(key in log.read_text(encoding="utf-8") for key in KEYS)


# --------------------------------------------------------------------------- Check key: Claude

class FakeModels:
    def __init__(self, outcome):
        self.outcome, self.asked = outcome, []

    def retrieve(self, model):
        self.asked.append(model)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return types.SimpleNamespace(id=model, display_name="Claude")


class FakeClaude:
    """Stands in for anthropic.Anthropic: what it was made with, and how models.retrieve answers."""

    made: list = []
    outcome = None
    signed_in = False  # an `ant auth login` sign-in on this computer
    broken_sign_in = False  # one the SDK can't read: it refuses to make a client without a key

    def __init__(self, **kwargs):
        if FakeClaude.broken_sign_in and not kwargs.get("api_key"):
            import anthropic

            raise anthropic.AnthropicError("the profile named in ANTHROPIC_PROFILE wasn't found")
        FakeClaude.made.append(self)
        self.kwargs = kwargs
        self.api_key = kwargs.get("api_key")
        self.auth_token = None
        self.credentials = object() if FakeClaude.signed_in and not self.api_key else None
        self.options = None
        self.models = FakeModels(FakeClaude.outcome)

    def with_options(self, **options):
        self.options = options
        return self


@pytest.fixture
def claude(monkeypatch):
    anthropic = pytest.importorskip("anthropic")
    FakeClaude.made, FakeClaude.outcome, FakeClaude.signed_in, FakeClaude.broken_sign_in = [], None, False, False
    monkeypatch.setattr(anthropic, "Anthropic", FakeClaude)
    return FakeClaude


def refusal(kind: str, code: int, body=None):
    import anthropic

    response = types.SimpleNamespace(request=None, status_code=code, headers={})
    return getattr(anthropic, kind)(f"refused {CLAUDE_KEY}", response=response, body=body)


def test_check_key_asks_claude_about_the_model_picked(client, claude):
    settings.save({"claude_model": "claude-sonnet-5-5", "proxy": "http://127.0.0.1:3128"})
    assert check(client, "claude", CLAUDE_KEY) == {
        "ok": True, "link": None, "refused": False, "blocked": False, "accepted": True,
        "message": "Works: Anthropic accepted this key. Each description is paid from your account's credit."}
    (made,) = claude.made
    assert made.kwargs["api_key"] == CLAUDE_KEY and "http_client" in made.kwargs  # the proxy from Settings
    assert made.options == {"timeout": 15, "max_retries": 0} and made.models.asked == ["claude-sonnet-5-5"]


def test_check_key_takes_the_saved_claude_key(client, claude):
    settings.save({"anthropic_api_key": CLAUDE_KEY})
    assert check(client, "claude")["ok"] is True
    assert claude.made[-1].kwargs["api_key"] == CLAUDE_KEY


def test_a_claude_sign_in_counts_when_there_is_no_key(client, claude):
    assert check(client, "claude") == PASTE_FIRST
    assert claude.made[-1].models.asked == []  # nothing to ask with
    claude.signed_in = True
    got = check(client, "claude")
    assert "api_key" not in claude.made[-1].kwargs and claude.made[-1].models.asked == ["claude-opus-5-5"]
    assert got == {"ok": True, "link": None, "refused": False, "blocked": False, "accepted": True,
                   "message": "Works: Anthropic accepted the sign-in on this computer, so no key is needed. Each "
                              "description is paid from your account's credit."}
    claude.outcome = refusal("AuthenticationError", 401)
    assert check(client, "claude") == {
        "ok": False, "link": {"text": "Open platform.claude.com", "url": "https://platform.claude.com/settings/keys"},
        "refused": True, "blocked": False, "accepted": False,
        "message": "Anthropic didn't accept the sign-in on this computer. Sign in again with Anthropic's tool, or "
                   "paste a key from platform.claude.com (Settings > API keys)."}


def test_a_sign_in_that_cant_be_read_needs_a_key(client, claude):
    claude.broken_sign_in = True
    assert check(client, "claude") == PASTE_FIRST
    assert check(client, "claude", CLAUDE_KEY)["ok"] is True  # a key needs no sign-in


CLAUDE_REFUSED = ("Anthropic didn't accept this key. Copy it again from platform.claude.com (Settings > API keys). "
                  "It starts with sk-ant-.")


@pytest.mark.parametrize("outcome, ok, message, url", [
    (lambda: refusal("AuthenticationError", 401), False, CLAUDE_REFUSED, "https://platform.claude.com/settings/keys"),
    (lambda: TypeError("Could not resolve authentication method"), False, CLAUDE_REFUSED,
     "https://platform.claude.com/settings/keys"),
    (lambda: refusal("PermissionDeniedError", 403), False,
     "The key works, but it can't use Claude Opus 5.5. Pick another Claude model.", None),
    (lambda: refusal("NotFoundError", 404), False,
     "The key works, but it can't use Claude Opus 5.5. Pick another Claude model.", None),
    (lambda: refusal("RateLimitError", 429), True,
     "The key works, but Anthropic says it has hit a limit for now. Wait a minute, then check again.", None),
    (lambda: refusal("PaymentRequiredError", 402), False,
     "The key works, but your Anthropic account is out of credit. Add some at platform.claude.com (Billing), then "
     "check again.", None),
    (lambda: refusal("APIStatusError", 400, {"error": {"type": "billing_error", "message": "No credit"}}), False,
     "The key works, but your Anthropic account is out of credit. Add some at platform.claude.com (Billing), then "
     "check again.", None),
    (lambda: refusal("InternalServerError", 500), False,
     "Anthropic is having trouble right now, so the key couldn't be checked. Try again in a few minutes.", None),
    (lambda: refusal("APIStatusError", 529, {"error": {"type": "overloaded_error"}}), False,
     "Anthropic is having trouble right now, so the key couldn't be checked. Try again in a few minutes.", None),
    (lambda: refusal("APIStatusError", 409), False,
     "Anthropic answered with an error (409), so the key couldn't be checked. Try again later.", None),
    (lambda: __import__("anthropic").APITimeoutError(request=None), False,
     "Anthropic didn't answer in time. Check your internet connection, then try again.", None),
    (lambda: __import__("anthropic").APIConnectionError(request=None), False,
     "Couldn't reach Anthropic. Check your internet connection, or the proxy in Settings > Advanced.", None),
])
def test_check_key_says_what_anthropic_answered(client, claude, outcome, ok, message, url):
    claude.outcome = outcome()
    got = check(client, "claude", CLAUDE_KEY)
    assert (got["ok"], got["message"], (got["link"] or {}).get("url")) == (ok, message, url)
    assert got["refused"] is (message == CLAUDE_REFUSED)  # only a key Anthropic turned down
    assert got["accepted"] is (ok or message.startswith("The key works"))  # a model it can't use, no credit
    assert got["blocked"] is False


def test_check_key_when_claude_cant_be_set_up(client, claude, monkeypatch):
    def unusable(self):
        raise ToolkitError("The proxy in Settings can't be used for Claude.",
                           "Use an address like http://host:port. SOCKS proxies don't work for the AI providers.")

    monkeypatch.setattr(vision.ClaudeProvider, "_client", unusable)
    assert check(client, "claude", CLAUDE_KEY) == {
        "ok": False, "link": None, "refused": False, "blocked": False, "accepted": False,
        "message": "The proxy in Settings can't be used for Claude. Use an address like http://host:port. SOCKS "
                   "proxies don't work for the AI providers."}


# --------------------------------------------------------------------------- two settings saved at the same time

def test_two_settings_saved_at_the_same_time_both_stick(monkeypatch):
    """Settings saves each change by itself, so two can arrive together: neither may undo the other."""
    settings.save({"proxy": ""})
    both_read = threading.Barrier(2)
    clean = settings._clean

    def slow_clean(key, value):
        try:  # wait for the other save to get this far: a save that read the settings first lost the other change
            both_read.wait(timeout=1)
        except threading.BrokenBarrierError:
            pass  # the other save waits for this one to finish, as it should
        return clean(key, value)

    monkeypatch.setattr(settings, "_clean", slow_clean)
    failed: list = []

    def save(update):
        try:
            settings.save(update)
        except Exception as exc:  # noqa: BLE001 - reported below
            failed.append(exc)

    savers = [threading.Thread(target=save, args=({"whisper_model": "base"},)),
              threading.Thread(target=save, args=({"describe_language": "Spanish"},))]
    for saver in savers:
        saver.start()
    for saver in savers:
        saver.join(10)
    assert not failed and not any(saver.is_alive() for saver in savers)
    stored = json.loads(settings.SETTINGS_FILE.read_text(encoding="utf-8"))
    assert stored["whisper_model"] == "base" and stored["describe_language"] == "Spanish"
    assert (settings.load()["whisper_model"], settings.load()["describe_language"]) == ("base", "Spanish")


def test_reading_the_settings_doesnt_wait_for_a_save(monkeypatch):
    settings.save({"proxy": ""})
    inside, finish = threading.Event(), threading.Event()
    clean = settings._clean

    def slow_clean(key, value):
        inside.set()
        finish.wait(5)
        return clean(key, value)

    monkeypatch.setattr(settings, "_clean", slow_clean)
    saver = threading.Thread(target=settings.save, args=({"whisper_model": "base"},))
    saver.start()
    try:
        assert inside.wait(5)
        read: list = []
        reader = threading.Thread(target=lambda: read.append(settings.load()))
        reader.start()
        reader.join(2)
        assert not reader.is_alive() and read[0]["whisper_model"] == "small"  # not saved yet, and no waiting
    finally:
        finish.set()
        saver.join(5)
    assert settings.load()["whisper_model"] == "base"


# --------------------------------------------------------------------------- the words

TOO_NEW = [
    ("win32", "AMD64", (3, 15, 0),
     "The free AI transcriber doesn't work with Python 3.15 yet. Quickest fix: use a free Groq key (Settings > AI "
     "transcription). Or install Python 3.14 from python.org, then close the black window and start the app again "
     "with Start-Windows: it switches over by itself."),
    # Not "yet" on an Intel Mac: the AI parts stopped at 3.13 there
    ("darwin", "x86_64", (3, 14, 2),
     "The free AI transcriber doesn't work with Python 3.14 on an Intel Mac. Quickest fix: use a free Groq key "
     "(Settings > AI transcription). Or install Python 3.13 from python.org, then close the black window and start "
     "the app again with Start-Mac: it switches over by itself."),
]


@pytest.mark.parametrize("system, machine, version, words", TOO_NEW)
def test_the_transcript_error_when_python_is_too_new(monkeypatch, system, machine, version, words):
    computer(monkeypatch, system, machine, version)
    monkeypatch.setattr(whisper_engine, "local_available", lambda: False)
    with pytest.raises(ToolkitError) as caught:
        whisper_engine.transcribe("clip.mp4")
    assert f"{caught.value} {caught.value.hint}" == words


def test_the_transcript_error_when_the_install_failed(monkeypatch):
    computer(monkeypatch, "darwin", "arm64", (3, 14, 0))
    monkeypatch.setattr(whisper_engine, "local_available", lambda: False)
    with pytest.raises(ToolkitError) as caught:
        whisper_engine.transcribe("clip.mp4")
    assert str(caught.value) == "The free on-computer AI transcriber isn't installed."
    assert caught.value.hint == ("Close the black window, then start the app again with Start-Mac so it can finish "
                                 "installing (if it can't, the black window says why). Meanwhile you can add a free "
                                 "Groq API key in Settings > AI transcription.")


def test_run_py_says_the_same_when_python_is_too_new(monkeypatch, capsys):
    computer(monkeypatch, "win32", "AMD64", (3, 15, 0))
    run.say_python_too_new([run.NEEDS_ONNXRUNTIME["ai"]])
    out = " ".join(capsys.readouterr().out.split())
    assert out == f"({TOO_NEW[0][3]})"


def test_the_settings_card_is_called_describe_video():
    assert vision.SETTINGS_HINT == "Settings > Describe video."
    assert "Settings > Describe video." in vision._no_claude_key().hint
    for path in (*sorted((ROOT / "toolkit").glob("*.py")), ROOT / "run.py", ROOT / "README.md"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"Settings (>|→) Video descriptions", text), path.name
    # The folder on disk keeps its name: the descriptions people saved are in it
    assert describe.OUTPUT_FOLDER == "Video descriptions"


def test_googles_answer_for_an_aq_key_gives_the_same_advice_in_jobs_and_check_key():
    r = Answer(401, google(401, "UNAUTHENTICATED", "API keys are not supported by this API.",
                           "ACCESS_TOKEN_TYPE_UNSUPPORTED"))
    with pytest.raises(ToolkitError) as caught:
        vision._raise_for(r, "Gemini", "gemini-3.8-flash", "key hint")
    assert str(caught.value) == "Google didn't accept this Gemini key."
    assert caught.value.hint == ("Copy the whole key again from aistudio.google.com/apikey (new keys start with AQ.), "
                                 "or make a new one there. Then paste it in Settings > Describe video.")
    assert server.KEY_REFUSED["gemini"] == GEMINI_AGAIN


# --------------------------------------------------------------------------- youtube_api's messages, shared

@pytest.mark.parametrize("body, kind", [
    (google(403, "", "quota", errors=[{"reason": "quotaExceeded"}]), "quota"),
    (google(403, "", "daily", errors=[{"reason": "dailyLimitExceeded"}]), "quota"),
    (google(400, "", "API key not valid. Please pass a valid API key.", errors=[{"reason": "badRequest"}]), "key"),
    (google(400, "", "Bad request", errors=[{"reason": "keyInvalid"}]), "key"),
    (google(403, "", "YouTube Data API v3 has not been used in project 1 before or it is disabled.",
            errors=[{"reason": "accessNotConfigured"}]), "off"),
    (google(403, "PERMISSION_DENIED", "YouTube Data API v3 is disabled.", "SERVICE_DISABLED"), "off"),
    (google(400, "INVALID_ARGUMENT", "API key expired. Please renew the API key.", "API_KEY_INVALID"), "key"),
    # The key's own restrictions keep the app out, by Google's reason or, failing that, by its words
    (google(403, "PERMISSION_DENIED", "Requests from referer <empty> are blocked.", "API_KEY_HTTP_REFERRER_BLOCKED",
            errors=[{"reason": "forbidden"}]), "blocked"),
    (google(403, "PERMISSION_DENIED", "odd", "API_KEY_IP_ADDRESS_BLOCKED"), "blocked"),
    (google(403, "PERMISSION_DENIED", "odd", "API_KEY_ANDROID_APP_BLOCKED"), "blocked"),
    (google(403, "PERMISSION_DENIED", "odd", "API_KEY_IOS_APP_BLOCKED"), "blocked"),
    (google(403, "PERMISSION_DENIED", "Requests to this API youtube method youtube.api.v3.V3DataChannelService.List "
            "are blocked.", "API_KEY_SERVICE_BLOCKED"), "blocked"),
    (google(403, "", "Requests from this Android client application <empty> are blocked.",
            errors=[{"reason": "forbidden"}]), "blocked"),
    (google(403, "", "The provided API key has an IP address restriction. The originating IP address of the call "
            "(203.0.113.9) violates this restriction.", errors=[{"reason": "forbidden"}]), "blocked"),
    (google(500, "", "Backend Error", errors=[{"reason": "backendError"}]), ""),
    (google(403, "", "odd", errors={"reason": "quotaExceeded"}), ""),  # not a list
    (google(403, "", "odd", errors=["quotaExceeded"]), ""),  # not a dict
    ({"error": "a plain text error"}, ""),
    ([1, 2], ""),
    ("<html>Service unavailable</html>", ""),
])
def test_what_a_youtube_api_error_means(body, kind):
    assert youtube_api.error_kind(Answer(403, body))[0] == kind


@pytest.mark.parametrize("code, body, error, message, hint", [
    (403, google(403, "", "quota", errors=[{"reason": "quotaExceeded"}]), ToolkitError,
     "Your YouTube API key has used up today's free quota.", "It resets at midnight Pacific time."),
    (400, google(400, "", "API key not valid. Please pass a valid API key.", errors=[{"reason": "badRequest"}]),
     ToolkitError, "The YouTube API key isn't valid.", "Check it in Settings > YouTube API key."),
    (403, google(403, "", "has not been used in project 1", errors=[{"reason": "accessNotConfigured"}]),
     ToolkitError, "The YouTube Data API v3 isn't switched on for this key.",
     "In Google Cloud Console, enable \"YouTube Data API v3\" for the key's project."),
    (403, google(403, "PERMISSION_DENIED", "Requests from referer <empty> are blocked.",
                 "API_KEY_HTTP_REFERRER_BLOCKED", errors=[{"reason": "forbidden"}]), ToolkitError,
     "Your YouTube API key's restrictions block this app.",
     "In Google Cloud Console (APIs & Services > Credentials), open the key, set Application restrictions to None, "
     "and under API restrictions allow YouTube Data API v3. Changes take a few minutes to work."),
    (404, google(404, "", "Channel not found", errors=[{"reason": "channelNotFound"}]), youtube_api.ApiNotFound,
     "YouTube API: not found (Channel not found)", None),
    (500, google(500, "", "Backend Error", errors=[{"reason": "backendError"}]), ToolkitError,
     "The YouTube API is having trouble right now.", "Try again in a few minutes."),
    (409, google(409, "", "Odd conflict.", errors=[{"reason": "conflict"}]), ToolkitError,
     "The YouTube API answered with an error (Odd conflict).", None),
])
def test_youtube_api_messages_say_what_went_wrong_and_the_fix(monkeypatch, code, body, error, message, hint):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: Answer(code, body))
    with pytest.raises(error) as caught:
        youtube_api._get("channels", {"part": "snippet"}, YOUTUBE_KEY)
    assert (str(caught.value), caught.value.hint) == (message, hint)


@pytest.mark.parametrize("problem, message, hint", [
    (requests.Timeout, youtube_api.NO_ANSWER, "Check your internet connection, then try again."),
    (requests.ConnectionError, youtube_api.UNREACHABLE,
     "Check your internet connection, or the proxy in Settings > Advanced."),
    (requests.exceptions.ProxyError, youtube_api.UNREACHABLE,
     "Check your internet connection, or the proxy in Settings > Advanced."),
    (requests.exceptions.SSLError, youtube_api.UNREACHABLE,
     "Check your internet connection, or the proxy in Settings > Advanced."),
])
def test_the_youtube_key_never_shows_when_the_api_cant_be_reached(monkeypatch, fake_job, problem, message, hint):
    """requests' error text holds the address it asked for, key and all; Analytics shows the message in a note."""
    def fail(url, params=None, **kwargs):
        raise problem("HTTPSConnectionPool(host='www.googleapis.com', port=443): Max retries exceeded with url: "
                      f"/youtube/v3/channels?part=snippet&forHandle=%40SomeChannel&key={(params or {}).get('key')}")

    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(ToolkitError) as caught:
        youtube_api._get("channels", {"part": "snippet"}, YOUTUBE_KEY)
    assert (str(caught.value), caught.value.hint) == (message, hint)
    settings.save({"youtube_api_key": YOUTUBE_KEY})
    monkeypatch.setattr(analytics, "extract", lambda url, extra=None, download=False: {
        "channel": "Some Channel", "entries": [{"id": "abcdefghijk", "view_count": 5}]})
    r = analytics.run(fake_job("https://www.youtube.com/@SomeChannel"))
    # What went wrong, without blaming the key (it may well be fine), then how to fix it
    assert r["notes"][0] == f"{message.rstrip('.')}, so the normal scan was used. {hint}"
    assert YOUTUBE_KEY not in json.dumps(r)


# --------------------------------------------------------------------------- Describe video's notes

@pytest.mark.parametrize("too_new", [True, False])
def test_describe_says_what_gets_the_sound_labels_and_the_text_reader(monkeypatch, fake_job, too_new):
    """Both are missing. On a Python that's too new for them, starting again can't install them: only another Python
    helps, as Settings says too. Otherwise their install didn't finish, and starting again tries it again."""
    computer(monkeypatch, "win32", "AMD64", (3, 15, 0) if too_new else (3, 14, 0))
    monkeypatch.setattr(sounds, "tagger_installed", lambda: False)
    monkeypatch.setattr(sounds, "analyse", lambda path, duration, job, span, tag: {"sounds": [], "tagged": False})
    notes: list[str] = []
    assert describe._measure_sounds(fake_job(), "clip.mp4", 8.0, notes) == ([], False)
    assert describe._read_on_screen_text(fake_job(), [], "standard", 8.0, True, notes) is None  # no AI picked
    switch = ("install Python 3.14 from python.org, then close the black window and start the app again with "
              "Start-Windows: it switches over by itself.")
    assert notes == ([
        f"Music and sound effects weren't identified: the sound labels don't work with Python 3.15 yet. To get them, "
        f"{switch} Silences and sudden loud sounds were still measured.",
        f"On-screen text wasn't read: the text reader doesn't work with Python 3.15 yet. To get it, {switch}",
    ] if too_new else [
        "Music and sound effects weren't identified because the local AI add-on isn't installed (restart the app so "
        "it can finish installing). Silences and sudden loud sounds were still measured.",
        "On-screen text wasn't read: the text reader isn't installed on this computer. Running the Start file again "
        "tries to install it (if it can't, the Start window says why).",
    ])


# --------------------------------------------------------------------------- run.py: when to switch Python

@pytest.fixture
def switch(tmp_path, monkeypatch):
    """Everything that makes run.py ask for a switch: a current Start file ran it from the app's own .venv, made with
    Python 3.15 on Windows, the AI parts aren't installed, and the Start file would now find Python 3.14."""
    computer(monkeypatch, "win32", "AMD64", (3, 15, 0))
    monkeypatch.setattr(run, "DATA", tmp_path / "data")
    monkeypatch.setattr(run.sys, "argv", ["run.py"])
    monkeypatch.setenv(run.CAN_REBUILD, "1")
    monkeypatch.setattr(run, "own_environment", lambda: True)
    monkeypatch.setattr(run, "installed", lambda module: False)
    found = types.SimpleNamespace(version="3.14", asked=0)

    def start_file_python():
        found.asked += 1
        return found.version

    monkeypatch.setattr(run, "start_file_python", start_file_python)
    return found


def test_switches_once_when_everything_holds(switch, monkeypatch):
    monkeypatch.setattr(run, "venv_stamp", lambda: "1765270000000000001")
    assert run.python_to_switch_to() == "3.14"
    assert json.loads(run.switch_file().read_text(encoding="utf-8")) == {"from": "3.15", "to": "3.14",
                                                                         "venv": "1765270000000000001"}
    # If the Start file ends up with Python 3.15 again (in the new .venv), the app starts as usual: no going round
    # in circles
    monkeypatch.setattr(run, "venv_stamp", lambda: "1765270000000000002")
    assert run.python_to_switch_to() is None


def test_asks_again_while_the_venv_that_asked_is_still_there(switch, monkeypatch):
    """The Start file couldn't move the .venv away (another window still ran the app from it, say), so the app
    started from it as before. The switch never happened: the next start asks again."""
    monkeypatch.setattr(run, "venv_stamp", lambda: "1765270000000000001")
    assert run.python_to_switch_to() == "3.14"
    assert run.python_to_switch_to() == "3.14"
    assert switch.asked == 2


def test_a_note_that_doesnt_name_its_venv_stops_the_switch(switch, monkeypatch):
    # A .venv whose pyvenv.cfg can't be read can't be told apart from a new one: no going round in circles
    run.DATA.mkdir(parents=True)
    for note, stamp in (({"from": "3.15", "to": "3.14"}, "1765270000000000001"),
                        ({"from": "3.15", "to": "3.14", "venv": None}, None)):
        run.switch_file().write_text(json.dumps(note), encoding="utf-8")
        monkeypatch.setattr(run, "venv_stamp", lambda stamp=stamp: stamp)
        assert run.python_to_switch_to() is None
    assert switch.asked == 0


def test_the_venv_is_told_apart_by_its_pyvenv_cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(run.sys, "prefix", str(tmp_path))
    assert run.venv_stamp() is None  # nothing to tell it by
    cfg = tmp_path / "pyvenv.cfg"
    cfg.write_text("home = /usr/bin\n", encoding="utf-8")
    assert run.venv_stamp() == str(cfg.stat().st_mtime_ns)
    os.utime(cfg, ns=(1_000_000_000, 1_000_000_000))  # a new .venv writes it again
    assert run.venv_stamp() == "1000000000"


def test_switches_again_for_another_too_new_python(switch):
    run.DATA.mkdir(parents=True)
    run.switch_file().write_text(json.dumps({"from": "3.16", "to": "3.14"}), encoding="utf-8")
    assert run.python_to_switch_to() == "3.14"


def test_a_python_that_works_needs_no_switch_and_clears_the_note(switch, monkeypatch):
    run.DATA.mkdir(parents=True)
    run.switch_file().write_text(json.dumps({"from": "3.15", "to": "3.14"}), encoding="utf-8")
    computer(monkeypatch, "win32", "AMD64", (3, 14, 0))
    assert run.python_to_switch_to() is None
    assert not run.switch_file().exists() and switch.asked == 0


@pytest.mark.parametrize("change", ["--skip-install", "not from a Start file", "the Start file's second run",
                                    "not the app's own .venv", "the AI parts are installed", "no other Python",
                                    "the other Python is too new as well", "the other Python is too old"])
def test_no_switch_unless_everything_holds(switch, monkeypatch, change):
    if change == "--skip-install":
        monkeypatch.setattr(run.sys, "argv", ["run.py", "--no-browser", "--skip-install"])
    elif change == "not from a Start file":  # by hand, or by a Start file from before this version
        monkeypatch.delenv(run.CAN_REBUILD)
    elif change == "the Start file's second run":
        monkeypatch.setenv(run.CAN_REBUILD, "")
    elif change == "not the app's own .venv":
        monkeypatch.setattr(run, "own_environment", lambda: False)
    elif change == "the AI parts are installed":  # newer packages came out for this Python
        monkeypatch.setattr(run, "installed", lambda module: True)
    elif change == "no other Python":
        switch.version = None
    elif change == "the other Python is too new as well":
        switch.version = "3.16"
    else:
        switch.version = "3.10"
    assert run.python_to_switch_to() is None
    assert not run.switch_file().exists()


def test_on_an_intel_mac_only_python_3_13_counts(switch, monkeypatch):
    computer(monkeypatch, "darwin", "x86_64", (3, 14, 0))
    switch.version = "3.14"  # the Python start.sh would take: too new there as well
    assert run.python_to_switch_to() is None
    switch.version = "3.13"
    assert run.python_to_switch_to() == "3.13"


def test_no_switch_when_the_note_cant_be_kept(switch):
    run.DATA.write_text("a file where the data folder should be")  # without the note, a switch could loop
    assert run.python_to_switch_to() is None


def test_main_asks_the_start_file_to_switch_before_installing_anything(switch, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(run, "take_lock", lambda: True)
    monkeypatch.setattr(run, "quick_edit_off", lambda: None)
    monkeypatch.setattr(run, "ensure_installed", lambda: pytest.fail("nothing goes into a .venv about to go"))
    assert run.main() == run.SWITCH_PYTHON == 75
    assert " ".join(capsys.readouterr().out.split()) == (
        "Python 3.14 is installed on this computer now. Switching the app over to it, so the free AI transcriber "
        "can be installed. This takes a few minutes.")


def test_main_starts_as_usual_without_a_switch(switch, monkeypatch):
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delenv(run.CAN_REBUILD)
    monkeypatch.setattr(run, "take_lock", lambda: True)
    monkeypatch.setattr(run, "quick_edit_off", lambda: None)
    monkeypatch.setattr(run, "ensure_installed", lambda: False)  # stops main() right after the check
    assert run.main() == 1 and switch.asked == 0


BOTH = [run.NEEDS_ONNXRUNTIME["ai"], run.NEEDS_ONNXRUNTIME["ocr"]]
PENDING = ("(The free AI transcriber and the on-screen text reader don't work with Python 3.15 yet. Python 3.14 is "
           "installed, but the app couldn't switch over to it just now, as the lines above say. It tries again the "
           "next time the app starts. Meanwhile you can use a free Groq key (Settings > AI transcription).)")


@pytest.mark.parametrize("variable", [None, ""])  # Start-Windows.bat clears it, start.sh sets it to nothing
def test_right_after_a_switch_failed_run_py_doesnt_ask_for_the_python_thats_there(switch, monkeypatch, capsys,
                                                                                 variable):
    """The Start file couldn't move the .venv (a program still used a file in it) or make the new one, said so, and
    started run.py again in the same window: Python 3.14 is installed, so that's not what it asks for."""
    monkeypatch.setattr(run, "venv_stamp", lambda: "1765270000000000001")
    assert run.python_to_switch_to() == "3.14"
    if variable is None:
        monkeypatch.delenv(run.CAN_REBUILD)
    else:
        monkeypatch.setenv(run.CAN_REBUILD, variable)
    assert run.python_to_switch_to() is None and run.switch_pending() == "3.14"
    run.say_python_too_new(BOTH)
    assert " ".join(capsys.readouterr().out.split()) == PENDING
    run.say_python_too_new([run.NEEDS_ONNXRUNTIME["ocr"]])  # no Groq for the text reader
    assert " ".join(capsys.readouterr().out.split()) == (
        "(The on-screen text reader doesn't work with Python 3.15 yet. Python 3.14 is installed, but the app "
        "couldn't switch over to it just now, as the lines above say. It tries again the next time the app starts.)")


def test_otherwise_run_py_says_which_python_to_install(switch, monkeypatch, capsys):
    monkeypatch.setattr(run, "venv_stamp", lambda: "1765270000000000001")
    assert run.python_to_switch_to() == "3.14"
    for change in ("a new start from the Start file", "a new .venv"):
        if change == "a new .venv":  # made with Python 3.15 again: the switch did happen
            monkeypatch.delenv(run.CAN_REBUILD)
            monkeypatch.setattr(run, "venv_stamp", lambda: "1765270000000000002")
        assert run.switch_pending() is None
        run.say_python_too_new(BOTH)
        out = " ".join(capsys.readouterr().out.split())
        assert "couldn't switch" not in out and "install Python 3.14 from python.org" in out


def test_run_py_leaves_out_yet_on_an_intel_mac(monkeypatch, capsys):
    computer(monkeypatch, "darwin", "x86_64", (3, 14, 0))
    run.say_python_too_new([run.NEEDS_ONNXRUNTIME["ocr"]])
    assert " ".join(capsys.readouterr().out.split()) == (
        "(The on-screen text reader doesn't work with Python 3.14 on an Intel Mac. To get it, install Python 3.13 "
        "from python.org, then close the black window and start the app again with Start-Mac: it switches over by "
        "itself.)")


def test_installing_doesnt_say_it_happens_only_once():
    """It happens again after an update of the app and after a switch to another Python."""
    source = (ROOT / "run.py").read_text(encoding="utf-8")
    assert "only happens once" not in source
    assert 'say("Installing the app\'s components. This needs internet and takes a few minutes...")' in source


def test_the_windows_search_is_the_start_files(monkeypatch):
    asked = []
    answers = {"-3.13": (-1610612730, b""), "-3.12": (1, b""), "-3.14": (0, b"3.14\r\n"), "-3.11": (0, b"3.11\r\n")}

    def fake_run(command, **kwargs):
        asked.append((command, kwargs))
        code, out = answers[command[1]]
        return subprocess.CompletedProcess(command, code, out, b"")

    monkeypatch.setattr(run.shutil, "which", lambda name: r"C:\Windows\py.exe" if name == "py" else None)
    monkeypatch.setattr(run.subprocess, "run", fake_run)
    assert run.start_file_python(windows=True) == "3.14"
    # In the bat's order, and only an exit code of exactly 0 counts (the install manager's -1610612730 doesn't)
    assert [command[1] for command, _ in asked] == [f"-{v}" for v in python_rule.START_FILE_VERSIONS][:3]
    for command, kwargs in asked:
        assert command[0] == r"C:\Windows\py.exe" and command[2] == "-c"
        assert kwargs["stdin"] is subprocess.DEVNULL and kwargs["env"]["PYTHON_MANAGER_AUTOMATIC_INSTALL"] == "false"
        assert kwargs["timeout"]
    monkeypatch.setattr(run.shutil, "which", lambda name: None)  # no py launcher: the bat finds none of them either
    asked.clear()
    assert run.start_file_python(windows=True) is None and asked == []


def test_the_mac_and_linux_search_is_the_start_files(monkeypatch):
    on_path = {"python3.12": "/usr/bin/python3.12", "python3.14": "/opt/bin/python3.14",
               "python3.11": "/usr/bin/python3.11"}
    asked = []

    def fake_run(command, **kwargs):
        asked.append(command)
        if command[0].endswith("3.12"):  # on the PATH, but it doesn't run: start.sh goes on to the next one
            return subprocess.CompletedProcess(command, 1, b"", b"")
        return subprocess.CompletedProcess(command, 0, b"3.14\n", b"")

    monkeypatch.setattr(run.shutil, "which", on_path.get)
    monkeypatch.setattr(run.subprocess, "run", fake_run)
    assert run.start_file_python(windows=False) == "3.14"
    assert [command[0] for command in asked] == ["/usr/bin/python3.12", "/opt/bin/python3.14"]
    assert "sys.version_info >= (3, 11)" in asked[0][2]  # start.sh skips an older one the same way
    assert "import venv, ensurepip" in asked[0][2]  # and, first, one that can't make the environment

    def troubled(command, **kwargs):
        if command[0].endswith("3.12"):
            raise subprocess.TimeoutExpired(command, 60)
        if command[0].endswith("3.14"):
            raise OSError("can't be run")
        return subprocess.CompletedProcess(command, 0, b"", b"")  # printed nothing: the version asked for

    monkeypatch.setattr(run.subprocess, "run", troubled)
    assert run.start_file_python(windows=False) == "3.11"


def test_own_environment_is_the_venv_next_to_run_py(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "ROOT", tmp_path)
    assert run.own_environment() is False  # no .venv here
    try:
        (tmp_path / ".venv").symlink_to(sys.prefix, target_is_directory=True)
    except OSError:
        pytest.skip("can't make a link here")
    assert run.own_environment() is True  # as if the Python running the tests were the app's .venv


# --------------------------------------------------------------------------- the Start files

def test_the_bat_makes_the_venv_again_when_run_py_asks():
    raw = (ROOT / "Start-Windows.bat").read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n") and raw.endswith(b"\r\n")  # cmd.exe misreads labels otherwise
    code = [line.strip() for line in raw.decode("ascii").splitlines()
            if line.strip() and not line.strip().lower().startswith("rem ")]
    run_line = code.index('"%VPY%" "%~dp0run.py" %*')
    # Set before the first run, whether the .venv is there or made now
    assert code.count('set "SOCIAL_TOOLKIT_CAN_REBUILD=1"') == 1
    assert code.index('set "SOCIAL_TOOLKIT_CAN_REBUILD=1"') < code.index('if exist "%VPY%" goto run')
    assert code[run_line + 3] == f'if "%ERRORLEVEL%"=="{run.SWITCH_PYTHON}" goto switch_python'
    assert code.index('set "OLDVENV="') < code.index('if exist "%VPY%" goto run')  # no old copy to begin with
    assert code[code.index(":switch_python") + 1:][:8] == [
        "if not defined SOCIAL_TOOLKIT_CAN_REBUILD goto failed",  # asked once at most
        'set "SOCIAL_TOOLKIT_CAN_REBUILD="',
        # Old copies from earlier switches go, quietly; one that can't be deleted only keeps its name
        'for /d %%D in ("%~dp0.venv-old*") do rmdir /s /q "%%~fD" 2>nul',
        'set "OLDVENV=.venv-old"',
        'if exist "%~dp0%OLDVENV%" set "OLDVENV=.venv-old-%RANDOM%"',
        'ren "%~dp0.venv" %OLDVENV% 2>nul',  # all at once or not at all: never half deleted
        'if exist "%~dp0.venv" goto switch_later',  # its exit code isn't trusted: the folder is looked at
        "goto find_python"]
    # Still in use: said in plain words, and the app starts as before. The Claude app keeps the app's own Python
    # running while it is open (once Social Toolkit was added to it), and closing its window isn't enough.
    later = code[code.index(":switch_later") + 1:]
    assert later[:6] == [
        'set "OLDVENV="',
        "echo   Couldn't switch the app over now: its files are in use (by another Social Toolkit window, or by Claude?).",
        "echo   It starts as before. To switch, close every Social Toolkit window, then start the app again.",
        "echo   If you added Social Toolkit to Claude, quit Claude first: right-click its icon near the clock, then Quit.",
        "echo.", "goto run"]
    # The same when the .venv folder has to be deleted by hand
    assert code[code.index(":failed") + 1:][:4] == [
        "echo.", "echo   The app stopped with an error (see the messages above).",
        'echo   If this keeps happening, delete the ".venv" folder next to this file and try again.',
        "echo   (If you added Social Toolkit to Claude, quit Claude first: right-click its icon near the clock, then "
        "Quit.)"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    venv = next(line for line in readme.splitlines() if line.startswith("| The app won't start after updating Python"))
    assert venv.endswith("| If you added Social Toolkit to Claude, quit Claude first (on Windows, right-click Claude's "
                         "icon near the clock and choose **Quit**): it keeps files in that folder in use. Then delete "
                         "the `.venv` folder inside `social-toolkit` and start again. |")
    switch = next(line for line in readme.splitlines() if line.startswith("| AI transcription won't install or start"))
    assert switch.endswith("It switches over to that Python by itself. On Windows, if you added Social Toolkit to "
                           "Claude, quit Claude first: it keeps the app's files in use, and then the switch has to "
                           "wait. |")
    # The old copy is kept until the new environment is made, then deleted; not "First-time setup" after a switch
    made = code[code.index(":make_venv") + 1:]
    assert made[:7] == [
        "if defined OLDVENV echo   Setting up again: creating a new private Python environment...",
        "if not defined OLDVENV echo   First-time setup: creating a private Python environment...",
        """%PYCMD% -c "import sys; print('  Using Python', sys.version.split()[0])" <nul""",
        '%PYCMD% -m venv "%~dp0.venv" || goto venv_failed',
        'if defined OLDVENV rmdir /s /q "%~dp0%OLDVENV%" 2>nul', 'set "OLDVENV="', ":run"]
    # ... or put back when the new one can't be made (or no Python is found), and the app starts as before
    assert code[code.index(":no_python") + 1] == "if defined OLDVENV goto put_back"
    failed = code[code.index(":venv_failed") + 1:]
    assert failed[:2] == ['if exist "%~dp0.venv" rmdir /s /q "%~dp0.venv" 2>nul', "if defined OLDVENV goto put_back"]
    assert code[code.index(":put_back") + 1:][:7] == [
        'if not exist "%~dp0.venv" ren "%~dp0%OLDVENV%" .venv 2>nul', 'set "OLDVENV="',
        'if not exist "%VPY%" goto venv_failed', "echo.",
        "echo   Couldn't switch the app over now. It starts as before, with the Python it used until now.",
        "echo.", "goto run"]
    # Back to the search run.py mirrors, from its start
    search = code[code.index(":find_python") + 1:]
    assert search[:2] == ['set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"', 'set "PYCMD="']
    versions = re.fullmatch(r"for %%V in \(([\d. ]+)\) do if not defined PYCMD \(", search[2]).group(1).split()
    assert tuple(versions) == python_rule.START_FILE_VERSIONS
    assert search[3] == 'py -%%V -c "import sys" <nul >nul 2>&1 && set "PYCMD=py -%%V"'
    # Only the app's own environment and its old copies are ever deleted or moved
    assert [line for line in code if "rmdir" in line or "ren " in line.lower()] == [
        'if defined OLDVENV rmdir /s /q "%~dp0%OLDVENV%" 2>nul',
        'for /d %%D in ("%~dp0.venv-old*") do rmdir /s /q "%%~fD" 2>nul', 'ren "%~dp0.venv" %OLDVENV% 2>nul',
        'if exist "%~dp0.venv" rmdir /s /q "%~dp0.venv" 2>nul',
        'if not exist "%~dp0.venv" ren "%~dp0%OLDVENV%" .venv 2>nul']
    assert not any(re.search(r"\bif\s+(not\s+)?errorlevel\b", line, re.I) for line in code)  # exit code 0 only


def test_start_sh_and_start_mac_make_the_venv_again_when_run_py_asks():
    sh = (ROOT / "start.sh").read_bytes()
    assert (ROOT / "Start-Mac.command").read_bytes() == sh and b"\r" not in sh
    text = sh.decode("utf-8")
    search = re.search(r"for candidate in ((?:python3\.\d+ )+)", text).group(1).split()
    assert search == [f"python{v}" for v in python_rule.START_FILE_VERSIONS]
    assert 'SOCIAL_TOOLKIT_CAN_REBUILD=$can_rebuild .venv/bin/python run.py "$@"' in text
    assert f'if [ $status -ne {run.SWITCH_PYTHON} ] || [ -z "$can_rebuild" ]; then' in text
    # First a Python that can also make the environment (Debian and Ubuntu need python3.X-venv for that)
    assert 'for check in "import sys, venv, ensurepip" "import sys"; do' in text
    # Moved aside, which works all at once or not at all, and deleted once the new one is made, quietly: only the
    # app's own environment and its old copies
    assert [line.strip() for line in text.splitlines() if re.match(r"\s*(rm|mv)\b", line)] == [
        "rm -rf .venv 2>/dev/null", 'rm -rf "$old" 2>/dev/null', "rm -rf .venv-old* 2>/dev/null"]
    assert "  if ! mv .venv \"$old\" 2>/dev/null; then\n" in text
    assert '  if [ -e .venv ] || [ -L .venv ] || ! mv "$old" .venv 2>/dev/null; then\n' in text  # put back
    if os.name != "nt":
        assert os.access(ROOT / "start.sh", os.X_OK) and os.access(ROOT / "Start-Mac.command", os.X_OK)


# A stand-in for run.py: it ends with the exit codes listed in codes.txt, one per run, and notes each run in
# runs.txt: the variable the Start file set, and whether this .venv ran it before.
STAND_IN = """import os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "codes.txt")) as f:
    codes = f.read().split()
with open(os.path.join(here, "codes.txt"), "w") as f:
    f.write(" ".join(codes[1:]))
mark = os.path.join(sys.prefix, "ran-here-before")
with open(os.path.join(here, "runs.txt"), "a") as f:
    f.write("%r %s %s\\n" % (os.environ.get("SOCIAL_TOOLKIT_CAN_REBUILD"), os.path.exists(mark), sys.prefix))
open(mark, "w").close()
sys.exit(int(codes[0]))
"""


def _app_folder(tmp_path: Path) -> tuple[Path, dict]:
    app = tmp_path / "My Apps & Co"  # a space and an & in the folder's name
    app.mkdir()
    shutil.copy(ROOT / "start.sh", app / "start.sh")
    (app / "run.py").write_text(STAND_IN)
    tools = tmp_path / "bin"  # a PATH with only the tools start.sh needs: the Python comes from run.py's hand-over
    tools.mkdir()
    for tool in ("dirname", "uname", "rm", "mv"):
        (tools / tool).symlink_to(shutil.which(tool, path=os.defpath) or shutil.which(tool))
    return app, {"PATH": str(tools), "HOME": str(tmp_path), run.OPENED_WITH: sys.executable}


def _start(app: Path, env: dict, codes: list[int]) -> subprocess.CompletedProcess:
    (app / "codes.txt").write_text(" ".join(map(str, codes)))
    return subprocess.run([bash, str(app / "start.sh")], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=600, env=env)


def _runs(app: Path) -> list[list[str]]:
    lines = (app / "runs.txt").read_text().splitlines()
    for line in lines:
        assert Path(line.split(" ", 2)[2]).resolve() == (app / ".venv").resolve()  # the app's own .venv
    return [line.split(" ", 2)[:2] for line in lines]


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_makes_the_venv_again_when_run_py_asks(tmp_path):
    app, env = _app_folder(tmp_path)
    (app / ".venv-old").mkdir()  # left from an earlier switch
    (app / ".venv-old" / "left.txt").write_text("")
    done = _start(app, env, [75, 0])
    assert done.returncode == 0, done.stdout + done.stderr
    assert not any(app.glob(".venv-old*")) and "Couldn't switch" not in done.stdout
    # run.py ran twice: allowed to ask the first time only, and the second time in a new .venv
    assert _runs(app) == [["'1'", "False"], ["''", "False"]]
    assert done.stdout.count("First-time setup") == 1 and "stopped with an error" not in done.stdout
    assert done.stdout.count("Setting up again: creating a new private Python environment...") == 1  # the switch
    assert done.stderr == ""
    # Any other exit code is as before: no new .venv, and the error note
    done = _start(app, env, [3])
    assert done.returncode == 3 and "The app stopped with an error" in done.stdout
    assert _runs(app)[2:] == [["'1'", "True"]] and "First-time setup" not in done.stdout


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_starts_as_before_when_the_venv_cant_be_moved(tmp_path):
    """Another window still runs the app from the .venv (on a Mac or Linux, a folder that can't be moved): it is
    left whole, the app starts from it as before, and run.py asks again next time."""
    app, env = _app_folder(tmp_path)
    (tmp_path / "bin" / "mv").unlink()
    (tmp_path / "bin" / "mv").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "bin" / "mv").chmod(0o755)
    done = _start(app, env, [75, 0])
    assert done.returncode == 0, done.stdout + done.stderr
    assert _runs(app) == [["'1'", "False"], ["''", "True"]]  # the second time in the same .venv, without asking
    assert done.stdout.count("First-time setup") == 1 and "stopped with an error" not in done.stdout
    assert ("Couldn't switch the app over now: the \".venv\" folder next to this file couldn't be moved.\n"
            "  It starts as before. To switch, close every Social Toolkit window, then start the app again.") in done.stdout
    assert (app / ".venv").is_dir() and not (app / ".venv-old").exists()


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_makes_the_venv_again_once_at_most(tmp_path):
    app, env = _app_folder(tmp_path)
    done = _start(app, env, [75, 75, 0])
    assert done.returncode == 75 and "The app stopped with an error" in done.stdout
    assert _runs(app) == [["'1'", "False"], ["''", "False"]]  # not a third time
    assert (app / "codes.txt").read_text() == "0"


def _python(tools: Path, name: str, no_ensurepip: bool = False, venv_fails: bool = False) -> None:
    """A stand-in Python on start.sh's PATH: the Python running the tests, except that it can't import ensurepip (as
    on Debian and Ubuntu without the python3.X-venv package), or that making an environment with it fails. Each
    environment it makes is noted in made-by.txt next to it."""
    lines = ["#!/bin/sh"]
    if no_ensurepip:
        lines.append('case "$*" in *ensurepip*) echo "ModuleNotFoundError: No module named \'ensurepip\'" >&2; '
                     "exit 1;; esac")
    if venv_fails or no_ensurepip:
        lines.append('if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then echo "The virtual environment was not created '
                     'successfully because ensurepip is not available."; exit 1; fi')
    lines.append(f'if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then echo {name} >> "{tools / "made-by.txt"}"; fi')
    lines.append(f'exec "{sys.executable}" "$@"')
    (tools / name).write_text("\n".join(lines) + "\n")
    (tools / name).chmod(0o755)


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_takes_a_python_that_can_make_the_venv(tmp_path, monkeypatch):
    """python3.13 is there, but can't make an environment (on Debian, python3.13-venv isn't installed): start.sh
    takes the next Python that can, and run.py's search takes the same one, so it never asks to switch to a Python
    that would leave the app without a working environment."""
    app, env = _app_folder(tmp_path)
    tools = tmp_path / "bin"
    _python(tools, "python3.13", no_ensurepip=True)
    _python(tools, "python3.12")
    done = _start(app, env, [0])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Could not create" not in done.stdout and _runs(app) == [["'1'", "False"]]
    assert (tools / "made-by.txt").read_text().split() == ["python3.12"]
    asked, real_run = [], subprocess.run

    def spy(command, **kwargs):
        asked.append(Path(command[0]).name)
        return real_run(command, **kwargs)

    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setattr(run.subprocess, "run", spy)
    assert run.start_file_python(windows=False) == "%d.%d" % sys.version_info[:2]  # what python3.12 says it is
    assert asked == ["python3.13", "python3.12"]


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_names_the_package_when_no_python_can_make_the_venv(tmp_path):
    app, env = _app_folder(tmp_path)
    del env[run.OPENED_WITH]
    _python(tmp_path / "bin", "python3.13", no_ensurepip=True)
    done = _start(app, env, [0])
    assert done.returncode == 1 and "Could not create the environment." in done.stdout
    if os.uname().sysname == "Linux":
        assert "sudo apt install python3.13-venv" in done.stdout
    assert not (app / "runs.txt").exists()


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_puts_the_old_venv_back_when_the_new_one_cant_be_made(tmp_path):
    """Right after run.py asked for a switch, the new Python can't make the environment: the one from before still
    works, so it is put back and the app starts from it as before, in the same window."""
    app, env = _app_folder(tmp_path)
    assert _start(app, env, [0]).returncode == 0  # the app's .venv, as before the switch
    cfg = (app / ".venv" / "pyvenv.cfg").read_text()
    _python(tmp_path / "bin", "python3.13", venv_fails=True)  # installed since, and it can't make one after all
    done = _start(app, env, [75, 0])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Setting up again" in done.stdout and "Could not create the environment." in done.stdout
    assert ("Couldn't switch the app over now. It starts as before, with the Python it used until now."
            in done.stdout)
    # Both runs in the .venv from before (it ran there before), the second without asking again
    assert _runs(app)[1:] == [["'1'", "True"], ["''", "True"]]
    assert (app / ".venv" / "pyvenv.cfg").read_text() == cfg and not any(app.glob(".venv-old*"))
    assert "stopped with an error" not in done.stdout


@pytest.mark.skipif(os.name == "nt" or not bash, reason="needs bash")
def test_start_sh_switches_past_an_old_copy_that_cant_be_deleted(tmp_path):
    """A .venv-old left from an earlier switch can't be deleted (a file in it belongs to another user, say): the
    .venv takes another name, the switch happens, and no error of rm's shows."""
    app, env = _app_folder(tmp_path)
    (app / ".venv-old" / "lib").mkdir(parents=True)
    (app / ".venv-old" / "lib" / "stuck.so").write_text("")
    rm = tmp_path / "bin" / "rm"
    real_rm = rm.resolve()
    rm.unlink()
    rm.write_text(f"""#!/bin/sh
for a in "$@"; do
  case "$a" in .venv-old|.venv-old/*) echo "rm: cannot remove '.venv-old/lib/stuck.so': Permission denied" >&2; exit 1;;
  esac
done
exec "{real_rm}" "$@"
""")
    rm.chmod(0o755)
    done = _start(app, env, [75, 0])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Couldn't switch" not in done.stdout and done.stderr == ""
    assert _runs(app) == [["'1'", "False"], ["''", "False"]]  # the second time in a new .venv
    assert (app / ".venv-old" / "lib" / "stuck.so").exists()  # still there, and in nobody's way
    assert sorted(p.name for p in app.glob(".venv-old*")) == [".venv-old"]  # the copy from this switch is gone
