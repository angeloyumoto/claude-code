"""Optional YouTube Data API v3 client (free key from Google Cloud) for fast, exact channel numbers."""

from __future__ import annotations

import datetime as dt
import re

import requests

from . import settings
from .errors import ToolkitError
from .platforms import BROWSER_UA, classify

BASE = "https://www.googleapis.com/youtube/v3"
TAB_PLAYLIST_PREFIX = {"videos": "UULF", "shorts": "UUSH", "streams": "UULV", "all": "UU"}
_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$")
# Settings' "Check key" button says these too (server.check_key)
QUOTA_USED_UP = "Your YouTube API key has used up today's free quota."
QUOTA_RESETS = "It resets at midnight Pacific time."
API_OFF = "The YouTube Data API v3 isn't switched on for this key."
TURN_API_ON = "In Google Cloud Console, enable \"YouTube Data API v3\" for the key's project."
NO_ANSWER = "The YouTube API didn't answer in time."
UNREACHABLE = "Couldn't reach the YouTube API."


class ApiNotFound(ToolkitError):
    pass


def parse_duration(value: str | None) -> int | None:
    m = _DURATION.match(value or "")
    if not m or not any(m.groups()):
        return None
    days, hours, minutes, seconds = m.groups()
    return int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes or 0) * 60 + int(float(seconds or 0))


def parse_time(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _get(endpoint: str, params: dict, key: str) -> dict:
    proxy = settings.load().get("proxy")
    try:
        r = requests.get(f"{BASE}/{endpoint}", params={**params, "key": key}, timeout=20,
                         proxies={"http": proxy, "https": proxy} if proxy else None)
    # Never the error's own text: it holds the web address asked for, key and all, and the message is shown on
    # screen (Analytics puts it in a note).
    except requests.Timeout as exc:
        raise ToolkitError(NO_ANSWER, "Check your internet connection, then try again.") from exc
    except requests.RequestException as exc:
        raise ToolkitError(UNREACHABLE, "Check your internet connection, or the proxy in Settings > Advanced.") from exc
    if r.status_code == 200:
        return r.json()
    problem, message = error_kind(r)
    if problem == "quota":
        raise ToolkitError(QUOTA_USED_UP, QUOTA_RESETS + " Until then the normal scan is used.")
    if problem == "key":
        raise ToolkitError("The YouTube API key isn't valid.", "Check it in Settings > YouTube API key.")
    if problem == "off":
        raise ToolkitError(API_OFF, TURN_API_ON)
    if r.status_code == 404:
        raise ApiNotFound(f"YouTube API: not found ({message})")
    raise ToolkitError(f"YouTube API error: {message}")


def error_kind(r: requests.Response) -> tuple[str, str]:
    """What an error answer means: "quota" (used up for today), "key" (not valid), "off" (the API isn't switched on
    for the key's project) or "" (something else), with Google's own message."""
    try:
        err = r.json().get("error") or {}
    except (ValueError, AttributeError):
        err = {}
    if not isinstance(err, dict):
        err = {}
    errors = err.get("errors")
    first = errors[0] if isinstance(errors, list) and errors else {}
    reason = first.get("reason", "") if isinstance(first, dict) else ""
    message = str(err.get("message") or f"status {r.status_code}")
    if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
        return "quota", message
    if reason == "keyInvalid" or "API key not valid" in message:
        return "key", message
    if reason in ("accessNotConfigured", "SERVICE_DISABLED") or "has not been used" in message:
        return "off", message
    return "", message


def _channel_id_from_page(url: str) -> str | None:
    proxy = settings.load().get("proxy")
    try:
        r = requests.get(url, headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"},
                         cookies={"CONSENT": "YES+1"}, timeout=20,
                         proxies={"http": proxy, "https": proxy} if proxy else None)
    except requests.RequestException:
        return None
    for pattern in (r'"externalId":"(UC[\w-]{22})"', r'<meta itemprop="identifier" content="(UC[\w-]{22})"',
                    r'"channelId":"(UC[\w-]{22})"', r"/channel/(UC[\w-]{22})"):
        m = re.search(pattern, r.text)
        if m:
            return m.group(1)
    return None


def resolve_channel(url: str, key: str) -> dict:
    link = classify(url)
    params = {"part": "snippet,statistics,contentDetails"}
    path_first = (link.url.split("youtube.com/")[-1].split("/")[0] or "").lower()
    if link.id and link.id.startswith("UC") and path_first == "channel":
        params["id"] = link.id
    elif link.handle and link.handle.startswith("@"):
        params["forHandle"] = link.handle
    elif path_first == "user" and link.id:
        params["forUsername"] = link.id
    else:
        channel_id = _channel_id_from_page(url)
        if not channel_id:
            raise ToolkitError("Couldn't work out which channel this is.",
                               "Use the channel's @handle link, e.g. https://www.youtube.com/@name")
        params["id"] = channel_id
    items = _get("channels", params, key).get("items") or []
    if not items:
        raise ToolkitError("YouTube couldn't find that channel.")
    return items[0]


def playlist_video_ids(playlist_id: str, limit: int, key: str, job=None) -> list[str]:
    ids, token = [], None
    while len(ids) < limit:
        params = {"part": "contentDetails", "playlistId": playlist_id, "maxResults": 50}
        if token:
            params["pageToken"] = token
        data = _get("playlistItems", params, key)
        ids += [it["contentDetails"]["videoId"] for it in data.get("items") or [] if it.get("contentDetails")]
        token = data.get("nextPageToken")
        if job is not None:
            job.check_cancel()
            job.update(0.1 + 0.4 * min(len(ids) / limit, 1), f"Listing videos… {min(len(ids), limit)}")
        if not token:
            break
    return ids[:limit]


def videos(ids: list[str], key: str, job=None) -> list[dict]:
    out = []
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        data = _get("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(batch)}, key)
        by_id = {v["id"]: v for v in data.get("items") or []}
        out += [by_id[v] for v in batch if v in by_id]
        if job is not None:
            job.check_cancel()
            job.update(0.5 + 0.45 * min((i + 50) / max(len(ids), 1), 1), f"Reading video stats… {len(out)}")
    return out


def _thumb(thumbnails: dict | None) -> str | None:
    for size in ("medium", "high", "standard", "default", "maxres"):
        if (thumbnails or {}).get(size, {}).get("url"):
            return thumbnails[size]["url"]
    return None


def video_item(v: dict, kind: str = "video") -> dict:
    sn, st, cd = v.get("snippet") or {}, v.get("statistics") or {}, v.get("contentDetails") or {}
    if sn.get("liveBroadcastContent") in ("live", "upcoming"):
        kind = "live"
    url = f"https://www.youtube.com/shorts/{v['id']}" if kind == "short" else f"https://www.youtube.com/watch?v={v['id']}"
    return {
        "id": v["id"],
        "url": url,
        "title": sn.get("title") or "",
        "timestamp": parse_time(sn.get("publishedAt")),
        "approx_date": False,
        "duration": parse_duration(cd.get("duration")),
        "views": _int(st.get("viewCount")),
        "likes": _int(st.get("likeCount")),
        "comments": _int(st.get("commentCount")),
        "type": kind,
        "thumbnail": _thumb(sn.get("thumbnails")),
        "tags": sn.get("tags") or [],
    }


def fetch_profile(url: str, tab: str, limit: int, key: str, job=None) -> tuple[dict, list[dict], list[str]]:
    notes: list[str] = []
    channel = resolve_channel(url, key)
    cid = channel["id"]
    sn, st = channel.get("snippet") or {}, channel.get("statistics") or {}
    prefix = TAB_PLAYLIST_PREFIX.get(tab, "UULF")
    kind = {"shorts": "short", "streams": "live"}.get(tab, "video")
    all_uploads = prefix == "UU"
    try:
        ids = playlist_video_ids(prefix + cid[2:], limit, key, job)
    except ApiNotFound:
        if all_uploads:
            raise
        notes.append("YouTube didn't separate this channel's Shorts and videos, so all uploads are listed.")
        ids = playlist_video_ids("UU" + cid[2:], limit, key, job)
        kind, all_uploads = "video", True
    items = [video_item(v, kind) for v in videos(ids, key, job)]
    if all_uploads:  # mixed list: label the very short ones as Shorts
        for it in items:
            if it["type"] == "video" and it["duration"] and it["duration"] <= 60:
                it["type"] = "short"
    profile = {
        "name": sn.get("title"),
        "handle": sn.get("customUrl"),
        "url": f"https://www.youtube.com/{sn['customUrl']}" if sn.get("customUrl") else f"https://www.youtube.com/channel/{cid}",
        "avatar": _thumb(sn.get("thumbnails")),
        "description": sn.get("description"),
        "followers": None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount")),
        "total_views": _int(st.get("viewCount")),
        "total_posts": _int(st.get("videoCount")),
        "created": parse_time(sn.get("publishedAt")),
        "country": sn.get("country"),
    }
    return profile, items, notes


def single_video(video_id: str, key: str) -> dict | None:
    items = _get("videos", {"part": "snippet,statistics,contentDetails", "id": video_id}, key).get("items") or []
    return items[0] if items else None


def channel_subscribers(channel_id: str, key: str) -> int | None:
    items = _get("channels", {"part": "statistics", "id": channel_id}, key).get("items") or []
    if not items or items[0].get("statistics", {}).get("hiddenSubscriberCount"):
        return None
    return _int(items[0]["statistics"].get("subscriberCount"))
