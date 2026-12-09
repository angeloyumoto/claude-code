"""Web page fixes, round 2: Claude sign-in status, a full disk while uploading, and the new page controls."""

import errno
import json
import re
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from toolkit import server, settings, uploads, vision

H = {"X-Toolkit": "1"}
RAW = {**H, "Content-Type": "application/octet-stream", "X-File-Name": "clip.mp4"}
WEB = Path(__file__).resolve().parent.parent / "web"
DISK_FULL = "Your disk is full, so the file couldn't be saved. Free some space and try again."


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def no_network(monkeypatch):
    """Any attempt to open a connection fails the test (the status check must never reach the internet)."""
    def refuse(*args, **kwargs):
        raise AssertionError("tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def no_sign_in(monkeypatch, tmp_path):
    """No `ant auth login` profile from this computer: the SDK looks in an empty folder instead."""
    folder = tmp_path / "anthropic-config"
    folder.mkdir()
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(folder))


def claude_ready(client) -> bool:
    r = client.get("/api/status")
    assert r.status_code == 200
    return r.json()["claude_ready"]


# ---------------------------------------------------------------- claude_ready in /api/status

def test_claude_not_ready_without_any_credentials(client, no_network, no_sign_in):
    assert claude_ready(client) is False


def test_claude_ready_with_a_saved_key(client, no_network, no_sign_in):
    settings.save({"anthropic_api_key": "sk-ant-test-not-a-real-key-1234"})
    assert claude_ready(client) is True


def test_claude_ready_with_the_environment_key(client, no_network, no_sign_in, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-env-key-5678")
    assert claude_ready(client) is True


def test_claude_ready_with_a_sign_in(client, no_network, monkeypatch):
    # An `ant auth login` sign-in shows up as the client's credentials (no key, no token).
    signed_in = SimpleNamespace(api_key=None, auth_token=None, credentials=object())
    monkeypatch.setattr(vision.ClaudeProvider, "_client", lambda self: (None, signed_in))
    assert claude_ready(client) is True
    nothing = SimpleNamespace(api_key=None, auth_token=None, credentials=None)
    monkeypatch.setattr(vision.ClaudeProvider, "_client", lambda self: (None, nothing))
    assert claude_ready(client) is False


def test_claude_ready_uses_the_saved_model_and_key(client, monkeypatch):
    seen = {}

    def check(self):
        seen.update(model=self.model, key=self.api_key)

    monkeypatch.setattr(vision.ClaudeProvider, "check_ready", check)
    settings.save({"anthropic_api_key": "sk-ant-test-key-abcd", "claude_model": "claude-haiku-5-5"})
    assert claude_ready(client) is True
    assert seen == {"model": "claude-haiku-5-5", "key": "sk-ant-test-key-abcd"}


@pytest.mark.parametrize("error", [RuntimeError("anything at all"), ValueError("bad"), TypeError("odd"),
                                   OSError("broken sign-in file")])
def test_claude_ready_never_breaks_the_status(client, monkeypatch, error):
    def boom(self):
        raise error

    monkeypatch.setattr(vision.ClaudeProvider, "check_ready", boom)
    assert claude_ready(client) is False


def test_claude_ready_with_a_proxy_claude_cant_use(client, no_network, no_sign_in):
    settings.save({"anthropic_api_key": "sk-ant-test-key-9999", "proxy": "socks5://127.0.0.1:9"})
    assert isinstance(claude_ready(client), bool)  # answers (true or false), never fails and sends nothing


def test_claude_not_ready_without_the_connector(client, monkeypatch):
    real = server._has_module
    monkeypatch.setattr(server, "_has_module", lambda name: False if name == "anthropic" else real(name))
    settings.save({"anthropic_api_key": "sk-ant-test-key-1234"})
    s = client.get("/api/status").json()
    assert s["claude_ready"] is False and s["claude_connector"] is False


# ---------------------------------------------------------------- a full disk while uploading

def disk_full(*args, **kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_disk_full_while_writing_the_upload(client, monkeypatch):
    monkeypatch.setattr(uploads.Writer, "write", disk_full)
    r = client.post("/api/upload", content=b"x" * 5000, headers=RAW)
    assert r.status_code == 507 and r.json()["detail"] == DISK_FULL
    assert not uploads.upload_root().exists() or list(uploads.upload_root().iterdir()) == []  # nothing left over


def test_disk_full_before_the_upload_starts(client, monkeypatch):
    monkeypatch.setattr(uploads, "Writer", disk_full)
    r = client.post("/api/upload", content=b"abc", headers=RAW)
    assert r.status_code == 507 and r.json()["detail"] == DISK_FULL


def test_disk_full_with_a_form_upload(client, monkeypatch):
    monkeypatch.setattr(uploads, "save", disk_full)
    r = client.post("/api/upload", files={"file": ("clip.mp4", b"abc", "video/mp4")}, headers=H)
    assert r.status_code == 507 and r.json()["detail"] == DISK_FULL


def test_other_save_errors_keep_their_message(client, monkeypatch):
    def no_permission(*args, **kwargs):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(uploads.Writer, "write", no_permission)
    r = client.post("/api/upload", content=b"abc", headers=RAW)
    assert r.status_code == 500 and r.json()["detail"].startswith("Couldn't save the file:")
    assert "Permission denied" in r.json()["detail"]


# ---------------------------------------------------------------- the page

def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_settings_has_the_gemini_listen_box():
    page = read("index.html")
    row = page[page.index('id="s-gemini-row"'):page.index('id="s-openai-v-row"')]
    assert 'type="checkbox" id="s-gemini-listen"' in row
    assert "Let Gemini listen to the sound too" in row
    assert ("Gemini also gets the video's audio, so it can describe music, sound effects and tone of voice. "
            "Uses more of your free allowance.") in row
    app = read("app.js")
    assert "gemini_listen: $('#s-gemini-listen').checked" in app  # sent as a JSON boolean
    assert "s.gemini_listen !== false" in app  # missing means on


def test_page_shows_the_new_describe_outputs():
    app = read("app.js")
    for text in ("'Shot list (spreadsheet)'", "'A/V script'", "files.csv", "files.av", "['sound', 'Sound']",
                 "'Pacing'", "'B-roll and stock footage ideas'", "'Items and products'", "'Sounds'",
                 "r.frame_interval", "'A frame every '", "r.people", "s.b_roll", "s.items", "r.sounds"):
        assert text in app, text
    for label in ("'Speech: captions'", "'No speech found'", "'No sound'", "'Speech not transcribed (see notes)'"):
        assert label in app, label
    assert "r.provider === 'none'" in app
    assert "STATUS.claude_ready" in app
    assert "innerHTML" not in app.replace("el.innerHTML = ICON_PATHS[name]", "")  # AI text never becomes markup


def test_upload_rows_update_in_place():
    app = read("app.js")
    draw = app[app.index("function draw(item)"):app.index("function next()")]
    assert "item.drawn === item.state" in draw and "item.bar.style.width" in draw and "item.pct.textContent" in draw
    assert "title: item.error" in draw


def hex_color(block: str, token: str) -> str:
    return re.search(rf"{re.escape(token)}:\s*(#[0-9a-fA-F]{{6}})", block).group(1)


def contrast(a: str, b: str) -> float:
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_upload_error_text_is_readable_in_light_and_dark():
    css = read("style.css")
    light = css[css.index(":root {"):css.index("@media (prefers-color-scheme: dark)")]
    dark_start = css.index("@media (prefers-color-scheme: dark)")
    dark = css[dark_start:css.index("\n}\n", dark_start)]
    for block in (light, dark):
        assert contrast(hex_color(block, "--critical-text"), hex_color(block, "--surface-2")) >= 4.5
    rule = re.search(r"\.upload-row \.bad \{([^}]*)\}", css).group(1)
    assert "var(--critical-text)" in rule and "ellipsis" not in rule and "nowrap" not in rule


def test_settings_post_accepts_the_page_body(client):
    """A save can hold several settings at once (the page now sends each change on its own); gemini_listen goes
    as true or false."""
    body = {"describe_provider": "claude", "gemini_model": "", "gemini_listen": False, "describe_language": "English"}
    r = client.post("/api/settings", json=body, headers=H)
    assert r.status_code == 200, r.text
    assert r.json().get("gemini_listen", False) is False  # stored once the back end knows the setting
    assert json.loads(settings.SETTINGS_FILE.read_text(encoding="utf-8"))["describe_provider"] == "claude"


def save_handler() -> str:
    """Settings save as they change (no Save button since setup round 1): every change goes through saveSettings."""
    js = read("app.js")
    start = js.index("function saveSettings(")
    return js[start:js.index("\n  }\n", start)]


def test_saving_settings_keeps_the_ai_picked_in_the_describe_tab():
    """A save moves the Describe/Transcripts menus only when the saved default itself changed, so a key added
    through the Describe tab's 'Open Settings' link doesn't switch the AI the user picked back to the default."""
    code = save_handler()
    assert "$('#v-provider').value = SETTINGS.describe_provider" not in code
    assert re.search(r"if \(s\.describe_provider !== before\.describe_provider\) \$\('#v-provider'\)\.value", code)
    assert re.search(r"if \(s\.describe_language !== before\.describe_language\) \$\('#v-language'\)\.value", code)
    assert re.search(r"if \(s\.transcript_language !== before\.transcript_language\) \$\('#t-lang'\)\.value", code)
    assert code.index("const before = SETTINGS") < code.index("api.post('/api/settings'")


def test_narrow_windows_fit_download_rows_and_settings():
    """At phone width the Download tab's buttons wrap under the file name as one group, and a long menu
    option in Settings can't widen the page."""
    js, css = read("app.js"), read("style.css")
    row = js[js.index("h('div', { class: 'file saved-file' }"):]
    group = row[row.index("h('span', { class: 'file-actions' }"):row.index("'Save copy')")]
    assert "'Open'" in group and "'Show in folder'" in group and "?download=1" in group
    assert re.search(r"\.saved-file \{[^}]*flex-wrap: wrap", css)
    assert re.search(r"\.saved-file \.name \{[^}]*flex: 1 1 \d+px", css)
    assert re.search(r"\.file-actions \{[^}]*flex-wrap: wrap[^}]*margin-left: auto", css)
    shrink = re.search(r"([^\n{}]*)\{ grid-template-columns: minmax\(0, 1fr\); \}", css).group(1)
    for selector in (".panel", ".files", ".settings-grid", ".setting"):
        assert selector in [s.strip() for s in shrink.split(",")]
