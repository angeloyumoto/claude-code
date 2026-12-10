"""Use Social Toolkit in Claude, and Connect NexLev: the page. The two Settings cards, their rows in "What's set up"
and "About this computer's setup", where notes about them send the user, and the README.

Most checks read web/index.html, web/app.js and web/style.css. Some run pieces of app.js in Node.js (skipped when it
isn't installed): the rows, each state of the two cards, the Connect button with a stand-in browser tab, and the
asking every 2 seconds with a stand-in clock. Nothing here reaches Claude, NexLev or any other server. The browser
checks (every state, light and dark, 1280 and 390 px, the keyboard) were done with Playwright against the real app
with a stand-in NexLev (tests/fake_nexlev.py).
"""

import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from toolkit import claude_setup, nexlev, server, settings, transcripts

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs Node.js to run pieces of the page's code")

# Words that mean nothing to the people using the app (the brief's list): never on the page.
DEVELOPER_WORDS = re.compile(r"\b(MCP|OAuth|tokens?|stdio|JSON|endpoints?)\b", re.I)


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def js_function(name: str) -> str:
    """The source of one of app.js's functions (they sit two spaces in, inside the page's closure)."""
    js = read("app.js")
    start = re.search(rf"^  (async )?function {name}\(", js, re.M).start()
    return js[start:js.index("\n  }\n", start) + 5]


def js_const(name: str) -> str:
    """A one-line `const name = ...;` from app.js."""
    return re.search(rf"^  const {name} = .*;$", read("app.js"), re.M).group(0)


def js_const_block(name: str) -> str:
    """A `const name = ...;` from app.js that runs over more than one line."""
    js = read("app.js")
    start = re.search(rf"^  const {name} = ", js, re.M).start()
    return js[start:js.index(";\n", start) + 2]


def js_between(start: str, end: str) -> str:
    """app.js from the line that starts with `start` up to (not including) the line that starts with `end`."""
    js = read("app.js")
    begin = js.index("\n" + start) + 1
    return js[begin:js.index("\n" + end, begin) + 1]


def run_js(code: str, data):
    """Runs `code` in Node.js: its main(data) gets `data` and returns what is checked."""
    script = code + "\nconst data = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" \
                    "Promise.resolve(main(data)).then(out => process.stdout.write(JSON.stringify(out)));\n"
    done = subprocess.run([NODE, "-e", script], input=json.dumps(data), capture_output=True, text=True,
                          timeout=60, check=True)
    return json.loads(done.stdout)


def settings_section() -> str:
    page = read("index.html")
    return page[page.index('id="tab-settings"'):page.index("</section>", page.index('id="tab-settings"'))]


def card(card_id: str) -> str:
    """One Settings card's markup, up to the next card."""
    page = settings_section()
    start = page.index(f'id="{card_id}"')
    end = page.find('<div class="card setting"', start)
    return page[start:end if end > 0 else len(page)]


class Elements(HTMLParser):
    """Each start tag with its attributes, and the text the page shows (what a person reads)."""

    def __init__(self, markup: str):
        super().__init__()
        self.tags, self.words, self._skip = [], [], 0
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.words.append(" ".join(data.split()))

    def by_id(self, element_id: str) -> tuple[str, dict]:
        found = [(tag, attrs) for tag, attrs in self.tags if attrs.get("id") == element_id]
        assert len(found) == 1, element_id
        return found[0]

    def text(self) -> str:
        return " ".join(self.words)


def element_text(markup: str, element_id: str) -> str:
    """The text inside the element with this id (it must be a <p>, <span>, <h2>, <h3>, <label> or <summary>)."""
    m = re.search(rf'<(\w+)[^>]*\bid="{element_id}"[^>]*>(.*?)</\1>', markup, re.S)
    return " ".join(re.sub(r"<[^>]+>", "", m.group(2)).split())


# ---------------------------------------------------------------- the cards in Settings

def test_the_two_cards_come_after_the_ai_cards():
    ids = re.findall(r'<div class="card setting" id="([\w-]+)"', settings_section())
    assert ids.index("s-transcribe") + 1 == ids.index("s-claude") == ids.index("s-nexlev") - 1
    assert ids.index("s-nexlev") + 1 == ids.index("s-login")
    for card_id, title in (("s-claude", claude_setup.CARD), ("s-nexlev", "NexLev")):
        markup = card(card_id)
        # A titled region (Escape and screen readers name it), with the "Saved" note next to the title
        assert f'role="region" aria-labelledby="{card_id}-title"' in markup
        assert (f'<div class="card-head"><h2 id="{card_id}-title">{title}</h2><span class="saved-note" '
                f'aria-live="polite"></span></div>') in markup


def test_the_claude_card_says_what_it_is_and_where_it_works():
    markup = card("s-claude")
    texts = Elements(markup).words
    assert "Ask Claude for transcripts, downloads and channel numbers right in a chat, while this app is open." in texts
    assert ("It works in the Claude desktop app and in Claude Code on this computer, not in claude.ai in a web "
            "browser or in the Claude phone app.") in texts
    # Its own names are the ones Claude quotes back to the user when it isn't allowed something
    assert f"> {claude_setup.SPEND_SWITCH}</label>" in markup
    assert f'<label class="field" for="s-claude-per-day">{claude_setup.PER_DAY_LABEL}</label>' in markup
    for text in (claude_setup.paid_refusal("gemini"), claude_setup.limit_refusal(10, 10, 1)):
        assert claude_setup.CARD in text or claude_setup.SPEND_SWITCH in text or claude_setup.PER_DAY_LABEL in text


def test_the_claude_cards_buttons_answer_in_the_card():
    markup = card("s-claude")
    page = Elements(markup)
    assert page.by_id("s-claude-add") == ("button", {"type": "button", "class": "btn primary", "id": "s-claude-add"})
    assert element_text(markup, "s-claude-add") == "Add to Claude app"
    assert page.by_id("s-claude-test")[1]["class"] == "btn" and element_text(markup, "s-claude-test") == "Test"
    for result in ("s-claude-result", "s-claude-config-result"):
        assert page.by_id(result) == ("div", {"class": "card-result", "id": result, "aria-live": "polite"})
    js = read("app.js")
    assert "const r = await api.post('/api/claude/bundle');" in js
    assert "() => api.post('/api/claude/test'), said));" in js
    assert "() => api.post('/api/claude/config', { action })," in js
    # What each did: the answer's own message, in the card (a saved file Claude didn't open is a note, not a tick)
    action = js_function("claudeAction")
    assert "cardResult(where, 'wait', [waiting]);" in action
    assert "const kind = !r.ok ? 'bad' : r.opened === false ? 'note' : 'ok';" in action
    assert "cardResult(where, 'bad', [err.message]);" in action and "loadClaudeSetup();" in action
    assert "busyButton(button," in action  # a second click while it works does nothing
    busy = js_function("busyButton")
    assert "button.setAttribute('aria-disabled', 'true');" in busy and "removeAttribute('aria-disabled')" in busy


def test_other_ways_is_closed_and_has_the_settings_file_and_claude_code():
    markup = card("s-claude")
    other = markup[markup.index('<details class="other-ways" id="s-claude-other">'):markup.index("</details>")]
    assert "<details class=\"other-ways\" id=\"s-claude-other\">\n          <summary>Other ways</summary>" in other
    assert "<h3>Add it to Claude's settings file instead</h3>" in other and "<h3>Claude Code</h3>" in other
    assert re.search(r'id="s-claude-config-add" aria-label="[^"]+">Add</button>\s*<button type="button" '
                     r'class="btn small" id="s-claude-config-remove" aria-label="[^"]+">Remove</button>', other)
    # Tabbing doesn't read the headings: each button's name says what it does, starting with its visible word
    names = {i: Elements(other).by_id(i)[1]["aria-label"]
             for i in ("s-claude-config-add", "s-claude-config-remove", "s-claude-command-copy")}
    assert names == {"s-claude-config-add": "Add Social Toolkit to Claude's settings file",
                     "s-claude-config-remove": "Remove Social Toolkit from Claude's settings file",
                     "s-claude-command-copy": "Copy the Claude Code line"}
    assert '<p class="small file-line" id="s-claude-file"></p>' in other  # the file and "Social Toolkit is in it."
    box = Elements(other).by_id("s-claude-command")
    assert box[0] == "textarea" and "readonly" in box[1] and box[1]["aria-label"]
    assert Elements(other).by_id("s-claude-command-copy")[0] == "button"
    # The settings file's answer shows the file and the backup made before the change
    js = read("app.js")
    assert "['File: ', pathCode(r.file)]" in js and "['Backup of the file from before: ', pathCode(r.backup)]" in js


def test_the_claude_code_copy_button_looks_like_the_examples_copy_buttons():
    examples = re.search(r"btn\('Copy', \(\) => copyText\(text\), '([\w ]+)', '(\w+)'", js_function("drawClaude"))
    assert examples, "the examples' Copy buttons"
    assert Elements(card("s-claude")).by_id("s-claude-command-copy")[1]["class"] == examples.group(1)
    assert f"$('#s-claude-command-copy').prepend(icon('{examples.group(2)}'));" in read("app.js")


REMOVE_FROM_CLAUDE_CODE = f"claude mcp remove {claude_setup.SERVER_NAME} -s user"


def test_after_moving_the_folder_claude_code_users_are_told_to_take_the_old_one_out_first():
    """Claude Code refuses the card's line while Social Toolkit is already in it ("already exists"), and keeps the old,
    moved folder. The card and the README say how to take the old one out first."""
    # The same name and the same place (every folder) as the line that adds it
    assert f" --scope user {claude_setup.SERVER_NAME} -- " in claude_setup.code_command("/a/python", "/a/toolkit_mcp.py")
    markup = card("s-claude")
    other = markup[markup.index('<details class="other-ways" id="s-claude-other">'):markup.index("</details>")]
    claude_code = other[other.index("<h3>Claude Code</h3>"):]
    assert claude_code.index('id="s-claude-command-copy"') < claude_code.index('id="s-claude-command-again"')
    assert element_text(claude_code, "s-claude-command-again") == (
        f"If Claude Code says {claude_setup.SERVER_NAME} already exists (after you moved the Social Toolkit folder, for "
        f"example), first run {REMOVE_FROM_CLAUDE_CODE}, then the line above again.")
    assert f"<code>{REMOVE_FROM_CLAUDE_CODE}</code>" in claude_code  # shown as a command, one click selects it all
    assert ".way p code { user-select: all; }" in read("style.css")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    moved = next(line for line in readme.splitlines() if line.startswith("| You moved the `social-toolkit` folder"))
    assert f"For Claude Code, run `{REMOVE_FROM_CLAUDE_CODE}` in a terminal" in moved


def test_no_claude_app_links_to_its_download_page():
    markup = card("s-claude")
    get = markup[markup.index('id="s-claude-get"'):]
    get = get[:get.index("</p>")]
    assert ('hidden>The Claude app isn\'t on this computer yet. <a href="https://claude.ai/download" target="_blank" '
            'rel="noopener noreferrer">Get the Claude app</a>, open it once, then press Add to Claude app.') in get
    # The app's own words for the same thing (in the answer to Add to Claude app)
    assert claude_setup.DOWNLOAD_CLAUDE.startswith("The Claude app isn't on this computer yet.")


def test_paid_services_switch_and_the_daily_number():
    markup = card("s-claude")
    page = Elements(markup)
    assert page.by_id("s-claude-spend")[1] == {"type": "checkbox", "id": "s-claude-spend",
                                               "aria-describedby": "s-claude-spend-hint"}
    assert element_text(markup, "s-claude-spend-hint") == (
        "Describing videos with Claude, Gemini or OpenAI, and transcribing with Groq or OpenAI, are billed to your "
        "own accounts.")
    low, high = settings.INT_KEYS["claude_describe_per_day"]
    number = page.by_id("s-claude-per-day")[1]
    assert (number["type"], number["min"], number["max"], number["step"]) == ("number", str(low), str(high), "1")
    assert number["aria-describedby"] == "s-claude-left"  # "N left today" is read with it
    assert "<h3>Try asking Claude:</h3>" in markup and 'id="s-claude-examples"' in markup


def test_the_nexlev_card_when_not_connected():
    markup = card("s-nexlev")
    page = Elements(markup)
    off = markup[markup.index('<div class="nexlev-part" id="s-nexlev-off">'):
                 markup.index('<div class="nexlev-part" id="s-nexlev-on"')]
    assert Elements(off).words[:2] == [
        "Connect your NexLev account to get YouTube captions through NexLev when YouTube blocks this app. Each time "
        "counts toward your NexLev allowance, the same one Claude uses.", "Connect NexLev"]
    assert page.by_id("s-nexlev-connect")[1]["class"] == "btn primary"
    assert page.by_id("s-nexlev-state") == ("div", {"class": "card-result", "id": "s-nexlev-state",
                                                    "aria-live": "polite"})
    assert "hidden" in page.by_id("s-nexlev-on")[1] and "hidden" not in page.by_id("s-nexlev-off")[1]


def test_the_nexlev_card_when_connected():
    markup = card("s-nexlev")
    page = Elements(markup)
    on = markup[markup.index('<div class="nexlev-part" id="s-nexlev-on"'):]
    assert page.by_id("s-nexlev-account")[1] == {"class": "connected-as", "id": "s-nexlev-account", "tabindex": "-1"}
    assert element_text(markup, "s-nexlev-disconnect") == "Disconnect"
    confirm = page.by_id("s-nexlev-confirm")[1]
    assert confirm["role"] == "group" and confirm["aria-labelledby"] == "s-nexlev-confirm-text" and "hidden" in confirm
    assert element_text(markup, "s-nexlev-confirm-text") == (
        "Disconnect NexLev from Social Toolkit? This doesn't change NexLev in Claude.")
    assert page.by_id("s-nexlev-confirm-yes")[1]["class"] == "btn small danger-text"
    assert element_text(markup, "s-nexlev-confirm-no") == "Cancel"
    # "Use NexLev for YouTube captions": the app's three choices, in its order, the recommended one first
    assert element_text(markup, "s-nexlev-captions-label") == "Use NexLev for YouTube captions"
    assert '<div class="radio-cards list stack" role="radiogroup" aria-labelledby="s-nexlev-captions-label">' in on
    choices = re.findall(r'<input type="radio" name="nexlev_captions" value="(\w+)">([^<]+)</span>', on)
    assert choices == [("blocked", "Only when YouTube blocks this app (recommended)"),
                       ("first", "Always, before YouTube"), ("off", "Never")]
    assert tuple(value for value, _ in choices) == settings.NEXLEV_CAPTIONS == nexlev.CAPTION_MODES
    assert settings.DEFAULTS["nexlev_captions"] == "blocked"
    assert ("Each time counts toward your NexLev allowance, the same one Claude uses. Free NexLev accounts get 5 a "
            "day.") in Elements(on).words


def test_no_developer_words_on_the_page_for_the_new_parts():
    # What the two cards show (the Claude Code line that takes Social Toolkit out is a command to type, as it is)
    shown = Elements(card("s-claude") + card("s-nexlev")).text().replace(REMOVE_FROM_CLAUDE_CODE, "")
    assert not DEVELOPER_WORDS.search(shown), DEVELOPER_WORDS.search(shown)
    for tag, attrs in Elements(card("s-claude") + card("s-nexlev")).tags:
        for name in ("aria-label", "title", "placeholder"):
            assert not DEVELOPER_WORDS.search(attrs.get(name) or ""), (tag, attrs)
    # Every sentence the page's code writes about them (a string with a space in it is text a person reads)
    code = (js_between("  // ---- results in a card", "  // ---- filling the form")
            + js_between("    // NexLev and the Claude app", "    // Not a problem")
            + js_function("renderStatusList") + js_function("settingsTarget"))
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)  # comments aren't shown (and may say anything)
    code = re.sub(r"(^|[\s;,)}])//[^\n]*", r"\1", code)
    strings = re.findall(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`([^`]*)`", code)
    sentences = [part for groups in strings for part in groups if " " in part]
    assert len(sentences) > 30
    for sentence in sentences:
        assert not DEVELOPER_WORDS.search(sentence), sentence
    # The few words the app sends that the page shows as they are (the Claude Code line is a command to copy)
    for text in (claude_setup.NOT_INSTALLED, claude_setup.DOWNLOAD_CLAUDE, nexlev.CONNECT_AGAIN,
                 transcripts.NEXLEV_SOURCE, transcripts.NEXLEV_USED, *claude_setup.EXAMPLES):
        assert not DEVELOPER_WORDS.search(text), text


# ---------------------------------------------------------------- saving

def auto_save_fields() -> dict:
    js = read("app.js")
    table = js[js.index("const AUTO_SAVE = {"):js.index("};", js.index("const AUTO_SAVE = {"))]
    return dict(re.findall(r"'(#[\w-]+)': \(\) => \(\{ (\w+):", table))


def test_the_new_settings_save_themselves():
    fields = auto_save_fields()
    assert fields["#s-claude-spend"] == "claude_can_spend" and fields["#s-claude-per-day"] == "claude_describe_per_day"
    js = read("app.js")
    assert "'#s-claude-spend': () => ({ claude_can_spend: $('#s-claude-spend').checked })," in js  # true or false
    assert "'#s-claude-per-day': () => ({ claude_describe_per_day: $('#s-claude-per-day').valueAsNumber })," in js
    assert "saveChoice('nexlev_captions', 'nexlev_captions', () => {});" in js
    assert (settings.DEFAULTS["claude_can_spend"], settings.DEFAULTS["claude_describe_per_day"]) == (False, 10)
    fill = js_function("fillSettings")
    assert "$('#s-claude-spend').checked = s.claude_can_spend === true;" in fill
    assert "$('#s-claude-per-day').value = s.claude_describe_per_day ?? '';" in fill
    assert """for (const r of $$('input[name="nexlev_captions"]')) r.checked = r.value === (s.nexlev_captions || 'blocked');""" in fill
    save = js_function("autoSave")
    # The number box shows what was kept, goes back to it when refused, and "N left today" follows it
    assert "if (el.type === 'number' && el.valueAsNumber === value) el.value = s[field] ?? '';" in save
    assert "if (el.id === 's-claude-per-day') loadClaudeSetup();" in save
    assert "if (el.type === 'checkbox') el.checked = field in SETTINGS ? SETTINGS[field] !== false : el.defaultChecked;" in save


@pytest.mark.parametrize("typed", [None, 0, 101, 2.5, True])
def test_the_app_refuses_a_daily_number_it_cant_use_in_words(typed):
    # An empty box is NaN in the page, which goes out as null
    from fastapi.testclient import TestClient

    with TestClient(server.app, base_url="http://127.0.0.1:8765") as client:
        r = client.post("/api/settings", json={"claude_describe_per_day": typed}, headers={"X-Toolkit": "1"})
        assert r.status_code == 400 and r.json()["detail"] == "Type a whole number from 1 to 100."
        assert client.post("/api/settings", json={"claude_describe_per_day": 25},
                           headers={"X-Toolkit": "1"}).json()["claude_describe_per_day"] == 25


# ---------------------------------------------------------------- running the page's code

# Enough of a page for the code under test: elements with a class, text, attributes, handlers, children, hidden,
# disabled, a value and the keyboard focus.
DOM = r"""
class Node {}
class Text extends Node { constructor(t) { super(); this.data = t; } get textContent() { return this.data; } }
class El extends Node {
  constructor(tag) { super(); this.tag = tag; this.kids = []; this.attrs = {}; this.className = ''; this.on = {};
    this.hidden = false; this.disabled = false; this.value = ''; this.parent = null; }
  set textContent(v) { this.kids = [new Text(String(v))]; }
  get textContent() { return this.kids.map(k => k.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = v; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, fn) { this.on[type] = fn; }
  append(...kids) { for (const k of kids) { if (k instanceof El) k.parent = this; this.kids.push(k); } }
  contains(other) { for (let el = other; el; el = el.parent) if (el === this) return true; return false; }
  focus() { document.activeElement = this; }
  get classList() {
    const el = this, names = () => el.className.split(' ').filter(Boolean);
    const set = list => { el.className = list.join(' '); };
    return { contains: c => names().includes(c), add: c => { if (!names().includes(c)) set([...names(), c]); },
      remove: c => set(names().filter(n => n !== c)),
      toggle: (c, on = !names().includes(c)) => { set([...names().filter(n => n !== c), ...(on ? [c] : [])]); return on; } };
  }
  all(test) { return this.kids.flatMap(k => (k instanceof El ? [...(test(k) ? [k] : []), ...k.all(test)] : [])); }
}
const document = { createElement: tag => new El(tag), createTextNode: t => new Text(t), activeElement: null,
  body: new El('body'), hidden: false };
const icon = name => h('i', { class: 'icon-' + name });
let replaceKids = (el, kids) => { el.kids = []; el.append(...h('div', null, kids).kids); };
const PAGE = {};
// An element by its selector ("#s-nexlev-state a": the first link in it); a new one the first time
const $ = sel => {
  const [outer, inner] = sel.split(' ');
  if (inner) return $(outer).all(e => e.tag === inner)[0] || null;
  return PAGE[sel] || (PAGE[sel] = new El(sel));
};
// The texts of an element's lines (a card's answer: one per line), and its links
const lines = el => { const box = el.all(e => e.className === 'lines')[0]; return box ? box.kids.map(k => k.textContent) : []; };
const links = el => el.all(e => e.tag === 'a').map(a => ({ text: a.textContent, ...a.attrs }));
"""


def page_code(*parts: str) -> str:
    return "\n".join([DOM, js_function("h"), *parts])


@needs_node
def test_a_cards_answer_has_a_mark_and_its_lines():
    code = page_code(
        "let STATUS = { start_file: 'Start-Windows' };", js_const("startFile"), js_function("fileSafe"),
        js_function("cardResult"), js_const("pathCode"),
        """function main(cases) {
          return cases.map(([kind, parts]) => {
            const el = new El('div');
            cardResult(el, kind, parts.map(p => (Array.isArray(p) ? p.map(x => (x && x.code ? pathCode(x.code) : x)) : p)));
            return { cls: el.className, mark: (el.kids[0] && el.kids[0].tag === 'i') ? el.kids[0].className : null,
                     lines: lines(el), nowrap: el.all(e => e.className === 'nowrap').map(e => e.textContent),
                     code: el.all(e => e.tag === 'code').map(e => e.textContent), empty: el.kids.length === 0 };
          });
        }""")
    got = run_js(code, [
        ["ok", ["It works: Claude can use 10 Social Toolkit tools."]],
        ["bad", ["Close Social Toolkit and open it again with Start-Windows to finish installing it."]],
        ["note", ["Saved it.", ["File: ", {"code": "C:\\Users\\Sam\\a b.json"}], None, False]],
        ["wait", ["Starting it the way Claude does… (up to 30 seconds)"]],
        ["", ["gone"]],
    ])
    assert got[0] == {"cls": "card-result ok", "mark": "icon-check", "lines": [
        "It works: Claude can use 10 Social Toolkit tools."], "nowrap": [], "code": [], "empty": False}
    assert got[1]["cls"] == "card-result bad" and got[1]["mark"] == "icon-alert"
    assert got[1]["nowrap"] == ["Start-Windows"]  # the Start file's name isn't split at its hyphen
    assert got[2]["mark"] == "icon-info" and got[2]["lines"] == ["Saved it.", "File: C:\\Users\\Sam\\a b.json"]
    assert got[2]["code"] == ["C:\\Users\\Sam\\a b.json"]  # a path stands out, and long ones wrap (see style.css)
    assert got[3]["cls"] == "card-result wait" and got[3]["mark"] is None  # no mark while it works
    assert got[4] == {"cls": "card-result", "mark": None, "lines": [], "nowrap": [], "code": [], "empty": True}


def claude_card(cases: list) -> list:
    """drawClaude for each [status, the answer of /api/claude/setup]: what the card shows."""
    code = page_code(
        "let STATUS = null, CLAUDE_SETUP = null; const copied = [];",
        "const copyText = text => copied.push(text);",
        js_const_block("btn"), js_const("nf"), js_const("startFile"), js_function("fileSafe"), js_const("pathCode"),
        js_const("claudePartReady"), js_const("CLAUDE_BUTTONS"), js_function("drawClaude"),
        """function main(cases) {
          return cases.map(([status, info]) => {
            for (const k of Object.keys(PAGE)) delete PAGE[k];
            STATUS = status; CLAUDE_SETUP = info; copied.length = 0;
            drawClaude();
            const examples = $('#s-claude-examples').kids.map(li => {
              const button = li.all(e => e.tag === 'button')[0];
              button.on.click();
              return [li.all(e => e.className === 'example-text')[0].textContent, button.textContent,
                      button.attrs['aria-describedby'], li.all(e => e.className === 'example-text')[0].attrs.id];
            });
            return {
              install: $('#s-claude-install').hidden ? null : $('#s-claude-install').textContent,
              disabled: CLAUDE_BUTTONS.filter(sel => $(sel).disabled),
              get: !$('#s-claude-get').hidden, file: $('#s-claude-file').textContent,
              inFile: $('#s-claude-file').all(e => e.className === 'in-file').length === 1,
              command: $('#s-claude-command').value, tryShown: !$('#s-claude-try').hidden, examples, copied: [...copied],
              left: $('#s-claude-left').textContent,
            };
          });
        }""")
    return run_js(code, cases)


WINDOWS = {"platform": "win32", "start_file": "Start-Windows", "mcp": True}
# What the Start file says while it waits a day before trying a part again (run.py), and what the cards say about it
TRY_TOMORROW = ("If the black window then says the app will try again tomorrow, this part failed to install on the last "
                "few starts: start the app again tomorrow, with the internet connected.")
SETUP = {"ready": True, "python": "C:\\social-toolkit\\.venv\\Scripts\\python.exe",
         "script": "C:\\social-toolkit\\toolkit_mcp.py",
         "desktop": {"found": True, "where": "Claude app", "in_config": False,
                     "config_file": "C:\\Users\\Sam\\AppData\\Local\\Packages\\Claude_pzs8sxrjxfjjc\\LocalCache\\Roaming"
                                    "\\Claude\\claude_desktop_config.json"},
         "code": {"found": True, "command": 'claude mcp add --scope user social-toolkit -- '
                                           '"C:\\social-toolkit\\.venv\\Scripts\\python.exe" '
                                           '"C:\\social-toolkit\\toolkit_mcp.py"'},
         "examples": list(claude_setup.EXAMPLES[:2]), "describes_left_today": 7}


@needs_node
def test_the_claude_card_in_each_state():
    ready = claude_card([
        [WINDOWS, SETUP],
        [WINDOWS, {**SETUP, "desktop": {**SETUP["desktop"], "in_config": True}, "describes_left_today": 0}],
        [WINDOWS, {**SETUP, "desktop": {"found": False, "where": None, "config_file": "C:\\x.json", "in_config": False}}],
        [{**WINDOWS, "mcp": False}, {**SETUP, "ready": False}],
        [{**WINDOWS, "mcp": False}, None],  # still asking the app: the status already says the part is missing
        [WINDOWS, None],  # still asking: nothing that could flash up wrongly
        [{"start_file": "Start-Mac"}, {**SETUP, "examples": ["Ask this", 3, "", None], "describes_left_today": None}],
    ])
    first = ready[0]
    assert first["install"] is None and first["disabled"] == [] and first["get"] is False
    assert first["file"] == ("The Claude app reads this file: C:\\Users\\Sam\\AppData\\Local"
                             "\\Packages\\Claude_pzs8sxrjxfjjc\\LocalCache\\Roaming\\Claude\\claude_desktop_config.json")
    assert first["inFile"] is False
    assert first["command"] == SETUP["code"]["command"] and first["left"] == "7 left today" and first["tryShown"]
    # Each example has its own Copy button, described by the example (a screen reader says which one it copies)
    assert first["examples"] == [[claude_setup.EXAMPLES[0], "Copy", "s-claude-example-0", "s-claude-example-0"],
                                 [claude_setup.EXAMPLES[1], "Copy", "s-claude-example-1", "s-claude-example-1"]]
    assert first["copied"] == list(claude_setup.EXAMPLES[:2])
    assert ready[1]["file"].endswith("claude_desktop_config.jsonSocial Toolkit is in it.") and ready[1]["inFile"]
    assert ready[1]["left"] == "0 left today"
    # No Claude app: where to get it, and no settings file to show
    assert ready[2]["get"] is True and ready[2]["file"] == "" and ready[2]["disabled"] == []
    # Not installed yet: the Start file finishes it, and every button waits for that. After 3 failed starts in a row
    # the Start file waits a day before trying again, and says so: then starting it again today doesn't help.
    for state in ready[3:5]:
        assert state["install"] == ("The Claude app connection isn't installed yet. Close Social Toolkit (the black "
                                    "window) and open it again with Start-Windows to finish installing this part. "
                                    + TRY_TOMORROW)
        assert state["disabled"] == ["#s-claude-add", "#s-claude-test", "#s-claude-config-add",
                                     "#s-claude-config-remove", "#s-claude-command-copy"]
    assert 'say(f" The app will try again tomorrow. {fallback})")' in (ROOT / "run.py").read_text(encoding="utf-8")
    assert ready[5] == {"install": None, "disabled": [], "get": False, "file": "", "inFile": False, "command": "",
                        "tryShown": False, "examples": [], "copied": [], "left": ""}
    assert [e[0] for e in ready[6]["examples"]] == ["Ask this"] and ready[6]["left"] == ""


def nexlev_card(cases: list) -> list:
    """drawNexlev for each case: what the NexLev card shows, and where the keyboard focus is after it."""
    code = page_code(
        "let STATUS = null, NEXLEV = null, nexlevNote = null, nexlevLink = null, nexlevLinkUsed = false, "
        "nexlevTabClosed = false, nexlevPoll = null;",
        js_const("startFile"), js_function("fileSafe"), js_function("cardResult"),
        js_function("closeNexlevConfirm"), js_function("drawNexlev"),
        """const timers = []; globalThis.setTimeout = fn => timers.push(fn);
        function main(cases) {
          return cases.map(c => {
            for (const k of Object.keys(PAGE)) delete PAGE[k];
            $('#s-nexlev-off').append($('#s-nexlev-connect'));
            $('#s-nexlev-on').append($('#s-nexlev-account'), $('#s-nexlev-again'), $('#s-nexlev-disconnect'),
              $('#s-nexlev-confirm'));
            $('#s-nexlev-confirm').append($('#s-nexlev-confirm-no'));
            $('#s-nexlev-confirm').hidden = !c.confirm;
            ({ STATUS = null, NEXLEV = null, nexlevNote = null, nexlevLink = null, nexlevLinkUsed = false,
               nexlevTabClosed = false } = c);
            nexlevPoll = c.polling ? {} : null;
            document.activeElement = c.focus ? $(c.focus) : document.body;
            drawNexlev();
            const state = $('#s-nexlev-state');
            const out = {
              connected: !$('#s-nexlev-on').hidden && $('#s-nexlev-off').hidden, account: $('#s-nexlev-account').textContent,
              kind: state.className, lines: lines(state), links: links(state),
              install: $('#s-nexlev-install').hidden ? null : $('#s-nexlev-install').textContent,
              connectOff: $('#s-nexlev-connect').disabled, confirm: !$('#s-nexlev-confirm').hidden,
              again: !$('#s-nexlev-again').hidden, needs: $('#s-nexlev-account').classList.contains('needs'),
              mark: $('#s-nexlev-account').kids[0].className,
              focus: document.activeElement === document.body ? null : document.activeElement.tag,
            };
            if (out.links.length) {  // the link is used: the card says to finish in that tab, and keeps the link
              document.activeElement = state.all(e => e.tag === 'a')[0];
              state.all(e => e.tag === 'a')[0].on.click();
              timers.splice(0).forEach(fn => fn());
              out.afterLink = { lines: lines(state), used: nexlevLinkUsed, focus: document.activeElement.tag };
            }
            return out;
          });
        }""")
    return run_js(code, cases)


WAIT = "Finish signing in in the NexLev tab…"
DENIED = ("The connection wasn't allowed on NexLev's page. Press Connect NexLev again and choose Allow on NexLev's "
          "page.")


@needs_node
def test_the_nexlev_card_in_each_state():
    off = {"connected": False, "account": None}
    got = nexlev_card([
        {"STATUS": {**WINDOWS, "nexlev": off}, "NEXLEV": {**off, "signing_in": False, "error": None}},
        {"STATUS": {**WINDOWS, "nexlev": off}, "NEXLEV": {**off, "signing_in": True, "error": None}},
        {"STATUS": {**WINDOWS, "nexlev": off}, "polling": True, "nexlevLink": "https://nexlev.example/sign-in?x=1"},
        {"STATUS": {**WINDOWS, "nexlev": off}, "NEXLEV": {**off, "signing_in": False, "error": DENIED}},
        {"STATUS": {**WINDOWS, "nexlev": off}, "NEXLEV": {**off, "error": DENIED},
         "nexlevNote": {"kind": "bad", "lines": ["NexLev didn't answer. Try again in a minute."]}},
        {"STATUS": {**WINDOWS, "nexlev": {"connected": True, "account": "creator@example.com"}},
         "focus": "#s-nexlev-connect"},
        {"STATUS": {**WINDOWS, "nexlev": {"connected": True, "account": None}}},
        {"STATUS": {**WINDOWS, "nexlev": off}, "confirm": True, "focus": "#s-nexlev-confirm-no",
         "nexlevNote": {"kind": "ok", "lines": ["NexLev is disconnected from Social Toolkit."]}},
        {"STATUS": {**WINDOWS, "mcp": False, "nexlev": off}},
        {"NEXLEV": {"connected": True, "account": "a@b.c"}},  # before /api/status answers
    ])
    assert [g["again"] for g in got] == [False] * 10 and not any(g["needs"] for g in got)
    assert got[5]["mark"] == "icon-check"
    assert got[0]["connected"] is False and got[0]["kind"] == "card-result" and got[0]["lines"] == []
    assert got[0]["install"] is None and got[0]["connectOff"] is False
    # Signing in (from the app's answer, or while the card asks)
    assert (got[1]["kind"], got[1]["lines"], got[1]["links"]) == ("card-result wait", [WAIT], [])
    # No tab could be opened: a link to NexLev's page instead, opening a new tab that can't reach back
    assert got[2]["lines"] == ["Your browser didn't open a new tab for NexLev.",
                               "Open NexLev's sign-in page and sign in there."]
    assert got[2]["links"] == [{"text": "Open NexLev's sign-in page", "href": "https://nexlev.example/sign-in?x=1",
                                "target": "_blank", "rel": "noopener noreferrer"}]
    assert got[2]["afterLink"] == {"lines": [WAIT, "Open NexLev's sign-in page"], "used": True, "focus": "a"}
    # The last sign-in's error, and what a button just did comes first
    assert (got[3]["kind"], got[3]["lines"]) == ("card-result bad", [DENIED])
    assert got[4]["lines"] == ["NexLev didn't answer. Try again in a minute."]
    # Connected: as whom, and the focus that was on the gone Connect button goes to that line
    assert got[5]["connected"] and got[5]["account"] == "Connected as creator@example.com" and got[5]["focus"] == "#s-nexlev-account"
    assert got[6]["account"] == "Connected"
    # Disconnected from the confirm box: it closes, and the focus goes to Connect NexLev
    assert got[7]["connected"] is False and got[7]["confirm"] is False and got[7]["focus"] == "#s-nexlev-connect"
    assert (got[7]["kind"], got[7]["lines"]) == ("card-result ok", ["NexLev is disconnected from Social Toolkit."])
    # The part that connects isn't installed yet: the Start file finishes it
    assert got[8]["connectOff"] is True and got[8]["install"] == (
        "Connecting NexLev needs a part of Social Toolkit that isn't installed yet. Close Social Toolkit (the black "
        "window) and open it again with Start-Windows to finish installing it. " + TRY_TOMORROW)
    assert got[9]["connected"] and got[9]["account"] == "Connected as a@b.c"


def connect_clicks(cases: list) -> list:
    """Presses Connect NexLev with a stand-in browser tab and a stand-in answer from the app, for each case."""
    end = "  $('#s-nexlev-again').addEventListener('click', connectNexlev);\n"
    handler = js_between("  let nexlevConnecting = false;\n", end) + end
    code = "\n".join([
        "let STATUS = null, NEXLEV = null, nexlevNote = null, nexlevLink = null, nexlevLinkUsed = false, nexlevUntil = 0;",
        "let nexlevTabClosed = null;",
        "function loadNexlev() { calls.push('ask the app'); }",
        "const NEXLEV_POLL_LIMIT_MS = 10 * 60 * 1000; let calls = [], tab = null, answer = null;",
        "const handlers = {}; const $ = sel => ({ addEventListener: (type, fn) => { handlers[sel + ' ' + type] = fn; } });",
        "const settingsShown = () => true;",
        "function pollNexlev(until) { calls.push('ask every 2 s'); }",
        "function drawNexlev() { calls.push('draw'); }",
        "function setOnline(on) { calls.push('online ' + on); }",
        "const api = { post: path => { calls.push('post ' + path); return answer(); } };",
        "const window = { open: (url, target) => { calls.push('open ' + JSON.stringify(url) + ' ' + target); return tab; } };",
        js_function("nexlevAddress"),
        handler,
        """function fakeTab() {
          return { opener: 'the app', closed: false, document: { title: '', documentElement: { style: {} },
              body: { style: {}, textContent: '' } },
            location: { replace(url) { calls.push('go to ' + url); } }, close() { this.closed = true; calls.push('close'); } };
        }
        async function main(cases) {
          const out = [];
          for (const c of cases) {
            calls = []; nexlevNote = null; nexlevLink = null; nexlevUntil = 0; NEXLEV = null; nexlevTabClosed = null;
            tab = c.tab ? fakeTab() : null;
            answer = () => {
              if (c.closeTab) tab.closed = true;  // the user closed the new tab before NexLev's page came
              return c.refused ? Promise.reject(Object.assign(new Error(c.refused), { offline: !!c.offline }))
                : Promise.resolve({ url: c.url });
            };
            const button = { disabled: false, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
              removeAttribute(k) { delete this.attrs[k]; } };
            const pressed = handlers[(c.again ? '#s-nexlev-again' : '#s-nexlev-connect') + ' click']({ currentTarget: button });
            const duringClick = [...calls];  // what happened before the click's own code gave way
            const busy = button.attrs['aria-disabled'];
            await pressed;
            out.push({ duringClick, calls, busy, busyAfter: button.attrs['aria-disabled'] ?? null,
              opener: tab ? tab.opener : null, tabText: tab ? tab.document.body.textContent : null,
              tabClosed: tab ? tab.closed : null, note: nexlevNote, link: nexlevLink, closedSeen: nexlevTabClosed,
              signingIn: !!(NEXLEV && NEXLEV.signing_in), until: nexlevUntil > Date.now() + 9 * 60 * 1000 });
          }
          return out;
        }""",
    ])
    return run_js(code, cases)


@needs_node
def test_connect_opens_the_tab_inside_the_click_then_sends_it_to_nexlev():
    url = "https://prod.dashboard.nexlev.io/api/mcp/oauth/authorize?client_id=made-up&state=x"
    got = connect_clicks([{"tab": True, "url": url}])[0]
    # The blank tab is opened inside the click (a browser blocks one opened later), before the app is asked
    assert got["duringClick"][:2] == ['open "" _blank', "draw"]
    assert got["duringClick"][2] == "post /api/nexlev/connect"
    assert got["busy"] == "true" and got["busyAfter"] is None  # one sign-in at a time; the button keeps the focus
    assert got["opener"] is None  # NexLev's page can't reach back into the app
    assert got["tabText"] == "Opening NexLev's sign-in page…"
    assert got["calls"][3:] == [f"go to {url}", "ask every 2 s", "draw"]
    assert got["tabClosed"] is False and got["note"] is None and got["link"] is None
    assert got["signingIn"] is True and got["until"] is True  # asks for 10 minutes at most


@needs_node
def test_connect_without_a_tab_or_with_a_problem():
    url = "http://127.0.0.1:47333/api/mcp/oauth/authorize?client_id=made-up"  # the stand-in on this computer
    no_tab, closed, refused, offline, script, plain_http = connect_clicks([
        {"tab": False, "url": url},
        {"tab": True, "closeTab": True, "url": url},
        {"tab": True, "refused": "NexLev didn't answer. Check your internet connection, then try again."},
        {"tab": True, "refused": "Social Toolkit isn't running.", "offline": True},
        {"tab": True, "url": "javascript:alert(1)"},
        {"tab": True, "url": "http://nexlev.example/sign-in"},
    ])
    # A popup blocker: the card shows a link to the page instead, and still asks how it went
    assert no_tab["link"] == url and no_tab["note"] is None and "ask every 2 s" in no_tab["calls"]
    assert not any(call.startswith("go to") for call in no_tab["calls"]) and no_tab["closedSeen"] is False
    # The tab was opened, then closed before NexLev's page came: the same link, and the card knows why
    assert closed["link"] == url and closed["closedSeen"] is True and "ask every 2 s" in closed["calls"]
    assert not any(call.startswith("go to") for call in closed["calls"])
    # The app couldn't get NexLev's page: the tab closes again, the card says why, and the app is asked for its
    # status (it keeps the same error), so "What's set up" says it too
    assert refused["tabClosed"] is True and refused["note"] == {
        "kind": "bad", "lines": ["NexLev didn't answer. Check your internet connection, then try again."]}
    assert "ask every 2 s" not in refused["calls"] and refused["signingIn"] is False
    assert refused["calls"][-2:] == ["ask the app", "draw"]
    assert offline["calls"][-2:] == ["online false", "draw"]  # the app isn't there to ask
    # The tab only ever goes to a web page on https (or the stand-in on this computer)
    for bad in (script, plain_http):
        assert bad["tabClosed"] is True and not any(call.startswith("go to") for call in bad["calls"])
        assert bad["note"] == {"kind": "bad", "lines": [
            "NexLev's sign-in page has an address Social Toolkit doesn't trust. Try again later."]}


@needs_node
def test_connect_nexlev_again_signs_in_the_same_way():
    url = "https://prod.dashboard.nexlev.io/api/mcp/oauth/authorize?client_id=made-up&state=x"
    got = connect_clicks([{"tab": True, "url": url, "again": True}])[0]
    assert got["duringClick"][:3] == ['open "" _blank', "draw", "post /api/nexlev/connect"]
    assert got["calls"][3:] == [f"go to {url}", "ask every 2 s", "draw"] and got["signingIn"] is True


TURNED_DOWN = ("NexLev didn't accept your sign-in the last time Social Toolkit asked it for something. Press Connect "
               "NexLev again and sign in on NexLev's page.")


@needs_node
def test_the_nexlev_card_when_nexlev_turned_the_sign_in_down():
    on = {"connected": True, "account": "creator@example.com"}
    needs = {**on, "signing_in": False, "needs_sign_in": True, "error": TURNED_DOWN}
    link = "https://nexlev.example/sign-in?x=1"
    got = nexlev_card([
        {"STATUS": {**WINDOWS, "nexlev": on}, "NEXLEV": needs},
        # Connect NexLev again pressed: the card waits for the sign-in, and the button stays for another try
        {"STATUS": {**WINDOWS, "nexlev": on}, "NEXLEV": {**on, "signing_in": True, "needs_sign_in": False,
                                                       "error": None}},
        {"STATUS": {**WINDOWS, "nexlev": on}, "polling": True, "nexlevLink": link, "nexlevTabClosed": True},
        # The new sign-in worked: the button goes, and the keyboard focus that was on it goes to the account line
        {"STATUS": {**WINDOWS, "nexlev": on}, "NEXLEV": {**on, "signing_in": False, "needs_sign_in": False,
                                                       "error": None}, "focus": "#s-nexlev-again"},
        {"STATUS": {**WINDOWS, "nexlev": on, "mcp": False}, "NEXLEV": needs},
    ])
    assert got[0]["connected"] and got[0]["again"] and got[0]["needs"] and got[0]["mark"] == "icon-alert"
    assert got[0]["account"] == "Connected as creator@example.com"
    assert (got[0]["kind"], got[0]["lines"]) == ("card-result bad", [TURNED_DOWN])
    assert got[1]["again"] and not got[1]["needs"] and got[1]["mark"] == "icon-check"
    assert (got[1]["kind"], got[1]["lines"]) == ("card-result wait", [WAIT])
    # The tab Connect opened was closed too soon: the card says so (not that no tab opened), with the link
    assert got[2]["again"] and got[2]["lines"] == ["The NexLev tab was closed.",
                                                   "Open NexLev's sign-in page and sign in there."]
    assert not got[3]["again"] and got[3]["focus"] == "#s-nexlev-account" and got[3]["lines"] == []
    assert got[4]["again"]  # the part isn't installed: shown, but it can't be pressed (like Connect NexLev)
    again = Elements(card("s-nexlev")).by_id("s-nexlev-again")
    assert again[0] == "button" and "hidden" in again[1] and again[1]["class"] == "btn small primary"
    assert element_text(card("s-nexlev"), "s-nexlev-again") == "Connect NexLev again"
    assert "again.disabled = missing;" in js_function("drawNexlev")


@needs_node
def test_only_web_pages_are_trusted_as_nexlevs_sign_in_page():
    code = js_function("nexlevAddress") + "\nfunction main(urls) { return urls.map(nexlevAddress); }"
    urls = {"https://prod.dashboard.nexlev.io/api/mcp/oauth/authorize?x=1": True,
            "http://127.0.0.1:8770/api/mcp/oauth/authorize": True, "http://localhost:8770/x": True,
            "http://prod.dashboard.nexlev.io/x": False, "javascript:alert(1)": False, "data:text/html,hi": False,
            "file:///etc/passwd": False, "/api/nexlev/callback": False, "": False, "not an address": False}
    assert run_js(code, list(urls)) == list(urls.values())


def polling(script: str):
    """The NexLev card's asking every 2 seconds, with a stand-in clock and stand-in answers from the app. `script`
    is the body of `async function scenario()`, which returns what is checked."""
    code = "\n".join([
        "let now = 1_000_000; Date.now = () => now;",
        "const timers = new Map(); let timerId = 0;",
        "globalThis.setTimeout = (fn, ms = 0) => { timers.set(++timerId, { at: now + ms, fn }); return timerId; };",
        "globalThis.clearTimeout = id => timers.delete(id);",
        "async function runUntil(t) {",
        "  for (;;) {",
        "    const due = [...timers].filter(([, x]) => x.at <= t).sort((a, b) => a[1].at - b[1].at)[0];",
        "    if (!due) break;",
        "    timers.delete(due[0]); now = due[1].at; await due[1].fn();",
        "  }",
        "  now = t;",
        "}",
        "let STATUS = { nexlev: { connected: false, account: null } }, shown = true, asked = [], answers = [], draws = 0, setups = 0;",
        "const $ = sel => ({ hidden: sel === '#tab-settings' ? !shown : false });",
        "const api = { get: async path => { asked.push([path, now]); return answers.length > 1 ? answers.shift() : answers[0]; } };",
        "function setOnline() {}",
        "function drawNexlev() { draws++; }",
        "function renderSetup() { setups++; }",
        "const listeners = {};",
        "const window = { addEventListener: (type, fn) => { listeners['window ' + type] = fn; } };",
        "const document = { hidden: false, addEventListener: (type, fn) => { listeners['document ' + type] = fn; } };",
        js_between("  const NEXLEV_POLL_MS", "  function drawNexlev()"),
        f"async function scenario() {{\n{script}\n}}",
        "function main() { return scenario(); }",
    ])
    return run_js(code, None)


SIGNING_IN = "{ connected: false, account: null, signing_in: true, error: null }"


@needs_node
def test_the_card_asks_every_2_seconds_until_connected():
    got = polling(f"""
        answers = [{SIGNING_IN}, {SIGNING_IN}, {SIGNING_IN},
                   {{ connected: true, account: 'creator@example.com', signing_in: false, error: null }}];
        const start = now;
        nexlevUntil = now + NEXLEV_POLL_LIMIT_MS;
        pollNexlev(nexlevUntil);
        await runUntil(start + 60000);
        return {{ at: asked.map(([, t]) => t - start), paths: [...new Set(asked.map(([p]) => p))], left: timers.size,
                 polling: !!nexlevPoll, status: STATUS.nexlev, setups }};""")
    assert got["at"] == [2000, 4000, 6000, 8000] and got["paths"] == ["/api/nexlev/status"]
    assert got["left"] == 0 and got["polling"] is False  # connected: no more asking
    assert got["status"] == {"connected": True, "account": "creator@example.com"}  # the header and rows agree
    assert got["setups"] == 1  # "What's set up" is drawn again once, when it changed


@needs_node
def test_the_card_asks_while_signing_in_again_when_connected():
    again = "{ connected: true, account: 'creator@example.com', signing_in: true, needs_sign_in: false, error: null }"
    got = polling(f"""
        answers = [{again}, {again},
                   {{ connected: true, account: 'creator@example.com', signing_in: false, needs_sign_in: false,
                      error: null }}];
        const start = now;
        nexlevUntil = now + NEXLEV_POLL_LIMIT_MS;
        pollNexlev(nexlevUntil);
        await runUntil(start + 60000);
        return {{ at: asked.map(([, t]) => t - start), left: timers.size, polling: !!nexlevPoll, setups }};""")
    assert got == {"at": [2000, 4000, 6000], "left": 0, "polling": False, "setups": 1}


@needs_node
def test_the_card_stops_asking_after_an_error_or_10_minutes():
    error = polling(f"""
        answers = [{SIGNING_IN}, {{ connected: false, account: null, signing_in: false, error: "{DENIED}" }}];
        pollNexlev(now + NEXLEV_POLL_LIMIT_MS);
        await runUntil(now + 60000);
        return {{ asked: asked.length, left: timers.size, error: NEXLEV.error, setups }};""")
    assert error == {"asked": 2, "left": 0, "error": DENIED, "setups": 1}  # the error shows in "What's set up" too
    limit = polling(f"""
        answers = [{SIGNING_IN}];
        const start = now;
        nexlevUntil = now + NEXLEV_POLL_LIMIT_MS;
        pollNexlev(nexlevUntil);
        await runUntil(start + 30 * 60 * 1000);
        return {{ asked: asked.length, last: asked[asked.length - 1][1] - start, left: timers.size, note: nexlevNote }};""")
    assert limit["asked"] == 299 and limit["last"] == 598000 and limit["left"] == 0
    assert limit["note"] == {"kind": "bad", "lines": [
        "Stopped waiting for the NexLev sign-in. Press Connect NexLev to try again."]}


@needs_node
def test_the_card_asks_only_while_settings_is_open():
    got = polling(f"""
        answers = [{SIGNING_IN}];
        const start = now;
        pollNexlev(now + NEXLEV_POLL_LIMIT_MS);
        await runUntil(start + 5000);
        const before = asked.length;
        shown = false; stopNexlevPoll();  // what showTab does when another tab opens
        await runUntil(start + 60000);
        const closed = asked.length - before;
        await loadNexlev();  // the status is read again while Settings is closed: it doesn't start asking
        const startedClosed = !!nexlevPoll;
        shown = true; await loadNexlev();  // Settings opens again: the sign-in is still on, so it asks again
        await runUntil(now + 4100);
        return {{ before, closed, startedClosed, again: !!nexlevPoll, after: asked.length }};""")
    assert got["before"] == 2 and got["closed"] == 0 and got["startedClosed"] is False
    assert got["again"] is True and got["after"] == 2 + 2 + 2  # 2 reads, then every 2 seconds again
    show = js_function("showTab")
    assert "if (name !== 'settings') stopNexlevPoll();" in show
    load = js_function("loadSettings")
    assert "loadClaudeSetup();" in load and "loadNexlev();" in load and "nexlevNote = null;" in load
    # Settings opened by a note's "Open Settings": the NexLev card is up to date before the focus is picked
    assert "await loadNexlev();" in load


@needs_node
def test_coming_back_from_nexlevs_tab_asks_at_once():
    got = polling(f"""
        answers = [{SIGNING_IN}];
        const start = now;
        pollNexlev(now + NEXLEV_POLL_LIMIT_MS);
        await runUntil(start + 500);
        listeners['window focus']();
        await runUntil(start + 500);
        const atOnce = asked.map(([, t]) => t - start);
        await runUntil(start + 2600);
        document.hidden = true; listeners['document visibilitychange']();  // still in the other tab: nothing
        await runUntil(start + 2700);
        return {{ atOnce, then: asked.map(([, t]) => t - start) }};""")
    assert got["atOnce"] == [500] and got["then"] == [500, 2500]


# ---------------------------------------------------------------- "What's set up" and "About"

READY = {"platform": "win32", "start_file": "Start-Windows", "python": "3.13.1", "ffmpeg": True, "folder_ok": True,
         "local_ai": True, "engine": "local", "ocr": True, "sounds": True, "claude_ready": False, "mcp": True,
         "nexlev": {"connected": False, "account": None}}
LOCAL = {"transcribe_engine": "local", "describe_provider": "none", "cookies_browser": "firefox", "cookies_file": False,
         "youtube_api_key_set": True, "nexlev_captions": "blocked"}


def setup_rows(cases: list) -> list:
    """renderSetup for each [status, settings, NexLev's status, the Claude card's setup, what the page remembers of
    "Add to Claude app"]: the NexLev and Claude app rows, with their kind, state and buttons (and where they go)."""
    code = page_code(
        "let STATUS = null, SETTINGS = null, NEXLEV = null, CLAUDE_SETUP = null, refusedKeys = {}, list = [], went = [];",
        "const stored = {}; const localStorage = { getItem: k => (k in stored ? stored[k] : null), "
        "setItem: (k, v) => { stored[k] = String(v); } };",
        js_const("CLAUDE_ADDED"), js_function("claudeAdded"),
        *map(js_const, ("pyVersion", "pyNeeded", "pyYet", "startFile", "tooNew", "transcribeEngine", "AI_KEYS",
                        "AI_NAMES", "AI_COMPANIES", "aiKeyRefused", "KEY_INPUT", "ENGINE_KEYS", "ENGINE_NAMES",
                        "ENGINE_KEY_SETTING", "keyEnd", "lockedOnWindows", "claudePartReady")),
        js_const_block("claudeReady"), js_const_block("btn"),
        *map(js_function, ("fileSafe", "startAgain", "folderProblemText", "transcriberState", "aiReady", "refusedNote",
                           "keyRefused", "keyBlocked", "renderSetup")),
        "replaceKids = (el, kids) => { list = kids; };",
        "function goToSetting(where) { went.push(where); return Promise.resolve(); }",
        "function setUpGroq() {} function setUpGemini() {}",
        "const browserName = v => ({ firefox: 'Firefox' })[v] || v;",
        """function main(cases) {
          return cases.map(([st, s, nexlevNow, claudeNow, added]) => {
            STATUS = st; SETTINGS = s; NEXLEV = nexlevNow; CLAUDE_SETUP = claudeNow;
            if (added) stored[CLAUDE_ADDED] = JSON.stringify(added); else delete stored[CLAUDE_ADDED];
            renderSetup();
            const rows = {};
            for (const li of list) {
              const name = li.all(e => e.tag === 'b')[0].textContent;
              if (name !== 'NexLev' && name !== 'Claude app') continue;
              rows[name] = [li.className.replace('setup-row ', ''), li.all(e => e.className === 'state')[0].textContent,
                li.all(e => e.tag === 'button').map(b => { went = []; b.on.click(); return [b.textContent, went[0]]; })];
            }
            return rows;
          });
        }""")
    return run_js(code, cases)


NEXLEV_CARD = {"card": "#s-nexlev", "focus": "#s-nexlev-connect"}
# A note naming Settings > NexLev: Connect NexLev again when the card shows it (still connected), else Connect NexLev
NEXLEV_NOTE = {"card": "#s-nexlev", "focus": ["#s-nexlev-again", "#s-nexlev-connect"]}
CAPTIONS = {"card": "#s-nexlev", "focus": 'input[name="nexlev_captions"]:checked'}
CLAUDE_CARD = {"card": "#s-claude", "focus": "#s-claude-add"}


@needs_node
def test_whats_set_up_has_a_nexlev_row():
    connected = {**READY, "nexlev": {"connected": True, "account": "creator@example.com"}}
    got = setup_rows([
        [connected, LOCAL, None, SETUP],
        [connected, {**LOCAL, "nexlev_captions": "first"}, None, SETUP],
        [connected, {**LOCAL, "nexlev_captions": "off"}, None, SETUP],
        [{**READY, "nexlev": {"connected": True, "account": None}}, LOCAL, None, SETUP],
        [READY, LOCAL, {"connected": False, "error": None}, SETUP],
        [READY, LOCAL, {"connected": False, "error": DENIED}, SETUP],
        [{**READY, "mcp": False}, LOCAL, {"connected": False, "error": DENIED}, None],
        [connected, LOCAL, {"connected": True, "needs_sign_in": True, "error": "NexLev didn't accept your sign-in."},
         SETUP],
        [{**READY, "nexlev": {"connected": True, "account": None}}, LOCAL, {"connected": True, "needs_sign_in": True},
         SETUP],
    ])
    # NexLev turned the kept sign-in down: a warning, and the button goes to Connect NexLev again
    assert got[7]["NexLev"] == ["warn", "Connected as creator@example.com, but NexLev didn't accept the sign-in the "
                                        "last time it was asked for captions. Sign in again to keep using it.",
                                [["Sign in again", {"card": "#s-nexlev", "focus": "#s-nexlev-again"}]]]
    assert got[8]["NexLev"][1].startswith("Connected, but NexLev didn't accept the sign-in")
    change = [["Change", CAPTIONS]]
    assert got[0]["NexLev"] == ["ok", "Connected as creator@example.com. Gets YouTube captions when YouTube blocks "
                                      "this app.", change]
    assert got[1]["NexLev"][1] == "Connected as creator@example.com. Gets YouTube captions first, before YouTube is asked."
    assert got[2]["NexLev"][1] == "Connected as creator@example.com. Not used for YouTube captions (Never is picked)."
    assert got[3]["NexLev"][1] == "Connected. Gets YouTube captions when YouTube blocks this app."
    assert got[4]["NexLev"] == ["opt", "Not connected. Optional: gets YouTube captions through your NexLev account when "
                                       "YouTube blocks this app.", [["Set up NexLev", NEXLEV_CARD]]]
    assert got[5]["NexLev"] == ["warn", f"Not connected. {DENIED}", [["Set up NexLev", NEXLEV_CARD]]]
    assert got[6]["NexLev"] == ["info", "Not connected. Connecting needs a part that isn't installed yet: to install it, "
                                        "close the black window, then double-click Start-Windows again.", []]


@needs_node
def test_whats_set_up_has_a_claude_app_row():
    got = setup_rows([
        [READY, LOCAL, None, SETUP],
        [READY, LOCAL, None, {**SETUP, "desktop": {**SETUP["desktop"], "in_config": True}}],
        [READY, LOCAL, None, {**SETUP, "ready": False}],
        [{**READY, "mcp": False}, LOCAL, None, None],
        [READY, LOCAL, None, None],  # the card's answer isn't there yet: the status says the part is in
        [{k: v for k, v in READY.items() if k not in ("mcp", "nexlev")}, LOCAL, None, None],  # an older app
        [READY, LOCAL, None, SETUP, {"python": SETUP["python"], "script": SETUP["script"]}],
        [READY, LOCAL, None, SETUP, {"python": "D:\\old place\\python.exe", "script": SETUP["script"]}],
    ])
    assert got[0]["Claude app"] == ["opt", "Ready to add. Then you can ask Claude for transcripts, downloads and "
                                           "channel numbers in a chat.", [["Add to Claude", CLAUDE_CARD]]]
    assert got[1]["Claude app"] == ["ok", "Added to the Claude app's settings file. Ask Claude in a chat while this "
                                          "app is open.", [["Change", CLAUDE_CARD]]]
    restart = ["info", "Needs a restart to finish installing: close the black window, then double-click "
                       "Start-Windows again.", []]
    assert got[2]["Claude app"] == restart and got[3]["Claude app"] == restart
    assert got[4]["Claude app"][0] == "opt"
    assert got[5] == {}  # an app that doesn't say has no rows for them
    # Claude's install window was opened for this folder (the app can't see Claude's extensions, the page remembers).
    # Whether the user clicked Install and confirmed there, nobody knows: the row says only what was done.
    assert got[6]["Claude app"] == ["ok", "Sent to Claude's install window. If you clicked Install there and confirmed, "
                                          "ask Claude in a chat while this app is open.", [["Change", CLAUDE_CARD]]]
    assert got[7]["Claude app"][0] == "opt"  # added from another folder: Claude can't start it from there any more
    add = read("app.js")
    add = add[add.index("$('#s-claude-add').addEventListener('click'"):]
    add = add[:add.index("}, said));")]
    assert "if (r && r.ok && r.opened === true && CLAUDE_SETUP) {" in add  # only when Claude's window opened
    assert "localStorage.setItem(CLAUDE_ADDED, JSON.stringify({ python: CLAUDE_SETUP.python, script: CLAUDE_SETUP.script }));" in add
    assert "renderSetup(); // its \"Claude app\" line" in js_function("loadClaudeSetup")


@needs_node
def test_about_has_a_claude_app_connection_row():
    code = page_code(
        "let STATUS = null, list = [];",
        "replaceKids = (el, kids) => { list = kids; };",
        *map(js_const, ("pyVersion", "pyNeeded", "pyYet", "startFile", "tooNew")),
        *map(js_function, ("fileSafe", "startAgain", "renderStatusList")),
        """function main(cases) {
          return cases.map(st => {
            STATUS = st; renderStatusList();
            const rows = {};
            for (let i = 0; i < list.length; i += 2) rows[list[i].textContent] = [list[i + 1].className, list[i + 1].textContent];
            return rows;
          });
        }""")
    base = {**READY, "version": "1.0.0", "ytdlp": "2026.12.01", "js_runtime": True, "claude_connector": True}
    got = run_js(code, [base, {**base, "mcp": False}, {k: v for k, v in base.items() if k != "mcp"}])
    assert got[0]["Claude app connection"] == ["badge-ok", "Installed"]
    assert got[1]["Claude app connection"] == ["badge-warn", "Not installed: to use Social Toolkit in the Claude app "
                                               "(and to connect NexLev), close the black window, then double-click "
                                               "Start-Windows again"]
    assert "Claude app connection" not in got[2]
    # The Anthropic package for Describe video is named so the two are never confused, and they sit together
    names = list(got[0])
    assert names.index("Claude connector (Describe video)") + 1 == names.index("Claude app connection")


# ---------------------------------------------------------------- notes that send the user to these cards

def nexlev_ended_note(monkeypatch, fake_job) -> str:
    """The note on a transcript when NexLev ended the sign-in, as transcripts.py words it."""
    def ended(video_id, stop=None):
        raise nexlev.NeedsSignIn("NexLev ended your sign-in.", nexlev.CONNECT_AGAIN)

    monkeypatch.setattr(nexlev, "transcript", ended)
    result, note = transcripts._nexlev_captions(fake_job("https://www.youtube.com/watch?v=abcdefghijk"),
                                                "https://www.youtube.com/watch?v=abcdefghijk", "abcdefghijk", "en")
    assert result is None
    return note


def paid_transcription_refusal(fake_job) -> list:
    settings.save({"transcribe_engine": "groq", "claude_can_spend": False})
    with pytest.raises(transcripts.PaidTranscriptionRefused) as caught:
        transcripts.refuse_paid_for_claude(fake_job("https://www.tiktok.com/@a/video/1", {"from_claude": True}))
    return [str(caught.value), caught.value.hint]


@needs_node
def test_open_settings_goes_to_the_claude_or_nexlev_card(monkeypatch, fake_job):
    texts = {
        "NexLev ended": [nexlev_ended_note(monkeypatch, fake_job), None],
        "connect again": ["NexLev isn't connected.", nexlev.CONNECT_AGAIN],
        "turned down": ["NexLev couldn't get the captions. NexLev didn't accept your sign-in.", nexlev.SIGN_IN_AGAIN],
        "paid describe": [claude_setup.paid_refusal("gemini"), None],
        "paid transcript": paid_transcription_refusal(fake_job),
        "limit reached": [claude_setup.limit_refusal(10, 10, 1), None],
        "limit nearly": [claude_setup.limit_refusal(8, 10, 3), None],
        "no Settings word": ["NexLev ended your sign-in. Press Connect NexLev to sign in again.", None],
    }
    code = js_function("settingsTarget") + "\nfunction main(all) { const out = {}; " \
                                          "for (const [name, t] of Object.entries(all)) out[name] = settingsTarget(...t); return out; }"
    got = run_js(code, texts)
    spend = {"card": "#s-claude", "focus": "#s-claude-spend"}
    per_day = {"card": "#s-claude", "focus": "#s-claude-per-day"}
    assert got == {"NexLev ended": NEXLEV_NOTE, "connect again": NEXLEV_NOTE, "turned down": NEXLEV_NOTE,
                   "paid describe": spend,
                   "paid transcript": spend, "limit reached": per_day, "limit nearly": per_day,
                   "no Settings word": None}  # said in the NexLev card itself, where Connect is


@needs_node
def test_open_settings_focuses_the_first_of_its_buttons_that_shows():
    code = "\n".join([
        "const els = {}; let focused = null; const window = { innerHeight: 1000 };",
        "const mk = (id, hidden) => (els[id] = { id, tabIndex: 0, closest: () => (hidden ? {} : null),",
        "  focus() { focused = id; }, getBoundingClientRect: () => ({ bottom: 10 }), scrollIntoView() {} });",
        "const $ = sel => els[sel] || null; async function showTab() {} function flash() {}",
        js_function("goToSetting"), js_function("scrollPage"),
        """async function main(cases) {
          const out = [];
          for (const [againHidden, connectHidden, focus] of cases) {
            for (const k of Object.keys(els)) delete els[k];
            mk('#s-setup', false); mk('#s-nexlev', false);
            mk('#s-nexlev-again', againHidden); mk('#s-nexlev-connect', connectHidden);
            focused = null;
            await goToSetting({ card: '#s-nexlev', focus });
            out.push(focused);
          }
          return out;
        }""",
    ])
    both = ["#s-nexlev-again", "#s-nexlev-connect"]
    assert run_js(code, [[False, True, both], [True, False, both], [True, True, both],
                         [True, False, "#s-nexlev-connect"], [True, False, "#s-nexlev-again"],
                         [False, False, None]]) == [
        "#s-nexlev-again", "#s-nexlev-connect", "#s-nexlev", "#s-nexlev-connect", "#s-nexlev", "#s-nexlev"]


def test_a_transcript_through_nexlev_shows_where_it_came_from():
    # The source line every transcript card shows already carries it: no extra chip
    draw = js_function("drawTranscript")
    assert "r.source" in draw
    assert transcripts.NEXLEV_SOURCE == "YouTube captions (through NexLev)"


# ---------------------------------------------------------------- the rest of the page

def test_the_page_asks_only_for_routes_the_app_has():
    code = (js_between("  // ---- results in a card", "  // ---- filling the form") + js_function("loadSettings"))
    asked = set(re.findall(r"api\.(get|post)\('(/api/[\w/-]+)'", code))
    assert asked == {("get", "/api/claude/setup"), ("post", "/api/claude/bundle"), ("post", "/api/claude/test"),
                     ("post", "/api/claude/config"), ("get", "/api/nexlev/status"), ("post", "/api/nexlev/connect"),
                     ("post", "/api/nexlev/disconnect")}
    # The app's own list of its routes (a router it includes is listed too)
    routes = {(method, path) for path, methods in server.app.openapi()["paths"].items() for method in methods}
    assert asked <= routes


def test_the_status_and_the_card_agree_and_are_read_again():
    views = js_function("claudeNexlevViews")
    assert "if (CLAUDE_SETUP && 'mcp' in STATUS && STATUS.mcp !== claudeSeenMcp) loadClaudeSetup();" in views
    assert "if (STATUS.nexlev && NEXLEV && !!STATUS.nexlev.connected !== !!NEXLEV.connected) loadNexlev();" in views
    assert "claudeNexlevViews();" in js_function("statusViews")
    # Disconnect: asks first in the card, Cancel has the focus, Escape keeps it
    js = read("app.js")
    assert "$('#s-nexlev-confirm-no').focus(); // the safe choice first" in js
    assert "$('#s-nexlev-confirm').addEventListener('keydown', e => { if (e.key === 'Escape') closeNexlevConfirm(true); });" in js
    assert "await api.post('/api/nexlev/disconnect');" in js


def test_the_new_parts_are_styled_like_the_rest():
    css = read("style.css")
    for rule in (".card-result:empty { display: none; }", ".card-result.bad { color: var(--critical-text); }",
                 ".card-result.ok > svg { color: var(--good); }", ".nexlev-part { display: grid; gap: 10px;",
                 ".setting .choice { display: grid; gap: 6px;", "details.other-ways { border: 1px solid var(--border);",
                 ".btn.danger-text { color: var(--critical-text);", ".connected-as:focus-visible { outline: 2px solid",
                 ".setting p.warn-note { color: var(--text); border-left: 3px solid var(--warning);"):
        assert rule in css, rule
    command = css[css.index("textarea.command {"):css.index("}", css.index("textarea.command {"))]
    assert "monospace" in command and "resize: none" in command
    assert re.search(r"@media \(max-width: 560px\) \{\s*textarea\.command \{ flex-basis: 100%; \}\s*\}", css)
    assert "[hidden] { display: none !important; }" in css  # the parts shown with display: grid still hide


# ---------------------------------------------------------------- README

def test_long_text_wraps_inside_the_cards():
    """A folder path with no spaces (the line for Claude Code), a long e-mail address (What's set up) and a long note
    wrap inside their card on a phone instead of making the page scroll sideways."""
    css = read("style.css")
    command = css[css.index("textarea.command {"):]
    command = command[:command.index("}")]
    assert "overflow-wrap: anywhere;" in command and "min-width: 0;" in command
    assert re.search(r"\.setup-text \.state \{[^}]*overflow-wrap: anywhere;", css)
    assert re.search(r"\n\.notes \{[^}]*overflow-wrap: anywhere;", css)
    assert ".connected-as.needs svg { color: var(--warning-ink); }" in css


def test_the_readme_explains_both():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    claude = readme[readme.index("## 4. Use Social Toolkit in Claude"):readme.index("## 5. Connect NexLev")]
    for words in ("**Add to Claude app**", "click **Install** and confirm", "**Test**", "https://claude.ai/download",
                  "**Other ways**",
                  "not on claude.ai in a web browser", "Claude's phone app", "**Claude Code**", "Keep Social Toolkit open",
                  f"**{claude_setup.SPEND_SWITCH}**", f"**{claude_setup.PER_DAY_LABEL}**", "billed to your own accounts",
                  claude_setup.EXAMPLES[0]):
        assert words in claude, words
    nexlev_part = readme[readme.index("## 5. Connect NexLev"):readme.index("## 6. What it can't do")]
    for words in ("**Connect NexLev**", "**Allow**", "Open NexLev's sign-in page", "Only when YouTube blocks this app",
                  "Always, before YouTube", "**Never**", transcripts.NEXLEV_SOURCE, "Free NexLev accounts get 5",
                  "the same one Claude uses", "**Disconnect**"):
        assert words in nexlev_part, words
    assert "## 7. If something goes wrong" in readme
    restart = next(line for line in readme.splitlines() if line.startswith("| The Claude card or the NexLev card says"))
    assert restart.endswith("If the black window then says the app will try again tomorrow, that part failed to "
                            "install on the last few starts: start the app again the next day, with the internet "
                            "connected. |")
    curious = readme[readme.index("## For the technically curious"):]
    for name in ("toolkit_mcp.py", "data/nexlev.json", "data/claude_usage.json", "data/claude/Social Toolkit.mcpb",
                 "`mcp`"):
        assert name in curious, name
