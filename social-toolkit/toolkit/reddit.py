"""Reddit posts, comment threads, subreddits and users through Reddit's public JSON pages."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from urllib.parse import parse_qs, quote, urlencode, urlparse

import requests

from . import settings
from .errors import ToolkitError
from .platforms import BROWSER_UA, classify, resolve_redirects
from .ytdlp_utils import forget_login, login_configured, login_jar, reddit_target

HOSTS = ("https://www.reddit.com", "https://old.reddit.com")
# Reddit's "we don't know you" pages (it answers logged-out apps with these since mid-2026, yt-dlp PR 16839).
BLOCK_MARKERS = ("blocked by network security", "whoa there, pardner", "network policy")
LOGIN_NOTE = "Couldn't read your browser login for Reddit; trying without it."
MIN_GAP = 1.0  # seconds between Reddit requests, across all jobs
_BLOCKED = object()
CLIENT_TTL = 1800  # seconds before the connection is set up afresh
FORBIDDEN_REASONS = {
    "private": "This subreddit is private.",
    "quarantined": "This subreddit is quarantined; only accounts that opted in can see it.",
    "gated": "This subreddit needs an age or content confirmation on Reddit first.",
}

NET_ERRORS: tuple = (requests.RequestException,)
try:  # curl_cffi's errors aren't requests' ones
    from curl_cffi.requests.exceptions import RequestException as _CurlRequestException

    NET_ERRORS += (_CurlRequestException,)
except Exception:  # noqa: BLE001 - optional dependency
    pass


def _new_session(target: str, proxy: str):
    """(session, its cookie jar): a browser's TLS handshake and matching user agent through curl_cffi."""
    try:
        from curl_cffi import requests as creq

        s = creq.Session(impersonate=target, timeout=20)
        jar = s.cookies.jar
    except Exception:  # noqa: BLE001 - optional dependency
        s = requests.Session()
        s.headers["User-Agent"] = BROWSER_UA
        jar = s.cookies
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    return s, jar


class _Client:
    """One connection to Reddit for all jobs, with the user's Reddit login from Settings when there is one.

    Reddit only answers apps it recognises now: a logged-in browser's cookies, or at least the anonymous
    session cookie ("loid") a browser gets on its first visit, sent with a browser's TLS handshake.
    """

    def __init__(self, target: str, proxy: str):
        self.target = target
        self.session, self.jar = _new_session(target, proxy)
        self.created = time.monotonic()
        self.logged_in = self.warmed = False
        self.note = None
        try:
            jar = login_jar() if login_configured() else None
        except ToolkitError:  # a locked browser profile mustn't stop reading public posts
            jar, self.note = None, LOGIN_NOTE
        for cookie in jar or []:
            if (cookie.domain or "").lstrip(".").lower().endswith("reddit.com"):
                self.jar.set_cookie(cookie)
                self.logged_in |= cookie.name == "reddit_session" and bool(cookie.value)
        # Opt in to over-18 and "gated" subreddits, as yt-dlp's Reddit extractor does.
        for name, value in (("over18", "1"), ("_options", quote(json.dumps({"pref_gated_sr_optin": True})))):
            self.jar.set_cookie(requests.cookies.create_cookie(name, value, domain=".reddit.com"))

    def has(self, name: str) -> bool:
        return any(c.name == name and c.value for c in self.jar)


_client_lock = threading.Lock()
_client: _Client | None = None
_client_key = None
_pace_lock = threading.Lock()
_next_slot = 0.0


def _settings_key() -> tuple:
    s = settings.load()
    try:
        mtime = settings.COOKIES_FILE.stat().st_mtime_ns
    except OSError:
        mtime = None
    return s.get("proxy") or "", s.get("cookies_browser") or "", mtime


def client(other_browser: bool = False) -> _Client:
    """The shared connection, set up afresh when the proxy or login settings change, or after 30 minutes.

    other_browser: set it up again looking like the other browser (Firefox and Chrome get different answers).
    """
    global _client, _client_key
    with _client_lock:  # three jobs run at once, and reading a browser's login is slow
        key = _settings_key()
        stale = _client is None or _client_key != key or time.monotonic() - _client.created > CLIENT_TTL
        if stale or other_browser:
            target = reddit_target()
            if other_browser and _client is not None:
                target = "chrome" if _client.target == "firefox" else "firefox"
            _client, _client_key = _Client(target, key[0]), key
        return _client


def login_note() -> str | None:
    """A note for the result when the browser login couldn't be read for Reddit."""
    return _client.note if _client is not None else None


def _start_afresh() -> None:
    """Set the connection up again on the next request, with the login read afresh: the user may log in now."""
    global _client
    with _client_lock:
        _client = None
    forget_login()


def _wait_turn() -> None:
    """Keep Reddit requests a second apart across all jobs (the lock is held for the clock only)."""
    global _next_slot
    with _pace_lock:
        now = time.monotonic()
        slot = max(now, _next_slot)
        _next_slot = slot + MIN_GAP
    if slot > now:
        time.sleep(slot - now)


def _pause(job, seconds: float) -> None:
    """Wait, but stop at once if the user presses Cancel."""
    steps = max(1, int(seconds / 0.5))
    for _ in range(steps):
        if job is not None:
            job.check_cancel()
        time.sleep(seconds / steps)


def _get(c: _Client, url: str, params: dict | None = None, accept: str = "application/json"):
    _wait_turn()
    return c.session.get(url, params=params, headers={"Accept": accept}, timeout=20)


def _warm_up(c: _Client, post_slug: str | None = None) -> None:
    """Without a login, first get the anonymous session cookie a browser gets (yt-dlp's Reddit extractor does
    the same two steps: old.reddit.com, then the post's /svc/shreddit/ page)."""
    if c.logged_in or c.has("loid"):
        return
    steps = []
    if not c.warmed:
        c.warmed = True
        steps.append(("https://old.reddit.com/", None))
    if post_slug:
        steps.append((f"https://www.reddit.com/svc/shreddit/{post_slug}",
                      {"seeker-session": "false", "render-mode": "partial",
                       "referer": f"https://www.reddit.com/{post_slug}/"}))
    for url, params in steps:
        if c.has("loid"):
            break
        try:
            _get(c, url, params, accept="text/html")
        except Exception:  # noqa: BLE001 - only a head start
            pass


def _parse(r):
    """The JSON of a response, or None (Reddit answers with a web page when it blocks)."""
    ctype = (getattr(r, "headers", None) or {}).get("content-type", "")
    if "json" not in ctype and not (r.text or "").lstrip()[:1] in ("{", "["):
        return None
    try:
        return r.json()
    except ValueError:
        return None


def _is_block(r, data) -> bool:
    """A page Reddit sends apps it doesn't recognise, instead of the data (a 429 is that only if it says so)."""
    low = (r.text or "")[:20000].lower()
    if any(marker in low for marker in BLOCK_MARKERS):
        return True
    return r.status_code == 403 or (data is None and r.status_code == 200)


def _fetch(c: _Client, url: str, params: dict, job=None):
    """One Reddit JSON page: the data, or _BLOCKED. Raises ToolkitError for the other failures."""
    try:
        r = _get(c, url, params)
        if r.status_code == 429:  # wait out a short limit once
            reset = (getattr(r, "headers", None) or {}).get("x-ratelimit-reset")
            try:
                wait = float(reset) + 1 if reset is not None else None
            except ValueError:
                wait = None
            if wait is not None and wait <= 61:
                _pause(job, wait)
                r = _get(c, url, params)
    except NET_ERRORS as exc:
        raise ToolkitError(f"Couldn't reach Reddit: {exc}", "Check your internet connection and try again.") from exc
    data = _parse(r)
    if r.status_code == 200 and data is not None:
        return data
    if isinstance(data, dict) and data.get("reason") in FORBIDDEN_REASONS:
        raise ToolkitError(FORBIDDEN_REASONS[data["reason"]])
    if r.status_code == 404:
        raise ToolkitError("Reddit says this post, subreddit or user doesn't exist (or is banned/private).")
    if _is_block(r, data):
        return _BLOCKED
    if r.status_code == 429:
        raise ToolkitError("Reddit is limiting requests right now.", "Wait a minute or two and try again.")
    raise ToolkitError(f"Reddit returned an error (status {r.status_code}).", "Try again in a few minutes.")


def _blocked_error(c: _Client) -> ToolkitError:
    if c.logged_in:
        return ToolkitError("Reddit blocked this request even with your login.",
                            "Turn off any VPN or work/school network, wait a few minutes and try again.")
    if settings.COOKIES_FILE.exists():  # it wins over a browser login, so picking Firefox would change nothing
        return ToolkitError("Reddit now only lets apps read posts for visitors it recognises.",
                            "Your cookies.txt file has no Reddit login. Log in to Reddit in your browser, export "
                            "the file again and upload it in Settings, then try again.")
    return ToolkitError("Reddit now only lets apps read posts for visitors it recognises.",
                        "Open Reddit in Firefox and log in (or just open any post), then choose Firefox in "
                        "Settings > Use my browser login and try again.")


def get_json(path: str, params: dict | None = None, post_slug: str | None = None, job=None):
    """GET a Reddit .json page. On a block page old.reddit.com is tried, then the other browser's look.

    `job`, when given, lets Cancel stop a wait for Reddit's request limit.
    """
    params = {"raw_json": 1, **(params or {})}
    c = client()
    for retry in (False, True):
        if retry:
            c = client(other_browser=True)
        _warm_up(c, post_slug)
        for host in HOSTS:
            data = _fetch(c, host + path, params, job)
            if data is not _BLOCKED:
                return data
    if not c.logged_in:  # the hint says to log in to Reddit and try again: that try must read the browser again
        _start_afresh()
    raise _blocked_error(c)


def post_id(url: str) -> str:
    info = classify(url)
    shared = info.kind == "short"
    if shared:
        info = classify(resolve_redirects(url, settings.load().get("proxy") or ""))
    if info.platform != "reddit" or info.kind != "post" or not info.id:
        if shared:
            raise ToolkitError("Couldn't open this Reddit share link.",
                               "Open it in your browser and copy the address from the address bar, or set your "
                               "browser login in Settings.")
        raise ToolkitError("That doesn't look like a link to a Reddit post.",
                           "Open the post on Reddit and copy the link from the address bar or the Share button.")
    return info.id


def _preview(p: dict) -> str | None:
    try:
        return p["preview"]["images"][0]["source"]["url"]
    except (KeyError, IndexError, TypeError):
        thumb = p.get("thumbnail") or ""
        return thumb if thumb.startswith("http") else None


def post_fields(p: dict) -> dict:
    # A crosspost's text and video are in the original post, the last one in the chain.
    source = (p.get("crosspost_parent_list") or [None])[-1] or p
    crossposted = source is not p
    media_url = source.get("url_overridden_by_dest") or source.get("url") or ""
    video = (source.get("media") or {}).get("reddit_video") or (source.get("secure_media") or {}).get("reddit_video") or {}
    return {
        "id": p.get("id"),
        "title": p.get("title") or "",
        "body": p.get("selftext") or (source.get("selftext") if crossposted else "") or "",
        "crosspost_from": f"r/{source.get('subreddit')}" if crossposted and source.get("subreddit") else None,
        "crosspost_author": source.get("author") if crossposted else None,
        "author": p.get("author"),
        "subreddit": p.get("subreddit"),
        "score": p.get("score"),
        "upvote_ratio": p.get("upvote_ratio"),
        "num_comments": p.get("num_comments"),
        "created": p.get("created_utc"),
        "permalink": "https://www.reddit.com" + (p.get("permalink") or ""),
        "url": media_url,
        "is_video": bool(source.get("is_video")) or "v.redd.it" in media_url,
        "video_duration": video.get("duration"),
        # The video's own playlists: yt-dlp can read these without asking Reddit for the post again.
        "hls_url": video.get("hls_url"),
        "dash_url": video.get("dash_url"),
        "has_audio": video.get("has_audio"),
        "is_gif": bool(video.get("is_gif")),
        "nsfw": bool(p.get("over_18")),
        "flair": p.get("link_flair_text"),
        "awards": p.get("total_awards_received"),
        "crossposts": p.get("num_crossposts"),
        "subreddit_subscribers": p.get("subreddit_subscribers"),
        "thumbnail": _preview(p),
        "is_self": bool(p.get("is_self")),
        "stickied": bool(p.get("stickied") or p.get("pinned")),
    }


def video_playlists(post: dict) -> list[str]:
    """A Reddit video's own playlists: HLS with Reddit's captions turned on (as yt-dlp does), then DASH.

    yt-dlp reads these straight from v.redd.it, without asking Reddit for the post a second time: that second
    ask is what Reddit blocks (yt-dlp issues 17856 and 18144; gallery-dl does the same since issue 8657).
    """
    found = []
    if post.get("hls_url"):
        parsed = urlparse(post["hls_url"])
        query = parse_qs(parsed.query)
        wanted = (query.get("f") or [""])[0]
        if "subsAll" not in wanted:
            query["f"] = [wanted + ",subsAll" if wanted else "hd,subsAll"]
        found.append(parsed._replace(query=urlencode(query, doseq=True, safe=",")).geturl())
    if post.get("dash_url"):
        found.append(post["dash_url"])
    return found


def _comments(children: list, limit: int, depth: int, max_replies: int = 2) -> list[dict]:
    out = []
    for child in children or []:
        if child.get("kind") != "t1":
            continue
        d = child.get("data") or {}
        body = (d.get("body") or "").strip()
        if d.get("stickied") or d.get("author") == "AutoModerator" or body in ("", "[deleted]", "[removed]"):
            continue
        item = {"author": d.get("author"), "score": d.get("score"), "body": body, "replies": []}
        replies = d.get("replies")
        if depth > 1 and isinstance(replies, dict):
            item["replies"] = _comments((replies.get("data") or {}).get("children"), max_replies, depth - 1)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def fetch_thread(url: str, comment_limit: int = 20, job=None) -> dict:
    pid = post_id(url)
    data = get_json(f"/comments/{pid}.json", {"sort": "top", "limit": 100, "depth": 3}, post_slug=f"comments/{pid}",
                    job=job)
    try:
        post = data[0]["data"]["children"][0]["data"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ToolkitError("Reddit sent back something unexpected for this post.") from exc
    children = (data[1].get("data") or {}).get("children") if len(data) > 1 else []
    return {"post": post_fields(post), "comments": _comments(children, comment_limit, depth=2) if comment_limit else []}


def short_number(n) -> str:
    if n is None:
        return "?"
    n = float(n)
    for unit, size in (("M", 1e6), ("k", 1e3)):
        if abs(n) >= size:
            return f"{n / size:.1f}".rstrip("0").rstrip(".") + unit
    return str(int(n))


def thread_to_text(thread: dict) -> str:
    p = thread["post"]
    date = dt.datetime.fromtimestamp(p["created"], dt.timezone.utc).strftime("%b %d, %Y") if p.get("created") else ""
    lines = [p["title"], "", " · ".join(x for x in (
        f"r/{p['subreddit']}" if p.get("subreddit") else "",
        f"u/{p['author']}" if p.get("author") else "",
        f"{short_number(p.get('score'))} upvotes",
        f"{short_number(p.get('num_comments'))} comments",
        date,
    ) if x)]
    if p.get("crosspost_from"):
        lines.append(f"Crossposted from {p['crosspost_from']}"
                     + (f" by u/{p['crosspost_author']}" if p.get("crosspost_author") else ""))
    if p.get("body"):
        lines += ["", p["body"].strip()]
    elif not p.get("is_self") and p.get("url") and not p.get("is_video"):
        lines += ["", f"Link: {p['url']}"]
    if thread.get("comments"):
        lines += ["", "──────── Top comments ────────"]
        for c in thread["comments"]:
            lines += ["", f"u/{c['author']} · {short_number(c.get('score'))} points", c["body"]]
            for r in c.get("replies") or []:
                lines += ["", f"    ↳ u/{r['author']} · {short_number(r.get('score'))} points"]
                lines += ["    " + ln for ln in r["body"].split("\n")]
    return "\n".join(lines).strip()


def listing(path: str, limit: int, params: dict | None = None, job=None, progress=(0.1, 0.9)) -> list[dict]:
    """Page through a Reddit listing (100 per page) and return raw post dicts."""
    posts, after = [], None
    lo, hi = progress
    while len(posts) < limit:
        query = {"limit": min(100, limit - len(posts)), **(params or {})}
        if after:
            query["after"] = after
        data = get_json(path, query, job=job)
        page = [c["data"] for c in (data.get("data") or {}).get("children", []) if c.get("kind") == "t3"]
        posts.extend(page)
        after = (data.get("data") or {}).get("after")
        if job is not None:
            job.check_cancel()
            job.update(lo + (hi - lo) * min(len(posts) / limit, 1), f"Loaded {len(posts)} posts…")
        if not after or not page:
            break
        time.sleep(0.6)
    return posts[:limit]


def subreddit_about(name: str, job=None) -> dict:
    data = get_json(f"/r/{name}/about.json", job=job).get("data") or {}
    if not data.get("display_name"):
        raise ToolkitError(f"Couldn't find r/{name}.")
    return {
        "name": f"r/{data.get('display_name')}",
        "title": data.get("title"),
        "description": data.get("public_description"),
        "subscribers": data.get("subscribers"),
        "active": data.get("active_user_count") or data.get("accounts_active"),
        "created": data.get("created_utc"),
        "icon": (data.get("community_icon") or data.get("icon_img") or "").split("?")[0] or None,
        "nsfw": data.get("over18"),
        "url": f"https://www.reddit.com/r/{data.get('display_name')}/",
    }


def user_about(name: str, job=None) -> dict:
    data = get_json(f"/user/{name}/about.json", job=job).get("data") or {}
    if not data.get("name"):
        raise ToolkitError(f"Couldn't find u/{name}.")
    sub = data.get("subreddit") or {}
    return {
        "name": f"u/{data.get('name')}",
        "karma": data.get("total_karma"),
        "link_karma": data.get("link_karma"),
        "comment_karma": data.get("comment_karma"),
        "followers": sub.get("subscribers"),
        "created": data.get("created_utc"),
        "icon": (data.get("icon_img") or "").split("?")[0] or None,
        "description": sub.get("public_description"),
        "url": f"https://www.reddit.com/user/{data.get('name')}/",
    }
