"""TikTok profile numbers (followers, total likes, video count) from the public profile page."""

from __future__ import annotations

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


def _fetch_html(url: str) -> str | None:
    proxy = settings.load().get("proxy")
    proxies = {"http": proxy, "https": proxy} if proxy else None
    try:  # curl_cffi looks like a real Chrome browser, which TikTok expects
        from curl_cffi import requests as creq

        r = creq.get(url, impersonate="chrome", timeout=20, proxies=proxies)
        if r.status_code == 200:
            return r.text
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
    info = ((data.get("__DEFAULT_SCOPE__") or {}).get("webapp.user-detail") or {}).get("userInfo") or {}
    user = info.get("user") or {}
    stats = info.get("stats") or info.get("statsV2") or {}
    if not user:
        return {}
    return {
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


def user_stats(handle: str) -> dict:
    html = _fetch_html(f"https://www.tiktok.com/@{handle}")
    return parse_profile_html(html) if html else {}
