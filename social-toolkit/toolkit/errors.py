"""Errors shown to the user, with plain-language hints for the common failures."""

from __future__ import annotations

import re


class ToolkitError(Exception):
    """An error whose message is fit to show in the app as-is."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


COOKIE_HINT = (
    "Open Settings, choose the browser where you're logged in under "
    "\"Use my browser login\" (or upload a cookies.txt file), then try again."
)
# Chrome 127+ (July 2024) locks its logins with App-Bound Encryption on Windows; Edge and Brave followed.
# yt-dlp can't read them (yt-dlp issues 10927 and 7271), and closing the browser doesn't help.
WINDOWS_BROWSER_HINT = (
    "On Windows, Chrome, Edge and Brave lock away their logins so no other app can read them, even when "
    "they're closed (a security feature added in 2024). Use Firefox instead: install it, log in to Instagram, "
    "YouTube or the site you need there once, then pick Firefox under \"Use my browser login\" in Settings. "
    "You can keep using Chrome for everything else. Or upload a cookies.txt file."
)
COOKIE_READ_HINT = (
    "The app couldn't read your browser's login. In Settings, check that the browser picked under "
    "\"Use my browser login\" is installed and that you've logged in to the site with it (Firefox works best), "
    "or upload a cookies.txt file."
)
SAFARI_HINT = (
    "macOS is blocking the app from reading Safari's logins. Open System Settings > Privacy & Security > "
    "Full Disk Access, turn on Terminal (or the app you started Social Toolkit from), then close the Terminal "
    "window and start the app again. Full Disk Access is broad, so you can pick Firefox or Chrome in Settings "
    "instead."
)
MAC_FOLDER_HINT = (
    "macOS is blocking the app from saving in this folder. Open System Settings > Privacy & Security > "
    "Files and Folders > Terminal (or the app you started Social Toolkit from) and turn on the folder you "
    "picked (Downloads Folder, Desktop Folder or Documents Folder), or choose another download folder in "
    "Settings."
)
# Said by every note on a transcript whose copy couldn't be saved in the Transcripts folder (transcripts.py). The
# Claude app connection leaves those notes out: they are about the page (its .txt button), and Claude isn't told
# about that folder at all.
NOT_SAVED_MARK = "wasn't saved in your Transcripts folder"
BOT_CHECK_HINT = "YouTube wants a login check. " + COOKIE_HINT
CAPTCHA_HINT = (
    "YouTube wants a robot check from this network. Wait a while or try another network; setting your "
    "browser login in Settings can also help."
)
CAPTCHA_LOGIN_SET_HINT = (
    "YouTube wants a robot check from this network, even with your login. Wait an hour or so, or try "
    "another network."
)
JS_RUNTIME_HINT = (
    "The YouTube helper isn't installed, which makes YouTube ask for a login. Close the app and run the "
    "Start file again (it reinstalls the helper)."
)
SITE_CHANGED_HINT = (
    "This site changed something, and the app's video engine doesn't understand it yet. Fixes usually arrive "
    "within a day or two: close the black window and start the app again to get the latest one. If it still "
    "fails, try again tomorrow."
)
TIKTOK_BLOCKED_HINT = (
    "TikTok briefly blocked the page. Wait a minute and try again; the app updates its downloader daily, which "
    "usually fixes this."
)

# Checked in order, so the specific ones come before the general login, 403 and "not found" ones
# (a Facebook or Instagram text also says "logged-in"). A hint that names a site has a third part, the site's
# name in yt-dlp's "[site]" tag: other sites use the same words ("No video found", "age-restricted").
_HINTS: list[tuple] = [
    (r"operation not permitted.*(com\.apple\.safari|cookies\.binarycookies)|could not find safari cookies",
     SAFARI_HINT),
    (r"operation not permitted.*/(downloads|desktop|documents)\b", MAC_FOLDER_HINT),
    (r"unsupported platform", "Safari logins can only be used on a Mac. Pick Firefox in Settings."),
    (r"failed to decrypt with dpapi|issues/10927|could not copy chrome cookie|issues/7271", WINDOWS_BROWSER_HINT),
    (r"could not copy .* cookie|failed to decrypt|cookie database|could not find .* cookies|keyring|"
     r"failed to load cookies",
     COOKIE_READ_HINT),
    (r"isn.t available, try again later|rate-limited by youtube",
     "YouTube is limiting this computer for now (too many videos in a short time). Wait about an hour, "
     "then try again with fewer videos at once.", "youtube"),
    (r"captcha", CAPTCHA_HINT, "youtube"),
    (r"captcha", "The site wants a robot check from this network. Wait a while or try another network."),
    (r"confirm your age|age-restricted",
     "This video is age-restricted, so YouTube needs a login. " + COOKIE_HINT, "youtube"),
    (r"confirm your age|age-restricted",
     "This video is age-restricted, so the site needs you to be logged in. " + COOKIE_HINT),
    (r"confirm you.?re not a bot|sign in to confirm", BOT_CHECK_HINT, "youtube"),
    (r"status code 10231|not available from your location",
     "This video is blocked in your country. A VPN set to another country may work."),
    (r"your ip address is blocked",
     "TikTok is blocking your network for this post. Try again later or on another network.", "tiktok"),
    # TikTok answered with its "Please wait…" robot puzzle, or a profile page without its data (yt-dlp issue
    # 17500). "Unable to extract universal data" stays a "site changed" error (see _SITE_CHANGED).
    (r"unable to extract secondary user id|unexpected response from webpage request|"
     r"unable to (?:extract challenge data|solve js challenge)", TIKTOK_BLOCKED_HINT, "tiktok"),
    (r"unable to access the reddit api",
     "Reddit is refusing your connection even with your login. Turn off any VPN or work/school network, or log "
     "in to Reddit in Firefox and choose Firefox in Settings, then try again."),
    (r"no video found|cannot parse data",
     "Facebook didn't hand over the video. Check it plays in a private browser window; private or "
     "friends-only posts can't be read.", "facebook"),
    (r"there is no video in this post", "This Instagram post is a photo, so there's no video or sound.",
     "instagram"),
    (r"empty media response",
     "Instagram didn't send this post. If it plays in a private browser window, wait a while and try again; "
     "otherwise set your browser login in Settings.", "instagram"),
    (r"\[instagram:user\].*unable to extract data",
     "Whole Instagram profiles can't be read this way; use the Analytics tab."),
    (r"login required|rate-?limit reached|requested content is not available|checkpoint|log ?in to|logged.in|"
     r"not available.*login|use --cookies",
     "This site wants you to be logged in. " + COOKIE_HINT),
    (r"private video|this video is private|account is private|this account is private",
     "This content is private, so it can't be accessed."),
    (r"unsupported url",
     "This link isn't supported. Paste a direct link to a video, post or profile."),
    (r"http error 429|too many requests",
     "The site is limiting requests right now. Wait a few minutes and try again."),
    (r"http error 403|forbidden",
     "The site refused the request. Try again later, or set your browser login in Settings."),
    (r"video unavailable|video is unavailable|has been removed|no longer available|does not exist|"
     r"http error 404|not found",
     "The video or page is unavailable (deleted, private, region-locked or a wrong link)."),
    (r"ffmpeg|ffprobe",
     "The video converter (ffmpeg) failed. Close the app and run the Start file again."),
    (r"timed out|timeout",
     "The connection timed out. Check your internet connection and try again."),
    (r"getaddrinfo|name or service not known|nodename nor servname|failed to resolve|network is unreachable",
     "No internet connection: the site couldn't be reached."),
    (r"no video formats|requested format is not available",
     "No downloadable video was found at this link (it may be a photo post or a live stream)."),
]
# yt-dlp's wording when a site changed its pages and the engine needs an update. Only used when no hint above
# fits: a login or private-video error can carry the same "please report" text.
_SITE_CHANGED = re.compile(r"please report this issue|unable to extract|unable to parse|failed to parse json|"
                           r"cannot parse data", re.I)

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
# The site an error came from: yt-dlp starts its messages with "[youtube] …", "[facebook:reel] …" and so on.
_SITE_TAG = re.compile(r"(?:error:\s*)*\[([\w.:-]+)\]")

# Command-line advice yt-dlp adds to its messages, which means nothing to someone using the app.
_CLI_ADVICE = (
    (r"[;,.]?\s*please report this issue on\s.*?yt-dlp -U\.?", re.I | re.S),
    (r"\s*Otherwise, if the post is accessible in browser without being logged-in\.?$", 0),
    (r"\s*(?:If it is not, then u|U)se --(?:cookies|username)[\s\S]*?(?:manually pass cookies|account credentials)"
     r"\.?", 0),
    (r"\s*Also see\s+\S+\s+for tips on effectively exporting YouTube cookies\.?", 0),
    (r"\s*Check if this post is accessible in your browser without being logged-in\.", 0),
    (r"\s*If you are able to get the channel_id .*$", re.S),
    (r"\s*It is recommended to use `[^`]+`.*$", re.S),
)


def clean_message(text: str) -> str:
    text = _ANSI.sub("", str(text)).strip()
    text = re.sub(r"^(ERROR:\s*)+", "", text)
    text = re.sub(r"^\[[\w:.-]+\]\s*[\w.-]*:\s*", "", text)  # "[youtube] abc123: " prefix
    for pattern, flags in _CLI_ADVICE:
        text = re.sub(pattern, "", text, flags=flags)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip() or "Something went wrong."


def _js_runtime_missing() -> bool:
    try:
        from .ytdlp_utils import js_runtime_available  # here, not at the top: ytdlp_utils imports this module

        return not js_runtime_available()
    except Exception:  # noqa: BLE001 - a hint must never fail
        return False


def hint_for(text: str) -> str | None:
    lowered = text.lower()
    tag = _SITE_TAG.match(lowered.strip())
    for pattern, hint, *site in _HINTS:
        if site and tag and site[0] not in tag.group(1):
            continue  # another site's error: a text without the tag gets the hint
        if re.search(pattern, lowered):
            # Without its JavaScript helper yt-dlp falls back to a client YouTube bot-checks: a login won't fix it.
            if hint is BOT_CHECK_HINT and _js_runtime_missing():
                return JS_RUNTIME_HINT
            return hint
    return None


def friendly(exc: BaseException) -> tuple[str, str | None]:
    """Turn any exception into (message, hint) for the UI."""
    if isinstance(exc, ToolkitError):
        return str(exc), exc.hint
    raw = _ANSI.sub("", str(exc) or exc.__class__.__name__)
    # The hint comes from the raw text: cleaning removes the "use --cookies" advice some patterns rely on.
    hint = hint_for(raw)
    if hint is None and _SITE_CHANGED.search(raw):
        hint = SITE_CHANGED_HINT
    message = clean_message(raw)
    if len(message) > 600:
        message = message[:600] + "…"
    return message, hint
