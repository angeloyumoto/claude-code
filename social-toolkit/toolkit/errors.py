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

_HINTS: list[tuple[str, str]] = [
    (r"confirm you.?re not a bot|sign in to confirm",
     "YouTube wants a login check. " + COOKIE_HINT),
    (r"could not copy chrome cookie|failed to decrypt|cookie database|could not find .* cookies|keyring",
     "The app couldn't read your browser's login cookies. Close that browser completely and try again, "
     "use Firefox instead, or upload a cookies.txt file in Settings."),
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
    (r"video unavailable|has been removed|no longer available|does not exist|http error 404|not found",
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

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def clean_message(text: str) -> str:
    text = _ANSI.sub("", str(text)).strip()
    text = re.sub(r"^(ERROR:\s*)+", "", text)
    text = re.sub(r"^\[[\w:.-]+\]\s*[\w.-]*:\s*", "", text)  # "[youtube] abc123: " prefix
    text = text.replace("; please report this issue on  https://github.com/yt-dlp/yt-dlp/issues?q= , "
                        "filling out the appropriate issue template. Confirm you are on the latest version "
                        "using  yt-dlp -U", "")
    return text.strip() or "Something went wrong."


def hint_for(text: str) -> str | None:
    lowered = text.lower()
    for pattern, hint in _HINTS:
        if re.search(pattern, lowered):
            return hint
    return None


def friendly(exc: BaseException) -> tuple[str, str | None]:
    """Turn any exception into (message, hint) for the UI."""
    if isinstance(exc, ToolkitError):
        return str(exc), exc.hint
    message = clean_message(str(exc) or exc.__class__.__name__)
    if len(message) > 600:
        message = message[:600] + "…"
    return message, hint_for(message)
