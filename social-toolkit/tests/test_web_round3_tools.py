"""Round 3 of the page: tools for scriptwriters on the result cards, and results that are kept.

- The hook: what's said in the first 15, 30 or 60 seconds (the choice kept for every card), its words, Copy hook,
  its shading in the transcript in every view, "Copy all hooks", and "Said in the first 30 s" on descriptions.
- Words counted the way the app counts them, the selection pill, "≈ 0:52 read aloud".
- "Times: None · Paragraphs · Every line" (Copy, .txt and Copy all follow it), and older results without paragraphs.
- "Redo with AI" for captions with almost no full stops, or the way to set AI transcription up.
- "Copy A/V table" (a table and tab-separated text, every cell as text), Copy all / Download all descriptions.
- The results list kept in localStorage (merged on write, up to 200, Analytics' facts kept, moved over once from
  sessionStorage), and one note after the app was restarted.
- Earlier transcripts and Earlier descriptions: rows, search, paging, Open from a saved file (older ones too).

Most checks run pieces of web/app.js in Node.js (skipped when it isn't installed) on a small stand-in page; the rest
read index.html and style.css. Nothing here reaches the network.
"""

import json
import re

import pytest

from test_web_round_analytics import formatting, js_const, js_const_block, js_function, js_object, needs_node, read, run_js
from toolkit import captions, transcripts

# ---------------------------------------------------------------- a small page to run the code on

# Text and elements with what the code under test uses: children as nodes, attributes, data-*, hidden, classes,
# handlers, closest/querySelector(All) for simple selectors (tag, #id, .class, [attr="v"], and ones inside others),
# splitText and replaceWith. Dates are written as in the US, in UTC, whatever this computer's settings.
PAGE = r"""
const _date = Date.prototype.toLocaleDateString;
Date.prototype.toLocaleDateString = function (locale, options) { return _date.call(this, 'en-US', { ...options, timeZone: 'UTC' }); };
class Node {
  get parentNode() { return this.parent || null; }
  get parentElement() { return this.parent || null; }
  get isConnected() { let n = this; while (n.parent) n = n.parent; return n === document.body; }
  remove() { if (this.parent) { const k = this.parent.kids; k.splice(k.indexOf(this), 1); this.parent = null; } }
  replaceWith(n) { const p = this.parent; if (n.parent) n.remove(); p.kids.splice(p.kids.indexOf(this), 1, n); n.parent = p; this.parent = null; }
  before(n) { const p = this.parent; if (n.parent) n.remove(); p.kids.splice(p.kids.indexOf(this), 0, n); n.parent = p; }
  after(n) { const p = this.parent; if (n.parent) n.remove(); p.kids.splice(p.kids.indexOf(this) + 1, 0, n); n.parent = p; }
}
class Text extends Node {
  constructor(t) { super(); this.data = String(t); this.parent = null; }
  get nodeType() { return 3; }
  get textContent() { return this.data; }
  splitText(at) {
    const rest = new Text(this.data.slice(at));
    this.data = this.data.slice(0, at);
    const k = this.parent.kids;
    k.splice(k.indexOf(this) + 1, 0, rest);
    rest.parent = this.parent;
    return rest;
  }
}
function parsePart(part) {
  const p = { tag: null, id: null, classes: [], attrs: [] };
  part.replace(/\[([\w-]+)(?:="([^"]*)")?\]/g, (_, k, v) => { p.attrs.push([k, v]); return ''; })
    .replace(/([#.]?)([\w-]+)/g, (_, kind, name) => {
      if (kind === '#') p.id = name; else if (kind === '.') p.classes.push(name); else p.tag = name;
      return '';
    });
  return p;
}
function matchPart(el, p) {
  if (!(el instanceof El)) return false;
  const cls = el.className.split(' ');
  return (!p.tag || el.tag === p.tag) && (!p.id || el.attrs.id === p.id) && p.classes.every(c => cls.includes(c))
    && p.attrs.every(([k, v]) => k in el.attrs && (v === undefined || el.attrs[k] === v));
}
class El extends Node {
  constructor(tag) { super(); this.tag = tag; this.kids = []; this.attrs = {}; this.className = ''; this.on = {};
    this.value = ''; this.parent = null; this.dataset = {}; this.style = {}; this.open = false; }
  get nodeType() { return 1; }
  get childNodes() { return this.kids; }
  get children() { return this.kids.filter(k => k instanceof El); }
  get childElementCount() { return this.children.length; }
  get hidden() { return 'hidden' in this.attrs; }
  set hidden(v) { if (v) this.attrs.hidden = ''; else delete this.attrs.hidden; }
  set textContent(v) { this.replaceChildren(String(v)); }
  get textContent() { return this.kids.map(k => k.textContent).join(''); }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k.startsWith('data-')) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(v);
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, fn) { (this.on[type] = this.on[type] || []).push(fn); }
  fire(type, ev = {}) { return (this.on[type] || []).map(fn => fn({ currentTarget: this, target: this, preventDefault() {}, ...ev })); }
  click() { return this.fire('click')[0]; }
  append(...kids) {
    for (let k of kids) { if (!(k instanceof Node)) k = new Text(k); if (k.parent) k.remove(); k.parent = this; this.kids.push(k); }
  }
  prepend(...kids) { const old = this.kids; this.kids = []; this.append(...kids); this.kids.push(...old); }
  replaceChildren(...kids) { for (const k of this.kids) k.parent = null; this.kids = []; this.append(...kids); }
  contains(other) { for (let n = other; n; n = n.parent) if (n === this) return true; return false; }
  matches(sel) {
    return sel.split(',').some(one => {
      const parts = one.trim().split(/\s+/).map(parsePart);
      if (!matchPart(this, parts[parts.length - 1])) return false;
      let i = parts.length - 2;
      for (let n = this.parent; n && i >= 0; n = n.parent) if (matchPart(n, parts[i])) i--;
      return i < 0;
    });
  }
  closest(sel) { for (let el = this; el; el = el.parent) if (el instanceof El && el.matches(sel)) return el; return null; }
  all(test) { return this.kids.flatMap(k => (k instanceof El ? [...(test(k) ? [k] : []), ...k.all(test)] : [])); }
  querySelectorAll(sel) { return this.all(e => e.matches(sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  focus() { document.activeElement = this; }
  get firstElementChild() { return this.children[0] || null; }
  get nextElementSibling() { if (!this.parent) return null; const c = this.parent.children; return c[c.indexOf(this) + 1] || null; }
  insertBefore(n, ref) {
    if (n.parent) n.remove();
    const at = ref ? this.kids.indexOf(ref) : -1;
    this.kids.splice(at < 0 ? this.kids.length : at, 0, n);
    n.parent = this;
    return n;
  }
  // A box that isn't shown (it, or a part of the page around it, is hidden) has no place on the screen
  getClientRects() { return this.isConnected && !this.closest('[hidden]') ? [{ top: 0 }] : []; }
  select() {}
  scrollIntoView() { this.scrolled = (this.scrolled || 0) + 1; }
  getBoundingClientRect() { return { top: 0 }; }
  get classList() {
    const el = this, names = () => el.className.split(' ').filter(Boolean);
    const set = list => { el.className = [...new Set(list)].join(' '); };
    return { contains: c => names().includes(c), add: c => set([...names(), c]), remove: c => set(names().filter(x => x !== c)),
      toggle: (c, on = !names().includes(c)) => { set(on ? [...names(), c] : names().filter(x => x !== c)); return !!on; } };
  }
}
const document = { createElement: tag => new El(tag), createTextNode: t => new Text(t), activeElement: null, body: new El('body'),
  querySelector: sel => document.body.querySelector(sel), querySelectorAll: sel => document.body.querySelectorAll(sel),
  listeners: {}, addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter(f => f !== fn); } };
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const icon = name => h('svg', { class: 'icon-' + name });
const replaceKids = (el, kids) => el.replaceChildren(...[...h('div', null, kids).childNodes]);
// Elements of the page by id ('t-head', 'sel-pill' ...): made once, in the page
const made = id => document.querySelector('#' + id) || (() => { const el = h('div', { id }); document.body.append(el); return el; })();
const store = () => { const m = new Map(); return { getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => { m.set(k, String(v)); },
  removeItem: k => { m.delete(k); } }; };
const localStorage = store(), sessionStorage = store();
const toasts = [], copies = [], saves = [], went = [];
const toast = message => { toasts.push(message); };
const toastError = toast; // a message about a problem: the same words, it only stays longer
const copyText = async (text, message = 'Copied to clipboard') => { copies.push(text); toast(message); };
const saveFile = (name, text) => { saves.push([name, text]); };
const goToSetting = where => { went.push(where); };
const setUpGroq = () => { went.push('groq'); };
const window = {};
const navigator = {};
"""


def page(*parts: str) -> str:
    return "\n".join([PAGE, js_function("h"), *formatting(), *parts])


def words() -> list[str]:
    return [js_const("WORD_RE"), js_const("wordsIn"), js_const("countWords"), js_const("joinLines"),
            js_const_block("videoLength"), js_const("sayTime"), js_const("tsLabel")]


def hooks() -> list[str]:
    return [*words(), js_const_block("btn"), *(js_const(n) for n in ("HOOK_KEY", "HOOK_CHOICES", "HOOK_MORE", "HOOK_MIN",
            "ENDS_SENTENCE", "SENTENCE_END", "hookChoices")), js_function("hookSeconds"), js_function("hookOf"),
            js_function("hookBar"), js_function("markHook")]


def texts() -> list[str]:
    return [js_const("VIDEO_DIVIDER"), js_function("threadText"), js_function("timestampedText"),
            js_function("paragraphText"), js_const("TIMES"), js_const("TIMES_KEY"), js_function("savedTimes"),
            js_function("timesOf"), js_const("transcriptText")]


def js_block(first_line: str, end: str = "\n  }\n") -> str:
    """A piece of app.js from the line that starts with first_line (two spaces in) to its end."""
    js = read("app.js")
    start = js.index("\n  " + first_line) + 1
    return js[start:js.index(end, start) + len(end)]


def js_handler(selector: str) -> str:
    """The function a button's click runs: `$('<selector>').addEventListener('click', <this>);`"""
    js = read("app.js")
    head = f"  $('{selector}').addEventListener('click', "
    start = js.index(head) + len(head)
    return js[start:js.index("\n  });\n", start) + 4]


# The sample video of the test servers: 9 words a line, a line every 3.1 s
SCRIPT = ("Have you ever wondered why bees build hexagons? It turns out the answer is a story about "
          "efficiency. Hexagons use the least wax to hold the most honey. That matters, because making "
          "wax costs a bee a huge amount of energy. Scientists measured it. For every gram of wax, a "
          "colony burns through around six to eight grams of honey. So the shape isn't decoration. "
          "It's survival. And here's the strange part: the bees don't plan hexagons at all. They build "
          "round cells, and the warm wax settles into hexagons on its own as the walls press together. "
          "Nature does the maths for them. In the next part, we'll look at what happens when a hive "
          "runs out of space, and why some colonies simply pack up and leave.")


def timed(text: str, per_line: int = 9, line: float = 3.1, start: float = 0.0) -> list[dict]:
    words_, segs, t = text.split(" "), [], start
    for i in range(0, len(words_), per_line):
        segs.append({"start": round(t, 2), "end": round(t + line, 2), "text": " ".join(words_[i:i + per_line])})
        t += line
    return captions.clean_segments(segs)


def sample(**meta) -> dict:
    segs = timed(SCRIPT)
    meta = {"title": "Why bees build hexagons (it's not what you think)", "author": "Curious Nature",
            "duration": segs[-1]["end"], "views": 1_284_000, **meta}
    return transcripts.build_result("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", meta, segs,
                                    "YouTube captions (added by the creator)", "en", [])


def reddit_sample() -> dict:
    segs = timed(SCRIPT)
    thread = "TIL bees don't build hexagons\nr/todayilearned · u/honeybadger42\n\nThe wax does it.\n\nTop comments:\n\nu/a: Nice."
    text = thread + "\n\n──────── Video transcript ────────\n\n" + captions.to_plain_text(segs)
    return transcripts.build_result("https://www.reddit.com/r/todayilearned/comments/abc/til/", "reddit",
                                    {"title": "TIL bees don't build hexagons", "duration": segs[-1]["end"]}, segs,
                                    "Reddit post + top comments + video (YouTube captions (added by the creator))",
                                    None, [], text=text)


# ---------------------------------------------------------------- words, read-aloud time

WORD_SAMPLES = [
    SCRIPT, "It’s the bees' wax: six-to-eight grams, 1,000 times; e-mail, co–op, x--y, -dash- ",
    "naïve café résumé · Ça va? Très bien", "Привет, как дела?", "日本語のテキスト です", "مرحبا بالعالم ١٢٣",
    "snake_case and CamelCase ½ ²", "[0:03] It turns out", "emoji 🐝 bees 🐝🐝", "'quoted' “curly” «guillemets»",
    "é combining", "नमस्ते दुनिया", "", "   ", "...!?",
]


@needs_node
def test_words_are_counted_the_way_the_app_counts_them():
    """The page finds the same words as captions.py (_WORD_RE): its hook, selection and description counts match."""
    out = run_js(page(*words(), "function main(texts) { return texts.map(t => [wordsIn(t), countWords(t)]); }"), WORD_SAMPLES)
    assert out == [[captions._WORD_RE.findall(t), captions.count_words(t)] for t in WORD_SAMPLES]


@needs_node
def test_read_aloud_time_is_minutes_and_seconds():
    out = run_js(page(*words(), "function main(n) { return [sayTime(129, 150), sayTime(n, 150), sayTime(212, 166), sayTime(0, 150)]; }"), 2314)
    assert out == ["0:52", "15:26", "1:17", "0:00"]
    js = read("app.js")
    assert "'≈ ', h('b', { text: sayTime(st.words, 150) }), ' read aloud'" in js
    assert "title: 'At 150 words a minute, a usual voice-over pace.'" in js
    assert "`Words a minute in this video. At this speed, a 10-minute video is about ${fmt.int(st.wpm * 10)} words.`" in js
    assert "min to read aloud" not in js


# ---------------------------------------------------------------- the hook

HOOK_RUN = """
function main({ r, stored }) {
  if (stored != null) localStorage.setItem(HOOK_KEY, stored);
  const length = videoLength(r);
  const bar = hookBar(r, (n, button) => { picked.push([n, button.textContent]); });
  const out = { length, choices: hookChoices(length), sec: hookSeconds(length), hook15: hookOf(r.segments, 15),
    hook30: hookOf(r.segments, 30), hook60: hookOf(r.segments, 60), bar: null };
  if (!bar) return out;
  const count = bar.querySelector('.hook-count');
  out.bar = { text: bar.textContent, title: count.getAttribute('title'), group: bar.querySelector('.seg').getAttribute('aria-label'),
    pressed: bar.querySelectorAll('button[aria-pressed="true"]').map(b => b.textContent),
    choices: bar.querySelectorAll('.seg button').map(b => [b.textContent, b.getAttribute('data-sec')]) };
  const copy = bar.querySelectorAll('button').find(b => b.textContent === 'Copy hook');
  if (copy) copy.click();
  bar.querySelectorAll('.seg button')[0].click();
  Object.assign(out, { copies, toasts, picked });
  return out;
}
const picked = [];
"""


@needs_node
def test_the_hook_of_the_sample_video():
    """The proposal's check on the sample: the 30 s hook is 98 words and ends cleanly at "…as the walls press
    together." (up to 0:34), with Copy hook and its message."""
    r = sample()
    out = run_js(page(*hooks(), HOOK_RUN), {"r": r, "stored": None})
    assert out["choices"] == [15, 30] and out["sec"] == 30  # 0:47 long: no 60 s
    h30 = out["hook30"]
    assert h30["text"] == SCRIPT[:SCRIPT.index("together.") + len("together.")]
    assert h30["words"] == 98 == captions.count_words(h30["text"]) and h30["sentence"] is True and h30["end"] == 34.1
    h15 = out["hook15"]  # 5 lines start before 0:15; the sentence ends 2 lines on, within 8 s
    assert h15["text"] == SCRIPT[:SCRIPT.index("honey. So") + len("honey.")] and h15["words"] == 60 and h15["end"] == 21.7
    bar = out["bar"]
    assert bar["text"] == "Hook15 s30 sFirst 30 s: 98 wordsCopy hook"
    assert bar["title"] == "What's said in the first 30 seconds, to the end of that sentence (up to 0:34)."
    assert bar["group"] == "Hook length" and bar["pressed"] == ["30 s"] and bar["choices"] == [["15 s", "15"], ["30 s", "30"]]
    assert out["copies"] == [h30["text"]] and out["toasts"] == ["Hook copied (98 words)"]
    assert out["picked"] == [[15, "15 s"]]  # the choice goes to setHook with the button pressed


@needs_node
def test_the_hook_choice_is_kept_and_fits_each_video():
    code = page(*hooks(), """
    function main() {
      const lengths = [10, 19.9, 20, 25, 30, 30.5, 46.5, 60, 61, 600];
      const out = { choices: lengths.map(hookChoices) };
      for (const stored of [null, '60', '15', '45', 'junk', '0']) {
        if (stored === null) localStorage.removeItem(HOOK_KEY); else localStorage.setItem(HOOK_KEY, stored);
        out[String(stored)] = [600, 46.5, 25, 10].map(hookSeconds);
      }
      return out;
    }""")
    out = run_js(code, None)
    assert out["choices"] == [[], [], [15], [15], [15], [15, 30], [15, 30], [15, 30], [15, 30, 60], [15, 30, 60]]
    assert out["null"] == [30, 30, 15, None]  # 30 s unless picked; the nearest shorter one on a shorter video
    assert out["60"] == [60, 30, 15, None]
    assert out["15"] == [15, 15, 15, None]
    assert out["45"] == [30, 30, 15, None] and out["junk"] == [30, 30, 15, None] and out["0"] == [30, 30, 15, None]
    js = read("app.js")
    assert "const HOOK_KEY = 'social-toolkit-hook';" in js and "localStorage.setItem(HOOK_KEY, String(sec));" in js


@needs_node
def test_a_hook_without_a_sentence_end_nearby_stops_at_its_time():
    # Lines without full stops: the hook is the lines that start before 0:30 (the sentence isn't finished)
    plain = timed(" ".join(f"word{i}" for i in range(200)), per_line=10, line=3.0)
    # A sentence that ends only 8 s or more after 0:30 isn't waited for
    late = [{"start": float(t), "end": t + 2.0, "text": "and so on" if t < 38 else "the end."} for t in range(0, 60, 2)]
    # One that ends 7.9 s after it is
    near = [{"start": 0.0, "end": 29.0, "text": "a long opening line"}, {"start": 29.5, "end": 37.9, "text": "that goes on"},
            {"start": 37.9, "end": 40.0, "text": "until here. Then more"}, {"start": 40.0, "end": 70.0, "text": "words."}]
    code = page(*hooks(), """
    function main({ plain, late, near }) {
      const bar = hookBar({ duration: 60, segments: plain }, () => {});
      return { plain: hookOf(plain, 30), late: hookOf(late, 30), near: hookOf(near, 30), title: bar.querySelector('.hook-count').getAttribute('title') };
    }""")
    out = run_js(code, {"plain": plain, "late": late, "near": near})
    assert out["plain"]["sentence"] is False and out["plain"]["words"] == 100 and out["plain"]["end"] == 30.0
    assert out["title"] == "What's said in the first 30 seconds (up to 0:30)."
    assert out["late"]["sentence"] is False and out["late"]["words"] == 45 and out["late"]["end"] == 30.0
    assert out["near"] == {"text": "a long opening line that goes on until here.", "words": 9, "end": 40.0, "sentence": True}


@needs_node
def test_no_hook_strip_on_short_videos_or_without_timed_lines_and_nothing_said_says_so():
    quiet = [{"start": 35.0, "end": 40.0, "text": "Finally someone speaks."}, {"start": 80.0, "end": 89.0, "text": "Bye."}]
    code = page(*hooks(), """
    function main({ quiet, short }) {
      const none = hookBar({ duration: 90, segments: quiet }, () => {});
      return { short: hookBar({ duration: 19, segments: short }, () => {}), untimed: hookBar({ duration: 300, segments: [] }, () => {}),
        none: none.textContent, buttons: none.querySelectorAll('button').map(b => b.textContent) };
    }""")
    out = run_js(code, {"quiet": quiet, "short": timed("A short one. Under twenty seconds long.", line=4.0)})
    assert out["short"] is None and out["untimed"] is None
    assert out["none"] == "Hook15 s30 s60 sNothing is said in the first 30 s."
    assert out["buttons"] == ["15 s", "30 s", "60 s"]  # no Copy hook


MARK_RUN = """
const ts = sec => h('a', { class: 'ts', href: '#', text: `[${tsLabel(sec)}]` });
function view(r, kind, thread = null) {
  const box = h('div', { class: 'transcript' });
  const above = thread ? document.createTextNode(thread + '\\n\\n') : null;
  if (above) box.append(above);
  if (kind === 'none') box.append(r.text);
  else {
    const parts = kind === 'paragraphs' ? r.paragraphs : r.segments;
    parts.forEach((p, i) => box.append(ts(p.start), ' ', p.text + (i === parts.length - 1 ? '' : kind === 'paragraphs' ? '\\n\\n' : '\\n')));
  }
  return [box, above];
}
function shaded([box, above], hook) {
  markHook(box, hook, above);
  const marks = box.querySelectorAll('mark');
  const last = marks[marks.length - 1];
  const next = last ? box.kids[box.kids.indexOf(last) + 1] : null;
  return { marks: marks.map(m => m.textContent), classes: marks.map(m => m.className), text: box.textContent,
    after: next ? next.textContent.slice(0, 12) : null };
}
function main({ r, other }) {
  const hook = hookOf(r.segments, 30);
  return { hook: hook.text, none: shaded(view(r, 'none'), hook), lines: shaded(view(r, 'lines'), hook),
    paragraphs: shaded(view(r, 'paragraphs'), hook), reddit: shaded(view(r, 'lines', 'TIL bees build hexagons? Top comments: wow.'), hook),
    upper: shaded(view({ ...r, text: r.text.toUpperCase() }, 'none'), hook), other: shaded(view(other, 'none'), hook),
    short: shaded(view({ ...r, text: 'Have you ever wondered' }, 'none'), hook), empty: shaded(view(r, 'none'), { text: '' }) };
}
"""


@needs_node
def test_the_hook_is_shaded_in_every_view_and_only_where_the_words_agree():
    r = sample()
    other = {"text": "A different text that reads otherwise from the very first word."}
    out = run_js(page(*hooks(), MARK_RUN), {"r": r, "other": other})
    flat = lambda parts: re.sub(r"\s+", " ", " ".join(parts)).strip()
    assert out["none"]["marks"] == [out["hook"]] and out["none"]["after"] == " Nature does"
    assert out["none"]["classes"] == ["hook"] and out["none"]["text"] == r["text"]  # the text itself doesn't change
    # Every line: each piece of text up to the hook's last word is shaded, the times between them are not
    assert len(out["lines"]["marks"]) == 11 and flat(out["lines"]["marks"]) == out["hook"]
    assert out["lines"]["marks"][-1] == "on its own as the walls press together." and out["lines"]["after"] == " Nature\n"
    assert flat(out["paragraphs"]["marks"]) == out["hook"]
    # A Reddit post's thread above the video isn't the hook
    assert flat(out["reddit"]["marks"]) == out["hook"] and out["reddit"]["text"].startswith("TIL bees build hexagons? Top")
    assert flat(out["upper"]["marks"]) == out["hook"].upper()
    # Text that doesn't match the hook's words (or runs out first) is left as it is
    assert out["other"]["marks"] == [] and out["short"]["marks"] == [] and out["empty"]["marks"] == []


@needs_node
def test_copy_all_hooks():
    """Title, views when known and link, then the hook, for every finished card; a video under 20 s is all hook."""
    tiny = timed("Short and sweet. Done in ten.", line=5.0)
    code = page(*hooks(), js_function("factsLine"), js_function("allHooksText"), """
    let CARDS = [];
    const finishedTranscripts = () => CARDS;
    function main(cards) {
      CARDS = cards;
      return allHooksText();
    }""")
    cards = [
        {"result": sample(), "facts": None},
        {"result": {**sample(views=None), "title": "From Analytics"}, "facts": {"metric": "views", "value": 293424}},
        {"result": {"title": "Tiny", "url": "https://www.tiktok.com/@a/video/1", "duration": 10, "segments": tiny}},
        {"result": {"title": "A Reddit post without a video", "url": "https://www.reddit.com/r/a/comments/b/", "segments": []}},
    ]
    out = run_js(code, cards)
    hook = SCRIPT[:SCRIPT.index("together.") + len("together.")]
    assert out == [
        f"Why bees build hexagons (it's not what you think)\n1,284,000 views\nhttps://www.youtube.com/watch?v=dQw4w9WgXcQ\n\n{hook}",
        f"From Analytics\n293,424 views\nhttps://www.youtube.com/watch?v=dQw4w9WgXcQ\n\n{hook}",
        "Tiny\nhttps://www.tiktok.com/@a/video/1\n\nShort and sweet. Done in ten.",
    ]
    js = read("app.js")
    handler = js_handler("#t-copy-hooks")
    assert "copyText(hooks.join('\\n\\n' + '='.repeat(64) + '\\n\\n'), `Copied ${hooks.length} ${hooks.length === 1 ? 'hook' : 'hooks'}`)" in handler
    assert "'No finished transcripts yet'" in handler and "'None of these has a video to take a hook from'" in handler


def test_the_hook_strip_follows_the_choice_on_every_card():
    js = read("app.js")
    set_hook = js_function("setHook")
    assert "for (const e of [...tCards.values(), ...vCards.values()]) if (e.redrawHook) e.redrawHook();" in set_hook
    assert "button.closest('.card')" in set_hook.split("for (const e")[0]  # read before the button is drawn again
    draw = js_function("drawTranscript")
    assert "const next = hookBar(r, setHook);" in draw and "entry.card.replaceChildren(...[top, strip, notes, toolbar, body, more]" in draw
    describe = js_function("drawDescription")
    assert "h('span', { text: `Said in the first ${sec} s:` })" in describe and "entry.redrawHook = () => {" in describe
    assert "h('h4', { text: 'Hook (first seconds)' })" in describe


# ---------------------------------------------------------------- times

@needs_node
def test_times_none_paragraphs_or_every_line():
    r, reddit = sample(), reddit_sample()
    old = {k: v for k, v in r.items() if k != "paragraphs"}  # from before paragraphs
    code = page(*words(), *texts(), """
    function main({ r, old, reddit }) {
      const out = { saved: [savedTimes()] };
      for (const v of ['paragraphs', 'lines', 'junk']) { localStorage.setItem(TIMES_KEY, v); out.saved.push(savedTimes()); }
      out.none = transcriptText(r, 'none');
      out.paragraphs = transcriptText(r, 'paragraphs');
      out.lines = transcriptText(r, 'lines');
      out.of = [timesOf({ result: r, times: 'paragraphs' }), timesOf({ result: old, times: 'paragraphs' }),
        timesOf({ result: old, times: 'none' }), timesOf({ result: { text: 'a post', segments: [] }, times: 'lines' })];
      out.reddit = [transcriptText(reddit, 'paragraphs'), transcriptText(reddit, 'lines')];
      return out;
    }""")
    out = run_js(code, {"r": r, "old": old, "reddit": reddit})
    assert out["saved"] == ["none", "paragraphs", "lines", "none"]
    assert out["none"] == r["text"]
    clock = lambda sec: f"{int(sec + 0.5) // 60}:{int(sec + 0.5) % 60:02d}"
    assert out["paragraphs"] == "\n\n".join(f"[{clock(p['start'])}] {p['text']}" for p in r["paragraphs"])
    assert out["paragraphs"].startswith("[0:00] Have you ever wondered why bees build hexagons? It turns out")
    assert out["lines"].split("\n")[:2] == ["[0:00] Have you ever wondered why bees build hexagons? It",
                                            "[0:03] turns out the answer is a story about efficiency."]
    assert out["of"] == ["paragraphs", "lines", "none", "none"]  # an older result shows every line instead
    thread = reddit["text"].split("\n\n──────── Video transcript ────────")[0]
    for text in out["reddit"]:  # the post and comments stay on top
        assert text.startswith(thread + "\n\n──────── Video transcript ────────\n\n[0:00] Have you ever")


def test_copy_txt_and_copy_all_follow_each_cards_choice():
    js, html = read("app.js"), read("index.html")
    draw = js_function("drawTranscript")
    assert "btn('Copy', () => copyText(transcriptText(r, timesOf(entry))), 'btn small', 'copy')" in draw
    assert "transcriptHeader(r, f) + '\\n\\n' + transcriptText(r, timesOf(entry))" in draw
    assert "transcriptHeader(e.result, e.facts) + '\\n\\n' + transcriptText(e.result, timesOf(e))" in js_const_block("allTranscriptsText")
    assert "h('span', { class: 'seg-label', 'aria-hidden': 'true', text: 'Times:' })" in draw
    assert "title: key === 'paragraphs' ? 'Clean paragraphs, each with the time it starts' : null" in draw
    assert "const TIMES = [['none', 'None'], ['paragraphs', 'Paragraphs'], ['lines', 'Every line']];" in js
    # The tickbox is gone; the .srt stays one line per caption
    assert "Timestamps" not in js and "Timestamps" not in html and "'.srt', () => saveFile(safeName(r.title) + '.srt', srtText(r))" in draw
    # "Show all (2,314 words)" / "Show less"
    assert "`Show all (${fmt.int(st.words)} ${st.words === 1 ? 'word' : 'words'})`" in draw and "'Show less'" in draw
    assert "more.setAttribute('aria-expanded', String(entry.expanded));" in draw


# ---------------------------------------------------------------- redo with AI

def few_stops_cases() -> list[dict]:
    auto = " ".join(f"word{i}" for i in range(189))
    stops = lambda n, total=200: " ".join(f"w{i}." if i % (total // n) == 0 and i // (total // n) < n else f"w{i}" for i in range(total))
    base = {"source": "YouTube captions (auto-generated)", "language": "en"}
    seg = lambda text: [{"start": 0, "end": 60, "text": text}]
    return [
        {**base, "segments": seg(auto)},                                            # True
        {**base, "segments": seg(stops(3))},                                        # True: 3 in 200 words
        {**base, "segments": seg(stops(4))},                                        # False: 1 in 50 words
        {**base, "segments": seg(" ".join(auto.split()[:149]))},                    # False: under 150 words
        {**base, "source": "AI transcription (Groq)", "segments": seg(auto)},       # False: already AI
        {**base, "language": "th", "segments": seg(auto)},                          # False: Thai
        {**base, "source": "", "segments": seg(auto)},                              # False: not captions
        {**base, "source": "Reddit post + top comments + video (YouTube captions (auto-generated))", "segments": seg(auto)},
        {**base, "segments": seg(SCRIPT + " " + SCRIPT)},                           # False: proper sentences
    ]


@needs_node
def test_redo_with_ai_shows_for_captions_with_almost_no_full_stops():
    code = page(*words(), js_function("fewFullStops"), "function main(cases) { return cases.map(fewFullStops); }")
    assert run_js(code, few_stops_cases()) == [True, True, False, False, False, False, False, True, False]


@needs_node
def test_redo_with_ai_or_the_way_to_set_it_up():
    code = page(*words(), js_const_block("btn"), js_const("ENGINE_KEY_SETTING"), js_function("redoKids"),
                js_function("setUpTranscription"), js_function("redoWithAI"), """
    let ST = null;
    const transcriberState = () => ST;
    const retried = [];
    const retryTranscript = (entry, options, inPlace) => { retried.push([entry.id, options, inPlace]); };
    const transcriptOptions = () => ({ language: 'en', translate: false, force_ai: false, reddit_comments: 20 });
    function main() {
      const out = {};
      const entry = { id: 'a', options: { language: 'es', translate: true, force_ai: false, reddit_comments: 5 } };
      for (const st of [null, { ok: true, engine: 'local' }, { ok: false, engine: 'local', why: 'too_new' },
        { ok: false, engine: 'local', why: 'not_installed' }, { ok: false, engine: 'groq', why: 'no_key' },
        { ok: false, engine: 'openai', why: 'refused' }]) {
        ST = st;
        const kids = h('div', null, redoKids(entry));
        const button = kids.querySelector('button');
        out[st ? st.why || 'ok' : 'unknown'] = [kids.textContent, button.getAttribute('title')];
        button.click();
      }
      redoWithAI({ id: 'b', options: {} });  // a card from before the options were kept: the tab's options
      return { out, retried, went };
    }""")
    res = run_js(code, None)
    note = "These captions have almost no full stops. AI transcription gives proper sentences."
    tip = "Transcribes the audio again with AI: about 1 to 5 minutes on this computer, a few seconds with Groq."
    assert res["out"]["unknown"] == [note + "Redo with AI", tip] and res["out"]["ok"] == [note + "Redo with AI", tip]
    for why in ("too_new", "not_installed", "no_key", "refused"):
        assert res["out"][why] == [note + "Set up AI transcription", None]
    assert res["retried"] == [
        ["a", {"language": "es", "translate": True, "force_ai": True, "reddit_comments": 5}, True],
        ["a", {"language": "es", "translate": True, "force_ai": True, "reddit_comments": 5}, True],
        ["b", {"language": "en", "translate": False, "force_ai": True, "reddit_comments": 20}, True],
    ]
    assert res["went"] == ["groq", {"card": "#s-transcribe", "focus": 'input[name="engine"]:checked'},
                           {"card": "#s-transcribe", "focus": "#s-groq-key"}, {"card": "#s-transcribe", "focus": "#s-openai-key"}]


def test_redo_replaces_the_card_in_place_and_follows_the_setup():
    js = read("app.js")
    retry = js_function("retryTranscript")
    assert "if (inPlace) { $('#t-results').insertBefore(added.card, at && at.parentNode ? at : null); focusCard(added.card); }" in retry
    assert "for (const j of jobs) remember(j.id, 'transcript', options, j.url, entry.facts, inPlace ? entry.job.id : null);" in retry
    assert retry.index("remember(j.id") < retry.index("removeTranscript(entry, true);")  # remembered where the old one was
    assert "const redo = !entry.job.upload_id && r.url && fewFullStops(r) ? h('li', { class: 'redo' }) : null;" in js_function("drawTranscript")
    assert "redoNotes();" in js_function("statusViews")


# ---------------------------------------------------------------- copy the A/V table

AV_RUN = r"""
const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
// Writes the elements out as the browser would: their text escaped, so markup in a text shows as text
class XMLSerializer {
  serializeToString(node) {
    const out = n => (n instanceof Text ? esc(n.data) : `<${n.tag}${Object.entries(n.attrs).map(([k, v]) => ` ${k}="${esc(v).replace(/"/g, '&quot;')}"`).join('')}>`
      + n.kids.map(out).join('') + `</${n.tag}>`);
    return out(node);
  }
}
"""


def av_moments() -> list[dict]:
    return [
        {"start": 0, "end": 4.5, "shot": "Wide shot", "action": "A <b>blue</b> card & a \"title\"", "people": "",
         "on_screen_text": "WHY\tBEES", "speech": "Have you <script>alert(1)</script> ever wondered", "sound": "Soft music"},
        {"start": 4.5, "end": 9, "shot": "Close-up", "objects": "Wax\nHoney", "editing": "Hard cut"},
        "not a moment",
    ]


@needs_node
def test_the_av_table_is_text_in_every_cell():
    code = page(js_function("vClock"), js_const_block("V_FIELDS"), js_function("avRows"), js_function("avTable"),
                AV_RUN, "function main(moments) { return avTable({ moments }); }")
    out = run_js(code, av_moments())
    html, tsv = out["html"], out["tsv"]
    assert html.startswith('<table style="border-collapse:collapse"><thead><tr><th style=')
    assert "<script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<b>blue</b>" not in html and "A &lt;b&gt;blue&lt;/b&gt; card &amp; a \"title\"" in html
    # The labels are the only markup: bold names, a line break between lines, italics for no speech
    assert re.findall(r"<(\w+)", html) == ["table", "thead", "tr", "th", "th", "th", "tbody", "tr", "td", "td", "br", "br",
                                           "b", "td", "br", "b", "tr", "td", "td", "br", "b", "br", "br", "b", "td", "i"]
    assert ">“Have you &lt;script&gt;alert(1)&lt;/script&gt; ever wondered”<br" in html and "<i>(no speech)</i>" in html
    rows = tsv.split("\n")
    assert rows[0] == "Time\tWhat's seen\tWhat's heard"
    assert rows[1].split("\t")[0] == "0:00–0:04.5"
    # A tab inside a cell would start a new column: it becomes a space; cells with a line break or a quote are quoted
    assert tsv.count("\t") == 2 * 3
    assert '"Wide shot\nA <b>blue</b> card & a ""title""\nOn-screen text: WHY BEES"' in tsv
    assert '"“Have you <script>alert(1)</script> ever wondered”\nSound: Soft music"' in tsv
    assert '"Close-up\nItems: Wax\nHoney\nEditing: Hard cut"\t(no speech)' in tsv


@needs_node
def test_copy_av_table_puts_a_table_and_text_on_the_clipboard():
    code = page(js_function("vClock"), js_const_block("V_FIELDS"), js_function("avRows"), js_function("avTable"),
                js_function("copyAvTable"), AV_RUN, """
    async function main(moments) {
      const r = { moments };
      const written = [];
      class ClipboardItem { constructor(types) { this.types = types; } }
      class Blob { constructor(parts, { type }) { this.text = parts.join(''); this.type = type; } }
      Object.assign(globalThis, { Blob, ClipboardItem });
      // With ClipboardItem: both kinds at once
      window.ClipboardItem = ClipboardItem;
      navigator.clipboard = { write: async items => { written.push(Object.fromEntries(Object.entries(items[0].types).map(([k, b]) => [k, b.text]))); } };
      await copyAvTable(r);
      // Without it: the copy event hands both over
      delete window.ClipboardItem; delete globalThis.ClipboardItem;
      const given = {};
      document.execCommand = () => { for (const fn of document.listeners.copy || []) fn({ clipboardData: { setData: (k, v) => { given[k] = v; } }, preventDefault() {} }); return true; };
      await copyAvTable(r);
      const left = (document.listeners.copy || []).length + document.body.kids.length;
      // And when the browser can't copy at all
      document.execCommand = () => false;
      await copyAvTable(r);
      return { written, given, left, toasts, expected: avTable(r) };
    }""")
    out = run_js(code, av_moments())
    expected = out["expected"]
    assert out["written"] == [{"text/html": expected["html"], "text/plain": expected["tsv"]}]
    assert out["given"] == {"text/html": expected["html"], "text/plain": expected["tsv"]}
    assert out["left"] == 0  # no listener or hidden box left behind
    assert out["toasts"] == ["Table copied. Paste it into Google Docs or Word."] * 2 + [
        "Couldn't copy the table. Open the A/V script and copy it from there."]


def test_the_av_table_button_sits_by_the_av_script():
    describe = js_function("drawDescription")
    assert ("moments.length ? btn('Copy A/V table', () => copyAvTable(r), 'btn small ghost', 'copy',\n"
            "        { title: \"A table of what's seen and what's heard, ready to paste into Google Docs or Word.\" }) : null") in describe
    assert describe.index("dl(files.av, 'A/V script'") < describe.index("'Copy A/V table'")
    assert "outerHTML" not in read("app.js") and "innerHTML" not in js_function("avTable")


# ---------------------------------------------------------------- what's said in a description

def test_a_descriptions_transcript_has_a_transcript_cards_tools():
    describe = js_function("drawDescription")
    assert "h('span', { text: `Transcript: ${segs.length} lines` })" in describe  # the title is unchanged
    assert "btn('Copy', () => copyText(said), 'btn small', 'copy', { 'aria-label': \"Copy what's said\" })" in describe
    assert ("btn('Copy with times', () => copyText(withTimes()), 'btn small ghost', 'copy',\n"
            "            { title: paras.length ? 'Clean paragraphs, each with the time it starts' : 'Every line, with the time it starts' })") in describe
    assert "saveFile(`${safeName(r.title)} - transcript.txt`, header() + '\\n\\n' + said)" in describe
    assert "' words a minute'" in describe and "words === 1 ? ' word' : ' words'" in describe
    # Older descriptions: the lines joined the way the app joins them; the box counts selections like a card's
    assert "typeof tr.text === 'string' && tr.text.trim() ? tr.text : joinLines(segs.map(sg => sg.text))" in describe
    assert "h('div', { class: 'transcript', tabindex: '0', 'data-wpm': wpm || null }," in describe
    # Closed, as before
    assert "transcript = h('details', { class: 'section said' }," in describe


# ---------------------------------------------------------------- the words selected

@needs_node
def test_the_selection_pill():
    code = page(*words(), js_function("selectedWords"), js_function("drawSelection"), """
    function main(text) {
      const pill = made('sel-pill');
      const out = [];
      const select = (box, from, to, kids) => {
        const part = h('div', null, kids);
        window.getSelection = () => ({ isCollapsed: false, rangeCount: 1, anchorNode: from, focusNode: to,
          getRangeAt: () => ({ commonAncestorContainer: box, cloneContents: () => part }) });
        drawSelection();
        out.push(pill.hidden ? null : pill.textContent);
      };
      const card = h('div', { class: 'transcript', 'data-wpm': '166' });
      const a = document.createTextNode('x'), b = document.createTextNode('y');
      card.append(a, h('a', { class: 'ts', text: '[0:03]' }), b);
      document.body.append(card);
      select(card, a, b, [text, h('a', { class: 'ts', text: '[0:03]' }), ' and [0:06] more']);
      select(card, a, a, ['one']);
      const slow = h('div', { class: 'transcript' });
      const c = document.createTextNode('z');
      slow.append(c);
      document.body.append(slow);
      select(slow, c, c, ['two words']);
      select(card, a, c, ['across two boxes']);      // not counted: only inside one box
      const outside = h('p', null, 'elsewhere');
      document.body.append(outside);
      select(outside, outside.kids[0], outside.kids[0], ['elsewhere']);
      window.getSelection = () => ({ isCollapsed: true, rangeCount: 1 });
      drawSelection();
      out.push(pill.hidden ? null : pill.textContent);
      return out;
    }""")
    text = " ".join(["word"] * 210)
    out = run_js(code, text)
    # 210 + "and" + "more" + the 0 and 06 of a time typed as text (only the time links are left out) = 214
    assert out[0] == "214 words selected · 1:17 at this video's speed · 1:26 at 150 words a minute"
    assert out[1] == "1 word selected · 0:00 at this video's speed · 0:00 at 150 words a minute"
    assert out[2] == "2 words selected · 0:01 at 150 words a minute"  # the video's speed isn't known: left out
    assert out[3:] == [None, None, None]
    js, css, html = read("app.js"), read("style.css"), read("index.html")
    assert "selectionWait = setTimeout(drawSelection, 100);" in js
    assert '<div id="sel-pill" class="sel-pill" aria-live="polite" hidden></div>' in html
    pill = re.search(r"\.sel-pill \{([^}]*)\}", css).group(1)
    assert "position: fixed" in pill and "bottom:" in pill
    # A message hides it for a moment, and it comes back once the message has faded out
    assert "#toast.show + .sel-pill { visibility: hidden; transition: none; }" in css
    assert "transition: visibility 0s linear 0.2s;" in pill and "transition: opacity 0.2s" in css


# ---------------------------------------------------------------- results kept across tabs and restarts

STORAGE = [js_const("STORE"), js_const("MAX_REMEMBERED"), js_function("readStore"), js_const("remembered"),
           js_function("keepList"), js_const("CHANGES_KEPT_MS"), js_const("myChanges"), js_function("keepChanges"),
           js_function("redoChanges"), js_function("storageChanged"), js_function("remember"), js_function("forget"),
           js_function("markSaved")]


@needs_node
def test_results_are_kept_in_local_storage_and_merged_on_write():
    code = page(*STORAGE, """
    function main() {
      const out = {};
      remember('a', 'transcript', { language: 'en' }, 'https://youtu.be/a', { metric: 'views', value: 5, outlier: 7.7 });
      remember('b', 'download', {}, 'https://youtu.be/b');
      // Another tab adds one meanwhile: it isn't lost
      localStorage.setItem(STORE, JSON.stringify([...JSON.parse(localStorage.getItem(STORE)), { id: 'c', kind: 'describe', options: {}, url: 'u' }]));
      remember('d', 'analytics', {}, 'https://www.youtube.com/@x');
      remember('e', 'analytics', {}, 'https://www.youtube.com/@y');   // one analysis at a time
      remember('a', 'transcript', { language: 'es' }, 'https://youtu.be/a');  // the same id again: one entry, at the end
      forget('b');
      out.list = remembered();
      // Redo with AI: the new one takes the old one's place in the list (a reload keeps the cards' order)
      remember('a2', 'transcript', {}, 'https://youtu.be/a', null, 'e');
      remember('x', 'transcript', {}, 'u', null, 'not-there');
      out.replaced = remembered().map(x => x.id);
      for (let i = 0; i < 230; i++) remember('n' + i, 'download', {}, 'u');
      out.count = remembered().length;
      out.first = remembered()[0].id;
      localStorage.setItem(STORE, '{broken');
      out.broken = remembered();
      localStorage.setItem(STORE, JSON.stringify([{ id: 1 }, null, 'x', { id: 'ok', kind: 'download' }]));
      out.odd = remembered();
      return out;
    }""")
    out = run_js(code, None)
    assert out["list"] == [
        {"id": "c", "kind": "describe", "options": {}, "url": "u"},
        {"id": "e", "kind": "analytics", "options": {}, "url": "https://www.youtube.com/@y"},
        {"id": "a", "kind": "transcript", "options": {"language": "es"}, "url": "https://youtu.be/a"},
    ]
    assert out["replaced"] == ["c", "a2", "a", "x"]
    assert out["count"] == 200 and out["first"] == "n30"  # the newest 200
    assert out["broken"] == [] and out["odd"] == [{"id": "ok", "kind": "download"}]
    js = read("app.js")
    assert "sessionStorage.setItem" not in js and "const STORE = 'social-toolkit-jobs';" in js


@needs_node
def test_analytics_facts_are_kept_with_the_transcript():
    code = page(*STORAGE, """
    function main() {
      remember('t1', 'transcript', {}, 'https://youtu.be/a', { metric: 'views', value: 293424, outlier: 7.7, group: 'channel' });
      return remembered();
    }""")
    assert run_js(code, None) == [{"id": "t1", "kind": "transcript", "options": {}, "url": "https://youtu.be/a",
                                   "facts": {"metric": "views", "value": 293424, "outlier": 7.7, "group": "channel"}}]
    restore = js_function("restore")
    assert "addTranscriptCard(job, item.options, false, item.facts || null)" in restore


@needs_node
def test_the_list_a_page_kept_before_moves_over_once():
    move = js_block("(function moveOldList() {", "\n  })();\n")
    code = page(*STORAGE, """
    function main({ before, old }) {
      localStorage.setItem(STORE, JSON.stringify(before));
      sessionStorage.setItem(STORE, JSON.stringify(old));
      (() => { %s })();
      const once = remembered();
      (() => { %s })();
      return { once, twice: remembered(), left: sessionStorage.getItem(STORE) };
    }""" % (move, move))
    before = [{"id": "a", "kind": "transcript", "options": {}, "url": "u"}, {"id": "z", "kind": "analytics", "options": {}, "url": "p"}]
    old = [{"id": "a", "kind": "transcript", "options": {}, "url": "u"},
           {"id": "b", "kind": "transcript", "options": {}, "url": "v", "facts": {"outlier": 3}},
           {"id": "y", "kind": "analytics", "options": {}, "url": "q"}]
    out = run_js(code, {"before": before, "old": old})
    assert out["once"] == [*before, old[1]] and out["twice"] == out["once"] and out["left"] is None


RESTORE_RUN = """
const POLL_CHUNK = 2;
let STATUS = { run_id: 'now' };
let KNOWN = [];
const asked = [];
const api = { get: async url => { asked.push(url); const ids = url.split('ids=')[1].split(','); return { jobs: KNOWN.filter(j => ids.includes(j.id)) }; } };
const shown = [];
const addTranscriptCard = (job, options, atEnd, facts) => shown.push(['transcript', job.id, facts]);
const addDownloadCard = job => shown.push(['download', job.id]);
const addDescribeCard = job => shown.push(['describe', job.id]);
const fillAnalyticsForm = () => {};
const startAnalytics = job => shown.push(['analytics', job.id]);
async function run(list, known, tab) {
  localStorage.setItem(STORE, JSON.stringify(list));
  if (tab) localStorage.setItem('social-toolkit-tab', tab);
  KNOWN = known.map(id => ({ id, status: 'done' }));
  document.body.replaceChildren(h('textarea', { id: 't-urls' }), h('div', { id: 't-head' }), h('textarea', { id: 'v-urls' }), h('div', { id: 'v-head' }));
  shown.length = 0;
  await restore();
  const note = $('#restart-note');
  return { shown: [...shown], left: remembered().map(x => x.id), note: note && note.textContent,
    before: note && note.parent.kids[note.parent.kids.indexOf(note) + 1].attrs.id, role: note && note.getAttribute('role') };
}
"""


@needs_node
def test_after_a_restart_one_note_says_where_the_results_are():
    code = page(*STORAGE, js_const_block("btn"), js_function("restore"), js_function("restartNote"), RESTORE_RUN, """
    async function main() {
      // transcripts and descriptions saved before the app was started again
      const item = (id, kind) => ({ id, kind, options: {}, url: 'u', ...(kind === 'transcript' || kind === 'describe' ? { saved: true, run: 'before' } : {}) });
      const out = {};
      out.kept = await run([item('a', 'transcript'), item('b', 'download')], ['a', 'b']);
      out.lost = await run([item('a', 'transcript'), item('b', 'download'), item('c', 'transcript'), item('d', 'describe'), item('e', 'analytics')], ['b', 'e']);
      out.asked = asked.slice(-3);
      out.describe = await run([item('d', 'describe')], []);
      out.both = await run([item('c', 'transcript'), item('d', 'describe')], [], 'describe');
      out.downloads = await run([item('b', 'download')], []);
      // OK takes it away, and the keyboard goes to the tab's box
      await run([item('c', 'transcript')], [], 'transcripts');
      const ok = $('#restart-note button');
      ok.focus();
      ok.click();
      out.ok = [$('#restart-note'), document.activeElement.attrs.id];
      return out;
    }""")
    out = run_js(code, None)
    note = ("Results from before the app was restarted aren't shown here any more. Transcripts and descriptions are "
            "saved: find them under Earlier transcripts and Earlier descriptions.OK")
    assert out["kept"] == {"shown": [["transcript", "a", None], ["download", "b"]], "left": ["a", "b"], "note": None,
                           "before": None, "role": None}
    assert out["lost"]["shown"] == [["download", "b"], ["analytics", "e"]] and out["lost"]["left"] == ["b", "e"]
    assert out["lost"]["note"] == note and out["lost"]["before"] == "t-head" and out["lost"]["role"] == "status"
    assert out["asked"] == ["/api/jobs?ids=a,b", "/api/jobs?ids=c,d", "/api/jobs?ids=e"]  # in chunks the app answers
    assert out["describe"]["note"] == note and out["describe"]["before"] == "v-head"
    assert out["both"]["before"] == "v-head"  # both lost: on the tab that's open
    assert out["downloads"]["note"] is None and out["downloads"]["left"] == []
    assert out["ok"] == [None, "t-urls"]


# ---------------------------------------------------------------- Copy all / Download all descriptions

@needs_node
def test_copy_all_and_download_all_descriptions():
    code = page(js_function("finishedDescriptions"), js_function("readDescriptions"), js_const_block("unread"),
                js_const("copiedDescriptions"), """
    const vCards = new Map();
    async function main() {
      const results = made('v-results');
      const files = { 'one.txt': 'First description', 'two.txt': 'Second description' };
      globalThis.fetch = async url => (files[url] ? { ok: true, text: async () => files[url] } : { ok: false });
      const card = (id, result) => { const c = h('article'); results.append(c); vCards.set(id, { card: c, result, job: { id } }); };
      card('a', { files: { txt: { url: 'two.txt' } } });
      card('b', null);                                      // still running
      card('c', { files: { txt: { url: 'one.txt' } } });
      card('d', { files: { txt: { url: 'gone.txt' } } });   // its folder was moved
      results.kids.reverse();                               // the order shown counts, not the order made
      const list = finishedDescriptions();
      const copyAll = %s;
      const saveAll = %s;
      const out = { order: list.map(e => e.job.id), read: await readDescriptions(list) };
      await copyAll(); await saveAll();
      files['gone.txt'] = 'Third';
      await copyAll();
      for (const f of Object.keys(files)) delete files[f];
      await copyAll(); await saveAll();
      results.replaceChildren(); vCards.clear();
      await copyAll(); await saveAll();
      return { ...out, copies, saves: saves.map(([name, text]) => [name.replace(/\\d{4}-\\d\\d-\\d\\d/, 'DATE'), text]), toasts,
        plural: [unread(1), unread(2), copiedDescriptions(1), copiedDescriptions(3)] };
    }""" % (js_handler("#v-copy-all"), js_handler("#v-save-all")))
    out = run_js(code, None)
    sep = "\n\n" + "=" * 64 + "\n\n"
    assert out["order"] == ["d", "c", "a"]
    assert out["read"] == {"text": "First description" + sep + "Second description", "read": 2, "missed": 1}
    assert out["copies"] == ["First description" + sep + "Second description", "Third" + sep + "First description" + sep + "Second description"]
    assert out["saves"] == [["descriptions-DATE.txt", "First description" + sep + "Second description"]]
    assert out["toasts"] == [
        "Copied 2 descriptions. 1 description couldn't be read. Was its folder moved or deleted?",
        "1 description couldn't be read. Was its folder moved or deleted?",
        "Copied 3 descriptions",
        "3 descriptions couldn't be read. Were their folders moved or deleted?",
        "3 descriptions couldn't be read. Were their folders moved or deleted?",
        "No finished descriptions yet", "No finished descriptions yet",
    ]
    assert out["plural"][2:] == ["Copied 1 description", "Copied 3 descriptions"]
    html = read("index.html")
    head = html.split('id="v-head"', 1)[1].split("</div>\n    </div>", 1)[0]
    assert re.findall(r'id="(v-[\w-]+)"[^>]*>([^<]*)<', head) == [
        ("v-copy-all", "Copy all"), ("v-save-all", "Download all (.txt)"), ("v-clear", "Clear finished")]


# ---------------------------------------------------------------- Earlier transcripts and descriptions

EARLIER_PARTS = lambda: [js_const_block("btn"), js_function("img"), js_const("money"), js_function("savedDay"),
                         js_const("AI_NAMES"), js_const("fileEntry"), js_object("EARLIER"), js_const("EARLIER_PAGE"),
                         js_const("earlier"), EARLIER_PAGE_HTML,
                         js_block("for (const [kind, e] of Object.entries(EARLIER)) {"), js_function("loadEarlier"),
                         js_const("earlierWaits"), js_function("earlierChanged"), js_function("drawEarlier"),
                         js_function("placeRows"), js_function("earlierRow"), js_const("APOSTROPHES"), js_const("NO_SPACES"),
                         js_function("markWords")]
EARLIER_PAGE_HTML = """
for (const p of ['t', 'v']) {
  const q = h('input', { id: `${p}-earlier-q` });
  document.body.append(h('details', { id: `${p}-earlier`, hidden: true }, h('span', { id: `${p}-earlier-title` }),
    h('div', { class: 'earlier-find' }, q), h('div', { id: `${p}-earlier-list` }), h('button', { id: `${p}-earlier-more`, hidden: true })));
}
const openFolder = path => { went.push(['folder', path]); };
const busyButton = async (b, run) => run();
const openEarlier = (kind, item) => { went.push(['open', kind, item.title]); };
let pages = [];
const asked = [];
const api = { get: url => { asked.push(url); return pages.shift(); } };
const year = new Date().getUTCFullYear();
"""


def history_item(n: int, **more) -> dict:
    return {"kind": "transcripts", "title": f"Video {n}", "channel": "Curious Nature", "platform": "youtube",
            "url": f"https://www.youtube.com/watch?v=vid{n:08d}", "duration": 612, "words": 1690,
            "saved_at": "YEAR-12-03T10:00:00+00:00", "thumbnail": None, "json_url": f"/api/files/Transcripts/{n}.json",
            "folder": f"Transcripts/Video {n}.txt", **more}


@needs_node
def test_earlier_rows_say_what_each_one_is():
    code = page(*EARLIER_PARTS(), """
    function main(items) {
      const fix = item => ({ ...item, saved_at: item.saved_at && item.saved_at.replace('YEAR', year) });
      const rows = items.map(([kind, item, q]) => { earlier[kind].q = q || ''; return earlierRow(kind, fix(item)); });
      const out = rows.map(r => ({ name: r.querySelector('.earlier-name').textContent, facts: (r.querySelector('.earlier-facts') || {}).textContent || null,
        snippet: r.querySelector('.snippet') ? r.querySelector('.snippet').kids.map(k => (k instanceof El ? [k.tag, k.textContent] : k.textContent)) : null,
        buttons: r.querySelectorAll('button').map(b => b.textContent), thumb: (r.querySelector('img') || {}).attrs || null }));
      rows[0].querySelectorAll('button')[0].click();
      rows[0].querySelectorAll('button')[1].click();
      return { out, went };
    }""")
    items = [
        ["transcripts", history_item(1), ""],
        ["descriptions", history_item(2, kind="descriptions", duration=58, words=140, cost=0.31, provider="claude",
                                      thumbnail="/api/files/Video descriptions/x/frames/0001.jpg"), ""],
        ["transcripts", history_item(3, title="", channel=None, duration=None, words=1, saved_at="2024-01-05T10:00:00+00:00",
                                     folder=None, snippet="…the bees <b>build</b> hexagons. Bees build them…"), "bees  build"],
        ["descriptions", history_item(4, kind="descriptions", cost=None, saved_at=None), ""],
    ]
    res = run_js(code, items)
    out = res["out"]
    assert out[0] == {"name": "Video 1", "facts": "Curious Nature · 10:12 · 1,690 words · Dec 3", "snippet": None,
                      "buttons": ["Open", "Show in folder"], "thumb": None}
    assert out[1]["facts"] == "Curious Nature · 0:58 · By Claude · $0.31 · Dec 3"
    assert out[1]["thumb"]["src"] == "/api/files/Video descriptions/x/frames/0001.jpg"
    assert out[2]["name"] == "Untitled" and out[2]["facts"] == "1 word · Jan 5, 2024" and out[2]["buttons"] == ["Open"]
    # Every word looked for is shaded, wherever it is; everything in a snippet stays text
    assert out[2]["snippet"] == ["…the ", ["mark", "bees"], " <b>", ["mark", "build"], "</b> hexagons. ", ["mark", "Bees"], " ",
                                 ["mark", "build"], " them…"]
    assert out[3]["facts"] == "Curious Nature · 10:12"
    assert res["went"] == [["open", "transcripts", "Video 1"], ["folder", "Transcripts/Video 1.txt"]]


@needs_node
def test_earlier_lists_count_search_page_and_say_when_empty():
    code = page(*EARLIER_PARTS(), """
    const timers = [];
    globalThis.setTimeout = (fn, ms) => { timers.push([fn, ms]); return timers.length; };
    globalThis.clearTimeout = n => { if (timers[n - 1]) timers[n - 1][0] = null; };
    const flush = () => { for (const t of timers.splice(0)) if (t[0]) t[0](); };
    const state = p => ({ hidden: $(`#${p}-earlier`).hidden, title: $(`#${p}-earlier-title`).textContent,
      find: !$(`#${p}-earlier-q`).closest('.earlier-find').hidden, rows: $(`#${p}-earlier-list`).kids.map(k => k.textContent),
      more: !$(`#${p}-earlier-more`).hidden });
    async function main(items) {
      const out = {};
      const reply = (list, total, more = false) => Promise.resolve({ items: list, total, has_more: more });
      pages = [reply([], 0)];
      await loadEarlier('transcripts');
      out.empty = state('t');
      pages = [reply(items.slice(0, 20), 25, true)];
      await loadEarlier('descriptions');
      out.first = state('v');
      pages = [reply(items.slice(20), 25, false)];
      $('#v-earlier-more').click();
      await new Promise(r => setImmediate(r));
      out.more = state('v');
      out.focus = document.activeElement && document.activeElement.textContent;
      // Typing: one question 300 ms after the last key
      const q = $('#v-earlier-q');
      q.value = 'hex'; q.fire('input', { target: q });
      q.value = 'hexagon '; q.fire('input', { target: q });
      out.waits = timers.filter(t => t[0]).map(t => t[1]);
      pages = [reply([], 0)];
      flush();
      await new Promise(r => setImmediate(r));
      out.none = state('v');
      // Answers that come back late are dropped: only the latest question is drawn
      let late;
      pages = [new Promise(r => { late = r; }), reply([items[0]], 1)];
      const first = loadEarlier('descriptions');
      await loadEarlier('descriptions');
      late({ items: items.slice(0, 5), total: 5, has_more: false });
      await first;
      out.latest = state('v').rows.length;
      // Opened: asked again for as many as are shown
      $('#t-earlier').open = true;
      pages = [reply([], 0)];
      $('#t-earlier').fire('toggle');
      out.asked = asked;
      return out;
    }""")
    items = [{**history_item(n, kind="descriptions", cost=0.1), "saved_at": None} for n in range(25)]
    out = run_js(code, items)
    assert out["empty"] == {"hidden": False, "title": "Earlier transcripts", "find": False, "more": False,
                            "rows": ["Nothing saved yet. Every transcript you get is kept here and in your Social Toolkit folder, under Transcripts."]}
    assert out["first"]["title"] == "Earlier descriptions (25)" and out["first"]["find"] and out["first"]["more"]
    assert len(out["first"]["rows"]) == 20 and out["more"]["more"] is False and len(out["more"]["rows"]) == 25
    assert out["focus"] == "Open"  # the keyboard goes to the first new row
    assert out["waits"] == [300]
    assert out["none"]["rows"] == ["No earlier descriptions match “hexagon”."] and out["none"]["find"]
    assert out["none"]["title"] == "Earlier descriptions (25)"  # the count is of everything saved, not of the matches
    assert out["latest"] == 1
    assert out["asked"] == [
        "/api/history?kind=transcripts&q=&offset=0&limit=20", "/api/history?kind=descriptions&q=&offset=0&limit=20",
        "/api/history?kind=descriptions&q=&offset=20&limit=20", "/api/history?kind=descriptions&q=hexagon&offset=0&limit=20",
        "/api/history?kind=descriptions&q=hexagon&offset=0&limit=20", "/api/history?kind=descriptions&q=hexagon&offset=0&limit=20",
        "/api/history?kind=transcripts&q=&offset=0&limit=20"]


@needs_node
def test_open_draws_a_saved_one_again_from_older_files_too():
    code = page(*words(), js_function("platformOf"), js_const_block("PLATFORMS"), js_const("safeLink"), js_function("appFile"),
                js_const("fileEntry"), js_function("savedWhere"), js_function("movedDescription"), js_function("listedFiles"),
                js_function("savedTranscript"), js_function("savedDescription"), "let savedCards = 0;", js_function("openEarlier"), """
    const tCards = new Map(), vCards = new Map();
    const shown = [];
    const showCard = card => shown.push(card.tag);
    const addTranscriptCard = (job, options, atEnd, facts, saved) => { const e = { card: h('t-card'), job, saved }; tCards.set(job.id, e); return e; };
    const addDescribeCard = (job, options, atEnd, saved) => { const e = { card: h('v-card'), job, saved }; vCards.set(job.id, e); return e; };
    async function main({ files, where }) {
      globalThis.fetch = async url => (url in files ? { ok: true, json: async () => files[url] } : { ok: false });
      const item = (kind, n) => ({ kind, json_url: `/f/${n}`, saved_at: '2026-12-03T10:00:00+01:00', ...(where[n] || {}) });
      await openEarlier('transcripts', item('transcripts', 'new'));
      await openEarlier('transcripts', item('transcripts', 'new'));      // open already: shown again, not added twice
      await openEarlier('transcripts', item('transcripts', 'old'));
      await openEarlier('transcripts', item('transcripts', 'odd'));
      await openEarlier('descriptions', item('descriptions', 'desc'));
      await openEarlier('descriptions', item('descriptions', 'moved'));
      await openEarlier('transcripts', item('transcripts', 'missing'));
      await openEarlier('transcripts', item('transcripts', 'desc'));     // not a transcript
      await openEarlier('descriptions', item('descriptions', 'broken'));
      const t = [...tCards.values()], v = [...vCards.values()];
      return { shown, toasts, jobs: [...t, ...v].map(e => ({ id: e.job.id, status: e.job.status, url: e.job.url, saved: e.saved })),
        // what the cards draw (a transcript card makes its result with savedTranscript)
        newer: savedTranscript(t[0].job.result), older: savedTranscript(t[1].job.result), odd: savedTranscript(t[2].job.result),
        own: savedTranscript(files['/f/new']), desc: v[0].job.result, moved: v[1].job.result };
    }""")
    entry = lambda path: {"name": path.rsplit("/", 1)[-1], "path": path, "url": "/api/files/" + path.replace(" ", "%20"), "kind": "video"}
    then = {"folder": "Transcripts/a.txt", "txt": entry("Transcripts/a.txt"), "json": entry("Transcripts/a.json")}
    new = {**sample(), "saved": then}
    old = {"url": "javascript:alert(1)", "title": "", "text": "Old words here.", "source": None, "notes": ["kept", 3],
           "segments": [{"start": 0, "text": "Old words"}, {"start": "x", "text": "dropped"}, {"start": 2, "end": 3, "text": "here."}]}
    desc = {"url": "https://www.youtube.com/watch?v=abc", "title": "A description", "notes": None,
            "files": {"txt": {"name": "d.txt", "url": "/api/files/Video descriptions/d/description.txt"},
                      "bad": {"name": "x", "url": "https://elsewhere.example/x"}, "odd": "x"},
            "moments": [{"start": 0, "frames": [{"url": "/api/files/f.jpg"}, {"url": "javascript:x"}]}, {"start": None}, "x"]}
    # A description whose folder was renamed after it was saved, with odd parts an older or edited file may have
    was = "Video descriptions/Bees"
    moved = {"url": "https://www.youtube.com/watch?v=abc", "title": "Bees", "thumbnail": f"/api/files/{was.replace(' ', '%20')}/frames/f1.jpg",
             "files": {"txt": entry(f"{was}/description.txt"), "json": entry(f"{was}/description.json"), "csv": entry(f"{was}/shot list.csv")},
             "moments": [{"start": 0, "frames": [{"url": f"/api/files/{was.replace(' ', '%20')}/frames/f1.jpg", "t": 0}]}],
             "transcript": {"source": "YouTube captions", "segments": [{"start": 1, "text": "Hi."}, {"start": "x", "text": "no"}, "x"]},
             "summary": {"overview": "A", "people": "x", "key_moments": [{"time": 0, "what": "a"}, "junk"]},
             "pacing": {"cuts": 1, "longest": "no"}, "people": {"a": 1}}
    where = {"new": {"folder": "Transcripts/a (renamed).txt", "txt": entry("Transcripts/a (renamed).txt"),
                     "json": entry("Transcripts/a (renamed).json")},
             "old": {"folder": "Transcripts/old.json", "txt": None, "json": entry("Transcripts/old.json")},
             "odd": {"folder": 3, "txt": "x"},
             "moved": {"folder": "Video descriptions/Bees (2)/description.txt", "json": entry("Video descriptions/Bees (2)/description.json")}}
    files = {"/f/new": new, "/f/old": old, "/f/odd": {"text": "Odd one."}, "/f/desc": desc, "/f/moved": moved,
             "/f/broken": {"moments": "no"}}
    out = run_js(code, {"files": files, "where": where})
    assert out["shown"] == ["t-card", "t-card", "t-card", "t-card", "v-card", "v-card"]
    assert out["toasts"] == ["Couldn't open it. Was the file moved or deleted?"] * 3
    at = "2026-12-03T10:00:00+01:00"
    assert out["jobs"] == [
        {"id": "saved-1", "status": "done", "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "saved": {"from": "/f/new", "at": at}},
        {"id": "saved-2", "status": "done", "url": "", "saved": {"from": "/f/old", "at": at}},
        {"id": "saved-3", "status": "done", "url": "", "saved": {"from": "/f/odd", "at": at}},
        {"id": "saved-4", "status": "done", "url": "https://www.youtube.com/watch?v=abc", "saved": {"from": "/f/desc", "at": at}},
        {"id": "saved-5", "status": "done", "url": "https://www.youtube.com/watch?v=abc", "saved": {"from": "/f/moved", "at": at}},
    ]
    newer, older, odd = out["newer"], out["older"], out["odd"]
    assert newer["paragraphs"] == new["paragraphs"] and newer["stats"] == new["stats"]
    # Saved in Transcripts and Show in folder lead where the files are now (the list says), not where they were
    assert newer["saved"] == {**where["new"], "saved_at": at}
    assert out["own"]["saved"] == then  # a result just made: its own
    # An older file: no paragraphs (Every line instead), the words counted, a safe link only, odd parts left out
    assert "paragraphs" not in older and older["url"] is None and older["title"] == "Untitled"
    assert older["segments"] == [{"start": 0, "end": 0, "text": "Old words"}, {"start": 2, "end": 3, "text": "here."}]
    assert older["stats"] == {"words": 3} and older["source"] == "" and older["notes"] == ["kept"] and older["platform_name"] == "Web"
    # Its .txt was deleted: the .json is what's saved (and shown in its folder)
    assert older["saved"] == {"folder": "Transcripts/old.json", "txt": None, "json": where["old"]["json"], "saved_at": at}
    assert "saved" not in odd  # nothing the app can show in a folder
    d, m = out["desc"], out["moved"]
    assert d["files"] == {"txt": desc["files"]["txt"]} and d["notes"] == []
    assert d["moments"] == [{"start": 0, "end": 0, "frames": [{"url": "/api/files/f.jpg"}]}]
    assert d["transcript"] is None and d["summary"] is None and d["pacing"] is None and d["people"] == []
    # The renamed folder: every link leads into it now
    now = "Video%20descriptions/Bees%20(2)"
    assert m["files"]["txt"] == {**moved["files"]["txt"], "path": "Video descriptions/Bees (2)/description.txt",
                                 "url": f"/api/files/{now}/description.txt"}
    assert m["files"]["csv"]["url"] == f"/api/files/{now}/shot%20list.csv" and m["files"]["json"]["url"] == f"/api/files/{now}/description.json"
    assert m["moments"][0]["frames"] == [{"url": f"/api/files/{now}/frames/f1.jpg", "t": 0}] and m["thumbnail"] == f"/api/files/{now}/frames/f1.jpg"
    assert m["transcript"]["segments"] == [{"start": 1, "end": 1, "text": "Hi."}]
    assert m["summary"]["people"] == [] and m["summary"]["key_moments"] == [{"time": 0, "what": "a"}]
    assert m["pacing"]["longest"] == [] and m["people"] == []


def test_reopened_cards_say_when_they_were_saved_and_keep_their_next_steps():
    js = read("app.js")
    draw, describe = js_function("drawTranscript"), js_function("drawDescription")
    for code in (draw, describe):
        assert "savedOn && h('li', { text: `Saved on ${savedOn}.` })" in code and "savedDay(entry.saved.at, true)" in code
    assert "!entry.job.upload_id && r.url ? nextSteps(r, video ? ['describe', 'download', 'channel'] : ['channel']) : null" in draw
    assert "!entry.job.upload_id && r.platform !== 'upload' && r.url ? nextSteps(r, ['download', 'channel']) : null" in describe
    assert "entry.result = entry.saved ? savedTranscript(job.result) : job.result;" in js_function("renderTranscript")
    # Saved in Transcripts, and Show in folder through the app's own way (POST /api/open-folder)
    assert "icon('check'), 'Saved in Transcripts')" in draw
    assert "btn('Show in folder', () => openFolder(saved.folder || savedFile.path), 'btn small ghost', 'folder'," in draw
    assert "const savedFile = r.saved && typeof r.saved === 'object' ? [r.saved.txt, r.saved.json].find(fileEntry) : null;" in draw
    # A finished transcript or description: the list and its count are asked for again
    assert "if (finished) earlierChanged('transcripts');" in js_function("renderTranscript")
    assert "if (finished) earlierChanged('descriptions');" in js_function("renderDescribe")
    assert "for (const kind of Object.keys(EARLIER)) loadEarlier(kind);" in js


# ---------------------------------------------------------------- the page and its look

def test_the_earlier_sections_and_header_buttons_on_the_page():
    html = read("index.html")
    for p, noun in (("t", "transcripts"), ("v", "descriptions")):
        section = re.search(rf'<details class="card earlier" id="{p}-earlier" hidden>(.*?)</details>', html, re.S).group(1)
        assert f'<span id="{p}-earlier-title">Earlier {noun}</span>' in section
        assert f'<input type="search" id="{p}-earlier-q" placeholder="Find by title, channel or words said…"' in section
        assert f'<button class="btn small" id="{p}-earlier-more" type="button" hidden>Show more</button>' in section
        # Under the results
        assert html.index(f'id="{p}-results"') < html.index(f'id="{p}-earlier"')
    assert ('<button class="btn small" id="t-copy-hooks" type="button" title="The first seconds of every video: its title, '
            "views and link, then what's said\">Copy all hooks</button>") in html
    assert html.index('id="t-copy-all"') < html.index('id="t-copy-hooks"') < html.index('id="t-save-all"')
    assert "Each transcript is also saved as a .txt file in your Social Toolkit folder, under Transcripts." in html


def test_the_new_parts_have_their_look_in_light_dark_and_narrow_windows():
    css = read("style.css")
    rule = lambda sel: re.search(re.escape(sel) + r" \{([^}]*)\}", css).group(1)
    assert "background" in rule("mark.hook") and "var(--accent-wash)" in rule(".hook-bar")
    assert "@media (prefers-color-scheme: dark) { mark.hook {" in css
    assert "max-height: none" in rule(".transcript.full")
    assert "grid-template-columns: 96px minmax(0, 1fr) auto" in rule(".earlier-row")
    narrow = css.split("@media (max-width: 760px)", 1)[1]
    assert ".earlier-row" in narrow.split("\n}\n", 1)[0]
    assert ".restart-note" in css and ".said-tools" in css and ".seg button[aria-pressed=\"true\"]" in css


def test_the_new_words_are_plain():
    """Visible words of this round: no developer terms."""
    js, html = read("app.js"), read("index.html")
    start, end = js.index("const TIMES = [['none'"), js.index("// ------------------------------------------------------------------ downloads")
    parts = [js[start:end], js_function("drawDescription"), js_function("avTable"), js_function("copyAvTable"),
             js[js.index("// ------------------------------------------------------------------ earlier"):js.index("// ------------------------------------------------------------------ analytics")],
             js_function("restartNote")]
    shown = []
    for part in parts:
        # Comments out (not the // in a link), then the strings on each line
        part = re.sub(r"/\*.*?\*/", "", part, flags=re.S)
        part = re.sub(r"(?m)(^|[;{}(),]\s*)//.*$", r"\1", part)
        shown += re.findall(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\\n]|\\.)*)`", part)
    words_ = " ".join(w for group in shown for w in group if " " in w)
    for said in ("Hook copied (${words})", "Copy A/V table", "Redo with AI", "Set up AI transcription", "Saved on ${savedOn}.",
                 "Couldn't open it. Was the file moved or deleted?", "Table copied. Paste it into Google Docs or Word."):
        assert said in words_, said  # the words on the page are the ones looked through
    for term in ("JSON", "API", "localStorage", "session", "clipboard item", "HTML", "TSV", "null", "undefined", "fetch",
                 "error code", "parse", "endpoint", "Whisper"):
        assert term not in words_, term
    assert "Nothing saved yet. Every description you make is kept here and in your Social Toolkit folder, under Video descriptions." in js
    assert "No earlier ${e.noun} match “${state.q}”." in js
