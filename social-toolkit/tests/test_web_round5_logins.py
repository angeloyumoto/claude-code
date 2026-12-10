"""Round 5, E: Settings > Use my browser login, for a Chrome user on Windows.

Windows locks Chrome's, Edge's and Brave's logins away (since 2024), so the card shows the way that works: numbered
steps to save the login with the Chrome add-on "Get cookies.txt LOCALLY" and upload the file, once per site. Each
upload adds its site (round 5, D), several files can be picked at once, the line next to the button lists the saved
sites, and a short message says what was added or replaced. "What's set up" names the saved sites too.

The page's code runs in Node.js with a stand-in page (like the other tests/test_web_*.py); nothing here reaches the
network."""

from __future__ import annotations

import re

from test_web_round_analytics import ROOT, js_const, needs_node, read, run_js
from test_web_setup_round1 import CLAUDE, LOGIN, READY, card, setup_rows
from toolkit import errors

ADD_ON = "https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc"


def login_code() -> str:
    """The login card's part of app.js, from its fillCookies to the Remove button's handler."""
    js = read("app.js")
    return js[js.index("  // ---- browser login\n"):js.index("  // ---- results in a card\n")]


# A stand-in page with the elements the login card's code uses (each made when first asked for), the browser menu,
# and recorders for what the code calls.
PAGE = r"""
class El {
  constructor(id, tag = 'div') { this.id = id; this.tag = tag; this.hidden = false; this.text = ''; this.kids = [];
    this.attrs = {}; this.listeners = {}; this.dataset = {}; this.className = ''; this.value = ''; }
  set textContent(v) { this.text = String(v); this.kids = []; }
  get textContent() { return this.kids.length ? this.kids.map(k => (typeof k === 'string' ? k : k.textContent)).join('') : this.text; }
  replaceChildren(...kids) { this.kids = kids; this.text = ''; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  async fire(type, e = {}) { for (const fn of this.listeners[type] || []) await fn({ currentTarget: this, target: this, ...e }); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  focus() { document.activeElement = this; }
  click() { this.clicks = (this.clicks || 0) + 1; }
  // (the stand-in page has no tree: an element holds the ones whose id starts with its own, as #s-cookie-confirm-no)
  contains(other) { return !!other && (other === this || String(other.id).startsWith(this.id + '-')); }
  get classList() {
    const el = this, names = () => el.className.split(' ').filter(Boolean);
    return { contains: c => names().includes(c),
      toggle: (c, on) => { el.className = (on ? [...new Set([...names(), c])] : names().filter(x => x !== c)).join(' '); } };
  }
}
class Menu extends El {
  constructor() {
    super('#s-browser', 'select');
    this.options = ['', 'chrome', 'edge', 'firefox', 'safari', 'brave', 'opera', 'vivaldi', 'chromium'].map(value => ({
      value, text: value ? value[0].toUpperCase() + value.slice(1) : "Don't use a browser login", dataset: {},
      disabled: false, hidden: false }));
  }
  insertBefore(node, ref) {
    const list = this.options.filter(o => o !== node);
    list.splice(list.indexOf(ref), 0, node);
    this.options = list;
  }
}
const document = { activeElement: null };
// Hidden until asked for, as in index.html
const ELEMENTS = { '#s-browser': new Menu(), '#s-cookie-confirm': Object.assign(new El('#s-cookie-confirm'), { hidden: true }) };
const $ = (sel, root) => {
  if (root && root.options) return root.options.find(o => sel === `option[value="${o.value}"]`) || null;
  return ELEMENTS[sel] || (ELEMENTS[sel] = new El(sel, sel === '#s-cookie-file' ? 'input' : 'div'));
};
const fileSafe = text => [text];
let STATUS = null, SETTINGS = null;
const saveQueue = Promise.resolve();
const said = [];
const toast = (msg, ms = 2400) => said.push(['toast', msg, ms]);
const toastError = msg => said.push(['error', msg]);
function setOnline(on) { said.push(['online', on]); }
function settingsChanged() { fillCookies(SETTINGS); }
class FormData { append(key, value) { this[key] = value; } }
// The app: what each upload answers (an Error is thrown), one at a time
const sent = [];
let answers = [], busy = 0, mostAtOnce = 0;
const api = {
  async upload(path, form) {
    busy += 1; mostAtOnce = Math.max(mostAtOnce, busy);
    sent.push([path, form.file.name]);
    await new Promise(r => setTimeout(r, 5));
    busy -= 1;
    const answer = answers.shift();
    if (answer instanceof Error) throw answer;
    return answer;
  },
  async del(path) { sent.push(['DELETE', path]); return { cookies_file: false, cookies_sites: [], cookies_site_count: 0 }; },
  async post(path) { sent.push(['POST', path]); return { summary: 'checked' }; },
};
const refused = (message, extra = {}) => Object.assign(new Error(message), extra);
const view = sel => ({ hidden: $(sel).hidden, text: $(sel).textContent });
// What the card shows under its buttons (round 5 fix): each part's kind (ok: a tick, bad: in red) and its lines
function h(tag) { return new El(null, tag); }
function cardResult(el, kind, lines = []) { el.kind = kind; el.lines = lines.filter(Boolean); }
function replaceKids(el, kids) { el.parts = kids.map(k => [k.kind, ...k.lines]); }
const note = () => $('#s-cookie-note').parts || [];
async function busyButton(button, run) { await run(); }
"""


def page_code() -> str:
    return "\n".join([PAGE, js_const("nf"), js_const("isNum"), login_code()])


def saved(*sites, count=None, **more) -> dict:
    """The settings as the app sends them, with these saved sites."""
    return {"cookies_file": bool(sites), "cookies_sites": list(sites), "cookies_site_count": count or len(sites),
            "cookies_browser": "", **more}


# ----------------------------------------------------------------------------- the browser menu and the notes

@needs_node
def test_the_menu_and_the_notes_follow_the_system():
    code = page_code() + r"""
    function main(cases) {
      return cases.map(([platform, value]) => {
        STATUS = platform === null ? null : { platform };
        $('#s-browser').value = value;
        browserOptions();
        const menu = $('#s-browser').options;
        return {
          options: menu.map(o => [o.value, o.text, o.disabled]).filter(([v]) => v),
          steps: $('#s-windows-note').hidden, note: $('#s-cookies-txt-note').hidden,
          locked: view('#s-locked-note'), safari: $('#s-safari-note').hidden,
        };
      });
    }
    """
    win, locked_chrome, mac, linux, unknown = run_js(code, [["win32", "firefox"], ["win32", "chrome"],
                                                            ["darwin", "chrome"], ["linux", ""], [None, ""]])
    # Windows: Chrome, Edge and Brave can't be picked, and say where to look; Firefox comes first
    assert win["options"][:6] == [["firefox", "Firefox", False], ["chrome", "Chrome (use the steps below)", True],
                                  ["edge", "Edge (use the steps below)", True], ["safari", "Safari", True],
                                  ["brave", "Brave (use the steps below)", True], ["opera", "Opera", False]]
    assert (win["steps"], win["note"]) == (False, True)  # the Chrome steps, which include the cookies.txt way
    assert win["safari"] is True  # (Safari is only on a Mac: it can't be picked here, as before)
    assert win["locked"] == {"hidden": True, "text": ""}
    # A browser saved before it was locked away: in red, what works instead
    assert locked_chrome["locked"] == {"hidden": False, "text": "Chrome's login can't be read on Windows. Save it to a "
                                                               "file with the steps below, or pick Firefox above."}
    # A Mac or Linux reads Chrome's login: no steps, the short cookies.txt note instead
    assert ["chrome", "Chrome", False] in mac["options"] and (mac["steps"], mac["note"]) == (True, False)
    assert ["safari", "Safari (needs Mac permission)", False] in mac["options"]
    assert (linux["steps"], linux["note"], linux["locked"]["hidden"]) == (True, False, True)
    # An older app version doesn't say its system: the steps stay (as the Windows note did)
    assert (unknown["steps"], unknown["note"]) == (False, True)


# ----------------------------------------------------------------------------- the saved logins line

@needs_node
def test_the_line_next_to_the_button_lists_the_saved_sites():
    code = page_code() + r"""
    function main(cases) {
      return cases.map(s => { fillCookies(s); return [view('#s-cookie-state').text, view('#s-cookie-remove')]; });
    }
    """
    twelve = ["Instagram", "Facebook", "Reddit", "YouTube", "TikTok", "X", *[f"site{i}.example" for i in range(6)]]
    got = run_js(code, [saved(), saved("Instagram"), saved("Instagram", "Facebook"), saved(*twelve, count=15),
                        {"cookies_file": True}])  # the last: an older app version, which doesn't name the sites
    assert got[0] == ["No cookies.txt file saved.", {"hidden": True, "text": "Remove file"}]
    assert got[1] == ["Saved logins: Instagram (used instead of a browser).", {"hidden": False, "text": "Remove file"}]
    assert got[2] == ["Saved logins: Instagram, Facebook (used instead of a browser).",
                      {"hidden": False, "text": "Remove all"}]
    assert got[3][0] == ("Saved logins: Instagram, Facebook, Reddit, YouTube, TikTok, X, site0.example, site1.example, "
                         "site2.example, site3.example, site4.example, site5.example and 3 more (used instead of a "
                         "browser).")
    assert got[4] == ["A cookies.txt file is saved (it is used instead of the browser setting).",
                      {"hidden": False, "text": "Remove file"}]


@needs_node
def test_what_an_upload_did_in_a_few_words():
    code = page_code() + r"""
    function main(cases) { return cases.map(([added, replaced]) => cookieNote(added, replaced)); }
    """
    assert run_js(code, [[["Instagram"], []], [[], ["Instagram"]], [["Facebook"], ["Instagram"]],
                         [["Instagram", "Facebook"], []], [["Instagram", "Facebook", "Reddit"], []],
                         [[], ["Instagram", "Facebook", "Reddit"]], [[], ["X"]], [[], []]]) == [
        "Added Instagram.", "Replaced Instagram's login.", "Added Facebook. Replaced Instagram's login.",
        "Added Instagram and Facebook.", "Added Instagram, Facebook and Reddit.",
        "Replaced the logins for Instagram, Facebook and Reddit.", "Replaced X's login.", ""]


@needs_node
def test_a_file_of_every_site_still_gets_a_short_message():
    # The add-on can also export every site in the browser: hundreds of names. The message names six (the app's own
    # sites come first from the server) and counts the others.
    code = page_code() + r"""
    function main(cases) { return cases.map(([added, replaced]) => cookieNote(added, replaced)); }
    """
    known = ["Instagram", "Facebook", "Reddit", "YouTube", "TikTok", "X"]
    others = [f"site{i}.com" for i in range(1, 1235)]
    assert run_js(code, [[known, []], [known + others[:1], []], [known + others, []],
                         [others[:7], known[:2]], [[], others[:8]]]) == [
        "Added Instagram, Facebook, Reddit, YouTube, TikTok and X.",
        "Added Instagram, Facebook, Reddit, YouTube, TikTok, X and 1 more.",
        "Added Instagram, Facebook, Reddit, YouTube, TikTok, X and 1,234 more.",
        "Added site1.com, site2.com, site3.com, site4.com, site5.com, site6.com and 1 more. "
        "Replaced the logins for Instagram and Facebook.",
        "Replaced the logins for site1.com, site2.com, site3.com, site4.com, site5.com, site6.com and 2 more."]


# ----------------------------------------------------------------------------- uploading files

UPLOAD = r"""
const files = names => names.map(name => ({ name }));
const answer = (added, replaced, sites) => ({ cookies_file: true, cookies_sites: sites, cookies_site_count: sites.length,
  cookies_browser: '', added, replaced, login: { summary: 'Your cookies.txt file: looks logged in to ' + sites.join(', ') + '.' } });
async function pick(names, replies) {
  answers = replies; said.length = 0; sent.length = 0; mostAtOnce = 0;
  const input = $('#s-cookie-file');
  input.files = files(names); input.value = 'C:\\fakepath\\' + names[0];
  await input.fire('change');
  return { said: [...said], sent: [...sent], mostAtOnce, inputValue: input.value, state: view('#s-cookie-state').text,
           summary: view('#s-cookie-summary'), settings: SETTINGS, note: note() };
}
"""


@needs_node
def test_upload_one_file():
    code = page_code() + UPLOAD + r"""
    async function main() {
      SETTINGS = { cookies_file: false, cookies_sites: [], cookies_site_count: 0 };
      const first = await pick(['www.instagram.com_cookies.txt'], [answer(['Instagram'], [], ['Instagram'])]);
      const again = await pick(['instagram.txt'], [answer([], ['Instagram'], ['Instagram'])]);
      const older = await pick(['cookies.txt'], [{ cookies_file: true }]);  // an older app version
      const bad = await pick(['notes.txt'], [refused("This doesn't look like a cookies.txt file (Netscape format).", { status: 400 })]);
      return { first, again, older, bad };
    }
    """
    got = run_js(code, None)
    first = got["first"]
    assert first["sent"] == [["/api/cookies", "www.instagram.com_cookies.txt"]] and first["inputValue"] == ""
    # (round 5 fix: in the card, under the buttons, with a full stop; no toast)
    assert (first["note"], first["said"]) == ([["ok", "Added Instagram."]], [])
    assert first["state"] == "Saved logins: Instagram (used instead of a browser)."
    # What the file is logged in to shows under the menu, as before
    assert first["summary"] == {"hidden": False, "text": "Your cookies.txt file: looks logged in to Instagram."}
    # The settings keep only the settings: not what this upload did
    assert set(first["settings"]) == {"cookies_file", "cookies_sites", "cookies_site_count", "cookies_browser"}
    assert got["again"]["note"] == [["ok", "Replaced Instagram's login."]]
    assert got["older"]["note"] == [["ok", "cookies.txt saved."]]
    # A file that isn't a cookies.txt file: the app's words, in red, as before
    assert (got["bad"]["note"], got["bad"]["said"]) == (
        [["bad", "This doesn't look like a cookies.txt file (Netscape format)."]], [])
    assert got["bad"]["state"] == "A cookies.txt file is saved (it is used instead of the browser setting)."


@needs_node
def test_several_files_go_one_after_the_other():
    code = page_code() + UPLOAD + r"""
    async function main() {
      SETTINGS = { cookies_file: false, cookies_sites: [], cookies_site_count: 0 };
      const two = await pick(['instagram.txt', 'facebook.txt'],
        [answer(['Instagram'], [], ['Instagram']), answer(['Facebook'], [], ['Instagram', 'Facebook'])]);
      const mixed = await pick(['instagram.txt', 'reddit.txt'],
        [answer([], ['Instagram'], ['Instagram', 'Facebook']), answer(['Reddit'], [], ['Instagram', 'Facebook', 'Reddit'])]);
      // The same site twice: added by the first, then replaced by the second, is still just added
      const twice = await pick(['tiktok-1.txt', 'tiktok-2.txt'],
        [answer(['TikTok'], [], ['TikTok']), answer([], ['TikTok'], ['TikTok'])]);
      const oneBad = await pick(['instagram.txt', 'notes.txt'],
        [answer([], ['Instagram'], ['Instagram']), refused("This doesn't look like a cookies.txt file (Netscape format).", { status: 400 })]);
      const stopped = await pick(['a.txt', 'b.txt', 'c.txt'],
        [refused('The app has stopped. Double-click Start-Windows to start it again, then reload this page.', { offline: true })]);
      return { two, mixed, twice, oneBad, stopped };
    }
    """
    got = run_js(code, None)
    two = got["two"]
    assert two["sent"] == [["/api/cookies", "instagram.txt"], ["/api/cookies", "facebook.txt"]]
    assert two["mostAtOnce"] == 1  # one after the other: each adds to what the one before saved
    assert (two["note"], two["said"]) == ([["ok", "Added Instagram and Facebook."]], [])
    assert two["state"] == "Saved logins: Instagram, Facebook (used instead of a browser)."
    assert two["summary"]["text"] == "Your cookies.txt file: looks logged in to Instagram, Facebook."  # the last one
    assert got["mixed"]["note"] == [["ok", "Added Reddit. Replaced Instagram's login."]]
    assert got["twice"]["note"] == [["ok", "Added TikTok."]]
    # What worked, then what didn't and why, in red (round 5 fix: in the card, two parts)
    assert got["oneBad"]["note"] == [["ok", "Replaced Instagram's login."],
                                     ["bad", "notes.txt wasn't saved. This doesn't look like a cookies.txt file "
                                             "(Netscape format)."]]
    assert got["oneBad"]["state"] == "Saved logins: Instagram (used instead of a browser)."
    # The app stopped: the other files aren't tried (round 5 fix: and the card says so; the header says it stopped)
    assert got["stopped"]["sent"] == [["/api/cookies", "a.txt"]]
    assert got["stopped"]["note"] == [["bad", "a.txt wasn't saved. The app has stopped. Double-click Start-Windows to "
                                              "start it again, then reload this page.",
                                       "b.txt and c.txt weren't tried either."]]
    assert got["stopped"]["said"] == [["online", False]]


@needs_node
def test_remove_all():
    code = page_code() + r"""
    async function main() {
      const out = [];
      for (const s of [{ cookies_file: true, cookies_sites: ['Instagram', 'Facebook'], cookies_site_count: 2 },
                       { cookies_file: true, cookies_sites: ['Instagram'], cookies_site_count: 1 }]) {
        SETTINGS = s; said.length = 0; sent.length = 0; fillCookies(s);
        const label = $('#s-cookie-remove').textContent;
        await $('#s-cookie-remove').fire('click');  // round 5 fix: it asks first, in the card
        const asked = { question: { hidden: $('#s-cookie-confirm').hidden, text: $('#s-cookie-confirm-text').textContent },
                        remove: $('#s-cookie-remove').hidden, sent: [...sent],
                        focus: document.activeElement && document.activeElement.id };
        await $('#s-cookie-confirm-yes').fire('click');
        out.push({ label, asked, said: [...said], note: note(), state: view('#s-cookie-state').text,
                   remove: $('#s-cookie-remove').hidden, question: $('#s-cookie-confirm').hidden, sent: [...sent],
                   focus: document.activeElement && document.activeElement.id });
      }
      return out;
    }
    """
    several, one = run_js(code, None)
    assert several["asked"] == {
        "question": {"hidden": False, "text": "Remove your saved logins for Instagram and Facebook? To use them again, "
                                              "you'd export and upload their files again."},
        "remove": True, "sent": [], "focus": "#s-cookie-confirm-no"}  # nothing gone yet; the safe choice first
    assert several | {"asked": None} == {
        "label": "Remove all", "asked": None, "said": [], "note": [["ok", "All saved logins removed."]],
        "state": "No cookies.txt file saved.", "remove": True, "question": True, "sent": [["DELETE", "/api/cookies"]],
        "focus": "#s-cookie-upload"}
    assert one["label"] == "Remove file" and one["note"] == [["ok", "cookies.txt removed."]]
    assert one["asked"]["question"]["text"] == ("Remove your saved login for Instagram? To use it again, you'd export "
                                                "and upload its file again.")


# ----------------------------------------------------------------------------- "What's set up"

@needs_node
def test_whats_set_up_names_the_saved_logins():
    windows = {**READY, "platform": "win32", "start_file": "Start-Windows"}
    many = ["Instagram", "Facebook", "Reddit", "YouTube", "TikTok", "X", *[f"site{i}.example" for i in range(6)]]
    got = setup_rows([[windows, {**CLAUDE, **saved("Instagram", "Facebook")}],
                      [windows, {**CLAUDE, **saved(*many, count=14), "cookies_browser": "chrome"}],
                      [READY, {**CLAUDE, **saved("patreon.com")}]])
    check = [["Check login", "btn small", {"card": "#s-login", "focus": "#s-cookie-check"}]]
    assert got[0][LOGIN] == {"kind": "ok", "name": LOGIN, "fixes": [], "nowrap": [], "buttons": check,
                             "state": "Using your saved logins: Instagram, Facebook."}
    # The saved logins win over a browser that can't be read (the app uses the file then)
    assert got[1][LOGIN]["state"] == ("Using your saved logins: Instagram, Facebook, Reddit, YouTube, TikTok, X, "
                                      "site0.example, site1.example, site2.example, site3.example, site4.example, "
                                      "site5.example and 2 more.")
    assert got[2][LOGIN]["state"] == "Using your saved logins: patreon.com."


# ----------------------------------------------------------------------------- the card itself

def steps_part() -> str:
    login = card("s-login")
    start = login.index('<div class="chrome-steps" id="s-windows-note"')
    return login[start:login.index("</div>", start) + 6]


def test_the_chrome_steps():
    steps = steps_part()
    assert steps.startswith('<div class="chrome-steps" id="s-windows-note" role="group" '
                            'aria-labelledby="s-chrome-title" tabindex="-1">')
    assert '<h3 id="s-chrome-title">Use your Chrome login (also Edge or Brave)</h3>' in steps
    assert '<p class="bad-note" id="s-locked-note" hidden></p>' in steps
    items = re.findall(r"<li>(.*?)</li>", steps)
    assert items == [
        f'Add <a class="ext" href="{ADD_ON}" target="_blank" rel="noopener noreferrer">Get cookies.txt LOCALLY</a> to '
        "Chrome. Its name must end in LOCALLY.",
        "In Chrome, open the site you need (Instagram, Facebook, Reddit…) while you're logged in.",
        "Click the puzzle-piece icon at the top right of Chrome, then Get cookies.txt LOCALLY, then Export.",
        "Press Upload cookies.txt below and pick the file from your Downloads folder.",
    ]
    assert re.search(r'<ol class="steps">\s*<li>', steps)
    words = " ".join(re.sub(r"<[^>]+>", "", steps).split())
    for sentence in ("On Windows, Chrome, Edge and Brave lock away their logins so no other app can read them, even "
                     "when they're closed (a security feature added in 2024). Save your login to a file instead:",
                     "Do this once for each site: each file adds its site. The file works like a password, so keep it "
                     "to yourself.",
                     "Or use Firefox: install Firefox, log in to the sites you need there once, then pick Firefox "
                     "above."):
        assert sentence in words, sentence
    assert ('<a class="ext" href="https://www.mozilla.org/firefox/" target="_blank" rel="noopener noreferrer">'
            'install Firefox</a>') in steps


def test_several_files_and_the_mac_and_linux_note():
    login = card("s-login")
    assert '<input type="file" id="s-cookie-file" accept=".txt,text/plain" multiple hidden>' in login
    assert ('<button type="button" class="btn ghost small" id="s-cookie-remove" aria-describedby="s-cookie-state" '
            'hidden>Remove file</button>') in login
    note = re.search(r'<p class="small" id="s-cookies-txt-note" hidden>(.*?)</p>', login).group(1)
    assert note.endswith("export only the sites you need). Each file adds its site.")
    # Safari's note is as it was
    assert ('Safari needs a one-time Mac permission: open System Settings &gt; Privacy &amp; Security &gt; Full Disk '
            "Access") in login


def test_only_the_safe_add_on_is_named_or_linked():
    """The older add-on called just "Get cookies.txt" stole cookies: never named or linked, anywhere."""
    for name in ("web/index.html", "web/app.js", "README.md", "toolkit/errors.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert re.findall(r"Get cookies\.txt(?!\s+LOCALLY)", text) == [], name
        assert set(re.findall(r"chromewebstore\.google\.com/detail/[^\s\"')]+", text)) <= {
            ADD_ON.removeprefix("https://")}, name
    assert ADD_ON in read("index.html") and ADD_ON in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_steps_box_looks_like_the_other_boxes_and_long_lists_wrap():
    css = read("style.css")
    box = re.search(r"\n\.chrome-steps \{([^}]*)\}", css).group(1)
    for part in ("display: grid", "border: 1px solid var(--border)", "border-radius: 10px", "min-width: 0"):
        assert part in box, part
    assert ".chrome-steps:focus { outline: none; }" in css  # focused by "Open Settings" and "Show the steps"
    assert ".chrome-steps:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }" in css
    state = re.search(r"\n#s-cookie-state \{([^}]*)\}", css).group(1)
    assert "min-width: 0" in state and "overflow-wrap: anywhere" in state


def test_the_windows_hint_points_to_the_chrome_steps():
    hint = errors.WINDOWS_BROWSER_HINT
    # (round 5 fix: the card's name once, for both ways; see test_round5_fixes.py)
    assert hint.endswith("Settings > Use my browser login shows how to save your Chrome login to a file and upload it, "
                         "or how to use Firefox instead.")
    assert "Check login" not in hint
    js = read("app.js")
    assert ("if (/save your Chrome login to a file/.test(t)) return { card: '#s-login', focus: ['#s-windows-note', "
            "'#s-browser'] };") in js
    # The steps are only shown on Windows: elsewhere the first of the two (the steps) is hidden, so the menu gets the
    # keyboard (goToSetting skips a hidden one)
    assert "[focus].flat().map(sel => sel && $(sel)).find(el => el && !el.closest('[hidden]'))" in js
