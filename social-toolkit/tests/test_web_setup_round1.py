"""Setup round 1, the page: the header's status button, "What's set up", Settings that save themselves, the key
fields with Check key, the notes on the tabs and "Open Settings" on errors.

Most checks read web/index.html, web/app.js and web/style.css. A few run small pieces of app.js in Node.js (skipped
when it isn't installed) to check what they say and where they send the user, against the app's real hint texts.
The browser checks (every state, light and dark, 1280 and 390 px) are done by hand with Playwright.
"""

import json
import re
import shutil
import socket
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from toolkit import analytics, errors, python_rule, server, settings, vision, whisper_engine
from toolkit.errors import ToolkitError

H = {"X-Toolkit": "1"}
ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs Node.js to run pieces of the page's code")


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


def key_notes() -> str:
    """keyRefused and keyBlocked, with what they read the notes with (each test sets refusedKeys)."""
    return "\n".join(map(js_function, ("refusedNote", "keyRefused", "keyBlocked")))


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


@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


# ---------------------------------------------------------------- the header's status button

def test_the_status_is_a_real_button_that_opens_whats_set_up():
    page, js = read("index.html"), read("app.js")
    assert re.search(r'<button type="button" class="status-pill" id="status-pill" title="[^"]+">', page)
    click = js[js.index("$('#status-pill').addEventListener('click'"):]
    click = click[:click.index("\n  });")]
    assert "goToSetting({ card: '#s-setup' })" in click
    assert "toastError(stoppedHelp(), 10000)" in click  # the app stopped: the restart help, in words (a click closes it)
    assert "if (!online) await loadStatus();" in click  # it may have been started again since
    pill = js_function("drawPill")
    for text in ("label('Ready')", "label('How to fix', 'fix')", "label('App stopped')", "label('Fix', 'fix')",
                 "'1 problem'", "problems.length} problems`", "pill.title = "):
        assert text in pill, text
    # The card it opens is focused and flashed.
    go = js_function("goToSetting")
    assert "target.focus(" in go and "flash(box);" in go and "scrollPage(box" in go
    assert "classList.add('flash')" in js_function("flash")


def test_the_header_label_gets_shorter_in_a_narrow_window():
    css = read("style.css")
    assert re.search(r"\.status-pill \.narrow \{ display: none; \}", css)
    narrow = re.search(r"@media \(max-width: (\d+)px\) \{\s*\.status-pill \.wide \{ display: none; \}\s*"
                       r"\.status-pill \.narrow \{ display: inline; \}", css)
    assert narrow and int(narrow.group(1)) >= 760  # short at 760 px and narrower, so a phone keeps one row
    assert re.search(r"\.status-pill:focus-visible \{[^}]*outline", css)
    for state in (".status-pill.warn {", ".status-pill.stopped {", ".status-pill .fix {"):
        assert state in css, state


def test_the_status_is_read_again_while_nothing_runs():
    js = read("app.js")
    assert re.search(r"setInterval\(\(\) => \{ if \(!watched\.size\) statusAgain\(\); \}, 15000\)", js)
    assert "window.addEventListener('focus', statusAgain)" in js
    assert "document.addEventListener('visibilitychange', statusAgain)" in js
    # A request that can't reach the app marks it stopped at once.
    assert "stopped.offline = true" in js and "if (err.offline) setOnline(false)" in js


@needs_node
def test_the_restart_help_names_the_start_file():
    code = "\n".join(["let STATUS = null;", js_const("startFile"), js_function("stoppedHelp"),
                      js_function("startAgain"),
                      "function main(list) { return list.map(st => { STATUS = st; return [stoppedHelp(), startAgain()]; }); }"])
    got = run_js(code, [{"start_file": "Start-Windows"}, {"start_file": "Start-Mac"}, {"start_file": "start.sh"},
                        {"version": "1.0.0"}, None])
    assert got[0] == ["The app has stopped. Double-click Start-Windows to start it again, then reload this page.",
                      "close the black window, then double-click Start-Windows again"]
    assert got[1][0] == "The app has stopped. Double-click Start-Mac to start it again, then reload this page."
    assert got[2] == ["The app has stopped. Run start.sh to start it again, then reload this page.",
                      "close the black window, then run start.sh again"]
    for older in got[3:]:  # an older app version doesn't send start_file
        assert older == ["The app has stopped. Start it again with the Start file, then reload this page.",
                         "close the black window, then start the app again with the Start file"]


# What transcriberState needs from app.js, besides the status and the settings
TRANSCRIBER_CONSTS = ("ENGINE_KEYS", "ENGINE_NAMES", "tooNew", "transcribeEngine", "keyEnd", "pyYet")


@needs_node
def test_the_header_warns_about_what_stops_the_app_working():
    code = "\n".join(["let STATUS = null, SETTINGS = null, refusedKeys = {};", *map(js_const, TRANSCRIBER_CONSTS),
                      key_notes(), js_function("transcriberState"), js_function("setupProblems"),
                      "function main(list) { return list.map(([st, s, refused]) => { STATUS = st; SETTINGS = s; "
                      "refusedKeys = refused || {}; return setupProblems(); }); }"])
    ready = {"folder_ok": True, "ffmpeg": True, "local_ai": True, "engine": "local"}
    groq = {"transcribe_engine": "groq", "groq_api_key_set": True, "groq_api_key_hint": "…bad9"}
    cases = [
        [ready, {"transcribe_engine": "local"}],
        [{**ready, "local_ai": False}, {"transcribe_engine": "local"}],
        [{**ready, "local_ai": False}, {"transcribe_engine": "groq", "groq_api_key_set": True}],  # not used
        [ready, {"transcribe_engine": "groq", "groq_api_key_set": False}],
        [ready, {"transcribe_engine": "openai", "openai_api_key_set": False}],
        [{**ready, "folder_ok": False, "ffmpeg": False, "local_ai": False}, {"transcribe_engine": "local"}],
        [None, None],
        [ready, groq, {"groq_api_key": "…bad9"}],  # Groq turned the saved key down when it was checked
        [ready, groq, {"groq_api_key": "…old1"}],  # that was another key: this one hasn't been turned down
    ]
    assert run_js(code, cases) == [
        [],
        ["AI transcriber missing"],
        [],
        ["Groq key missing"],
        ["OpenAI key missing"],
        ["Download folder problem", "Video converter missing", "AI transcriber missing"],
        [],
        ["Groq key not accepted"],
        [],
    ]


@needs_node
def test_why_ai_transcription_cant_run():
    code = "\n".join(["let STATUS = null, SETTINGS = null, refusedKeys = {};", *map(js_const, TRANSCRIBER_CONSTS),
                      key_notes(), js_function("transcriberState"),
                      "function main(list) { return list.map(([st, s, refused]) => { STATUS = st; SETTINGS = s; "
                      "refusedKeys = refused || {}; return transcriberState(); }); }"])
    cases = [
        [{"local_ai": True, "engine": "local"}, {"transcribe_engine": "local"}],
        [{"local_ai": False, "local_ai_too_new": True, "engine": "local"}, {"transcribe_engine": "local"}],
        [{"local_ai": False, "local_ai_too_new": False, "engine": "local"}, {"transcribe_engine": "local"}],
        [{"local_ai": False, "engine": "local"}, {"transcribe_engine": "local"}],  # an older app version
        [{"local_ai": False, "engine": "groq"}, {"transcribe_engine": "groq", "groq_api_key_set": False}],
        [{"local_ai": False, "engine": "groq"}, {"transcribe_engine": "groq", "groq_api_key_set": True}],
        [{"local_ai": True, "engine": "local"}, {"transcribe_engine": "openai", "openai_api_key_set": True,
                                                  "openai_api_key_hint": "…bad9"}, {"openai_api_key": "…bad9"}],
        [{"local_ai": True, "engine": "groq"}, None],  # the settings aren't read yet: the status says the engine
    ]
    assert run_js(code, cases) == [
        {"ok": True, "engine": "local"},
        {"ok": False, "engine": "local", "why": "too_new"},
        {"ok": False, "engine": "local", "why": "not_installed"},
        {"ok": False, "engine": "local", "why": "not_installed"},
        {"ok": False, "engine": "groq", "why": "no_key"},
        {"ok": True, "engine": "groq"},
        {"ok": False, "engine": "openai", "why": "refused"},
        {"ok": True, "engine": "groq"},
    ]


# ---------------------------------------------------------------- the Settings page

CARDS = [("s-setup", "What's set up"), ("s-describe", "Describe video"), ("s-transcribe", "AI transcription"),
         ("s-claude", "Use Social Toolkit in Claude"), ("s-nexlev", "NexLev"),
         ("s-login", "Use my browser login"), ("s-youtube", "YouTube API key"), ("s-folder", "Where downloads go"),
         ("s-advanced", "Advanced"), ("s-about", "About this computer's setup")]


def test_settings_cards_come_in_the_new_order_with_ids():
    page = settings_section()
    ids = re.findall(r'<div class="card setting" id="([\w-]+)"', page)
    assert ids == [card_id for card_id, _ in CARDS]
    for card_id, title in CARDS:
        assert re.search(r"<h2[^>]*>" + re.escape(title), card(card_id)), title
    assert "Video descriptions" not in page  # the card was renamed (the folder on disk keeps its name)
    assert "<p>Changes are saved as you make them, only on this computer.</p>" in page


class Tree(HTMLParser):
    """Each start tag in the page, with the elements it sits in (enough to see what is inside what)."""
    VOID = {"input", "br", "img", "meta", "link", "hr", "source", "wbr"}

    def __init__(self, page: str):
        super().__init__()
        self.stack, self.tags = [], []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": dict(attrs), "at": self.getpos()}
        self.tags.append((node, list(self.stack)))
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()["tag"] != tag:
            pass

    def group_of(self, match) -> tuple:
        """Where the matching tag's closest radio list starts."""
        for node, parents in self.tags:
            if match(node["attrs"]):
                lists = [p for p in parents if "radio-cards" in p["attrs"].get("class", "")]
                return lists[-1]["at"] if lists else None
        raise AssertionError("not found")


def test_the_settings_column_is_limited_and_grids_line_up():
    css = read("style.css")
    assert re.search(r"#tab-settings \.settings-grid \{[^}]*max-width: 800px", css)
    assert re.search(r"\.radio-cards > label \{[^}]*align-content: start", css)
    assert ".radio-cards label" not in css  # only the choices themselves: a key box's label sits inside the list
    # The AI choices are a list, each with its settings right under it, all in one group: the arrow keys still
    # move between the radios.
    tree = Tree(read("index.html"))
    for name, values, rows in (
            ("vprovider", ["claude", "gemini", "openai", "ollama", "none"],
             ["s-claude-row", "s-gemini-row", "s-openai-v-row", "s-ollama-row"]),
            ("engine", ["local", "groq", "openai"], ["s-model-row", "s-groq-row", "s-openai-row"])):
        group = tree.group_of(lambda a: a.get("name") == name)
        assert group is not None
        for value in values:
            assert tree.group_of(lambda a: a.get("name") == name and a.get("value") == value) == group, value
        for row in rows:
            assert tree.group_of(lambda a: a.get("id") == row) == group, row


def test_there_is_no_save_button_any_more():
    page, js = read("index.html"), read("app.js")
    for gone in ("s-save", "settingsDirty", "Save settings", "save-bar"):
        assert gone not in page and gone not in js, gone
    assert "save-bar" not in read("style.css")


def auto_save_fields() -> dict:
    js = read("app.js")
    table = js[js.index("const AUTO_SAVE = {"):js.index("\n  };", js.index("const AUTO_SAVE = {"))]
    entries = re.findall(r"'(#s-[\w-]+)': \(\) => \(\{ (\w+): \$\('(#s-[\w-]+)'\)", table)
    assert len(entries) == table.count("': () =>")
    for selector, _, read_from in entries:
        assert selector == read_from  # each box posts only its own field
    return {selector: field for selector, field, _ in entries}


def key_boxes() -> dict:
    js = read("app.js")
    table = js[js.index("const KEY_FIELDS = {"):js.index("};", js.index("const KEY_FIELDS = {"))]
    return {box: key for key, boxes in re.findall(r"(\w+_api_key): \[([^\]]*)\]", table)
            for box in re.findall(r"'(#[\w-]+)'", boxes)}


def test_every_control_in_settings_saves_itself():
    fields = auto_save_fields()
    for field in fields.values():
        assert field in settings.DEFAULTS, field
    keys = key_boxes()
    assert set(keys.values()) == set(settings.SECRET_KEYS)
    assert keys["#s-openai-key"] == keys["#s-openai-key-v"] == "openai_api_key"  # one key, two boxes kept in step
    page = settings_section()
    controls = {"#" + i for i in re.findall(r'<(?:input|select)\b[^>]*\bid="([\w-]+)"', page)}
    # The folder saves with its button, and cookies.txt is an upload; everything else saves as it changes.
    assert controls == set(fields) | set(keys) | {"#s-download-dir", "#s-cookie-file"}
    js = read("app.js")
    assert "saveChoice('vprovider', 'describe_provider'" in js and "saveChoice('engine', 'transcribe_engine'" in js
    assert "for (const [sel, body] of Object.entries(AUTO_SAVE)) {" in js
    assert "el.addEventListener('change', () => autoSave(el, body()));" in js


def test_saves_go_one_at_a_time():
    code = js_function("saveSettings")
    assert "saveQueue.then(" in code and "saveQueue = run.catch(() => {});" in code
    assert "api.post('/api/settings', body)" in code  # only the fields that changed
    assert "settingsChanged();" in code and "flashSaved(card);" in code
    fetch = js_function("fetchSettings")
    assert "await saveQueue;" in fetch and "if (saves === settingsSaves) SETTINGS = s;" in fetch
    changed = js_function("settingsChanged")
    assert "statusViews();" in changed and "loadStatus();" in changed and "drawPill();" in changed


def test_saved_note_next_to_each_cards_title():
    for card_id in ("s-describe", "s-transcribe", "s-login", "s-youtube", "s-folder", "s-advanced"):
        assert re.search(r'<div class="card-head"><h2[^>]*>.*?</h2><span class="saved-note" aria-live="polite">'
                         r'</span></div>', card(card_id)), card_id
    note = js_function("flashSaved")
    assert "note.replaceChildren(icon('check'), 'Saved')" in note and "3000" in note


def test_a_failed_save_says_why_under_the_field():
    error = js_function("fieldError")
    assert "'Not saved: ' + message" in error and "role: 'alert'" in error
    save = js_function("autoSave")
    # A menu or tick box goes back to what's saved; a text box keeps what was typed.
    assert "if (!typed && SETTINGS)" in save and "el.value = SETTINGS[field] ?? ''" in save
    assert "if (el.id === 's-browser') browserNotes();" in save  # Chrome refused on Windows
    css = read("style.css")
    assert re.search(r"\.field-error \{[^}]*color: var\(--critical-text\)", css)


def test_the_download_folder_saves_only_with_its_button():
    folder = card("s-folder")
    assert '<button type="button" class="btn primary" id="s-folder-use" hidden>Use this folder</button>' in folder
    assert "#s-download-dir" not in auto_save_fields()
    js = read("app.js")
    assert "folderBox.addEventListener('input', folderButton);" in js
    assert "folderBox.addEventListener('change'" not in js  # leaving a half-typed path must not save it
    assert "if (e.key === 'Enter') { e.preventDefault(); useFolder(); }" in js
    assert "folderUse.hidden = !SETTINGS || !typed || typed === SETTINGS.download_dir;" in js_function("folderButton")


# ---------------------------------------------------------------- key fields

KEYS = [  # box, saved key, link text, link (None: the YouTube card has its own steps), hint
    ("s-anthropic-key", "anthropic_api_key", "Get a key", "https://platform.claude.com/settings/keys",
     "Starts with sk-ant-."),
    ("s-gemini-key", "gemini_api_key", "Get a free key", "https://aistudio.google.com/apikey",
     "Keys that start with AQ. or AIza both work."),
    ("s-openai-key-v", "openai_api_key", "Get a key", "https://platform.openai.com/api-keys",
     "Starts with sk-. The same key works for AI transcription."),
    ("s-groq-key", "groq_api_key", "Get a free key", "https://console.groq.com/keys", "Starts with gsk_."),
    ("s-openai-key", "openai_api_key", "Get a key", "https://platform.openai.com/api-keys",
     "Starts with sk-. The same key works for Describe video."),
    ("s-youtube-key", "youtube_api_key", None, None, "Starts with AIza."),
]


@pytest.mark.parametrize("box, key, link_text, link, hint", KEYS)
def test_each_key_has_a_label_a_chip_a_link_check_and_remove(box, key, link_text, link, hint):
    page = settings_section()
    at = page.index(f'id="{box}"')
    field = page[page.rindex('<div class="key-field">', 0, at):page.index('class="key-result"', at) + 60]
    assert f'<label for="{box}">' in field
    assert '<span class="key-state"></span>' in field
    assert re.search(rf'<input type="password" id="{box}" autocomplete="off" spellcheck="false" '
                     rf'placeholder="Paste your key here" aria-describedby="{box}-hint">', field)
    assert f'<button type="button" class="btn small" data-check="{key}">Check key</button>' in field
    assert f'<button type="button" class="btn ghost small" data-clear="{key}">Remove key</button>' in field
    assert f'<p class="key-hint" id="{box}-hint">{hint}</p>' in field
    assert '<p class="key-result" aria-live="polite"></p>' in field
    if link:
        assert (f'<a class="key-link" href="{link}" target="_blank" rel="noopener noreferrer">{link_text}</a>'
                in field)
        assert link in (ROOT / "README.md").read_text(encoding="utf-8")  # the same pages as the README
        assert link in [url for _, url in server.KEY_PAGES.values()]  # and as Check key's own links


def test_the_page_names_the_keys_as_the_server_does():
    js = read("app.js")
    table = js[js.index("const KEY_CHECK = {"):js.index("};", js.index("const KEY_CHECK = {"))]
    names = dict(re.findall(r"(\w+_api_key): '(\w+)'", table))
    assert names == {setting: which for which, setting in server.KEY_SETTINGS.items()}


def test_check_key_answers_the_page_without_the_network(client, no_network):
    r = client.post("/api/check-key", json={"which": "groq"}, headers=H)
    assert r.status_code == 200
    assert r.json() == {"ok": False, "message": "Paste a key first.", "link": None, "refused": False, "blocked": False,
                        "accepted": False}
    assert client.post("/api/check-key", json={"which": "nope"}, headers=H).status_code == 400


def test_check_key_sends_the_typed_key_or_checks_the_saved_one():
    check = js_function("checkKey")
    assert "typed ? { which: KEY_CHECK[key], key: typed } : { which: KEY_CHECK[key] }" in check
    assert "waiting = 'Checking…'" in check and "keyResult(key, 'wait', () => [waiting])" in check
    assert "/^https:\\/\\//.test(r.link.url)" in check  # only a real web page becomes a link
    assert "rel: 'noopener noreferrer'" in check
    assert "if (ask !== keyChecks[key]) return null;" in check  # an older answer can't replace a newer one
    buttons = js_function("checkButtons")
    assert "'Checking…' : 'Check key'" in buttons and "aria-disabled" in buttons


def test_a_key_saves_on_paste_enter_or_leaving_the_box_then_is_checked():
    js = read("app.js")
    for listener in ("input.addEventListener('paste', () => setTimeout(() => saveKey(key, input)))",
                     "input.addEventListener('change', () => saveKey(key, input))",
                     "if (e.key === 'Enter') { e.preventDefault(); saveKey(key, input); }"):
        assert listener in js, listener
    save = js_function("saveKey")
    assert "saveSettings({ [key]: value }, input.closest('.card'))" in save
    assert "box.value = '';" in save  # the key leaves the page once it is saved
    assert "checkKey(key, '', 'Saved. Checking the key…', aiOfBox(key, input))" in save
    assert "'Not saved: ' + err.message" in save


def test_the_key_chip_shows_only_the_last_4_characters():
    keys = js_function("drawKeys")
    assert "'Saved · ends in ' + tail" in keys and "'No key saved yet'" in keys
    assert "\"Signed in with Anthropic's tool, no key needed\"" in keys
    assert "key === 'anthropic_api_key' && !!(STATUS && STATUS.claude_ready)" in keys
    assert "$('[data-clear]', field).hidden = !saved;" in keys
    view = settings.public_view({**settings.DEFAULTS, "gemini_api_key": "AQ.made-up-key-1234"})
    assert view["gemini_api_key"] == "" and view["gemini_api_key_hint"] == "…1234"  # what the chip is drawn from


def test_the_youtube_card_is_three_steps_with_links():
    youtube = card("s-youtube")
    steps = re.search(r'<ol class="steps">(.*?)</ol>', youtube, re.S).group(1)
    items = re.findall(r"<li>(.*?)</li>", steps, re.S)
    assert len(items) == 3
    for item, url in zip(items, ("https://console.cloud.google.com/projectcreate",
                                 "https://console.cloud.google.com/apis/library/youtube.googleapis.com",
                                 "https://console.cloud.google.com/apis/credentials")):
        assert f'href="{url}" target="_blank" rel="noopener noreferrer"' in item


def test_links_that_open_a_new_tab_are_safe():
    page, js = read("index.html"), read("app.js")
    assert page.count('target="_blank"') == page.count('target="_blank" rel="noopener noreferrer"') > 8
    assert js.count("target: '_blank'") == js.count("target: '_blank', rel: 'noopener")
    # Round 5: the Windows note became the Chrome steps, with the add-on's page and Firefox's
    windows = page[page.index('id="s-windows-note"'):]
    windows = windows[:windows.index("</div>")]
    assert ('<a class="ext" href="https://www.mozilla.org/firefox/" target="_blank" rel="noopener noreferrer">'
            'install Firefox</a>') in windows
    assert ('<a class="ext" href="https://chromewebstore.google.com/detail/get-cookiestxt-locally/'
            'cclelndahbckbenkjhflpdbgdldlbecc" target="_blank" rel="noopener noreferrer">Get cookies.txt LOCALLY</a>'
            ) in windows


# ---------------------------------------------------------------- "What's set up" and "About this computer's setup"

def test_whats_set_up_says_how_to_fix_a_python_thats_too_new():
    setup = js_function("renderSetup")
    for text in ("groq(\"Quickest fix: use Groq for transcripts. It's free and fast. \")",
                 "btn('Set up Groq', setUpGroq, 'btn small')",
                 "`Or install Python ${pyNeeded()} from python.org `",
                 "href: 'https://www.python.org/downloads/', target: '_blank', rel: 'noopener noreferrer' }, "
                 "'Open python.org'",
                 "`, then close the black window and start the app again with ${startFile()}: it switches over by itself.`",
                 "the free AI transcriber doesn't work with ${py} ${pyYet()}."):
        assert text in setup, text
    assert "replaceKids($('#s-setup-list'), [...problems, ...rows]);" in setup  # problems first
    assert "ICONS = { ok: 'check', warn: 'alert', problem: 'alert', opt: 'circle', info: 'info' }" in setup
    icons = read("app.js")[read("app.js").index("const ICON_PATHS = {"):]
    assert "circle:" in icons and "info:" in icons
    # The text reader and sound labels are an info line: Describe video still works without them.
    assert "rows.push(row('info', name, tooNew()" in setup
    assert "Describe video still works" in setup
    groq = js_function("setUpGroq")
    assert "pickChoice('engine', 'groq')" in groq and "focus: '#s-groq-key'" in groq
    for text in ("'Video converter'", "'Saving downloads'", "go('Change folder', { card: '#s-folder', focus: '#s-download-dir' })"):
        assert text in setup, text


def test_whats_set_up_and_the_notes_follow_every_save_and_status_check():
    views = js_function("statusViews")
    for part in ("drawKeys();", "renderSetup();", "renderStatusList();", "tAiNote();", "aiNote();", "providerLabels();"):
        assert part in views, part
    status = js_function("loadStatus")
    assert "drawPill();" in status and "statusViews();" in status
    css = read("style.css")
    assert re.search(r"\.setup-row\.problem \{[^}]*background: var\(--warning-wash\)", css)


def test_about_lists_the_sound_labels_and_marks_problems_in_amber():
    about = js_function("renderStatusList")
    assert "row('Sound labels (Describe video)', STATUS.sounds" in about
    assert "STATUS.local_ai ? row('AI model'" in about  # only with the free transcriber installed
    assert "ok === false ? 'badge-warn'" in about and "ok === false ? icon('alert')" in about
    assert "Use Groq, or install Python ${pyNeeded()}." in about
    css = read("style.css")
    assert ".badge-warn { color: var(--text); }" in css and ".badge-warn svg { color: var(--warning-ink); }" in css


def hex_color(block: str, token: str) -> str:
    return re.search(rf"{re.escape(token)}:\s*(#[0-9a-fA-F]{{6}})", block).group(1)


def contrast(a: str, b: str) -> float:
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_amber_parts_are_readable_in_light_and_dark():
    css = read("style.css")
    light = css[css.index(":root {"):css.index("@media (prefers-color-scheme: dark)")]
    dark_start = css.index("@media (prefers-color-scheme: dark)")
    dark = css[dark_start:css.index("\n}\n", dark_start)]
    for block in (light, dark):
        wash = hex_color(block, "--warning-wash")
        assert contrast(hex_color(block, "--text"), wash) >= 4.5  # the problem text
        assert contrast(hex_color(block, "--warning-link"), wash) >= 4.5  # "How to fix", links in a problem
        assert contrast(hex_color(block, "--warning-ink"), wash) >= 3  # the "!" icons
        assert contrast(hex_color(block, "--warning-ink"), hex_color(block, "--surface")) >= 3


# ---------------------------------------------------------------- the notes on the tabs

def test_the_transcripts_tab_warns_only_when_ai_transcription_cant_run():
    assert '<p class="ai-note small" id="t-ai-note"></p>' in read("index.html")
    note = js_function("tAiNote")
    for text in ("\"Videos without captions (most TikToks, Reels and Reddit videos) can't be transcribed: \"",
                 "`the free AI transcriber doesn't work with ${py} ${pyYet()}. Use a free Groq key instead. `",
                 "noteLink('Set up Groq', setUpGroq)",
                 "\"Videos without captions can't be transcribed yet: \") + \"the free AI transcriber isn't installed. \"",
                 "noteLink('How to fix', () => goToSetting({ card: '#s-setup' }))",
                 "`Add your ${name} key to transcribe videos without captions. `",
                 "noteLink('Open Settings', () => goToSetting(ENGINE_KEY_SETTING[st.engine]))",
                 "\"Files from your computer need AI transcription, which can't run yet: \""):
        assert text in note, text
    assert "if (!st || st.ok) { replaceKids(note, []); return; }" in note  # nothing when all is well
    assert ".ai-note:empty { display: none; }" in read("style.css")
    assert "makeUploader('t', { max: 50, onChange: () => { tAiNote(); formError('t'); } })" in read("app.js")  # files picked


def test_the_describe_tab_points_to_the_free_options():
    note = js_function("aiNote")
    assert ("parts = ['Claude needs a key, paid per use. ', noteLink('Add a Claude key', () => openKeySettings('claude')), "
            "'. Want it free? ',\n          noteLink('Use Gemini', useGemini), s.gemini_api_key_set ? ' (its key is saved)' "
            ": ' (free key from Google)',\n          ', or pick No AI for frames and the transcript only.'];") in note
    labels = js_function("providerLabels")
    assert ("`${o.dataset.label} (${aiReady(o.value) ? 'ready' : aiKeyRefused(o.value) ? 'key not accepted' "
            ": 'needs a key'})`") in labels
    assert "o.value" not in labels.replace("o.value in AI_KEYS", "").replace("aiReady(o.value)", "").replace(
        "aiKeyRefused(o.value)", "")  # the values stay
    menu = read("index.html")
    menu = menu[menu.index('<select id="v-provider">'):menu.index("</select>", menu.index('<select id="v-provider">'))]
    assert re.findall(r'<option value="(\w+)">', menu) == ["claude", "gemini", "openai", "ollama", "none"]
    for name in ("index.html", "app.js"):
        assert "ant auth login" not in read(name), name  # a developer command: it stays in the README


# ---------------------------------------------------------------- "Open Settings" on errors and notes

def test_errors_and_notes_that_mention_settings_get_a_button():
    box = js_function("errorBox")
    assert "const fix = !cancelled && settingsTarget(job.error, job.hint);" in box
    assert "fix && fixButton(fix, 'btn small')" in box
    assert "fix && fixButton(fix, 'btn small ghost note-btn')" in js_function("noteItem")
    assert "return btn('Open Settings', () => goToSetting(fix), cls);" in js_function("fixButton")
    assert read("app.js").count(".map(noteItem)") == 4  # transcripts, downloads, descriptions, analytics


class FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code, self.text = status_code, text

    def json(self):
        raise ValueError("not JSON")


def raised(fn, *args) -> ToolkitError:
    with pytest.raises(ToolkitError) as caught:
        fn(*args)
    return caught.value


def hint_texts(monkeypatch) -> dict:
    """The app's real errors and notes that mention Settings, each as [message, hint]."""
    texts = {}
    for name in ("COOKIE_HINT", "WINDOWS_BROWSER_HINT", "COOKIE_READ_HINT", "SAFARI_HINT", "MAC_FOLDER_HINT",
                 "CAPTCHA_HINT"):
        texts[name] = ["Some site error", getattr(errors, name)]
    texts["403"] = ["HTTP Error 403: Forbidden", errors.hint_for("HTTP Error 403: Forbidden")]

    # AI transcription: the free transcriber can't run (Python too new, or not installed), or Groq has no key.
    monkeypatch.setattr(whisper_engine, "local_available", lambda: False)
    for too_new in (True, False):
        monkeypatch.setattr(python_rule, "too_new", lambda *a, **k: too_new)
        err = raised(whisper_engine._transcribe, "clip.mp3", None, False, (0, 1))
        texts[f"transcriber too_new={too_new}"] = [str(err), err.hint]
    settings.save({"transcribe_engine": "groq"})
    err = raised(whisper_engine._transcribe, "clip.mp3", None, False, (0, 1))
    texts["no Groq key"] = [str(err), err.hint]

    # Describe video
    for name, err in {
        "no Claude key": vision._no_claude_key(),
        "no Gemini key": raised(vision.GeminiProvider, "gemini-3.8-flash", ""),
        "no OpenAI key": raised(vision.OpenAIProvider, "gpt-5.4-mini", ""),
        "Gemini key refused": raised(vision._raise_for, FakeResponse(401), "Gemini", "m", "Check the Gemini key in "
                                     + vision.SETTINGS_HINT),
        "Gemini model unknown": raised(vision._raise_for, FakeResponse(404), "Gemini", "m", "x"),
        "Gemini daily limit": raised(vision._raise_for, FakeResponse(429, "GenerateRequestsPerDay"), "Gemini", "m", "x"),
        "Claude model": vision._claude_error(SimpleNamespace(type="not_found_error", status_code=404, api_message="no"),
                                             "Opus", "claude-opus-5-5"),
        "Claude spend limit": vision._claude_error(SimpleNamespace(
            type="", error_code="enforced_spend_limit_reached", status_code=400, api_message="spend limit"), "Opus", "m"),
    }.items():
        texts[name] = [str(err), err.hint]

    # Notes and errors made inside bigger functions, as the app words them. The pieces (the whole message and hint
    # when none are given) are checked to be in the module word for word, so a change there shows up here.
    for name, (module, message, hint, pieces) in {
        "analytics note": ("analytics.py", "Likes and comments need a Deep scan (tick the box) or a free YouTube "
                                           "API key in Settings.", None, None),
        "Check login": ("downloader.py", "Your browser login couldn't be read. Press Check login in Settings to see "
                                         "why.", None, ["couldn't be read. Press Check login in Settings to see why."]),
        "download folder": ("server.py", "The download folder can't be used. Choose another one in Settings.", None,
                            None),
        "smaller model": ("whisper_engine.py", "Couldn't load the AI model: out of memory",
                          "Check your internet connection (the model downloads once), or pick a smaller model in "
                          "Settings.", ["Couldn't load the AI model: ", "Check your internet connection (the model "
                                        "downloads once), or pick a smaller ", "model in Settings."]),
        "proxy": ("vision.py", "The proxy in Settings can't be used for Claude.", "Use an address like "
                  "http://host:port. SOCKS proxies don't work for the AI providers.",
                  ["The proxy in Settings can't be used for Claude.", "Use an address like http://host:port. SOCKS "
                                                                       "proxies don't work for the AI "]),
        "Ollama": ("vision.py", "Nothing at http://127.0.0.1:11434 answers like Ollama.", "Check the Ollama address "
                   "in Settings > Describe video. It is usually http://127.0.0.1:11434 (without /v1 or /api at the end).",
                   ["answers like Ollama.", 'Check the Ollama address in " + SETTINGS_HINT + " It is usually ']),
        "unknown AI": ("describe.py", "Unknown AI choice.", "Pick one in the Describe tab or in Settings.", None),
    }.items():
        source = (ROOT / "toolkit" / module).read_text(encoding="utf-8")
        for piece in pieces or [message, hint]:
            assert piece is None or piece in source, (module, piece)
        texts[name] = [message, hint]
    texts["not about Settings"] = ["YouTube is limiting this computer for now.", errors.JS_RUNTIME_HINT]
    return texts


@needs_node
def test_open_settings_goes_to_the_card_the_hint_names(monkeypatch):
    texts = hint_texts(monkeypatch)
    code = js_function("settingsTarget") + "\nfunction main(all) { const out = {}; " \
                                          "for (const [name, t] of Object.entries(all)) out[name] = settingsTarget(...t); return out; }"
    got = run_js(code, texts)
    login = {"card": "#s-login", "focus": "#s-browser"}
    expected = {
        # Round 5: the Chrome steps (on Windows, where this hint is shown), or the browser menu when they're hidden
        "COOKIE_HINT": login, "WINDOWS_BROWSER_HINT": {"card": "#s-login", "focus": ["#s-windows-note", "#s-browser"]},
        "COOKIE_READ_HINT": login,
        "SAFARI_HINT": login,  # "System Settings" is the Mac's, but it also says "pick Firefox ... in Settings"
        "MAC_FOLDER_HINT": {"card": "#s-folder", "focus": "#s-download-dir"},
        "CAPTCHA_HINT": login, "403": login,
        "transcriber too_new=True": {"card": "#s-transcribe", "focus": "#s-groq-key"},
        "transcriber too_new=False": {"card": "#s-transcribe", "focus": "#s-groq-key"},
        "no Groq key": {"card": "#s-transcribe", "focus": "#s-groq-key"},
        "no Claude key": {"card": "#s-describe", "focus": "#s-anthropic-key", "keyFor": "claude"},
        "no Gemini key": {"card": "#s-describe", "focus": "#s-gemini-key", "keyFor": "gemini"},
        "no OpenAI key": {"card": "#s-describe", "focus": "#s-openai-key-v", "keyFor": "openai"},
        "Gemini key refused": {"card": "#s-describe", "focus": "#s-gemini-key", "keyFor": "gemini"},
        "Gemini model unknown": {"card": "#s-describe", "focus": "#s-gemini-model", "keyFor": "gemini"},
        "Gemini daily limit": {"card": "#s-describe", "focus": 'input[name="vprovider"]:checked'},
        "Claude model": {"card": "#s-describe", "focus": "#s-claude-model", "keyFor": "claude"},
        "Claude spend limit": None,  # "platform.claude.com (Settings > Limits)" is Anthropic's website
        "analytics note": {"card": "#s-youtube", "focus": "#s-youtube-key"},
        "Check login": {"card": "#s-login", "focus": "#s-cookie-check"},
        "download folder": {"card": "#s-folder", "focus": "#s-download-dir"},
        "smaller model": {"card": "#s-transcribe", "focus": "#s-model"},
        "proxy": {"card": "#s-advanced", "focus": "#s-proxy"},
        "Ollama": {"card": "#s-describe", "focus": "#s-ollama-url"},
        "unknown AI": {"card": "#s-describe", "focus": 'input[name="vprovider"]:checked'},
        "not about Settings": None,
    }
    assert set(got) == set(expected)
    for name, want in expected.items():
        assert got[name] == want, (name, texts[name])


# ---------------------------------------------------------------- after the review

# Enough of a page for h(): elements with a class, text, attributes, click handlers and children.
FAKE_DOM = r"""
class Node {}
class Text extends Node { constructor(t) { super(); this.data = t; } get textContent() { return this.data; } }
class El extends Node {
  constructor(tag) { super(); this.tag = tag; this.kids = []; this.attrs = {}; this.className = ''; this.on = {}; }
  set textContent(v) { this.kids = [new Text(String(v))]; }
  get textContent() { return this.kids.map(k => k.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(type, fn) { this.on[type] = fn; }
  append(...kids) { this.kids.push(...kids); }
  all(test) { return this.kids.flatMap(k => (k instanceof El ? [...(test(k) ? [k] : []), ...k.all(test)] : [])); }
}
const document = { createElement: tag => new El(tag), createTextNode: t => new Text(t) };
const icon = name => h('i', { class: 'icon-' + name });
const btn = (label, onclick, cls = 'btn small') => h('button', { type: 'button', class: cls, onclick }, label);
"""

READY = {"platform": "linux", "start_file": "start.sh", "python": "3.13.1", "ffmpeg": True, "folder_ok": True,
         "local_ai": True, "engine": "local", "ocr": True, "sounds": True, "claude_ready": False}
CLAUDE = {"transcribe_engine": "local", "describe_provider": "claude", "anthropic_api_key_set": True,
          "anthropic_api_key_hint": "…AAAA", "cookies_browser": "", "cookies_file": False, "youtube_api_key_set": False}


def setup_rows(cases: list) -> list:
    """Runs renderSetup for each [status, settings, refused keys]: each row's kind, name, state, fix lines, the text
    kept on one line, and its buttons with their class and where they go."""
    code = "\n".join([
        FAKE_DOM, js_function("h"),
        "let STATUS = null, SETTINGS = null, refusedKeys = {}, list = [], went = [];",
        *map(js_const, ("pyVersion", "pyNeeded", "pyYet", "startFile", "tooNew", "transcribeEngine", "AI_KEYS",
                        "AI_NAMES", "AI_COMPANIES", "aiKeyRefused", "KEY_INPUT", "ENGINE_KEYS", "ENGINE_NAMES",
                        "ENGINE_KEY_SETTING", "keyEnd", "lockedOnWindows", "nf", "isNum", "siteNames", "loggedOut",
                        "UNREADABLE")),
        js_const_block("claudeReady"), js_const_block("andList"),
        *map(js_function, ("fileSafe", "startAgain", "folderProblemText", "transcriberState", "aiReady", "refusedNote",
                           "keyRefused", "keyBlocked", "savedSites", "notLoggedIn", "renderSetup")),
        "const $ = sel => ({ click() {} });",
        "function replaceKids(el, kids) { list = kids; }",
        "function goToSetting(where) { went.push(where); return Promise.resolve(); }",
        "function setUpGroq() { went.push('setUpGroq'); }",
        "function setUpGemini() { went.push('setUpGemini'); }",
        "const browserName = v => ({ chrome: 'Chrome', edge: 'Edge', brave: 'Brave', firefox: 'Firefox' })[v] || v;",
        """function main(cases) {
          return cases.map(([st, s, refused]) => {
            STATUS = st; SETTINGS = s; refusedKeys = refused || {};
            renderSetup();
            return list.map(li => {
              const text = cls => li.all(e => e.className === cls).map(e => e.textContent);
              const buttons = li.all(e => e.tag === 'button' || (e.tag === 'a' && e.className.includes('btn')));
              return {
                kind: li.className.replace('setup-row ', ''), name: li.all(e => e.tag === 'b')[0].textContent,
                state: text('state')[0], fixes: text('fix'), nowrap: text('nowrap'),
                buttons: buttons.map(b => {
                  went = [];
                  if (b.on.click) b.on.click();
                  return [b.textContent, b.className, went[0] ?? b.attrs.href ?? null];  // a link: where it goes
                }),
              };
            });
          });
        }""",
    ])
    return [{row["name"]: row for row in rows} for rows in run_js(code, cases)]


LOGIN = "Instagram, Facebook and Reddit"
NO_CAPTIONS = "Transcripts of videos without captions"


@needs_node
def test_whats_set_up_says_a_windows_login_from_chrome_cant_work():
    windows = {**READY, "platform": "win32", "start_file": "Start-Windows"}
    got = setup_rows([[windows, {**CLAUDE, "cookies_browser": "chrome"}],
                      [windows, {**CLAUDE, "cookies_browser": "brave"}],
                      [windows, {**CLAUDE, "cookies_browser": "chrome", "cookies_file": True}],
                      [windows, {**CLAUDE, "cookies_browser": "firefox"}],
                      [READY, {**CLAUDE, "cookies_browser": "chrome"}]])
    # Round 5: the button shows the Chrome steps in the card (on Windows; the browser menu when they're hidden)
    assert got[0][LOGIN] == {
        "kind": "warn", "name": LOGIN, "fixes": [], "nowrap": [],
        "state": "Chrome's login can't be read on Windows. Save it to a file instead, or pick Firefox (log in to the "
                 "sites there once).",
        "buttons": [["Show the steps", "btn small", {"card": "#s-login", "focus": ["#s-windows-note", "#s-browser"]}]]}
    assert got[1][LOGIN]["state"].startswith("Brave's login can't be read on Windows.")
    # cookies.txt is used instead of the browser (an older app version doesn't name its sites); Firefox works on
    # Windows; Chrome works elsewhere
    assert (got[2][LOGIN]["kind"], got[2][LOGIN]["state"]) == ("ok", "Using your cookies.txt file.")
    assert (got[3][LOGIN]["kind"], got[3][LOGIN]["state"]) == ("ok", "Using your Firefox login.")
    assert (got[4][LOGIN]["kind"], got[4][LOGIN]["state"]) == ("ok", "Using your Chrome login.")
    assert got[4][LOGIN]["buttons"] == [["Check login", "btn small", {"card": "#s-login", "focus": "#s-cookie-check"}]]


@needs_node
def test_whats_set_up_without_the_video_converter():
    no_converter = {**READY, "ffmpeg": False}
    got = setup_rows([[no_converter, CLAUDE], [no_converter, {**CLAUDE, "anthropic_api_key_set": False}],
                      [no_converter, {**CLAUDE, "describe_provider": "none"}]])
    rows = got[0]
    assert rows["Video converter"] == {
        "kind": "problem", "name": "Video converter", "nowrap": [], "buttons": [],
        "state": "Missing. Downloads, Describe video and transcripts of videos without captions need it. Caption "
                 "transcripts still work.",
        "fixes": ["To install it, close the black window, then run start.sh again."]}
    assert list(rows)[0] == "Video converter"  # a problem: first
    assert rows["Transcripts from captions"]["kind"] == "ok"  # captions need no converter
    for name in (NO_CAPTIONS, "Describe video"):  # the AI parts need it: not "Ready"
        assert (rows[name]["kind"], rows[name]["state"]) == ("warn", "Not ready: needs the video converter (see above).")
    # Claude without a key says so as before (the converter is the problem above it); No AI needs frames too
    assert got[1]["Describe video"]["state"] == "Needs a key: Claude is paid per use."
    assert got[2]["Describe video"]["state"] == "Not ready: needs the video converter (see above)."


@needs_node
def test_whats_set_up_shows_keys_their_company_turned_down():
    groq = {**CLAUDE, "transcribe_engine": "groq", "groq_api_key_set": True, "groq_api_key_hint": "…bad9"}
    gemini = {**CLAUDE, "describe_provider": "gemini", "gemini_api_key_set": True, "gemini_api_key_hint": "…bad9"}
    youtube = {**CLAUDE, "youtube_api_key_set": True, "youtube_api_key_hint": "…yt12"}
    got = setup_rows([[READY, groq, {"groq_api_key": "…bad9"}], [READY, groq, {"groq_api_key": "…old1"}],
                      [READY, gemini, {"gemini_api_key": "…bad9"}],
                      [READY, {**CLAUDE, "anthropic_api_key_hint": "…bad1"}, {"anthropic_api_key": "…bad1"}],
                      [READY, youtube, {"youtube_api_key": "…yt12"}], [READY, youtube]])
    assert got[0][NO_CAPTIONS] == {
        "kind": "problem", "name": NO_CAPTIONS, "fixes": [], "nowrap": [],
        "state": "Not ready: Groq didn't accept your key. Paste it again.",
        "buttons": [["Change key", "btn small", {"card": "#s-transcribe", "focus": "#s-groq-key"}]]}
    assert (got[1][NO_CAPTIONS]["kind"], got[1][NO_CAPTIONS]["state"]) == ("ok", "Ready: Groq.")  # another key
    assert got[2]["Describe video"] == {
        "kind": "warn", "name": "Describe video", "fixes": [], "nowrap": [],
        "state": "Not ready: Google didn't accept your Gemini key. Paste it again.",
        "buttons": [["Change key", "btn small", {"card": "#s-describe", "focus": "#s-gemini-key", "keyFor": "gemini"}]]}
    assert got[3]["Describe video"]["state"] == "Not ready: Anthropic didn't accept your Claude key. Paste it again."
    assert got[4]["Exact YouTube channel numbers"] == {
        "kind": "warn", "name": "Exact YouTube channel numbers", "fixes": [], "nowrap": [],
        "state": "Google didn't accept your YouTube key. Paste it again.",
        "buttons": [["Change key", "btn small", {"card": "#s-youtube", "focus": "#s-youtube-key"}]]}
    assert got[5]["Exact YouTube channel numbers"]["state"] == "YouTube key saved."


@needs_node
def test_whats_set_up_says_how_to_unblock_a_youtube_key():
    """Google knows the key, but its restrictions keep the app out: pasting it again can't help. The row says what to
    change in Google Cloud Console, links to it, and its button checks the key again."""
    youtube = {**CLAUDE, "youtube_api_key_set": True, "youtube_api_key_hint": "…yt12"}
    got = setup_rows([[READY, youtube, {"youtube_api_key": {"end": "…yt12", "why": "blocked"}}],
                      [READY, youtube, {"youtube_api_key": {"end": "…old1", "why": "blocked"}}],  # another key
                      [READY, youtube, {"youtube_api_key": {"end": "…yt12", "why": "refused"}}]])
    assert got[0]["Exact YouTube channel numbers"] == {
        "kind": "warn", "name": "Exact YouTube channel numbers", "nowrap": [],
        "state": "Google knows your YouTube key, but its restrictions block this app.",
        "fixes": ["In Google Cloud Console (APIs & Services > Credentials), open the key, set Application restrictions "
                  "to None, and under API restrictions allow YouTube Data API v3. Open Google Cloud Console Changes "
                  "take a few minutes to work, then press Check key."],
        "buttons": [["Open Google Cloud Console", "btn small", "https://console.cloud.google.com/apis/credentials"],
                    ["Check key", "btn small", {"card": "#s-youtube", "focus": "#s-youtube-key"}]]}
    assert got[1]["Exact YouTube channel numbers"]["state"] == "YouTube key saved."
    assert got[2]["Exact YouTube channel numbers"]["state"] == "Google didn't accept your YouTube key. Paste it again."
    setup = js_function("renderSetup")
    assert "await goToSetting(youtube);\n        $('[data-check=\"youtube_api_key\"]').click();" in setup
    assert "href: 'https://console.cloud.google.com/apis/credentials', target: '_blank', rel: 'noopener noreferrer' }" \
        in setup


@needs_node
def test_on_an_intel_mac_the_page_doesnt_say_yet():
    """Packages for the AI parts stopped at Python 3.13 on Intel Macs: waiting won't help there, so the page says
    "doesn't work with Python 3.14 on an Intel Mac", as the status sends it, and "yet" elsewhere or from an older app."""
    code = "\n".join(["let STATUS = null;", js_const("pyYet"),
                      "function main(cases) { return cases.map(st => { STATUS = st; return pyYet(); }); }"])
    assert run_js(code, [{"local_ai_yet": "on an Intel Mac"}, {"local_ai_yet": "yet"}, {}, None,
                         {"local_ai_yet": ""}, {"local_ai_yet": 5}]) == [
        "on an Intel Mac", "yet", "yet", "yet", "yet", "yet"]
    intel = {**READY, "platform": "darwin", "start_file": "Start-Mac", "python": "3.14.0", "local_ai": False,
             "local_ai_too_new": True, "local_ai_python": "3.13", "local_ai_yet": "on an Intel Mac", "ocr": False,
             "sounds": False}
    got = setup_rows([[intel, CLAUDE], [{**intel, "local_ai_yet": "yet", "local_ai_python": "3.14"}, CLAUDE]])
    rows = got[0]
    assert rows[NO_CAPTIONS]["state"].startswith(
        "Not ready: the free AI transcriber doesn't work with Python 3.14 on an Intel Mac. YouTube captions still work")
    assert rows[NO_CAPTIONS]["fixes"][1] == ("Or install Python 3.13 from python.org Open python.org, then close the "
                                             "black window and start the app again with Start-Mac: it switches over "
                                             "by itself.")
    assert rows["On-screen text reader and sound labels"]["state"].startswith(
        "Not installed: they don't work with Python 3.14 on an Intel Mac. Describe video still works")
    assert "doesn't work with Python 3.14 yet." in got[1][NO_CAPTIONS]["state"]
    assert "${pyYet()}" in js_function("renderStatusList") and "${pyYet()}" in js_function("tAiNote")


@needs_node
def test_whats_set_up_offers_a_claude_key_and_gemini_without_switching():
    no_claude = {**CLAUDE, "anthropic_api_key_set": False}
    got = setup_rows([[READY, no_claude], [READY, {**no_claude, "gemini_api_key_set": True}],
                      [READY, {**no_claude, "gemini_api_key_set": True, "gemini_api_key_hint": "…bad9"},
                       {"gemini_api_key": "…bad9"}],
                      [READY, {**CLAUDE, "describe_provider": "openai"}],
                      [READY, {**CLAUDE, "describe_provider": "gemini"}]])
    claude_key = {"card": "#s-describe", "focus": "#s-anthropic-key", "keyFor": "claude"}
    assert got[0]["Describe video"] == {
        "kind": "warn", "name": "Describe video", "nowrap": [], "state": "Needs a key: Claude is paid per use.",
        "fixes": ["Want it free? Gemini has a free key. Set up Gemini"],
        "buttons": [["Set up Gemini", "btn small", "setUpGemini"], ["Add a Claude key", "btn small", claude_key]]}
    # With a Gemini key saved, it's offered as it is
    assert got[1]["Describe video"]["fixes"] == ["Or use Gemini: its key is saved. Use Gemini"]
    assert got[1]["Describe video"]["buttons"][0] == ["Use Gemini", "btn small", "setUpGemini"]
    assert got[2]["Describe video"]["fixes"] == ["Want it free? Gemini has a free key. Set up Gemini"]  # turned down
    assert got[3]["Describe video"]["buttons"][-1] == [
        "Add an OpenAI key", "btn small", {"card": "#s-describe", "focus": "#s-openai-key-v", "keyFor": "openai"}]
    assert got[4]["Describe video"]["buttons"] == [
        ["Add a Gemini key", "btn small", {"card": "#s-describe", "focus": "#s-gemini-key", "keyFor": "gemini"}]]


@needs_node
def test_whats_set_up_buttons_all_look_like_buttons_and_the_start_file_stays_whole():
    windows = {**READY, "platform": "win32", "start_file": "Start-Windows", "local_ai": False, "local_ai_too_new": False,
               "ocr": False}
    got = setup_rows([[windows, {**CLAUDE, "cookies_browser": "firefox", "youtube_api_key_set": True}],
                      [READY, {**CLAUDE, "anthropic_api_key_set": False}]])
    assert got[0][NO_CAPTIONS]["fixes"][0] == ("To install it, close the black window, then double-click Start-Windows "
                                               "again. It needs the internet for a few minutes.")
    assert got[0][NO_CAPTIONS]["nowrap"] == ["Start-Windows"]  # not split at its hyphen
    assert got[0]["On-screen text reader"]["nowrap"] == ["Start-Windows"]
    buttons = [b for rows in got for row in rows.values() for b in row["buttons"]]
    assert len(buttons) >= 8 and {cls for _, cls, _ in buttons} == {"btn small"}  # bordered, lined up
    assert {label for label, _, _ in buttons} >= {"Change", "Check login", "Set up Groq", "Add a key", "Set up Gemini"}


@needs_node
def test_the_start_file_name_is_kept_on_one_line():
    code = "\n".join([FAKE_DOM, js_function("h"), "let STATUS = null;", js_const("startFile"),
                      js_function("fileSafe"),
                      "function main(cases) { return cases.map(([file, text]) => { STATUS = { start_file: file }; "
                      "return fileSafe(text).map(p => (typeof p === 'string' ? p : [p.className, p.textContent])); }); }"])
    assert run_js(code, [["Start-Windows", "Double-click Start-Windows, then Start-Windows again."],
                         ["start.sh", "Run start.sh again."], ["Start-Mac", "Nothing to keep."]]) == [
        ["Double-click ", ["nowrap", "Start-Windows"], ", then ", ["nowrap", "Start-Windows"], " again."],
        ["Run start.sh again."], ["Nothing to keep."]]
    assert ".nowrap { white-space: nowrap; }" in read("style.css")
    js = read("app.js")
    # Everywhere the Start file is named: the setup list, the About list, errors, notes, keys, fields and toasts
    for name in ("renderSetup", "renderStatusList", "errorBox", "noteItem", "fieldError", "toast", "showLogin"):
        assert "fileSafe(" in js_function(name), name
    assert js.count("...fileSafe('Not ") == 3  # a key not saved, not removed, a field not saved
    # The About list's value is one span: its line is a flex row, where loose text would split apart
    assert "h('span', null, ...(typeof text === 'string' ? fileSafe(text) : [text]))" in js_function("renderStatusList")


def test_check_login_keeps_the_start_file_whole_and_tells_the_header():
    """The Check login line can name the Start file ("... start the app again with Start-Windows"): kept on one line.
    A check that finds the app stopped marks the header too, not only the line."""
    login = js_function("showLogin")
    assert "$('#s-cookie-summary').replaceChildren(...fileSafe(summary));" in login
    assert "$('#s-cookie-problem').replaceChildren(...fileSafe(problem));" in login
    js = read("app.js")
    check = js[js.index("$('#s-cookie-check').addEventListener('click'"):js.index("$('#s-cookie-upload')")]
    assert "if (err.offline) setOnline(false);" in check


def test_the_about_list_stacks_on_a_phone():
    """At 390 px the label and its note side by side left the notes a narrow column: they go one under the other."""
    css = read("style.css")
    narrow = re.search(r"@media \(max-width: (\d+)px\) \{\s*\.status-list \{ grid-template-columns: minmax\(0, 1fr\); "
                       r"gap: 0; \}\s*\.status-list dt \{ margin-top: 10px; \}\s*\.status-list dt:first-child "
                       r"\{ margin-top: 0; \}\s*\.status-list dd \{ margin-top: 2px; \}\s*\}", css)
    assert narrow and 430 <= int(narrow.group(1)) <= 640


def refused_memory() -> str:
    """app.js's notes about keys turned down, as they are: kept in the browser, and shared by its tabs."""
    js = read("app.js")
    return js[js.index("  const REFUSED_STORE = "):js.index("  // The chip next to each key's name")]


# Two tabs of the app in one browser: each runs the notes' code on its own, with the same storage. A tab hears what
# the other one keeps only through a 'storage' event, which the browser sends later (deliver() here).
TWO_TABS = r"""
const store = {};
let throws = false;
const localStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { if (throws) throw new Error('QuotaExceededError'); store[k] = v; },
};
function tab() {
  let SETTINGS = null, drawn = 0, heard = null;
  const window = { addEventListener: (type, fn) => { if (type === 'storage') heard = fn; } };
  function drawPill() { drawn++; }
  function statusViews() { drawn++; }
  %s
  return {
    set settings(s) { SETTINGS = s; },
    get drawn() { return drawn; },
    keyRefused, keyBlocked, noteRefused,
    deliver: key => heard({ key }),
  };
}
"""


@needs_node
def test_a_key_turned_down_is_remembered_until_another_is_saved():
    code = "\n".join([
        TWO_TABS % refused_memory(),
        """function main() {
          const out = [];
          store['social-toolkit-refused-keys'] = JSON.stringify({ groq_api_key: '…gq12' });  // from before
          const a = tab();
          a.settings = { groq_api_key_set: true, groq_api_key_hint: '…gq12' };
          out.push(a.keyRefused('groq_api_key'));  // remembered from before the page was reloaded
          a.settings = { gemini_api_key_set: true, gemini_api_key_hint: '…bad9' };
          out.push(a.keyRefused('gemini_api_key'));
          a.noteRefused('gemini_api_key', true);
          out.push(a.keyRefused('gemini_api_key'), JSON.parse(store['social-toolkit-refused-keys']).gemini_api_key, a.drawn);
          a.settings = { gemini_api_key_set: true, gemini_api_key_hint: '…1234' };  // another key, saved elsewhere
          out.push(a.keyRefused('gemini_api_key'));
          a.settings = { gemini_api_key_set: true, gemini_api_key_hint: '…bad9' };
          a.noteRefused('gemini_api_key', false);  // checked again and accepted, saved again, or removed
          out.push(a.keyRefused('gemini_api_key'), Object.keys(JSON.parse(store['social-toolkit-refused-keys'])));
          return out;
        }""",
    ])
    assert run_js(code, None) == [True, False, True, "…bad9", 2, False, False, ["groq_api_key"]]


@needs_node
def test_the_tabs_share_what_was_found_about_the_keys():
    """Tab A was told Google turned the Gemini key down; tab B, opened later, found it works. A's old note must
    neither come back when A notes something else, nor stay on A's screen."""
    code = "\n".join([
        TWO_TABS % refused_memory(),
        """function main() {
          const out = [], gemini = { gemini_api_key_set: true, gemini_api_key_hint: '…4242', youtube_api_key_set: true,
                                     youtube_api_key_hint: '…yt12' };
          const a = tab();
          a.settings = gemini;
          a.noteRefused('gemini_api_key', true);
          const b = tab();
          b.settings = gemini;
          out.push(b.keyRefused('gemini_api_key'));  // B starts with what A found
          b.noteRefused('gemini_api_key', false);  // B: "Works: Google accepted this key."
          // Before A hears of it, A notes something about another key: only that key's note changes
          a.noteRefused('youtube_api_key', false);
          out.push(store['social-toolkit-refused-keys']);
          const drawn = a.drawn;
          a.deliver('social-toolkit-refused-keys');  // the browser tells A
          out.push(a.keyRefused('gemini_api_key'), a.drawn > drawn);
          a.deliver('something-else');  // another app's storage: nothing to do (2 draws for each of the 3 above)
          out.push(a.drawn);
          // A YouTube key whose restrictions keep the app out: noted as such, and still not ready
          a.noteRefused('youtube_api_key', true, 'blocked');
          out.push(JSON.parse(store['social-toolkit-refused-keys']).youtube_api_key, a.keyRefused('youtube_api_key'),
                   a.keyBlocked('youtube_api_key'), b.keyBlocked('youtube_api_key'));
          b.deliver(null);  // the browser's storage for the page was cleared: B reads it again
          out.push(b.keyBlocked('youtube_api_key'), b.keyBlocked('gemini_api_key'));
          // A browser that keeps nothing: this tab still knows
          throws = true;
          a.noteRefused('gemini_api_key', true);
          out.push(a.keyRefused('gemini_api_key'), a.keyBlocked('youtube_api_key'));
          return out;
        }""",
    ])
    assert run_js(code, None) == [
        True, "{}", False, True, 6,
        {"end": "…yt12", "why": "blocked"}, True, True, False,
        True, False,
        True, True]


@needs_node
def test_check_key_notes_what_the_answer_says_about_the_saved_key():
    """ok, or "The key works, but ..." (accepted): any mark goes. Refused: marked. Blocked: marked as blocked. An
    answer that says nothing about the key (no internet), or one about a key typed in the box, changes nothing."""
    code = "\n".join([
        "const keyChecks = {}, offlineKeys = new Set(), noted = [], KEY_CHECK = { gemini_api_key: 'gemini' };",
        "let answer = null;",
        "const api = { post: async () => answer };",
        "function noteRefused(...args) { noted.push(args); }",
        "async function useWorkingAI() { return ''; }",
        "function checkButtons() {}", "function keyResult() {}", "const icon = () => '', h = () => '';",
        js_function("checkKey"),
        """async function main(cases) {
          const out = [];
          for (const [r, typed] of cases) {
            answer = r; noted.length = 0;
            await checkKey('gemini_api_key', typed);
            out.push(noted.slice());
          }
          return out;
        }""",
    ])
    assert run_js(code, [
        [{"ok": True, "refused": False, "blocked": False, "accepted": True}, ""],
        [{"ok": False, "refused": False, "blocked": False, "accepted": True}, ""],  # the key works, but ...
        [{"ok": False, "refused": True, "blocked": False, "accepted": False}, ""],
        [{"ok": False, "refused": True, "blocked": True, "accepted": False}, ""],
        [{"ok": False, "refused": False, "blocked": False, "accepted": False}, ""],  # no internet
        [{"ok": True, "refused": False}, ""],  # an older app version
        [{"ok": False, "refused": True, "blocked": False, "accepted": False}, "AQ.typed-in-the-box"],
    ]) == [
        [["gemini_api_key", False, "refused"]], [["gemini_api_key", False, "refused"]],
        [["gemini_api_key", True, "refused"]], [["gemini_api_key", True, "blocked"]], [],
        [["gemini_api_key", False, "refused"]], []]
    assert "noteRefused(key, false);" in js_function("saveKey")  # another key: what was found no longer counts
    js = read("app.js")
    remove = js[js.index("$$('[data-clear]').forEach("):js.index("// ---- download folder")]
    assert "noteRefused(key, false);" in remove


@needs_node
def test_a_key_turned_down_isnt_ready_anywhere():
    code = "\n".join([
        "let STATUS = { claude_ready: false }, SETTINGS = null, refusedKeys = {};",
        *map(js_const, ("AI_KEYS", "aiKeyRefused", "keyEnd")), js_const_block("claudeReady"),
        js_function("aiReady"), key_notes(),
        "function main(cases) { return cases.map(([st, s, refused]) => { STATUS = st; SETTINGS = s; "
        "refusedKeys = refused; return ['claude', 'gemini', 'openai', 'ollama', 'none'].map(p => "
        "[aiReady(p), aiKeyRefused(p)]); }); }",
    ])
    keys = {"anthropic_api_key_set": True, "anthropic_api_key_hint": "…c1", "gemini_api_key_set": True,
            "gemini_api_key_hint": "…g1", "openai_api_key_set": False}
    assert run_js(code, [[{"claude_ready": False}, keys, {}],
                         [{"claude_ready": False}, keys, {"anthropic_api_key": "…c1", "gemini_api_key": "…g1"}],
                         [{"claude_ready": True}, {"anthropic_api_key_set": False}, {"anthropic_api_key": ""}]]) == [
        [[True, False], [True, False], [False, False], [True, False], [True, False]],
        [[False, True], [False, True], [False, False], [True, False], [True, False]],
        [[False, False], [False, False], [False, False], [True, False], [True, False]],  # a sign-in turned down
    ]
    keys_js = js_function("drawKeys")
    assert "const why = keyBlocked(key) ? ' · blocked for this app' : ' · not accepted';" in keys_js
    assert "saved ? savedText + why : 'Sign-in not accepted'" in keys_js
    assert "chip.classList.toggle('bad', refused);" in keys_js
    css = read("style.css")
    assert ".key-state.bad { color: var(--critical-text); }" in css and ".key-state.bad svg { color: var(--critical); }" in css
    note = js_function("aiNote")
    assert ("parts = [`${AI_COMPANIES[p]} didn't accept your ${AI_NAMES[p]} key. `, noteLink('Paste it again', () => "
            "openKeySettings(p))];") in note
    assert "`${name} didn't accept your key. Paste it again. `" in js_function("tAiNote")


def describe_switch(*parts: str) -> str:
    """useWorkingAI with what it reads. `stored` is what the browser keeps about the keys, shared by the app's tabs;
    refusedKeys is this tab's copy of it."""
    return "\n".join([
        "let STATUS = { claude_ready: false }, SETTINGS = null, refusedKeys = {}, stored = {}, keyRowFor = null;",
        "let saved = [], PAGE = {}, focused = null, notes = 0;",
        *map(js_const, ("AI_KEYS", "AI_NAMES", "aiKeyRefused", "keyEnd")), js_const_block("claudeReady"),
        js_function("aiReady"), key_notes(), js_function("useWorkingAI"),
        "function readRefused() { return stored; }",
        "const $ = (sel, within) => PAGE[sel] || (within ? null : {});", "const $$ = sel => [];",
        "function describeRows() {}", "function aiNote() { notes++; }",
        "async function saveSettings(body) { saved.push(body); SETTINGS = { ...SETTINGS, ...body }; return SETTINGS; }",
        *parts,
    ])


GEMINI_SAVED = {"gemini_api_key_set": True, "gemini_api_key_hint": "…g1"}


@needs_node
def test_a_working_key_added_in_describe_video_switches_to_its_ai():
    code = describe_switch(
        """async function main(cases) {
          const out = [];
          for (const [s, notes, provider, here] of cases) {
            SETTINGS = s; stored = notes; refusedKeys = here || notes; keyRowFor = provider; saved = [];
            out.push([await useWorkingAI(provider), saved, keyRowFor]);
          }
          return out;
        }""")
    gemini = GEMINI_SAVED
    claude = {"anthropic_api_key_set": True, "anthropic_api_key_hint": "…c1"}
    openai = {"openai_api_key_set": True, "openai_api_key_hint": "…o1"}
    got = run_js(code, [
        [{"describe_provider": "claude", **gemini}, {}, "gemini"],  # Claude has no key: Gemini now
        [{"describe_provider": "claude", **claude, **gemini}, {}, "gemini"],  # Claude can run: it stays
        [{"describe_provider": "claude", **claude, **gemini}, {"anthropic_api_key": "…c1"}, "gemini"],  # turned down
        [{"describe_provider": "openai", "openai_api_key_set": False, **claude}, {}, "claude"],
        [{"describe_provider": "none", **gemini}, {}, "gemini"],  # picked on purpose: left alone
        [{"describe_provider": "ollama", **gemini}, {}, "gemini"],
        [{"describe_provider": "gemini", **gemini}, {}, "gemini"],
        [{"describe_provider": "claude", **gemini}, {"gemini_api_key": "…g1"}, "gemini"],  # the new key can't run
        # This tab still has Gemini's key as turned down, but another tab found since that it works: what the
        # browser keeps counts, so a paid OpenAI key doesn't take over from a free key that works...
        [{"describe_provider": "gemini", **gemini, **openai}, {}, "openai", {"gemini_api_key": "…g1"}],
        # ...and the other way round
        [{"describe_provider": "gemini", **gemini, **openai}, {"gemini_api_key": "…g1"}, "openai", {}],
    ])
    assert got == [
        ["Describe video will use Gemini now.", [{"describe_provider": "gemini"}], None],
        ["", [], "gemini"],
        ["Describe video will use Gemini now.", [{"describe_provider": "gemini"}], None],
        ["Describe video will use Claude now.", [{"describe_provider": "claude"}], None],
        ["", [], "gemini"], ["", [], "gemini"], ["", [], "gemini"], ["", [], "gemini"],
        ["", [], "openai"],
        ["Describe video will use OpenAI now.", [{"describe_provider": "openai"}], None],
    ]
    check = js_function("checkKey")
    assert "if (!typed && r.ok && useFor) switched = await useWorkingAI(useFor);" in check
    assert "switched && ' ' + switched" in check  # the result line says so
    # Only for a key added in Describe video's own boxes
    assert "const aiOfBox = (key, el) => (el.closest('#s-describe') && KEY_AI[key]) || null;" in read("app.js")
    assert "checkKey(key, typed, 'Checking…', aiOfBox(key, b));" in read("app.js")


@needs_node
def test_use_gemini_in_the_describe_note_sticks_when_its_key_is_saved():
    """Claude has no key: "Use Gemini" in the note picks Gemini in the tab's menu and, when Gemini's key is saved,
    saves it as the default too, so it's still picked after a reload. Without a Gemini key only the menu changes
    (the note then says how to add one), and an AI picked on purpose in Settings is left alone."""
    code = describe_switch(
        js_function("useGemini"),
        """async function main(cases) {
          const out = [];
          for (const s of cases) {
            SETTINGS = s; stored = {}; refusedKeys = {}; saved = []; focused = null; notes = 0;
            PAGE = { '#v-provider': { value: 'claude', focus() { focused = '#v-provider'; } }, '#v-ai-note': {} };
            const said = await useGemini();
            out.push([PAGE['#v-provider'].value, notes, focused, saved, said]);
          }
          return out;
        }""")
    assert run_js(code, [{"describe_provider": "claude", **GEMINI_SAVED}, {"describe_provider": "claude"},
                         {"describe_provider": "none", **GEMINI_SAVED}]) == [
        ["gemini", 1, "#v-provider", [{"describe_provider": "gemini"}], "Describe video will use Gemini now."],
        ["gemini", 1, "#v-provider", [], ""],
        ["gemini", 1, "#v-provider", [], ""]]
    note = js_function("aiNote")
    assert "noteLink('Use Gemini', useGemini), s.gemini_api_key_set ? ' (its key is saved)' : ' (free key from Google)'," \
        in note


def test_set_up_gemini_doesnt_change_the_default_before_its_key_works():
    gemini = js_function("setUpGemini")
    assert gemini.count("pickChoice(") == 1 and "if (aiReady('gemini')) return goToSetting(" in gemini
    assert "return openKeySettings('gemini');" in gemini  # its key box, under its choice: nothing saved yet


@needs_node
def test_one_ais_settings_show_at_a_time():
    code = "\n".join([
        "let keyRowFor = null, picked = 'claude', loaded = 0;",
        "const rows = { '#s-claude-row': {}, '#s-gemini-row': {}, '#s-openai-v-row': {}, '#s-ollama-row': {} };",
        "const $ = sel => (sel === 'input[name=\"vprovider\"]:checked' ? { value: picked } : rows[sel]);",
        "function loadOllamaModels() { loaded++; }", js_function("describeRows"),
        "function main(cases) { return cases.map(([p, k]) => { picked = p; keyRowFor = k; loaded = 0; describeRows(); "
        "return [Object.keys(rows).filter(r => !rows[r].hidden), loaded]; }); }",
    ])
    assert run_js(code, [["claude", None], ["claude", "gemini"], ["ollama", None], ["ollama", "gemini"],
                         ["none", None], ["openai", "openai"]]) == [
        [["#s-claude-row"], 0], [["#s-gemini-row"], 0], [["#s-ollama-row"], 1], [["#s-gemini-row"], 0], [[], 0],
        [["#s-openai-v-row"], 0]]
    # Clicking the AI that's picked brings its settings back
    assert "radio.addEventListener('click', () => { if (keyRowFor && radio.checked) { keyRowFor = null; describeRows(); } });" \
        in read("app.js")


@needs_node
def test_a_groq_fix_sets_groq_up_when_it_isnt_picked():
    code = "\n".join([
        "let STATUS = null, SETTINGS = null;", js_const("transcribeEngine"),
        "const btn = (label, onclick, cls) => ({ label, cls, onclick });",
        "function setUpGroq() { return 'setUpGroq'; }", "function goToSetting(where) { return where; }",
        js_function("fixButton"),
        "function main(cases) { return cases.map(([engine, fix]) => { SETTINGS = { transcribe_engine: engine }; "
        "const b = fixButton(fix, 'btn small'); return [b.label, b.onclick()]; }); }",
    ])
    groq = {"card": "#s-transcribe", "focus": "#s-groq-key"}
    login = {"card": "#s-login", "focus": "#s-browser"}
    # The too-new error card's hint ("use a free Groq key (Settings > AI transcription)") goes to Groq's key box
    assert run_js(code, [["local", groq], ["groq", groq], ["local", login]]) == [
        ["Set up Groq", "setUpGroq"], ["Open Settings", groq], ["Open Settings", login]]


def test_a_card_lights_up_once():
    js = read("app.js")
    flash = js_function("flash")
    assert "el.classList.remove('flash');" in flash and "void el.offsetWidth;" in flash
    assert ("document.addEventListener('animationend', e => {\n"
            "    if (e.target instanceof Element && /^(card-)?flash$/.test(e.animationName)) e.target.classList.remove('flash');") in js
    css = read("style.css")
    assert "animation: card-flash " in css and "@keyframes card-flash" in css and "@keyframes flash" in css
    # A tab hidden while something in it lit up would light it up again when shown
    assert "if (p.hidden && p.id === 'tab-' + name) for (const el of $$('.flash', p)) el.classList.remove('flash');" \
        in js_function("showTab")
    assert "classList.add('flash')" not in js.replace(flash, "")  # always through flash()


def test_a_tall_card_keeps_its_top_in_view():
    go = js_function("goToSetting")
    assert "scrollPage(box, { smooth: false });" in go  # a jump, never animated
    assert ("if (target !== box && target.getBoundingClientRect().bottom > window.innerHeight) "
            "scrollPage(target, { block: 'nearest', smooth: false });") in go
    assert "center" not in go


# The Settings page's pieces that saveWhatWaited works with, as small stand-ins. A save it starts (a box's change,
# useFolder) works; fieldError just records what the line says (a line it leaves isn't marked "app stopped" any more).
WAITED = r"""
let SETTINGS = null, NOW = null, fails = false, fetched = 0, lines = [], calls = [];
const offlineKeys = new Set(), boxes = {}, bad = {};
const KEY_FIELDS = { gemini_api_key: ['#s-gemini-key'], openai_api_key: ['#s-openai-key', '#s-openai-key-v'] };
function makeBox(id, type, value) {
  const attrs = {};
  const el = { id, type, value, stopped: null, hasAttribute: a => a in attrs, setAttribute: (a, v) => { attrs[a] = v; },
               dispatchEvent: e => { calls.push([e.type, id]); lines = lines.filter(l => l.field !== el); } };
  return boxes['#' + id] = el;
}
const folderBox = makeBox('s-download-dir', 'text', '');
function $(sel, within) {
  if (within) return within[sel];
  if (sel === '#tab-settings .field-error[data-offline]') return lines[0] || null;
  return boxes[sel];
}
const $$ = sel => (sel === '#tab-settings .field-error[data-offline]' ? lines.slice() : []);
const keyFields = key => [{ '.key-result': { classList: { contains: c => c === 'bad' && !!bad[key] } } }];
function fieldError(el, message = '') { calls.push(['line', el.id, message]); lines = lines.filter(l => l.field !== el); }
async function fetchSettings() {
  fetched++;
  if (fails) throw Object.assign(new Error("The app isn't running."), { offline: true });
  SETTINGS = NOW;
  return SETTINGS;
}
function drawPill() { calls.push(['drawn']); }
function statusViews() {}
function useFolder() { calls.push(['useFolder', folderBox.value]); lines = lines.filter(l => l.field !== folderBox); }
function folderButton() {}
function saveKey(key, box) { calls.push(['saveKey', key, box.id]); }
function keyResult(key, kind, build) { calls.push(['keyResult', key, kind, build().join('')]); }
const icon = () => '', h = (tag, attrs, ...kids) => kids.join('');
"""


@needs_node
def test_not_saved_lines_go_once_the_app_is_back():
    """What couldn't be saved while the app was stopped is saved once it answers again, unless the box was changed
    since, or another window saved something else meanwhile: that is kept, and the line says so."""
    code = "\n".join([
        WAITED, js_const("CHANGED_ELSEWHERE"), js_const("keyEnd"), js_const("stoppedSave"),
        "let backRun = Promise.resolve();", js_function("backOnline"), js_function("saveWhatWaited"),
        """async function main(cases) {
          const out = [];
          for (const c of cases) {
            SETTINGS = null; NOW = c.now; fails = !!c.fails; calls = []; lines = []; fetched = 0;
            offlineKeys.clear();
            for (const [id, type, value, stopped] of c.lines || []) {
              const el = id === 's-download-dir' ? folderBox : id ? makeBox(id, type, value) : null;
              if (el) el.value = value;
              const line = { field: el, stopped, remove() { calls.push(['removed']); lines = lines.filter(l => l !== line); } };
              lines.push(line);
            }
            for (const [key, value, invalid, stopped, isBad] of c.keys || []) {
              for (const sel of KEY_FIELDS[key]) makeBox(sel.slice(1), 'password', '');
              const box = boxes[KEY_FIELDS[key][0]];
              box.value = value;
              box.stopped = stopped;
              if (invalid) box.setAttribute('aria-invalid', 'true');
              bad[key] = !!isBad;
              offlineKeys.add(key);
            }
            await backOnline();
            await backOnline(); // asked twice (the status check and a request both found the app back): once is done
            out.push({ calls, fetched, left: lines.length, keys: [...offlineKeys] });
          }
          // What a save that found the app stopped leaves: the setting, what was saved then (unknown before the
          // settings were read), and the value; nothing for any other failure
          SETTINGS = { gemini_model: '' };
          const stopped = Object.assign(new Error('x'), { offline: true });
          out.push([stoppedSave(stopped, 'gemini_model', 'gemini-2.5-pro'), stoppedSave(new Error('x'), 'gemini_model', 'y')]);
          SETTINGS = null;
          out.push(stoppedSave(stopped, 'gemini_model', 'gemini-2.5-pro'));
          return out;
        }""",
    ])
    model = {"field": "gemini_model", "base": "", "value": "gemini-2.5-pro"}
    folder = {"field": "download_dir", "base": "/home/me/Downloads", "value": "/home/me/Videos"}
    key = {"base": "…old1", "value": "AIza-made-up-key-0001"}
    gemini_now = {"gemini_api_key_set": True, "gemini_api_key_hint": "…old1"}
    cases = [
        {"now": {"gemini_model": ""}, "lines": [["s-gemini-model", "text", "gemini-2.5-pro", model]]},
        {"now": {"gemini_model": "gemini-2.0-flash"}, "lines": [["s-gemini-model", "text", "gemini-2.5-pro", model]]},
        {"now": {"gemini_model": ""}, "lines": [["s-gemini-model", "text", "gemini-2.5-p", model]]},
        {"now": {"gemini_model": "gemini-2.5-pro"}, "lines": [["s-gemini-model", "text", "gemini-2.5-pro", model]]},
        {"now": {"gemini_model": "gemini-2.0-flash"},  # what was saved wasn't known then: what was typed counts
         "lines": [["s-gemini-model", "text", "gemini-2.5-pro", {"field": "gemini_model", "value": "gemini-2.5-pro"}]]},
        {"now": {"download_dir": "/home/me/Downloads"}, "lines": [["s-download-dir", "text", "/home/me/Videos", folder]]},
        {"now": {"download_dir": "/home/me/Downloads"}, "lines": [["s-download-dir", "text", "/home/me/Vid", folder]]},
        {"now": {"download_dir": "/media/usb"}, "lines": [["s-download-dir", "text", "/home/me/Videos", folder]]},
        {"now": {"cookies_browser": "chrome"},  # a menu went back to what's saved; a line whose field is gone
         "lines": [["s-browser", "select-one", "chrome", {"field": "cookies_browser", "base": "chrome", "value": "firefox"}],
                   [None, None, None, None]]},
        {"now": gemini_now, "keys": [["gemini_api_key", "AIza-made-up-key-0001", True, key, True]]},
        {"now": {"gemini_api_key_set": True, "gemini_api_key_hint": "…new2"},
         "keys": [["gemini_api_key", "AIza-made-up-key-0001", True, key, True]]},
        {"now": {"gemini_api_key_set": False, "gemini_api_key_hint": ""},
         "keys": [["gemini_api_key", "AIza-made-up-key-0001", True, key, True]]},
        {"now": gemini_now, "keys": [["gemini_api_key", "AIza-made-up-key-00012", True, key, True]]},
        {"now": gemini_now,  # a Remove that found the app stopped: its line goes; no line, nothing to do
         "keys": [["gemini_api_key", "", False, None, True], ["openai_api_key", "", False, None, False]]},
        {"now": {"gemini_api_key_set": True, "gemini_api_key_hint": "…new2"},  # the saved key wasn't known then
         "keys": [["gemini_api_key", "AIza-made-up-key-0001", True, {"value": "AIza-made-up-key-0001"}, True]]},
        {"fails": True, "now": gemini_now,  # stopped again before the settings could be read: it all waits
         "lines": [["s-gemini-model", "text", "gemini-2.5-pro", model]],
         "keys": [["gemini_api_key", "AIza-made-up-key-0001", True, key, True]]},
    ]
    got = run_js(code, cases)
    changed = "it was changed in another window meanwhile. Press Enter to save this instead."
    done = lambda *calls: {"calls": [["drawn"], *calls], "fetched": 1, "left": 0, "keys": []}  # noqa: E731
    assert got[:-2] == [
        done(["change", "s-gemini-model"]),
        done(["line", "s-gemini-model", changed]),
        done(["line", "s-gemini-model", "press Enter to save it."]),
        done(["line", "s-gemini-model", ""]),
        done(["change", "s-gemini-model"]),
        done(["useFolder", "/home/me/Videos"]),
        done(["line", "s-download-dir", ""]),  # half typed since: its "Use this folder" button shows
        done(["line", "s-download-dir", changed]),
        done(["line", "s-browser", ""], ["removed"]),
        done(["saveKey", "gemini_api_key", "s-gemini-key"]),
        done(["keyResult", "gemini_api_key", "bad", "Not saved: another key was saved in another window meanwhile. "
                                                    "Press Enter to save this one instead."]),
        done(["keyResult", "gemini_api_key", "bad", "Not saved: the key was removed in another window meanwhile. "
                                                    "Press Enter to save this one instead."]),
        done(["keyResult", "gemini_api_key", "bad", "Not saved: press Enter to save it."]),
        done(["keyResult", "gemini_api_key", "", ""]),
        done(["saveKey", "gemini_api_key", "s-gemini-key"]),
        {"calls": [], "fetched": 2, "left": 1, "keys": ["gemini_api_key"]},
    ]
    assert got[-2:] == [[{"field": "gemini_model", "base": "", "value": "gemini-2.5-pro"}, None],
                        {"field": "gemini_model", "value": "gemini-2.5-pro"}]
    error = js_function("fieldError")
    assert "line.toggleAttribute('data-offline', !!stopped);" in error and "line.field = el;" in error
    assert "line.stopped = stopped || null;" in error
    assert "fieldError(el, err.message, stoppedSave(err, field, value));" in js_function("autoSave")
    assert "fieldError(radio, err.message, stoppedSave(err, field, radio.value));" in js_function("saveChoice")
    assert "fieldError(folderBox, err.message, stoppedSave(err, 'download_dir', value));" in js_function("useFolder")
    assert "if (back) { loadStatus(); backOnline(); }" in js_function("setOnline")
    assert "if (wasStopped) { backOnline(); drawProgress(); }" in js_function("loadStatus")
    assert js_function("checkKey").count("offlineKeys.add(key)") == 1
    save = js_function("saveKey")
    assert "offlineKeys.add(key)" in save
    assert "input.stopped = err.offline ? { base: SETTINGS ? keyEnd(key) : undefined, value } : null;" in save
    # Enter saves a box that shows "Not saved" even when it wasn't changed since (no change event then)
    assert ("if (el.type === 'text') el.addEventListener('keydown', e => { if (e.key === 'Enter' && "
            "el.hasAttribute('aria-invalid')) autoSave(el, body()); });") in read("app.js")
