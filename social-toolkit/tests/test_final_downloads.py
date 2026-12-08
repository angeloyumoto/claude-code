"""Whole-playlist downloads say which videos were skipped, not only the ones YouTube wanted a login for."""

from __future__ import annotations

import types
from contextlib import contextmanager

from test_youtube_login import media_server, patch_youtube  # noqa: F401 - media_server is a fixture

from toolkit import downloader, ytdlp_utils

OK = ["okokokokok1", "okokokokok2"]
AGE = "ageageageag"  # wants a login
GONE, BLOCKED, PREMIERE = "gonegonegon", "blockedbloc", "premierepre"


def download(monkeypatch, fake_job, media_server, playlist):  # noqa: F811
    """A real yt-dlp download of a YouTube playlist, with YouTube's pages replaced by stand-ins."""
    from yt_dlp.extractor.common import ExtractorError
    from yt_dlp.extractor.youtube import YoutubeTabIE

    monkeypatch.setattr(YoutubeTabIE, "_real_initialize", lambda self: None)
    monkeypatch.setattr(YoutubeTabIE, "_real_extract", lambda self, url: self.playlist_result(
        [self.url_result(f"https://www.youtube.com/watch?v={v}", "Youtube", v) for v in playlist], "PLx", "A list"))

    def behave(ie, video_id, logged_in):
        if video_id == AGE:
            raise ExtractorError("Sign in to confirm your age. " + ie._youtube_login_hint, expected=True)
        if video_id.startswith("gone"):
            raise ExtractorError("Video unavailable. This video has been removed by the uploader", expected=True)
        if video_id == BLOCKED:
            ie.raise_geo_restricted("The uploader has not made this video available in your country", ["US"])
        if video_id == PREMIERE:
            raise ExtractorError("Premieres in 3 hours", expected=True)
        return {"id": video_id, "title": f"Video {video_id}", "uploader": "Someone",
                "formats": [{"url": f"{media_server}/{video_id}.mp4", "ext": "mp4", "format_id": "18",
                             "vcodec": "avc1", "acodec": "mp4a"}]}

    patch_youtube(monkeypatch, behave)
    real_make_ydl = ytdlp_utils.make_ydl

    @contextmanager
    def no_pauses(extra=None, cookies=True):  # the 5-10 s between YouTube videos
        with real_make_ydl({k: v for k, v in (extra or {}).items() if "sleep" not in k}, cookies) as ydl:
            yield ydl

    monkeypatch.setattr(ytdlp_utils, "make_ydl", no_pauses)
    result = downloader.run(fake_job("https://www.youtube.com/playlist?list=PLabcdefabcdefabcdef",
                                     {"allow_playlist": True}))
    return len(result["files"]), result["notes"]


def test_playlist_says_which_videos_were_skipped_besides_the_login_ones(monkeypatch, fake_job, media_server):  # noqa: F811
    files, notes = download(monkeypatch, fake_job, media_server, [OK[0], GONE, AGE, BLOCKED, OK[1], PREMIERE])
    assert files == 2
    assert notes == [
        "Skipped 1 video that YouTube wanted a login for. To get it, set your browser login in Settings and try "
        "again.",
        "Skipped 3 videos that couldn't be downloaded (deleted, private, not out yet or not available in your country): "
        f"youtu.be/{GONE}, youtu.be/{BLOCKED}, youtu.be/{PREMIERE}."]


def test_playlist_with_nothing_skipped_has_no_note(monkeypatch, fake_job, media_server):  # noqa: F811
    assert download(monkeypatch, fake_job, media_server, OK) == (2, [])


def test_many_skipped_videos_name_only_three():
    ids = [f"gone{i}" for i in range(5)]
    assert downloader.skipped_note(ids, youtube=True) == (
        "Skipped 5 videos that couldn't be downloaded (deleted, private, not out yet or not available in your country): "
        "youtu.be/gone0, youtu.be/gone1, youtu.be/gone2 and 2 more.")
    # Other sites' bare ids wouldn't help, so they aren't listed.
    assert downloader.skipped_note(ids[:1], youtube=False) == (
        "Skipped 1 video that couldn't be downloaded (deleted, private, not out yet or not available in your country).")


def test_skipped_videos_are_counted_once_and_page_errors_are_left_out():
    logger = types.SimpleNamespace(errors=[
        "ERROR: [youtube] aaaaaaaaaaa: Sign in to confirm your age.",  # the login one, counted elsewhere
        "ERROR: [youtube] bbbbbbbbbbb: Video unavailable",
        "ERROR: [youtube] bbbbbbbbbbb: Video unavailable",
        "ERROR: [TikTok] 7300000000000000000: This post is private",
        "ERROR: [youtube:tab] PLx: Some page error",  # the playlist page itself
        "ERROR: Postprocessing: Conversion failed!",
        "ERROR: unable to download video data: HTTP Error 403: Forbidden"])
    ydl = types.SimpleNamespace(params={"logger": logger})
    assert downloader.skipped_other(ydl, {"id": "PLx"}, ["aaaaaaaaaaa"]) == ["bbbbbbbbbbb", "7300000000000000000"]
    assert downloader.skipped_other(types.SimpleNamespace(params={}), None, []) == []


def test_login_skips_on_other_sites_and_page_errors_are_told_apart():
    logger = types.SimpleNamespace(errors=[
        "ERROR: [Instagram] C1aBcDeFgHi: Requested content is not available, rate-limit reached or login required. "
        "Use --cookies ...",
        "ERROR: [TikTok] 7301234567890123456: This post may not be comfortable for some audiences. Log in for access.",
        "ERROR: [TikTok] 7300000000000000001: Video not available",
        "ERROR: [youtube:tab] UUabcdefghijklmnopqrstuv: The playlist does not exist.",
        "ERROR: [tiktok:user] someone: Unable to extract secondary user ID"])
    ydl = types.SimpleNamespace(params={"logger": logger})
    assert downloader.skipped_needing_login(ydl, {"id": "UCx"}, []) == ["C1aBcDeFgHi", "7301234567890123456"]
    assert downloader.skipped_other(ydl, {"id": "UCx"}, []) == ["7300000000000000001"]

