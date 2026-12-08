"""Instagram profiles: public numbers from Instagram's own web endpoints.

Without a login Instagram returns the profile and the latest 12 posts. With the user's browser
cookies (Settings > "Use my browser login") it also allows paging through older posts.
"""

from __future__ import annotations

import json
import random
import re
import time

import requests

from . import settings
from .errors import COOKIE_HINT, ToolkitError
from .platforms import BROWSER_UA
from .ytdlp_utils import impersonate_target, login_jar

APP_ID = "936619743392459"  # the public app id Instagram's own website sends
PROFILE_URL = "https://www.instagram.com/api/v1/users/web_profile_info/"
FEED_URL = "https://www.instagram.com/api/v1/feed/user/{user_id}/"
MEDIA_URL = "https://www.instagram.com/api/v1/media/{pk}/info/"
PAGE_URL = "https://www.instagram.com/{username}/"
# Instagram only puts the profile into its page when the request looks like a browser opening it (instaloader).
PAGE_HEADERS = {"Accept": "text/html", "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none"}
PAGE_NOTE = ("Instagram's data service refused the request, so numbers come from the public profile page; some "
             "post counts may be missing.")
_JSON_SCRIPT = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)
_SHORTCODE_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

NET_ERRORS: tuple = (requests.RequestException,)
try:  # curl_cffi's errors aren't requests' ones
    from curl_cffi.requests.exceptions import RequestException as _CurlRequestException

    NET_ERRORS += (_CurlRequestException,)
except Exception:  # noqa: BLE001 - optional dependency
    pass


class AccountNotFound(ToolkitError):
    """Instagram says there's no such account (the public page won't have it either)."""


def _new_session(target: str = "chrome"):
    """(session, its cookie jar). curl_cffi speaks HTTP/2 with a browser's handshake and user agent: Instagram
    answers plain HTTP/1.1 clients such as requests with "429 Too Many Requests" (instaloader PR 2730)."""
    try:
        from curl_cffi import requests as creq

        s = creq.Session(impersonate=target)
        jar = s.cookies.jar
    except Exception:  # noqa: BLE001 - optional dependency
        s = requests.Session()
        s.headers["User-Agent"] = BROWSER_UA
        jar = s.cookies
    proxy = settings.load().get("proxy")
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    return s, jar


def session():
    """A connection to Instagram's web API with the login from Settings, and whether it is logged in."""
    # The login's own browser: Instagram can refuse a login sent with another browser's user agent.
    s, cookies = _new_session(impersonate_target())
    s.headers.update({
        "X-IG-App-ID": APP_ID,
        "X-ASBD-ID": "129477",
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.instagram.com/",
        "Origin": "https://www.instagram.com",
    })
    logged_in = False
    jar = login_jar()  # raises LoginReadError, with a hint for the browser that failed
    if jar is not None:
        for cookie in jar:
            if "instagram.com" in (cookie.domain or ""):
                cookies.set_cookie(cookie)
                if cookie.name == "sessionid" and cookie.value:
                    logged_in = True
                if cookie.name == "csrftoken":
                    s.headers["X-CSRFToken"] = cookie.value
    return s, logged_in


def _json(r, logged_in: bool = False) -> dict:
    # An error's own words (a profile's bio could hold the same words, so only for errors).
    body = (getattr(r, "text", "") or "")[:300].lower() if r.status_code >= 400 else ""
    url = str(getattr(r, "url", "") or "")
    if r.status_code == 404:
        raise AccountNotFound("Couldn't find that Instagram account.", "Check the spelling of the username.")
    if "please wait a few minutes" in body:
        raise ToolkitError("Instagram has paused requests for a while (not a login problem).",
                           "Wait 30–60 minutes and scan fewer profiles in a row.")
    if "useragent mismatch" in body:
        raise ToolkitError("Instagram didn't accept the borrowed login.",
                           "Pick the browser again in Settings or upload a fresh cookies.txt.")
    if "feedback_required" in body or "checkpoint_required" in body or "/challenge" in url:
        raise ToolkitError("Instagram wants a security check first.",
                           "Open Instagram in your browser and clear any security check, then try again.")
    if r.status_code == 429:
        raise ToolkitError("Instagram is limiting requests from your connection.",
                           "Wait 10–15 minutes and try again. Being logged in (Settings) helps.")
    if (r.status_code in (401, 403) or "/accounts/login" in url) and logged_in:
        raise ToolkitError("Instagram refused the request, even with your login.",
                           "Check that Instagram works in your browser, wait a while, then try again.")
    if r.status_code in (401, 403) or "/accounts/login" in url:
        raise ToolkitError("Instagram wants you to be logged in to see this.", COOKIE_HINT)
    if r.status_code >= 400:
        raise ToolkitError(f"Instagram returned an error (status {r.status_code}).")
    try:
        data = r.json()
    except ValueError as exc:
        raise ToolkitError("Instagram sent a login page instead of data.", COOKIE_HINT) from exc
    if data.get("message") in ("checkpoint_required", "feedback_required"):
        raise ToolkitError("Instagram wants a security check first.",
                           "Open Instagram in your browser and clear any security check, then try again.")
    if data.get("require_login") or data.get("message") == "login_required":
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


def _query_results(blob):
    """The data of each query result a page embeds ({"__bbox": {"result": {"data": …}}}), however deep."""
    stack = [blob]
    while stack:
        obj = stack.pop()
        if isinstance(obj, dict):
            result = (obj.get("__bbox") or {}).get("result") if isinstance(obj.get("__bbox"), dict) else None
            if isinstance(result, dict) and isinstance(result.get("data"), dict):
                yield result["data"]
            stack.extend(obj.values())
        elif isinstance(obj, list):
            stack.extend(obj)


def parse_profile_page(html: str, username: str):
    """(profile, latest posts, {"user_id", "private"}) from a profile page's embedded data, or None."""
    user: dict = {}
    for script in _JSON_SCRIPT.finditer(html or ""):
        try:
            blob = json.loads(script.group(1))
        except ValueError:
            continue
        for data in _query_results(blob):
            if isinstance(data.get("xig_user_by_username"), dict):
                user.update(data["xig_user_by_username"])
    if not user.get("pk"):  # the page's "id" isn't the user id, "pk" is
        return None
    name = user.get("username") or username
    profile = {
        "name": user.get("full_name") or name,
        "handle": "@" + name,
        "url": f"https://www.instagram.com/{name}/",
        "avatar": (user.get("hd_profile_pic_url_info") or {}).get("url") or user.get("profile_pic_url"),
        "description": user.get("biography"),
        "followers": _count(user.get("follower_count")),
        "following": _count(user.get("following_count")),
        "total_posts": _count(user.get("all_media_count") if user.get("all_media_count") is not None
                              else user.get("media_count")),
        "verified": user.get("is_verified"),
        "category": user.get("category"),
    }
    edges = (user.get("polaris_ordered_timeline_connection") or {}).get("edges") or []
    items = [feed_item(e["node"]) for e in edges if isinstance(e, dict) and (e.get("node") or {}).get("code")]
    return profile, items, {"user_id": str(user["pk"]), "private": bool(user.get("is_private"))}


def profile_from_page(username: str):
    """The profile from its public page, opened as a logged-out visitor (like instaloader 4.16), or None."""
    username = username.lower()  # Instagram names are lower case; a capital redirects, which reads as the login page
    s, _ = _new_session()
    try:
        r = s.get(PAGE_URL.format(username=username), headers=PAGE_HEADERS, allow_redirects=False, timeout=20)
    except NET_ERRORS:
        return None
    if r.status_code != 200:  # a redirect is the login page
        return None
    return parse_profile_page(r.text, username)


def shortcode_to_pk(code: str) -> int:
    """A post's number from the code in its link (yt-dlp's _id_to_pk)."""
    if len(code) > 28:
        code = code[:-28]  # private posts' codes carry 28 more characters
    pk = 0
    for char in code:
        pk = pk * 64 + _SHORTCODE_CHARS.index(char)
    return pk


def media_views(code: str) -> int | None:
    """A post's views from Instagram's media endpoint (logged in only), which yt-dlp leaves out (issue 18121)."""
    sess, logged_in = session()
    if not logged_in:
        return None
    try:
        r = sess.get(MEDIA_URL.format(pk=shortcode_to_pk(code)), timeout=20)
    except NET_ERRORS:
        return None
    found = _json(r, logged_in=True).get("items") or []
    return feed_item(found[0])["views"] if found else None


def _api_profile(user: dict, username: str):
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
    return profile, items, {"user_id": user.get("id"), "private": bool(user.get("is_private"))}


def fetch_profile(username: str, limit: int, job=None) -> tuple[dict, list[dict], list[str]]:
    username = username.strip("@/ ")
    sess, logged_in = session()
    notes: list[str] = []
    try:
        r = sess.get(PROFILE_URL, params={"username": username}, timeout=20)
    except NET_ERRORS as exc:
        raise ToolkitError(f"Couldn't reach Instagram: {exc}") from exc
    try:
        user = (_json(r, logged_in).get("data") or {}).get("user")
        if not user:
            raise AccountNotFound(f"Couldn't find @{username} on Instagram.")
        profile, items, about = _api_profile(user, username)
    except AccountNotFound:
        raise
    except ToolkitError:
        # The API refuses some profiles and some connections (400, 401, 429) while the public page still works.
        if job is not None:
            job.update(stage="Reading the public profile page…")
        page = profile_from_page(username)
        if page is None:
            raise
        profile, items, about = page
        notes.append(PAGE_NOTE)
    if about["private"] and not items:
        notes.append("This account is private, so only its profile numbers are visible.")
    wants_more = limit > len(items) and (profile["total_posts"] or 0) > len(items)
    if wants_more and logged_in and about["user_id"]:
        try:
            more, note = fetch_feed(sess, about["user_id"], limit, job)
            if more:
                items = more
                if PAGE_NOTE in notes:  # the feed has every post's numbers
                    notes.remove(PAGE_NOTE)
            if note:
                notes.append(note)
        except ToolkitError as exc:
            notes.append(f"Couldn't load older posts ({exc}). Showing the latest {len(items)}." if items
                         else f"Couldn't load the posts ({exc}).")
    elif wants_more and items:
        notes.append(f"Instagram shows only the latest {len(items)} posts unless you're logged in. To scan more, "
                     "open Settings and pick the browser where you're logged into Instagram.")
    elif wants_more and not about["private"]:  # the public page can have the profile's numbers but not its posts
        notes.append("Couldn't read this profile's posts, only its numbers. To see the posts, open Settings and "
                     "pick the browser where you're logged into Instagram.")
    return profile, items[:limit], notes


def _pause(job, seconds: float) -> None:
    """Wait, but stop at once if the user presses Cancel."""
    steps = max(1, int(seconds / 0.5))
    for _ in range(steps):
        if job is not None:
            job.check_cancel()
        time.sleep(seconds / steps)


def fetch_feed(sess, user_id: str, limit: int, job=None) -> tuple[list[dict], str | None]:
    """Page through a profile's posts with the user's own login: (posts, a note if it stopped early).

    Slowly, a few seconds between pages as gallery-dl does: Instagram flags accounts that page quickly
    ("suspected automated behaviour", gallery-dl issue 5598), and that would hit the user's own account.
    """
    items, max_id = [], None
    while len(items) < limit:
        params = {"count": 33}
        if max_id:
            params["max_id"] = max_id
        try:
            try:
                r = sess.get(FEED_URL.format(user_id=user_id), params=params, timeout=20)
            except NET_ERRORS as exc:
                raise ToolkitError(f"Couldn't reach Instagram: {exc}") from exc
            data = _json(r, logged_in=True)
        except ToolkitError:
            if not items:
                raise
            return items[:limit], (f"Instagram started limiting requests, so only the first {len(items)} posts "
                                   "were loaded.")
        items += [feed_item(x) for x in data.get("items") or []]
        if job is not None:
            job.check_cancel()
            job.update(0.2 + 0.7 * min(len(items) / limit, 1), f"Loaded {len(items)} posts…")
        max_id = data.get("next_max_id")
        if not data.get("more_available") or not max_id or len(items) >= limit:
            break
        if job is not None:
            job.update(stage=f"Loaded {len(items)} posts… pausing a few seconds so Instagram doesn't flag "
                             "your account")
        _pause(job, random.uniform(4, 8))
    return items[:limit], None
