"""Connect NexLev (toolkit/nexlev.py and nexlev_api.py), NexLev's captions in transcripts, and the rule that Claude
may not spend money on paid transcription unless the user allows it.

NexLev here is always the stand-in in fake_nexlev.py, on this computer: never the real one, and no internet. Every
key and sign-in is made up (the stand-in hands out its own)."""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import types
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from fastapi.testclient import TestClient

from toolkit import applog, nexlev, nexlev_api, server, settings, transcripts, uploads
from toolkit.errors import ToolkitError, friendly
from toolkit.jobs import JobCancelled

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

H = {"X-Toolkit": "1"}
APP = "http://127.0.0.1:8765"
CALLBACK = APP + nexlev.CALLBACK_PATH
VIDEO = "8bMh8azh3CY"
YT = f"https://www.youtube.com/watch?v={VIDEO}"
USED = "That used one NexLev lookup from your allowance."
ALLOWANCE = ("You've used up your NexLev allowance for now. NexLev allows a set number of lookups each day and "
             "each week, shared with your Claude use of NexLev. Try again later, or check your plan on nexlev.io.")
BLOCKED_NOTE = "YouTube blocked the caption request from your network, so a backup method was used."
PAID_HINT = ("To let Claude do that, turn on \"Let Claude use paid services\" in Social Toolkit's Settings, or "
             "switch Settings to free transcription on this computer.")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(autouse=True)
def nexlev_stays_local(monkeypatch):
    """No test can reach NexLev's real address (nothing listens at this one), and none leaves a sign-in in progress
    for the next."""
    monkeypatch.setattr(nexlev, "SERVER_URL", f"http://127.0.0.1:{free_port()}/api/claude-mcp")
    monkeypatch.setattr(nexlev, "_rest_until", 0.0)  # no rest left over from another test: NexLev not answering,
    monkeypatch.setattr(nexlev, "_used_up", {})  # or a tool's allowance used up
    no_proxy = ",".join(part for part in (os.environ.get("NO_PROXY", ""), "127.0.0.1", "localhost") if part)
    monkeypatch.setenv("NO_PROXY", no_proxy)
    monkeypatch.setenv("no_proxy", no_proxy)
    yield
    with nexlev._flow_lock:
        pending = nexlev._pending
        nexlev._stop(pending, nexlev._STOPPED)
        nexlev._pending = None
        nexlev._last_error = None
    if pending is not None:
        pending.finished.wait(10)


@pytest.fixture(autouse=True)
def video_details(monkeypatch):
    """A video's title and thumbnail come from a stand-in too (youtube_oembed would ask YouTube)."""
    asked = []

    def youtube_oembed(video_id):
        asked.append(video_id)
        return {"title": "100 pilots fight for a private jet", "author": "Test Creator",
                "thumbnail": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"}

    monkeypatch.setattr(transcripts, "youtube_oembed", youtube_oembed)
    return asked


@pytest.fixture(scope="module")
def stand_in():
    """The stand-in NexLev on a free port of this computer, shared by the tests of this file."""
    pytest.importorskip("mcp")  # the app's optional "claude" part: without it NexLev can't be connected at all
    import fake_nexlev

    port = free_port()
    thread, uv = fake_nexlev.serve(port)
    assert uv.started, "the stand-in NexLev didn't start"
    yield fake_nexlev, port
    uv.should_exit = True
    thread.join(10)


@pytest.fixture
def fake(stand_in, monkeypatch):
    module, port = stand_in
    module.FAKE.reset()
    monkeypatch.setattr(nexlev, "SERVER_URL", f"http://127.0.0.1:{port}/api/claude-mcp")
    return module.FAKE


@pytest.fixture
def connected(fake):
    done = connect()
    assert done["ok"], done
    return fake


@pytest.fixture
def client():
    with TestClient(server.app, base_url=APP) as c:
        yield c


def browser(url: str) -> dict:
    """What the user's browser does on NexLev's sign-in page: sign in (or press Deny), then get sent back to the
    app. Returns the address it was sent back to, and that address's parts."""
    r = requests.get(url, allow_redirects=False, timeout=10)
    assert r.status_code == 302, (r.status_code, r.text)
    back = r.headers["location"]
    parts = urlsplit(back)
    return {"address": back, "path": parts.path, "port": parts.port,
            **{k: v[0] for k, v in parse_qs(parts.query).items()}}


def connect(port: int = 8765) -> dict:
    url = nexlev.start_sign_in(f"http://127.0.0.1:{port}{nexlev.CALLBACK_PATH}")
    back = browser(url)
    assert back["path"] == nexlev.CALLBACK_PATH and back["port"] == port
    return nexlev.finish_sign_in(back.get("code"), back.get("state"), error=back.get("error"), iss=back.get("iss"))


def state_of(url: str) -> str:
    return parse_qs(urlsplit(url).query)["state"][0]


def expire(fake, known: bool = True) -> None:
    """An hour later: the sign-in has run out at NexLev. known=False: the app doesn't know it has (NexLev ended it
    early, or never said how long it lasts)."""
    fake.expire_access()
    data = nexlev._read()
    if known:
        data["expires_at"] = time.time() - 5
    else:
        data.pop("expires_at", None)
    nexlev._write(data)


def kept_secret() -> list[str]:
    """What data/nexlev.json holds that must never leave the app: the sign-in and the app's registration."""
    data = nexlev._read()
    tokens = data.get("tokens") or {}
    found = [tokens.get("access_token"), tokens.get("refresh_token"), (data.get("client") or {}).get("client_id")]
    assert all(found), data.keys()
    return found


def made_up_connection() -> None:
    """data/nexlev.json as after a sign-in, for tests that never reach NexLev."""
    nexlev._write({"connection": "made-up", "tokens": {"access_token": "made-up-access", "token_type": "Bearer"},
                   "account": {"email": "creator@example.com"}})


# =============================================================================== not connected

def test_not_connected_is_quiet_and_asks_nothing(monkeypatch):
    assert nexlev.status_brief() == {"connected": False, "account": None, "needs_sign_in": False}
    assert nexlev.status() == {"connected": False, "account": None, "signing_in": False, "needs_sign_in": False,
                               "error": None}
    assert nexlev.captions_mode() == "blocked"
    monkeypatch.setattr(nexlev, "_sdk", lambda: pytest.fail("nothing is loaded or asked while NexLev isn't connected"))
    with pytest.raises(nexlev.NeedsSignIn) as caught:
        nexlev.transcript(VIDEO)
    assert (caught.value.message, caught.value.hint) == ("NexLev isn't connected.", nexlev.CONNECT_AGAIN)


def test_status_brief_never_fails():
    nexlev.auth_file().parent.mkdir(parents=True)
    for text in ("not json", "[1, 2]", '{"tokens": "x"}', '{"tokens": {"access_token": ""}}', "\x00\xff"):
        nexlev.auth_file().write_text(text, encoding="latin-1")
        assert nexlev.status_brief() == {"connected": False, "account": None, "needs_sign_in": False}
    nexlev.auth_file().unlink()
    nexlev.auth_file().mkdir()  # not even a file
    assert nexlev.status_brief() == {"connected": False, "account": None, "needs_sign_in": False}


def test_captions_setting():
    for mode in ("first", "off", "blocked"):
        settings.save({"nexlev_captions": mode})
        assert nexlev.captions_mode() == mode
    settings.SETTINGS_FILE.write_text(json.dumps({"nexlev_captions": "always"}), encoding="utf-8")
    settings._cache = None
    assert nexlev.captions_mode() == "blocked"  # a hand-edited value that means nothing: the default


# =============================================================================== connecting through Settings

def test_connect_through_settings(client, fake):
    r = client.post("/api/nexlev/connect", headers=H)
    assert r.status_code == 200 and set(r.json()) == {"url"}
    url = r.json()["url"]
    assert url.startswith(fake.base + "/api/mcp/oauth/authorize?")
    q = parse_qs(urlsplit(url).query)
    assert q["redirect_uri"] == [CALLBACK] and q["code_challenge_method"] == ["S256"] and q["state"][0]
    assert client.get("/api/nexlev/status").json() == {
        "connected": False, "account": None, "signing_in": True, "needs_sign_in": False, "error": None,
        "captions": "blocked"}

    back = browser(url)
    assert back["address"].startswith(CALLBACK + "?")
    page = client.get(back["address"])
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "<h1>NexLev is connected</h1>" in page.text
    assert "You can close this tab and go back to Social Toolkit." in page.text
    assert "Signed in as creator@example.com." in page.text
    assert "<script" not in page.text.lower() and "prefers-color-scheme: dark" in page.text
    assert page.headers["content-security-policy"].startswith("default-src 'none'")
    assert page.headers["referrer-policy"] == "no-referrer"

    assert client.get("/api/nexlev/status").json() == {
        "connected": True, "account": "creator@example.com", "signing_in": False, "needs_sign_in": False,
        "error": None, "captions": "blocked"}
    assert client.get("/api/status").json()["nexlev"] == {"connected": True, "account": "creator@example.com",
                                                          "needs_sign_in": False, "captions": "blocked"}
    assert fake.registrations == 1 and fake.authorizations == 1
    assert fake.calls == []  # connecting spends none of the user's NexLev allowance

    again = client.get(back["address"])  # the tab reloaded: it shows how the sign-in ended
    assert "<h1>NexLev is connected</h1>" in again.text


def test_connect_needs_the_page(client, fake):
    """Another website can't start a sign-in through the user's browser."""
    assert client.post("/api/nexlev/connect").status_code == 403
    assert client.post("/api/nexlev/disconnect").status_code == 403
    assert nexlev._pending is None and fake.registrations == 0


def test_the_page_never_gets_the_sign_in(client, connected):
    secret = kept_secret()
    answers = [client.get("/api/nexlev/status").text, client.get("/api/status").text,
               client.get("/api/settings").text, json.dumps(nexlev.status()), json.dumps(nexlev.status_brief())]
    for text in answers:
        for value in secret:
            assert value not in text
    details = client.get("/api/support-details").json()["text"]
    for value in [*secret, "creator@example.com"]:  # nothing from data/nexlev.json at all
        assert value not in details


@pytest.mark.skipif(os.name == "nt", reason="Windows files have no such modes")
def test_the_sign_in_file_is_private(connected):
    assert nexlev.auth_file() == settings.DATA_DIR / "nexlev.json"
    assert nexlev.auth_file().stat().st_mode & 0o777 == 0o600
    assert not list(settings.DATA_DIR.glob(".nexlev-*"))  # no half-written copies left behind


def test_the_callback_pages(client, fake):
    stray = client.get(nexlev.CALLBACK_PATH, params={"code": "made-up", "state": "made-up"})
    assert stray.status_code == 200 and "<h1>NexLev didn&#x27;t connect</h1>" in stray.text
    assert "This sign-in has already finished or expired." in stray.text and nexlev_api.GO_BACK in stray.text

    fake.deny = True
    back = browser(client.post("/api/nexlev/connect", headers=H).json()["url"])
    assert back["error"] == "access_denied"
    denied = client.get(back["address"])
    assert "NexLev didn&#x27;t connect" in denied.text and nexlev_api.GO_BACK in denied.text
    assert "The connection wasn&#x27;t allowed on NexLev&#x27;s page." in denied.text
    st = client.get("/api/nexlev/status").json()
    assert not st["connected"] and not st["signing_in"]
    assert st["error"] == ("The connection wasn't allowed on NexLev's page. Press Connect NexLev again and choose "
                           "Allow on NexLev's page.")


def test_text_from_the_address_is_never_run(client, fake, monkeypatch):
    url = client.post("/api/nexlev/connect", headers=H).json()["url"]
    page = client.get(nexlev.CALLBACK_PATH, params={"state": state_of(url), "error": "<script>alert(1)</script>"})
    assert "<script" not in page.text.lower() and "NexLev didn&#x27;t connect" in page.text
    assert "NexLev didn&#x27;t finish the sign-in." in page.text and "scriptalert1script" not in page.text
    st = client.get("/api/nexlev/status").json()
    assert not st["connected"] and st["error"] == "NexLev didn't finish the sign-in. Press Connect NexLev again."
    assert "error code 'scriptalert1script'" in applog.log_path().read_text(encoding="utf-8")  # for support

    # Whatever text reaches the page is escaped there, the account's name included
    monkeypatch.setattr(nexlev, "finish_sign_in", lambda *a, **k: {
        "ok": True, "message": "NexLev is connected.", "hint": None, "account": "<img src=x onerror=alert(1)>"})
    page = client.get(nexlev.CALLBACK_PATH, params={"code": "x", "state": "y"})
    assert "<img" not in page.text and "Signed in as &lt;img src=x onerror=alert(1)&gt;." in page.text
    page = nexlev_api.callback_page("<b>Title</b>", ["<script>alert(1)</script>"], "error").body.decode()
    assert "<script>" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<title>&lt;b&gt;Title&lt;/b&gt; · Social Toolkit</title>" in page


def test_a_stray_callback_leaves_the_sign_in_alone(client, fake):
    url = client.post("/api/nexlev/connect", headers=H).json()["url"]
    for params in ({"code": "made-up", "state": "wrong"}, {"code": "made-up"}, {"state": "wrong", "error": "x"},
                   {"error": "access_denied"}, {"error": "access_denied", "state": ""}):
        page = client.get(nexlev.CALLBACK_PATH, params=params)
        assert "This sign-in has already finished or expired." in page.text
    assert client.get("/api/nexlev/status").json()["signing_in"] is True
    page = client.get(browser(url)["address"])
    assert "<h1>NexLev is connected</h1>" in page.text


@pytest.mark.parametrize("code, message, hint", [
    ("server_error", "NexLev had a problem on its side.", "Try Connect NexLev again in a few minutes."),
    ("temporarily_unavailable", "NexLev had a problem on its side.", "Try Connect NexLev again in a few minutes."),
    ("invalid_scope", "NexLev didn't accept Social Toolkit's sign-in request.",
     "Press Connect NexLev again. If it keeps happening, NexLev may have changed something."),
    ("login_required", "NexLev needs you to finish signing in on its page.",
     "Press Connect NexLev again and sign in on NexLev's page."),
    ("made_up_code", "NexLev didn't finish the sign-in.", "Press Connect NexLev again."),
])
def test_nexlevs_error_codes_in_plain_words(client, fake, code, message, hint):
    """What NexLev's sign-in page sends back instead of a sign-in: never its code, on the page or in Settings."""
    url = client.post("/api/nexlev/connect", headers=H).json()["url"]
    page = client.get(nexlev.CALLBACK_PATH, params={"state": state_of(url), "error": code})
    assert "<h1>NexLev didn&#x27;t connect</h1>" in page.text and code not in page.text
    assert message.replace("'", "&#x27;") in page.text
    st = client.get("/api/nexlev/status").json()
    assert not st["signing_in"] and st["error"] == f"{message} {hint}"


def test_a_slow_finish_shows_a_waiting_page(client, fake, monkeypatch):
    real = nexlev.finish_sign_in
    monkeypatch.setattr(nexlev, "finish_sign_in", lambda *a, **k: real(*a, **{**k, "wait": 0.5}))
    back = browser(client.post("/api/nexlev/connect", headers=H).json()["url"])
    with nexlev._call_lock:  # a lookup is going on: the new sign-in is kept once it's done
        page = client.get(back["address"])
        assert "<h1>NexLev is still finishing the sign-in</h1>" in page.text
        assert "Go back to Social Toolkit: it shows there when NexLev is connected." in page.text
        assert client.get("/api/nexlev/status").json()["signing_in"] is True
    assert nexlev._pending.finished.wait(10)
    assert client.get("/api/nexlev/status").json()["connected"] is True


def test_connect_says_plainly_when_nexlev_cant_be_reached(client):
    pytest.importorskip("mcp")
    r = client.post("/api/nexlev/connect", headers=H)
    assert r.status_code == 502
    detail = "Couldn't reach NexLev. Check your internet connection, then press Connect NexLev again."
    assert r.json() == {"detail": detail}  # never the address or the error's own text
    assert client.get("/api/nexlev/status").json() == {
        "connected": False, "account": None, "signing_in": False, "needs_sign_in": False, "error": detail,
        "captions": "blocked"}


def test_without_the_connection_part_the_app_still_works(client, monkeypatch):
    def missing():
        raise nexlev.NexLevError(nexlev.NOT_INSTALLED, nexlev.not_installed_hint())

    monkeypatch.setattr(nexlev, "_sdk", missing)
    r = client.post("/api/nexlev/connect", headers=H)
    assert r.status_code == 502
    assert r.json()["detail"].startswith("The part of Social Toolkit that connects to NexLev isn't installed yet. "
                                         "Close Social Toolkit and open it again with ")
    assert client.get("/api/nexlev/status").json()["connected"] is False
    assert client.get("/api/status").json()["nexlev"] == {"connected": False, "account": None, "needs_sign_in": False,
                                                          "captions": "blocked"}


def test_disconnect(client, connected):
    assert client.post("/api/nexlev/disconnect", headers=H).json() == {"ok": True}
    assert not nexlev.auth_file().exists()
    assert client.get("/api/nexlev/status").json() == {
        "connected": False, "account": None, "signing_in": False, "needs_sign_in": False, "error": None,
        "captions": "blocked"}
    assert client.get("/api/status").json()["nexlev"] == {"connected": False, "account": None, "needs_sign_in": False,
                                                          "captions": "blocked"}
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    assert connected.calls == []
    assert client.post("/api/nexlev/disconnect", headers=H).json() == {"ok": True}  # twice is fine


def test_disconnect_stops_a_sign_in_in_progress(client, fake):
    url = client.post("/api/nexlev/connect", headers=H).json()["url"]
    pending = nexlev._pending
    client.post("/api/nexlev/disconnect", headers=H)
    assert pending.finished.wait(10) and pending.error == "The sign-in was stopped."
    page = client.get(browser(url)["address"])  # the user finishes on NexLev's page anyway
    assert "This sign-in has already finished or expired." in page.text
    st = client.get("/api/nexlev/status").json()
    assert not st["connected"] and not st["signing_in"] and st["error"] is None
    assert not nexlev.auth_file().exists()


# =============================================================================== keeping the connection

def test_a_denied_reconnect_keeps_the_connection_there_was(client, connected):
    before = nexlev._read()
    connected.deny = True
    page = client.get(browser(client.post("/api/nexlev/connect", headers=H).json()["url"])["address"])
    assert "The connection wasn&#x27;t allowed on NexLev&#x27;s page." in page.text
    st = client.get("/api/nexlev/status").json()
    assert st["connected"] and st["account"] == "creator@example.com" and not st["signing_in"]
    assert st["error"].startswith("The connection wasn't allowed")
    assert nexlev._read() == before
    connected.deny = False
    assert nexlev.transcript(VIDEO)["segments"]


def test_a_reconnect_from_another_port_given_up_keeps_the_old_registration(connected):
    before = nexlev._read()
    url = nexlev.start_sign_in("http://127.0.0.1:8799" + nexlev.CALLBACK_PATH)
    assert not nexlev.finish_sign_in(None, state_of(url), error="access_denied")["ok"]
    assert nexlev._read() == before
    assert nexlev.transcript(VIDEO)["segments"]


def test_another_port_registers_again_and_the_same_port_reuses_it(connected):
    assert connected.registrations == 1
    assert connect(8765)["ok"] and connected.registrations == 1
    assert connect(8766)["ok"] and connected.registrations == 2
    assert nexlev._read()["client"]["redirect_uris"] == ["http://127.0.0.1:8766" + nexlev.CALLBACK_PATH]
    assert nexlev.transcript(VIDEO)["segments"]


def test_a_second_connect_replaces_the_first(fake):
    first_url = nexlev.start_sign_in(CALLBACK)
    first = nexlev._pending
    second_url = nexlev.start_sign_in(CALLBACK)
    assert first.finished.wait(10) and first.error == "A newer sign-in replaced this one."
    late = browser(first_url)  # the first tab, finished after all
    assert nexlev.finish_sign_in(late["code"], late["state"])["message"] == "This sign-in has already finished or " \
                                                                             "expired."
    assert nexlev.status()["signing_in"] is True
    back = browser(second_url)
    assert nexlev.finish_sign_in(back["code"], back["state"])["ok"]
    assert nexlev.status_brief() == {"connected": True, "account": "creator@example.com", "needs_sign_in": False}


def test_an_expired_sign_in_is_renewed_quietly(connected):
    old = nexlev._read()["tokens"]["access_token"]
    expire(connected)
    assert nexlev.transcript(VIDEO)["segments"]
    assert connected.refreshes == 1 and connected.authorizations == 1  # renewed: no new sign-in in the browser
    data = nexlev._read()
    assert data["tokens"]["access_token"] != old and data["expires_at"] > time.time() + 3000


def test_a_sign_in_ended_early_is_renewed_once(connected):
    expire(connected, known=False)
    assert nexlev.transcript(VIDEO)["segments"]
    assert connected.refreshes == 1 and connected.authorizations == 1
    assert connected.calls == [("get_video_transcript", {"videoId": VIDEO})]  # one lookup


def test_a_refused_renewal_asks_to_connect_again(connected):
    connected.refuse_refresh = True
    expire(connected)
    with pytest.raises(nexlev.NeedsSignIn) as caught:
        nexlev.transcript(VIDEO)
    assert (caught.value.message, caught.value.hint) == ("NexLev ended your sign-in.", nexlev.CONNECT_AGAIN)
    assert nexlev.status_brief() == {"connected": False, "account": None, "needs_sign_in": False}
    assert nexlev.status()["error"] == "NexLev ended your sign-in. Press Connect NexLev to sign in again."
    assert connected.calls == []
    assert "tokens" not in nexlev._read() and nexlev._read()["client"]  # kept for the next Connect


def test_a_sign_in_nexlev_turns_down_offers_to_sign_in_again(client, connected):
    """NexLev turns the kept sign-in down at its door (the user changed their NexLev password, say), even renewed.
    The file still holds it, so Settings stays connected: it says what happened and offers Connect NexLev again."""
    connected.refuse_access = True
    with pytest.raises(nexlev.NeedsSignIn) as caught:
        nexlev.transcript(VIDEO)
    assert (caught.value.message, caught.value.hint) == ("NexLev didn't accept your sign-in.",
                                                         "Open Settings > NexLev and press Connect NexLev again.")
    assert connected.refreshes == 1 and connected.calls == []  # a renewed sign-in was tried; no lookup was counted
    assert client.get("/api/nexlev/status").json() == {
        "connected": True, "account": "creator@example.com", "signing_in": False, "needs_sign_in": True,
        "error": "NexLev didn't accept your sign-in the last time Social Toolkit asked it for something. Press "
                 "Connect NexLev again and sign in on NexLev's page.", "captions": "blocked"}

    connected.refuse_access = False
    connected.deny = True  # signing in again, but not finished: still turned down
    client.get(browser(client.post("/api/nexlev/connect", headers=H).json()["url"])["address"])
    st = client.get("/api/nexlev/status").json()
    assert st["connected"] and st["needs_sign_in"] and st["error"].startswith("The connection wasn't allowed")

    connected.deny = False
    url = client.post("/api/nexlev/connect", headers=H).json()["url"]
    st = client.get("/api/nexlev/status").json()
    assert st["signing_in"] and not st["needs_sign_in"] and st["error"] is None  # the card waits for it
    assert "<h1>NexLev is connected</h1>" in client.get(browser(url)["address"]).text
    st = client.get("/api/nexlev/status").json()
    assert st["connected"] and not st["needs_sign_in"] and st["error"] is None
    assert nexlev.transcript(VIDEO)["segments"]


def test_turned_down_until_nexlev_accepts_the_sign_in_again(client, connected):
    connected.tool_error = "Unauthorized: invalid_token"
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    assert nexlev.status()["needs_sign_in"] is True
    connected.tool_error = "No transcript available for this video"  # a refusal, but the sign-in was accepted
    with pytest.raises(nexlev.NoCaptions):
        nexlev.transcript(VIDEO)
    assert nexlev.status()["needs_sign_in"] is False and nexlev.status()["error"] is None

    connected.tool_error = "Unauthorized: invalid_token"
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    connected.tool_error = None
    assert nexlev.transcript(VIDEO)["segments"] and nexlev.status()["needs_sign_in"] is False

    connected.tool_error = "Unauthorized: invalid_token"
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    client.post("/api/nexlev/disconnect", headers=H)
    assert nexlev.status() == {"connected": False, "account": None, "signing_in": False, "needs_sign_in": False,
                               "error": None}


def status_after_a_restart() -> dict:
    """What Settings' NexLev card shows once the app is closed and opened again: a new Python, the same data
    folder (nothing is asked of NexLev for it)."""
    code = ("import json, sys; from pathlib import Path; from toolkit import nexlev, settings; "
            "settings.DATA_DIR = Path(sys.argv[1]); print(json.dumps(nexlev.status()))")
    done = subprocess.run([sys.executable, "-c", code, str(settings.DATA_DIR)], cwd=str(HERE.parent),
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_sign_in_nexlev_turned_down_is_still_offered_after_a_restart(connected):
    """The sign-in is kept in data/nexlev.json, and so is what NexLev last said about it: opened again, the app still
    offers Connect NexLev again instead of showing a plain "Connected" that doesn't work."""
    connected.refuse_access = True
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    assert status_after_a_restart() == {"connected": True, "account": "creator@example.com", "signing_in": False,
                                        "needs_sign_in": True, "error": nexlev.TURNED_DOWN}

    connected.refuse_access = False  # NexLev takes the kept sign-in again
    assert nexlev.transcript(VIDEO)["segments"]
    assert "turned_down" not in nexlev._read()
    assert status_after_a_restart()["needs_sign_in"] is False


def test_the_status_claude_reads_says_when_nexlev_turned_the_sign_in_down(client, connected):
    """/api/status (what toolkit_status tells Claude) says so too, not only Settings' card."""
    connected.refuse_access = True
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    assert client.get("/api/status").json()["nexlev"] == {"connected": True, "account": "creator@example.com",
                                                          "needs_sign_in": True, "captions": "blocked"}


def test_an_old_sign_in_error_goes_once_nexlev_takes_the_kept_sign_in_again(client, connected):
    """Connect NexLev again didn't work (Deny on NexLev's page), but then NexLev accepts the sign-in the app kept:
    the card says Connected, without the old error and its "press Connect NexLev again" (that button is gone)."""
    connected.refuse_access = True
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    connected.refuse_access = False
    connected.deny = True
    client.get(browser(client.post("/api/nexlev/connect", headers=H).json()["url"])["address"])
    st = client.get("/api/nexlev/status").json()
    assert st["needs_sign_in"] and st["error"].startswith("The connection wasn't allowed")
    connected.deny = False
    assert nexlev.transcript(VIDEO)["segments"]
    assert client.get("/api/nexlev/status").json() == {
        "connected": True, "account": "creator@example.com", "signing_in": False, "needs_sign_in": False,
        "error": None, "captions": "blocked"}


def test_a_nexlev_that_stops_answering_doesnt_hold_the_sign_in_up(fake, monkeypatch):
    """Every request to NexLev has a time limit, the ones the sign-in makes included."""
    monkeypatch.setattr(nexlev, "HTTP_SECONDS", 1)
    fake.token_delay = 6  # the sign-in service never hands the sign-in over
    started = time.time()
    done = connect()
    assert time.time() - started < 5
    assert done == {"ok": False, "message": "NexLev took too long to answer.",
                    "hint": "Try Connect NexLev again in a minute.", "account": None}
    st = nexlev.status()
    assert not st["connected"] and not st["signing_in"]
    assert st["error"] == "NexLev took too long to answer. Try Connect NexLev again in a minute."


def test_the_whole_sign_in_has_a_time_limit(fake, monkeypatch):
    """A NexLev that answers each request in time but takes for ever in all can't keep a sign-in going either."""
    monkeypatch.setattr(nexlev, "SIGN_IN_SECONDS", 1)
    monkeypatch.setattr(nexlev, "SIGN_IN_MARGIN_SECONDS", 1)
    fake.token_delay = 5  # within one request's time limit
    started = time.time()
    done = connect()
    assert time.time() - started < 4.5  # without the limit: connected after 5 seconds
    assert not done["ok"] and done["message"] == "NexLev took too long to answer."
    assert not nexlev.status_brief()["connected"]


def test_lookups_waiting_their_turn_dont_each_wait_for_a_nexlev_that_stopped_answering(connected, monkeypatch):
    """NexLev stops answering. The first lookup waits for it in vain; the ones waiting their turn (a batch of
    transcripts) hear so at once instead of each waiting as long, one after another. A while later NexLev is asked
    again."""
    monkeypatch.setattr(nexlev, "HTTP_SECONDS", 1)
    monkeypatch.setattr(nexlev, "NO_ANSWER_REST_SECONDS", 3)
    connected.tool_delay = 5
    problems: list = []

    def lookup():
        try:
            nexlev.transcript(VIDEO)
        except nexlev.NexLevError as exc:
            problems.append((exc.message, exc.hint))

    started = time.monotonic()
    threads = [threading.Thread(target=lookup) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert len(problems) == 3 and len(connected.calls) == 1  # only the first one was sent to NexLev
    assert problems.count(("NexLev took too long to answer just now.", "Try again in a minute.")) == 2
    assert time.monotonic() - started < 2.5

    connected.tool_delay = 0
    with pytest.raises(nexlev.NexLevError, match="too long to answer just now"):
        nexlev.transcript(VIDEO)
    while time.time() < nexlev._rest_until:  # NO_ANSWER_REST_SECONDS after the first lookup gave up
        time.sleep(0.1)
    assert nexlev.transcript(VIDEO)["segments"] and len(connected.calls) == 2


def test_nexlevs_own_error_text_goes_to_the_log_only(connected):
    connected.tool_error = "Error 500 at https://internal.nexlev.example/db?user=42: connection reset by peer"
    with pytest.raises(nexlev.NexLevError) as caught:
        nexlev.transcript(VIDEO)
    assert (caught.value.message, caught.value.hint) == ("NexLev had a problem on its side.", None)
    assert "internal.nexlev.example" in applog.log_path().read_text(encoding="utf-8")  # for support
    assert nexlev.status()["needs_sign_in"] is False  # the sign-in was fine


def test_nexlevs_own_error_text_never_puts_the_sign_in_in_the_log(connected):
    """NexLev's own words go to the log, and from there into Support details, which the user pastes into a message
    for help. The sign-in they may quote doesn't: NexLev's lookups would work with it."""
    tokens = nexlev._read()["tokens"]
    access, refresh = tokens["access_token"], tokens["refresh_token"]
    connected.tool_error = f"Session {access} has expired; refresh with {refresh} or sign in again"
    with pytest.raises(nexlev.NexLevError):
        nexlev.transcript(VIDEO)
    log = applog.log_path().read_text(encoding="utf-8")
    assert "Session [hidden] has expired; refresh with [hidden] or sign in again" in log
    details = applog.support_details({"version": "x"})
    for text in (log, details):
        assert access not in text and refresh not in text


def test_nexlev_keeps_the_log_quiet(caplog, connected):
    caplog.set_level(logging.DEBUG)
    expire(connected)
    nexlev.transcript(VIDEO)
    connected.refuse_refresh = True
    expire(connected)
    with pytest.raises(nexlev.NeedsSignIn):
        nexlev.transcript(VIDEO)
    assert [r.getMessage() for r in caplog.records if r.name.startswith(("httpx", "httpcore", "mcp.client"))] == []


# =============================================================================== asking NexLev

def test_captions_from_nexlev(connected):
    got = nexlev.transcript(VIDEO)
    assert got["segments"] == [
        {"start": 0.0, "end": 1.401, "text": "I just bought this private jet,"},
        {"start": 1.468, "end": 5.205, "text": "and whichever one of these 100 pilots wins this video, keeps it!"},
        {"start": 5.3, "end": 6.0, "text": "[Music]"},
    ]
    assert (got["language"], got["language_code"], got["auto"]) == ("English", "en", False)
    assert connected.calls == [("get_video_transcript", {"videoId": VIDEO})]


def test_only_the_allowed_tools_are_ever_sent(connected):
    assert nexlev.ALLOWED_TOOLS == ("get_video_transcript", "get_channel_analytics")
    with pytest.raises(nexlev.NexLevError, match="doesn't use that NexLev tool"):
        nexlev.call("youtube_video_details", {"video_id": VIDEO})
    assert connected.calls == []


@pytest.mark.parametrize("refusal, kind, message", [
    ("rate_limited: daily limit reached for get_video_transcript", nexlev.AllowanceUsed,
     "You've used up your NexLev allowance for now."),
    ("access_denied: your plan doesn't include get_video_transcript", nexlev.NotInPlan,
     "Your NexLev plan doesn't include this."),
    ("No transcript available for this video", nexlev.NoCaptions, "NexLev has no captions for this video."),
    ("Error executing tool get_video_transcript: TypeError: Cannot read properties of undefined (reading 'x') "
     "at /srv/app/handlers.js:42", nexlev.NexLevError, "NexLev had a problem on its side."),
    ("Unauthorized: invalid_token", nexlev.NeedsSignIn, "NexLev didn't accept your sign-in."),
])
def test_nexlev_refusals_in_plain_words(connected, refusal, kind, message):
    connected.tool_error = refusal
    with pytest.raises(kind) as caught:
        nexlev.transcript(VIDEO)
    assert type(caught.value) is kind and caught.value.message == message
    assert nexlev.status_brief()["connected"]  # a refusal doesn't end the connection


def test_a_used_up_allowance_isnt_asked_about_again_for_a_while(connected, monkeypatch):
    connected.tool_error = "rate_limited: daily limit reached for get_video_transcript"
    for _ in range(3):
        with pytest.raises(nexlev.AllowanceUsed) as caught:
            nexlev.transcript(VIDEO)
    assert len(connected.calls) == 1  # NexLev was asked once
    assert caught.value.hint.startswith("NexLev allows a set number of lookups each day and each week")
    connected.tool_error = None
    monkeypatch.setitem(nexlev._used_up, "get_video_transcript", time.time() - 1)  # ten minutes later
    assert nexlev.transcript(VIDEO)["segments"] and len(connected.calls) == 2

    connected.tool_error = "rate_limited"
    with pytest.raises(nexlev.AllowanceUsed):
        nexlev.transcript(VIDEO)
    connected.tool_error = None
    assert connect()["ok"]  # connecting again (another account, a new plan): NexLev is asked again at once
    assert nexlev.transcript(VIDEO)["segments"] and len(connected.calls) == 4


def test_cancel_stops_a_slow_lookup(connected):
    connected.tool_delay = 5
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    started = time.time()
    with pytest.raises(nexlev.Stopped):
        nexlev.transcript(VIDEO, stop=stop.is_set)
    assert time.time() - started < 3
    connected.tool_delay = 0
    assert nexlev.transcript(VIDEO)["segments"]  # the next lookup isn't held up


@pytest.mark.parametrize("data, segments, language", [
    ({VIDEO: {"transcript": [{"start": 1, "duration": 2.5, "text": "Hallo"}, {"start": 3.5, "dur": "1", "text": "da"}],
              "language": "German (auto-generated)"}},
     [{"start": 1.0, "end": 3.5, "text": "Hallo"}, {"start": 3.5, "end": 4.5, "text": "da"}], ("German", "de", True)),
    ({"data": [{"id": "other", "transcript": [{"text": "not this one"}]},
               {"id": VIDEO, "transcript": [{"startTime": "1:02", "text": "this\none"}, {"text": " "}],
                "selected": {"title": "Portuguese (Brazil)"}, "languageCode": "pt-BR"}]},
     [{"start": 62.0, "end": 62.0, "text": "this one"}], ("Portuguese", "pt-BR", False)),
    ([{"transcript": [{"startMs": 500, "endMs": 1500, "snippet": "Hi"}]}],
     [{"start": 0.5, "end": 1.5, "text": "Hi"}], ("", None, False)),
])
def test_the_forms_of_nexlev_answers(monkeypatch, data, segments, language):
    monkeypatch.setattr(nexlev, "call", lambda tool, arguments, **kw: nexlev.Answer(text="", data=data))
    got = nexlev.transcript(VIDEO)
    assert got["segments"] == segments
    assert (got["language"], got["language_code"], got["auto"]) == language


@pytest.mark.parametrize("data, text, kind", [
    ([], "[]", nexlev.NoCaptions),
    ({}, "{}", nexlev.NoCaptions),
    (None, "Transcripts are disabled for this video.", nexlev.NoCaptions),
    ([{"id": VIDEO, "transcript": [{"text": ""}]}], "", nexlev.NoCaptions),
    ({"message": "no captions for this video"}, "", nexlev.NoCaptions),
    ({"foo": 1}, "", nexlev.NexLevError),
    (None, "Here you go!", nexlev.NexLevError),
])
def test_answers_without_captions(monkeypatch, data, text, kind):
    monkeypatch.setattr(nexlev, "call", lambda tool, arguments, **kw: nexlev.Answer(text=text, data=data))
    with pytest.raises(kind) as caught:
        nexlev.transcript(VIDEO)
    assert type(caught.value) is kind
    if kind is nexlev.NexLevError:
        assert (caught.value.message, caught.value.hint) == (nexlev.UNKNOWN_ANSWER, nexlev.UNKNOWN_ANSWER_HINT)


def test_answer_data():
    assert nexlev._data_of({"result": json.dumps([{"id": 1}])}, "") == [{"id": 1}]
    assert nexlev._data_of({"result": "plain words"}, "") == "plain words"
    assert nexlev._data_of({"items": []}, "ignored") == {"items": []}
    assert nexlev._data_of(None, '{"a": 1}') == {"a": 1}
    assert nexlev._data_of(None, "plain words") is None


# =============================================================================== NexLev's captions in transcripts

def youtube_says(monkeypatch, outcome=None) -> list:
    """youtube_captions answers with captions, or raises `outcome`. Returns the videos it was asked for."""
    asked = []

    def youtube_captions(job, url, video_id, lang, translate):
        asked.append(video_id)
        if outcome is not None:
            raise outcome
        result = transcripts.build_result(url, "youtube", {"title": "From YouTube"},
                                          [{"start": 0.0, "end": 1.0, "text": "YouTube's own captions."}],
                                          "YouTube captions (added by the creator)", "en")
        result["sound_tags"] = []
        return result

    monkeypatch.setattr(transcripts, "youtube_captions", youtube_captions)
    return asked


def backup_ways(monkeypatch) -> list:
    """The slow backup ways (captions through yt-dlp, else download the sound and transcribe it), recorded."""
    used = []

    def media_transcript(job, url, lang, translate, force_ai, platform, progress=(0.0, 1.0)):
        used.append({"force_ai": force_ai, "translate": translate})
        return transcripts.build_result(url, platform, {"title": "From the backup"},
                                        [{"start": 0.0, "end": 1.0, "text": "Transcribed another way."}],
                                        "AI transcription (Whisper small, on this computer)", "en")

    monkeypatch.setattr(transcripts, "media_transcript", media_transcript)
    return used


def blocked():
    from youtube_transcript_api import RequestBlocked

    return RequestBlocked(VIDEO)


def test_youtube_blocked_gets_the_captions_through_nexlev(monkeypatch, fake_job, connected, video_details):
    asked, used = youtube_says(monkeypatch, blocked()), backup_ways(monkeypatch)
    job = fake_job(YT)
    result = transcripts.run(job)
    assert asked == [VIDEO] and used == []
    assert connected.calls == [("get_video_transcript", {"videoId": VIDEO})]
    assert result["source"] == "YouTube captions (through NexLev)"
    assert result["notes"] == [f"YouTube blocked the caption request from your network, so the captions came "
                               f"through NexLev. {USED}"]
    assert [s["text"] for s in result["segments"]] == [
        "I just bought this private jet,", "and whichever one of these 100 pilots wins this video, keeps it!"]
    assert result["sound_tags"] == [{"start": 5.3, "end": 6.0, "label": "Music"}]
    assert (result["url"], result["platform"], result["language"]) == (YT, "youtube", "en")
    assert result["title"] == "100 pilots fight for a private jet" and video_details == [VIDEO]
    # the same shape as a transcript from YouTube's own captions (which always has timed lines, so paragraphs too)
    timed = [{"start": 0.0, "end": 1.0, "text": "A line."}]
    assert set(result) == set(transcripts.build_result(YT, "youtube", {}, timed, "", "en")) | {"sound_tags"}
    assert "Asking NexLev for the captions…" in job.stages


def test_youtube_blocked_and_nexlev_refusing_is_a_note_and_the_usual_backup(monkeypatch, fake_job, connected):
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    connected.tool_error = "rate_limited: weekly limit reached"
    result = transcripts.run(fake_job(YT))
    assert used == [{"force_ai": False, "translate": False}]
    assert result["source"].startswith("AI transcription")
    assert result["notes"] == [BLOCKED_NOTE, f"NexLev couldn't get the captions. {ALLOWANCE}"]


def test_youtube_blocked_and_nexlev_without_captions(monkeypatch, fake_job, connected):
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    connected.items = []
    result = transcripts.run(fake_job(YT))
    assert len(used) == 1 and result["notes"] == [BLOCKED_NOTE, "NexLev has no captions for this video."]


@pytest.mark.parametrize("outcome, note", [
    (transcripts.NoCaptions(), "This video has no YouTube captions, so it was transcribed another way."),
    ("VideoUnavailable", "YouTube's caption service didn't work for this video, so a backup method was used."),
])
def test_nexlev_isnt_asked_when_it_cant_help(monkeypatch, fake_job, connected, outcome, note):
    if outcome == "VideoUnavailable":  # deleted, private or never there: NexLev can't have its captions either
        from youtube_transcript_api import VideoUnavailable

        outcome = VideoUnavailable(VIDEO)
    youtube_says(monkeypatch, outcome)
    used = backup_ways(monkeypatch)
    result = transcripts.run(fake_job(YT))
    assert len(used) == 1 and result["notes"] == [note] and connected.calls == []


def test_youtube_working_needs_no_nexlev(monkeypatch, fake_job, connected):
    youtube_says(monkeypatch)
    result = transcripts.run(fake_job(YT))
    assert result["source"] == "YouTube captions (added by the creator)" and result["notes"] == []
    assert connected.calls == []


def test_first_asks_nexlev_before_youtube(monkeypatch, fake_job, connected):
    settings.save({"nexlev_captions": "first"})
    asked, used = youtube_says(monkeypatch), backup_ways(monkeypatch)
    result = transcripts.run(fake_job(YT))
    assert asked == [] and used == []
    assert result["source"] == "YouTube captions (through NexLev)"
    assert result["notes"] == [f"The captions came through NexLev. {USED}"]


def test_first_goes_on_with_youtube_when_nexlev_refuses(monkeypatch, fake_job, connected):
    settings.save({"nexlev_captions": "first"})
    asked = youtube_says(monkeypatch)
    connected.tool_error = "rate_limited: daily limit reached for get_video_transcript"
    result = transcripts.run(fake_job(YT))
    assert asked == [VIDEO] and result["source"] == "YouTube captions (added by the creator)"
    assert result["notes"] == [f"NexLev couldn't get the captions. {ALLOWANCE}"]


def test_first_with_youtube_blocked_too(monkeypatch, fake_job, connected):
    """NexLev is asked once, not again when YouTube blocks the app as well."""
    settings.save({"nexlev_captions": "first"})
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    connected.tool_error = "rate_limited"
    result = transcripts.run(fake_job(YT))
    assert len(used) == 1 and len(connected.calls) == 1
    assert result["notes"] == [f"NexLev couldn't get the captions. {ALLOWANCE}", BLOCKED_NOTE]


def test_nexlev_captions_in_another_language(monkeypatch, fake_job, connected):
    youtube_says(monkeypatch, blocked())
    connected.language = "German"
    result = transcripts.run(fake_job(YT, {"language": "en"}))
    assert result["language"] == "de"
    assert result["notes"][1:] == ["NexLev's captions are in German, not in your language."]


@pytest.mark.parametrize("mode, options", [
    ("first", {"translate": True, "language": "de"}),  # NexLev hands out the video's own language only
    ("blocked", {"translate": True}),
    ("off", {}),
])
def test_nexlev_left_out(monkeypatch, fake_job, connected, mode, options):
    settings.save({"nexlev_captions": mode})
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    result = transcripts.run(fake_job(YT, options))
    assert len(used) == 1 and result["notes"] == [BLOCKED_NOTE] and connected.calls == []


def test_ai_transcription_and_files_never_ask_nexlev(monkeypatch, fake_job, connected):
    settings.save({"nexlev_captions": "first"})
    asked, used = youtube_says(monkeypatch), backup_ways(monkeypatch)
    transcripts.run(fake_job(YT, {"force_ai": True}))
    assert used == [{"force_ai": True, "translate": False}] and asked == []
    monkeypatch.setattr(transcripts, "file_transcript", lambda job, upload_id, translate, lang: {"upload": upload_id})
    assert transcripts.run(fake_job("clip.mp4", {"upload_id": "u1"})) == {"upload": "u1"}
    assert connected.calls == []


def test_claude_jobs_use_nexlev_the_same_way(monkeypatch, fake_job, connected):
    youtube_says(monkeypatch, blocked())
    result = transcripts.run(fake_job(YT, {"from_claude": True}))
    assert result["source"] == "YouTube captions (through NexLev)" and len(connected.calls) == 1


@pytest.mark.parametrize("mode", ["blocked", "first"])
def test_not_connected_changes_nothing(monkeypatch, fake_job, mode):
    settings.save({"nexlev_captions": mode})
    monkeypatch.setattr(nexlev, "call", lambda *a, **k: pytest.fail("NexLev isn't connected: never asked"))
    youtube_says(monkeypatch)
    assert transcripts.run(fake_job(YT))["notes"] == []
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    result = transcripts.run(fake_job(YT, {"from_claude": True}))
    assert len(used) == 1 and result["notes"] == [BLOCKED_NOTE]


def test_cancel_while_nexlev_looks(monkeypatch, fake_job, connected):
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    connected.tool_delay = 5
    job = fake_job(YT)
    threading.Timer(0.3, job.cancel).start()
    started = time.time()
    with pytest.raises(JobCancelled):
        transcripts.run(job)
    assert time.time() - started < 3 and used == []


def test_nexlev_trouble_never_costs_the_transcript(monkeypatch, fake_job):
    """Connected, but the connecting part is missing (or something unexpected goes wrong): a note, then the usual
    way."""
    made_up_connection()
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)

    def missing():
        raise nexlev.NexLevError(nexlev.NOT_INSTALLED, nexlev.not_installed_hint())

    monkeypatch.setattr(nexlev, "_sdk", missing)
    result = transcripts.run(fake_job(YT))
    assert len(used) == 1 and result["notes"][0] == BLOCKED_NOTE
    assert result["notes"][1].startswith("NexLev couldn't get the captions. The part of Social Toolkit that "
                                         "connects to NexLev isn't installed yet. Close Social Toolkit")

    def broken(video_id, stop=None):
        raise KeyError("segments")

    monkeypatch.setattr(nexlev, "transcript", broken)
    result = transcripts.run(fake_job(YT))
    assert result["notes"] == [BLOCKED_NOTE,
                               "NexLev couldn't get the captions: something went wrong in Social Toolkit."]


# =============================================================================== Claude and paid transcription

class Downloading(Exception):
    """The sound's download began: the job was let through to AI transcription."""


def video_without_captions(monkeypatch):
    """yt-dlp finds a video with no captions; downloading its sound stops the test."""

    def start_download(*args, **kwargs):
        raise Downloading()

    @contextmanager
    def open_link(url, extra=None, download=False, notes=None, done=None, order=None):
        ydl = types.SimpleNamespace(params={}, sanitize_info=lambda info, remove_private_keys=False: info,
                                    process_ie_result=start_download)
        yield ydl, {"id": VIDEO, "title": "No captions here", "extractor_key": "Youtube", "webpage_url": YT}

    monkeypatch.setattr(transcripts, "open_link", open_link)
    monkeypatch.setattr(transcripts.whisper_engine, "transcribe", lambda *a, **k: pytest.fail("nothing is sent"))


@pytest.mark.parametrize("engine, label", [("groq", "Groq"), ("openai", "OpenAI")])
def test_claude_cant_spend_on_paid_transcription(monkeypatch, fake_job, engine, label):
    settings.save({"transcribe_engine": engine, f"{engine}_api_key": "made-up-key-for-tests"})
    video_without_captions(monkeypatch)
    youtube_says(monkeypatch, transcripts.NoCaptions())
    with pytest.raises(transcripts.PaidTranscriptionRefused) as caught:
        transcripts.run(fake_job(YT, {"from_claude": True}))
    assert friendly(caught.value) == (
        f"This video has no captions, and transcribing it would use your {label} account, which costs money.",
        PAID_HINT)


def test_claude_cant_spend_on_paid_transcription_of_any_kind(monkeypatch, fake_job, tmp_path):
    settings.save({"transcribe_engine": "openai", "openai_api_key": "made-up-key-for-tests"})
    video_without_captions(monkeypatch)
    with pytest.raises(transcripts.PaidTranscriptionRefused,
                       match="^Transcribing this video with AI would use your OpenAI account, which costs money.$"):
        transcripts.run(fake_job(YT, {"from_claude": True, "force_ai": True}))

    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"made up")
    monkeypatch.setattr(uploads, "path_for", lambda upload_id: clip)
    import toolkit.frames

    monkeypatch.setattr(toolkit.frames, "probe", lambda path: pytest.fail("the file isn't even read"))
    with pytest.raises(transcripts.PaidTranscriptionRefused,
                       match="^Transcribing this file would use your OpenAI account, which costs money.$"):
        transcripts.run(fake_job("clip.mp4", {"from_claude": True, "upload_id": "u1"}))


@pytest.mark.parametrize("change, from_claude", [
    ({"claude_can_spend": True}, True),  # the user allowed it
    ({"transcribe_engine": "local"}, True),  # free, on this computer
    ({}, False),  # the user's own job in the app
])
def test_paid_transcription_goes_ahead_when_allowed(monkeypatch, fake_job, change, from_claude):
    settings.save({"transcribe_engine": "groq", "groq_api_key": "made-up-key-for-tests", **change})
    video_without_captions(monkeypatch)
    with pytest.raises(Downloading):
        transcripts.media_transcript(fake_job(YT, {"from_claude": from_claude}), YT, "en", False, False, "youtube")


def test_captions_are_always_allowed_for_claude(monkeypatch, fake_job):
    settings.save({"transcribe_engine": "groq", "groq_api_key": "made-up-key-for-tests"})
    youtube_says(monkeypatch)
    assert transcripts.run(fake_job(YT, {"from_claude": True}))["source"].startswith("YouTube captions")


def test_a_reddit_video_says_how_to_allow_it(monkeypatch, fake_job):
    def refused(*args, **kwargs):
        raise transcripts.PaidTranscriptionRefused("Transcribing it would cost money.", "Allow it in Settings.")

    monkeypatch.setattr(transcripts, "media_transcript", refused)
    monkeypatch.setattr(transcripts.reddit, "video_playlists", lambda post: [])
    notes = []
    post = {"permalink": "https://www.reddit.com/r/videos/comments/abc/a_video/"}
    assert transcripts._reddit_video_transcript(fake_job(post["permalink"]), post, "en", False, False, notes) is None
    assert notes == ["The video in this post couldn't be transcribed: Transcribing it would cost money. "
                     "Allow it in Settings."]


# =============================================================================== through the app's job queue

def poll(client, job_id: str, timeout: float = 15) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs?ids={job_id}").json()["jobs"][0]
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.05)
    raise AssertionError("the job didn't finish")


def test_a_transcript_job_gets_the_captions_through_nexlev(client, monkeypatch, connected):
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": [YT]}).json()["jobs"][0]
    done = poll(client, job["id"])
    assert done["status"] == "done", done
    assert done["result"]["source"] == "YouTube captions (through NexLev)" and used == []
    assert done["result"]["notes"][0].endswith(USED)


def test_cancelling_a_job_stops_the_nexlev_lookup(client, monkeypatch, connected):
    youtube_says(monkeypatch, blocked())
    used = backup_ways(monkeypatch)
    connected.tool_delay = 5
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": [YT]}).json()["jobs"][0]
    end = time.time() + 5
    while not connected.calls and time.time() < end:  # NexLev is looking
        time.sleep(0.05)
    started = time.time()
    assert client.post(f"/api/jobs/{job['id']}/cancel", headers=H).status_code == 200
    assert poll(client, job["id"])["status"] == "cancelled"
    assert time.time() - started < 3 and used == []


def test_youtube_blocked_and_every_way_failing_says_why_nexlev_didnt_help(monkeypatch, fake_job, connected):
    """YouTube blocks the app, NexLev turned the sign-in down, and the backup ways fail too: the error says what to
    do about NexLev (the way round YouTube's block), not only what the last way said."""
    youtube_says(monkeypatch, blocked())
    connected.refuse_access = True

    def media_transcript(job, url, lang, translate, force_ai, platform, progress=(0.0, 1.0)):
        raise ToolkitError("YouTube wants to confirm you're not a robot.", "Try again in an hour.")

    monkeypatch.setattr(transcripts, "media_transcript", media_transcript)
    with pytest.raises(ToolkitError) as caught:
        transcripts.run(fake_job(YT))
    assert friendly(caught.value) == (
        "YouTube wants to confirm you're not a robot. NexLev couldn't get the captions. NexLev didn't accept your "
        "sign-in. Open Settings > NexLev and press Connect NexLev again.", "Try again in an hour.")


def test_youtube_blocking_its_captions_isnt_called_no_captions(monkeypatch, fake_job, connected):
    """Claude may not use the paid transcription, and YouTube blocked the captions: the video may well have them."""
    settings.save({"transcribe_engine": "groq", "groq_api_key": "made-up-key-for-tests"})
    video_without_captions(monkeypatch)
    youtube_says(monkeypatch, blocked())
    connected.tool_error = "rate_limited: weekly limit reached"
    with pytest.raises(transcripts.PaidTranscriptionRefused) as caught:
        transcripts.run(fake_job(YT, {"from_claude": True}))
    assert friendly(caught.value) == (
        "YouTube blocked the caption request from your network, and transcribing the video instead would use your "
        f"Groq account, which costs money. NexLev couldn't get the captions. {ALLOWANCE}", PAID_HINT)

    nexlev.disconnect()  # without NexLev: nothing about it
    with pytest.raises(transcripts.PaidTranscriptionRefused) as caught:
        transcripts.run(fake_job(YT, {"from_claude": True}))
    assert friendly(caught.value) == (
        "YouTube blocked the caption request from your network, and transcribing the video instead would use your "
        "Groq account, which costs money.", PAID_HINT)


def test_a_claude_job_that_would_cost_money_fails_plainly(client, monkeypatch):
    settings.save({"transcribe_engine": "groq", "groq_api_key": "made-up-key-for-tests"})
    video_without_captions(monkeypatch)
    youtube_says(monkeypatch, transcripts.NoCaptions())
    job = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": [YT],
                                                    "options": {"from_claude": True}}).json()["jobs"][0]
    done = poll(client, job["id"])
    assert done["status"] == "error"
    assert (done["error"], done["hint"]) == (
        "This video has no captions, and transcribing it would use your Groq account, which costs money.", PAID_HINT)
