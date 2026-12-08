import pytest

from toolkit import platforms
from toolkit.platforms import classify, split_urls, youtube_channel_tab_url, youtube_video_id


def test_split_urls_from_messy_text():
    text = """Check these:
    https://www.youtube.com/watch?v=dQw4w9WgXcQ,
    youtu.be/dQw4w9WgXcQ
    (https://www.tiktok.com/@creator/video/7234567890123456789)
    https://www.youtube.com/watch?v=dQw4w9WgXcQ
    www.instagram.com/reel/Cabc123/ and reddit.com/r/videos/comments/abc12/title/.
    """
    assert split_urls(text) == [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.tiktok.com/@creator/video/7234567890123456789",
        "https://www.instagram.com/reel/Cabc123/",
        "https://reddit.com/r/videos/comments/abc12/title/",
    ]
    assert split_urls("no links here") == []
    assert len(split_urls("\n".join(f"https://x.com/a/status/{i}" for i in range(80)), limit=50)) == 50


@pytest.mark.parametrize("url,expected", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s", "dQw4w9WgXcQ"),
    ("https://youtu.be/dQw4w9WgXcQ?si=abc", "dQw4w9WgXcQ"),
    ("https://youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://m.youtube.com/live/dQw4w9WgXcQ?feature=share", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/@mkbhd", None),
    ("https://www.youtube.com/watch?v=short", None),
])
def test_youtube_video_id(url, expected):
    assert youtube_video_id(url) == expected


@pytest.mark.parametrize("url,platform,kind,ident,handle", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", "video", "dQw4w9WgXcQ", None),
    ("https://www.youtube.com/@mkbhd/videos", "youtube", "channel", None, "@mkbhd"),
    ("https://www.youtube.com/channel/UCBJycsmduvYEL83R_U4JriQ", "youtube", "channel", "UCBJycsmduvYEL83R_U4JriQ", None),
    ("https://www.youtube.com/playlist?list=PL123", "youtube", "playlist", "PL123", None),
    ("https://www.tiktok.com/@khaby.lame/video/7234567890123456789", "tiktok", "video", "7234567890123456789", "khaby.lame"),
    ("https://www.tiktok.com/@khaby.lame", "tiktok", "channel", None, "khaby.lame"),
    ("https://vm.tiktok.com/ZMabc123/", "tiktok", "short", None, None),
    ("https://www.instagram.com/reel/C1a2b3c4d5/?igsh=xyz", "instagram", "video", "C1a2b3c4d5", None),
    ("https://www.instagram.com/p/C1a2b3c4d5/", "instagram", "video", "C1a2b3c4d5", None),
    ("https://www.instagram.com/natgeo/", "instagram", "channel", None, "natgeo"),
    ("https://www.instagram.com/explore/", "instagram", "unknown", None, None),
    ("https://www.reddit.com/r/AskReddit/comments/1abcde/what_is/", "reddit", "post", "1abcde", None),
    ("https://redd.it/1abcde", "reddit", "post", "1abcde", None),
    ("https://www.reddit.com/r/videos/", "reddit", "subreddit", None, "videos"),
    ("https://www.reddit.com/r/videos/s/AbCdEf", "reddit", "short", None, None),
    ("https://www.reddit.com/user/spez/", "reddit", "reddit_user", None, "spez"),
    ("https://www.facebook.com/reel/123456789", "facebook", "video", None, None),
    ("https://www.facebook.com/natgeo", "facebook", "channel", None, "natgeo"),
    ("https://x.com/nasa/status/1234567890", "x", "video", "1234567890", "nasa"),
    ("https://vimeo.com/123456", "other", "video", None, None),
])
def test_classify(url, platform, kind, ident, handle):
    info = classify(url)
    assert (info.platform, info.kind, info.id, info.handle) == (platform, kind, ident, handle)


def test_classify_extras():
    assert classify("https://www.youtube.com/shorts/dQw4w9WgXcQ").extra["is_short"] is True
    assert classify("https://www.reddit.com/r/videos/top/").extra["sort"] == "top"
    assert classify("https://old.reddit.com/r/pics/comments/abc/x/").extra["subreddit"] == "pics"
    assert classify("https://www.youtube.com/watch?v=dQw4w9WgXcQ").platform_name == "YouTube"


def test_youtube_channel_tab_url():
    assert youtube_channel_tab_url("https://www.youtube.com/@mkbhd/featured", "shorts") == \
        "https://www.youtube.com/@mkbhd/shorts"
    assert youtube_channel_tab_url("youtube.com/channel/UC123/videos?view=0", "streams") == \
        "https://www.youtube.com/channel/UC123/streams"
    assert youtube_channel_tab_url("https://www.youtube.com/c/Name", "videos") == \
        "https://www.youtube.com/c/Name/videos"


def test_resolve_redirects_falls_back_to_original_url(monkeypatch):
    def boom(*args, **kwargs):
        raise platforms.requests.ConnectionError("offline")

    monkeypatch.setattr(platforms.requests, "get", boom)
    assert platforms.resolve_redirects("https://vm.tiktok.com/x/") == "https://vm.tiktok.com/x/"
