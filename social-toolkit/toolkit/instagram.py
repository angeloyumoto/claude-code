"""Instagram profiles: public numbers from Instagram's own web endpoints.

Without a login Instagram returns the profile and the latest 12 posts. With the user's browser
cookies (Settings > "Use my browser login") it also allows paging through older posts.
"""

from __future__ import annotations

import time

import requests

from . import settings
from .errors import COOKIE_HINT, ToolkitError
from .platforms import BROWSER_UA

APP_ID = "936619743392459"  # the public app id Instagram's own website sends
PROFILE_URL = "https://www.instagram.com/api/v1/users/web_profile_info/"
FEED_URL = "https://www.instagram.com/api/v1/feed/user/{user_id}/"


def _load_cookies():
    s = settings.load()
    try:
        if settings.COOKIES_FILE.exists():
            from yt_dlp.cookies import YoutubeDLCookieJar

            jar = YoutubeDLCookieJar(str(settings.COOKIES_FILE))
            jar.load()
            return jar
        if s.get("cookies_browser"):
            from yt_dlp.cookies import extract_cookies_from_browser

            return extract_cookies_from_browser(s["cookies_browser"])
    except Exception as exc:  # noqa: BLE001
        raise ToolkitError(f"Couldn't read your browser login cookies: {exc}",
                           "Close the browser completely and try again, or upload a cookies.txt file.") from exc
    return None


def session() -> tuple[requests.Session, bool]:
    s = requests.Session()
    s.headers.update({
        "User-Agent": BROWSER_UA,
        "X-IG-App-ID": APP_ID,
        "X-ASBD-ID": "129477",
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.instagram.com/",
        "Origin": "https://www.instagram.com",
    })
    proxy = settings.load().get("proxy")
    if proxy:
        s.proxies.update({"http": proxy, "https": proxy})
    logged_in = False
    jar = _load_cookies()
    if jar is not None:
        for cookie in jar:
            if "instagram.com" in (cookie.domain or ""):
                s.cookies.set_cookie(cookie)
                if cookie.name == "sessionid" and cookie.value:
                    logged_in = True
                if cookie.name == "csrftoken":
                    s.headers["X-CSRFToken"] = cookie.value
    return s, logged_in


def _json(r: requests.Response) -> dict:
    if r.status_code == 404:
        raise ToolkitError("Couldn't find that Instagram account.", "Check the spelling of the username.")
    if r.status_code == 429:
        raise ToolkitError("Instagram is limiting requests from your connection.",
                           "Wait 10–15 minutes and try again. Being logged in (Settings) helps.")
    if r.status_code in (401, 403) or "/accounts/login" in r.url:
        raise ToolkitError("Instagram wants you to be logged in to see this.", COOKIE_HINT)
    if r.status_code >= 400:
        raise ToolkitError(f"Instagram returned an error (status {r.status_code}).")
    try:
        data = r.json()
    except ValueError as exc:
        raise ToolkitError("Instagram sent a login page instead of data.", COOKIE_HINT) from exc
    if data.get("require_login") or data.get("message") in ("checkpoint_required", "login_required"):
        raise ToolkitError("Instagram wants you to be logged in to see this.", COOKIE_HINT)
    return data


def _count(value) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def node_item(node: dict) -> dict:
    """A post from the web_profile_info response (GraphQL-style 'node')."""
    shortcode = node.get("shortcode")
    is_reel = node.get("product_type") == "clips"
    caption_edges = ((node.get("edge_media_to_caption") or {}).get("edges") or [])
    caption = (caption_edges[0].get("node") or {}).get("text", "") if caption_edges else ""
    typename = node.get("__typename", "")
    return {
        "id": shortcode,
        "url": f"https://www.instagram.com/{'reel' if is_reel else 'p'}/{shortcode}/",
        "title": caption.split("\n")[0][:150],
        "timestamp": node.get("taken_at_timestamp"),
        "duration": node.get("video_duration"),
        "views": _count(node.get("video_view_count") or node.get("video_play_count")) if node.get("is_video") else None,
        "likes": _count((node.get("edge_liked_by") or node.get("edge_media_preview_like") or {}).get("count")),
        "comments": _count((node.get("edge_media_to_comment") or {}).get("count")),
        "type": "reel" if is_reel else "carousel" if typename == "GraphSidecar" else
                "video" if node.get("is_video") else "image",
        "thumbnail": node.get("thumbnail_src") or node.get("display_url"),
        "pinned": bool(node.get("pinned_for_users")),
    }


def feed_item(x: dict) -> dict:
    """A post from the logged-in feed endpoint."""
    code = x.get("code")
    is_reel = x.get("product_type") == "clips"
    media_type = x.get("media_type")
    candidates = ((x.get("image_versions2") or {}).get("candidates") or [])
    if not candidates and x.get("carousel_media"):
        candidates = ((x["carousel_media"][0].get("image_versions2") or {}).get("candidates") or [])
    views = None
    for key in ("play_count", "ig_play_count", "view_count", "video_view_count"):
        if _count(x.get(key)):
            views = _count(x.get(key))
            break
    return {
        "id": code,
        "url": f"https://www.instagram.com/{'reel' if is_reel else 'p'}/{code}/",
        "title": ((x.get("caption") or {}).get("text") or "").split("\n")[0][:150],
        "timestamp": x.get("taken_at"),
        "duration": x.get("video_duration"),
        "views": views,
        "likes": _count(x.get("like_count")),
        "comments": _count(x.get("comment_count")),
        "type": "reel" if is_reel else "carousel" if media_type == 8 else "video" if media_type == 2 else "image",
        "thumbnail": candidates[-1]["url"] if candidates else None,
        "pinned": bool(x.get("timeline_pinned_user_ids")),
    }


def fetch_profile(username: str, limit: int, job=None) -> tuple[dict, list[dict], list[str]]:
    username = username.strip("@/ ")
    sess, logged_in = session()
    try:
        r = sess.get(PROFILE_URL, params={"username": username}, timeout=20)
    except requests.RequestException as exc:
        raise ToolkitError(f"Couldn't reach Instagram: {exc}") from exc
    user = (_json(r).get("data") or {}).get("user")
    if not user:
        raise ToolkitError(f"Couldn't find @{username} on Instagram.")
    timeline = user.get("edge_owner_to_timeline_media") or {}
    profile = {
        "name": user.get("full_name") or user.get("username"),
        "handle": "@" + (user.get("username") or username),
        "url": f"https://www.instagram.com/{user.get('username') or username}/",
        "avatar": user.get("profile_pic_url_hd") or user.get("profile_pic_url"),
        "description": user.get("biography"),
        "followers": _count((user.get("edge_followed_by") or {}).get("count")),
        "following": _count((user.get("edge_follow") or {}).get("count")),
        "total_posts": _count(timeline.get("count")),
        "verified": user.get("is_verified"),
        "category": user.get("category_name"),
    }
    items = [node_item(e.get("node") or {}) for e in timeline.get("edges") or []]
    notes: list[str] = []
    if user.get("is_private") and not items:
        notes.append("This account is private, so only its profile numbers are visible.")
    wants_more = limit > len(items) and (profile["total_posts"] or 0) > len(items)
    if wants_more and logged_in and user.get("id"):
        try:
            more = fetch_feed(sess, user["id"], limit, job)
            if more:
                items = more
        except ToolkitError as exc:
            notes.append(f"Couldn't load older posts ({exc}). Showing the latest {len(items)}.")
    elif wants_more:
        notes.append(f"Instagram shows only the latest {len(items)} posts unless you're logged in. To scan more, "
                     "open Settings and pick the browser where you're logged into Instagram.")
    return profile, items[:limit], notes


def fetch_feed(sess: requests.Session, user_id: str, limit: int, job=None) -> list[dict]:
    items, max_id = [], None
    while len(items) < limit:
        params = {"count": 33}
        if max_id:
            params["max_id"] = max_id
        try:
            r = sess.get(FEED_URL.format(user_id=user_id), params=params, timeout=20)
        except requests.RequestException as exc:
            raise ToolkitError(f"Couldn't reach Instagram: {exc}") from exc
        data = _json(r)
        items += [feed_item(x) for x in data.get("items") or []]
        if job is not None:
            job.check_cancel()
            job.update(0.2 + 0.7 * min(len(items) / limit, 1), f"Loaded {len(items)} posts…")
        max_id = data.get("next_max_id")
        if not data.get("more_available") or not max_id:
            break
        time.sleep(1.2)
    return items[:limit]
