"""Web page round 3: on-screen text in Describe, "Check login", the setup list, support details and upload stops."""

import asyncio
import errno
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from toolkit import applog, ocr, server, settings, uploads, ytdlp_utils

H = {"X-Toolkit": "1"}
WEB = Path(__file__).resolve().parent.parent / "web"
COOKIES = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tLOGIN_INFO\tx\n"
REPORT = {"configured": True, "ok": True, "source": "browser", "browser": "firefox", "profile": "abc.default",
          "total": 12, "sites": {"youtube": True, "instagram": False}, "problem": None, "warnings": [],
          "summary": "Firefox (profile abc.default): looks logged in to YouTube. Not logged in to Instagram."}


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


def page(name):
    return (WEB / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- server

def test_status_has_the_new_fields(client, monkeypatch):
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ytdlp_utils, "js_runtime_available", lambda: True)
    s = client.get("/api/status").json()
    assert s["platform"] == server.sys.platform
    assert s["ocr"] is True and s["js_runtime"] is True
    assert s["folder_ok"] is True and s["folder_problem"] is None


def test_status_without_ocr_or_youtube_helper(client, monkeypatch):
    monkeypatch.setattr(ocr, "available", lambda: False)
    monkeypatch.setattr(ytdlp_utils, "js_runtime_available", lambda: False)
    s = client.get("/api/status").json()
    assert s["ocr"] is False and s["js_runtime"] is False


def test_status_names_the_mac_privacy_block(client, monkeypatch):
    def blocked():
        raise PermissionError(errno.EPERM, "Operation not permitted", "/Users/ana/Downloads/Social Toolkit")

    monkeypatch.setattr(settings, "download_dir", blocked)
    monkeypatch.setattr(server.sys, "platform", "darwin")  # settings.is_mac_privacy_block reads the same module
    s = client.get("/api/status").json()
    assert s["folder_ok"] is False and s["folder_problem"] == "mac_privacy"


def test_status_other_folder_trouble_is_not_the_mac_block(client, monkeypatch):
    def missing():
        raise OSError(errno.ENOENT, "No such drive")

    monkeypatch.setattr(settings, "download_dir", missing)
    s = client.get("/api/status").json()
    assert s["folder_ok"] is False and s["folder_problem"] is None


def test_check_login_runs_the_check(client, monkeypatch):
    calls = []
    monkeypatch.setattr(ytdlp_utils, "check_login", lambda: calls.append(1) or dict(REPORT))
    r = client.post("/api/cookies/check", headers=H)
    assert r.status_code == 200 and r.json() == REPORT and calls == [1]


def test_check_login_needs_the_app_header(client, monkeypatch):
    monkeypatch.setattr(ytdlp_utils, "check_login", lambda: pytest.fail("must not run"))
    assert client.post("/api/cookies/check").status_code == 403


def test_cookie_upload_says_what_the_file_is_logged_in_to(client, monkeypatch):
    report = {**REPORT, "source": "file", "browser": None, "summary": "Your cookies.txt file: looks logged in to YouTube."}
    monkeypatch.setattr(ytdlp_utils, "check_login", lambda: dict(report))
    r = client.post("/api/cookies", headers=H, files={"file": ("cookies.txt", COOKIES.encode(), "text/plain")})
    body = r.json()
    assert r.status_code == 200 and body["cookies_file"] is True
    assert body["login"]["summary"] == report["summary"]
    assert settings.COOKIES_FILE.read_text(encoding="utf-8") == COOKIES


def test_cookie_upload_reads_the_real_file(client):
    """With the real check: the uploaded file is read, and its YouTube login is found (nothing is fetched)."""
    r = client.post("/api/cookies", headers=H, files={"file": ("cookies.txt", COOKIES.encode(), "text/plain")})
    login = r.json()["login"]
    assert login["source"] == "file" and login["total"] == 1 and isinstance(login["summary"], str)


def test_support_details(client, monkeypatch):
    seen = {}

    def details(status):
        seen.update(status)
        return "Social Toolkit 1.0.0\nLast 1 lines of the log:\nhello\n"

    monkeypatch.setattr(applog, "support_details", details)
    r = client.get("/api/support-details")
    assert r.status_code == 200 and r.json() == {"text": "Social Toolkit 1.0.0\nLast 1 lines of the log:\nhello\n"}
    assert seen["version"] and "ytdlp" in seen and "ocr" in seen  # it gets the same answer as /api/status


def test_support_details_real_text_has_no_saved_key(client):
    settings.save({"groq_api_key": "gsk_secret_key_1234567890"})
    text = client.get("/api/support-details").json()["text"]
    assert text.startswith("Social Toolkit") and "gsk_secret_key_1234567890" not in text


def _disconnecting_request(chunks):
    """A raw upload whose browser goes away after sending the given pieces."""
    messages = [{"type": "http.request", "body": c, "more_body": True} for c in chunks]
    messages.append({"type": "http.disconnect"})

    async def receive():
        return messages.pop(0)

    scope = {"type": "http", "method": "POST", "path": "/api/upload", "query_string": b"",
             "headers": [(b"content-type", b"application/octet-stream"), (b"x-file-name", b"clip.mp4")]}
    return Request(scope, receive)


def test_stopped_upload_is_quiet_and_cleaned_up():
    response = asyncio.run(server.upload_file(_disconnecting_request([b"x" * 1000, b"y" * 1000])))
    assert response.status_code == 400  # no exception, so no traceback in the log
    root = uploads.upload_root()
    assert not root.exists() or not any(root.iterdir())  # the part already written was removed


def test_stopped_form_upload_is_quiet():
    scope = {"type": "http", "method": "POST", "path": "/api/upload", "query_string": b"",
             "headers": [(b"content-type", b"multipart/form-data; boundary=abc")]}
    messages = [{"type": "http.request", "body": b"--abc\r\nContent-Disposition: form-data; name=\"file\"; "
                                                  b"filename=\"a.mp4\"\r\n\r\nxx", "more_body": True},
                {"type": "http.disconnect"}]

    async def receive():
        return messages.pop(0)

    response = asyncio.run(server.upload_file(Request(scope, receive)))
    assert response.status_code == 400


# ---------------------------------------------------------------- page texts

def test_describe_shows_on_screen_text_and_frame_words():
    js = page("app.js")
    assert "'On-screen text, word for word'" in js
    assert "r.on_screen_text" in js and "Array.isArray(r.on_screen_text)" in js  # null or missing shows nothing
    assert "'. Text on screen: ' + words.join(' | ')" in js
    assert re.search(r"\[top, notes, toolbar, summary, pacing, bRoll, items, sounds, onScreen, timeline", js)


def test_settings_login_card_texts():
    html = page("index.html")
    assert re.search(r'<button[^>]*id="s-cookie-check"[^>]*>Check login</button>', html)
    assert ("Used for Instagram, Facebook and Reddit, and for YouTube only when a video needs a login (age-restricted, "
            "members-only or a robot check).") in html
    assert "On Windows, Chrome, Edge and Brave lock away their logins so no other app can read them" in html
    assert "Safari needs a one-time Mac permission: open System Settings &gt; Privacy &amp; Security &gt; Full Disk Access" in html
    assert "lock their login data while open" not in html  # the old note is gone


def test_settings_browser_menu_follows_the_system():
    js = page("app.js")
    # Round 5: Chrome, Edge and Brave can't be picked on Windows; their name points to the Chrome steps
    assert "' (use the steps below)'" in js and "' (not on Windows)'" not in js
    assert "'Safari (needs Mac permission)'" in js
    assert "platform === 'win32'" in js and "platform === 'darwin'" in js
    assert "api.post('/api/cookies/check')" in js
    # Round 5: each upload also says which sites it added, replaced or kept (see tests/test_web_round5_logins.py)
    assert ("const { login: report, added: newSites, replaced: oldSites, kept: keptSites, no_login: _, skipped: left,\n"
            "          ...rest } = await api.upload('/api/cookies', form);") in js


def test_setup_list_texts():
    js = page("app.js")
    assert "row('YouTube helper'," in js and "YouTube helper (Deno)" not in js
    assert "' (nightly build)'" in js
    assert "'ocr' in STATUS ? row('On-screen text reader'" in js
    assert "STATUS.folder_problem === 'mac_privacy'" in js
    assert ("macOS is blocking the app from saving in this folder. Open System Settings > Privacy & Security > "
            "Files and Folders > Terminal") in js


def test_support_button_and_toast():
    html, js = page("index.html"), page("app.js")
    assert re.search(r'<button[^>]*id="s-support"[^>]*>Copy details for support</button>', html)
    assert ("'Copied. It includes the links of videos that failed, but not your keys, passwords or the name of "
            "your user folder.'") in js
    assert "api.get('/api/support-details')" in js


def test_layout_leftovers():
    html, css = page("index.html"), page("style.css")
    assert ">Large (best, slowest)</option>" in html and "most accurate, slowest" not in html
    assert re.search(r"\.options \.field select \{[^}]*min-width: 0", css)


def test_setup_list_keeps_whole_words_on_a_narrow_phone():
    """At 320 px the labels wrap so the values keep room for whole words; a too-long token can still wrap."""
    css = page("style.css")
    rule = lambda sel: re.search(re.escape(sel) + r" \{([^}]*)\}", css).group(1)
    assert "grid-template-columns: auto minmax(min(9em, 55%), 1fr)" in rule(".status-list")
    assert "max-content" not in rule(".status-list")
    dd = rule(".status-list dd")
    assert "min-width: 0" in dd and "overflow-wrap: anywhere" in dd and "align-items: flex-start" in dd
    assert "flex: none" in rule(".status-list svg") and "margin-top: 3px" in rule(".status-list svg")


def test_new_text_goes_in_as_plain_text():
    """Text from the server or the AI is never inserted as HTML: the only innerHTML is the app's own icons."""
    js = page("app.js")
    assert re.findall(r"\.innerHTML\s*=", js) == [".innerHTML ="]
    assert "insertAdjacentHTML" not in js and "outerHTML" not in js


def test_final_small_page_fixes():
    js, html = page("app.js"), page("index.html")
    # Download results show their notes (skipped videos, photo slideshows, login notes).
    download = js.split("function renderDownload", 1)[1].split("\n  }\n", 1)[0]
    assert "(r.notes || []).length ? h('ul', { class: 'notes' }" in download
    # The Windows note (round 5: the Chrome steps) shows only on Windows (or an older server); the cookies.txt tip
    # shows everywhere else (the steps include it).
    assert "steps.hidden = !!platform && platform !== 'win32';" in js
    assert "$('#s-cookies-txt-note').hidden = !steps.hidden;" in js
    assert 'id="s-cookies-txt-note"' in html
    # Check login keeps the keyboard focus while it runs.
    check = js.split("$('#s-cookie-check')", 1)[1].split("function fillSettings", 1)[0]
    assert "button.setAttribute('aria-disabled', 'true');" in check and "button.disabled = true" not in check
