"""Recognise which site a link belongs to and what it points at (video, profile, subreddit...)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlparse

import requests

PLATFORM_NAMES = {
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "reddit": "Reddit",
    "facebook": "Facebook",
    "x": "X / Twitter",
    "other": "Web",
    "upload": "Your file",
}

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>\"']+"
    r"|(?:youtu\.be|(?:m\.|music\.)?youtube\.com|(?:vm\.|vt\.)?tiktok\.com|instagram\.com|"
    r"(?:old\.|new\.)?reddit\.com|redd\.it|v\.redd\.it|facebook\.com|fb\.watch|x\.com|twitter\.com)/[^\s<>\"']*",
    re.I,
)

_YT_ID = r"[A-Za-z0-9_-]{11}"
_YT_TABS = {"featured", "videos", "shorts", "streams", "live", "playlists", "community", "about",
            "podcasts", "releases", "store", "channels", "search", "posts", "courses"}
# First path parts on youtube.com that are pages of their own, not old-style channel names (youtube.com/<name>).
_YT_RESERVED = {"watch", "watch_popup", "shorts", "live", "embed", "v", "e", "playlist", "results", "feed", "hashtag",
                "clip", "channel", "c", "user", "post", "attribution_link", "redirect", "account", "premium", "gaming",
                "music", "kids", "signin", "logout", "t", "about", "ads", "creators", "howyoutubeworks", "source",
                "trending", "subscription_manager", "upload", "index", "oops", "error", "sitemap.xml", "robots.txt",
                "favicon.ico", "s", "yt", "img", "api", "youtubei", "supported_browsers", "new", "copyright",
                "jobs", "press", "podcasts", "courses", "learning", "storefront", "movies", "tv", "show",
                "view_play_list", "playlists", "channels", "edit", "verify_age", "das_captcha", "comment",
                "dashboard", "studio", "notifications", "reporthistory", "paid_memberships", "purchases"}
# A tab in a channel link (…/@name/shorts) that the Analytics tab can open.
_YT_LIST_TABS = {"videos": "videos", "shorts": "shorts", "streams": "streams", "live": "streams"}
_IG_RESERVED = {"explore", "accounts", "direct", "reels", "reel", "stories", "about", "developer", "legal",
                "p", "tv", "web", "api", "challenge", "emails", "privacy", "terms", "session", "s", "share",
                "graphql", "directory", "topics", "locations", "ar", "lite", "press", "jobs", "help"}
_TT_RESERVED = {"explore", "foryou", "following", "live", "tag", "music", "discover", "search", "login",
                "signup", "upload", "messages", "setting", "about", "legal", "t", "embed"}
_FB_RESERVED = {"watch", "reel", "reels", "share", "story.php", "permalink.php", "groups", "events",
                "marketplace", "gaming", "login", "photo", "photo.php", "video.php", "plugins", "hashtag", "help"}


@dataclass
class LinkInfo:
    url: str
    platform: str = "other"
    # video | channel | playlist | post | subreddit | reddit_user | short | unknown
    kind: str = "unknown"
    id: str | None = None
    handle: str | None = None
    extra: dict = field(default_factory=dict)

    @property
    def platform_name(self) -> str:
        return PLATFORM_NAMES.get(self.platform, "Web")


def split_urls(text: str, limit: int = 100) -> list[str]:
    """Pull every link out of pasted text (one per line, or mixed in with other text)."""
    seen, urls = set(), []
    for match in _URL_RE.finditer(text or ""):
        url = normalize_url(match.group(0))
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
        if len(urls) >= limit:
            break
    return urls


def normalize_url(raw: str) -> str:
    url = (raw or "").strip().strip("<>\"'")
    url = url.rstrip(".,;:!)]}>'\"")
    if not url:
        return ""
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        url = "https://" + url
    return url


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def detect_platform(url: str) -> str:
    host = _host(url)
    if host in ("youtu.be", "youtube-nocookie.com") or host == "youtube.com" or host.endswith(".youtube.com"):
        return "youtube"
    if host == "tiktok.com" or host.endswith(".tiktok.com"):
        return "tiktok"
    if host in ("instagram.com", "instagr.am") or host.endswith(".instagram.com"):
        return "instagram"
    if host in ("reddit.com", "redd.it") or host.endswith(".reddit.com") or host.endswith(".redd.it"):
        return "reddit"
    if host in ("facebook.com", "fb.watch", "fb.com") or host.endswith(".facebook.com"):
        return "facebook"
    if host in ("x.com", "twitter.com", "mobile.twitter.com", "mobile.x.com"):
        return "x"
    return "other"


def youtube_video_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = _host(url)
    path = parsed.path or "/"
    if host == "youtu.be":
        m = re.match(rf"^/({_YT_ID})", path)
        return m.group(1) if m else None
    qs = parse_qs(parsed.query)
    if path.rstrip("/") in ("/watch", "/watch_popup") and qs.get("v"):
        v = qs["v"][0]
        return v if re.fullmatch(_YT_ID, v) else None
    m = re.match(rf"^/(?:shorts|live|embed|v|e)/({_YT_ID})", path)
    return m.group(1) if m else None


def classify(url: str) -> LinkInfo:
    url = normalize_url(url)
    info = LinkInfo(url=url, platform=detect_platform(url))
    parsed = urlparse(url)
    parts = [p for p in (parsed.path or "").split("/") if p]
    first = parts[0].lower() if parts else ""
    qs = parse_qs(parsed.query)
    host = _host(url)

    if info.platform == "youtube":
        vid = youtube_video_id(url)
        if vid:
            info.kind, info.id = "video", vid
            info.extra["is_short"] = first == "shorts"
        elif first == "playlist" and qs.get("list"):
            info.kind, info.id = "playlist", qs["list"][0]
        elif first.startswith("@"):
            # Browsers copy non-Latin handles percent-encoded (@%E4%B8%AD…); the API wants the real text.
            info.kind, info.handle = "channel", unquote(parts[0])
        elif first in ("channel", "c", "user") and len(parts) > 1:
            info.kind, info.id = "channel", unquote(parts[1])
            info.handle = info.id if first != "channel" else None
        elif first and first not in _YT_RESERVED and len(parts) <= 2 \
                and (len(parts) == 1 or parts[1].lower() in _YT_TABS) and re.fullmatch(r"[\w.\-%]+", parts[0]):
            # Old-style channel link: youtube.com/<name> or youtube.com/<name>/videos
            info.kind, info.handle = "channel", unquote(parts[0])
            info.extra["legacy_name"] = True
        if info.kind == "channel":
            tab_index = 2 if first in ("channel", "c", "user") else 1
            if len(parts) > tab_index and parts[tab_index].lower() in _YT_LIST_TABS:
                info.extra["tab"] = _YT_LIST_TABS[parts[tab_index].lower()]
        return info

    if info.platform == "tiktok":
        if host in ("vm.tiktok.com", "vt.tiktok.com") or first == "t":
            info.kind = "short"
        elif len(parts) >= 3 and first.startswith("@") and parts[1].lower() in ("video", "photo"):
            info.kind, info.handle, info.id = "video", parts[0][1:], parts[2]
        elif first in ("embed", "v") or (first == "embed" and len(parts) > 2):
            info.kind, info.id = "video", parts[-1].split(".")[0]
        elif first.startswith("@") and len(parts) == 1:
            info.kind, info.handle = "channel", parts[0][1:]
        return info

    if info.platform == "instagram":
        lowered = [p.lower() for p in parts]
        for i, p in enumerate(lowered):
            if p in ("p", "reel", "reels", "tv") and i + 1 < len(parts):
                info.kind, info.id = "video", parts[i + 1]
                return info
        if first == "stories" and len(parts) >= 2:
            info.kind, info.handle = "video", parts[1]
        elif first == "share":
            info.kind = "short"
        elif len(parts) == 1 and first not in _IG_RESERVED:
            info.kind, info.handle = "channel", parts[0]
        elif len(parts) == 2 and first not in _IG_RESERVED and lowered[1] in ("reels", "tagged", "saved", "feed"):
            # A profile's tab, as the address bar shows it: instagram.com/<name>/reels/
            info.kind, info.handle = "channel", parts[0]
        return info

    if info.platform == "reddit":
        if host == "v.redd.it":
            info.kind = "short"
        elif host == "redd.it" and parts:
            info.kind, info.id = "post", parts[0]
        elif "comments" in [p.lower() for p in parts]:
            idx = [p.lower() for p in parts].index("comments")
            if idx + 1 < len(parts):
                info.kind, info.id = "post", parts[idx + 1]
                if first == "r" and len(parts) > 1:
                    info.extra["subreddit"] = parts[1]
        elif first in ("r", "u", "user") and len(parts) >= 4 and parts[2].lower() == "s":
            info.kind = "short"  # a share link from the Reddit app: /r/<sub>/s/<id> or /u/<name>/s/<id>
        elif first == "gallery" and len(parts) >= 2:
            info.kind, info.id = "post", parts[1]
        elif first == "r" and len(parts) >= 2:
            info.kind, info.handle = "subreddit", parts[1]
            if len(parts) >= 3 and parts[2].lower() in ("top", "new", "hot", "rising", "controversial"):
                info.extra["sort"] = parts[2].lower()
        elif first in ("user", "u") and len(parts) >= 2:
            info.kind, info.handle = "reddit_user", parts[1]
        return info

    if info.platform == "facebook":
        if host == "fb.watch" or first in ("watch", "reel", "reels", "share", "story.php", "permalink.php",
                                           "video.php") or "videos" in [p.lower() for p in parts] \
                or "posts" in [p.lower() for p in parts]:
            info.kind = "video"
        elif len(parts) == 1 and first not in _FB_RESERVED:
            info.kind, info.handle = "channel", parts[0]
        elif first == "profile.php" and qs.get("id"):
            info.kind, info.id = "channel", qs["id"][0]
        return info

    if info.platform == "x":
        if len(parts) >= 3 and parts[1].lower() == "status":
            info.kind, info.handle, info.id = "video", parts[0], parts[2]
        elif len(parts) == 1:
            info.kind, info.handle = "channel", parts[0]
        return info

    info.kind = "video"  # anything else: let yt-dlp try it as a media page
    return info


def resolve_redirects(url: str, proxy: str = "") -> str:
    """Follow short links (vm.tiktok.com, reddit /s/ share links, v.redd.it...) to the real page."""
    proxies = {"http": proxy, "https": proxy} if proxy else None
    try:
        r = requests.get(url, headers={"User-Agent": BROWSER_UA}, allow_redirects=True, timeout=15,
                         proxies=proxies, stream=True)
        final = r.url
        r.close()
        return final or url
    except requests.RequestException:
        return url


def _reddit_share_link(link: LinkInfo) -> bool:
    """A Reddit link that only stands for a post: /s/ share links and v.redd.it/<id> (not its playlist files)."""
    parts = [p for p in urlparse(link.url).path.split("/") if p]
    return link.kind == "short" and (_host(link.url) != "v.redd.it" or len(parts) == 1)


def ytdlp_url(url: str, proxy: str = "") -> str:
    """The link to hand to yt-dlp, which doesn't know every form of link the sites use.

    TikTok photo slideshows (/photo/<id>) are opened as /video/<id>, which gives their sound (yt-dlp issue
    15764); a short TikTok link is followed first in case it leads to one. Reddit share links are followed to
    the post they stand for, which yt-dlp would otherwise open as a plain web page and get "403: Blocked".
    """
    link = classify(url)
    if link.platform == "tiktok":
        if link.kind == "short":
            final = resolve_redirects(link.url, proxy)
            if "/photo/" not in urlparse(final).path:
                return url  # yt-dlp follows short TikTok links itself
            url = final
        parsed = urlparse(normalize_url(url))
        path = re.sub(r"/photo/(\d+)", r"/video/\1", parsed.path, count=1)
        return parsed._replace(path=path).geturl() if path != parsed.path else url
    if link.platform == "reddit" and _reddit_share_link(link):
        final = resolve_redirects(link.url, proxy)
        return final if classify(final).kind == "post" else url
    return url


def youtube_channel_tab_url(url: str, tab: str) -> str:
    """https://www.youtube.com/@name/featured -> https://www.youtube.com/@name/videos"""
    parsed = urlparse(normalize_url(url))
    parts = [p for p in parsed.path.split("/") if p]
    if parts and parts[-1].lower() in _YT_TABS:
        parts = parts[:-1]
    if parts and parts[0].lower() in ("channel", "c", "user"):
        parts = parts[:2]
    elif parts:
        parts = parts[:1]
    return "https://www.youtube.com/" + "/".join(parts + [tab])
