"""Fixes from the web and server review: download folder checks, link limits, old uploads, earlier folders."""

import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from toolkit import server, settings, uploads

H = {"X-Toolkit": "1"}


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


def store(**values):
    """Write settings.json directly, as an older version of the app (or a hand edit) would have."""
    settings.ensure_dirs()
    settings.SETTINGS_FILE.write_text(json.dumps(values), encoding="utf-8")
    settings._cache = None


# ---------------------------------------------------------------- the download folder

def test_status_still_answers_when_the_download_folder_cant_be_used(client, tmp_path):
    blocker = tmp_path / "not-a-folder.txt"
    blocker.write_text("x")
    store(download_dir=str(blocker / "Social Toolkit"))  # a file where a folder should be
    r = client.get("/api/status")
    assert r.status_code == 200
    s = r.json()
    assert s["folder_ok"] is False and s["download_dir"] == str(blocker / "Social Toolkit")
    assert client.post("/api/open-folder", json={}, headers=H).status_code == 400


def test_status_reports_a_good_folder(client, isolated_data):
    s = client.get("/api/status").json()
    assert s["folder_ok"] is True and s["download_dir"] == str(isolated_data["downloads"])


@pytest.mark.parametrize("quote", ['"', "'"])
def test_quotes_from_copy_as_path_are_removed(tmp_path, quote):
    folder = tmp_path / "My Videos"
    saved = settings.save({"download_dir": f"  {quote}{folder}{quote} "})
    assert saved["download_dir"] == str(folder)
    assert folder.is_dir() and settings.download_dir() == folder


def test_windows_path_with_quotes_is_cleaned():
    assert settings._folder_text('"C:\\Users\\Bob\\Videos"') == "C:\\Users\\Bob\\Videos"
    assert settings._folder_text("C:\\Users\\Name\\Videos") == "C:\\Users\\Name\\Videos"
    assert settings._folder_text("'D:\\Clips'") == "D:\\Clips"


def test_a_folder_saved_with_quotes_before_this_fix_still_works(tmp_path):
    folder = tmp_path / "Old Videos"
    store(download_dir=f'"{folder}"')
    assert settings.download_dir() == folder and folder.is_dir()


def test_relative_folder_is_refused():
    with pytest.raises(ValueError, match="full folder path"):
        settings.save({"download_dir": "Videos"})


def test_a_file_is_refused_as_the_download_folder(client, tmp_path):
    blocker = tmp_path / "notes.txt"
    blocker.write_text("x")
    r = client.post("/api/settings", json={"download_dir": str(blocker)}, headers=H)
    assert r.status_code == 400 and "file, not a folder" in r.json()["detail"]
    r = client.post("/api/settings", json={"download_dir": str(blocker / "inside")}, headers=H)
    assert r.status_code == 400 and "can't be used" in r.json()["detail"]
    assert settings.load()["download_dir"] != str(blocker)


def test_an_unusable_saved_folder_does_not_block_other_settings(tmp_path):
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    gone = str(blocker / "Videos")  # like a USB drive that has been unplugged
    store(download_dir=gone)
    saved = settings.save({"download_dir": gone, "whisper_model": "base"})  # the page always sends the folder
    assert saved["whisper_model"] == "base" and saved["download_dir"] == gone


def test_an_unusable_folder_saved_with_quotes_does_not_block_other_settings(tmp_path):
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    gone = str(blocker / "Videos")
    store(download_dir=f'"{gone}"')  # saved with quotes by an older version, and the drive is now unplugged
    saved = settings.save({"download_dir": f'"{gone}"', "whisper_model": "base"})  # the page sends it back as shown
    assert saved["whisper_model"] == "base" and saved["download_dir"] == gone
    store(download_dir=f'"{gone}"')
    assert settings.save({"groq_api_key": ""})["download_dir"] == f'"{gone}"'  # e.g. a key's Remove button
    assert settings.load()["past_download_dirs"] == []


def test_a_hand_edited_folder_that_is_not_text_does_not_break_status(client, isolated_data):
    store(download_dir=123, past_download_dirs="nope")
    s = client.get("/api/status").json()
    assert s["folder_ok"] is True and s["download_dir"] == str(isolated_data["downloads"])
    assert settings.download_folders() == [isolated_data["downloads"]]


def test_loading_settings_creates_no_folder(client, tmp_path):
    folder = tmp_path / "later" / "Videos"
    store(download_dir=str(folder))
    settings.load()
    assert client.get("/api/settings").json()["download_dir"] == str(folder)
    settings.download_folders()
    assert not (tmp_path / "later").exists()


# ---------------------------------------------------------------- earlier download folders

def test_files_in_an_earlier_download_folder_still_open(client, isolated_data, tmp_path, monkeypatch):
    first = settings.download_dir()
    (first / "clip.mp4").write_bytes(b"video")
    opened = []
    monkeypatch.setattr(server.subprocess, "Popen", lambda args, **kw: opened.append(args))
    monkeypatch.setattr(server.sys, "platform", "linux")

    second = tmp_path / "new place"
    assert client.post("/api/settings", json={"download_dir": str(second)}, headers=H).status_code == 200
    assert settings.download_dir() == second

    r = client.get("/api/files/clip.mp4")
    assert r.status_code == 200 and r.content == b"video"
    assert client.post("/api/open-folder", json={"path": "clip.mp4"}, headers=H).status_code == 200
    assert opened[-1] == ["xdg-open", str(first.resolve())]

    # A file in the new folder wins over one with the same name in the old folder.
    (second / "clip.mp4").write_bytes(b"newer")
    assert client.get("/api/files/clip.mp4").content == b"newer"
    # Still nothing outside the download folders.
    (tmp_path / "secret.txt").write_text("no")
    assert client.get("/api/files/..%2Fsecret.txt").status_code == 404
    assert client.post("/api/open-folder", json={"path": "../secret.txt"}, headers=H).status_code == 404


def test_earlier_folders_are_kept_by_the_app_only(client, tmp_path):
    r = client.post("/api/settings", json={"past_download_dirs": [str(tmp_path)]}, headers=H)
    assert r.status_code == 200 and "past_download_dirs" not in r.json()
    assert settings.load()["past_download_dirs"] == []
    r = client.post("/api/settings", json={"past_download_dirs": str(tmp_path)}, headers=H)
    assert settings.load()["past_download_dirs"] == []


def test_earlier_folder_list_is_short_and_has_no_repeats(tmp_path):
    folders = [tmp_path / f"f{i}" for i in range(14)]
    for f in folders + [folders[0]]:
        settings.save({"download_dir": str(f)})
    past = settings.load()["past_download_dirs"]
    assert len(past) == settings.MAX_PAST_DIRS and len(set(past)) == len(past)
    assert str(folders[0]) not in past  # it is the current folder again
    assert past[0] == str(folders[-1])


# ---------------------------------------------------------------- link and file limits

@pytest.fixture
def no_run(monkeypatch):
    calls = []
    for kind in server.RUNNERS:
        monkeypatch.setitem(server.RUNNERS, kind, lambda job, kind=kind: calls.append(kind) or {"url": job.url})
    return calls


def links(n, site="https://www.youtube.com/watch?v="):
    return "\n".join(f"{site}{i:011d}" for i in range(n))


def test_too_many_links_are_refused_instead_of_dropped(client, no_run):
    before = len(server.jobs._jobs)
    r = client.post("/api/jobs", headers=H, json={"type": "transcript", "urls": links(80)})
    assert r.status_code == 400
    assert r.json()["detail"] == "Paste up to 50 links at a time (you pasted 80)."
    r = client.post("/api/jobs", headers=H, json={"type": "download", "urls": links(51).split("\n")})
    assert r.status_code == 400 and "you pasted 51" in r.json()["detail"]
    assert len(server.jobs._jobs) == before  # nothing was started


def test_fifty_links_and_repeats_are_fine(client, no_run):
    text = links(50) + "\n" + links(50)  # the same 50 twice
    r = client.post("/api/jobs", headers=H, json={"type": "download", "urls": text})
    assert r.status_code == 200 and len(r.json()["jobs"]) == 50


def test_describe_keeps_its_own_limit(client, no_run):
    r = client.post("/api/jobs", headers=H, json={"type": "describe", "urls": links(60)})
    assert r.status_code == 400 and "Describe up to 10" in r.json()["detail"]


def test_single_analytics_uses_only_the_first_link(client, no_run):
    r = client.post("/api/jobs", headers=H, json={"type": "analytics", "urls": links(60)})
    assert r.status_code == 200 and len(r.json()["jobs"]) == 1


def test_too_many_files_are_refused(client, no_run):
    ids = [f"{i:032x}" for i in range(51)]
    r = client.post("/api/jobs", headers=H, json={"type": "transcript", "uploads": ids})
    assert r.status_code == 400 and "up to 50 files" in r.json()["detail"]


# ---------------------------------------------------------------- old uploads

def age(path, days):
    t = time.time() - days * 86400
    os.utime(path, (t, t))


def test_startup_removes_old_uploads_but_keeps_recent_ones():
    settings.ensure_dirs()
    old = uploads.save(_Bytes(b"old video"), "old.mp4")
    new = uploads.save(_Bytes(b"new video"), "new.mp4")
    old_dir = uploads.upload_root() / old["id"]
    age(old_dir / "old.mp4", 3)
    age(old_dir, 3)
    leftover = settings.TEMP_DIR / "stale-work"
    leftover.mkdir()
    age(leftover, 3)

    server._clean_temp()

    assert not old_dir.exists() and not leftover.exists()
    assert uploads.path_for(new["id"]) is not None


def test_recent_uploads_survive_even_if_the_uploads_folder_looks_old():
    settings.ensure_dirs()
    new = uploads.save(_Bytes(b"video"), "clip.mp4")
    age(uploads.upload_root(), 5)
    server._clean_temp()
    assert uploads.path_for(new["id"]) is not None


class _Bytes:
    def __init__(self, data):
        self.data = data

    def read(self, n):
        chunk, self.data = self.data[:n], self.data[n:]
        return chunk
