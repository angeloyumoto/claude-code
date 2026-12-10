"""Round 3, after the review: what the three reviewers found, each checked here.

The app: Earlier search finds every word in any order, a saved file that couldn't be read for a moment comes back,
saved names stay under Windows' path limit as Windows counts it and never take a device name, Cancel is too late
once the transcript is being saved, Claude isn't told about the page's .txt button, and /api/status says which start
of the app it is.

The page (pieces of web/app.js run in Node.js on the stand-in page of test_web_round3_tools.py, skipped without
Node): Earlier rows follow renamed or deleted files and keep the keyboard focus, a long list keeps its rows, the
note after the page is opened again only speaks of saved results (and of a restart only after one), two tabs
writing the list at once lose nothing, Open shows the card already there, a description opened from the list uses
its files as listed, links out of the app's files aren't the app's, the selection pill goes with its tab, Copy all
hooks says what Analytics knew, the A/V table keeps line breaks, and the speaking speed has one wording.

Offline: stand-in jobs, made-up results and files written in a temporary folder."""

from __future__ import annotations

import asyncio
import errno
import itertools
import json
import ntpath
import os
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from test_web_round3_tools import (AV_RUN, EARLIER_PARTS, PAGE, RESTORE_RUN, STORAGE, av_moments, hooks, js_block,
                                   page, sample)
from test_web_round_analytics import formatting, js_const, js_const_block, js_function, needs_node, read, run_js
from toolkit import captions, jobs, server, settings, transcripts, uploads
from toolkit.errors import NOT_SAVED_MARK

H = {"X-Toolkit": "1"}
VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
LINES = [{"start": 0.0, "end": 2.9, "text": "Have you ever wondered why bees build hexagons?"},
         {"start": 3.0, "end": 5.9, "text": "It turns out the answer is efficiency."}]


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


def made(title="Why bees build hexagons", author="Curious Nature", url=VIDEO, text=None, lines=LINES):
    segments = [{"start": 0, "end": 3, "text": text}] if text else [dict(x) for x in lines]
    return transcripts.build_result(url, "youtube" if url else "upload", {"title": title, "author": author, "duration": 6},
                                    captions.clean_segments(segments), "YouTube captions", "en")


def search(client, q, kind="transcripts"):
    r = client.get("/api/history", params={"kind": kind, "q": q})
    assert r.status_code == 200, r.text
    return r.json()


def poll(client, job_id, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs?ids={job_id}").json()["jobs"][0]
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.02)
    raise AssertionError("job didn't finish")


def piece(name: str) -> str:
    """One of app.js's functions or one-line constants, whichever it is."""
    try:
        return js_function(name)
    except AttributeError:
        return js_const(name)


# =============================================================================== the app

def test_search_finds_every_word_in_any_order_where_a_word_starts(client, isolated_data):
    transcripts.save_result(made("Why bees build hexagons (it's not what you think)", text="Bees store honey in wax cells."))
    transcripts.save_result(made("Why You’re Always Tired", "Sleep Lab", "https://www.youtube.com/watch?v=aaaaaaaaaaa",
                                 text="Most people never notice this."))
    transcripts.save_result(made("蜜蜂为什么建造六边形", "自然", "https://www.youtube.com/watch?v=bbbbbbbbbbb",
                                 text="蜜蜂储存蜂蜜。"))
    for q, title in [("bees hexagons", "Why bees build hexagons (it's not what you think)"),
                     ("hexagons bees", "Why bees build hexagons (it's not what you think)"),
                     ("curious nature bees", "Why bees build hexagons (it's not what you think)"),
                     ("honey wax", "Why bees build hexagons (it's not what you think)"),
                     ('"Hexagons," hex', "Why bees build hexagons (it's not what you think)"),
                     ("you're always tired", "Why You’re Always Tired"),
                     ("youre always tired", "Why You’re Always Tired"),
                     ("TIRED you’re", "Why You’re Always Tired"),
                     ("六边形", "蜜蜂为什么建造六边形"), ("储存", "蜜蜂为什么建造六边形")]:
        found = search(client, q)
        assert [i["title"] for i in found["items"]] == [title], q
    # Every word is needed, each where a word starts
    for q in ("hexagons tired", "agons", "ees", "zebra bees"):
        assert search(client, q)["total"] == 0, q
    # The snippet is around the first of the words said
    assert search(client, "wax honey")["items"][0]["snippet"] == "Bees store honey in wax cells."


def test_numbers_are_found_where_they_start(client, isolated_data):
    for n in (4, 14, 40, 41):
        transcripts.save_result(made(f"Video {n:02d}", url=f"https://www.youtube.com/watch?v=vid{n:08d}"))
    assert sorted(i["title"] for i in search(client, "video 4")["items"]) == ["Video 40", "Video 41"]
    assert sorted(i["title"] for i in search(client, "4 video")["items"]) == ["Video 40", "Video 41"]


def test_a_file_that_couldnt_be_read_for_a_moment_comes_back(client, isolated_data, monkeypatch):
    """A cloud-only file while the computer is offline, or one an antivirus holds just after it was saved."""
    transcripts.save_result(made())
    real = Path.read_bytes

    def offline(self):
        if self.suffix == ".json":
            raise OSError(errno.EIO, "The cloud file provider is not running")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", offline)
    assert search(client, "")["total"] == 0
    monkeypatch.setattr(Path, "read_bytes", real)  # back online: the file itself didn't change
    assert search(client, "")["total"] == 1 and search(client, "hexagons")["total"] == 1
    # A broken file is still remembered as broken: it isn't read again until it changes
    folder = settings.download_dir() / "Transcripts"
    (folder / "broken.json").write_text("{not json", encoding="utf-8")
    read_again = []
    real_read = server._read_saved
    monkeypatch.setattr(server, "_read_saved", lambda kind, path, st: read_again.append(path.name) or real_read(kind, path, st))
    assert search(client, "")["total"] == 1 and read_again == ["broken.json"]
    assert search(client, "")["total"] == 1 and read_again == ["broken.json"]


def units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


@pytest.mark.parametrize("depth", [3, 40, 104, 150, 200])
def test_names_fit_windows_path_limit_as_windows_counts_it(isolated_data, depth):
    """An emoji or a "fancy letter" (𝐁𝐞𝐞𝐬) is one character in Python and two in Windows' 260 limit."""
    folder = Path("/" + "f" * (depth - 1))
    titles = ["🐝" * 100, "𝐓𝐡𝐞 𝐁𝐞𝐬𝐭 " * 30, "Bees " * 60 + "🐝" * 20, "a" * 300, "é" * 150]
    for title, channel in itertools.product(titles, [None, "🌿" * 60, "Curious Nature"]):
        stem = transcripts.file_stem(made(title, channel), folder)
        whole = units(os.path.abspath(folder)) + 1 + units(stem + " (99).json")
        assert whole < 260 and whole <= transcripts.MAX_PATH + 1, (depth, title[:10], channel, whole)
        assert len(stem.encode("utf-8")) <= 255 and units(stem) <= 255


@pytest.mark.parametrize("name", ["COM¹", "com²", "LPT³", "lpt¹.backup", "CONIN$", "conout$", "CONOUT$.txt", "COM0",
                                  "LPT0 . .", "NUL", "con.tar.gz"])
def test_every_device_name_windows_keeps_gets_a_mark_in_front(isolated_data, name):
    stem = transcripts.file_stem(made(name, None, url=None), Path("/downloads/Transcripts"))
    for suffix in (".txt", ".json", " (2).json"):
        assert not ntpath.isreserved(stem + suffix), stem + suffix
    assert stem.startswith("_")
    assert uploads.safe_name(name + ".mp4").startswith("_")
    assert uploads.safe_name("Company.mp4") == "Company.mp4" and uploads.safe_name("CONSOLE.mp4") == "CONSOLE.mp4"


def test_cancel_is_too_late_once_the_transcript_is_being_saved(client, monkeypatch, isolated_data):
    monkeypatch.setitem(server.RUNNERS, "transcript", lambda job: made())
    saving = threading.Event()
    real = transcripts.file_text

    def slow(result):
        saving.set()
        time.sleep(0.5)
        return real(result)

    monkeypatch.setattr(transcripts, "file_text", slow)
    job_id = client.post("/api/jobs", json={"type": "transcript", "urls": VIDEO}, headers=H).json()["jobs"][0]["id"]
    assert saving.wait(5)
    client.post(f"/api/jobs/{job_id}/cancel", headers=H)  # pressed while "Saving the transcript…"
    job = poll(client, job_id)
    assert job["status"] == "done" and job["result"]["saved"]
    names = sorted(p.name for p in (settings.download_dir() / "Transcripts").iterdir())
    assert names == ["Curious Nature - Why bees build hexagons [dQw4w9WgXcQ].json",
                     "Curious Nature - Why bees build hexagons [dQw4w9WgXcQ].txt"]


def test_a_job_finishing_ignores_cancel_and_one_cancelled_before_stops():
    finishing = jobs.Job("transcript", VIDEO, {})
    finishing.finish_now()
    finishing.cancel()
    assert not finishing.cancelled
    finishing.check_cancel()  # nothing to stop
    stopped = jobs.Job("transcript", VIDEO, {})
    stopped.cancel()
    with pytest.raises(jobs.JobCancelled):
        stopped.finish_now()


def test_claude_is_not_told_about_the_pages_txt_button(isolated_data, monkeypatch):
    pytest.importorskip("mcp")
    import toolkit_mcp

    def refuse():
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(settings, "download_dir", refuse)
    r = transcripts.save_result(made())
    assert any(NOT_SAVED_MARK in n for n in r["notes"])  # the page shows it
    job = {"id": "abc123", "kind": "transcript", "url": VIDEO, "status": "done", "result": r}
    info, text = asyncio.run(toolkit_mcp._summary(job))
    assert "notes" not in info and ".txt" not in json.dumps(info) and NOT_SAVED_MARK not in text
    # Other notes still reach Claude
    r["notes"].insert(0, "These are automatic captions.")
    info, _ = asyncio.run(toolkit_mcp._summary(job))
    assert info["notes"] == ["These are automatic captions."]


def test_status_says_which_start_of_the_app_it_is(client):
    first, second = (client.get("/api/status").json()["run_id"] for _ in range(2))
    assert first == second == server.RUN_ID and re.fullmatch(r"[0-9a-f]{12}", first)


# =============================================================================== the page

# The stand-in page as a browser behaves where focus is concerned: an element that leaves the page (or is moved)
# loses the keyboard focus, and replaceKids is the app's own (it keeps the old nodes when they're equal, as
# isEqualNode says: tags, attributes and text, not what a button does when pressed).
FOCUS = r"""
Text.prototype.isEqualNode = function (o) { return o instanceof Text && o.data === this.data; };
El.prototype.isEqualNode = function (o) {
  return o instanceof El && o.tag === this.tag && o.className === this.className
    && JSON.stringify(Object.entries(o.attrs).sort()) === JSON.stringify(Object.entries(this.attrs).sort())
    && o.kids.length === this.kids.length && this.kids.every((k, i) => k.isEqualNode(o.kids[i]));
};
const blurIfGone = () => { const a = document.activeElement; if (a && a !== document.body && !a.isConnected) document.activeElement = document.body; };
for (const [cls, name] of [[Node, 'remove'], [El, 'replaceChildren']]) {
  const real = cls.prototype[name];
  cls.prototype[name] = function (...args) { const out = real.apply(this, args); blurIfGone(); return out; };
}
"""


def focus_page(*parts: str) -> str:
    stand_in = "const replaceKids = (el, kids) => el.replaceChildren(...[...h('div', null, kids).childNodes]);\n"
    assert stand_in in PAGE
    return "\n".join([PAGE.replace(stand_in, ""), js_function("h"), js_function("replaceKids"), FOCUS, *formatting(),
                      *parts])


def entry(path: str) -> dict:
    return {"name": path.rsplit("/", 1)[-1], "path": path, "url": "/api/files/" + path.replace(" ", "%20"), "kind": "text"}


def listed(n: int, txt: bool = True, name: str | None = None) -> dict:
    stem = name or f"Video {n}"
    return {"kind": "transcript", "title": f"Video {n}", "channel": "Curious Nature", "duration": 612, "words": 1690,
            "saved_at": None, "thumbnail": None, "json_url": entry(f"Transcripts/{stem}.json")["url"],
            "folder": f"Transcripts/{stem}.{'txt' if txt else 'json'}",
            "txt": entry(f"Transcripts/{stem}.txt") if txt else None, "json": entry(f"Transcripts/{stem}.json")}


EARLIER_RUN = """
let ALL = [];
api.get = url => {
  asked.push(url);
  const u = new URL(url, 'http://app.invalid'), off = +u.searchParams.get('offset'), lim = +u.searchParams.get('limit');
  return Promise.resolve({ items: ALL.slice(off, off + lim), total: ALL.length, has_more: off + lim < ALL.length });
};
const rows = () => $('#t-earlier-list').children;
const rowOf = el => el && el.closest && el.closest('.earlier-row');
const focused = () => { const a = document.activeElement, r = rowOf(a); return r ? [r.querySelector('.earlier-name').textContent, a.textContent] : null; };
"""


@needs_node
def test_earlier_rows_follow_renamed_or_deleted_files():
    code = focus_page(*EARLIER_PARTS(), EARLIER_RUN, """
    async function main({ first, txtGone, renamed }) {
      ALL = first;
      await loadEarlier('transcripts');
      // Its .txt deleted: Show in folder shows the .json; the pair renamed: Open reads the file where it is now
      ALL = [first[0], txtGone, renamed];
      await loadEarlier('transcripts', { keep: true });
      const [one, two, three] = rows();
      two.querySelectorAll('button')[1].click();
      three.querySelectorAll('button')[0].click();
      three.querySelectorAll('button')[1].click();
      return { went, left: rows().length, one: one.querySelector('.earlier-name').textContent };
    }""").replace("const openEarlier = (kind, item) => { went.push(['open', kind, item.title]); };",
                  "const openEarlier = (kind, item) => { went.push(['open', kind, item.json_url]); };")
    first = [listed(1), listed(2), listed(3)]
    renamed = listed(3, name="Video 3 renamed")
    out = run_js(code, {"first": first, "txtGone": listed(2, txt=False), "renamed": renamed})
    assert out["left"] == 3
    assert out["went"] == [["folder", "Transcripts/Video 2.json"], ["open", "transcripts", renamed["json_url"]],
                           ["folder", "Transcripts/Video 3 renamed.txt"]]


@needs_node
def test_the_keyboard_focus_stays_when_the_list_is_asked_for_again():
    code = focus_page(*EARLIER_PARTS(), EARLIER_RUN, """
    async function main({ first, newer, changed }) {
      const out = {};
      ALL = first;
      await loadEarlier('transcripts');
      const open = rows()[1].querySelectorAll('button')[0];
      open.focus();
      // A transcript finished meanwhile: one more on top, the others as they were
      ALL = [newer, ...first];
      await loadEarlier('transcripts', { keep: true });
      out.same = document.activeElement === open && open.isConnected;
      out.after = focused();
      out.names = rows().map(r => r.querySelector('.earlier-name').textContent);
      // The focused row's file changed (its .txt deleted): the same button of its new row
      rows()[2].querySelectorAll('button')[1].focus();
      ALL = [newer, first[0], changed, first[2]];
      await loadEarlier('transcripts', { keep: true });
      out.moved = focused();
      // The focused row is gone: the row now in its place
      ALL = [newer, first[0], first[2]];
      await loadEarlier('transcripts', { keep: true });
      out.gone = focused();
      return out;
    }""")
    first = [listed(1), listed(2), listed(3)]
    out = run_js(code, {"first": first, "newer": listed(9), "changed": listed(2, txt=False)})
    assert out["same"] is True and out["after"] == ["Video 2", "Open"]
    assert out["names"] == ["Video 9", "Video 1", "Video 2", "Video 3"]
    assert out["moved"] == ["Video 2", "Show in folder"]
    assert out["gone"] == ["Video 3", "Show in folder"]


@needs_node
def test_a_long_earlier_list_keeps_its_rows_when_one_is_saved():
    code = page(*EARLIER_PARTS(), EARLIER_RUN, """
    async function main(n) {
      const out = {};
      const item = i => ({ title: 'Video ' + i, json_url: '/api/files/Transcripts/' + i + '.json', folder: 'Transcripts/' + i + '.txt' });
      ALL = Array.from({ length: n }, (_, i) => item(i));
      await loadEarlier('transcripts');
      for (let i = 0; i < 7; i++) await loadEarlier('transcripts', { more: true });
      out.shown = rows().length;
      ALL.unshift(item('new'));
      asked.length = 0;
      await loadEarlier('transcripts', { keep: true });
      out.after = rows().length;
      out.first = rows()[0].querySelector('.earlier-name').textContent;
      out.asked = [...asked];
      out.more = !$('#t-earlier-more').hidden;
      // Saved meanwhile without the list being asked again: Show more doesn't show a row twice
      ALL.unshift(item('newer'));
      await loadEarlier('transcripts', { more: true });
      const urls = state => state.items.map(x => x.json_url);
      out.twice = urls(earlier.transcripts).length - new Set(urls(earlier.transcripts)).size;
      out.title = $('#t-earlier-title').textContent;
      return out;
    }""")
    out = run_js(code, 230)
    assert out["shown"] == 160 and out["after"] == 161 and out["first"] == "Video new" and out["more"] is True
    assert out["asked"] == ["/api/history?kind=transcripts&q=&offset=0&limit=100",
                            "/api/history?kind=transcripts&q=&offset=100&limit=61"]
    assert out["twice"] == 0 and out["title"] == "Earlier transcripts (232)"


@needs_node
def test_a_whole_short_list_stays_whole_and_grows_when_one_is_saved():
    code = page(*EARLIER_PARTS(), EARLIER_RUN, """
    async function main() {
      ALL = Array.from({ length: 30 }, (_, i) => ({ title: 'Video ' + i, json_url: '/f/' + i }));
      await loadEarlier('transcripts');
      await loadEarlier('transcripts', { more: true });
      const all = rows().length;
      ALL.unshift({ title: 'Video new', json_url: '/f/new' });
      await loadEarlier('transcripts', { keep: true });
      return [all, rows().length, $('#t-earlier-more').hidden];
    }""")
    assert run_js(code, None) == [30, 31, True]


@needs_node
def test_the_first_page_stays_the_newest_20_when_more_are_saved():
    code = page(*EARLIER_PARTS(), EARLIER_RUN, """
    async function main() {
      ALL = Array.from({ length: 20 }, (_, i) => ({ title: 'Video ' + i, json_url: '/f/' + i }));
      await loadEarlier('transcripts');
      const all = rows().length;
      for (let i = 0; i < 5; i++) ALL.unshift({ title: 'New ' + i, json_url: '/f/new' + i });
      await loadEarlier('transcripts', { keep: true });
      return [all, rows().length, rows()[0].querySelector('.earlier-name').textContent, $('#t-earlier-more').hidden,
        $('#t-earlier-title').textContent];
    }""")
    assert run_js(code, None) == [20, 20, "New 4", False, "Earlier transcripts (25)"]


@needs_node
def test_earlier_description_rows_name_the_ai():
    code = page(*EARLIER_PARTS(), """
    function main(items) {
      return items.map(item => earlierRow('descriptions', item).querySelector('.earlier-facts').textContent);
    }""")
    base = {"title": "Bees", "channel": "Curious Nature", "duration": 58, "cost": 0.31, "saved_at": None,
            "json_url": "/api/files/x.json"}
    out = run_js(code, [{**base, "provider": "claude", "described_by": "Claude Opus 5.5"},
                        {**base, "provider": "none", "described_by": "No AI (frames and transcript only)", "cost": None},
                        {**base, "provider": "gemini"}, {**base, "provider": "ollama", "described_by": "llava"},
                        {**base, "provider": None}])
    assert out == ["Curious Nature · 0:58 · By Claude Opus 5.5 · $0.31", "Curious Nature · 0:58 · No AI",
                   "Curious Nature · 0:58 · By Gemini · $0.31", "Curious Nature · 0:58 · By llava · $0.31",
                   "Curious Nature · 0:58 · $0.31"]


@needs_node
def test_every_word_looked_for_is_shaded_where_a_word_starts():
    code = page(js_const("APOSTROPHES"), js_const("NO_SPACES"), js_function("markWords"), """
    function main(cases) {
      return cases.map(([text, q]) => markWords(text, q).filter(k => k instanceof El).map(k => k.textContent));
    }""")
    out = run_js(code, [["Why You’re Always Tired, and how bees cope", "you're tired"],
                        ["Why You’re Always Tired", "youre ALWAYS"],
                        ["Video 04 and Video 40", "4"],
                        ["hexagons, hexagon and agons", "agons hexagon"],
                        ["蜜蜂为什么建造六边形", "六边形"],
                        ["Bee, bees and beehives", "bees bee"],
                        ["a.*b (x) and a.*b", "a.*b"],
                        ["nothing here", ""]])
    assert out == [["You’re", "Tired"], ["You’re", "Always"], ["4"], ["hexagon", "hexagon", "agons"], ["六边形"],
                   ["Bee", "bees", "bee"], ["a.*b", "a.*b"], []]


RESTORE_MORE = """
async function note(list, known, runId) {
  STATUS = runId === undefined ? null : { run_id: runId };
  const out = await run(list, known);
  return out.note && out.note.replace(/OK$/, '');
}
"""


@needs_node
def test_the_note_after_opening_the_page_again_is_only_about_saved_results():
    code = page(*STORAGE, js_const_block("btn"), js_function("restore"), js_function("restartNote"), RESTORE_RUN,
                RESTORE_MORE, """
    async function main() {
      const item = (id, kind, more = {}) => ({ id, kind, options: {}, url: 'u', ...more });
      return {
        // made before the app was started again
        restarted: await note([item('a', 'transcript', { saved: true, run: 'before' })], [], 'now'),
        // the app is the same: it only dropped them (it keeps its last 300 jobs)
        dropped: await note([item('a', 'transcript', { saved: true, run: 'now' }), item('d', 'describe', { saved: true, run: 'now' })], [], 'now'),
        unknown: await note([item('d', 'describe', { saved: true })], [], 'now'),
        noStatus: await note([item('a', 'transcript', { saved: true, run: 'before' })], []),
        // failed, stopped or unfinished, or from the version before (nothing was saved): no note
        notSaved: await note([item('a', 'transcript'), item('b', 'describe'), item('c', 'download', { saved: true })], [], 'now'),
        left: remembered(),
      };
    }""")
    out = run_js(code, None)
    tail = " Transcripts and descriptions are saved: find them under Earlier transcripts and Earlier descriptions."
    assert out["restarted"] == "Results from before the app was restarted aren't shown here any more." + tail
    assert out["dropped"] == out["unknown"] == out["noStatus"] == "Older results aren't shown here any more." + tail
    assert out["notSaved"] is None and out["left"] == []


@needs_node
def test_a_finished_transcript_or_description_is_marked_saved_with_the_start_of_the_app():
    code = page(*STORAGE, """
    let STATUS = { run_id: 'run1' };
    function main() {
      remember('a', 'transcript', {}, 'u', { metric: 'views', value: 5 });
      remember('b', 'describe', {}, 'v');
      markSaved('a');
      STATUS = { run_id: 'run2' };
      markSaved('a');           // once: it was made by the first start
      markSaved('not-there');   // a card opened from Earlier: not in the list
      return remembered();
    }""")
    assert run_js(code, None) == [
        {"id": "a", "kind": "transcript", "options": {}, "url": "u", "facts": {"metric": "views", "value": 5},
         "saved": True, "run": "run1"},
        {"id": "b", "kind": "describe", "options": {}, "url": "v"}]
    transcript, describe = js_function("renderTranscript"), js_function("renderDescribe")
    assert "if (entry.saved || !(job.result && job.result.saved)) return; // opened from Earlier, or it couldn't be saved" in transcript
    assert transcript.index("return; // opened from Earlier") < transcript.index("markSaved(job.id);")
    assert "if (!files.json) return; // opened from Earlier, or not saved" in describe and "markSaved(job.id);" in describe


# Two tabs of the app sharing one localStorage, each seeing the other's writes a moment later (the storage event)
TABS = """
const shared = new Map();
const queue = [];
const tabs = [];
function makeTab(name, seen, old = []) {
  const view = new Map(seen);
  const kept = new Map(old.length ? [['social-toolkit-jobs', JSON.stringify(old)]] : []);
  const me = { name, view, writes: 0 };
  tabs.push(me);
  const localStorage = { getItem: k => (view.has(k) ? view.get(k) : null),
    setItem: (k, v) => { v = String(v); view.set(k, v); shared.set(k, v); me.writes++; for (const t of tabs) if (t !== me) queue.push(t); },
    removeItem: k => { view.delete(k); shared.delete(k); } };
  const sessionStorage = { getItem: k => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => { kept.set(k, String(v)); },
    removeItem: k => { kept.delete(k); } };
  const STATUS = { run_id: 'run1' };
  %s
  Object.assign(me, { remember, forget, markSaved, storageChanged, localStorage });
  return me;
}
// What each tab hears, until all is quiet: how many times a tab heard of another's write
function settle() {
  let n = 0;
  while (queue.length && n < 200) {
    const t = queue.shift();
    n++;
    t.view.clear();
    for (const [k, v] of shared) t.view.set(k, v);
    t.storageChanged({ key: 'social-toolkit-jobs', storageArea: t.localStorage });
  }
  return n;
}
const ids = () => JSON.parse(shared.get('social-toolkit-jobs') || '[]').map(x => x.id + (x.saved ? '*' : ''));
"""


@needs_node
def test_two_tabs_writing_the_list_at_the_same_moment_lose_nothing():
    move = js_block("(function moveOldList() {", "\n  })();\n")
    code = page(TABS % "\n".join([*STORAGE, move]), """
    function main() {
      const out = {};
      // Both opened again at once: each moves the list it kept before the update
      const seen = new Map(shared);
      const a = makeTab('a', seen, [{ id: 'a0', kind: 'transcript', options: {}, url: 'u' }]);
      const b = makeTab('b', seen, [{ id: 'b0', kind: 'download', options: {}, url: 'u' }]);
      out.moved = [ids(), settle(), ids()];
      // Two jobs started in the two tabs at the same moment
      a.remember('a1', 'transcript', {}, 'u');
      b.remember('b1', 'describe', {}, 'u');
      out.started = [ids(), settle(), ids()];
      // A card removed in one and another finished in the other
      a.forget('b0');
      b.markSaved('b1');
      out.changed = [ids(), settle(), ids()];
      // Two tabs that disagree about one result stop after a few tries
      a.forget('a1');
      b.remember('a1', 'transcript', {}, 'u');
      out.quiet = settle() < 20;
      out.writes = a.writes + b.writes;
      return out;
    }""")
    out = run_js(code, None)
    assert out["moved"][0] == ["b0"] and out["moved"][2] == ["b0", "a0"]
    assert out["started"][2] == ["b0", "a0", "b1", "a1"] or out["started"][2] == ["b0", "a0", "a1", "b1"]
    assert sorted(out["changed"][2]) == ["a0", "a1", "b1*"]
    assert out["quiet"] is True and out["writes"] < 40


@needs_node
def test_another_tabs_write_puts_back_only_changes_made_moments_ago():
    code = page(TABS % "\n".join(STORAGE), """
    function main() {
      const a = makeTab('a', new Map(shared));
      makeTab('b', new Map(shared));
      a.remember('a1', 'transcript', {}, 'u');
      const later = Date.now() + 60000;
      const now = Date.now;
      Date.now = () => later;  // a minute on: another tab's write that drops it is meant (Clear finished, say)
      shared.set('social-toolkit-jobs', '[]');
      queue.push(a);
      settle();
      Date.now = now;
      return ids();
    }""")
    assert run_js(code, None) == []
    assert "window.addEventListener('storage', storageChanged);" in read("app.js")


OPEN_PARTS = lambda: [js_function("platformOf"), js_const_block("PLATFORMS"), js_const("safeLink"), piece("appFile"),
                      js_const("fileEntry"), js_function("savedWhere"), js_function("movedDescription"),
                      js_function("savedTranscript"), js_function("savedDescription"), "let savedCards = 0;"]


@needs_node
def test_open_shows_the_card_already_there_when_it_made_that_file():
    from test_web_round3_tools import words
    code = page(*words(), *OPEN_PARTS(), js_function("openEarlier"), """
    const tCards = new Map(), vCards = new Map();
    const shown = [];
    const showCard = card => shown.push(card.attrs.id);
    const addTranscriptCard = () => { throw new Error('a second card'); };
    const addDescribeCard = () => { throw new Error('a second card'); };
    async function main() {
      let fetched = 0;
      globalThis.fetch = async () => { fetched++; return { ok: false }; };
      // the cards of the jobs that made them, on the page since then
      tCards.set('j1', { card: h('article', { id: 'live-transcript' }), job: { id: 'j1' },
        result: { text: 'x', saved: { json: { name: 'a.json', path: 'Transcripts/a.json', url: '/api/files/Transcripts/a.json' } } } });
      tCards.set('j2', { card: h('article', { id: 'running' }), job: { id: 'j2' } });
      vCards.set('j3', { card: h('article', { id: 'live-description' }), job: { id: 'j3' },
        result: { moments: [], files: { json: { name: 'description.json', path: 'Video descriptions/B/description.json',
          url: '/api/files/Video%20descriptions/B/description.json' } } } });
      await openEarlier('transcripts', { json_url: '/api/files/Transcripts/a.json' });
      await openEarlier('descriptions', { json_url: '/api/files/Video%20descriptions/B/description.json' });
      return { shown, fetched, toasts };
    }""")
    assert run_js(code, None) == {"shown": ["live-transcript", "live-description"], "fetched": 0, "toasts": []}


@needs_node
def test_a_description_opened_from_the_list_uses_its_files_as_listed():
    from test_web_round3_tools import words
    listed_files = ["listedFiles"] if "function listedFiles(" in read("app.js") else []
    code = page(*words(), *OPEN_PARTS(), *(js_function(n) for n in listed_files), js_function("openEarlier"), """
    const tCards = new Map(), vCards = new Map();
    const showCard = () => {};
    const addTranscriptCard = () => null;
    const addDescribeCard = (job, options, atEnd, saved) => { const e = { card: h('article'), job, saved }; vCards.set(job.id, e); return e; };
    async function main({ file, items }) {
      globalThis.fetch = async () => ({ ok: true, json: async () => JSON.parse(JSON.stringify(file)) });
      const out = [];
      for (const item of items) {
        vCards.clear();
        await openEarlier('descriptions', item);
        out.push([...vCards.values()][0].job.result.files);
      }
      return out;
    }""")
    d = "Video descriptions/Bees"
    file = {"url": VIDEO, "title": "Bees", "moments": [],
            "files": {"txt": entry(f"{d}/description.txt"), "json": entry(f"{d}/description.json"),
                      "csv": entry(f"{d}/shot list.csv")}}
    gone = {"json_url": entry(f"{d}/description.json")["url"], "folder": f"{d}/description.json", "txt": None,
            "json": {**entry(f"{d}/description.json"), "size": 99}}
    here = {**gone, "folder": f"{d}/description.txt", "txt": {**entry(f"{d}/description.txt"), "size": 12}}
    out = run_js(code, {"file": file, "items": [gone, here]})
    assert out[0] == {"json": gone["json"], "csv": file["files"]["csv"]}  # no Copy all or .txt for a deleted file
    assert out[1] == {"txt": here["txt"], "json": gone["json"], "csv": file["files"]["csv"]}
    draw = js_function("drawDescription")
    assert "(files.txt || files.json) && btn('Show in folder', () => openFolder((files.txt || files.json).path)" in draw
    assert "files.txt && btn('Copy all', () => copyFile(files.txt.url)" in draw


@needs_node
def test_links_that_leave_the_apps_files_are_not_the_apps_files():
    code = page(piece("appFile"), """
    function main(links) { return links.map(appFile); }""")
    links = ["/api/files/Video%20descriptions/B/description.txt", "/api/files/a/../b.txt", "/api/files/../settings",
             "/api/files/%2e%2e/settings", "/api/files/.%2E/settings", "/api/files/..\\settings", "/api/files/x/../../status",
             "//elsewhere.example/api/files/x", "https://elsewhere.example/api/files/x", "/api/filesx", 5, None]
    assert run_js(code, links) == [True, True, False, False, False, False, False, False, False, False, False, False]


@needs_node
def test_the_selection_pill_goes_with_its_tab():
    from test_web_round3_tools import words
    code = page(*words(), js_function("selectedWords"), js_function("drawSelection"), """
    function main() {
      const pill = h('div', { id: 'sel-pill' });
      const box = h('div', { class: 'transcript', 'data-wpm': '150' }, 'two words');
      const panel = h('section', { id: 'tab-transcripts' }, box);
      document.body.append(pill, panel);
      window.getSelection = () => ({ isCollapsed: false, rangeCount: 1, anchorNode: box.kids[0], focusNode: box.kids[0],
        getRangeAt: () => ({ commonAncestorContainer: box, cloneContents: () => h('div', null, 'two words') }) });
      drawSelection();
      const shown = pill.hidden ? null : pill.textContent;
      panel.hidden = true;  // another tab was opened with the mouse: the words stay selected in this one
      drawSelection();
      return [shown, pill.hidden];
    }""")
    assert run_js(code, None) == ["2 words selected · 0:01 at this video's speed · 0:01 at 150 words a minute", True]
    show_tab = js_function("showTab")
    assert "drawSelection(); // words selected in the tab that was shown: the pill goes with it" in show_tab


@needs_node
def test_copy_all_hooks_says_what_analytics_knew():
    code = page(*hooks(), js_function("factsLine"), js_function("allHooksText"), """
    let CARDS = [];
    const finishedTranscripts = () => CARDS;
    function main(cards) { CARDS = cards; return allHooksText().map(t => t.split('\\n\\n')[0]); }""")
    sent = {"metric": "views", "value": 293424, "outlier": 7.3, "group": "channel", "timestamp": 1757203200}
    out = run_js(code, [{"result": {**sample(views=None), "title": "From Analytics"}, "facts": sent},
                        {"result": {**sample(), "title": "Likes"}, "facts": {"metric": "likes", "value": 5000, "outlier": 2.5}},
                        {"result": {**sample(), "title": "Plain"}, "facts": None}])
    assert out == [f"From Analytics\n293,424 views · 7.3× the channel's median · Sep 7, 2025\n{VIDEO}",
                   f"Likes\n1,284,000 views · 5,000 likes · 2.5× the channel's median\n{VIDEO}",
                   f"Plain\n1,284,000 views\n{VIDEO}"]


@needs_node
def test_the_av_table_keeps_line_breaks_inside_a_cell():
    code = page(js_function("vClock"), js_const_block("V_FIELDS"), js_function("avRows"), js_function("avTable"),
                AV_RUN, "function main(moments) { return avTable({ moments }).html; }")
    moments = [{"start": 0, "end": 4, "shot": "Title card", "on_screen_text": "WHY\nBEES\r\nBUILD", "speech": "One line\ntwo lines"},
               *av_moments()]
    html = run_js(code, moments)
    assert "<b>On-screen text:</b> WHY<br></br>BEES<br></br>BUILD</td>" in html
    assert ">“One line<br></br>two lines”</td>" in html
    assert "\n" not in html and "<script>" not in html


def test_the_speaking_speed_has_one_wording():
    js = read("app.js")
    assert "h('b', { text: st.wpm }), ' words a minute')" in js_function("drawTranscript")
    assert "r.stats.wpm ? `${r.stats.wpm} words a minute` : null" in js_function("transcriptHeader")
    assert "' wpm'" not in js and " wpm`" not in js
    text = transcripts.file_text({**made(), "stats": {"words": 28, "wpm": 51}})
    assert text.split("\n")[2] == "Curious Nature · YouTube · 0:06 · 28 words · 51 words a minute" and "wpm" not in text
