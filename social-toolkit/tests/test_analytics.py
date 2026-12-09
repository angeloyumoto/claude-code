import time

import pytest

from toolkit import analytics, instagram, reddit, tiktok, youtube_api
from toolkit.errors import ToolkitError

DAY = 86400


def make_items(views, start=1_700_000_000, step=DAY):
    return [{"id": str(i), "url": f"https://example.com/{i}", "title": f"Post {i}", "timestamp": start + i * step,
             "views": v, "likes": v // 10 if v else None, "comments": v // 100 if v else None}
            for i, v in enumerate(views)]


def test_summarize_median_outliers_and_engagement():
    items = make_items([100, 200, 300, 1000, None])
    s = analytics.summarize(items, "views")
    assert s["count"] == 5 and s["median"] == 250 and s["max"] == 1000 and s["total"] == 1600
    assert s["average"] == 400
    assert s["outliers"] == 1
    assert items[3]["outlier"] == 4.0 and items[4]["outlier"] is None
    assert items[0]["engagement"] == pytest.approx(0.11)  # (10 + 1) / 100
    assert s["avg_engagement"] == pytest.approx(0.11)
    assert s["uploads_per_week"] == pytest.approx(7.0)
    assert s["first"] < s["last"]


def test_summarize_engagement_by_followers_and_none():
    items = make_items([100, 200])
    s = analytics.summarize(items, "likes", followers=1000, engagement_by="followers")
    assert items[1]["engagement"] == pytest.approx((20 + 2) / 1000)
    assert s["metric"] == "likes" and s["median"] == 15
    analytics.summarize(items, "views", engagement_by="none")
    assert all(it["engagement"] is None for it in items)


def test_summarize_empty_list():
    s = analytics.summarize([], "views")
    assert s["count"] == 0 and s["median"] is None and s["outliers"] == 0 and s["uploads_per_week"] is None


def test_columns_only_lists_keys_with_data():
    items = [{"views": 1, "likes": None}, {"views": 2}]
    assert [c["key"] for c in analytics.columns(items, ["views", "likes", "duration"])] == ["views"]


def test_post_metrics():
    meta = {"views": 10_000, "likes": 900, "comments": 100, "followers": 5_000,
            "timestamp": time.time() - 10 * DAY}
    rows = {r["label"]: r for r in analytics.post_metrics(meta)}
    assert rows["Engagement rate"]["value"] == pytest.approx(0.1)
    assert rows["Views ÷ followers"]["value"] == 2
    assert rows["Views per day"]["value"] == pytest.approx(1000, rel=0.01)
    assert rows["Age"]["value"] == 10
    assert "Shares" not in rows


def test_best_hours_needs_two_posts_per_hour():
    base = 1_700_000_000 - (1_700_000_000 % DAY)  # midnight UTC
    items = [{"timestamp": base + 14 * 3600, "score": 100}, {"timestamp": base + DAY + 14 * 3600, "score": 300},
             {"timestamp": base + 9 * 3600, "score": 50}, {"timestamp": base + DAY + 9 * 3600, "score": 10},
             {"timestamp": base + 20 * 3600, "score": 9999}]
    assert analytics.best_hours(items) == [{"hour": 14, "average": 200, "count": 2},
                                           {"hour": 9, "average": 30, "count": 2}]


def test_run_rejects_facebook_pages(fake_job):
    with pytest.raises(ToolkitError, match="Facebook page"):
        analytics.run(fake_job("https://www.facebook.com/natgeo"))


def test_youtube_quick_scan(monkeypatch, fake_job):
    entries = [{"id": f"vid{i:08d}", "title": f"Video {i}", "view_count": v, "duration": 600,
                "timestamp": 1_700_000_000 + i * DAY} for i, v in enumerate([1000, 2000, 9000])]
    seen = {}

    def fake_extract(url, extra=None, download=False):
        seen["url"], seen["extra"] = url, extra
        return {"channel": "Test Channel", "uploader_id": "@test", "channel_url": "https://www.youtube.com/@test",
                "channel_follower_count": 12345, "entries": entries + [None],
                "thumbnails": [{"id": "avatar_uncropped", "url": "https://yt3.ggpht.com/a.jpg"}]}

    monkeypatch.setattr(analytics, "extract", fake_extract)
    r = analytics.run(fake_job("https://www.youtube.com/@test/featured", {"limit": 10, "youtube_tab": "shorts"}))
    assert seen["url"] == "https://www.youtube.com/@test/shorts" and seen["extra"]["playlistend"] == 10
    assert r["kind"] == "profile" and r["platform"] == "youtube"
    assert r["profile"]["followers"] == 12345 and r["profile"]["avatar"] == "https://yt3.ggpht.com/a.jpg"
    assert r["items"][0]["url"].startswith("https://www.youtube.com/shorts/")
    assert r["summary"]["median"] == 2000 and r["summary"]["outliers"] == 1
    assert any("Deep scan" in n for n in r["notes"]) and any("approximate" in n for n in r["notes"])
    assert [c["key"] for c in r["columns"]] == ["views", "outlier", "duration"]  # no likes without deep scan


def test_youtube_uses_api_key_when_saved(monkeypatch, fake_job):
    from toolkit import settings

    settings.save({"youtube_api_key": "AIzaTESTKEY123"})
    called = {}

    def fake_fetch(url, tab, limit, key, job):
        called.update(url=url, tab=tab, limit=limit, key=key)
        return {"name": "API Channel", "followers": 10}, make_items([5, 6, 7]), []

    monkeypatch.setattr(youtube_api, "fetch_profile", fake_fetch)
    r = analytics.run(fake_job("https://www.youtube.com/@test", {"limit": 3}))
    assert called["key"] == "AIzaTESTKEY123" and called["tab"] == "videos"
    assert r["source"].startswith("YouTube Data API")


def test_youtube_api_failure_falls_back_to_scan(monkeypatch, fake_job):
    from toolkit import settings

    settings.save({"youtube_api_key": "AIzaBADKEY000"})
    monkeypatch.setattr(youtube_api, "fetch_profile",
                        lambda *a, **k: (_ for _ in ()).throw(ToolkitError("The YouTube API key isn't valid.",
                                                                           "Check it in Settings > YouTube API key.")))
    monkeypatch.setattr(analytics, "extract", lambda url, extra=None, download=False: {
        "channel": "C", "entries": [{"id": "abcdefghijk", "view_count": 5}, {"id": "abcdefghijl", "view_count": 7}]})
    r = analytics.run(fake_job("https://www.youtube.com/@test"))
    # What went wrong, then how to fix it (the error's hint)
    assert r["notes"][0] == ("The YouTube API key isn't valid, so the normal scan was used. Check it in Settings > "
                             "YouTube API key.")
    assert len(r["items"]) == 2


@pytest.mark.parametrize("error, note", [
    # The key itself is fine: the note doesn't blame it, and says what to do
    (ToolkitError(youtube_api.QUOTA_USED_UP, youtube_api.QUOTA_RESETS),
     "Your YouTube API key has used up today's free quota, so the normal scan was used. It resets at midnight "
     "Pacific time."),
    (ToolkitError(youtube_api.NO_ANSWER, "Check your internet connection, then try again."),
     "The YouTube API didn't answer in time, so the normal scan was used. Check your internet connection, then try "
     "again."),
    (ToolkitError(youtube_api.KEY_BLOCKED, youtube_api.UNBLOCK),
     "Your YouTube API key's restrictions block this app, so the normal scan was used. In Google Cloud Console (APIs "
     "& Services > Credentials), open the key, set Application restrictions to None, and under API restrictions "
     "allow YouTube Data API v3. Changes take a few minutes to work."),
    (ToolkitError("The YouTube API answered with an error (Odd conflict)."),
     "The YouTube API answered with an error (Odd conflict), so the normal scan was used."),
])
def test_the_youtube_api_note_says_what_went_wrong_and_the_fix(monkeypatch, fake_job, error, note):
    from toolkit import settings

    settings.save({"youtube_api_key": "AIzaMADEUPKEY01"})
    monkeypatch.setattr(youtube_api, "fetch_profile", lambda *a, **k: (_ for _ in ()).throw(error))
    monkeypatch.setattr(analytics, "extract", lambda url, extra=None, download=False: {
        "channel": "C", "entries": [{"id": "abcdefghijk", "view_count": 5}]})
    r = analytics.run(fake_job("https://www.youtube.com/@test"))
    assert r["notes"][0] == note


def test_tiktok_profile(monkeypatch, fake_job):
    monkeypatch.setattr(tiktok, "user_stats", lambda handle: {"name": "Creator", "handle": handle,
                                                              "followers": 50_000, "total_likes": 1_000_000})
    monkeypatch.setattr(analytics, "extract", lambda url, extra=None, download=False: {"entries": [
        {"id": "1", "description": "First video\nmore", "view_count": 100, "like_count": 10, "comment_count": 1,
         "repost_count": 2, "save_count": 3, "timestamp": 1_700_000_000},
        {"id": "2", "title": "Second", "view_count": 300, "timestamp": 1_700_086_400},
    ]})
    r = analytics.run(fake_job("https://www.tiktok.com/@creator"))
    assert r["profile"]["followers"] == 50_000 and r["profile"]["handle"] == "@creator"
    assert r["items"][0]["title"] == "First video" and r["items"][0]["shares"] == 2
    assert r["items"][0]["url"] == "https://www.tiktok.com/@creator/video/1"
    assert {"shares", "saves"} <= {c["key"] for c in r["columns"]}


def test_tiktok_profile_without_video_list(monkeypatch, fake_job):
    monkeypatch.setattr(tiktok, "user_stats", lambda handle: {"followers": 5})

    def blocked(*a, **k):
        raise ToolkitError("TikTok blocked it")

    monkeypatch.setattr(analytics, "extract", blocked)
    r = analytics.run(fake_job("https://www.tiktok.com/@creator"))
    assert r["items"] == [] and "Couldn't load the video list" in r["notes"][0]


def test_instagram_profile_compares_by_likes_when_no_views(monkeypatch, fake_job):
    items = [{"id": "a", "likes": 10, "comments": 1, "views": None, "timestamp": 1},
             {"id": "b", "likes": 50, "comments": 5, "views": None, "timestamp": 2},
             {"id": "c", "likes": 20, "comments": 2, "views": 900, "timestamp": 3}]
    monkeypatch.setattr(instagram, "fetch_profile",
                        lambda handle, limit, job: ({"name": "N", "followers": 1000}, items, []))
    r = analytics.run(fake_job("https://www.instagram.com/someone/"))
    assert r["metric"] == "likes" and r["summary"]["engagement_by"] == "followers"
    assert any("compared by likes" in n for n in r["notes"])


def test_reddit_subreddit_listing(monkeypatch, fake_job):
    monkeypatch.setattr(reddit, "subreddit_about", lambda name, job=None: {
        "name": f"r/{name}", "title": "Videos", "url": "https://www.reddit.com/r/videos/", "icon": None,
        "subscribers": 1000, "active": 50, "description": "d"})
    captured = {}

    def fake_listing(path, limit, params, job):
        captured.update(path=path, limit=limit, params=params)
        return [{"id": "p1", "title": "A", "score": 10, "num_comments": 2, "upvote_ratio": 0.9, "created_utc": 1,
                 "permalink": "/r/videos/comments/p1/a/", "is_self": True},
                {"id": "p2", "title": "B", "score": 30, "num_comments": 4, "upvote_ratio": 0.8, "created_utc": 2,
                 "permalink": "/r/videos/comments/p2/b/", "is_video": True}]

    monkeypatch.setattr(reddit, "listing", fake_listing)
    r = analytics.run(fake_job("https://www.reddit.com/r/videos/", {"reddit_sort": "top", "reddit_time": "week",
                                                                    "limit": 25}))
    assert captured == {"path": "/r/videos/top.json", "limit": 25, "params": {"t": "week"}}
    assert r["metric"] == "score" and r["profile"]["followers_label"] == "Members"
    assert [it["type"] for it in r["items"]] == ["text", "video"]
    assert r["source"] == "Reddit (top, past week)" and "best_hours" in r["summary"]


def test_reddit_single_post(monkeypatch, fake_job):
    monkeypatch.setattr(reddit, "fetch_thread", lambda url, comment_limit=0, job=None: {"post": {
        "id": "x", "title": "T", "author": "me", "subreddit": "pics", "score": 120, "upvote_ratio": 0.97,
        "num_comments": 30, "created": time.time() - 3600 * 24, "permalink": "https://www.reddit.com/r/pics/x/",
        "is_video": False, "body": "", "flair": "OC", "subreddit_subscribers": 99}, "comments": []})
    r = analytics.run(fake_job("https://www.reddit.com/r/pics/comments/x/t/"))
    labels = {m["label"]: m["value"] for m in r["metrics"]}
    assert labels["Upvotes"] == 120 and labels["Comments per upvote"] == pytest.approx(0.25)
    assert labels["Upvotes per hour"] == pytest.approx(5, rel=0.01) and r["tags"] == ["OC"]
    assert r["media"] is False


def test_single_post_via_ytdlp(monkeypatch, fake_job):
    monkeypatch.setattr(tiktok, "user_stats", lambda handle: {})  # the follower lookup stays offline
    monkeypatch.setattr(analytics, "extract", lambda url, extra=None, download=False: {
        "extractor_key": "TikTok", "title": "ignored", "description": "Real caption\nline 2", "uploader": "creator",
        "view_count": 1000, "like_count": 100, "comment_count": 10, "repost_count": 5, "save_count": 7,
        "timestamp": int(time.time()) - 2 * DAY, "webpage_url": "https://www.tiktok.com/@creator/video/1"})
    r = analytics.run(fake_job("https://www.tiktok.com/@creator/video/1"))
    labels = {m["label"]: m["value"] for m in r["metrics"]}
    assert r["platform"] == "tiktok" and r["title"] == "Real caption"
    assert labels["Saves"] == 7 and labels["Engagement rate"] == pytest.approx(0.122)
