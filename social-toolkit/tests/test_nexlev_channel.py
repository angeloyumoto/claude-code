"""NexLev numbers for a YouTube channel: the Analytics tab's "NexLev numbers" button (POST /api/nexlev/channel, and
nexlev.channel_numbers behind it), against the stand-in NexLev in fake_nexlev.py.

Never the real NexLev, and nothing leaves this computer: a guard lets each test connect only to this computer, and
there only to the ports the test chose (the stand-in, or an address where nothing listens), so not even through a
proxy that runs on this computer. Every key and sign-in is made up (the stand-in hands out its own)."""

from __future__ import annotations

import datetime as dt
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import anyio
import pytest
import requests
from fastapi.testclient import TestClient

from toolkit import analytics, applog, nexlev, nexlev_api, server
from toolkit.errors import ToolkitError

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

H = {"X-Toolkit": "1"}
APP = "http://127.0.0.1:8765"
CHANNEL = "UCdeepSea_Stories-123456"
OTHER = "UCanother_Channel-654321"
assert len(CHANNEL) == len(OTHER) == 24
CHANNEL_LINK = f"https://www.youtube.com/channel/{CHANNEL}"
HANDLE_LINK = "https://www.youtube.com/@deepseastories"
VIDEO = "8bMh8azh3CY"
LOOPBACK = ("127.0.0.1", "::1", "localhost")
# What the stand-in's usual answer (fake_nexlev.CHANNEL_DATA) reads as, in the order of the contract
FIELDS = {"monthly_revenue": 12450.5, "rpm": 4.37, "outlier_score": 2.4, "monetized": True, "avg_monthly_uploads": 8.5,
          "avg_video_length_seconds": 754, "country": "US", "categories": ["Education", "Science & Technology"],
          "channel_age_days": 1461}

# What the page shows ({"detail"}), word for word
NOT_A_CHANNEL = "NexLev numbers work only for a YouTube channel."
GONE = "Social Toolkit doesn't have this analysis any more. Analyze the channel again, then press NexLev numbers."
NOT_YET = "This analysis isn't finished yet. Wait for it, then press NexLev numbers."
NOT_THIS = ("NexLev numbers work only with a finished analysis of this YouTube channel. Analyze the channel again, then "
            "press NexLev numbers.")
NOT_CONNECTED = "NexLev isn't connected. Open Settings > NexLev and press Connect NexLev."
CONNECT_AGAIN = "NexLev didn't accept your sign-in. Open Settings > NexLev and press Connect NexLev again."
ALLOWANCE = ("You've used up your NexLev channel lookups for now. NexLev allows a set number of channel lookups each "
             "day and each week, shared with your Claude use of NexLev. Try again later, or check your plan on "
             "nexlev.io.")
NOT_IN_PLAN = "Your NexLev plan doesn't include this. Check your plan on nexlev.io."
NO_NUMBERS = "NexLev has no numbers for this channel. NexLev may not know this channel yet."
ITS_SIDE = "NexLev had a problem on its side."
RESTING = "NexLev took too long to answer just now. Try again in a minute."
TOO_LONG = "NexLev took too long to answer. Try again in a minute."
EMPTY = "NexLev sent an empty answer for this channel. Try again later."


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# =============================================================================== nothing leaves this computer

class Guard:
    def __init__(self):
        self.allowed: set[int] = set()  # the ports of this computer a test may connect to
        self.made: list[tuple[str, int]] = []  # the connections it made
        self.tried: list[tuple] = []  # what it tried to reach and wasn't let
        self.lock = threading.Lock()


@pytest.fixture(autouse=True)
def guard(monkeypatch):
    """A connection may go only to this computer, and there only to a port the test chose or listens on itself.
    Anything else (NexLev's real servers, any name to look up, or the internet through a proxy on this computer) is
    refused, and fails the test."""
    g = Guard()
    connect, connect_ex, listen = socket.socket.connect, socket.socket.connect_ex, socket.socket.listen
    getaddrinfo = socket.getaddrinfo

    def check(sock, address) -> None:
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            return
        host, port = address[0], address[1]
        with g.lock:
            if host in LOOPBACK and port in g.allowed:
                g.made.append((host, port))
                return
            g.tried.append((host, port))
        raise ConnectionRefusedError(f"The tests may not connect to {host}:{port}.")

    def guarded_connect(sock, address):
        check(sock, address)
        return connect(sock, address)

    def guarded_connect_ex(sock, address):
        check(sock, address)
        return connect_ex(sock, address)

    def guarded_listen(sock, *args):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            with g.lock:
                g.allowed.add(sock.getsockname()[1])
        return listen(sock, *args)

    def guarded_getaddrinfo(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name is not None and name not in LOOPBACK:
            with g.lock:
                g.tried.append((name,))
            raise socket.gaierror(socket.EAI_NONAME, f"The tests may not look up {name}.")
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket.socket, "listen", guarded_listen)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    yield g
    assert g.tried == [], f"a test tried to reach {g.tried}"


@pytest.fixture(autouse=True)
def local_only(guard, monkeypatch):
    """NexLev's address is one on this computer where nothing listens (until a test starts the stand-in). No rest or
    lookup is left over from another test, and no sign-in in progress is left for the next."""
    nowhere = free_port()
    guard.allowed.add(nowhere)
    monkeypatch.setattr(nexlev, "SERVER_URL", f"http://127.0.0.1:{nowhere}/api/claude-mcp")
    monkeypatch.setattr(nexlev, "_rest_until", 0.0)
    monkeypatch.setattr(nexlev, "_used_up", {})
    monkeypatch.setattr(nexlev_api, "_running", {})
    no_proxy = ",".join(part for part in (os.environ.get("NO_PROXY", ""), "127.0.0.1", "localhost") if part)
    monkeypatch.setenv("NO_PROXY", no_proxy)
    monkeypatch.setenv("no_proxy", no_proxy)
    yield
    with nexlev._flow_lock:
        pending = nexlev._pending
        nexlev._stop(pending, nexlev._STOPPED)
        nexlev._pending = None
        nexlev._last_error = None
    if pending is not None:
        pending.finished.wait(10)


# =============================================================================== the stand-in NexLev, the app

@pytest.fixture(scope="module")
def stand_in():
    """The stand-in NexLev on a free port of this computer, shared by the tests of this file."""
    pytest.importorskip("mcp")  # the app's optional "claude" part: without it NexLev can't be connected at all
    import fake_nexlev

    port = free_port()
    thread, uv = fake_nexlev.serve(port)
    assert uv.started, "the stand-in NexLev didn't start"
    yield fake_nexlev, port
    uv.should_exit = True
    thread.join(10)


@pytest.fixture
def fake(stand_in, guard, monkeypatch):
    module, port = stand_in
    module.FAKE.reset()
    guard.allowed.add(port)
    monkeypatch.setattr(nexlev, "SERVER_URL", f"http://127.0.0.1:{port}/api/claude-mcp")
    return module.FAKE


@pytest.fixture
def connected(fake):
    done = connect()
    assert done["ok"], done
    return fake


@pytest.fixture
def client():
    with TestClient(server.app, base_url=APP) as c:
        yield c


def connect(port: int = 8765) -> dict:
    """Connect NexLev the way the user does: NexLev's sign-in page (the stand-in's answers at once), then back."""
    url = nexlev.start_sign_in(f"http://127.0.0.1:{port}{nexlev.CALLBACK_PATH}")
    r = requests.get(url, allow_redirects=False, timeout=10)
    assert r.status_code == 302, (r.status_code, r.text)
    back = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    return nexlev.finish_sign_in(back.get("code"), back.get("state"), error=back.get("error"), iss=back.get("iss"))


def made_up_connection() -> None:
    """data/nexlev.json as after a sign-in, for tests that never reach NexLev."""
    nexlev._write({"connection": "made-up", "tokens": {"access_token": "made-up-access", "token_type": "Bearer"},
                   "account": {"email": "creator@example.com"}})


def youtube_result(profile_url: str = CHANNEL_LINK, videos: int = 12, **profile) -> dict:
    """A finished analysis of a YouTube channel, as analytics.youtube_profile makes it (yt-dlp gives the channel's
    address with its id)."""
    items = [{"id": f"vid{i:08d}", "url": f"https://www.youtube.com/watch?v=vid{i:08d}", "title": f"Ocean story {i}",
              "timestamp": 1_760_000_000 - i * 86_400, "approx_date": True, "duration": 600 + i,
              "views": 1000 * (i % 7 + 1), "likes": None, "comments": None, "type": "video",
              "thumbnail": f"https://i.ytimg.com/vi/vid{i:08d}/mqdefault.jpg"} for i in range(videos)]
    about = {"name": "Deep Sea Stories", "handle": "@deepseastories", "url": profile_url, "avatar": None,
             "followers": 482000, "description": "Stories from the deep sea.", **profile}
    return analytics.profile_result("youtube", about, items, "views", [], "Quick scan", analytics.YT_KEYS)


def wait_for(job_id: str, *statuses: str) -> None:
    deadline = time.monotonic() + 15
    while server.jobs.get(job_id).status not in (statuses or ("done", "error", "cancelled")):
        assert time.monotonic() < deadline, server.jobs.get(job_id).to_dict()
        time.sleep(0.02)


@pytest.fixture
def analyses(client, monkeypatch):
    """analysis(url, result): an analysis started the way the Analytics tab starts one (POST /api/jobs), which ends
    with this result ("running": still running; an exception: failed). Returns its job id once it has ended."""
    results: dict[str, object] = {}
    made: list[str] = []

    def run(job):
        result = results[job.options["stand_in"]]
        if result == "running":
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                job.check_cancel()
                time.sleep(0.02)
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setitem(server.RUNNERS, "analytics", run)

    def analysis(url: str = HANDLE_LINK, result: object = None) -> str:
        key = str(len(results))
        results[key] = youtube_result() if result is None else result
        r = client.post("/api/jobs", json={"type": "analytics", "urls": url, "options": {"stand_in": key}}, headers=H)
        assert r.status_code == 200, r.text
        job_id = r.json()["jobs"][0]["id"]
        made.append(job_id)
        wait_for(job_id, "running") if result == "running" else wait_for(job_id)
        return job_id

    yield analysis
    for job in server.jobs.get_many(made):  # nothing of these tests keeps a worker busy
        job.cancel()


def ask(client, job_id, channel_id=CHANNEL, headers=H):
    """The "NexLev numbers" button."""
    return client.post("/api/nexlev/channel", json={"channel_id": channel_id, "job_id": job_id}, headers=headers)


def result_of(client, job_id) -> dict:
    return client.get("/api/jobs", params={"ids": job_id}).json()["jobs"][0]["result"]


def lookups(fake) -> list:
    return [args for tool, args in fake.calls if tool == "get_channel_analytics"]


# =============================================================================== 200: the numbers, kept with the analysis

def test_nexlev_numbers_for_a_channel(connected, client, analyses):
    job_id = analyses()  # a channel analyzed from its @handle link: yt-dlp gives its address with the id
    before = result_of(client, job_id)
    r = ask(client, job_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert list(body) == ["fields", "text", "fetched"]
    assert body["fields"] == FIELDS and list(body["fields"]) == list(FIELDS)
    assert body["text"] == "Channel analytics for Deep Sea Stories."
    fetched = dt.datetime.strptime(body["fetched"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    assert abs((dt.datetime.now(dt.timezone.utc) - fetched).total_seconds()) < 60
    assert connected.calls == [("get_channel_analytics", {"channelId": CHANNEL})]  # one lookup, only the id sent
    # Kept with the analysis (a reload shows it), and nothing else of the analysis changed
    after = result_of(client, job_id)
    assert after["nexlev"] == body and {k: v for k, v in after.items() if k != "nexlev"} == before
    assert nexlev.status_brief() == {"connected": True, "account": "creator@example.com", "needs_sign_in": False}


@pytest.mark.parametrize("url, result", [
    (CHANNEL_LINK, youtube_result()),  # the channel's own address
    (HANDLE_LINK, youtube_result(profile_url=HANDLE_LINK, channel_id=CHANNEL)),  # the id beside the address
    (HANDLE_LINK, youtube_result(profile_url=HANDLE_LINK, id=CHANNEL)),
    (f"{CHANNEL_LINK}/shorts", youtube_result(profile_url=HANDLE_LINK)),  # the id only in the link analyzed
], ids=["channel link", "channel_id", "id", "link analyzed"])
def test_the_channel_is_found_wherever_the_analysis_names_it(connected, client, analyses, url, result):
    r = ask(client, analyses(url, result))
    assert r.status_code == 200 and r.json()["fields"] == FIELDS


def _youtube_api(endpoint, params, key):
    """YouTube's API (made up) for a channel with an @handle, as nearly every channel has: its address there is the
    @handle one."""
    assert key == "made-up-youtube-key"
    if endpoint == "channels":
        assert params.get("forHandle") == "@deepseastories"
        return {"items": [{"id": CHANNEL, "snippet": {"title": "Deep Sea Stories", "customUrl": "@deepseastories",
                                                       "publishedAt": "2020-01-01T00:00:00Z"},
                           "statistics": {"subscriberCount": "482000", "viewCount": "61250000", "videoCount": "412"}}]}
    if endpoint == "playlistItems":
        return {"items": [{"contentDetails": {"videoId": f"vid{i:08d}"}} for i in range(3)]}
    assert endpoint == "videos"
    return {"items": [{"id": v, "snippet": {"title": v, "publishedAt": "2026-11-01T00:00:00Z"},
                       "statistics": {"viewCount": "1000"}, "contentDetails": {"duration": "PT10M"}}
                      for v in params["id"].split(",")]}


def test_a_channel_analyzed_with_a_youtube_api_key(connected, client, analyses, monkeypatch):
    """With a YouTube API key in Settings, an @handle link is read through YouTube's API, whose address for the
    channel is the @handle one: the analysis keeps the channel's id beside it, so the button is there and works."""
    from conftest import FakeJob
    from toolkit import platforms, settings, youtube_api

    with monkeypatch.context() as m:
        m.setattr(youtube_api, "_get", _youtube_api)
        m.setattr(settings, "load", lambda: {**settings.DEFAULTS, "youtube_api_key": "made-up-youtube-key"})
        result = analytics.youtube_profile(FakeJob(HANDLE_LINK), platforms.classify(HANDLE_LINK), {}, 3)
    assert result["source"] == "YouTube Data API (exact numbers)"
    assert result["profile"]["url"] == HANDLE_LINK and result["profile"]["channel_id"] == CHANNEL
    r = ask(client, analyses(HANDLE_LINK, result))
    assert r.status_code == 200, r.text
    assert r.json()["fields"] == FIELDS and lookups(connected) == [{"channelId": CHANNEL}]


def test_numbers_kept_with_the_analysis_are_given_again_without_a_lookup(connected, client, analyses):
    """The page shows the button only until the numbers are there. A page reloaded while NexLev was asked, or the
    app open in a second window, may still show it: pressing it then gives the numbers the analysis keeps, rather
    than spend another lookup (2 a day on NexLev's Free plan)."""
    job_id = analyses()
    first = ask(client, job_id).json()
    connected.channel = {"channelId": CHANNEL, "metrics": {"rpm": 5.1}}  # NexLev's numbers changed meanwhile
    connected.refuse("get_channel_analytics", "rate limit")  # and the lookups are used up: NexLev isn't asked
    time.sleep(1.1)  # fetched counts seconds
    again = ask(client, job_id)
    assert (again.status_code, again.json()) == (200, first)
    assert lookups(connected) == [{"channelId": CHANNEL}] and result_of(client, job_id)["nexlev"] == first


def test_a_press_as_the_lookup_ends_spends_no_second_lookup(connected, client, analyses, monkeypatch):
    """The numbers are kept with the analysis before the lookup counts as finished, so a press that comes in right
    then (the page was reloaded meanwhile) finds them: NexLev isn't asked a second time."""
    job_id = analyses()
    in_threadpool = nexlev_api.run_in_threadpool
    second: dict = {}

    async def then_press_again(func, *args, **kwargs):
        found = await in_threadpool(func, *args, **kwargs)
        if "r" not in second:  # the first press: its lookup has ended, and the second press comes in now
            second["r"] = None
            second["r"] = await anyio.to_thread.run_sync(lambda: ask(client, job_id))
        return found

    monkeypatch.setattr(nexlev_api, "run_in_threadpool", then_press_again)
    first = ask(client, job_id)
    assert first.status_code == second["r"].status_code == 200, (first.text, second["r"].text)
    assert second["r"].json() == first.json() and len(lookups(connected)) == 1


# =============================================================================== 400: NexLev isn't asked

@pytest.mark.parametrize("channel_id", [
    None, "", 42, ["UCdeepSea_Stories-123456"], "UC123", "UC" + "a" * 21, "UC" + "a" * 23, "UC" + "a" * 21 + "!",
    "uc" + "a" * 22, "HC" + "a" * 22, " " + CHANNEL, CHANNEL + "\n", "@deepseastories", CHANNEL_LINK,
])
def test_only_a_youtube_channel_id(connected, client, analyses, channel_id):
    job_id = analyses()
    r = ask(client, job_id, channel_id)
    assert (r.status_code, r.json()) == (400, {"detail": NOT_A_CHANNEL})
    assert connected.calls == [] and "nexlev" not in result_of(client, job_id)


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'"UCdeepSea_Stories-123456"', b"{}", b"null"])
def test_a_request_that_isnt_one(connected, client, body):
    r = client.post("/api/nexlev/channel", content=body, headers={**H, "Content-Type": "application/json"})
    assert (r.status_code, r.json()) == (400, {"detail": NOT_A_CHANNEL})
    assert connected.calls == []


@pytest.mark.parametrize("case", ["unknown job", "no job", "running", "failed", "cancelled", "another channel",
                                  "tiktok", "one video", "playlist", "transcript"])
def test_only_a_finished_analysis_of_this_channel(connected, client, analyses, case):
    other = f"https://www.youtube.com/channel/{OTHER}"
    job_id = {
        "unknown job": lambda: "0123456789ab",
        "no job": lambda: None,
        "running": lambda: analyses(result="running"),
        "failed": lambda: analyses(result=ToolkitError("That channel couldn't be read.")),
        "cancelled": lambda: analyses(result="running"),
        "another channel": lambda: analyses(other, youtube_result(profile_url=other)),
        "tiktok": lambda: analyses("https://www.tiktok.com/@deepseastories",
                                   {**youtube_result(), "platform": "tiktok", "platform_name": "TikTok"}),
        "one video": lambda: analyses(f"https://www.youtube.com/watch?v={VIDEO}", {**youtube_result(), "kind": "post"}),
        "playlist": lambda: analyses("https://www.youtube.com/playlist?list=PLmadeUpList0123456789",
                                     youtube_result(subtitle="Playlist by Deep Sea Stories")),
        "transcript": lambda: server.jobs.submit("transcript", CHANNEL_LINK, {}, lambda job: youtube_result()).id,
    }[case]()
    if case == "cancelled":
        assert client.post(f"/api/jobs/{job_id}/cancel", headers=H).status_code == 200
        wait_for(job_id, "cancelled")
    if case == "transcript":
        wait_for(job_id)
    expected = {"unknown job": GONE, "no job": GONE, "running": NOT_YET}.get(case, NOT_THIS)
    r = ask(client, job_id)
    assert (r.status_code, r.json()) == (400, {"detail": expected})
    assert connected.calls == []
    job = server.jobs.get(job_id) if job_id else None
    assert job is None or not isinstance(job.result, dict) or "nexlev" not in job.result


def test_an_analysis_the_app_let_go_of(connected, client, analyses, monkeypatch):
    """The app keeps the newest 300 jobs while it runs, and none once it's closed: either way the message says only
    that the analysis isn't there any more, never that the app was closed."""
    from toolkit import jobs

    monkeypatch.setattr(jobs, "MAX_KEPT_JOBS", 1)  # stands for 300 later jobs (a long batch of transcripts)
    first = analyses()
    analyses()  # one more job: the app lets the oldest finished one go
    assert server.jobs.get(first) is None
    r = ask(client, first)
    assert (r.status_code, r.json()) == (400, {"detail": GONE})
    assert "closed" not in GONE and connected.calls == []


def test_other_websites_cant_press_it(connected, client, analyses):
    r = ask(client, analyses(), headers={})
    assert (r.status_code, r.json()) == (403, {"detail": "Forbidden"})
    assert connected.calls == []


# =============================================================================== 409, 429, 403, 502, 503

def test_not_connected(fake, client, analyses):
    r = ask(client, analyses())
    assert (r.status_code, r.json()) == (409, {"detail": NOT_CONNECTED})
    assert fake.calls == []


def test_a_sign_in_nexlev_turned_down(connected, client, analyses):
    job_id = analyses()
    connected.refuse_access = True  # the password was changed on NexLev, say
    r = ask(client, job_id)
    assert (r.status_code, r.json()) == (409, {"detail": CONNECT_AGAIN})
    assert connected.calls == [] and "nexlev" not in result_of(client, job_id)
    assert nexlev.status_brief()["needs_sign_in"] is True  # the page then says to connect again


@pytest.mark.parametrize("why, status, detail", [
    ("rate limit", 429, ALLOWANCE),
    ("plan", 403, NOT_IN_PLAN),
    ("unknown channel", 502, NO_NUMBERS),
    ("Error 500 at https://internal.nexlev.example/db?user=42: connection reset by peer", 502, ITS_SIDE),
], ids=["allowance used up", "not in the plan", "unknown channel", "trouble on its side"])
def test_nexlevs_refusals(connected, client, analyses, why, status, detail):
    job_id = analyses()
    connected.refuse("get_channel_analytics", why)
    r = ask(client, job_id)
    assert (r.status_code, r.json()) == (status, {"detail": detail})
    assert len(lookups(connected)) == 1 and "nexlev" not in result_of(client, job_id)
    assert nexlev.status_brief()["connected"] and not nexlev.status_brief()["needs_sign_in"]  # the sign-in was fine


def test_nexlevs_own_words_go_to_the_log_only(connected, client, analyses):
    connected.refuse("get_channel_analytics", "Error 500 at https://internal.nexlev.example/db?user=42")
    r = ask(client, analyses())
    assert r.json() == {"detail": ITS_SIDE}
    assert "internal.nexlev.example" in applog.log_path().read_text(encoding="utf-8")  # for support


def test_503_when_nexlevs_part_isnt_installed(client, analyses, monkeypatch):
    made_up_connection()

    def missing():
        raise ImportError("No module named 'mcp'")

    monkeypatch.setattr(nexlev, "_SDK", None)
    monkeypatch.setattr(nexlev, "_load_sdk", missing)
    monkeypatch.setattr(nexlev, "_mcp_found", lambda: False)  # round 5: not there at all (find_spec("mcp") is None)
    r = ask(client, analyses())
    assert (r.status_code, r.json()) == (503, {"detail": f"{nexlev.NOT_INSTALLED} {nexlev.not_installed_hint()}"})
    card = client.post("/api/nexlev/connect", headers=H)  # the NexLev card's Connect NexLev says the same
    assert card.json()["detail"] == r.json()["detail"]
    assert not nexlev.check_part_file().exists()  # nothing for the Start file to check: it installs the part


def test_503_when_nexlevs_part_is_installed_but_didnt_start(client, analyses, monkeypatch):
    """Round 5: on Windows, the first start after the part was installed can't load pywin32 yet (see run.py's
    read_new_pth_files). The page says so, with the reason, and the Start file checks the part at the next start."""
    made_up_connection()

    def broken():
        raise ModuleNotFoundError("No module named 'pywintypes'")

    monkeypatch.setattr(nexlev, "_SDK", None)
    monkeypatch.setattr(nexlev, "_load_sdk", broken)
    monkeypatch.setattr(nexlev, "_mcp_found", lambda: True)
    r = ask(client, analyses())
    reason = "ModuleNotFoundError: No module named 'pywintypes'"
    assert (r.status_code, r.json()) == (
        503, {"detail": f"{nexlev.NOT_STARTED} ({reason}). {nexlev.not_started_hint()}"})
    card = client.post("/api/nexlev/connect", headers=H)  # the NexLev card's Connect NexLev says the same
    assert card.json()["detail"] == r.json()["detail"]
    assert json.loads(nexlev.check_part_file().read_text(encoding="utf-8"))["reason"] == reason


def test_an_empty_answer(connected, client, analyses):
    connected.channel, connected.channel_text = {}, ""
    job_id = analyses()
    r = ask(client, job_id)
    assert (r.status_code, r.json()) == (502, {"detail": EMPTY})
    assert "nexlev" not in result_of(client, job_id)


# =============================================================================== reading NexLev's answer

@pytest.mark.parametrize("form, text", [
    ("widget", None),  # NexLev's data as structured content, a sentence as text
    ("json", None),  # the data as JSON text only
    ("wrapped", None),  # {"result": "<the data as JSON text>"}, and the JSON as text
    ("wrapped", "Here are the numbers you asked for."),  # the same, with words as the text
    ("json", "Here you go:\n```json\n{data}\n```\nAsk me for more."),  # the JSON among words
], ids=["structured", "JSON text", "result wrapper", "result wrapper with words", "JSON among words"])
def test_each_shape_of_answer_is_read(connected, client, analyses, stand_in, form, text):
    data = json.dumps({**stand_in[0].CHANNEL_DATA, "channelId": CHANNEL})
    connected.channel_form = form
    if text is not None:
        connected.channel_text = text.replace("{data}", data)
    body = ask(client, analyses()).json()
    assert body["fields"] == FIELDS
    expected = {"widget": "Channel analytics for Deep Sea Stories."}.get(form, data)
    assert body["text"] == (connected.channel_text if text is not None else expected)


def test_numbers_given_as_text(connected, client, analyses):
    connected.channel = {"channelId": CHANNEL, "monthlyRevenue": "$12,450.50", "rpm": "US$4.37", "outlierScore": "2.4x",
                         "isMonetized": "Yes", "avgMonthlyUploads": "8.5 videos", "avgVideoLength": "12:34",
                         "country": "United States", "categories": "Education, Science & Technology",
                         "daysSinceStart": "1,461"}
    assert ask(client, analyses()).json()["fields"] == {**FIELDS, "country": "United States"}


def test_what_cant_be_read_is_left_out(connected, client, analyses):
    connected.channel = {"channelId": CHANNEL, "title": "Deep Sea Stories", "monthlyRevenue": "a lot", "rpm": "N/A",
                         "outlierScore": None, "isMonetized": "maybe", "avgMonthlyUploads": True,
                         "avgVideoLength": "long", "country": "unknown", "categories": [], "daysSinceStart": -3,
                         "stats": {"rpm": "$3.10"}}
    body = ask(client, analyses()).json()
    assert body["fields"] == {"rpm": 3.1}  # "N/A" isn't a number: the other RPM is
    assert body["text"] == "Channel analytics for Deep Sea Stories."


def test_this_channel_in_a_list_of_channels(connected, client, analyses, stand_in):
    connected.channel_form = "json"
    connected.channel = [{"channelId": OTHER, "rpm": 1.11, "monthlyRevenue": 99},
                         {**stand_in[0].CHANNEL_DATA, "channelId": CHANNEL}]
    assert ask(client, analyses()).json()["fields"] == FIELDS


def test_an_answer_in_words_only_comes_back_as_its_words(connected, client, analyses, stand_in):
    """Nothing to read numbers from: the page shows NexLev's own text in a plain box, so it comes as NexLev wrote it
    (the page shows it as text: nothing is escaped here)."""
    connected.channel_form = "text"
    body = ask(client, analyses()).json()
    assert body["fields"] == {} and body["text"] == stand_in[0].CHANNEL_PROSE
    assert all(sign in body["text"] for sign in ("&", "<", ">", '"')) and "&amp;" not in body["text"]
    log = applog.log_path().read_text(encoding="utf-8")
    assert "NexLev's channel numbers couldn't be read. Its answer: text only" in log  # its shape, for support
    assert "faceless education channel" not in log  # not its words


@pytest.mark.parametrize("form", ["text", "widget"])
def test_nexlevs_text_is_cut_to_4000_characters(connected, client, analyses, form):
    connected.channel_form = form
    connected.channel_text = "<b>NexLev & you</b> " + "x" * 5000 + " the end"
    job_id = analyses()
    body = ask(client, job_id).json()
    assert body["text"] == connected.channel_text[:4000] and len(body["text"]) == nexlev.CHANNEL_TEXT_CHARS == 4000
    assert body["fields"] == ({} if form == "text" else FIELDS)
    assert result_of(client, job_id)["nexlev"] == body


def test_a_structured_answer_without_text_keeps_its_data_as_text(connected, client, analyses):
    connected.channel = {"channelId": CHANNEL, "subscriberCount": 482000, "growthRate": "fast"}
    connected.channel_text = ""
    body = ask(client, analyses()).json()
    assert body["fields"] == {} and json.loads(body["text"]) == connected.channel


@pytest.mark.parametrize("data, fields", [
    ({"monthly_revenue": "$1.2K/mo", "RPM": {"value": "4.5"}}, {"monthly_revenue": 1200, "rpm": 4.5}),
    ({"Monthly revenue": "1,234 USD", "Outlier score": "-0.4"}, {"monthly_revenue": 1234, "outlier_score": -0.4}),
    ({"monetization": {"status": "Not monetized"}}, {"monetized": False}),
    ({"isMonetized": "pending review"}, {}),
    ({"uploadsPerWeek": 2}, {"avg_monthly_uploads": 8.7}),
    ({"avgVideoLengthMinutes": "12.5"}, {"avg_video_length_seconds": 750}),
    ({"avgVideoLength": "PT1H2M3S"}, {"avg_video_length_seconds": 3723}),
    ({"categories": [{"name": "Gaming"}, {"name": "gaming"}, 27, ""]}, {"categories": ["Gaming"]}),
    ({"country": ["GB"]}, {"country": "GB"}),
    ({"channelAge": "3 years"}, {"channel_age_days": 1096}),
    ({"recentVideos": [{"publishedAt": "2026-11-30T15:00:00Z", "rpm": 9}], "latestVideo": {"duration": 61}}, {}),
    ({"data": {"result": {"channel": {"rpm": 2}}}}, {"rpm": 2}),
    ({"rpm": float("nan"), "monthlyRevenue": 10 ** 400, "outlierScore": True}, {}),
], ids=lambda value: json.dumps(value)[:40] if isinstance(value, dict) else None)
def test_reading_the_numbers(data, fields):
    """channel_fields on its own: the names NexLev may use, and the numbers it may write as text. A video's numbers
    aren't the channel's."""
    assert nexlev.channel_fields(data, CHANNEL) == fields


def test_a_wrong_id_is_never_sent(connected):
    with pytest.raises(nexlev.NexLevError, match="only for a YouTube channel"):
        nexlev.channel_numbers("@deepseastories")
    assert connected.calls == []


# =============================================================================== each tool rests on its own

def test_used_up_captions_dont_stop_channel_numbers(connected, client, analyses):
    """NexLev counts each tool's lookups on their own (on the Free plan, 5 caption lookups a day but 2 channel
    lookups): captions that are used up don't stop the numbers, and the captions keep resting."""
    job_id = analyses()
    connected.refuse("get_video_transcript", "rate limit")
    with pytest.raises(nexlev.AllowanceUsed):
        nexlev.transcript(VIDEO)
    r = ask(client, job_id)
    assert r.status_code == 200 and r.json()["fields"] == FIELDS
    with pytest.raises(nexlev.AllowanceUsed):
        nexlev.transcript(VIDEO)  # still resting: NexLev isn't asked
    assert [tool for tool, _ in connected.calls] == ["get_video_transcript", "get_channel_analytics"]


def test_used_up_channel_lookups_dont_stop_captions(connected, client, analyses, monkeypatch):
    job_id = analyses()
    connected.refuse("get_channel_analytics", "rate limit")
    for _ in range(2):
        r = ask(client, job_id)
        assert (r.status_code, r.json()) == (429, {"detail": ALLOWANCE})
    assert len(lookups(connected)) == 1  # the second press heard the same without asking NexLev
    assert nexlev.transcript(VIDEO)["segments"]  # the captions' own allowance is still there
    connected.tool_errors.clear()
    monkeypatch.setitem(nexlev._used_up, "get_channel_analytics", time.time() - 1)  # ten minutes later
    assert ask(client, job_id).status_code == 200 and len(lookups(connected)) == 2

    again = analyses(CHANNEL_LINK)  # the channel analyzed again, later
    connected.refuse("get_channel_analytics", "rate limit")
    assert (ask(client, again).status_code, len(lookups(connected))) == (429, 3)
    assert "nexlev" not in result_of(client, again)
    assert result_of(client, job_id)["nexlev"]["fields"] == FIELDS  # the first analysis keeps what NexLev said
    connected.tool_errors.clear()
    assert connect()["ok"]  # connecting again (another account, a new plan): NexLev is asked again at once
    assert ask(client, again).status_code == 200 and len(lookups(connected)) == 4


@pytest.mark.parametrize("first", ["channel numbers", "captions"])
def test_a_nexlev_that_stopped_answering_rests_every_tool(connected, client, analyses, monkeypatch, first):
    """NexLev doesn't answer at all: then it answers no tool, so for a minute none is asked."""
    monkeypatch.setattr(nexlev, "HTTP_SECONDS", 1)
    monkeypatch.setattr(nexlev, "NO_ANSWER_REST_SECONDS", 60)
    job_id = analyses()
    connected.tool_delay = 3
    if first == "channel numbers":
        r = ask(client, job_id)
        assert (r.status_code, r.json()) == (502, {"detail": TOO_LONG})  # as the rest after it says
        with pytest.raises(nexlev.NexLevError) as caught:
            nexlev.transcript(VIDEO)
        assert f"{caught.value.message} {caught.value.hint}" == RESTING
    else:
        with pytest.raises(nexlev.NexLevError) as caught:
            nexlev.transcript(VIDEO)
        assert f"{caught.value.message} {caught.value.hint}" == TOO_LONG
    r = ask(client, job_id)
    assert (r.status_code, r.json()) == (502, {"detail": RESTING})
    assert len(connected.calls) == 1  # only the first lookup was sent
    connected.tool_delay = 0
    monkeypatch.setattr(nexlev, "_rest_until", time.time() - 1)  # a minute later
    assert ask(client, job_id).status_code == 200
    assert nexlev.transcript(VIDEO)["segments"]


def test_two_presses_at_once_spend_one_lookup(connected, client, analyses):
    """The page sends one request at a time, but it may be open twice, or reloaded while NexLev is asked: a lookup
    for the channel that's on its way is waited for, not made again (2 a day on NexLev's Free plan)."""
    first, second = analyses(), analyses(CHANNEL_LINK)
    connected.tool_delay = 1.5
    answers: dict = {}

    def press(job_id):
        answers[job_id] = ask(client, job_id)

    threads = [threading.Thread(target=press, args=(job_id,)) for job_id in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert [answers[j].status_code for j in (first, second)] == [200, 200]
    assert answers[first].json() == answers[second].json() and answers[first].json()["fields"] == FIELDS
    assert len(lookups(connected)) == 1
    assert result_of(client, first)["nexlev"] == result_of(client, second)["nexlev"] == answers[first].json()


# =============================================================================== nothing reaches the network

def test_only_this_computer_is_reached(connected, client, analyses, guard, stand_in):
    assert ask(client, analyses()).status_code == 200
    assert guard.made and set(guard.made) == {("127.0.0.1", stand_in[1])}  # the stand-in, and nothing else
    # The guard itself: a proxy on this computer, NexLev's real address
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", free_port()), timeout=2)
    with pytest.raises(OSError):
        socket.getaddrinfo("prod.dashboard.nexlev.io", 443)
    assert len(guard.tried) == 2
    guard.tried.clear()


# =============================================================================== Claude (decision 8)

def test_claude_reads_an_analysis_the_same_with_nexlev_numbers(connected, client, analyses, monkeypatch):
    """Claude gets no NexLev numbers through Social Toolkit (it can ask NexLev itself): check_jobs and get_result
    leave result["nexlev"] out, so their answers stay as they were, within the bridge's limit."""
    toolkit_mcp = pytest.importorskip("toolkit_mcp")

    def through_the_app(method, path, body=None, timeout=15, text=False):
        assert toolkit_mcp._allowed(method, path), path
        r = client.get(path) if method == "GET" else client.request(method, path, json=body, headers=H)
        assert r.status_code == 200, r.text
        return r.text if text else r.json()

    monkeypatch.setattr(toolkit_mcp, "call_app", through_the_app)
    ids = [analyses(result=youtube_result(videos=300)) for _ in range(4)]  # big channels, scanned in full

    def answers() -> list:
        return [anyio.run(toolkit_mcp.check_jobs, ids[:1], None, 0), anyio.run(toolkit_mcp.check_jobs, ids, None, 0),
                anyio.run(toolkit_mcp.get_result, ids[0], 0, toolkit_mcp.PAGE_CHARS)]

    before = answers()
    connected.channel_text = "NEXLEV-OWN-WORDS " + "z" * 6000
    for job_id in ids:
        assert ask(client, job_id).status_code == 200
        assert len(result_of(client, job_id)["nexlev"]["text"]) == 4000
    after = answers()
    assert after == before
    for answer in after:
        assert toolkit_mcp._chars(answer) <= toolkit_mcp.RESULT_CHARS
        said = json.dumps(answer)
        assert "NEXLEV-OWN-WORDS" not in said and "monthly_revenue" not in said and "12450" not in said
