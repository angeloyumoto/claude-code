"""The local web server: security checks, settings, files, thumbnails and the job flow."""

import time

import pytest
from fastapi.testclient import TestClient

from toolkit import server, settings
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
