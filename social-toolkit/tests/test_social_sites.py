"""TikTok, Instagram and Reddit fixes from the round-3 research (stand-ins only, no real sites).

The sites block the test machine, so these follow the evidence in yt-dlp, gallery-dl and instaloader:
TikTok slideshows and its robot puzzle, Instagram's HTTP/2 requirement and public profile page, Reddit's
recognised-visitors rule, share links, crossposts and video playlists.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from contextlib import ExitStack, contextmanager

import pytest
import requests
import yt_dlp

from toolkit import analytics, describe, downloader, errors, instagram, platforms, reddit, settings, tiktok, \
    transcripts, ytdlp_utils
from toolkit.errors import ToolkitError
from toolkit.jobs import JobCancelled
from toolkit.platforms import classify, ytdlp_url

DAY = 86400
SEC_UID = "MS4wLjABAAAA" + "x" * 64


class Response:
    def __init__(self, status=200, data=None, text=None, url="https://example.com/", headers=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else (json.dumps(data) if data is not None else "")
        self.url = url
        self.headers = headers if headers is not None else (
            {"content-type": "application/json"} if data is not None else {"content-type": "text/html"})

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Following a short link is a real request: every test says what it leads to, or it fails loudly."""
    def refuse(url, proxy=""):
        raise AssertionError(f"tried to open {url}")

    monkeypatch.setattr(platforms, "resolve_redirects", refuse)


# ============================================================================= TikTok photo slideshows (12)

def test_slideshow_links_are_opened_as_videos():
    url = "https://www.tiktok.com/@a/photo/7606831942381718797?_r=1"
    fixed = ytdlp_url(url)
    assert fixed == "https://www.tiktok.com/@a/video/7606831942381718797?_r=1"
    from yt_dlp.extractor.tiktok import TikTokIE

    assert not TikTokIE.suitable(url) and TikTokIE.suitable(fixed)
    assert classify(url).kind == "video"  # the tabs still take it as one video


def test_other_links_are_left_alone():
    for url in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://www.tiktok.com/@a/video/1",
                "https://www.reddit.com/r/x/comments/abc/t/", "https://vimeo.com/1"):
        assert ytdlp_url(url) == url


def test_short_tiktok_links_are_followed_only_for_slideshows(monkeypatch):
    targets = {"https://vm.tiktok.com/ZM1/": "https://www.tiktok.com/@a/photo/123?is_from_webapp=1",
               "https://vm.tiktok.com/ZM2/": "https://www.tiktok.com/@a/video/456"}
    monkeypatch.setattr(platforms, "resolve_redirects", lambda url, proxy="": targets[url])
    assert ytdlp_url("https://vm.tiktok.com/ZM1/") == "https://www.tiktok.com/@a/video/123?is_from_webapp=1"
    assert ytdlp_url("https://vm.tiktok.com/ZM2/") == "https://vm.tiktok.com/ZM2/"  # yt-dlp follows it itself


class FakeYDL:
    def __init__(self):
        self.params = {"logger": ytdlp_utils._QuietLogger()}


def fake_open_link(calls, behave):
    """Stands in for ytdlp_utils.open_link: `behave(url, extra)` gives (info, file name) or raises."""
    @contextmanager
    def open_link(url, extra=None, download=False, notes=None, done=None, order=None):
        calls.append((url, dict(extra or {})))
        info, name = behave(url, extra)
        if name:
            path = settings.download_dir() / name
            path.write_bytes(b"x")
            for hook in (extra or {}).get("post_hooks") or []:
                hook(str(path))
        yield FakeYDL(), info
    return open_link


def test_a_slideshow_download_says_only_the_sound_was_saved(monkeypatch, fake_job):
    calls = []
    monkeypatch.setattr(downloader, "open_link", fake_open_link(calls, lambda url, extra: (
        {"extractor_key": "TikTok", "title": "Story", "uploader": "a"}, "a - Story [1].m4a")))
    r = downloader.run(fake_job("https://www.tiktok.com/@a/photo/1", {"quality": "best"}))
    assert calls[0][0] == "https://www.tiktok.com/@a/video/1" and r["url"] == "https://www.tiktok.com/@a/photo/1"
    assert downloader.SLIDESHOW_NOTE in r["notes"] and r["files"][0]["kind"] == "audio"
    r = downloader.run(fake_job("https://www.tiktok.com/@a/photo/1", {"quality": "mp3"}))
    assert downloader.SLIDESHOW_NOTE not in r["notes"]  # the sound was asked for


def test_describe_explains_a_slideshow(monkeypatch, fake_job):
    monkeypatch.setattr(describe, "_download", lambda *a, **k: {
        "path": "x.m4a", "meta": {"title": "T"}, "platform": "tiktok", "transcript": None, "notes": [],
        "video_id": "1"})
    monkeypatch.setattr(describe.framelib, "probe", lambda path: {"has_video": False, "has_audio": True,
                                                                  "duration": 5})
    with pytest.raises(ToolkitError, match="photo slideshow") as caught:
        describe.run(fake_job("https://www.tiktok.com/@a/photo/1", {"provider": "none"}))
    assert caught.value.hint == "Use the Transcripts tab to get what's said."


def test_transcripts_hand_yt_dlp_the_video_form(monkeypatch, fake_job):
    calls = []

    @contextmanager
    def open_link(url, extra=None, download=False, notes=None, done=None, order=None):
        calls.append(url)
        raise ToolkitError("stop here")
        yield  # pragma: no cover

    monkeypatch.setattr(transcripts, "open_link", open_link)
    with pytest.raises(ToolkitError):
        transcripts.run(fake_job("https://www.tiktok.com/@a/photo/1"))
    assert calls == ["https://www.tiktok.com/@a/video/1"]


# ============================================================================= TikTok profiles (13)

def challenge_page(number=654321, seed=b"random-seed-bytes", second_cookie=True):
    expected = hashlib.sha256(seed + str(number).encode()).digest()
    data = {"v": {"a": base64.b64encode(seed).decode(), "c": base64.b64encode(expected).decode()}}
    payload = base64.b64encode(json.dumps(data).encode()).decode().rstrip("=")
    extra = '<p id="rci" class="waforiginalreid"></p><p class="abc" id="rs"></p>' if second_cookie else ""
    return (f'<html><body>Please wait...<p id="cs" class="{payload}"></p>'
            f'<p id="wci" class="_wafchallengeid"></p>{extra}</body></html>')


def test_tiktok_robot_puzzle_is_answered():
    cookies = tiktok.solve_challenge(challenge_page())
    answer = json.loads(base64.b64decode(cookies["_wafchallengeid"]))
    assert base64.b64decode(answer["d"]) == b"654321" and cookies["waforiginalreid"] == "abc"
    assert "waforiginalreid" not in tiktok.solve_challenge(challenge_page(7, second_cookie=False))
    assert tiktok.solve_challenge("<html>a normal page</html>") is None
    assert tiktok.solve_challenge('<p id="cs" class="!!notbase64"></p><p id="wci" class="w"></p>') is None


def _profile_html(detail):
    return ('<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
            + json.dumps({"__DEFAULT_SCOPE__": {"webapp.user-detail": detail}}) + "</script>")


def test_tiktok_page_fetch_answers_the_puzzle_and_loads_again(monkeypatch):
    import curl_cffi.requests

    real = _profile_html({"userInfo": {"user": {"uniqueId": "a", "secUid": SEC_UID},
                                       "stats": {"followerCount": 9}}})
    seen = []

    class Cookies:
        def __init__(self):
            self.values = {}

        def set(self, name, value, domain=None):
            self.values[name] = (value, domain)

    class Session:
        def __init__(self, impersonate=None, timeout=None):
            self.cookies, self.proxies = Cookies(), {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, url):
            seen.append(dict(self.cookies.values))
            solved = "_wafchallengeid" in self.cookies.values
            return Response(200, text=real if solved else challenge_page())

    monkeypatch.setattr(curl_cffi.requests, "Session", Session)
    stats = tiktok.user_stats("a")
    assert stats["followers"] == 9 and stats["sec_uid"] == SEC_UID and "status" not in stats
    assert len(seen) == 2 and seen[1]["_wafchallengeid"][1] == ".tiktok.com"


def test_tiktok_status_codes_are_read():
    assert tiktok.parse_profile_html(_profile_html({"statusCode": 10221, "userInfo": {}})) == {"status": 10221}
    private = tiktok.parse_profile_html(_profile_html({"statusCode": 10222, "userInfo": {
        "user": {"uniqueId": "p"}, "stats": {"followerCount": 5}}}))
    assert private["status"] == 10222 and private["followers"] == 5


def _tiktok_job(monkeypatch, fake_job, stats, extract):
    monkeypatch.setattr(tiktok, "user_stats", lambda handle: stats)
    monkeypatch.setattr(analytics, "extract", extract)
    monkeypatch.setattr(analytics.time, "sleep", lambda s: None)
    return analytics.run(fake_job("https://www.tiktok.com/@creator"))


def test_tiktok_profile_lists_by_sec_uid_with_proper_links(monkeypatch, fake_job):
    asked = []

    def extract(url, extra=None, download=False):
        asked.append(url)
        return {"entries": [{"id": "1", "url": f"https://www.tiktok.com/@{SEC_UID}/video/1", "view_count": 5}]}

    r = _tiktok_job(monkeypatch, fake_job, {"followers": 10, "sec_uid": SEC_UID}, extract)
    assert asked == [f"tiktokuser:{SEC_UID}"]
    assert r["items"][0]["url"] == "https://www.tiktok.com/@creator/video/1"
    asked.clear()
    _tiktok_job(monkeypatch, fake_job, {"followers": 10, "sec_uid": "MS4wLjABAAAAshort"}, extract)
    assert asked == ["https://www.tiktok.com/@creator"]  # not a real secUid: yt-dlp would take it for a name


def test_tiktok_missing_and_private_accounts(monkeypatch, fake_job):
    def never(*a, **k):
        raise AssertionError("the list shouldn't be loaded")

    with pytest.raises(ToolkitError, match="doesn't exist") as caught:
        _tiktok_job(monkeypatch, fake_job, {"status": 10221}, never)
    assert caught.value.hint == "Check the @name."
    r = _tiktok_job(monkeypatch, fake_job, {"status": 10222, "followers": 3}, never)
    assert r["notes"] == ["This account is private, so its videos can't be listed."] and r["items"] == []


def test_tiktok_region_lock_is_explained(monkeypatch, fake_job):
    def blocked(*a, **k):
        raise ToolkitError("Video not available")

    with pytest.raises(ToolkitError, match="blocks this profile in your country"):
        _tiktok_job(monkeypatch, fake_job, {"status": 10231}, blocked)
    r = _tiktok_job(monkeypatch, fake_job, {"status": 10231, "followers": 4}, blocked)
    assert "TikTok blocks this profile in your country." in r["notes"]


def test_tiktok_list_is_tried_again_once_after_a_brief_block(monkeypatch, fake_job):
    tries = []

    def flaky(url, extra=None, download=False):
        tries.append(url)
        if len(tries) == 1:
            raise ToolkitError(*errors.friendly(yt_dlp.utils.DownloadError(
                "ERROR: [tiktok:user] creator: Unable to extract secondary user ID. If you are able to get the "
                "channel_id from a video posted by this user, try using \"tiktokuser:channel_id\"")))
        return {"entries": [{"id": "9", "view_count": 1}]}

    r = _tiktok_job(monkeypatch, fake_job, {"followers": 1}, flaky)
    assert len(tries) == 2 and r["items"][0]["id"] == "9"

    tries.clear()

    def other_error(url, extra=None, download=False):
        tries.append(url)
        raise ToolkitError("This content is private")

    r = _tiktok_job(monkeypatch, fake_job, {"followers": 1}, other_error)
    assert len(tries) == 1 and "Couldn't load the video list" in r["notes"][0]


def test_tiktok_block_hint():
    text = "ERROR: [tiktok:user] x: Unable to extract secondary user ID"
    assert errors.hint_for(text) == errors.TIKTOK_BLOCKED_HINT
    assert errors.hint_for("ERROR: [TikTok] 1: Unable to solve JS challenge") == errors.TIKTOK_BLOCKED_HINT
    assert errors.hint_for("ERROR: [instagram] x: Instagram sent a challenge") != errors.TIKTOK_BLOCKED_HINT
    message, _ = errors.friendly(yt_dlp.utils.DownloadError(
        text + '. If you are able to get the channel_id from a video posted by this user, try using '
               '"tiktokuser:channel_id" as the input URL'))
    assert message == "Unable to extract secondary user ID."


def test_tiktok_list_by_sec_uid_is_tried_again_without_the_login(monkeypatch, fake_job):
    """TikTok can refuse a request only because a login was sent (yt-dlp 18045). The list by secUid is TikTok
    too, so it gets the same second try without the login as the @name link."""
    settings.save({"cookies_browser": "chrome"})
    tries = []

    class ListYDL(FakeYDL):
        def sanitize_info(self, info):
            return info

    def try_link(url, extra, download, with_login, done):
        tries.append((url, with_login))
        if with_login:
            return None, ListYDL(), None, yt_dlp.utils.DownloadError(
                f"ERROR: [tiktok:user] {SEC_UID}: HTTP Error 403: Forbidden")
        return ExitStack(), ListYDL(), {"entries": [{"id": "1", "view_count": 5}]}, None

    monkeypatch.setattr(ytdlp_utils, "_try_link", try_link)
    monkeypatch.setattr(tiktok, "user_stats", lambda handle: {"followers": 10, "sec_uid": SEC_UID})
    r = analytics.run(fake_job("https://www.tiktok.com/@creator"))
    assert tries == [(f"tiktokuser:{SEC_UID}", True), (f"tiktokuser:{SEC_UID}", False)]
    assert r["items"][0]["url"] == "https://www.tiktok.com/@creator/video/1" and r["notes"] == []


# ============================================================================= Instagram (14, 17)

def _page(*blobs):
    return "<html>" + "".join(f'<script type="application/json" data-sjs>{json.dumps(b)}</script>'
                              for b in blobs) + '<script type="application/json">{broken</script></html>'


def _bbox(data):
    return {"require": [["ScheduledServerJS", "handle", None, [{"__bbox": {"require": [[
        "RelayPrefetchedStreamCache", "next", [], ["key", {"__bbox": {"complete": True, "result": {
            "data": data}}}]]]}}]]]}


PROFILE_PAGE = _page(
    _bbox({"xig_user_by_username": {"pk": "42", "id": "page-id", "username": "someone", "full_name": "Some One",
                                    "follower_count": 1000, "following_count": 5, "all_media_count": 300,
                                    "biography": "bio", "is_verified": True, "is_private": False,
                                    "hd_profile_pic_url_info": {"url": "https://cdn/hd.jpg"}}}),
    _bbox({"xig_user_by_username": {"pk": "42", "polaris_ordered_timeline_connection": {"edges": [
        {"node": {"code": "C1", "like_count": 7, "product_type": "clips", "taken_at": 5}},
        {"node": {"code": "C2"}}, {"node": {}}]}}}))


def test_profile_page_is_read():
    profile, items, about = instagram.parse_profile_page(PROFILE_PAGE, "someone")
    assert profile == {"name": "Some One", "handle": "@someone", "url": "https://www.instagram.com/someone/",
                       "avatar": "https://cdn/hd.jpg", "description": "bio", "followers": 1000, "following": 5,
                       "total_posts": 300, "verified": True, "category": None}
    assert [it["id"] for it in items] == ["C1", "C2"] and items[0]["type"] == "reel" and items[1]["likes"] is None
    assert about == {"user_id": "42", "private": False}
    assert instagram.parse_profile_page("<html>login</html>", "someone") is None


def test_profile_page_is_opened_like_a_browser(monkeypatch):
    seen = {}

    class Session:
        def get(self, url, headers=None, allow_redirects=True, timeout=None):
            seen.update(url=url, headers=headers, allow_redirects=allow_redirects)
            return Response(200, text=PROFILE_PAGE)

    monkeypatch.setattr(instagram, "_new_session", lambda target="chrome": (Session(), None))
    assert instagram.profile_from_page("someone")[0]["followers"] == 1000
    assert seen["headers"]["Sec-Fetch-Mode"] == "navigate" and seen["allow_redirects"] is False

    class LoginRedirect:
        def get(self, url, **kwargs):
            return Response(302, text="", url="https://www.instagram.com/accounts/login/")

    monkeypatch.setattr(instagram, "_new_session", lambda target="chrome": (LoginRedirect(), None))
    assert instagram.profile_from_page("someone") is None


PAUSED = Response(401, text='{"message":"Please wait a few minutes before you try again.","status":"fail"}')


def test_api_refusal_falls_back_to_the_profile_page(monkeypatch):
    class Session:
        def get(self, url, params=None, timeout=None):
            return PAUSED

    monkeypatch.setattr(instagram, "session", lambda: (Session(), False))
    monkeypatch.setattr(instagram, "profile_from_page",
                        lambda name: instagram.parse_profile_page(PROFILE_PAGE, name))
    profile, items, notes = instagram.fetch_profile("someone", 2)
    assert profile["followers"] == 1000 and len(items) == 2 and notes == [instagram.PAGE_NOTE]

    monkeypatch.setattr(instagram, "profile_from_page", lambda name: None)
    with pytest.raises(ToolkitError, match="paused requests"):
        instagram.fetch_profile("someone", 2)


def test_missing_account_does_not_try_the_page(monkeypatch):
    class Session:
        def get(self, url, params=None, timeout=None):
            return Response(404)

    monkeypatch.setattr(instagram, "session", lambda: (Session(), False))
    monkeypatch.setattr(instagram, "profile_from_page", lambda name: pytest.fail("page opened"))
    with pytest.raises(ToolkitError, match="Couldn't find"):
        instagram.fetch_profile("nobody", 5)


@pytest.mark.parametrize("response,logged_in,message,hint", [
    (PAUSED, True, "paused requests for a while", "Wait 30–60 minutes"),
    (Response(400, text='{"message":"useragent mismatch","status":"fail"}'), True, "didn't accept the borrowed",
     "Pick the browser again"),
    (Response(400, text='{"message":"feedback_required"}'), True, "security check", "clear any security check"),
    (Response(200, text="<html>", url="https://www.instagram.com/challenge/?next=/"), True, "security check",
     "clear any security check"),
    (Response(200, {"message": "checkpoint_required", "checkpoint_url": "/challenge/x"}), False, "security check",
     "clear any security check"),
    (Response(401, text=""), True, "even with your login", "Check that Instagram works"),
    (Response(401, text=""), False, "wants you to be logged in", errors.COOKIE_HINT),
])
def test_instagram_refusals_say_what_happened(response, logged_in, message, hint):
    with pytest.raises(ToolkitError, match=message) as caught:
        instagram._json(response, logged_in)
    assert hint in caught.value.hint


def test_instagram_session_looks_like_the_login_browser(monkeypatch):
    import curl_cffi.requests

    jar = requests.cookies.RequestsCookieJar()
    jar.set_cookie(requests.cookies.create_cookie("sessionid", "s", domain=".instagram.com"))
    jar.set_cookie(requests.cookies.create_cookie("csrftoken", "tok", domain=".instagram.com"))
    jar.set_cookie(requests.cookies.create_cookie("SID", "y", domain=".youtube.com"))
    monkeypatch.setattr(instagram, "login_jar", lambda: jar)
    settings.save({"cookies_browser": "firefox"})
    s, logged_in = instagram.session()
    assert isinstance(s, curl_cffi.requests.Session) and s.impersonate == "firefox"
    assert logged_in and s.headers["X-CSRFToken"] == "tok"
    assert sorted(c.name for c in s.cookies.jar) == ["csrftoken", "sessionid"]
    settings.save({"cookies_browser": "edge"})
    assert instagram.session()[0].impersonate == "chrome"


def _feed_session(pages, calls):
    class Session:
        def get(self, url, params=None, timeout=None):
            calls.append(dict(params or {}))
            page = pages[len(calls) - 1]
            return page if isinstance(page, Response) else Response(200, page)
    return Session()


def _feed_page(prefix, n, more=True):
    return {"items": [{"code": f"{prefix}{i}", "like_count": i} for i in range(n)], "more_available": more,
            "next_max_id": prefix + "next"}


def test_feed_paging_pauses_between_pages(monkeypatch, fake_job):
    slept, calls = [], []
    monkeypatch.setattr(instagram.time, "sleep", slept.append)
    monkeypatch.setattr(instagram.random, "uniform", lambda lo, hi: (lo + hi) / 2)
    job = fake_job()
    items, note = instagram.fetch_feed(_feed_session([_feed_page("a", 33), _feed_page("b", 33, False)], calls),
                                       "42", 100, job)
    assert len(items) == 66 and note is None and calls[1]["max_id"] == "anext"
    assert sum(slept) == pytest.approx(6) and len(slept) == 12  # one 6 s pause, in half-second steps
    assert any("pausing a few seconds so Instagram doesn't flag your account" in s for s in job.stages)


def test_feed_pause_stops_on_cancel(monkeypatch, fake_job):
    job = fake_job()
    monkeypatch.setattr(instagram.time, "sleep", lambda s: job.cancel())
    with pytest.raises(JobCancelled):
        instagram.fetch_feed(_feed_session([_feed_page("a", 33), _feed_page("b", 33)], []), "42", 100, job)


def test_feed_keeps_what_it_loaded_when_instagram_starts_limiting(monkeypatch):
    monkeypatch.setattr(instagram.time, "sleep", lambda s: None)
    items, note = instagram.fetch_feed(_feed_session([_feed_page("a", 33), Response(429)], []), "42", 100)
    assert len(items) == 33 and note == "Instagram started limiting requests, so only the first 33 posts were loaded."
    with pytest.raises(ToolkitError, match="limiting"):
        instagram.fetch_feed(_feed_session([Response(429)], []), "42", 100)


def test_profile_scan_keeps_partial_feed(monkeypatch):
    calls = []
    profile_info = Response(200, {"data": {"user": {
        "id": "42", "username": "someone", "edge_owner_to_timeline_media": {"count": 300, "edges": [
            {"node": {"shortcode": f"S{i}"}} for i in range(12)]}}}})
    session = _feed_session([profile_info, _feed_page("a", 33), Response(429)], calls)
    monkeypatch.setattr(instagram, "session", lambda: (session, True))
    monkeypatch.setattr(instagram.time, "sleep", lambda s: None)
    profile, items, notes = instagram.fetch_profile("someone", 100)
    assert len(items) == 33 and items[0]["id"] == "a0"
    assert notes == ["Instagram started limiting requests, so only the first 33 posts were loaded."]


def _user(count, private=False):
    return Response(200, {"data": {"user": {"id": "42", "username": "someone", "is_private": private,
                                            "edge_owner_to_timeline_media": {"count": count, "edges": []}}}})


def test_no_posts_shown_never_claims_the_latest_few(monkeypatch):
    """The public page can carry a profile's numbers without its posts: say that, not "the latest 0 posts"."""
    numbers_only = _page(_bbox({"xig_user_by_username": {"pk": "42", "username": "someone", "media_count": 7,
                                                         "follower_count": 1000}}))
    monkeypatch.setattr(instagram, "session", lambda: (_feed_session([PAUSED], []), False))
    monkeypatch.setattr(instagram, "profile_from_page", lambda name: instagram.parse_profile_page(numbers_only, name))
    profile, items, notes = instagram.fetch_profile("someone", 5)
    assert profile["total_posts"] == 7 and items == []
    assert notes == [instagram.PAGE_NOTE, "Couldn't read this profile's posts, only its numbers. To see the posts, "
                                          "open Settings and pick the browser where you're logged into Instagram."]

    monkeypatch.setattr(instagram, "session", lambda: (_feed_session([_user(7, private=True)], []), False))
    assert instagram.fetch_profile("someone", 5)[2] == [
        "This account is private, so only its profile numbers are visible."]

    monkeypatch.setattr(instagram, "session", lambda: (_feed_session([_user(7), Response(429)], []), True))
    assert instagram.fetch_profile("someone", 5)[2] == [
        "Couldn't load the posts (Instagram is limiting requests from your connection.)."]


# ============================================================================= single-post numbers (18)

def test_shortcode_to_pk_matches_yt_dlp():
    from yt_dlp.extractor.instagram import _id_to_pk

    for code in ("CqDJ9iFr6_k", "B5xXH7iDcU8", "C" + "a" * 39):
        assert instagram.shortcode_to_pk(code) == _id_to_pk(code)


def test_media_views_needs_a_login(monkeypatch):
    seen = []

    class Session:
        def get(self, url, timeout=None):
            seen.append(url)
            return Response(200, {"items": [{"code": "CqDJ9iFr6_k", "play_count": 0, "ig_play_count": 4321}]})

    monkeypatch.setattr(instagram, "session", lambda: (Session(), True))
    assert instagram.media_views("CqDJ9iFr6_k") == 4321
    assert seen == ["https://www.instagram.com/api/v1/media/3063335982451372004/info/"]
    monkeypatch.setattr(instagram, "session", lambda: (Session(), False))
    assert instagram.media_views("CqDJ9iFr6_k") is None and len(seen) == 1


def _post(monkeypatch, fake_job, url, info):
    monkeypatch.setattr(analytics, "extract", lambda url, extra=None, download=False: info)
    r = analytics.run(fake_job(url))
    return {m["label"]: m["value"] for m in r["metrics"]}


def test_single_tiktok_post_gets_followers(monkeypatch, fake_job):
    asked = []
    monkeypatch.setattr(tiktok, "user_stats", lambda handle: asked.append(handle) or {"followers": 500})
    labels = _post(monkeypatch, fake_job, "https://www.tiktok.com/@creator/video/1", {
        "extractor_key": "TikTok", "uploader": "creator", "channel": "Creator Name", "view_count": 1000,
        "like_count": 10, "timestamp": int(time.time()) - DAY})
    assert asked == ["creator"] and labels["Followers"] == 500 and labels["Views ÷ followers"] == 2


def test_single_instagram_reel_gets_followers_and_views(monkeypatch, fake_job):
    monkeypatch.setattr(instagram, "fetch_profile", lambda name, limit, job=None: (
        {"followers": 2000} if (name, limit) == ("someone", 1) else pytest.fail("paged"), [], []))
    monkeypatch.setattr(instagram, "media_views", lambda code: 8000 if code == "C1a2b3c4d5" else None)
    labels = _post(monkeypatch, fake_job, "https://www.instagram.com/reel/C1a2b3c4d5/", {
        "extractor_key": "Instagram", "id": "C1a2b3c4d5", "channel": "someone", "uploader": "Some One",
        "uploader_id": "42", "like_count": 100, "timestamp": int(time.time()) - DAY})
    assert labels["Views"] == 8000 and labels["Followers"] == 2000 and labels["Views ÷ followers"] == 4


def test_failed_lookups_still_show_the_post(monkeypatch, fake_job):
    def boom(*a, **k):
        raise ToolkitError("blocked")

    monkeypatch.setattr(instagram, "fetch_profile", boom)
    monkeypatch.setattr(instagram, "media_views", boom)
    labels = _post(monkeypatch, fake_job, "https://www.instagram.com/p/C1a2b3c4d5/", {
        "extractor_key": "Instagram", "id": "C1a2b3c4d5", "channel": "someone", "like_count": 100})
    assert labels == {"Likes": 100}


# ============================================================================= profiles in the Download tab (19)

@pytest.mark.parametrize("url,message,hint", [
    ("https://www.instagram.com/natgeo/", "Whole Instagram profiles", "Download selected"),
    ("https://www.facebook.com/natgeo", "Whole Facebook profiles", "single videos or reels"),
])
def test_download_refuses_whole_instagram_and_facebook_profiles(url, message, hint, fake_job):
    with pytest.raises(ToolkitError, match=message) as caught:
        downloader.run(fake_job(url, {"allow_playlist": True}))
    assert hint in caught.value.hint


# ============================================================================= Reddit connection (20)

@pytest.fixture
def reddit_site(monkeypatch):
    """A stand-in Reddit: `routes` maps a URL (or URL prefix) to a Response or a function of the request."""
    class Site:
        def __init__(self):
            self.routes, self.calls, self.targets = {}, [], []
            self.jar_factory = requests.cookies.RequestsCookieJar

        def get(self, url, params=None, headers=None, timeout=None):
            self.calls.append(url)
            for key, answer in self.routes.items():
                if url.startswith(key):
                    return answer(url, params) if callable(answer) else answer
            return Response(404)

    site = Site()

    def new_session(target, proxy):
        site.targets.append(target)
        site.jar = site.jar_factory()
        return site, site.jar

    monkeypatch.setattr(reddit, "_new_session", new_session)
    monkeypatch.setattr(reddit, "_client", None)
    monkeypatch.setattr(reddit, "_next_slot", 0.0)
    monkeypatch.setattr(reddit, "MIN_GAP", 0)
    monkeypatch.setattr(reddit, "login_configured", lambda: False)
    return site


BLOCK_PAGE = Response(403, text="<html><body>You've been blocked by network security.</body></html>")


def test_reddit_gets_the_visitor_cookie_first_and_reads_json(reddit_site):
    def old_home(url, params):
        reddit_site.jar.set_cookie(requests.cookies.create_cookie("loid", "anon", domain=".reddit.com"))
        return Response(200, text="<html>")

    reddit_site.routes = {"https://old.reddit.com/": old_home,
                          "https://www.reddit.com/r/x/about.json": Response(200, {"data": {"display_name": "x"}})}
    assert reddit.subreddit_about("x")["name"] == "r/x"
    reddit.subreddit_about("x")  # the shared connection already has its cookie
    assert reddit_site.calls == ["https://old.reddit.com/", "https://www.reddit.com/r/x/about.json",
                                 "https://www.reddit.com/r/x/about.json"]
    names = {c.name: c.value for c in reddit_site.jar}
    assert names["over18"] == "1" and json.loads(requests.utils.unquote(names["_options"])) == {
        "pref_gated_sr_optin": True}


def test_reddit_block_pages_try_the_other_browser_then_explain(reddit_site):
    reddit_site.routes = {"https://old.reddit.com/": Response(200, text="<html>"),
                          "https://www.reddit.com/": BLOCK_PAGE, "https://old.reddit.com/r": BLOCK_PAGE}
    with pytest.raises(ToolkitError, match="only lets apps read posts for visitors it recognises") as caught:
        reddit.get_json("/r/x/about.json")
    assert "Firefox" in caught.value.hint
    assert reddit_site.targets == ["firefox", "chrome"]  # Firefox first when no browser is set


def test_reddit_block_with_a_login_says_so(reddit_site, monkeypatch):
    jar = requests.cookies.RequestsCookieJar()
    jar.set_cookie(requests.cookies.create_cookie("reddit_session", "abc", domain=".reddit.com"))
    jar.set_cookie(requests.cookies.create_cookie("sessionid", "ig", domain=".instagram.com"))
    monkeypatch.setattr(reddit, "login_configured", lambda: True)
    monkeypatch.setattr(reddit, "login_jar", lambda: jar)
    reddit_site.routes = {"https://": Response(200, text="<html>whoa there, pardner!</html>")}
    with pytest.raises(ToolkitError, match="even with your login"):
        reddit.get_json("/r/x/about.json")
    assert "https://old.reddit.com/" not in reddit_site.calls  # logged in: no visitor cookie needed
    assert sorted(c.name for c in reddit_site.jar) == ["_options", "over18", "reddit_session"]


def test_after_a_block_the_next_try_reads_the_browser_again(reddit_site, monkeypatch):
    """The block hint says to log in to Reddit in the browser and try again: that try must see the new login,
    not the browser's cookies the app kept from before (they're kept for 10 minutes)."""
    settings.save({"cookies_browser": "firefox"})
    monkeypatch.setattr(reddit, "login_configured", lambda: True)
    monkeypatch.setattr(ytdlp_utils, "_login_cache", {})
    browser, reads = {"cookies": ""}, []

    def read_login(file_key, name):
        reads.append(name)
        return "# Netscape HTTP Cookie File\n" + browser["cookies"], {"configured": True}

    def about(url, params):
        if any(c.name == "reddit_session" for c in reddit_site.jar):
            return Response(200, {"data": {"display_name": "x"}})
        return BLOCK_PAGE

    monkeypatch.setattr(ytdlp_utils, "_read_login", read_login)
    reddit_site.routes = {"https://www.reddit.com/r/x/about.json": about,
                          "https://old.reddit.com/r/x/about.json": about,
                          "https://old.reddit.com/": Response(200, text="<html>")}
    with pytest.raises(ToolkitError, match="visitors it recognises"):
        reddit.subreddit_about("x")
    first_try = len(reddit_site.calls)
    browser["cookies"] = ".reddit.com\tTRUE\t/\tTRUE\t2000000000\treddit_session\tabc\n"  # the user logs in
    assert reddit.subreddit_about("x")["name"] == "r/x"
    assert reads == ["firefox", "firefox"]  # once for both looks of the first try, once for the next try
    assert reddit_site.calls[first_try:] == ["https://www.reddit.com/r/x/about.json"]  # logged in straight away
    assert reddit_site.targets[-1] == "firefox"


def test_block_with_a_cookies_file_says_to_export_it_again(reddit_site, monkeypatch):
    """A cookies.txt file wins over a browser login, so "choose Firefox" would change nothing."""
    settings.ensure_dirs()
    settings.COOKIES_FILE.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setattr(reddit, "login_configured", lambda: True)
    monkeypatch.setattr(reddit, "login_jar", requests.cookies.RequestsCookieJar)
    reddit_site.routes = {"https://old.reddit.com/": Response(200, text="<html>"),
                          "https://www.reddit.com/": BLOCK_PAGE}
    with pytest.raises(ToolkitError, match="visitors it recognises") as caught:
        reddit.get_json("/r/x/about.json")
    assert caught.value.hint.startswith("Your cookies.txt file has no Reddit login. Log in to Reddit")


def test_unreadable_login_carries_on_without_it(reddit_site, monkeypatch):
    def locked():
        raise ytdlp_utils.LoginReadError("Your browser login couldn't be read.", "hint")

    monkeypatch.setattr(reddit, "login_configured", lambda: True)
    monkeypatch.setattr(reddit, "login_jar", locked)
    reddit_site.routes = {"https://old.reddit.com/": Response(200, text="<html>"),
                          "https://www.reddit.com/": Response(200, {"ok": 1})}
    assert reddit.get_json("/x.json") == {"ok": 1} and reddit.login_note() == reddit.LOGIN_NOTE


@pytest.mark.parametrize("reason,message", [("private", "is private"), ("quarantined", "quarantined"),
                                            ("gated", "age or content confirmation")])
def test_reddit_forbidden_reasons(reddit_site, reason, message):
    reddit_site.routes = {"https://old.reddit.com/": Response(200, text="<html>"),
                          "https://www.reddit.com/": Response(403, {"reason": reason, "error": 403})}
    with pytest.raises(ToolkitError, match=message):
        reddit.get_json("/r/x/about.json")


def test_reddit_waits_out_a_short_limit_once(reddit_site, monkeypatch):
    slept, answers = [], [Response(429, {"error": 429}, headers={"content-type": "application/json",
                                                                 "x-ratelimit-reset": "5"}),
                          Response(200, {"ok": 1})]
    monkeypatch.setattr(reddit.time, "sleep", slept.append)
    reddit_site.routes = {"https://old.reddit.com/": Response(200, text="<html>"),
                          "https://www.reddit.com/": lambda url, params: answers.pop(0)}
    assert reddit.get_json("/x.json") == {"ok": 1} and sum(slept) == pytest.approx(6.0)


LIMITED = Response(429, {"error": 429}, headers={"content-type": "application/json", "x-ratelimit-reset": "30"})


@pytest.mark.parametrize("url,limited", [
    ("https://www.reddit.com/r/x/", "https://www.reddit.com/r/x/top.json"),
    ("https://www.reddit.com/u/someone/", "https://www.reddit.com/user/someone/about.json"),
    ("https://www.reddit.com/r/x/comments/abc/t/", "https://www.reddit.com/comments/abc.json"),
])
def test_cancel_stops_the_wait_for_reddits_limit(reddit_site, monkeypatch, fake_job, url, limited):
    """Reddit's request limit can mean a wait of up to a minute: Cancel ends it at once, whatever is loading."""
    job = fake_job(url)
    monkeypatch.setattr(reddit.time, "sleep", lambda s: job.cancel())
    reddit_site.routes = {limited: LIMITED, "https://old.reddit.com/": Response(200, text="<html>"),
                          "https://www.reddit.com/r/x/about.json": Response(200, {"data": {"display_name": "x"}})}
    with pytest.raises(JobCancelled):
        analytics.run(job)
    assert reddit_site.calls[-1] == limited and reddit_site.calls.count(limited) == 1  # not asked again


def test_reddit_connection_errors_from_curl_are_caught(reddit_site):
    from curl_cffi.requests.exceptions import ConnectionError as CurlConnectionError

    def down(url, params):
        raise CurlConnectionError("Failed to connect")

    reddit_site.routes = {"https://": down}
    with pytest.raises(ToolkitError, match="Couldn't reach Reddit"):
        reddit.get_json("/x.json")


def test_reddit_connection_is_shared_and_renewed_on_new_settings(reddit_site):
    first = reddit.client()
    assert reddit.client() is first
    settings.save({"proxy": "http://127.0.0.1:9"})
    assert reddit.client() is not first


def test_reddit_requests_are_spaced(monkeypatch):
    slept = []
    monkeypatch.setattr(reddit.time, "sleep", slept.append)
    monkeypatch.setattr(reddit, "_next_slot", 0.0)
    reddit._wait_turn()
    reddit._wait_turn()
    assert len(slept) == 1 and 0.9 < slept[0] <= 1.0


@pytest.mark.parametrize("browser,file,target", [("", False, "firefox"), ("firefox", False, "firefox"),
                                                 ("chrome", False, "chrome"), ("edge", False, "chrome"),
                                                 ("safari", False, "safari"), ("chrome", True, "firefox")])
def test_reddit_browser_look(browser, file, target):
    settings.save({"cookies_browser": browser})
    if file:
        settings.ensure_dirs()
        settings.COOKIES_FILE.write_text("# Netscape HTTP Cookie File\n")
    assert ytdlp_utils.reddit_target() == target


def test_reddit_thread_gets_the_post_cookie_when_still_missing(reddit_site):
    reddit_site.routes = {"https://old.reddit.com/": Response(200, text="<html>"),
                          "https://www.reddit.com/svc/shreddit/": Response(200, text="<html>"),
                          "https://www.reddit.com/comments/abc.json": Response(200, [
                              {"data": {"children": [{"data": {"id": "abc", "title": "T"}}]}},
                              {"data": {"children": []}}])}
    thread = reddit.fetch_thread("https://www.reddit.com/r/x/comments/abc/t/", 5)
    assert thread["post"]["title"] == "T"
    assert reddit_site.calls[:2] == ["https://old.reddit.com/", "https://www.reddit.com/svc/shreddit/comments/abc"]


# ============================================================================= Reddit in yt-dlp (21)

def test_site_options_only_for_reddit(monkeypatch):
    assert ytdlp_utils.site_options("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == {}
    assert ytdlp_utils.site_options("https://notreddit.com/x") == {}
    for url in ("https://www.reddit.com/r/x/comments/abc/", "https://v.redd.it/abc/HLSPlaylist.m3u8",
                "https://i.redd.it/x.jpg", "https://old.reddit.com/r/x/"):
        assert str(ytdlp_utils.site_options(url)["impersonate"]) == "firefox"
    monkeypatch.setattr(ytdlp_utils, "_impersonate_available", lambda target: False)
    assert ytdlp_utils.site_options("https://www.reddit.com/r/x/") == {}


def test_yt_dlp_starts_with_the_reddit_look():
    with ytdlp_utils.make_ydl(ytdlp_utils.site_options("https://www.reddit.com/r/x/comments/a/"),
                              cookies=False) as ydl:
        assert ydl.params["impersonate"]


def test_reddit_share_links_are_followed_before_yt_dlp(monkeypatch):
    post = "https://www.reddit.com/r/videos/comments/1abc/title/"
    monkeypatch.setattr(platforms, "resolve_redirects", lambda url, proxy="": {
        "https://www.reddit.com/r/videos/s/AbCdEf1234": post, "https://v.redd.it/xyz": post}.get(url, url))
    assert ytdlp_url("https://www.reddit.com/r/videos/s/AbCdEf1234") == post
    assert ytdlp_url("https://v.redd.it/xyz") == post
    assert ytdlp_url("https://www.reddit.com/u/someone/s/Zz") == "https://www.reddit.com/u/someone/s/Zz"
    playlist = "https://v.redd.it/xyz/HLSPlaylist.m3u8?f=hd,subsAll"
    assert ytdlp_url(playlist) == playlist  # a video file, not a link to follow


def test_downloader_sends_reddit_the_post_link_and_browser_look(monkeypatch, fake_job):
    calls = []
    post = "https://www.reddit.com/r/videos/comments/1abc/title/"
    monkeypatch.setattr(platforms, "resolve_redirects", lambda url, proxy="": post)
    monkeypatch.setattr(downloader, "open_link", fake_open_link(calls, lambda url, extra: (
        {"extractor_key": "Reddit", "title": "T"}, "a - T [1abc].mp4")))
    r = downloader.run(fake_job("https://www.reddit.com/r/videos/s/AbCdEf1234"))
    assert calls[0][0] == post and str(calls[0][1]["impersonate"]) == "firefox"
    assert r["url"] == "https://www.reddit.com/r/videos/s/AbCdEf1234" and r["platform"] == "reddit"


def test_reddit_api_hint():
    hint = errors.hint_for("ERROR: [Reddit] 1abc: Your IP address is unable to access the Reddit API")
    assert "VPN" in hint and "Firefox" in hint


# ============================================================================= Reddit video playlists (22)

VIDEO = {"duration": 30, "hls_url": "https://v.redd.it/xyz/HLSPlaylist.m3u8?a=1&f=sd&v=1",
         "dash_url": "https://v.redd.it/xyz/DASHPlaylist.mpd?a=1", "has_audio": True, "is_gif": False,
         "fallback_url": "https://v.redd.it/xyz/DASH_720.mp4"}


def test_post_fields_keep_the_video_playlists():
    p = {"id": "abc", "permalink": "/r/v/comments/abc/t/", "secure_media": {"reddit_video": VIDEO}, "is_video": True}
    f = reddit.post_fields(p)
    assert (f["hls_url"], f["dash_url"], f["has_audio"], f["is_gif"]) == (VIDEO["hls_url"], VIDEO["dash_url"],
                                                                         True, False)
    cross = reddit.post_fields({"id": "c", "crosspost_parent_list": [{"is_video": True, "media": {
        "reddit_video": {**VIDEO, "has_audio": False}}}]})
    assert cross["is_video"] and cross["has_audio"] is False and cross["hls_url"] == VIDEO["hls_url"]
    assert reddit.video_playlists(f) == ["https://v.redd.it/xyz/HLSPlaylist.m3u8?a=1&f=sd,subsAll&v=1",
                                         VIDEO["dash_url"]]
    assert reddit.video_playlists({"hls_url": None}) == []


def _video_thread(**post):
    base = {**reddit.post_fields({"secure_media": {"reddit_video": VIDEO}}),
            "id": "abc", "title": "T", "body": "", "author": "a", "subreddit": "s", "is_video": True,
            "permalink": "https://www.reddit.com/r/s/comments/abc/t/", "score": 1, "num_comments": 1}
    base.update(post)
    return {"post": base, "comments": []}


def _reddit_transcript(monkeypatch, fake_job, thread, media):
    calls = []
    monkeypatch.setattr(reddit, "fetch_thread", lambda url, comment_limit=20, job=None: thread)
    monkeypatch.setattr(reddit, "_client", None)

    def fake_media(job, url, *args, **kwargs):
        calls.append(url)
        return media(url)

    monkeypatch.setattr(transcripts, "media_transcript", fake_media)
    return transcripts.run(fake_job("https://www.reddit.com/r/s/comments/abc/t/")), calls


def _transcript(source):
    return {"text": "hello there", "segments": [{"start": 0, "end": 2, "text": "hello there"}], "duration": 2,
            "source": source}


def _unreachable():
    error = ToolkitError("The site refused the request.")
    error.__cause__ = yt_dlp.utils.DownloadError("ERROR: [generic] 403: Blocked")
    return error


def test_reddit_video_is_read_from_its_playlist_first(monkeypatch, fake_job):
    r, calls = _reddit_transcript(monkeypatch, fake_job, _video_thread(), lambda url: _transcript("Reddit captions"))
    assert calls == ["https://v.redd.it/xyz/HLSPlaylist.m3u8?a=1&f=sd,subsAll&v=1"]
    assert "hello there" in r["text"] and r["source"].endswith("(Reddit captions)")


def test_reddit_video_falls_back_to_the_post_link(monkeypatch, fake_job):
    def media(url):
        if "v.redd.it" in url:
            raise _unreachable()
        return _transcript("Whisper")

    r, calls = _reddit_transcript(monkeypatch, fake_job, _video_thread(), media)
    assert calls == ["https://v.redd.it/xyz/HLSPlaylist.m3u8?a=1&f=sd,subsAll&v=1", VIDEO["dash_url"],
                     "https://www.reddit.com/r/s/comments/abc/t/"]
    assert r["segments"] and not r["notes"]


def test_a_failed_transcription_is_not_repeated_for_each_link(monkeypatch, fake_job):
    def media(url):
        raise ToolkitError("No speech was found in this video.")

    r, calls = _reddit_transcript(monkeypatch, fake_job, _video_thread(), media)
    assert len(calls) == 1 and "No speech was found" in r["notes"][0]


def test_silent_reddit_video_is_not_transcribed(monkeypatch, fake_job):
    r, calls = _reddit_transcript(monkeypatch, fake_job, _video_thread(has_audio=False),
                                  lambda url: pytest.fail("transcribed"))
    assert calls == [] and r["notes"] == ["This Reddit video has no sound, so there was nothing to transcribe."]


def test_downloader_falls_back_to_the_reddit_playlist(monkeypatch, fake_job):
    calls = []

    def behave(url, extra):
        if "reddit.com" in url:
            raise ToolkitError("This site wants you to be logged in.")
        return {"extractor_key": "Generic", "title": "HLSPlaylist"}, "u1 - My video [abc].mp4"

    monkeypatch.setattr(downloader, "open_link", fake_open_link(calls, behave))
    monkeypatch.setattr(reddit, "fetch_thread", lambda url, comment_limit=20, job=None: {"post": {
        **reddit.post_fields({"secure_media": {"reddit_video": VIDEO}}),
        "id": "abc", "title": "My video", "author": "u1", "thumbnail": "https://t", "video_duration": 30},
        "comments": []})
    r = downloader.run(fake_job("https://www.reddit.com/r/s/comments/abc/t/"))
    assert calls[1][0].startswith("https://v.redd.it/xyz/HLSPlaylist.m3u8")
    assert calls[1][1]["outtmpl"] == {"default": "u1 - My video [abc].%(ext)s"}
    assert str(calls[1][1]["impersonate"]) == "firefox"
    assert (r["title"], r["author"], r["platform"]) == ("My video", "u/u1", "reddit")


def test_downloader_reddit_without_playlist_keeps_the_first_error(monkeypatch, fake_job):
    def behave(url, extra):
        raise ToolkitError("This site wants you to be logged in.")

    monkeypatch.setattr(downloader, "open_link", fake_open_link([], behave))
    monkeypatch.setattr(reddit, "fetch_thread", lambda url, comment_limit=20, job=None: {"post": {
        "id": "abc", "title": "Text", "author": "u1"}, "comments": []})
    with pytest.raises(ToolkitError, match="logged in"):
        downloader.run(fake_job("https://www.reddit.com/r/s/comments/abc/t/"))


# ============================================================================= Reddit links (23)

@pytest.mark.parametrize("url,kind,ident,handle", [
    ("https://www.reddit.com/u/someone/s/AbCdEf1234", "short", None, None),
    ("https://www.reddit.com/user/someone/s/AbCdEf1234", "short", None, None),
    ("https://www.reddit.com/r/videos/s/AbCdEf1234", "short", None, None),
    ("https://www.reddit.com/gallery/1abcdef", "post", "1abcdef", None),
    ("https://www.reddit.com/user/spez/", "reddit_user", None, "spez"),
    ("https://www.reddit.com/u/spez/submitted/", "reddit_user", None, "spez"),
])
def test_reddit_link_shapes(url, kind, ident, handle):
    info = classify(url)
    assert (info.platform, info.kind, info.id, info.handle) == ("reddit", kind, ident, handle)


def test_share_link_that_does_not_open_says_so(monkeypatch):
    monkeypatch.setattr(reddit, "resolve_redirects", lambda url, proxy="": url)  # Reddit blocked the hop
    with pytest.raises(ToolkitError, match="Couldn't open this Reddit share link") as caught:
        reddit.post_id("https://www.reddit.com/u/someone/s/AbCdEf1234")
    assert "address bar" in caught.value.hint
    monkeypatch.setattr(reddit, "resolve_redirects",
                        lambda url, proxy="": "https://www.reddit.com/user/someone/comments/1x/t/")
    assert reddit.post_id("https://www.reddit.com/u/someone/s/AbCdEf1234") == "1x"
    assert reddit.post_id("https://www.reddit.com/gallery/1abcdef") == "1abcdef"


# ============================================================================= crossposts (24)

def test_crosspost_keeps_the_original_story():
    p = {"id": "x", "title": "AITA for this?", "selftext": "", "author": "reposter", "subreddit": "copies",
         "is_self": False, "url": "/r/AmItheAsshole/comments/orig/aita/", "created_utc": 1_700_000_000,
         "crosspost_parent_list": [{"subreddit": "middle", "author": "m", "selftext": "older"},
                                   {"subreddit": "AmItheAsshole", "author": "op", "selftext": "The story.",
                                    "url": "https://www.reddit.com/r/AmItheAsshole/comments/orig/aita/"}]}
    f = reddit.post_fields(p)
    assert f["body"] == "The story." and f["crosspost_from"] == "r/AmItheAsshole" and f["crosspost_author"] == "op"
    text = reddit.thread_to_text({"post": f, "comments": []})
    assert "Crossposted from r/AmItheAsshole by u/op" in text and "The story." in text and "Link:" not in text
    own = reddit.post_fields({"id": "y", "selftext": "Mine"})
    assert own["body"] == "Mine" and own["crosspost_from"] is None


def test_crosspost_transcript_says_whose_comments(monkeypatch, fake_job):
    thread = {"post": {**reddit.post_fields({
        "id": "x", "title": "T", "author": "a", "subreddit": "copies", "permalink": "/r/copies/comments/x/t/",
        "crosspost_parent_list": [{"subreddit": "orig", "author": "op", "selftext": "Story"}]})},
        "comments": [{"author": "c", "score": 1, "body": "nice", "replies": []}]}
    r, calls = _reddit_transcript(monkeypatch, fake_job, thread, lambda url: pytest.fail("no video"))
    assert "Story" in r["text"] and any("crosspost" in n for n in r["notes"])
    assert r["stats"]["post_words"] == 2  # the title and the story


def test_downloader_hands_the_real_link_for_other_sites(monkeypatch, fake_job):
    calls = []
    monkeypatch.setattr(downloader, "open_link", fake_open_link(calls, lambda url, extra: (
        {"extractor_key": "Youtube", "title": "T"}, "a - T [x].mp4")))
    downloader.run(fake_job("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
    assert calls[0][0] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ" and "impersonate" not in calls[0][1]
    assert os.path.exists(settings.download_dir() / "a - T [x].mp4")


def test_profile_page_uses_the_lower_case_name(monkeypatch):
    seen = []

    class FakeSession:
        def get(self, url, **kwargs):
            seen.append(url)
            raise instagram.NET_ERRORS[0]("offline")

    monkeypatch.setattr(instagram, "_new_session", lambda *a, **k: (FakeSession(), None))
    assert instagram.profile_from_page("SomeOne") is None
    assert seen and "someone" in seen[0] and "SomeOne" not in seen[0]

