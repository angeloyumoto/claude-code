"""TikTok profile numbers (followers, total likes, video count) from the public profile page."""

from __future__ import annotations

import base64
import hashlib
import json
import re

import requests

from . import settings
from .platforms import BROWSER_UA

_DATA_RE = re.compile(r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', re.S)


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _class_of(html: str, element_id: str) -> str | None:
    """The class="…" of the element with this id (TikTok's robot puzzle keeps its data there)."""
    tag = re.search(r'<[^>]*\bid="%s"[^>]*>' % re.escape(element_id), html)
    found = re.search(r'\bclass="([^"]*)"', tag.group(0)) if tag else None
    return found.group(1) if found else None


def _b64(text: str) -> bytes:
    return base64.b64decode(text + "===")  # TikTok leaves out the padding


def solve_challenge(html: str) -> dict | None:
    """The cookies that answer TikTok's "Please wait…" page, or None if this isn't one (or it can't be solved).

    The page asks the browser for the number n where sha256(a + n) equals c, then sets it as a cookie. yt-dlp
    does this for video pages only; gallery-dl does it for profile pages too.
    """
    data_text, cookie_name = _class_of(html, "cs"), _class_of(html, "wci")
    if not data_text or not cookie_name:
        return None
    try:
        data = json.loads(_b64(data_text))
        expected = _b64(data["v"]["c"])
        base = hashlib.sha256(_b64(data["v"]["a"]))
    except (ValueError, KeyError, TypeError):
        return None
    for n in range(1_000_001):
        test = base.copy()
        test.update(str(n).encode())
        if test.digest() == expected:
            break
    else:
        return None
    data["d"] = base64.b64encode(str(n).encode()).decode()
    cookies = {cookie_name: base64.b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()}
    other_name, other_value = _class_of(html, "rci"), _class_of(html, "rs")
    if other_name and other_value:
        cookies[other_name] = other_value
    return cookies


def _fetch_html(url: str) -> str | None:
    proxy = settings.load().get("proxy")
    proxies = {"http": proxy, "https": proxy} if proxy else None
    try:  # curl_cffi looks like a real Chrome browser, which TikTok expects
        from curl_cffi import requests as creq

        with creq.Session(impersonate="chrome", timeout=20) as s:
            if proxies:
                s.proxies = proxies
            r = s.get(url)
            html = r.text if r.status_code == 200 else None
            if html and not _DATA_RE.search(html) and 'id="cs"' in html:
                try:  # the robot puzzle: answer it and load the page once more, as a browser would
                    cookies = solve_challenge(html) or {}
                    for name, value in cookies.items():
                        s.cookies.set(name, value, domain=".tiktok.com")
                    if cookies:
                        again = s.get(url)
                        if again.status_code == 200:
                            html = again.text
                except Exception:  # noqa: BLE001 - keep the page we have
                    pass
            if html:
                return html
    except Exception:  # noqa: BLE001 - optional dependency / blocked request
        pass
    try:
        r = requests.get(url, headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"},
                         timeout=20, proxies=proxies)
        return r.text if r.status_code == 200 else None
    except requests.RequestException:
        return None


def parse_profile_html(html: str) -> dict:
    m = _DATA_RE.search(html or "")
    if not m:
        return {}
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return {}
    detail = (data.get("__DEFAULT_SCOPE__") or {}).get("webapp.user-detail") or {}
    info = detail.get("userInfo") or {}
    user = info.get("user") or {}
    stats = info.get("stats") or info.get("statsV2") or {}
    # TikTok's own code for a profile it won't show: 10221 no such account, 10222 private, 10231 region-locked.
    status = _int(detail.get("statusCode")) or None
    if not user:
        return {"status": status} if status else {}
    out = {
        "name": user.get("nickname"),
        "handle": user.get("uniqueId"),
        "avatar": user.get("avatarLarger") or user.get("avatarMedium") or user.get("avatarThumb"),
        "description": user.get("signature"),
        "verified": user.get("verified"),
        "followers": _int(stats.get("followerCount")),
        "following": _int(stats.get("followingCount")),
        "total_likes": _int(stats.get("heartCount") or stats.get("heart")),
        "total_posts": _int(stats.get("videoCount")),
    }
    if user.get("secUid"):
        out["sec_uid"] = user["secUid"]  # what yt-dlp can list the videos by without opening this page again
    if status:
        out["status"] = status
    return out


def user_stats(handle: str) -> dict:
    html = _fetch_html(f"https://www.tiktok.com/@{handle}")
    return parse_profile_html(html) if html else {}
