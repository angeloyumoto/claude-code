"""Round 2 of the page: Analytics, and moving results between the tabs.

- One way between the tabs (sendLinks): Transcripts and Download start at once with their tab's options, Describe
  only gets the links in its box (a description can cost money), Analytics opens the link and starts.
- "Describe selected" and a post's "Describe": up to 10 videos, no copies, photos left out, never started.
- Next steps on the result cards, "Open in Analytics" on a profile link's error, what Analytics knew about a post on
  its transcript card and in its .txt.
- The Outliers tile first, tiles in even rows, labels over the biggest outliers, "vs. median" after the date, the
  count and the buttons that follow the ticks, "Copy titles", and only the link's own site options.
- NexLev numbers: only for a finished analysis of a YouTube channel with NexLev connected, only when the button is
  pressed, once at a time; NexLev's words as plain text.

Most checks run pieces of web/app.js in Node.js (skipped when it isn't installed), the rest read app.js, index.html,
style.css and the README. Nothing here reaches NexLev or any other server: the one request to the app is one it
turns down before asking NexLev.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from toolkit import nexlev_api, server
from toolkit.platforms import split_urls

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs Node.js to run pieces of the page's code")
CHANNEL_ID = "UCq9bE2zYv3sN4xQ7rT1wK8m"


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def js_function(name: str) -> str:
    """The source of one of app.js's functions (they sit two spaces in, inside the page's closure)."""
    js = read("app.js")
    start = re.search(rf"^  (async )?function {name}\(", js, re.M).start()
    return js[start:js.index("\n  }\n", start) + 5]


def js_const(name: str) -> str:
    """A one-line `const name = ...;` from app.js (without a comment after it)."""
    return re.search(rf"^  const {name} = .*?;(?= //|$)", read("app.js"), re.M).group(0)


def js_const_block(name: str) -> str:
    """A `const name = ...;` from app.js that runs over more than one line (its first line ending in ; ends it)."""
    js = read("app.js")
    start = re.search(rf"^  const {name} = ", js, re.M).start()
    return js[start:js.index(";\n", start) + 2]


def js_object(name: str) -> str:
    """A `const name = { ... };` from app.js whose lines end in ; inside it too (it ends at the first `  };`)."""
    js = read("app.js")
    start = re.search(rf"^  const {name} = \{{$", js, re.M).start()
    return js[start:js.index("\n  };\n", start) + 6]


def run_js(code: str, data):
    """Runs `code` in Node.js: its main(data) gets `data` and returns what is checked."""
    script = code + "\nconst data = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" \
                    "Promise.resolve(main(data)).then(out => process.stdout.write(JSON.stringify(out)));\n"
    done = subprocess.run([NODE, "-e", script], input=json.dumps(data), capture_output=True, text=True,
                          timeout=60, check=True)
    return json.loads(done.stdout)


# Enough of a page for the code under test: elements with a class, text, attributes, handlers, children, hidden,
# a value, a style, the keyboard focus. Dates and numbers are written as in the US, in UTC, whatever this computer's
# settings.
DOM = r"""
const _date = Date.prototype.toLocaleDateString;
Date.prototype.toLocaleDateString = function (locale, options) { return _date.call(this, 'en-US', { ...options, timeZone: 'UTC' }); };
class Node {}
class Text extends Node { constructor(t) { super(); this.data = String(t); } get textContent() { return this.data; } }
class El extends Node {
  constructor(tag) { super(); this.tag = tag; this.kids = []; this.attrs = {}; this.className = ''; this.on = {};
    this.hidden = false; this.value = ''; this.parent = null; this.props = {}; this.scrolled = 0; }
  get style() { const el = this; return { setProperty: (k, v) => { el.props[k] = v; } }; }
  get childElementCount() { return this.kids.filter(k => k instanceof El).length; }
  get children() { return this.kids.filter(k => k instanceof El); }
  get parentElement() { return this.parent; }
  set textContent(v) { this.kids = [new Text(v)]; }
  get textContent() { return this.kids.map(k => k.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, fn) { this.on[type] = fn; }
  append(...kids) { for (const k of kids) { if (k instanceof El) k.parent = this; this.kids.push(k); } }
  contains(other) { for (let el = other; el; el = el.parent) if (el === this) return true; return false; }
  focus() { document.activeElement = this; }
  scrollIntoView() { this.scrolled++; }
  click() { return this.on.click && this.on.click({ currentTarget: this }); }
  get classList() {
    const el = this, names = () => el.className.split(' ').filter(Boolean);
    const set = list => { el.className = [...new Set(list)].join(' '); };
    return { contains: c => names().includes(c), add: c => set([...names(), c]), remove: c => set(names().filter(x => x !== c)),
      toggle: (c, on = !names().includes(c)) => { set(on ? [...names(), c] : names().filter(x => x !== c)); return !!on; } };
  }
  all(test) { return this.kids.flatMap(k => (k instanceof El ? [...(test(k) ? [k] : []), ...k.all(test)] : [])); }
}
const document = { createElement: tag => new El(tag), createTextNode: t => new Text(t), activeElement: null };
const icon = name => h('i', { class: 'icon-' + name });
const replaceKids = (el, kids) => { el.kids = []; el.append(...h('div', null, kids).kids); };
const PAGE = {};
// An element by its selector (a new one the first time); with a root, the first element of that tag in it
const $ = (sel, root) => (root ? root.all(e => e.tag === sel)[0] || null : PAGE[sel] || (PAGE[sel] = new El(sel)));
const toasts = [];
const toast = message => { toasts.push(message); };
const toastError = toast; // a message about a problem: the same words, it only stays longer
"""


def page_code(*parts: str) -> str:
    return "\n".join([DOM, js_function("h"), *parts])


# The pieces of app.js that others need, read when a check runs
def links() -> list[str]:
    return [js_const("LINK_RE"), js_function("normalizeLink"), js_const("linksIn")]


def formatting() -> list[str]:
    return ["const nf = new Intl.NumberFormat('en-US');", js_const("cf"), js_const("isNum"), js_object("fmt"),
            js_const("oneDecimal"), js_const("METRIC_WORD")]


# ---------------------------------------------------------------- links

@needs_node
def test_the_page_reads_links_like_the_app_does():
    """Links sent between the tabs are written as the app writes a job's link (platforms.split_urls), so what
    Analytics knew about a post finds its transcript card, and a link in the Describe box isn't added twice."""
    texts = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "www.youtube.com/watch?v=dQw4w9WgXcQ.  and (https://youtu.be/dQw4w9WgXcQ),",
        "<https://www.tiktok.com/@nature.facts/video/7234567890123456789>\nreddit.com/r/AskReddit/!",
        "see instagram.com/reel/C0000000001/; then 'https://x.com/someone/status/1'",
        "no links here",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ\nhttps://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ]
    code = page_code(*links(), "function main(texts) { return texts.map(t => linksIn(t)); }")
    assert run_js(code, texts) == [split_urls(t) for t in texts]


# ---------------------------------------------------------------- one way between the tabs

@needs_node
def test_every_hand_over_goes_one_way():
    """sendLinks: the same links once each, written like the app writes them; Transcripts and Download start at once
    (up to 50); Describe gets them in its box (its own limit is 10, said there); Analytics opens the first."""
    code = page_code(*links(), js_const("MAX_LINKS"), """
        const calls = [];
        const showTab = name => calls.push(['tab', name]);
        const addToDescribe = (urls, options) => calls.push(['describe', urls, options]);
        const analyzeLink = url => calls.push(['analytics', url]);
        // keys: the form's button, which gets the keyboard if the app says no (see formError)
        const startTranscripts = async (urls, uploads, facts, keys) => { calls.push(['transcripts', urls, uploads, facts, keys.tag]); return true; };
        const startDownloads = async (urls, keys) => {
          calls.push(['download', urls, keys.tag]);
          if (urls.length >= 3) { keys.focus(); return false; }  // the app said no: formError puts the keyboard there
          return true;
        };
        const showNew = card => calls.push(['show', card.tag]);
        """, js_function("sendLinks"), """
        async function main(cases) {
          const out = [];
          for (const [tab, urls, options] of cases) {
            calls.length = 0; toasts.length = 0; document.activeElement = null;
            await sendLinks(tab, urls, options || undefined);
            if (document.activeElement) calls.push(['keyboard', document.activeElement.tag]);
            out.push({ calls: [...calls], toasts: [...toasts] });
          }
          return out;
        }""")
    a, b = "https://www.youtube.com/watch?v=aaaaaaaaaaa", "https://www.youtube.com/watch?v=bbbbbbbbbbb"
    facts = {a: {"metric": "views", "value": 10, "outlier": 2.5}}
    many = [f"https://www.youtube.com/watch?v=v{i:010d}" for i in range(51)]
    got = run_js(code, [
        ["transcripts", [a, "www.youtube.com/watch?v=aaaaaaaaaaa.", b], {"facts": facts}],
        ["download", [b]],
        ["download", many],
        ["transcripts", many[:50]],
        ["download", []],
        ["download", many[:3]],
        ["describe", many, {"lengths": {a: 60}, "skipped": 2}],
        ["analytics", ["https://www.tiktok.com/@nature.facts", b]],
    ])
    # The button pressed is in a hidden tab then: the first new card is shown, with the keyboard on it
    t_button, d_button = '#transcript-form button[type="submit"]', '#download-form button[type="submit"]'
    assert got[0] == {"calls": [["tab", "transcripts"], ["transcripts", [a, b], [], facts, t_button],
                                ["show", "#t-results > .card"]], "toasts": []}
    assert got[1] == {"calls": [["tab", "download"], ["download", [b], d_button], ["show", "#d-results > .card"]],
                      "toasts": []}
    assert got[2] == {"calls": [], "toasts": ["Select up to 50 posts at a time (you selected 51)."]}
    assert got[3]["calls"][-2:] == [["transcripts", many[:50], [], None, t_button], ["show", "#t-results > .card"]]
    assert got[4] == {"calls": [], "toasts": ["Tick at least one post first"]}
    # Not started (the form's red line says why): the keyboard goes to the form's button, next to that line
    assert got[5]["calls"] == [["tab", "download"], ["download", many[:3], d_button], ["keyboard", d_button]]
    assert got[6]["calls"] == [["describe", many, {"lengths": {a: 60}, "skipped": 2}]]  # Describe says its own limit
    assert got[7]["calls"] == [["analytics", "https://www.tiktok.com/@nature.facts"]]


@needs_node
def test_a_hand_over_puts_the_keyboard_on_the_new_card():
    """The button pressed is in a tab that is hidden now: the keyboard goes to the card of the job it started (the
    first, when there are several), and stays where it was when nothing started. Describe has its own (its button)."""
    code = page_code(*links(), js_const("MAX_LINKS"), js_function("focusCard"), js_function("showNew"), """
        const scrolled = [];
        const window = { scrollTo: () => scrolled.push('top'), innerHeight: 800, scrollY: 0 };
        let cardEnds = 500;  // where the first new card ends, from the top of the page
        El.prototype.getBoundingClientRect = function () { return { top: cardEnds - 150 - window.scrollY, bottom: cardEnds - window.scrollY }; };
        const showTab = () => {}, addToDescribe = () => {}, analyticsSite = () => {};
        let starts = true;
        // The app said no: formError puts the keyboard on the button it's given (the form's main one)
        const said = keys => { if (!starts) keys.focus(); return starts; };
        const startTranscripts = async (urls, uploads, facts, keys) => said(keys), startDownloads = async (urls, keys) => said(keys);
        const startAnalysis = async (url, keys) => said(keys);
        """, js_function("scrollPage"), js_function("sendLinks"), js_function("analyzeLink"), """
        async function main() {
          const out = [];
          const a = 'https://www.youtube.com/watch?v=aaaaaaaaaaa', channel = 'https://www.youtube.com/@curiousnature';
          for (const [ok, go, card, form, ends, scrollY] of [
              [true, () => sendLinks('transcripts', [a]), '#t-results > .card', '#transcript-form', 500, 0],
              [true, () => sendLinks('download', [a]), '#d-results > .card', '#download-form', 500, 2400],
              [true, () => sendLinks('analytics', [channel]), '#a-results > .card', '#analytics-form', 500, 0],
              [true, () => analyzeLink(channel), '#a-results > .card', '#analytics-form', 500, 0],
              // A phone: the form is taller than the window, so the new card is below it
              [true, () => sendLinks('transcripts', [a]), '#t-results > .card', '#transcript-form', 1191, 0],
              [true, () => analyzeLink(channel), '#a-results > .card', '#analytics-form', 950, 300],
              // The app said no: the keyboard goes next to the form's red line
              [false, () => sendLinks('transcripts', [a]), '#t-results > .card', '#transcript-form', 500, 0],
              [false, () => sendLinks('download', [a]), '#d-results > .card', '#download-form', 500, 0],
              [false, () => analyzeLink(channel), '#a-results > .card', '#analytics-form', 500, 0]]) {
            for (const k of Object.keys(PAGE)) delete PAGE[k];
            starts = ok; cardEnds = ends; window.scrollY = scrollY; scrolled.length = 0;
            const pressed = h('button');
            pressed.focus();
            await go();
            const button = $(form + ' button[type="submit"]');
            out.push({ focus: document.activeElement === $(card) ? 'card' : document.activeElement === pressed ? 'button'
              : document.activeElement === button ? 'form' : null,
              tabindex: $(card).getAttribute('tabindex'), top: scrolled.length, card: $(card).scrolled });
          }
          return out;
        }""")
    got = run_js(code, None)
    # The card shows with the top of the tab: the page goes to the top (its form shows too), the keyboard on the card
    assert got[:4] == [{"focus": "card", "tabindex": "-1", "top": 1, "card": 0}] * 4
    # Below the window from the top of the tab: the page goes to the card itself
    assert got[4:6] == [{"focus": "card", "tabindex": "-1", "top": 0, "card": 1}] * 2
    assert got[6:] == [{"focus": "form", "tabindex": None, "top": 0, "card": 0}] * 3
    # When the analysis is done its result takes the card's place: the keyboard goes along to it
    assert "const had = $('#a-results').contains(document.activeElement);" in js_function("renderPost")
    assert "if (had) focusCard(card);" in js_function("renderPost")
    assert "const had = $('#a-results').contains(document.activeElement);" in js_function("renderProfile")
    assert "if (had) focusCard(head);" in js_function("renderProfile")


def test_the_hand_overs_all_use_send_links_and_describe_only_starts_from_its_form():
    js = read("app.js")
    # The table's buttons, the next steps, a post's buttons and a profile link's error all go through sendLinks
    picked = js_function("sendPicked")
    assert "sendLinks('describe'" in picked and "sendLinks(tab, rows.map(link), { facts })" in picked
    assert "sendLinks(step, [r.url])" in js_function("nextSteps")
    assert "sendLinks('analytics', [r.author_url])" in js_function("nextSteps")
    assert "btn('Open in Analytics', () => sendLinks('analytics', [job.url])" in js_function("errorBox")
    post = js_function("renderPost")
    for step in ("sendLinks('transcripts', [r.url], { facts: postFacts(r) })", "sendLinks('describe', [r.url]",
                 "sendLinks('download', [r.url])"):
        assert step in post, step
    # A description is only asked for by the Describe form's button (and a failed one's Try again)
    starts = [m.start() for m in re.finditer(r"type: 'describe'", js)]
    assert len(starts) == 2
    assert js.rindex("$('#describe-form').addEventListener('submit'", 0, starts[0]) > js.rindex("\n  }", 0, starts[0])
    assert "retryDescribe" in js[js.rindex("\n  async function ", 0, starts[1]):starts[1]]
    for name in ("addToDescribe", "sendLinks", "sendPicked", "nextSteps"):
        assert "api.post" not in js_function(name), name


def test_transcripts_and_downloads_start_with_their_tabs_options_and_keep_the_box_until_they_did():
    for start, kind, options, form in (("startTranscripts", "transcript", "transcriptOptions", "t"),
                                       ("startDownloads", "download", "downloadOptions", "d")):
        code = js_function(start)
        assert f"const options = {options}();" in code
        assert f"await startJobs({{ type: '{kind}', urls" in code  # counted in the title while they run
        # A refusal is said under the tab's form (a hand-over that fails too), and a start that works clears it
        assert f"formError('{form}');\n      return true;" in code
        assert f"catch (err) {{ formError('{form}', err.message, {{ keys }}); return false; }}" in code
    js = read("app.js")
    # The forms take what started out of their box only once the jobs were made
    assert ("if (!await startTranscripts(text, files.map(f => f.id))) return false;\n      takeOut($('#t-urls'), text);\n"
            "      tUploader.clear(upTo);") in js
    assert "if (!await startDownloads(text)) return false;\n      takeOut($('#d-urls'), text);" in js
    # What Analytics knew goes with each card, and is kept for a reload
    transcripts = js_function("startTranscripts")
    assert "const known = (facts && facts[normalizeLink(job.url)]) || null;" in transcripts
    assert "remember(job.id, 'transcript', options, job.url, known);" in transcripts
    assert "addTranscriptCard(job, item.options, false, item.facts || null)" in js


# ---------------------------------------------------------------- Describe gets the links, never starts

def describe_code() -> str:
    return page_code(*links(), js_const("MAX_DESCRIBE"), js_const("isNum"), js_function("lengthWords"),
                     js_function("youtubeId"), js_const_block("PLATFORMS"), js_function("platformOf"),
                     js_function("videoKey"), """
    let waitingFiles = 0;
    const window = { innerHeight: 800, scrollY: 0 };
    const vUploader = { count: () => waitingFiles };
    const tabs = [], lines = [];
    const showTab = name => tabs.push(name);
    const formError = (...said) => lines.push(said);
    // A laptop's window: the form fits in it, with its button, over the message at the bottom
    El.prototype.getBoundingClientRect = function () { return { top: 100, bottom: 600, left: 0, right: 900 }; };
    const getComputedStyle = () => ({ scrollPaddingTop: '76px', bottom: '24px' });
    """, js_function("scrollPage"), js_function("addToDescribe"), js_function("showStart"), """
    function main(cases) {
      return cases.map(([box, files, urls, options]) => {
        for (const k of Object.keys(PAGE)) delete PAGE[k];
        toasts.length = 0; tabs.length = 0; lines.length = 0; document.activeElement = null; waitingFiles = files;
        $('#v-urls').value = box;
        const added = addToDescribe(urls, options || {});
        return { added, box: $('#v-urls').value, toast: toasts.join(' / '), tabs: [...tabs], lines: [...lines],
          focus: document.activeElement === $('#describe-form button[type="submit"]'), scrolled: $('#describe-form').scrolled };
      });
    }""")


@needs_node
def test_describe_gets_the_videos_in_its_box_and_says_so():
    v = [f"https://www.youtube.com/watch?v=v{i:010d}" for i in range(12)]
    lengths = {v[0]: 1500, v[1]: 1320, v[2]: 1200, v[3]: 900, v[4]: 600}  # 92 minutes
    got = run_js(describe_code(), [
        ["", 0, v[:5], {"lengths": lengths}],
        ["my notes\n" + v[0] + "  \n", 0, [v[0], v[1]], {"lengths": {v[0]: 60, v[1]: 90}}],
        [v[0] + "\n" + v[1], 0, [v[0], v[1]], None],
        [v[0], 0, [v[0]], None],
        ["", 0, [v[5]], {"lengths": {v[5]: 45}}],
        ["", 0, [v[5], v[6]], {"lengths": {v[5]: 45}}],
        ["", 0, [v[5]], {"skipped": 1}],
        ["", 0, [v[5], v[6]], {"skipped": 2}],
    ])
    check = "Check the AI and detail, then press Describe."
    assert got[0] == {"added": True, "box": "\n".join(v[:5]), "tabs": ["describe"], "focus": True, "scrolled": 1,
                      "toast": f"5 videos added to Describe video (1 h 32 min in total). {check}", "lines": [["v"]]}
    # The box changed: a red line from before ("Paste a link…") goes; when nothing was added, it stays as it was
    assert got[1]["lines"] == [["v"]] and got[2]["lines"] == [] and got[3]["lines"] == []
    assert got[1]["box"] == f"my notes\n{v[0]}\n{v[1]}"  # under what's there, without the link it has
    assert got[1]["toast"] == f"1 video added to Describe video (2 min long). 1 was there already. {check}"
    assert got[2]["box"] == v[0] + "\n" + v[1] and got[2]["toast"] == f"Those videos are already in Describe video. {check}"
    assert got[3]["toast"] == f"That video is already in Describe video. {check}" and got[3]["tabs"] == ["describe"]
    assert got[4]["toast"] == f"1 video added to Describe video (45 s long). {check}"
    assert got[5]["toast"] == f"2 videos added to Describe video. {check}"  # a length unknown: no total
    assert got[6]["toast"] == f"1 video added to Describe video. {check} Left out 1 post that isn't a video."
    assert got[7]["toast"] == f"2 videos added to Describe video. {check} Left out 2 posts that aren't videos."


@needs_node
def test_describe_knows_a_video_by_any_form_of_its_link():
    """A video is in the Describe box once, whatever form its link has there: YouTube's share link (youtu.be, with
    ?si=), Shorts, the phone site; TikTok, Instagram, Reddit and X links with sharing details after the ?. Other
    links count as the same only when they are."""
    watch = "https://www.youtube.com/watch?v=vid00000009"
    tiktok = "https://www.tiktok.com/@nature.facts/video/7234567890123456789"
    reel = "https://www.instagram.com/reel/C0000000001/"
    fb = "https://www.facebook.com/watch?v=1234567890123456"
    got = run_js(describe_code(), [
        ["https://youtu.be/vid00000009?si=Xy12AbCdEfGh", 0, [watch], None],
        ["https://www.youtube.com/shorts/vid00000009", 0, [watch], None],
        ["https://m.youtube.com/watch?v=vid00000009&t=42s", 0, [watch], None],
        [tiktok + "?is_from_webapp=1&sender_device=pc", 0, [tiktok], None],
        ["https://instagram.com/reel/C0000000001?igsh=MWQ1ZGUxMzBkMA==", 0, [reel], None],
        ["https://www.reddit.com/r/videos/comments/abc123/a_title/?utm_source=share", 0,
         ["https://www.reddit.com/r/videos/comments/abc123/a_title/"], None],
        [fb, 0, ["https://www.facebook.com/watch?v=1234567890123999"], None],  # two Facebook videos
        [fb, 0, ["https://www.facebook.com/watch?v=12345678901"], None],  # 11 digits aren't a YouTube video
        [reel, 0, ["https://www.instagram.com/reel/c0000000001/"], None],  # another post: the case matters
        ["https://example.com/clip?id=1", 0, ["https://example.com/clip?id=2"], None],
        ["", 0, [watch, "https://youtu.be/vid00000009"], None],  # once, however it was sent
    ])
    already = "That video is already in Describe video. Check the AI and detail, then press Describe."
    for one in got[:6]:
        assert one["toast"] == already and one["tabs"] == ["describe"], one
    assert got[0]["box"] == "https://youtu.be/vid00000009?si=Xy12AbCdEfGh"  # the box is left as it was
    for two in got[6:10]:
        assert two["box"].count("\n") == 1 and two["toast"].startswith("1 video added to Describe video."), two
    assert got[10]["box"] == watch


@needs_node
def test_describe_takes_up_to_10_videos_and_adds_nothing_past_that():
    v = [f"https://www.youtube.com/watch?v=v{i:010d}" for i in range(14)]
    eight = "\n".join(v[:8])
    got = run_js(describe_code(), [
        ["", 0, v, None],
        [eight, 1, v[8:10], None],
        ["\n".join(v[:10]), 0, [v[10]], None],
        [eight, 1, [v[8]], None],
        ["", 0, [], {"skipped": 3}],
        ["", 0, [], None],
        ["\n".join(v[:5]), 0, v[5:11], {"skipped": 6}],  # 12 ticked: 6 videos, 6 photos
        [eight, 2, [v[8]], {"skipped": 1}],
    ])
    assert got[0] == {"added": False, "box": "", "tabs": [], "focus": False, "scrolled": 0, "lines": [],
                      "toast": "Describe takes up to 10 videos at a time. You picked 14 videos: untick some first."}
    assert got[1]["toast"] == ("Describe takes up to 10 videos at a time and already has 9 waiting. You picked 2 videos: "
                               "untick some first.") and got[1]["box"] == eight  # the files chosen there count too
    assert got[2]["toast"] == ("Describe takes up to 10 videos at a time and already has 10 waiting. Describe or "
                               "remove some first.")
    assert got[3]["added"] and got[3]["box"] == eight + "\n" + v[8]  # 8 links + 1 file + 1 = 10: fits
    assert got[4] == {"added": False, "box": "", "tabs": [], "focus": False, "scrolled": 0, "lines": [],
                      "toast": "Left out 3 posts that aren't videos. Nothing was added to Describe video."}
    assert got[5]["toast"] == "Tick at least one post first" and got[5]["tabs"] == []
    assert got[6]["toast"] == ("Describe takes up to 10 videos at a time and already has 5 waiting. You picked 6 videos: "
                               "untick some first. The 6 posts that aren't videos don't count.") and not got[6]["added"]
    assert got[7]["toast"] == ("Describe takes up to 10 videos at a time and already has 10 waiting. Describe or remove "
                               "some first. The post that isn't a video doesn't count.")


@needs_node
def test_lengths_in_plain_words():
    code = page_code(js_function("lengthWords"), "function main(secs) { return secs.map(lengthWords); }")
    assert run_js(code, [45, 59.4, 90, 720, 3599, 3600, 5520, 7230]) == [
        "45 s", "59 s", "2 min", "12 min", "1 h", "1 h", "1 h 32 min", "2 h 1 min"]


def test_the_table_sends_videos_to_describe_and_numbers_to_transcripts():
    picked = js_function("sendPicked")
    assert "const videos = rows.filter(i => isVideoPost(r.items[i]));" in picked
    assert "skipped: rows.length - videos.length" in picked
    assert "lengths: Object.fromEntries(videos.map(i => [link(i), r.items[i].duration]))" in picked
    assert "const facts = tab === 'transcripts' ?" in picked
    assert js_const("VIDEO_TYPES") == "  const VIDEO_TYPES = ['video', 'short', 'live', 'reel'];"
    assert js_const("pickedRows") == ("  const pickedRows = (r, state) => sortedItems(r, state).filter(i => "
                                      "state.selected.has(i));")


# ---------------------------------------------------------------- what Analytics knew, on the transcript

@needs_node
def test_the_transcript_says_how_the_post_did():
    code = page_code(*formatting(), js_function("factsLine"), js_function("transcriptHeader"), """
        function main(cases) {
          return cases.map(([facts, r]) => ({ line: factsLine(facts), header: r ? transcriptHeader(r, facts) : null }));
        }""")
    sep7 = 1788782400  # Sep 7, 2026, noon UTC
    r = {"title": "Why cats knock things over", "url": "https://www.youtube.com/watch?v=vid00000009",
         "author": "Curious Nature", "platform_name": "YouTube", "duration": 1033, "stats": {"words": 2410, "wpm": 150},
         "source": "YouTube captions (added by the creator)"}
    got = run_js(code, [
        [{"metric": "views", "value": 293424, "outlier": 7.73, "timestamp": sep7, "approx": False, "group": "channel"}, r],
        [{"metric": "score", "value": 1200, "outlier": 3.04, "timestamp": sep7, "approx": True, "group": "subreddit"}, None],
        [{"metric": "views", "value": 3400000, "outlier": None, "timestamp": sep7, "group": None}, None],
        [{"metric": "likes", "value": None, "outlier": 12.4, "timestamp": None, "group": "profile"}, None],
        [None, r],
    ])
    assert got[0]["line"] == "293,424 views · 7.7× the channel's median · Sep 7, 2026"
    assert got[0]["header"].split("\n") == [
        r["title"], r["url"], "Curious Nature · YouTube · 17:13 · 2,410 words · 150 words a minute",
        "293,424 views · 7.7× the channel's median · Sep 7, 2026", "Source: YouTube captions (added by the creator)"]
    assert got[1]["line"] == "1,200 upvotes · 3.0× the subreddit's median · ≈ Sep 7, 2026"
    assert got[2]["line"] == "3,400,000 views · Sep 7, 2026"  # a single post: no median
    assert got[3]["line"] == "12× the profile's median"
    assert got[4]["line"] == "" and "\n\n" not in got[4]["header"] and len(got[4]["header"].split("\n")) == 4


def test_the_transcript_card_shows_the_outlier_chip():
    draw = js_function("drawTranscript")
    assert "class: 'chip out-chip'" in draw
    assert "title: `From Analytics: ${fmt.x(f.outlier).slice(0, -1)} times this ${f.group || 'channel'}'s median" in draw
    assert "' the median'" in draw
    assert "transcriptHeader(r, f)" in draw
    assert ".out-chip i {" in read("style.css")


# ---------------------------------------------------------------- next steps on the result cards

@needs_node
def test_the_next_steps_on_a_result_card():
    code = page_code(js_const_block("btn"), js_const("NEXT_STEPS"), """
        const sent = [];
        const sendLinks = (tab, urls) => sent.push([tab, urls]);
        """, js_function("nextSteps"), """
        function main(cases) {
          return cases.map(([r, steps]) => {
            sent.length = 0;
            const buttons = nextSteps(r, steps);
            buttons.forEach(b => b.click());
            return { labels: buttons.map(b => b.textContent), classes: [...new Set(buttons.map(b => b.className))],
              titles: buttons.map(b => b.getAttribute('title')).filter(Boolean), sent: [...sent] };
          });
        }""")
    yt = {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "platform": "youtube",
          "author_url": "https://www.youtube.com/@curiousnature"}
    tt = {"url": "https://www.tiktok.com/@nature.facts/video/1", "platform": "tiktok",
          "author_url": "https://www.tiktok.com/@nature.facts"}
    got = run_js(code, [
        [yt, ["describe", "download", "channel"]],
        [tt, ["download", "channel"]],
        [{**yt, "platform": "reddit", "author_url": "https://www.reddit.com/user/someone/"}, ["channel"]],
        [{**yt, "author_url": "javascript:alert(1)"}, ["transcripts", "channel"]],
        [{**yt, "platform": "facebook"}, ["channel"]],
    ])
    assert got[0] == {"labels": ["Describe", "Download", "Channel numbers"], "classes": ["btn small ghost"],
                      "titles": ["Open this channel in Analytics: every video, with its outliers"],
                      "sent": [["describe", [yt["url"]]], ["download", [yt["url"]]], ["analytics", [yt["author_url"]]]]}
    assert got[1]["labels"] == ["Download", "Profile numbers"]
    assert got[1]["titles"] == ["Open this profile in Analytics: every video, with its outliers"]
    assert got[2]["labels"] == []  # Analytics can't list a Reddit user's channel
    assert got[3]["labels"] == ["Get transcript"]  # not a web link: no button
    assert got[4]["labels"] == []


def test_next_steps_only_on_cards_made_from_a_link():
    js = read("app.js")
    assert "!entry.job.upload_id && r.url ? nextSteps(r, video ? ['describe', 'download', 'channel'] : ['channel'])" \
           in js_function("drawTranscript")
    assert "!entry.job.upload_id && r.platform !== 'upload' && r.url ? nextSteps(r, ['download', 'channel'])" in js
    assert "r.url && r.files.filter(f => f.kind !== 'image').length === 1 ? nextSteps(r, ['transcripts', 'describe'])" in js


@needs_node
def test_open_in_analytics_only_where_analytics_lists_the_profile():
    """A channel or profile link pasted where one video was needed: "Open in Analytics" opens it there, but only for
    the sites whose profiles Analytics can list (not a Facebook page or an X profile), never for a file or an
    analysis, and not after a cancel."""
    code = page_code(js_const_block("btn"), js_const_block("PLATFORMS"), js_function("platformOf"),
                     js_const("ANALYTICS_SITES"), js_const("startFile"), js_function("fileSafe"),
                     js_function("settingsTarget"), """
        let STATUS = null;
        const sent = [];
        const sendLinks = (tab, urls) => sent.push([tab, urls]);
        const copyText = () => {}, goToSetting = () => {}, setUpGroq = () => {}, transcribeEngine = () => 'local';
        """, js_function("fixButton"), js_function("errorBox"), """
        function main(jobs) {
          return jobs.map(job => {
            sent.length = 0;
            const open = errorBox(job, {}).all(e => e.tag === 'button' && e.textContent === 'Open in Analytics');
            open.forEach(b => b.click());
            return { open: open.length, sent: [...sent] };
          });
        }""")
    hint = ('Paste a link to one video or post. For many videos at once, open the channel in the Analytics tab, tick '
            'the videos you want and press "Transcribe selected".')
    job = {"kind": "transcript", "status": "error", "error": "That's a channel or profile link, not a single video.",
           "hint": hint}
    listed = ["https://www.youtube.com/@curiousnature", "https://www.tiktok.com/@nature.facts",
              "https://www.instagram.com/garden.notes/", "https://www.reddit.com/r/AskReddit/"]
    not_listed = ["https://www.facebook.com/gardenclub", "https://x.com/somebody"]
    got = run_js(code, [{**job, "url": u} for u in listed + not_listed] + [
        {**job, "url": listed[0], "kind": "analytics"}, {**job, "url": listed[0], "upload_id": "u1"},
        {**job, "url": listed[0], "status": "cancelled"}, {**job, "url": listed[0], "hint": "Check the link."}])
    for url, one in zip(listed, got):
        assert one == {"open": 1, "sent": [["analytics", [url]]]}, url
    assert [one["open"] for one in got[len(listed):]] == [0] * 6


def test_profile_links_point_to_analytics_only_where_it_lists_them(tmp_path):
    """The app's own words for a channel or profile link in Transcripts or Describe: "use the Analytics tab" only
    where Analytics can list the profile (which the page's "Open in Analytics" goes by too)."""
    from conftest import FakeJob
    from toolkit import describe, transcripts
    from toolkit.errors import ToolkitError

    for url, listed in [("https://www.youtube.com/@curiousnature", True), ("https://www.tiktok.com/@nature.facts", True),
                        ("https://www.instagram.com/garden.notes/", True), ("https://www.reddit.com/r/AskReddit/", True),
                        ("https://www.facebook.com/gardenclub", False), ("https://x.com/somebody", False)]:
        with pytest.raises(ToolkitError) as transcript:
            transcripts.run(FakeJob(url))
        with pytest.raises(ToolkitError) as description:
            describe._download(FakeJob(url), url, str(tmp_path), "en", False)
        for caught in (transcript, description):
            assert str(caught.value) == "That's a channel or profile link, not a single video.", url
            assert ("Analytics tab" in caught.value.hint) is listed, (url, caught.value.hint)
            assert caught.value.hint.startswith("Paste a link to one video"), url


# ---------------------------------------------------------------- tiles, chart and table

@needs_node
def test_tiles_sit_in_even_rows():
    """Wide: up to 4 in one row, more in two rows. A narrower window (561-900 px): at most 4 a row, as few rows as
    can be, and a last row short by half or more (10 → 4 + 4 + 2) shares out the whole width (2 places each), so
    every row is as wide as the others. Phones: 2 a row."""
    code = page_code(js_function("evenTiles"), """
        function main(counts) {
          return counts.map(n => { const g = h('div', null, Array.from({ length: n }, () => h('div'))); evenTiles(g);
            evenTiles(g); // drawn again: the same
            return [Number(g.props['--cols']), Number(g.props['--cols-narrow']), Number(g.props['--tail-span']),
              g.children.map((t, i) => (t.classList.contains('tail') ? i : null)).filter(i => i != null)]; });
        }""")
    counts = list(range(1, 15))
    got = dict(zip(counts, run_js(code, counts)))
    assert got[4][:2] == [4, 4] and got[6][:2] == [3, 3] and got[7][:2] == [4, 4] and got[8][:2] == [4, 4]
    assert got[9] == [5, 3, 1, []]  # NexLev's nine tiles: 3 + 3 + 3
    assert got[10] == [5, 4, 2, [8, 9]]  # a post's ten numbers: 4 + 4, then 2 that take 2 places each
    assert got[13] == [7, 4, 4, [12]]

    def rows(n, cols):
        return [min(cols, n - i) for i in range(0, n, cols)]

    for n, (wide, narrow, span, tails) in got.items():
        r = rows(n, wide)
        assert all(c == r[0] for c in r[:-1]) and r[0] - r[-1] <= 1, (n, wide, r)
        r = rows(n, narrow)
        places = r[:-1] + [r[-1] * span]  # the places each row fills
        assert all(c == r[0] for c in r[:-1]) and (r[0] - r[-1] <= 1 or places[-1] == narrow), (n, narrow, r, span)
        assert len(tails) == (r[-1] if span > 1 else 0) and tails == list(range(n - len(tails), n)), (n, tails)
        assert wide <= 7 and narrow <= 4, (n, wide, narrow)
    css = read("style.css")
    assert ".tiles, .metrics { display: grid; grid-template-columns: repeat(var(--cols, 4), minmax(0, 1fr)); gap: 10px; }" in css
    narrow = re.search(r"/\* A narrower window: at most 4 tiles a row[^*]*\*/\n@media \(max-width: 900px\) \{(.*?)\n\}", css, re.S).group(1)
    assert ".tiles, .metrics { grid-template-columns: repeat(var(--cols-narrow, 4), minmax(0, 1fr)); }" in narrow
    assert ".tiles > .tile.tail, .metrics > .tile.tail { grid-column: span var(--tail-span, 1); }" in narrow
    phone = re.search(r"/\* Phones: number tiles two a row[^*]*\*/\n@media \(max-width: 560px\) \{(.*?)\n\}", css, re.S).group(1)
    assert ".tiles, .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }" in phone
    assert ".tiles > .tile.tail, .metrics > .tile.tail { grid-column: auto; }" in phone
    assert phone.index("grid-column: auto;") < phone.index("grid-column: 1 / -1;")  # an odd last one still spans
    assert ".tiles > .tile:last-child:nth-child(odd), .metrics > .tile:last-child:nth-child(odd) { grid-column: 1 / -1; }" in phone
    assert "evenTiles(h('div', { class: 'metrics' }" in js_function("renderPost")
    assert "evenTiles(h('div', { class: 'tiles' }" in js_function("renderProfile")


def test_the_outliers_tile_comes_first():
    profile = js_function("renderProfile")
    tiles = profile[profile.index("const tiles = evenTiles(h('div', { class: 'tiles' },"):]
    assert tiles.split("\n")[1].strip() == "outliers,"
    assert "h('i', { class: 'key-mark', 'aria-hidden': 'true' }), 'Outliers'" in profile
    assert "`posts with 2× the median ${word} or more`" in profile and "`no post got 2× the median ${word} yet`" in profile
    assert "btn('Select them', () => {" in profile and "state.selected = outlierRows(r);" in profile
    assert "scrollPage(tableCard);" in profile  # smooth, unless the computer asks for less motion
    assert "$('[data-focus=\"transcribe\"]', tableCard)?.focus({ preventScroll: true });" in profile
    css = read("style.css")
    assert ".tile.key { box-shadow: inset 3px 0 0 var(--accent); }" in css
    assert re.search(r"\.tile \.key-mark \{[^}]*width: 10px; height: 10px;[^}]*background: var\(--accent\)", css)
    assert re.search(r"\.tile \.value\.text \{ font-size: 17px;", css)
    # One rule for the blue bars, the tile, the legend and both Select buttons
    assert js_const("outlierRows").count("isOutlier(it, r.metric, r.summary.median)") == 1
    assert "isOutlier(d, metric, median) ? 'b-out' : 'b-norm'" in js_function("drawChart")


def test_the_chart_labels_the_three_biggest_outliers():
    chart = js_function("drawChart")
    assert "const m = { t: 24, r: 84, b: 28, l: 52 };" in chart
    assert "class: 'out-label'" in chart and "'aria-hidden': 'true'" in chart and "fmt.x(d.outlier)" in chart
    assert "placed.length >= 3" in chart and "Math.abs(x - cx) < 40" in chart
    assert "Math.round(y(d[metric])) - 6" in chart
    profile = js_function("renderProfile")
    assert "`2× the median or more (${outCount === 1 ? '1 post' : fmt.int(outCount) + ' posts'})`" in profile
    assert ("'The number over a bar is how many times the median it got. ' : '') + 'Click a bar to open the post.'"
            in profile)
    css = read("style.css")
    assert ".chart text.out-label { fill: var(--text); font-weight: 600; }" in css
    assert ".chart-caption { margin: 0; font-size: 13px; color: var(--text-2); }" in css


def test_vs_median_comes_right_after_the_date_in_the_table_only():
    table = js_function("drawTable")
    assert ("const cols = [...r.columns.filter(c => c.key === 'outlier'), ...r.columns.filter(c => c.key !== "
            "'outlier')];") in table
    assert "header('Post', 'title', false), header('Date', 'timestamp', false),\n      cols.map(" in table
    assert "const cols = r.columns;" in js_function("toCSV")  # the files keep their order
    css = read("style.css")
    narrow = re.search(r"@media \(max-width: 900px\) \{(.*?)\n\}", css, re.S).group(1)
    assert "table.data .thumb-col, table.data .type:not(.pinned) { display: none; }" in narrow
    assert "table.data td.title-cell { min-width: 200px; }" in narrow


@needs_node
def test_the_tables_edge_fades_over_the_table_not_its_scrollbars():
    """While the table can scroll sideways its right edge fades: a shade over the table that stops short of the
    scrollbars, which show at all times on Windows (a mask on the scroll box would fade them too)."""
    code = page_code(js_function("tableEdge"), """
        function main(cases) {
          return cases.map(c => {
            const wrap = h('div', { class: 'table-wrap' });
            const box = h('div', { class: 'table-box' }, wrap);
            Object.assign(wrap, c);
            tableEdge(wrap);
            return { wrap: wrap.className, box: box.className, props: box.props };
          });
        }""")
    bars = {"offsetWidth": 700, "clientWidth": 685, "offsetHeight": 640, "clientHeight": 625, "scrollWidth": 1200}
    got = run_js(code, [{**bars, "scrollLeft": 0}, {**bars, "scrollLeft": 515},
                        {"offsetWidth": 700, "clientWidth": 700, "offsetHeight": 300, "clientHeight": 300,
                         "scrollWidth": 700, "scrollLeft": 0}])
    assert got[0] == {"wrap": "table-wrap more", "box": "table-box more", "props": {"--bar-w": "15px", "--bar-h": "15px"}}
    assert got[1]["wrap"] == "table-wrap" and got[1]["box"] == "table-box"  # at the right end: no fade
    assert got[2] == {"wrap": "table-wrap", "box": "table-box", "props": {"--bar-w": "0px", "--bar-h": "0px"}}
    css = read("style.css")
    assert "mask-image" not in css
    fade = re.search(r"\.table-box::after \{([^}]*)\}", css).group(1)
    for rule in ("position: absolute;", "right: var(--bar-w, 0px);", "bottom: var(--bar-h, 0px);", "pointer-events: none;",
                 "background: linear-gradient(to right, transparent, var(--surface));", "opacity: 0;"):
        assert rule in fade, rule
    assert ".table-box { position: relative; min-width: 0; }" in css and ".table-box.more::after { opacity: 1; }" in css
    table = js_function("drawTable")
    assert "h('div', { class: 'table-box' }, wrap)" in table and "tableEdge(wrap);" in table


def test_the_count_and_the_buttons_follow_the_ticks():
    table = js_function("drawTable")
    for words in ("`${num} of ${fmt.int(all)} selected`", "`${all} posts`", "count.className = n ? 'sel-count' : 'muted small';",
                  "`With the ${num} selected ${n === 1 ? 'post' : 'posts'}:`", "'Tick posts in the table, then:'",
                  "`Transcribe ${num} selected`", "'Transcribe selected'", "transcribe.classList.toggle('primary', n > 0);",
                  "`Get ${num} selected ${n === 1 ? 'post' : 'posts'} as text`", "'Get selected posts as text'",
                  "`Describe ${num} selected`", "'Describe selected'", "`Download ${num} selected`", "'Download selected'",
                  "r.items.some(isVideoPost) ? btn('Describe selected'", "btn('Copy titles', () => copyTitles(r, state)",
                  "h('tr', { class: box.checked ? 'sel' : null }", "row.classList.toggle('sel', box.checked);"):
        assert words in table, words
    css = read("style.css")
    assert ".sel-count { font-size: 14px; font-weight: 600; color: var(--text); }" in css
    assert "table.data tr.sel > td { background: var(--accent-wash); }" in css
    assert "table.data tr.sel > td:first-child { box-shadow: inset 3px 0 0 var(--accent); }" in css
    # The tick's wash comes after the hover's, so a ticked row stays blue under the pointer
    assert css.index("table.data tr.sel > td {") > css.index("table.data tr:hover td")


@needs_node
def test_copy_titles():
    code = page_code(*formatting(), js_function("sortedItems"), js_const("pickedRows"), """
        const copied = [];
        const copyText = (text, message) => copied.push([text, message]);
        """, js_function("copyTitles"), """
        function main(cases) {
          return cases.map(([r, sort, selected]) => {
            copied.length = 0;
            copyTitles(r, { sort, dir: -1, selected: new Set(selected) });
            return copied[0] ? { lines: copied[0][0].split('\\n'), message: copied[0][1] } : null;
          });
        }""")
    sep7, sep1 = 1788782400, 1788264000
    items = [{"title": "B  post", "views": 100, "outlier": 1, "timestamp": sep1, "url": "https://youtu.be/b"},
             {"title": "", "views": 293424, "outlier": 7.73, "timestamp": sep7, "url": "https://youtu.be/a"},
             {"title": "Line\nbreak", "views": None, "outlier": None, "timestamp": None, "url": "https://youtu.be/c"}]
    yt = {"metric": "views", "items": items}
    rd = {"metric": "score", "items": [{"title": "Q", "score": 5000, "outlier": 2.5, "timestamp": sep7, "approx_date": True,
                                        "url": "https://www.reddit.com/r/x/comments/1/q/"}]}
    got = run_js(code, [[yt, "views", [0, 1]], [yt, "views", []], [yt, "views", [2]], [rd, "score", [0]], [{"metric": "views", "items": []}, None, []]])
    assert got[0] == {"lines": ["(no caption) — 293,424 views · 7.7× the median · Sep 7, 2026 — https://youtu.be/a",
                                "B post — 100 views · 1.0× the median · Sep 1, 2026 — https://youtu.be/b"],
                      "message": "Copied 2 titles with their views and links."}
    assert got[1]["message"] == "Copied all 3 titles with their views and links." and got[1]["lines"][2] == "Line break — https://youtu.be/c"
    assert got[2] == {"lines": ["Line break — https://youtu.be/c"], "message": "Copied 1 title with its views and link."}
    assert got[3] == {"lines": ["Q — 5,000 upvotes · 2.5× the median · ≈ Sep 7, 2026 — https://www.reddit.com/r/x/comments/1/q/"],
                      "message": "Copied 1 title with its upvotes and link."}
    assert got[4] is None


# ---------------------------------------------------------------- the link's site and its options

def test_only_the_links_own_options_show():
    page = read("index.html")
    form = page[page.index('<form class="card analytics-form" id="analytics-form">'):page.index("</form>", page.index('id="analytics-form"'))]
    assert 'id="a-url" spellcheck="false" aria-describedby="a-site"' in form
    assert '<div class="site-line" id="a-site"></div>' in form
    assert len(re.findall(r'data-site="youtube" hidden', form)) == 2 and len(re.findall(r'data-site="reddit" hidden', form)) == 1
    assert ('<span class="hint" id="a-deep-hint">Opens each video (up to 100) for exact likes, comments and dates. '
            'Slower.</span>') in form
    assert 'aria-describedby="a-deep-hint"' in form
    site = js_function("analyticsSite")
    assert "for (const el of $$('#analytics-form [data-site]')) el.hidden = el.dataset.site !== key;" in site
    assert js_const("SITE_LINKS").startswith("  const SITE_LINKS = { youtube: 'YouTube link', reddit: 'Reddit link', "
                                             "tiktok: 'TikTok link', instagram: 'Instagram link'")
    js = read("app.js")
    assert "$('#a-url').addEventListener('input', analyticsSite);" in js
    # After a reload the form shows the analysis that is shown: its link, its options, its site
    assert "fillAnalyticsForm(job.url, item.options); startAnalytics(job, item.options);" in js
    fill = js_function("fillAnalyticsForm")
    for option in ("pick('#a-limit', o.limit);", "pick('#a-tab', o.youtube_tab);", "pick('#a-rsort', o.reddit_sort);",
                   "pick('#a-rtime', o.reddit_time);", "analyticsSite();"):
        assert option in fill, option


# ---------------------------------------------------------------- NexLev numbers

def nexlev_answer() -> list[str]:
    return [*formatting(), js_const_block("btn"), js_function("tile"), js_function("evenTiles"), js_const_block("usd"),
            js_function("ageWords"), js_function("countryName"), js_const("plainWords"), js_function("nexlevAnswer")]


@needs_node
def test_the_channel_id_the_page_sends_is_one_the_app_takes():
    """youtubeChannelId finds the id where the app's route looks for it (nexlev_api._channels_of), and never for a
    playlist, a post or another site: the page never offers the button where the app would say no."""
    code = page_code(js_function("youtubeChannelId"),
                     "function main(cases) { return cases.map(([r, url]) => youtubeChannelId(r, url)); }")
    channel = f"https://www.youtube.com/channel/{CHANNEL_ID}"
    yt = {"kind": "profile", "platform": "youtube"}
    cases = [
        [{**yt, "profile": {"url": channel}}, "https://www.youtube.com/@curiousnature"],
        [{**yt, "profile": {"url": "https://www.youtube.com/@curiousnature"}}, channel + "/videos"],
        [{**yt, "profile": {"url": "https://www.youtube.com/@curiousnature", "channel_id": CHANNEL_ID}}, "https://www.youtube.com/@x"],
        [{**yt, "channel_id": CHANNEL_ID, "profile": {}}, "https://www.youtube.com/@x"],
        [{**yt, "profile": {"url": "https://www.youtube.com/@curiousnature"}}, "https://www.youtube.com/@curiousnature"],
        [{**yt, "profile": {"url": channel, "subtitle": "Playlist by Sample"}}, "https://www.youtube.com/playlist?list=PL1"],
        [{**yt, "profile": {"url": channel}}, "https://www.youtube.com/playlist?list=PLx"],
        [{"kind": "profile", "platform": "tiktok", "profile": {"url": channel}}, channel],
        [{"kind": "post", "platform": "youtube", "profile": {"url": channel}}, channel],
        [{**yt, "profile": {"url": "https://www.youtube.com/channel/UCshort"}}, ""],
        [{**yt, "profile": {"url": "https://www.youtube.com/channel/uc" + CHANNEL_ID[2:]}}, ""],
        [{**yt, "profile": {"url": channel + "x"}}, ""],
        [{**yt, "profile": {"id": "not an id", "url": "HTTPS://WWW.YOUTUBE.COM/channel/" + CHANNEL_ID}}, ""],
    ]
    got = run_js(code, cases)
    assert got == [CHANNEL_ID] * 4 + [None] * 8 + [CHANNEL_ID]
    for (result, url), found in zip(cases, got):
        if found:  # the app's route takes it: the same channel, a YouTube channel's finished analysis, no playlist
            assert found in nexlev_api._channels_of(url, result) and not nexlev_api._is_playlist(url)


@needs_node
def test_nexlevs_numbers_as_tiles_and_its_words_as_plain_text():
    code = page_code(*nexlev_answer(), """
        function main(answers) {
          return answers.map(n => {
            const [head, body] = nexlevAnswer(n);
            return { head: head.kids.filter(k => k instanceof El).map(k => [k.className, k.textContent]),
              tiles: body.className.includes('nexlev-tiles') ? body.kids.map(t => t.kids.map(k => [k.className, k.textContent])) : null,
              cols: body.props, cls: body.className, text: body.textContent, elements: body.childElementCount };
          });
        }""")
    fields = {"monthly_revenue": 12450.5, "rpm": 4.37, "outlier_score": 2.4, "monetized": True, "avg_monthly_uploads": 8.5,
              "avg_video_length_seconds": 754, "country": "US", "categories": ["Education", " Science & Technology ", 3, ""],
              "channel_age_days": 1461}
    got = run_js(code, [
        {"fields": fields, "text": "Channel analytics for Deep Sea Stories.", "fetched": "2026-12-09T20:45:12Z"},
        {"fields": {"monthly_revenue": 0, "monetized": False, "rpm": "4.37", "country": "  ", "channel_age_days": 20}, "text": ""},
        {"fields": {}, "text": "## Deep Sea Stories\n\nIt **earns** $12,450 & more <img src=x onerror=alert(1)> `fast`",
         "fetched": "2026-12-09T20:45:12Z"},
        {"fields": {}, "text": "  ", "fetched": "not a date"},
    ])
    assert got[0]["head"] == [["nexlev-mark", "NexLev estimate"], ["muted small", "Asked on Dec 9, 2026"]]
    assert got[0]["tiles"] == [
        [["label", "Monthly revenue"], ["value", "$12,451"], ["sub", "from YouTube ads"]],
        [["label", "RPM"], ["value", "$4.37"], ["sub", "earned per 1,000 views"]],
        [["label", "Outlier score"], ["value", "2.4"], ["sub", "compared with channels like it"]],
        [["label", "Monetized"], ["value", "Yes"]],
        [["label", "Uploads a month"], ["value", "8.5"], ["sub", "on average"]],
        [["label", "Average video length"], ["value", "12:34"]],
        [["label", "Country"], ["value text", "United States"]],
        [["label", "Categories"], ["value text", "Education, Science & Technology"]],
        [["label", "Channel age"], ["value", "4 years"], ["sub", "since Dec 2022"]],
    ]
    assert got[0]["cls"] == "tiles nexlev-tiles" and got[0]["cols"] == {"--cols": "5", "--cols-narrow": "3", "--tail-span": "1"}
    # Only what NexLev gave, as it gave it: $0 and No are answers; "4.37" in words and a blank country aren't
    assert got[1]["head"] == [["nexlev-mark", "NexLev estimate"]]
    assert got[1]["tiles"] == [[["label", "Monthly revenue"], ["value", "$0"], ["sub", "from YouTube ads"]],
                               [["label", "Monetized"], ["value", "No"]], [["label", "Channel age"], ["value", "20 days"]]]
    # NexLev's own words: plain text (never markup), without its formatting marks
    assert got[2]["cls"] == "nexlev-text" and got[2]["elements"] == 0
    assert got[2]["text"] == "Deep Sea Stories\n\nIt earns $12,450 & more <img src=x onerror=alert(1)> fast"
    assert got[3]["cls"] == "muted small" and got[3]["text"] == "NexLev didn't send any numbers for this channel."
    assert got[3]["head"] == [["nexlev-mark", "NexLev estimate"]]


def nexlev_part() -> list[str]:
    stand_ins = """
        let STATUS = null, NEXLEV = null, lastAnalytics = null, nexlevParts = 0;
        const went = [];
        const goToSetting = target => went.push(target);
        const transcribeEngine = () => 'local';
        const setUpGroq = () => {};
        const askNexlev = () => {};
        """
    return [*nexlev_answer(), js_function("youtubeChannelId"), js_function("nexlevNeedsSignIn"), js_const("NEXLEV_CARD"),
            stand_ins, js_const("startFile"), js_function("fileSafe"), js_function("cardResult"),
            js_function("settingsTarget"), js_function("fixButton"), js_const("nexlevConnected"), js_function("nexlevPart"),
            js_function("drawNexlevNumbers")]


CHANNEL_RESULT = {"kind": "profile", "platform": "youtube", "profile": {"url": f"https://www.youtube.com/channel/{CHANNEL_ID}"}}
ENDED = "NexLev ended your sign-in. Open Settings > NexLev and press Connect NexLev."


@needs_node
def test_the_nexlev_part_in_each_state():
    code = page_code(*nexlev_part(), """
        function main(cases) {
          return cases.map(c => {
            STATUS = c.status; NEXLEV = c.nexlev || null; went.length = 0;
            lastAnalytics = { result: c.result, id: c.id, url: c.url || '', nex: nexlevPart(), nexBusy: !!c.busy,
              nexError: c.error || null, nexSignIn: !!c.signIn };
            document.activeElement = null;
            if (c.focus) lastAnalytics.nex.button.focus();
            drawNexlevNumbers();
            const { box, ask, again, answer, button, result } = lastAnalytics.nex;
            const settings = again.all(e => e.tag === 'button')[0];
            const focus = document.activeElement === answer ? 'answer' : document.activeElement === settings ? 'again'
              : document.activeElement === button ? 'button' : null;
            const fix = result.all(e => e.tag === 'button')[0];
            if (fix) fix.click();
            if (!again.hidden) settings.click();
            const cost = ask.kids.find(k => k.tag === 'p');
            const againText = again.kids.find(k => k.tag === 'span');
            return { box: !box.hidden, ask: !ask.hidden, again: !again.hidden ? again.textContent : null,
              askText: ask.kids.filter(k => k.tag === 'p').map(p => p.textContent), button: button.textContent,
              busy: button.getAttribute('aria-disabled'), result: result.textContent, resultClass: result.className,
              answer: answer.textContent, went: [...went], focus,
              described: !!cost.getAttribute('id') && button.getAttribute('aria-describedby') === cost.getAttribute('id'),
              live: result.getAttribute('aria-live'),
              againDescribed: !!againText.getAttribute('id') && settings.getAttribute('aria-describedby') === againText.getAttribute('id') };
          });
        }""")
    on = {"nexlev": {"connected": True, "account": "sam@example.com", "needs_sign_in": False}}
    saved = {"fields": {"rpm": 4.37}, "text": "", "fetched": "2026-12-09T20:45:12Z"}
    got = run_js(code, [
        {"status": {"nexlev": {"connected": False, "account": None, "needs_sign_in": False}}, "result": CHANNEL_RESULT, "id": "j1"},
        {"status": on, "result": CHANNEL_RESULT, "id": "j1"},
        {"status": on, "result": CHANNEL_RESULT, "id": "j1", "busy": True},
        {"status": on, "result": CHANNEL_RESULT, "id": "j1",
         "error": "NexLev didn't accept your sign-in. Open Settings > NexLev and press Connect NexLev again."},
        {"status": on, "result": CHANNEL_RESULT, "id": "j1", "error": "You've used up your NexLev allowance for now."},
        {"status": {"nexlev": {**on["nexlev"], "needs_sign_in": True}}, "result": CHANNEL_RESULT, "id": "j1"},
        {"status": {"nexlev": {"connected": True, "account": "sam@example.com"}}, "nexlev": {"connected": True, "needs_sign_in": True},
         "result": CHANNEL_RESULT, "id": "j1"},
        {"status": on, "result": {**CHANNEL_RESULT, "nexlev": saved}, "id": "j1", "focus": True},
        {"status": on, "result": {**CHANNEL_RESULT, "platform": "tiktok"}, "id": "j1"},
        {"status": on, "result": CHANNEL_RESULT, "id": None},
        {"status": {"nexlev": {"connected": False}}, "result": CHANNEL_RESULT, "id": "j1", "busy": True},
        {"status": None, "nexlev": None, "result": {**CHANNEL_RESULT, "nexlev": saved}, "id": "j1"},
        # The press was told to connect again (409) and NexLev ended the sign-in, so it shows as not connected
        {"status": {"nexlev": {"connected": False, "account": None, "needs_sign_in": False}}, "result": CHANNEL_RESULT,
         "id": "j1", "signIn": True, "focus": True, "error": ENDED},
        # ... or turned it down (connected, needs a new sign-in)
        {"status": {"nexlev": {**on["nexlev"], "needs_sign_in": True}}, "result": CHANNEL_RESULT, "id": "j1",
         "signIn": True, "focus": True, "error": "NexLev didn't accept your sign-in. Open Settings > NexLev and press Connect NexLev again."},
        # NexLev was connected again since: the button is back, without the old message
        {"status": on, "result": CHANNEL_RESULT, "id": "j1", "signIn": True, "error": ENDED},
    ])
    card = {"card": "#s-nexlev", "focus": ["#s-nexlev-again", "#s-nexlev-connect"]}
    assert got[0]["box"] is False  # not connected: nothing at all
    assert got[1] == {"box": True, "ask": True, "again": None, "askText": ["Uses one NexLev channel lookup (Free accounts get 2 a day)."],
                      "button": "NexLev numbers", "busy": None, "result": "", "resultClass": "card-result", "answer": "",
                      "went": [], "focus": None, "described": True, "live": "polite", "againDescribed": True}
    assert got[2]["busy"] == "true" and got[2]["result"] == "Asking NexLev… This can take a minute or two."
    assert got[2]["resultClass"] == "card-result wait"
    assert got[3]["resultClass"] == "card-result bad" and got[3]["went"] == [card]
    assert got[3]["result"].endswith("press Connect NexLev again. Open Settings")
    assert got[4]["result"] == "You've used up your NexLev allowance for now." and got[4]["went"] == []
    for needs in (got[5], got[6]):  # from the status, or from the NexLev card's own status
        assert needs["ask"] is False and needs["again"] == "NexLev needs you to connect again: Settings → NexLevOpen Settings"
        assert needs["went"] == [card]
    assert got[7]["ask"] is False and got[7]["box"] and got[7]["answer"].startswith("NexLev estimate")
    assert got[7]["focus"] == "answer"  # the button that had the focus went: the answer takes it
    assert got[8]["box"] is False and got[9]["box"] is False
    assert got[10]["ask"] and got[10]["busy"] == "true"  # on its way, even if NexLev was disconnected meanwhile
    assert got[11]["box"] and got[11]["answer"].startswith("NexLev estimate")  # the numbers stay, connected or not
    for told in (got[12], got[13]):  # the part stays, says to connect again, and the keyboard goes to its button
        assert told["box"] and told["ask"] is False and told["went"] == [card] and told["focus"] == "again"
        assert told["again"] == "NexLev needs you to connect again: Settings → NexLevOpen Settings"
    assert got[14]["ask"] and got[14]["again"] is None and got[14]["result"] == "" and got[14]["went"] == []


@needs_node
def test_nexlev_is_asked_once_at_a_time_and_only_when_pressed():
    code = page_code(js_function("youtubeChannelId"), """
        let lastAnalytics = null;
        const waiting = [];
        const posted = [], status = [], offline = [], order = [];
        let draws = 0;
        const drawNexlevNumbers = () => { draws++; order.push('draw'); };
        const loadStatus = () => { status.push(1); order.push('status asked');
          return new Promise(done => setTimeout(() => { order.push('status read'); done(); }, 5)); };
        const setOnline = on => offline.push(on);
        const api = { post: (path, body) => { posted.push([path, body]); return new Promise((ok, fail) => waiting.push({ ok, fail })); } };
        """, js_function("askNexlev"), """
        async function main(c) {
          const out = [];
          for (const [how, value] of c.cases) {
            posted.length = 0; status.length = 0; offline.length = 0; order.length = 0; draws = 0;
            lastAnalytics = { result: JSON.parse(JSON.stringify(c.result)), id: 'job-1', url: '', nexBusy: false, nexError: null };
            const first = askNexlev();
            const busy = lastAnalytics.nexBusy;
            const second = askNexlev(); // a second press while NexLev is being asked
            for (const w of waiting.splice(0)) {
              if (how === 'ok') w.ok(value);
              else { const e = new Error(value); if (how === 'offline') e.offline = true; if (how === '409') e.status = 409; w.fail(e); }
            }
            await Promise.all([first, second]);
            out.push({ posted: [...posted], busy, after: lastAnalytics.nexBusy, saved: lastAnalytics.result.nexlev || null,
              error: lastAnalytics.nexError, status: status.length, offline: [...offline], draws,
              signIn: lastAnalytics.nexSignIn, order: [...order] });
          }
          lastAnalytics = { result: { kind: 'profile', platform: 'tiktok', profile: {} }, id: 'job-2', url: '', nexBusy: false };
          posted.length = 0;
          await askNexlev();
          out.push(posted.length);
          return out;
        }""")
    answer = {"fields": {"rpm": 4.37}, "text": "", "fetched": "2026-12-09T20:45:12Z"}
    got = run_js(code, {"result": CHANNEL_RESULT, "cases": [["ok", answer], ["fail", "Your NexLev plan doesn't include this."],
                                                             ["offline", "Social Toolkit isn't running."], ["409", ENDED]]})
    sent = [["/api/nexlev/channel", {"channel_id": CHANNEL_ID, "job_id": "job-1"}]]
    assert got[0] == {"posted": sent, "busy": True, "after": False, "saved": answer, "error": None, "status": 0,
                      "offline": [], "draws": 2, "signIn": False, "order": ["draw", "draw"]}
    assert got[1]["posted"] == sent and got[1]["saved"] is None and got[1]["status"] == 1
    assert got[1]["error"] == "Your NexLev plan doesn't include this." and got[1]["signIn"] is False
    assert got[2]["offline"] == [False] and got[2]["status"] == 0
    # Told to connect again: the part says so, drawn once the status is read again (NexLev may show as not connected)
    assert got[3]["error"] == ENDED and got[3]["signIn"] is True and got[3]["saved"] is None
    assert got[3]["order"] == ["draw", "status asked", "status read", "draw"]
    assert got[4] == 0  # not a YouTube channel: nothing is asked


@needs_node
def test_a_refused_request_carries_its_status():
    code = page_code("const stoppedHelp = () => 'The app has stopped.';", """
        let answer = null;
        const fetch = async () => {
          if (!answer) throw new TypeError('Failed to fetch');
          return { ok: answer.status < 400, status: answer.status, json: async () => answer.body };
        };""", js_function("call"), """
        async function main(cases) {
          const out = [];
          for (const c of cases) {
            answer = c;
            try { out.push({ ok: await call('POST', '/api/nexlev/channel', {}) }); }
            catch (err) { out.push({ message: err.message, status: err.status ?? null, offline: !!err.offline }); }
          }
          return out;
        }""")
    got = run_js(code, [{"status": 409, "body": {"detail": "NexLev ended your sign-in."}}, {"status": 502, "body": {}},
                        {"status": 200, "body": {"fields": {}}}, None])
    assert got == [{"message": "NexLev ended your sign-in.", "status": 409, "offline": False},
                   {"message": "Error 502", "status": 502, "offline": False}, {"ok": {"fields": {}}},
                   {"message": "The app has stopped.", "status": None, "offline": True}]


def test_the_page_never_asks_nexlev_by_itself():
    js = read("app.js")
    assert js.count("/api/nexlev/channel") == 1 and "/api/nexlev/channel" in js_function("askNexlev")
    assert js.count("askNexlev") == 2  # the function, and the button that calls it
    # What a lookup costs is read out with the button
    assert "btn('NexLev numbers', askNexlev, 'btn small', 'chart', { 'aria-describedby': id + '-cost' })" \
        in js_function("nexlevPart")
    for name in ("askNexlev", "drawNexlevNumbers", "nexlevPart", "nexlevAnswer"):
        code = js_function(name)
        assert "setTimeout" not in code and "setInterval" not in code and "innerHTML" not in code, name
    # Redrawn after each status check and when Analytics shows, never asked then
    assert "drawNexlevNumbers();" in js_function("showTab") and "drawNexlevNumbers();" in js_function("statusViews")
    # The numbers are part of the analysis's result: kept after a reload, in its JSON file, not in its CSV
    assert "a.result.nexlev = answer;" in js_function("askNexlev")
    assert "JSON.stringify(r, null, 2)" in js_function("drawTable") and "nexlev" not in js_function("toCSV")
    css = read("style.css")
    assert ".nexlev-tiles .tile { border-style: dashed;" in css and ".nexlev-mark {" in css
    assert re.search(r"\.nexlev-text \{[^}]*white-space: pre-wrap;", css)


def test_the_app_reads_what_the_page_sends():
    """The app's route takes the page's {"channel_id", "job_id"} and answers a plain message ({"detail"}) that the
    page shows under the button. These two never reach NexLev: the app says no before it asks."""
    client = TestClient(server.app, base_url="http://127.0.0.1:8765")
    toolkit = {"X-Toolkit": "1"}
    bad = client.post("/api/nexlev/channel", json={"channel_id": "@curiousnature", "job_id": "job-1"}, headers=toolkit)
    gone = client.post("/api/nexlev/channel", json={"channel_id": CHANNEL_ID, "job_id": "no-such-job"}, headers=toolkit)
    assert (bad.status_code, bad.json()) == (400, {"detail": nexlev_api.NOT_A_CHANNEL})
    assert (gone.status_code, gone.json()) == (400, {"detail": nexlev_api.GONE})


# ---------------------------------------------------------------- words

def test_the_new_words_are_plain():
    js = read("app.js")
    developer = re.compile(r"\b(MCP|OAuth|tokens?|stdio|endpoints?|API|JSON|channel_id|UC…)\b")
    for text in ("NexLev numbers", "Uses one NexLev channel lookup (Free accounts get 2 a day).",
                 "NexLev needs you to connect again: Settings → NexLev", "Asking NexLev… This can take a minute or two.",
                 "NexLev didn't send any numbers for this channel.", "Open this ${noun} in Analytics: every video, with its outliers",
                 "Tick posts in the table, then:", "Check the AI and detail, then press Describe.",
                 "Describe takes up to ${MAX_DESCRIBE} videos at a time", "The number over a bar is how many times the median it got. ",
                 "The ticked posts (or all of them), one a line, with their numbers and link", "Tick them in the table below"):
        assert text in js, text
        assert not developer.search(text), text


def test_the_readme_explains_round_2():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    analytics = readme[readme.index("### Analytics"):readme.index("## 3. Settings")]
    for words in ("**Select them**", "**vs. median**", "**Transcribe 9 selected**", "**Describe 9 selected**",
                  "**Download 9 selected**", "**Copy titles**", "**Get 9 selected posts as text**", "*YouTube link*",
                  "up to 100", "**NexLev numbers**", "Free\naccounts get 2 a day", "the app never asks by itself",
                  "the three biggest have a label over their bar", "**Get transcript**, **Describe** and **Download**"):
        assert words in analytics, words
    transcripts = readme[readme.index("### Transcripts"):readme.index("### Describe video")]
    for words in ("**Channel numbers**", "**Profile numbers**", "*7.7× the median*", "**Open in Analytics**"):
        assert words in transcripts, words
    assert "the .txt file has a line like *293,424 views" in transcripts and "under the title" in transcripts
    assert "starts with a line like" not in transcripts  # the title, the link and the video's details come first
    describe = readme[readme.index("### Describe video"):readme.index("### Download")]
    assert "nothing starts until you press **Describe**" in describe
    assert "**Download** and **Channel numbers** (**Profile numbers** on TikTok and Instagram)" in describe
    assert "**Get transcript** and **Describe** buttons" in readme[readme.index("### Download"):readme.index("### Analytics")]
    nexlev_part = readme[readme.index("## 5. Connect NexLev"):readme.index("## 6. What it can't do")]
    assert "**NexLev numbers in Analytics.**" in nexlev_part and "Free accounts get 2 a day" in nexlev_part
