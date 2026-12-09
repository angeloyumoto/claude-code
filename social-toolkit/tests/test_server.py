"""The local web server: security checks, settings, files, thumbnails and the job flow."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from toolkit import nexlev, server, settings
from toolkit.errors import ToolkitError

H = {"X-Toolkit": "1"}


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


def poll(client, job_id, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs?ids={job_id}").json()["jobs"][0]
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.02)
    raise AssertionError("job didn't finish")


def test_page_and_static_files(client):
    r = client.get("/")
    assert r.status_code == 200 and "Social Toolkit" in r.text and r.headers["cache-control"] == "no-store"
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_no_other_website_can_show_the_app_inside_its_own_page(client):
    """Shown unseen under another site's buttons, the app's switches ("Let Claude use paid services") could be
    clicked without the user knowing."""
    for path in ("/", "/static/app.js", "/static/style.css", "/api/status", "/api/settings"):
        headers = client.get(path).headers
        assert headers["x-frame-options"] == "DENY", path
        assert headers["content-security-policy"] == "frame-ancestors 'none'", path
    # A page with its own, stricter rules keeps them
    callback = client.get(nexlev.CALLBACK_PATH, params={"state": "x", "code": "y"}).headers
    assert callback["content-security-policy"].startswith("default-src 'none'; ")
    assert callback["content-security-policy"].endswith("; frame-ancestors 'none'")


def page_links(page: str) -> dict:
    return dict(re.findall(r'"/static/(app\.js|style\.css)\?v=(\w+)"', page))


def test_after_an_update_the_browser_runs_the_new_page_code(client, monkeypatch, tmp_path):
    """The page is never kept (no-store), but a browser kept app.js and style.css without asking for hours, so the
    new page ran with the old code. Their links now name the files' version, and the browser asks about them each
    time."""
    page = client.get("/").text
    links = page_links(page)
    for name in ("app.js", "style.css"):
        assert links[name] == hashlib.sha256((server.WEB_DIR / name).read_bytes()).hexdigest()[:12]
        assert page.count(f"/static/{name}") == 1  # the only link to it has the version
        r = client.get(f"/static/{name}?v={links[name]}")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
        assert client.get(f"/static/{name}", headers={"If-None-Match": r.headers["etag"]}).status_code == 304
    # A changed file gets a new link; the other one keeps its own
    web = tmp_path / "web"
    shutil.copytree(server.WEB_DIR, web)
    monkeypatch.setattr(server, "WEB_DIR", web)
    assert page_links(client.get("/").text) == links
    (web / "app.js").write_text((web / "app.js").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    after = page_links(client.get("/").text)
    assert after["app.js"] != links["app.js"] and after["style.css"] == links["style.css"]


# A fresh Python where loading NexLev's files fails with an error that isn't about a missing package
BROKEN_NEXLEV = textwrap.dedent("""
    import importlib.abc, importlib.machinery, json, sys
    from pathlib import Path

    class Broken(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, name, path=None, target=None):
            if name in ("toolkit.nexlev", "toolkit.nexlev_api"):
                return importlib.machinery.ModuleSpec(name, self)

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            raise RuntimeError("something in " + module.__name__ + " went wrong")

    sys.path.insert(0, sys.argv[1])
    sys.meta_path.insert(0, Broken())
    from toolkit import settings  # this test's own data folder, as in conftest.py
    data = Path(sys.argv[2]) / "data"
    settings.DATA_DIR, settings.SETTINGS_FILE, settings.COOKIES_FILE = data, data / "settings.json", data / "cookies.txt"
    settings.MODELS_DIR, settings.TEMP_DIR, settings.CACHE_DIR = data / "models", data / "tmp", data / "cache"
    settings.DEFAULTS["download_dir"] = str(Path(sys.argv[2]) / "downloads")
    from fastapi.testclient import TestClient
    from toolkit import applog, server, transcripts
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as client:
        status = client.get("/api/status")
        print(json.dumps({"status": status.status_code, "nexlev": status.json()["nexlev"],
                          "card": client.get("/api/nexlev/status").status_code,
                          "settings": client.get("/api/settings").status_code,
                          "missing": [server.nexlev, server.nexlev_api, transcripts.nexlev],
                          "captions_from_nexlev": transcripts._nexlev_mode(),
                          "log": applog.log_path().read_text(encoding="utf-8")}))
""")


def test_the_app_starts_whatever_goes_wrong_in_nexlevs_files(tmp_path):
    done = subprocess.run([sys.executable, "-c", BROKEN_NEXLEV, str(server.WEB_DIR.parent), str(tmp_path)],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout.splitlines()[-1])
    assert got["status"] == 200 and got["settings"] == 200
    assert got["nexlev"] == {"connected": False, "account": None, "needs_sign_in": False, "captions": "blocked"}
    assert got["card"] == 404 and got["missing"] == [None, None, None] and got["captions_from_nexlev"] == "off"
    # Why, for support
    assert "NexLev's part of the app couldn't be loaded" in got["log"]
    assert "RuntimeError: something in toolkit.nexlev went wrong" in got["log"]
    assert "The NexLev card's part of the app couldn't be loaded" in got["log"]


def test_status(client):
    s = client.get("/api/status").json()
    assert s["app"] == "Social Toolkit" and s["ffmpeg"] is True and s["ytdlp"]


def test_rejects_other_host_names(client):
    assert client.get("/api/status", headers={"Host": "evil.example.com"}).status_code == 400


def test_writes_need_the_app_header(client):
    assert client.post("/api/settings", json={"proxy": ""}).status_code == 403
    assert client.post("/api/jobs", json={"type": "download", "urls": "https://x.com/a/status/1"}).status_code == 403
    assert client.delete("/api/cookies").status_code == 403
    assert client.post("/api/settings", json={"proxy": ""}, headers=H).status_code == 200


def test_settings_round_trip_never_returns_secrets(client):
    r = client.post("/api/settings", json={"youtube_api_key": "AIzaSySECRET1234", "whisper_model": "base"}, headers=H)
    assert r.status_code == 200 and "AIzaSySECRET1234" not in r.text
    got = client.get("/api/settings").json()
    assert got["youtube_api_key_set"] is True and got["whisper_model"] == "base"
    assert got["youtube_api_key"] == "" and "AIzaSySECRET1234" not in str(got)
    assert client.get("/api/settings").headers["cache-control"] == "no-store"
    bad = client.post("/api/settings", json={"transcribe_engine": "nope"}, headers=H)
    assert bad.status_code == 400 and "Unknown" in bad.json()["detail"]


def test_cookie_upload_and_delete(client):
    good = ".instagram.com\tTRUE\t/\tTRUE\t2000000000\tsessionid\tabc\n"
    r = client.post("/api/cookies", files={"file": ("cookies.txt", good, "text/plain")}, headers=H)
    assert r.status_code == 200 and r.json()["cookies_file"] is True
    assert settings.COOKIES_FILE.read_text().startswith("# Netscape HTTP Cookie File")
    bad = client.post("/api/cookies", files={"file": ("x.txt", "hello world", "text/plain")}, headers=H)
    assert bad.status_code == 400
    assert client.delete("/api/cookies", headers=H).json()["cookies_file"] is False


def test_job_flow_success(client, monkeypatch):
    def fake_transcript(job):
        job.update(0.5, "Working")
        return {"title": "Done!", "url": job.url, "language": job.options.get("language")}

    monkeypatch.setitem(server.RUNNERS, "transcript", fake_transcript)
    r = client.post("/api/jobs", headers=H, json={
        "type": "transcript", "options": {"language": "es"},
        "urls": "https://youtu.be/dQw4w9WgXcQ\nnot a link\nhttps://www.tiktok.com/@a/video/123"})
    jobs = r.json()["jobs"]
    assert [j["url"] for j in jobs] == ["https://youtu.be/dQw4w9WgXcQ", "https://www.tiktok.com/@a/video/123"]
    done = poll(client, jobs[0]["id"])
    assert done["status"] == "done" and done["result"]["language"] == "es"


def test_job_flow_error_and_cancel(client, monkeypatch):
    def failing(job):
        raise ToolkitError("Nope.", "Try this instead.")

    def slow(job):
        for _ in range(500):
            job.check_cancel()
            time.sleep(0.01)

    monkeypatch.setitem(server.RUNNERS, "download", failing)
    monkeypatch.setitem(server.RUNNERS, "analytics", slow)
    job = client.post("/api/jobs", headers=H, json={"type": "download", "urls": ["https://x.com/a/status/1"]}).json()
    failed = poll(client, job["jobs"][0]["id"])
    assert failed["status"] == "error" and failed["error"] == "Nope." and failed["hint"] == "Try this instead."

    many = "https://www.youtube.com/@a https://www.youtube.com/@b"
    job = client.post("/api/jobs", headers=H, json={"type": "analytics", "urls": many}).json()["jobs"]
    assert len(job) == 1  # analytics takes one link at a time
    assert client.post(f"/api/jobs/{job[0]['id']}/cancel", headers=H).status_code == 200
    assert poll(client, job[0]["id"])["status"] == "cancelled"
    assert client.post("/api/jobs/doesnotexist/cancel", headers=H).status_code == 404


def test_job_needs_a_link(client):
    r = client.post("/api/jobs", headers=H, json={"type": "download", "urls": "hello"})
    assert r.status_code == 400
    assert client.post("/api/jobs", headers=H, json={"type": "hack", "urls": "https://x.com"}).status_code == 422


def test_files_are_served_only_from_the_download_folder(client, isolated_data, tmp_path):
    folder = settings.download_dir()
    (folder / "sub").mkdir()
    (folder / "sub" / "clip one.mp4").write_bytes(b"video-bytes")
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret")
    r = client.get("/api/files/sub/clip%20one.mp4")
    assert r.status_code == 200 and r.content == b"video-bytes"
    assert "attachment" in client.get("/api/files/sub/clip%20one.mp4?download=1").headers["content-disposition"]
    for attempt in ("/api/files/../secret.txt", "/api/files/..%2Fsecret.txt", "/api/files/%2e%2e/secret.txt",
                    "/api/files/sub/../../secret.txt", "/api/files/", "/api/files/sub"):
        assert client.get(attempt).status_code == 404, attempt
    assert client.post("/api/open-folder", json={"path": "../secret.txt"}, headers=H).status_code == 404


def test_thumbnail_relay_only_fetches_known_image_hosts(client, monkeypatch):
    fetched = []

    class FakeRaw:
        def read(self, n, decode_content=True):
            return b"\x89PNG fake"

    class FakeResp:
        status_code = 200
        headers = {"content-type": "image/png"}
        raw = FakeRaw()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_get(url, **kwargs):
        fetched.append((url, kwargs["headers"].get("Referer")))
        return FakeResp()

    monkeypatch.setattr(server.requests, "get", fake_get)
    for bad in ("http://i.ytimg.com/vi/x/mq.jpg", "https://evil.com/x.png", "https://ytimg.com.evil.com/x.png",
                "https://localhost/x.png", "https://127.0.0.1/x.png", "file:///etc/passwd"):
        assert client.get("/api/thumb", params={"url": bad}).status_code == 400, bad
    assert fetched == []
    r = client.get("/api/thumb", params={"url": "https://p16-sign.tiktokcdn-us.com/a.png"})
    assert r.status_code == 200 and r.content == b"\x89PNG fake" and "max-age" in r.headers["cache-control"]
    assert fetched == [("https://p16-sign.tiktokcdn-us.com/a.png", "https://www.tiktok.com/")]
