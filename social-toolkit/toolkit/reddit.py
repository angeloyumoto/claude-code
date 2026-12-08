"""Reddit posts, comment threads, subreddits and users through Reddit's public JSON pages."""

from __future__ import annotations

import datetime as dt
import time

import requests

from . import settings
from .errors import ToolkitError
from .platforms import classify, resolve_redirects

USER_AGENT = "web:social-toolkit:1.0 (personal research tool)"
HOSTS = ("https://www.reddit.com", "https://old.reddit.com")


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    proxy = settings.load().get("proxy")
    if proxy:
        s.proxies.update({"http": proxy, "https": proxy})
    return s


def get_json(path: str, params: dict | None = None):
    """GET a Reddit .json page, trying old.reddit.com if www is refused."""
    params = {"raw_json": 1, **(params or {})}
    session = _session()
    last_status = None
    for host in HOSTS:
        try:
            r = session.get(host + path, params=params, timeout=20)
        except requests.RequestException as exc:
            raise ToolkitError(f"Couldn't reach Reddit: {exc}",
                               "Check your internet connection and try again.") from exc
        last_status = r.status_code
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:
                last_status = "html"
                continue
        if r.status_code == 404:
            raise ToolkitError("Reddit says this post, subreddit or user doesn't exist (or is banned/private).")
        if r.status_code in (403, 429):
            continue
    if last_status == 429:
        raise ToolkitError("Reddit is limiting requests right now.", "Wait a minute or two and try again.")
    raise ToolkitError(
        f"Reddit refused the request (status {last_status}).",
        "Reddit sometimes blocks automated requests, especially over a VPN. Turn off any VPN, wait a few "
        "minutes and try again.")


def post_id(url: str) -> str:
    info = classify(url)
    if info.kind == "short":
        info = classify(resolve_redirects(url, settings.load().get("proxy") or ""))
    if info.platform != "reddit" or info.kind != "post" or not info.id:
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
    source = p
    if p.get("crosspost_parent_list"):
        source = p["crosspost_parent_list"][0] or p
    media_url = source.get("url_overridden_by_dest") or source.get("url") or ""
    video = (source.get("media") or {}).get("reddit_video") or (source.get("secure_media") or {}).get("reddit_video") or {}
    return {
        "id": p.get("id"),
        "title": p.get("title") or "",
        "body": p.get("selftext") or "",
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
        "nsfw": bool(p.get("over_18")),
        "flair": p.get("link_flair_text"),
        "awards": p.get("total_awards_received"),
        "crossposts": p.get("num_crossposts"),
        "subreddit_subscribers": p.get("subreddit_subscribers"),
        "thumbnail": _preview(p),
        "is_self": bool(p.get("is_self")),
        "stickied": bool(p.get("stickied") or p.get("pinned")),
    }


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


def fetch_thread(url: str, comment_limit: int = 20) -> dict:
    pid = post_id(url)
    data = get_json(f"/comments/{pid}.json", {"sort": "top", "limit": 100, "depth": 3})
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
        data = get_json(path, query)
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


def subreddit_about(name: str) -> dict:
    data = get_json(f"/r/{name}/about.json").get("data") or {}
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


def user_about(name: str) -> dict:
    data = get_json(f"/user/{name}/about.json").get("data") or {}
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
