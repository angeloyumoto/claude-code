"""Public numbers for one post, or for a whole channel / profile / subreddit with averages and outliers.

Only what each site shows publicly is available (views, likes, comments, shares, followers...).
Private numbers such as watch time, retention or revenue exist only in the owner's own dashboards.
"""

from __future__ import annotations

import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import instagram, reddit, settings, tiktok, youtube_api
from .errors import TIKTOK_BLOCKED_HINT, ToolkitError
from .jobs import JobCancelled
from .platforms import PLATFORM_NAMES, classify, resolve_redirects, youtube_channel_tab_url, ytdlp_url
from .ytdlp_utils import best_thumbnail, extract, first_media_entry, meta_from_info, platform_from_info

COLUMN_DEFS = {
    "views": ("Views", "int"),
    "likes": ("Likes", "int"),
    "comments": ("Comments", "int"),
    "shares": ("Shares", "int"),
    "saves": ("Saves", "int"),
    "score": ("Upvotes", "int"),
    "upvote_ratio": ("Upvoted", "pct"),
    "engagement": ("Engagement", "pct"),
    "outlier": ("vs. median", "x"),
    "duration": ("Length", "dur"),
}
YT_KEYS = ["views", "likes", "comments", "engagement", "outlier", "duration"]
TT_KEYS = ["views", "likes", "comments", "shares", "saves", "engagement", "outlier", "duration"]
IG_KEYS = ["views", "likes", "comments", "engagement", "outlier", "duration"]
RD_KEYS = ["score", "comments", "upvote_ratio", "outlier"]
PROFILE_KINDS = ("channel", "playlist", "subreddit", "reddit_user")


def _int(value, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(int(value), hi))
    except (TypeError, ValueError):
        return default


def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def run(job) -> dict:
    opts = job.options or {}
    link = classify(job.url)
    if link.kind == "short":
        job.update(0.02, "Opening the short link…")
        link = classify(resolve_redirects(job.url, settings.load().get("proxy") or ""))
    limit = _int(opts.get("limit"), 50, 1, 1000)

    if link.platform == "youtube" and link.kind in ("channel", "playlist"):
        return youtube_profile(job, link, opts, limit)
    if link.platform == "tiktok" and link.kind == "channel":
        return tiktok_profile(job, link, limit)
    if link.platform == "instagram" and link.kind == "channel":
        return instagram_profile(job, link, limit)
    if link.platform == "reddit":
        if link.kind == "post":
            return reddit_post(job, link)
        if link.kind == "subreddit":
            return reddit_listing(job, link, opts, limit, user=False)
        if link.kind == "reddit_user":
            return reddit_listing(job, link, opts, limit, user=True)
    if link.platform == "facebook" and link.kind == "channel":
        raise ToolkitError(
            "Facebook page analytics aren't available.",
            "Facebook hides page data from outside tools. Paste a link to a specific Facebook video or reel "
            "to see its numbers.")
    if link.platform == "x" and link.kind == "channel":
        raise ToolkitError("X profile analytics aren't available.", "Paste a link to a specific post instead.")
    return single_post(job, link)


# --------------------------------------------------------------------------- shared maths

def summarize(items: list[dict], metric: str, followers: int | None = None, engagement_by: str = "views") -> dict:
    for it in items:
        actions = [it.get(k) for k in ("likes", "comments", "shares", "saves") if _num(it.get(k))]
        base = it.get("views") if engagement_by == "views" else followers if engagement_by == "followers" else None
        it["engagement"] = (sum(actions) / base) if actions and _num(base) and base > 0 else None
    values = [it[metric] for it in items if _num(it.get(metric))]
    # Pinned posts (often old hits a creator keeps at the top) would skew the "normal post" baseline.
    baseline = [it[metric] for it in items if _num(it.get(metric)) and not it.get("pinned")] or values
    median = statistics.median(baseline) if baseline else None
    for it in items:
        it["outlier"] = round(it[metric] / median, 2) if median and _num(it.get(metric)) else None

    def avg(key):
        xs = [it[key] for it in items if _num(it.get(key))]
        return sum(xs) / len(xs) if xs else None

    stamps = sorted(it["timestamp"] for it in items if _num(it.get("timestamp")) and not it.get("pinned"))
    per_week = None
    if len(stamps) >= 2 and stamps[-1] > stamps[0]:
        per_week = (len(stamps) - 1) / ((stamps[-1] - stamps[0]) / 604800)
    return {
        "count": len(items),
        "metric": metric,
        "total": sum(values) if values else None,
        "average": avg(metric),
        "median": median,
        "max": max(values) if values else None,
        "avg_views": avg("views"),
        "avg_likes": avg("likes"),
        "avg_comments": avg("comments"),
        "avg_shares": avg("shares"),
        "avg_engagement": avg("engagement"),
        "avg_duration": avg("duration"),
        "uploads_per_week": per_week,
        "first": stamps[0] if stamps else None,
        "last": stamps[-1] if stamps else None,
        "outliers": sum(1 for it in items if (it.get("outlier") or 0) >= 2),
        "pinned": sum(1 for it in items if it.get("pinned")),
        "engagement_by": engagement_by,
    }


def columns(items: list[dict], keys: list[str]) -> list[dict]:
    return [{"key": k, "label": COLUMN_DEFS[k][0], "type": COLUMN_DEFS[k][1]}
            for k in keys if any(it.get(k) is not None for it in items)]


def profile_result(platform, profile, items, metric, notes, source, keys, engagement_by="views") -> dict:
    summary = summarize(items, metric, profile.get("followers"), engagement_by)
    return {
        "kind": "profile",
        "platform": platform,
        "platform_name": PLATFORM_NAMES.get(platform, "Web"),
        "profile": profile,
        "items": items,
        "summary": summary,
        "columns": columns(items, keys),
        "metric": metric,
        "source": source,
        "notes": notes,
    }


def _metric(label, value, kind="int", hint=None):
    return {"label": label, "value": value, "type": kind, "hint": hint} if value is not None else None


def post_metrics(meta: dict, followers_label: str = "Followers") -> list[dict]:
    views, likes, comments = meta.get("views"), meta.get("likes"), meta.get("comments")
    shares, saves, followers = meta.get("shares"), meta.get("saves"), meta.get("followers")
    actions = [x for x in (likes, comments, shares, saves) if _num(x)]
    age_days = (time.time() - meta["timestamp"]) / 86400 if meta.get("timestamp") else None
    rows = [
        _metric("Views", views),
        _metric("Likes", likes),
        _metric("Comments", comments),
        _metric("Shares", shares),
        _metric("Saves", saves),
        _metric("Engagement rate", sum(actions) / views if views and actions else None, "pct",
                "(likes + comments + shares + saves) ÷ views"),
        _metric("Views per day", views / max(age_days, 1) if views and age_days else None, "int",
                "Average since it was posted"),
        _metric(followers_label, followers),
        _metric("Views ÷ followers", views / followers if views and followers else None, "x",
                "Above 1× means it reached more people than the account has followers"),
        _metric("Age", round(age_days) if age_days is not None else None, "days"),
    ]
    return [r for r in rows if r]


# --------------------------------------------------------------------------- single post

def single_post(job, link) -> dict:
    job.update(0.15, "Reading the post…")
    key = settings.load().get("youtube_api_key")
    try:
        # extract_flat: if the link turns out to be a whole channel or playlist, list it instead of
        # opening every video in it (which can take hours).
        info = extract(ytdlp_url(link.url, settings.load().get("proxy") or ""),
                       {"skip_download": True, "ignore_no_formats_error": True, "extract_flat": "in_playlist",
                        "playlistend": 50})
    except ToolkitError:
        if link.platform == "youtube" and link.id and key:
            return _youtube_api_post(link, key)
        raise
    stubs = [e for e in (info.get("entries") or []) if e and e.get("_type") in ("url", "url_transparent")]
    if stubs:
        raise ToolkitError("This link is a list of videos, not a single post.",
                           "For a channel or profile, paste its main link (e.g. https://www.youtube.com/@name). "
                           "For one video, open it and copy its own link.")
    job.update(0.8, "Calculating…")
    entry = first_media_entry(info)
    meta = meta_from_info(entry)
    platform = platform_from_info(entry, link.platform)
    if platform == "youtube" and not meta.get("followers") and key and entry.get("channel_id"):
        try:
            meta["followers"] = youtube_api.channel_subscribers(entry["channel_id"], key)
        except ToolkitError:
            pass
    if platform in ("tiktok", "instagram"):
        _fill_social_numbers(job, platform, link, entry, meta)
    return {
        "kind": "post",
        "platform": platform,
        "platform_name": PLATFORM_NAMES.get(platform, "Web"),
        "url": meta.get("webpage_url") or link.url,
        "title": meta["title"],
        "author": meta.get("author"),
        "author_url": meta.get("author_url"),
        "thumbnail": meta.get("thumbnail"),
        "timestamp": meta.get("timestamp"),
        "duration": meta.get("duration"),
        "description": (entry.get("description") or "")[:3000],
        "tags": (entry.get("tags") or [])[:40],
        "metrics": post_metrics(meta, "Subscribers" if platform == "youtube" else "Followers"),
        "media": True,
    }


_USERNAME = re.compile(r"[\w.-]+")


def _fill_social_numbers(job, platform: str, link, entry: dict, meta: dict) -> None:
    """Followers (TikTok, Instagram) and Instagram reel views, which yt-dlp leaves blank (yt-dlp issue 18121).

    Each is a best effort: a post's own numbers are still shown if these lookups fail.
    """
    job.update(stage="Reading the account's follower count…")
    try:
        name = entry.get("uploader") or ""  # TikTok's @name
        if platform == "tiktok" and not meta.get("followers") and _USERNAME.fullmatch(name):
            meta["followers"] = tiktok.user_stats(name).get("followers")
    except Exception:  # noqa: BLE001
        pass
    try:
        name = entry.get("channel") or ""  # Instagram's username; uploader_id is the number when logged in
        if not name and not str(entry.get("uploader_id") or "").isdigit():
            name = entry.get("uploader_id") or ""
        if platform == "instagram" and not meta.get("followers") and _USERNAME.fullmatch(name):
            meta["followers"] = instagram.fetch_profile(name, 1)[0].get("followers")  # 1: no paging
    except Exception:  # noqa: BLE001
        pass
    try:
        code = link.id or entry.get("id") or ""
        if platform == "instagram" and meta.get("views") is None and code:
            job.update(stage="Reading the view count…")
            meta["views"] = instagram.media_views(code)
    except Exception:  # noqa: BLE001
        pass


def _youtube_api_post(link, key) -> dict:
    video = youtube_api.single_video(link.id, key)
    if not video:
        raise ToolkitError("YouTube couldn't find that video.")
    item = youtube_api.video_item(video)
    sn = video.get("snippet") or {}
    followers = None
    if sn.get("channelId"):
        try:
            followers = youtube_api.channel_subscribers(sn["channelId"], key)
        except ToolkitError:
            pass
    meta = {**item, "followers": followers}
    return {
        "kind": "post",
        "platform": "youtube",
        "platform_name": "YouTube",
        "url": item["url"],
        "title": item["title"],
        "author": sn.get("channelTitle"),
        "author_url": f"https://www.youtube.com/channel/{sn['channelId']}" if sn.get("channelId") else None,
        "thumbnail": item["thumbnail"],
        "timestamp": item["timestamp"],
        "duration": item["duration"],
        "description": (sn.get("description") or "")[:3000],
        "tags": item.get("tags", [])[:40],
        "metrics": post_metrics(meta, "Subscribers"),
        "media": True,
    }


# --------------------------------------------------------------------------- YouTube

def _yt_avatar(info: dict) -> str | None:
    for t in info.get("thumbnails") or []:
        if "avatar" in str(t.get("id") or "") and t.get("url"):
            return t["url"]
    return None


def youtube_profile(job, link, opts, limit) -> dict:
    chosen = opts.get("youtube_tab") if opts.get("youtube_tab") in ("videos", "shorts", "streams") else ""
    # "Auto": use the tab in the link (…/@name/shorts), else Videos.
    tab = chosen or link.extra.get("tab") or "videos"
    key = settings.load().get("youtube_api_key")
    notes: list[str] = []
    if key and link.kind == "channel":
        try:
            job.update(0.05, "Loading the channel with your YouTube API key…")
            profile, items, api_notes = youtube_api.fetch_profile(link.url, tab, limit, key, job)
            return profile_result("youtube", profile, items, "views", api_notes,
                                  "YouTube Data API (exact numbers)", YT_KEYS)
        except JobCancelled:
            raise
        except ToolkitError as exc:
            # What went wrong first (the key itself is often fine: no internet, today's quota used up...), then
            # how to fix it, which the error's hint says.
            notes.append(f"{str(exc).rstrip('.')}, so the normal scan was used." + (f" {exc.hint}" if exc.hint else ""))

    def load(tab):
        url = youtube_channel_tab_url(link.url, tab) if link.kind == "channel" else link.url
        return extract(url, {
            "extract_flat": "in_playlist",
            "playlistend": limit,
            "skip_download": True,
            "extractor_args": {"youtubetab": {"approximate_date": [""]}},
        })

    job.update(0.05, "Loading the channel's video list…")
    try:
        info = load(tab)
    except ToolkitError as exc:
        missing_tab = "does not have a" in str(exc) and "tab" in str(exc)
        if not (missing_tab and link.kind == "channel"):
            raise
        if chosen or link.extra.get("tab") or tab != "videos":
            names = {"videos": "Videos", "shorts": "Shorts", "streams": "Live"}
            raise ToolkitError(f"This channel has no {names[tab]} tab.",
                               "Choose another tab in the YouTube tab menu (Videos / Shorts / Live).") from exc
        # Auto with a plain channel link: Shorts-only channels have no Videos tab.
        notes.append("This channel has no long videos, so its Shorts are shown.")
        tab = "shorts"
        info = load(tab)
    entries = [e for e in (info.get("entries") or []) if e and e.get("id")][:limit]
    if not entries:
        raise ToolkitError("No videos were found on that page.",
                           "Try another tab (Videos / Shorts / Live) or check the link.")
    kind = {"shorts": "short", "streams": "live"}.get(tab, "video") if link.kind == "channel" else "video"
    items = []
    for e in entries:
        vid = e["id"]
        live = e.get("live_status") in ("is_live", "was_live", "is_upcoming")
        items.append({
            "id": vid,
            "url": f"https://www.youtube.com/shorts/{vid}" if kind == "short" else f"https://www.youtube.com/watch?v={vid}",
            "title": e.get("title") or "",
            "timestamp": e.get("timestamp"),
            "approx_date": bool(e.get("timestamp")),
            "duration": e.get("duration"),
            "views": e.get("view_count"),
            "likes": None,
            "comments": None,
            "type": "live" if live else kind,
            "thumbnail": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
        })
    profile = {
        "name": info.get("channel") or info.get("uploader") or info.get("title"),
        "handle": info.get("uploader_id") if str(info.get("uploader_id") or "").startswith("@") else None,
        "url": info.get("channel_url") or info.get("uploader_url") or link.url,
        "avatar": _yt_avatar(info),
        "followers": info.get("channel_follower_count"),
        "description": info.get("description"),
    }
    if link.kind == "playlist":
        profile["name"] = info.get("title") or profile["name"]
        profile["subtitle"] = "Playlist" + (f" by {info.get('uploader') or info.get('channel')}"
                                            if info.get("uploader") or info.get("channel") else "")
    if opts.get("deep"):
        failed = deep_scan(job, items, _int(opts.get("deep_limit"), 30, 1, 300))
        if failed:
            notes.append(f"{failed} video(s) couldn't be deep-scanned; their likes/comments are blank.")
    else:
        notes.append("Likes and comments need a Deep scan (tick the box) or a free YouTube API key in Settings.")
    if any(it.get("approx_date") for it in items):
        notes.append("Upload dates marked ≈ are approximate (YouTube only shows \"3 weeks ago\" in lists). "
                     + ("Deep-scan more videos, or add a YouTube API key, for exact dates on all of them."
                        if opts.get("deep") else "Deep scan or a YouTube API key gives exact dates."))
    source = "Quick scan" + (" + deep scan" if opts.get("deep") else "")
    return profile_result("youtube", profile, items, "views", notes, source, YT_KEYS)


def deep_scan(job, items: list[dict], limit: int) -> int:
    """Open each video page for exact likes, comments and dates. Returns how many failed."""
    targets = items[:limit]
    if not targets:
        return 0
    done = failed = 0
    job.update(0.3, f"Deep scan: 0 of {len(targets)} videos…")
    pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="deep")
    try:
        futures = {pool.submit(extract, it["url"], {"skip_download": True, "ignore_no_formats_error": True}): it
                   for it in targets}
        for future in as_completed(futures):
            job.check_cancel()
            it = futures[future]
            try:
                meta = meta_from_info(future.result())
                it["likes"] = meta.get("likes")
                it["comments"] = meta.get("comments")
                it["views"] = meta.get("views") or it.get("views")
                it["duration"] = meta.get("duration") or it.get("duration")
                if meta.get("timestamp"):
                    it["timestamp"], it["approx_date"] = meta["timestamp"], False
            except Exception:  # noqa: BLE001 - one failed video shouldn't stop the scan
                failed += 1
            done += 1
            job.update(0.3 + 0.65 * done / len(targets), f"Deep scan: {done} of {len(targets)} videos…")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return failed


# --------------------------------------------------------------------------- TikTok

# yt-dlp's own test for a TikTok secUid: anything else after "tiktokuser:" is taken for a username.
_SEC_UID = re.compile(r"MS4wLjABAAAA[\w-]{64}")


def _pause(job, seconds: float) -> None:
    """Wait, but stop at once if the user presses Cancel."""
    steps = max(1, int(seconds / 0.5))
    for _ in range(steps):
        job.check_cancel()
        time.sleep(seconds / steps)


def _tiktok_videos(job, source: str, limit: int) -> dict:
    """yt-dlp's list of a profile's videos, tried twice when TikTok briefly blocks it (yt-dlp issue 17500)."""
    opts = {"extract_flat": "in_playlist", "playlistend": limit, "skip_download": True}
    try:
        return extract(source, opts)
    except ToolkitError as exc:
        if exc.hint != TIKTOK_BLOCKED_HINT:
            raise
        job.update(stage="TikTok blocked the list for a moment, trying again…")
        _pause(job, 3)
        return extract(source, opts)


def tiktok_profile(job, link, limit) -> dict:
    handle = link.handle
    job.update(0.05, "Loading the TikTok profile…")
    stats = tiktok.user_stats(handle)
    job.check_cancel()
    status = stats.get("status")
    if status == 10221:
        raise ToolkitError("This TikTok account doesn't exist.", "Check the @name.")
    has_numbers = any(stats.get(k) is not None for k in ("followers", "total_likes", "total_posts"))
    notes: list[str] = []
    items: list[dict] = []
    if status == 10222 and not stats.get("total_posts"):
        notes.append("This account is private, so its videos can't be listed.")
    else:
        job.update(0.2, "Loading the video list…")
        # With the secUid from the page, yt-dlp lists the videos without opening the page again (where it fails).
        sec_uid = stats.get("sec_uid") or ""
        source = f"tiktokuser:{sec_uid}" if _SEC_UID.fullmatch(sec_uid) else f"https://www.tiktok.com/@{handle}"
        try:
            info = _tiktok_videos(job, source, limit)
            for e in [e for e in (info.get("entries") or []) if e and e.get("id")][:limit]:
                items.append({
                    "id": e["id"],
                    # Built here: from a secUid, yt-dlp puts the secUid where the @name goes.
                    "url": f"https://www.tiktok.com/@{handle}/video/{e['id']}",
                    "title": (e.get("description") or e.get("title") or "").split("\n")[0][:150],
                    "timestamp": e.get("timestamp"),
                    "duration": e.get("duration"),
                    "views": e.get("view_count"),
                    "likes": e.get("like_count"),
                    "comments": e.get("comment_count"),
                    "shares": e.get("repost_count"),
                    "saves": e.get("save_count"),
                    "type": "video",
                    "thumbnail": best_thumbnail(e),
                })
        except ToolkitError as exc:
            if status == 10231 and not has_numbers:
                raise ToolkitError("TikTok blocks this profile in your country.",
                                   "A VPN set to another country may work.") from exc
            if not has_numbers:
                raise
            notes.append(f"Couldn't load the video list ({exc}). Profile numbers are shown.")
    if status == 10231:
        notes.append("TikTok blocks this profile in your country.")
    if not has_numbers:
        notes.append("Couldn't read follower numbers from the profile page (TikTok may have blocked it).")
    profile = {
        "name": stats.get("name") or handle,
        "handle": "@" + (stats.get("handle") or handle),
        "url": f"https://www.tiktok.com/@{handle}",
        "avatar": stats.get("avatar"),
        "description": stats.get("description"),
        "followers": stats.get("followers"),
        "following": stats.get("following"),
        "total_likes": stats.get("total_likes"),
        "total_posts": stats.get("total_posts"),
        "verified": stats.get("verified"),
    }
    return profile_result("tiktok", profile, items, "views", notes, "TikTok", TT_KEYS)


# --------------------------------------------------------------------------- Instagram

def instagram_profile(job, link, limit) -> dict:
    job.update(0.1, "Loading the Instagram profile…")
    profile, items, notes = instagram.fetch_profile(link.handle, limit, job)
    with_views = sum(1 for it in items if it.get("views"))
    # Compare by views only when most posts (two thirds) have them; photos have no public view count.
    metric = "views" if items and with_views * 3 >= len(items) * 2 else "likes"
    if metric == "likes" and items:
        notes.append("Most of these posts have no public view count, so posts are compared by likes.")
    by = "followers" if profile.get("followers") else "views"
    result = profile_result("instagram", profile, items, metric, notes, "Instagram", IG_KEYS, engagement_by=by)
    return result


# --------------------------------------------------------------------------- Reddit

def _reddit_item(p: dict) -> dict:
    f = reddit.post_fields(p)
    return {
        "id": f["id"],
        "url": f["permalink"],
        "title": f["title"],
        "timestamp": f["created"],
        "score": f["score"],
        "comments": f["num_comments"],
        "upvote_ratio": f["upvote_ratio"],
        "duration": f["video_duration"],
        "type": "video" if f["is_video"] else "text" if f["is_self"] else "link",
        "thumbnail": f["thumbnail"],
        "author": f["author"],
        "subreddit": f["subreddit"],
        "pinned": f["stickied"],
    }


def best_hours(items: list[dict]) -> list[dict]:
    """Hours of the day (UTC) when posts in this list scored best on average."""
    buckets: dict[int, list[float]] = {}
    for it in items:
        if _num(it.get("timestamp")) and _num(it.get("score")):
            buckets.setdefault(time.gmtime(it["timestamp"]).tm_hour, []).append(it["score"])
    ranked = [{"hour": h, "average": sum(v) / len(v), "count": len(v)} for h, v in buckets.items() if len(v) >= 2]
    ranked.sort(key=lambda r: r["average"], reverse=True)
    return ranked[:3]


def reddit_post(job, link) -> dict:
    job.update(0.2, "Fetching the Reddit post…")
    p = reddit.fetch_thread(link.url, comment_limit=0, job=job)["post"]
    age_hours = (time.time() - p["created"]) / 3600 if p.get("created") else None
    metrics = [
        _metric("Upvotes", p.get("score")),
        _metric("Upvoted", p.get("upvote_ratio"), "pct", "Share of votes that were upvotes"),
        _metric("Comments", p.get("num_comments")),
        _metric("Comments per upvote", p["num_comments"] / p["score"] if p.get("score") and p.get("num_comments") is not None else None,
                "ratio", "High values mean a debated post"),
        _metric("Upvotes per hour", p["score"] / max(age_hours, 1) if age_hours and _num(p.get("score")) else None,
                "int", "Average since it was posted"),
        _metric("Subreddit members", p.get("subreddit_subscribers")),
        _metric("Crossposts", p.get("crossposts")),
        _metric("Awards", p.get("awards") or None),
        _metric("Age", round(age_hours / 24) if age_hours is not None else None, "days"),
    ]
    return {
        "kind": "post",
        "platform": "reddit",
        "platform_name": "Reddit",
        "url": p["permalink"],
        "title": p["title"],
        "author": f"u/{p['author']} in r/{p['subreddit']}",
        "author_url": f"https://www.reddit.com/r/{p['subreddit']}/",
        "thumbnail": p.get("thumbnail"),
        "timestamp": p.get("created"),
        "duration": p.get("video_duration"),
        "description": (p.get("body") or "")[:3000],
        "tags": [p["flair"]] if p.get("flair") else [],
        "metrics": [m for m in metrics if m],
        "media": bool(p.get("is_video")),
    }


def reddit_listing(job, link, opts, limit, user: bool) -> dict:
    name = link.handle
    # The menu's "Auto" sends nothing: then the sort in the link (/r/x/new/) or a sensible default is used.
    sort = opts.get("reddit_sort") or link.extra.get("sort") or ("new" if user else "top")
    if sort not in ("top", "new", "hot", "rising", "controversial"):
        sort = "top"
    period = opts.get("reddit_time") if opts.get("reddit_time") in ("day", "week", "month", "year", "all") else "month"
    params = {"t": period} if sort in ("top", "controversial") else {}
    job.update(0.05, "Loading Reddit…")
    notes: list[str] = []
    if user:
        about = reddit.user_about(name, job)
        params["sort"] = sort
        posts = reddit.listing(f"/user/{name}/submitted.json", limit, params, job)
        profile = {"name": about["name"], "url": about["url"], "avatar": about["icon"],
                   "followers": about["followers"], "karma": about["karma"], "description": about["description"]}
    else:
        about = reddit.subreddit_about(name, job)
        posts = reddit.listing(f"/r/{name}/{sort}.json", limit, params, job)
        profile = {"name": about["name"], "subtitle": about["title"], "url": about["url"], "avatar": about["icon"],
                   "followers": about["subscribers"], "online": about["active"],
                   "description": about["description"], "followers_label": "Members"}
    items = [_reddit_item(p) for p in posts]
    if reddit.login_note():
        notes.append(reddit.login_note())
    if not items:
        notes.append("No posts were found for this view. Try another sort or time range.")
    label = sort + (f", past {period}" if params.get("t") and period != "all" else ", all time" if params.get("t") else "")
    result = profile_result("reddit", profile, items, "score", notes, f"Reddit ({label})", RD_KEYS, engagement_by="none")
    result["summary"]["best_hours"] = best_hours(items)
    if sort != "new":
        # Top/hot lists are a fixed number of posts picked from a time window, so their spread says
        # nothing about how often people post there.
        result["summary"]["uploads_per_week"] = None
    return result
