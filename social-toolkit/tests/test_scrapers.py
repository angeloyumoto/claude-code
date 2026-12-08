"""Parsing of Reddit, Instagram, TikTok and YouTube API responses (sample data, no internet needed)."""

import json

import pytest

from toolkit import instagram, reddit, tiktok, youtube_api
from toolkit.errors import ToolkitError


class FakeResponse:
    def __init__(self, status=200, data=None, text=None, url="https://example.com/"):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else (json.dumps(data) if data is not None else "")
        self.url = url
        self.ok = status < 400

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


# ----------------------------------------------------------------------------- Reddit

def test_reddit_post_fields_crosspost_and_video():
    p = {"id": "abc", "title": "Title", "author": "u1", "subreddit": "videos", "score": 10, "num_comments": 3,
         "permalink": "/r/videos/comments/abc/title/", "created_utc": 1_700_000_000, "is_self": False,
         "crosspost_parent_list": [{"url": "https://v.redd.it/xyz", "is_video": True,
                                    "media": {"reddit_video": {"duration": 42}}}],
         "preview": {"images": [{"source": {"url": "https://preview.redd.it/img.jpg"}}]}}
    f = reddit.post_fields(p)
    assert f["is_video"] and f["video_duration"] == 42 and f["url"] == "https://v.redd.it/xyz"
    assert f["permalink"] == "https://www.reddit.com/r/videos/comments/abc/title/"
    assert f["thumbnail"] == "https://preview.redd.it/img.jpg"


def test_reddit_comments_skip_bots_deleted_and_nest_replies():
    def c(author, body, score=1, replies=None, **extra):
        return {"kind": "t1", "data": {"author": author, "body": body, "score": score,
                                       "replies": {"data": {"children": replies}} if replies else "", **extra}}

    children = [c("AutoModerator", "rules"), c("x", "[deleted]"), c("mod", "pinned", stickied=True),
                c("a", "first", 50, [c("b", "reply", 5), c("c", "reply2", 4), c("d", "reply3", 3)]),
                c("e", "second", 20), {"kind": "more", "data": {}}]
    out = reddit._comments(children, limit=5, depth=2)
    assert [x["author"] for x in out] == ["a", "e"]
    assert [r["author"] for r in out[0]["replies"]] == ["b", "c"]


def test_reddit_thread_to_text():
    thread = {"post": {"title": "My title", "subreddit": "AskReddit", "author": "op", "score": 15300,
                       "num_comments": 1200, "created": 1_700_000_000, "body": "Post body", "is_self": True},
              "comments": [{"author": "a", "score": 99, "body": "Nice", "replies": [
                  {"author": "b", "score": 3, "body": "line1\nline2", "replies": []}]}]}
    text = reddit.thread_to_text(thread)
    assert text.startswith("My title\n\nr/AskReddit · u/op · 15.3k upvotes · 1.2k comments · Nov 14, 2023")
    assert "Post body" in text and "u/a · 99 points\nNice" in text
    assert "    ↳ u/b · 3 points\n    line1\n    line2" in text


def test_reddit_short_number():
    assert [reddit.short_number(n) for n in (None, 5, 999, 1000, 1500, 2_000_000, 1_250_000)] == \
        ["?", "5", "999", "1k", "1.5k", "2M", "1.2M"]


def _use_reddit_session(monkeypatch, session):
    """Reddit's shared connection, replaced by a stand-in (no pause between requests)."""
    import requests

    monkeypatch.setattr(reddit, "_new_session", lambda target, proxy: (session, requests.cookies.RequestsCookieJar()))
    monkeypatch.setattr(reddit, "_client", None)
    monkeypatch.setattr(reddit, "_next_slot", 0.0)
    monkeypatch.setattr(reddit, "MIN_GAP", 0)


def test_reddit_get_json_falls_back_to_old_reddit(monkeypatch):
    calls = []

    class Session:
        def get(self, url, params=None, headers=None, timeout=None):
            calls.append(url)
            if url == "https://old.reddit.com/":  # getting the anonymous session cookie first
                return FakeResponse(200, text="<html>")
            return FakeResponse(403) if "www." in url else FakeResponse(200, {"ok": True})

    _use_reddit_session(monkeypatch, Session())
    assert reddit.get_json("/r/x/about.json") == {"ok": True}
    assert calls == ["https://old.reddit.com/", "https://www.reddit.com/r/x/about.json",
                     "https://old.reddit.com/r/x/about.json"]


@pytest.mark.parametrize("status,message", [(404, "doesn't exist"), (429, "limiting requests"),
                                            (403, "only lets apps read posts for visitors it recognises")])
def test_reddit_get_json_errors(monkeypatch, status, message):
    class Session:
        def get(self, url, params=None, headers=None, timeout=None):
            return FakeResponse(status)

    _use_reddit_session(monkeypatch, Session())
    with pytest.raises(ToolkitError, match=message):
        reddit.get_json("/x.json")


def test_reddit_listing_pages_until_limit(monkeypatch):
    pages = {None: ("t3_b", ["a1", "a2"]), "t3_b": (None, ["b1"])}
    seen = []

    def fake_get_json(path, params, job=None):
        seen.append(params.get("after"))
        after, ids = pages[params.get("after")]
        return {"data": {"after": after, "children": [{"kind": "t3", "data": {"id": i}} for i in ids]}}

    monkeypatch.setattr(reddit, "get_json", fake_get_json)
    monkeypatch.setattr(reddit.time, "sleep", lambda s: None)
    assert [p["id"] for p in reddit.listing("/r/x/new.json", 10)] == ["a1", "a2", "b1"]
    assert seen == [None, "t3_b"]


def test_reddit_post_id_rejects_non_posts():
    assert reddit.post_id("https://www.reddit.com/r/pics/comments/1abc/x/") == "1abc"
    with pytest.raises(ToolkitError):
        reddit.post_id("https://www.reddit.com/r/pics/")


# ----------------------------------------------------------------------------- Instagram

def test_instagram_node_item_reel_and_carousel():
    reel = {"shortcode": "C1", "product_type": "clips", "is_video": True, "video_view_count": 5000,
            "edge_liked_by": {"count": 300}, "edge_media_to_comment": {"count": 12}, "taken_at_timestamp": 1,
            "edge_media_to_caption": {"edges": [{"node": {"text": "Caption line\nsecond"}}]},
            "video_duration": 15.2, "thumbnail_src": "https://scontent.cdninstagram.com/t.jpg"}
    item = instagram.node_item(reel)
    assert item == {"id": "C1", "url": "https://www.instagram.com/reel/C1/", "title": "Caption line",
                    "timestamp": 1, "duration": 15.2, "views": 5000, "likes": 300, "comments": 12, "type": "reel",
                    "thumbnail": "https://scontent.cdninstagram.com/t.jpg", "pinned": False}
    side = instagram.node_item({"shortcode": "C2", "__typename": "GraphSidecar", "is_video": False,
                                "edge_media_preview_like": {"count": -1}})
    assert side["type"] == "carousel" and side["views"] is None and side["likes"] is None
    assert side["url"] == "https://www.instagram.com/p/C2/"


def test_instagram_feed_item():
    x = {"code": "D1", "media_type": 8, "like_count": 10, "comment_count": 2, "taken_at": 5,
         "play_count": 0, "ig_play_count": 777, "caption": {"text": "Hello\nworld"},
         "carousel_media": [{"image_versions2": {"candidates": [{"url": "big"}, {"url": "small"}]}}]}
    item = instagram.feed_item(x)
    assert item["views"] == 777 and item["type"] == "carousel" and item["title"] == "Hello"
    assert item["thumbnail"] == "small"


@pytest.mark.parametrize("response,message", [
    (FakeResponse(404), "Couldn't find"),
    (FakeResponse(429), "limiting"),
    (FakeResponse(200, url="https://www.instagram.com/accounts/login/?next=x", text="<html>"), "logged in"),
    (FakeResponse(200, text="<html>login</html>"), "login page"),
    (FakeResponse(200, {"message": "login_required"}), "logged in"),
])
def test_instagram_json_errors(response, message):
    with pytest.raises(ToolkitError, match=message):
        instagram._json(response)


def _profile_payload(n_edges, total):
    return {"data": {"user": {
        "id": "42", "username": "someone", "full_name": "Some One", "edge_followed_by": {"count": 1000},
        "edge_follow": {"count": 5}, "biography": "bio", "is_private": False,
        "edge_owner_to_timeline_media": {"count": total, "edges": [
            {"node": {"shortcode": f"S{i}", "edge_liked_by": {"count": i}, "taken_at_timestamp": i}}
            for i in range(n_edges)]}}}}


def test_instagram_fetch_profile_without_login(monkeypatch):
    class Session:
        def get(self, url, params=None, timeout=None):
            return FakeResponse(200, _profile_payload(12, 300))

    monkeypatch.setattr(instagram, "session", lambda: (Session(), False))
    profile, items, notes = instagram.fetch_profile("@someone", 50)
    assert profile["followers"] == 1000 and profile["handle"] == "@someone" and len(items) == 12
    assert "only the latest 12 posts" in notes[0]


def test_instagram_fetch_profile_with_login_pages_the_feed(monkeypatch):
    feed_pages = [{"items": [{"code": f"F{i}", "like_count": i} for i in range(33)], "more_available": True,
                   "next_max_id": "m1"},
                  {"items": [{"code": f"G{i}", "like_count": i} for i in range(33)], "more_available": False}]
    calls = []

    class Session:
        def get(self, url, params=None, timeout=None):
            calls.append((url, dict(params or {})))
            if "web_profile_info" in url:
                return FakeResponse(200, _profile_payload(12, 300))
            return FakeResponse(200, feed_pages[len(calls) - 2])

    monkeypatch.setattr(instagram, "session", lambda: (Session(), True))
    monkeypatch.setattr(instagram.time, "sleep", lambda s: None)
    profile, items, notes = instagram.fetch_profile("someone", 50)
    assert len(items) == 50 and items[0]["id"] == "F0" and notes == []
    assert calls[1][0] == "https://www.instagram.com/api/v1/feed/user/42/" and calls[2][1]["max_id"] == "m1"


# ----------------------------------------------------------------------------- TikTok

def _tiktok_html(payload):
    return ('<html><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
            + json.dumps(payload) + "</script></html>")


def test_tiktok_profile_html():
    payload = {"__DEFAULT_SCOPE__": {"webapp.user-detail": {"userInfo": {
        "user": {"nickname": "Khaby", "uniqueId": "khaby.lame", "signature": "bio", "verified": True,
                 "avatarLarger": "https://p16-sign.tiktokcdn-us.com/a.jpg"},
        "statsV2": {"followerCount": "161000000", "followingCount": "80", "heartCount": "2500000000",
                    "videoCount": "1300"}}}}}
    stats = tiktok.parse_profile_html(_tiktok_html(payload))
    assert stats == {"name": "Khaby", "handle": "khaby.lame", "avatar": "https://p16-sign.tiktokcdn-us.com/a.jpg",
                     "description": "bio", "verified": True, "followers": 161_000_000, "following": 80,
                     "total_likes": 2_500_000_000, "total_posts": 1300}
    assert tiktok.parse_profile_html("<html>blocked</html>") == {}
    assert tiktok.parse_profile_html(_tiktok_html({"__DEFAULT_SCOPE__": {}})) == {}


# ----------------------------------------------------------------------------- YouTube Data API

@pytest.mark.parametrize("value,seconds", [("PT1H2M3S", 3723), ("PT45S", 45), ("P1DT1M", 86460), ("PT0S", 0),
                                           ("P0D", 0), ("", None), ("garbage", None)])
def test_parse_duration(value, seconds):
    assert youtube_api.parse_duration(value) == seconds


def test_parse_time():
    assert youtube_api.parse_time("2024-01-02T03:04:05Z") == 1704164645
    assert youtube_api.parse_time(None) is None and youtube_api.parse_time("nope") is None


def test_video_item():
    v = {"id": "abc", "snippet": {"title": "T", "publishedAt": "2024-01-02T03:04:05Z", "liveBroadcastContent": "none",
                                  "thumbnails": {"medium": {"url": "https://i.ytimg.com/vi/abc/mq.jpg"}}},
         "statistics": {"viewCount": "100", "likeCount": "9"}, "contentDetails": {"duration": "PT59S"}}
    item = youtube_api.video_item(v, "short")
    assert item["url"] == "https://www.youtube.com/shorts/abc" and item["views"] == 100 and item["comments"] is None
    assert item["duration"] == 59 and item["timestamp"] == 1704164645
    v["snippet"]["liveBroadcastContent"] = "upcoming"
    assert youtube_api.video_item(v)["type"] == "live"


@pytest.mark.parametrize("payload,status,message", [
    ({"error": {"errors": [{"reason": "quotaExceeded"}], "message": "quota"}}, 403, "free quota"),
    ({"error": {"errors": [{"reason": "badRequest"}], "message": "API key not valid. Please pass a valid API key."}},
     400, "isn't valid"),
    ({"error": {"errors": [{"reason": "accessNotConfigured"}], "message": "has not been used"}}, 403, "switched on"),
    ({"error": {"errors": [{"reason": "playlistNotFound"}], "message": "gone"}}, 404, "not found"),
])
def test_youtube_api_errors(monkeypatch, payload, status, message):
    monkeypatch.setattr(youtube_api.requests, "get", lambda *a, **k: FakeResponse(status, payload))
    with pytest.raises(ToolkitError, match=message):
        youtube_api._get("videos", {}, "key")


def test_youtube_api_fetch_profile_falls_back_to_all_uploads(monkeypatch):
    requests_made = []

    def fake_get(endpoint, params, key):
        requests_made.append((endpoint, params.get("playlistId") or params.get("forHandle")))
        if endpoint == "channels":
            return {"items": [{"id": "UCabcdefghijklmnopqrstuv", "snippet": {"title": "Chan", "customUrl": "@chan"},
                               "statistics": {"subscriberCount": "1000", "viewCount": "50000", "videoCount": "2"}}]}
        if endpoint == "playlistItems":
            if params["playlistId"].startswith("UULF"):
                raise youtube_api.ApiNotFound("not found")
            return {"items": [{"contentDetails": {"videoId": "v1"}}, {"contentDetails": {"videoId": "v2"}}]}
        return {"items": [
            {"id": "v1", "snippet": {"title": "Long"}, "statistics": {"viewCount": "10"},
             "contentDetails": {"duration": "PT10M"}},
            {"id": "v2", "snippet": {"title": "Short"}, "statistics": {"viewCount": "20"},
             "contentDetails": {"duration": "PT30S"}}]}

    monkeypatch.setattr(youtube_api, "_get", fake_get)
    profile, items, notes = youtube_api.fetch_profile("https://www.youtube.com/@chan", "videos", 10, "key")
    assert requests_made[0] == ("channels", "@chan")
    assert ("playlistItems", "UUabcdefghijklmnopqrstuv") in requests_made
    assert [it["type"] for it in items] == ["video", "short"]
    assert profile["followers"] == 1000 and profile["url"] == "https://www.youtube.com/@chan"
    assert "all uploads are listed" in notes[0]
