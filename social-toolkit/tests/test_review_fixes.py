"""Checks for bugs found in code review: each test fails on the code before its fix."""

from __future__ import annotations

import functools
import http.server
import shutil
import subprocess
import threading
import time

import pytest

from toolkit import analytics, captions, downloader, jobs, reddit, settings, transcripts, whisper_engine, youtube_api
from toolkit.errors import ToolkitError
from toolkit.jobs import JobCancelled
from toolkit.platforms import classify
from toolkit.ytdlp_utils import ffmpeg_path, first_media_entry

DAY = 86400


# ----------------------------------------------------------------------------- links

@pytest.mark.parametrize("url,handle,tab", [
    ("https://www.youtube.com/mkbhd", "mkbhd", None),
    ("https://www.youtube.com/veritasium/videos", "veritasium", "videos"),
    ("https://www.youtube.com/@name/shorts", "@name", "shorts"),
    ("https://www.youtube.com/@name/streams", "@name", "streams"),
    ("https://www.youtube.com/@name/live", "@name", "streams"),
    ("https://www.youtube.com/c/Name/shorts", "Name", "shorts"),
    ("https://www.youtube.com/@%E4%B8%AD%E6%96%87/videos", "@中文", "videos"),
])
def test_youtube_channel_links(url, handle, tab):
    link = classify(url)
    assert link.kind == "channel" and link.handle == handle and link.extra.get("tab") == tab


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/results?search_query=x", "https://www.youtube.com/feed/trending",
    "https://www.youtube.com/hashtag/cats", "https://www.youtube.com/premium",
    "https://www.youtube.com/mkbhd/community/extra",
])
def test_youtube_pages_that_are_not_channels(url):
    assert classify(url).kind != "channel"


@pytest.mark.parametrize("tab", ["reels", "tagged"])
def test_instagram_profile_tab_links(tab):
    link = classify(f"https://www.instagram.com/natgeo/{tab}/")
    assert (link.kind, link.handle) == ("channel", "natgeo")
    assert classify("https://www.instagram.com/reel/ABC123/").kind == "video"


def test_youtube_api_lookup_uses_the_decoded_handle(monkeypatch):
    seen = {}
    monkeypatch.setattr(youtube_api, "_get", lambda path, params, key: seen.update(params) or {"items": [{"id": "UC1"}]})
    youtube_api.resolve_channel("https://www.youtube.com/@%E4%B8%AD%E6%96%87", "KEY")
    assert seen["forHandle"] == "@中文"


# ----------------------------------------------------------------------------- analytics

def _yt_extract(seen, missing=()):
    def fake(url, extra=None, download=False):
        seen.append(url)
        tab = url.rstrip("/").rsplit("/", 1)[-1]
        if tab in missing:
            raise ToolkitError(f"This channel does not have a {tab} tab")
        return {"channel": "C", "entries": [{"id": "abcdefghijk", "view_count": 5},
                                            {"id": "abcdefghijl", "view_count": 7}]}
    return fake


def test_youtube_tab_comes_from_the_link_when_menu_is_auto(monkeypatch, fake_job):
    seen = []
    monkeypatch.setattr(analytics, "extract", _yt_extract(seen))
    r = analytics.run(fake_job("https://www.youtube.com/@x/shorts", {"youtube_tab": ""}))
    assert seen == ["https://www.youtube.com/@x/shorts"] and r["items"][0]["type"] == "short"
    seen.clear()
    analytics.run(fake_job("https://www.youtube.com/@x/shorts", {"youtube_tab": "streams"}))
    assert seen == ["https://www.youtube.com/@x/streams"]  # a tab picked on purpose wins


def test_old_style_channel_link_is_scanned_flat(monkeypatch, fake_job):
    seen = []
    monkeypatch.setattr(analytics, "extract", _yt_extract(seen))
    r = analytics.run(fake_job("https://www.youtube.com/mkbhd"))
    assert seen == ["https://www.youtube.com/mkbhd/videos"] and r["kind"] == "profile"


def test_shorts_only_channel_falls_back_to_shorts(monkeypatch, fake_job):
    seen = []
    monkeypatch.setattr(analytics, "extract", _yt_extract(seen, missing=("videos",)))
    r = analytics.run(fake_job("https://www.youtube.com/@x", {"youtube_tab": ""}))
    assert seen[-1].endswith("/shorts") and any("Shorts" in n for n in r["notes"])
    with pytest.raises(ToolkitError, match="no Videos tab"):
        analytics.run(fake_job("https://www.youtube.com/@x", {"youtube_tab": "videos"}))


def test_single_post_refuses_a_list(monkeypatch, fake_job):
    seen = {}

    def fake(url, extra=None, download=False):
        seen.update(extra)
        return {"_type": "playlist", "entries": [{"_type": "url", "url": "https://www.youtube.com/watch?v=a"}]}

    monkeypatch.setattr(analytics, "extract", fake)
    with pytest.raises(ToolkitError, match="list of videos"):
        analytics.run(fake_job("https://example.com/some-page"))
    assert seen["extract_flat"] == "in_playlist"


def test_pinned_posts_do_not_skew_the_summary():
    now = 1_700_000_000
    items = [{"id": f"p{i}", "timestamp": now - (600 + i * 100) * DAY, "views": 1_000_000, "pinned": True}
             for i in range(3)]
    items += [{"id": f"n{i}", "timestamp": now - i * 3 * DAY, "views": 1000 + i} for i in range(9)]
    s = analytics.summarize(items, "views")
    assert s["uploads_per_week"] == pytest.approx(8 / (24 / 7))
    assert s["median"] == 1004 and s["pinned"] == 3 and s["first"] == now - 24 * DAY


def _reddit(monkeypatch, captured):
    monkeypatch.setattr(reddit, "user_about", lambda name: {"name": name, "url": "u", "icon": None,
                                                             "followers": 1, "karma": 2, "description": ""})
    monkeypatch.setattr(reddit, "subreddit_about", lambda name: {
        "name": name, "title": "t", "url": "u", "icon": None, "subscribers": 1, "active": 1, "description": ""})

    def fake_listing(path, limit, params, job):
        captured.append((path, dict(params)))
        return [{"id": f"p{i}", "title": "A", "score": 10 + i, "num_comments": 1, "created_utc": 1_700_000_000 + i * 3600,
                 "permalink": f"/r/x/comments/p{i}/a/", "stickied": i == 0} for i in range(5)]

    monkeypatch.setattr(reddit, "listing", fake_listing)


def test_reddit_auto_sort(monkeypatch, fake_job):
    captured = []
    _reddit(monkeypatch, captured)
    r = analytics.run(fake_job("https://www.reddit.com/user/someone/", {"reddit_sort": ""}))
    assert captured[-1] == ("/user/someone/submitted.json", {"sort": "new"})
    assert r["summary"]["uploads_per_week"] is not None and r["items"][0]["pinned"] is True
    analytics.run(fake_job("https://www.reddit.com/r/videos/hot/", {"reddit_sort": ""}))
    assert captured[-1][0] == "/r/videos/hot.json"
    r = analytics.run(fake_job("https://www.reddit.com/r/videos/", {"reddit_sort": ""}))
    assert captured[-1][0] == "/r/videos/top.json"
    assert r["summary"]["uploads_per_week"] is None  # a top list says nothing about posting rate


# ----------------------------------------------------------------------------- captions

def test_srt_keeps_lines_that_are_only_a_number():
    srt = ("1\n00:00:01,000 --> 00:00:02,000\nThe year was\n\n2\n00:00:02,000 --> 00:00:03,000\n1969\n\n"
           "3\n00:00:03,000 --> 00:00:04,000\nand we landed\n")
    assert captions.to_plain_text(captions.parse_srt(srt)) == "The year was 1969 and we landed"
    squeezed = "1\n00:00:01,000 --> 00:00:02,000\nHello\n2\n00:00:02,000 --> 00:00:03,000\nworld\n"
    assert [s["text"] for s in captions.parse_srt(squeezed)] == ["Hello", "world"]


def test_creator_captions_in_the_spoken_language_beat_auto_ones():
    info = {"subtitles": {"es": [{"ext": "vtt", "url": "m"}]},
            "automatic_captions": {"es-orig": [{"ext": "vtt", "url": "a"}], "es": [{"ext": "vtt", "url": "b"}]}}
    track, code, kind = transcripts.pick_subtitle(info, "en", False)
    assert (code, kind, track["url"]) == ("es", "manual", "m")


def test_plain_caption_files_are_preferred_over_hls():
    tracks = [{"ext": "vtt", "url": "https://x/subs.m3u8", "protocol": "m3u8_native"},
              {"ext": "vtt", "url": "https://x/subs.vtt"}]
    assert transcripts._best_format(tracks)["url"] == "https://x/subs.vtt"


def test_youtube_api_path_prefers_creator_captions(monkeypatch, fake_job):
    class Track:
        def __init__(self, code, generated):
            self.language_code, self.is_generated, self.language = code, generated, code
            self.is_translatable, self.translation_languages = False, []

        def fetch(self):
            class F:
                snippets = [type("S", (), {"start": 0.0, "duration": 1.0, "text": f"from {self.language_code}"})()]
                is_generated = self.is_generated
                language_code, language = self.language_code, self.language_code
            return F()

    class Api:
        def __init__(self, **kw):
            pass

        def list(self, video_id):
            return [Track("es", True), Track("es", False)]

    import youtube_transcript_api

    monkeypatch.setattr(youtube_transcript_api, "YouTubeTranscriptApi", Api)
    monkeypatch.setattr(transcripts, "youtube_oembed", lambda vid: {"title": "T"})
    r = transcripts.youtube_captions(fake_job(), "https://youtu.be/abcdefghijk", "abcdefghijk", "en", False)
    assert r["source"] == "YouTube captions (added by the creator)"


def test_reddit_pace_is_from_the_video_only(monkeypatch, fake_job):
    monkeypatch.setattr(reddit, "fetch_thread", lambda url, comment_limit=20: {
        "post": {"title": "T", "body": "", "author": "a", "subreddit": "s", "is_video": True,
                 "permalink": "https://www.reddit.com/r/s/comments/x/t/", "score": 1, "num_comments": 1},
        "comments": []})
    monkeypatch.setattr(reddit, "thread_to_text", lambda thread: "word " * 500)
    monkeypatch.setattr(transcripts, "media_transcript", lambda *a, **k: {
        "text": "one two three four five six", "segments": [{"start": 0, "end": 60, "text": "x"}],
        "duration": 60, "source": "stand-in"})
    r = transcripts.run(fake_job("https://www.reddit.com/r/s/comments/x/t/"))
    assert r["stats"]["wpm"] == 6


# ----------------------------------------------------------------------------- AI transcription

def test_translation_only_goes_into_english(monkeypatch):
    calls = []
    monkeypatch.setattr(whisper_engine, "_transcribe", lambda path, job, translate, pr: calls.append(translate) or
                        {"segments": [], "language": "es", "duration": 1, "engine": "x"})
    r = whisper_engine.transcribe("a.mp3", translate=True, target_lang="es")
    assert calls == [False] and r["language"] == "es" and "only translate into English" in r["notes"][0]
    r = whisper_engine.transcribe("a.mp3", translate=True, target_lang="en")
    assert calls[-1] is True and r["language"] == "en" and "from 'es'" in r["notes"][0]


def test_cancel_works_while_waiting_for_the_ai_model(fake_job):
    job = fake_job()
    whisper_engine._model_lock.acquire()
    try:
        threading.Timer(0.3, job.cancel).start()
        start = time.time()
        with pytest.raises(JobCancelled):
            whisper_engine._transcribe_local("a.mp3", "tiny", job, False, (0.3, 0.9))
        assert time.time() - start < 3
    finally:
        whisper_engine._model_lock.release()


def test_a_queued_job_shows_cancelled_at_once():
    job = jobs.Job("download", "https://example.com", {})
    job.cancel()
    assert job.status == "cancelled" and job.finished


def test_merged_carousel_entry_is_a_video():
    info = {"_type": "playlist", "title": "Post", "entries": [{"id": "1", "formats": [{"url": "u"}]}, {"id": "2"}]}
    entry = first_media_entry(info)
    assert entry["_type"] == "video" and entry["id"] == "1" and entry["title"] == "Post"


# ----------------------------------------------------------------------------- real yt-dlp runs

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        pytest.skip("ffmpeg is not available")
    root = tmp_path_factory.mktemp("site")
    run = functools.partial(subprocess.run, check=True)
    run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=25",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(root / "clip.mp4")])
    shutil.copy(root / "clip.mp4", root / "clip2.mp4")
    (root / "two-videos.html").write_text(
        '<html><head><title>Two clips</title></head><body><video src="clip.mp4"></video>'
        '<video src="clip2.mp4"></video></body></html>')
    # An HLS stream whose captions are themselves an HLS playlist of WebVTT pieces (as on Reddit and X)
    run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(root / "clip.mp4"), "-c", "copy",
         "-f", "hls", "-hls_time", "1", "-hls_playlist_type", "vod", str(root / "video.m3u8")])
    (root / "subs0.vtt").write_text("WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000\n\n"
                                    "00:00:00.000 --> 00:00:01.500\nHello from the stream.\n")
    (root / "subs1.vtt").write_text("WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000\n\n"
                                    "00:00:01.500 --> 00:00:03.000\nIn 1969, it worked.\n")
    (root / "subs.m3u8").write_text("#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXT-X-PLAYLIST-TYPE:VOD\n"
                                    "#EXTINF:1.5,\nsubs0.vtt\n#EXTINF:1.5,\nsubs1.vtt\n#EXT-X-ENDLIST\n")
    (root / "master.m3u8").write_text(
        '#EXTM3U\n#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",LANGUAGE="en",DEFAULT=YES,'
        'AUTOSELECT=YES,URI="subs.m3u8"\n#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=320x240,SUBTITLES="subs"\n'
        "video.m3u8\n")
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(root)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_hls_captions_are_read(site, fake_job, monkeypatch):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: pytest.fail("captions should be used"))
    r = transcripts.run(fake_job(f"{site}/master.m3u8", {"language": "en"}))
    assert r["text"] == "Hello from the stream. In 1969, it worked."
    assert not any(settings.TEMP_DIR.iterdir())


def test_multi_video_post_goes_to_ai(site, fake_job, monkeypatch):
    monkeypatch.setattr(whisper_engine, "transcribe", lambda *a, **k: {
        "segments": [{"start": 0.0, "end": 2.0, "text": "Spoken words."}], "language": "en", "duration": 3.0,
        "engine": "stand-in", "notes": []})
    r = transcripts.run(fake_job(f"{site}/two-videos.html", {"force_ai": True}))
    assert r["text"] == "Spoken words." and any("several videos" in n for n in r["notes"])


def test_playlist_download_shows_the_real_error(site, fake_job):
    with pytest.raises(ToolkitError) as err:
        downloader.run(fake_job(f"{site}/missing.html", {"allow_playlist": True}))
    assert "404" in str(err.value) and err.value.hint


def test_describe_download_reads_hls_captions(site, fake_job, tmp_path):
    from toolkit import describe

    d = describe._download(fake_job(), f"{site}/master.m3u8", str(tmp_path), "en", False)
    assert captions.to_plain_text(d["transcript"]["segments"]) == "Hello from the stream. In 1969, it worked."
    assert d["path"] and not d["path"].endswith(".vtt")


def test_describe_download_of_a_multi_video_page(site, fake_job, tmp_path):
    from toolkit import describe

    d = describe._download(fake_job(), f"{site}/two-videos.html", str(tmp_path), "en", True)
    assert d["path"].endswith(".mp4") and any("several videos" in n for n in d["notes"])
