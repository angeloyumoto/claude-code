"""Round 5, after the review: Settings > Use my browser login, on the page.

- What an upload or Remove did shows in the card, under the buttons: what worked with a tick, what didn't in red
  (a toast looked the same either way). If the app stops midway, it says which files weren't tried.
- A file without a login (exported while logged out) is named: the saved login it would have replaced is kept, or
  the site is saved but not logged in. The saved logins line and "What's set up" say so too.
- Remove all asks first, in the card.
- The red "can't be read on Windows" note goes once logins are saved from files; a browser picked while they are
  saved isn't used, and the card and "What's set up" say so.
- A saved file with nothing the app can use (an older version saved any file) says so.

The page's code runs in Node.js with a stand-in page (see test_web_round5_logins.py); nothing here reaches the
network."""

from __future__ import annotations

import re

from test_web_round5_logins import UPLOAD, page_code, saved
from test_web_round_analytics import needs_node, read, run_js
from test_web_setup_round1 import CLAUDE, LOGIN, READY, card, setup_rows

WINDOWS = {**READY, "platform": "win32", "start_file": "Start-Windows"}


def answer(added=(), replaced=(), kept=(), sites=(), logged_out=(), skipped=0, no_login=None) -> dict:
    """What the app answers an upload: the settings, and what the file did."""
    return {**saved(*sites), "cookies_logged_out": list(logged_out), "cookies_unreadable": False,
            "added": list(added), "replaced": list(replaced), "kept": list(kept),
            "no_login": list(logged_out if no_login is None else no_login), "skipped": skipped,
            "login": {"summary": "checked"}}


def uploads(*cases) -> list:
    """Each case: [saved settings before, file names, answers]. What the card shows after each."""
    code = page_code() + UPLOAD + r"""
    async function main(cases) {
      STATUS = { platform: 'win32' };
      const out = [];
      for (const [before, names, replies] of cases) {
        SETTINGS = before; fillCookies(before);
        // {"__error": message, ...}: the app refuses that file with these words (or has stopped: offline)
        const got = await pick(names, replies.map(r => (r.__error
          ? refused(r.__error, { status: r.status, offline: r.offline }) : r)));
        out.push({ note: got.note, said: got.said, sent: got.sent.length, state: got.state });
      }
      return out;
    }
    """
    return run_js(code, [list(case) for case in cases])


# ----------------------------------------------------------------------------- what an upload did, in the card

@needs_node
def test_a_partly_failed_upload_shows_what_failed_in_red():
    nothing = saved()
    ok, partly, stopped, skipped = uploads(
        [nothing, ["instagram.txt"], [answer(added=["Instagram"], sites=["Instagram"])]],
        [nothing, ["instagram.txt", "notes.txt"], [answer(added=["Instagram"], sites=["Instagram"]),
                                                   {"__error": "This doesn't look like a cookies.txt file (Netscape "
                                                               "format).", "status": 400}]],
        [nothing, ["instagram.txt", "www.facebook.com_cookies.txt", "reddit.txt"],
         [answer(added=["Instagram"], sites=["Instagram"]), {"__error": "The app has stopped.", "offline": True}]],
        [nothing, ["instagram.txt"], [answer(added=["Instagram"], sites=["Instagram"], skipped=3)]])
    assert ok["note"] == [["ok", "Added Instagram."]] and ok["said"] == []
    assert partly["note"] == [["ok", "Added Instagram."],
                              ["bad", "notes.txt wasn't saved. This doesn't look like a cookies.txt file (Netscape "
                                      "format)."]]
    assert partly["said"] == []  # no toast: it's in the card
    # The app stopped: the files after it weren't tried, and the header says the app stopped
    assert stopped["sent"] == 2
    assert stopped["note"] == [["ok", "Added Instagram."],
                               ["bad", "www.facebook.com_cookies.txt wasn't saved. The app has stopped.",
                                "reddit.txt wasn't tried either."]]
    assert stopped["said"] == [["online", False]]
    # Lines the app left out: said, without them
    assert skipped["note"] == [["ok", "Added Instagram."],
                               ["bad", "Some lines of instagram.txt couldn't be read, so they were left out."]]


@needs_node
def test_a_file_without_a_login_is_named():
    ig = saved("Instagram")
    kept, two_kept, reddit, both, fixed, mixed = uploads(
        # The saved login stays: nothing changed, so no tick
        [ig, ["instagram.txt"], [answer(kept=["Instagram"], sites=["Instagram"])]],
        [saved("Instagram", "Reddit"), ["instagram.txt", "reddit.txt"],
         [answer(kept=["Instagram"], sites=["Instagram", "Reddit"]),
          answer(kept=["Reddit"], sites=["Instagram", "Reddit"])]],
        # Saved, but not logged in
        [ig, ["reddit.txt"], [answer(added=["Reddit"], sites=["Instagram", "Reddit"], logged_out=["Reddit"])]],
        [ig, ["tiktok.txt", "reddit.txt"],
         [answer(added=["TikTok"], sites=["Instagram", "TikTok"], logged_out=["TikTok"]),
          answer(added=["Reddit"], sites=["Instagram", "TikTok", "Reddit"], logged_out=["TikTok", "Reddit"])]],
        # Logged out first, then logged in: all good in the end
        [ig, ["reddit-1.txt", "reddit-2.txt"],
         [answer(added=["Reddit"], sites=["Instagram", "Reddit"], logged_out=["Reddit"]),
          answer(replaced=["Reddit"], sites=["Instagram", "Reddit"])]],
        # One file logged in, one not
        [ig, ["instagram.txt", "facebook.txt"],
         [answer(kept=["Instagram"], sites=["Instagram"]),
          answer(added=["Facebook"], sites=["Instagram", "Facebook"])]])
    assert kept["note"] == [["bad", "Instagram: kept your saved login. The file you picked isn't logged in to "
                                    "Instagram."]]
    assert two_kept["note"] == [["bad", "Instagram and Reddit: kept your saved logins. The files you picked aren't "
                                        "logged in to them."]]
    assert reddit["note"] == [["ok", "Added Reddit."],
                              ["bad", "Reddit: not logged in. Log in to Reddit in your browser, then export its file "
                                      "again and upload it."]]
    assert reddit["state"] == "Saved logins: Instagram, Reddit (used instead of a browser). Not logged in: Reddit."
    assert both["note"][1] == ["bad", "TikTok and Reddit: not logged in. Log in to them in your browser, then export "
                                      "their files again and upload them."]
    assert fixed["note"] == [["ok", "Added Reddit."]]
    assert fixed["state"] == "Saved logins: Instagram, Reddit (used instead of a browser)."
    assert mixed["note"] == [["ok", "Added Facebook."],
                             ["bad", "Instagram: kept your saved login. The files you picked aren't logged in to "
                                     "Instagram."]]


@needs_node
def test_a_saved_file_with_nothing_the_app_can_use():
    code = page_code() + r"""
    function main() {
      const s = { cookies_file: true, cookies_sites: [], cookies_site_count: 0, cookies_unreadable: true };
      SETTINGS = s; fillCookies(s);
      return [view('#s-cookie-state').text, view('#s-cookie-remove')];
    }
    """
    assert run_js(code, None) == ["Your saved cookies.txt file has no logins the app can read. Upload a new one, or "
                                  "remove it.", {"hidden": False, "text": "Remove file"}]


# ----------------------------------------------------------------------------- Remove all asks first

REMOVE = r"""
async function main(how) {
  const s = { cookies_file: true, cookies_sites: ['Instagram', 'Facebook', 'Reddit'], cookies_site_count: 3 };
  SETTINGS = s; fillCookies(s); sent.length = 0;
  $('#s-cookie-note').parts = [['ok', 'Added Reddit.']];  // what the last upload did
  await $('#s-cookie-remove').fire('click');
  const asked = { text: $('#s-cookie-confirm-text').textContent, box: $('#s-cookie-confirm').hidden,
                  remove: $('#s-cookie-remove').hidden, focus: document.activeElement.id, note: note() };
  if (how === 'cancel') await $('#s-cookie-confirm-no').fire('click');
  if (how === 'escape') await $('#s-cookie-confirm').fire('keydown', { key: 'Escape' });
  if (how === 'other key') await $('#s-cookie-confirm').fire('keydown', { key: 'Enter' });
  if (how === 'upload') {
    await pick(['tiktok.txt'], [{ ...s, cookies_sites: ['Instagram', 'Facebook', 'Reddit', 'TikTok'],
                                  cookies_site_count: 4, added: ['TikTok'], replaced: [] }]);
  }
  if (how === 'busy') {
    api.del = async () => {
      sent.push(['DELETE']);
      throw new Error("Couldn't remove your saved logins: another program is using the file. Wait a moment and try "
        + 'again.');
    };
    await $('#s-cookie-confirm-yes').fire('click');
  }
  return { asked, after: { box: $('#s-cookie-confirm').hidden, remove: $('#s-cookie-remove').hidden,
           focus: document.activeElement.id, sent: [...sent], note: note(), state: view('#s-cookie-state').text } };
}
"""


@needs_node
def test_remove_all_asks_first():
    code = page_code() + UPLOAD + REMOVE
    cancel = run_js(code, "cancel")
    assert cancel["asked"] == {
        "text": "Remove your saved logins for Instagram, Facebook and Reddit? To use them again, you'd export and "
                "upload their files again.",
        "box": False, "remove": True, "focus": "#s-cookie-confirm-no", "note": []}  # the last upload's note goes
    # Cancel: nothing removed, the Remove button is back with the keyboard on it
    assert cancel["after"] == {"box": True, "remove": False, "focus": "#s-cookie-remove", "sent": [], "note": [],
                               "state": "Saved logins: Instagram, Facebook, Reddit (used instead of a browser)."}
    assert run_js(code, "escape")["after"] == cancel["after"]
    assert run_js(code, "other key")["after"]["box"] is False  # only Escape closes it
    # An upload meanwhile: the question goes (it named the sites saved before)
    upload = run_js(code, "upload")["after"]
    assert (upload["box"], upload["remove"], upload["sent"]) == (True, False, [["/api/cookies", "tiktok.txt"]])
    # Windows still won't let go of the file: said in the card, and the question stays to try again
    busy = run_js(code, "busy")["after"]
    assert busy["note"] == [["bad", "Couldn't remove your saved logins: another program is using the file. Wait a "
                                    "moment and try again."]]
    assert (busy["box"], busy["remove"], busy["sent"]) == (False, True, [["DELETE"]])


@needs_node
def test_more_sites_than_the_line_names():
    code = page_code() + r"""
    async function main() {
      const s = { cookies_file: true, cookies_site_count: 15,
                  cookies_sites: ['YouTube', 'Instagram', 'TikTok', 'Facebook', 'X', 'Reddit', 'a.com', 'b.com',
                                  'c.com', 'd.com', 'e.com', 'f.com'] };
      SETTINGS = s; fillCookies(s);
      await $('#s-cookie-remove').fire('click');
      const many = $('#s-cookie-confirm-text').textContent;
      $('#s-cookie-confirm').hidden = true;
      SETTINGS = { cookies_file: true };  // an older app version: no names
      await $('#s-cookie-remove').fire('click');
      return [many, $('#s-cookie-confirm-text').textContent];
    }
    """
    assert run_js(code, None) == [
        "Remove your saved logins for YouTube, Instagram, TikTok, Facebook, X, Reddit, a.com, b.com, c.com, d.com, "
        "e.com, f.com and 3 more? To use them again, you'd export and upload their files again.",
        "Remove the saved cookies.txt file?"]


def test_the_question_is_in_the_card_and_the_answers_under_the_buttons():
    login = card("s-login")
    row = login.index('id="s-cookie-remove"')
    confirm, answer = login.index('id="s-cookie-confirm"'), login.index('id="s-cookie-note"')
    assert row < confirm < answer
    assert ('<div class="confirm" id="s-cookie-confirm" role="group" aria-labelledby="s-cookie-confirm-text" hidden>'
            in login)
    assert '<p id="s-cookie-confirm-text"></p>' in login
    assert '<button type="button" class="btn small danger-text" id="s-cookie-confirm-yes">Remove</button>' in login
    assert '<button type="button" class="btn small" id="s-cookie-confirm-no">Cancel</button>' in login
    assert '<div class="cookie-note" id="s-cookie-note" aria-live="polite"></div>' in login
    css = read("style.css")
    assert re.search(r"\n\.cookie-note \{[^}]*display: grid", css) and ".cookie-note:empty { display: none; }" in css
    # Settings opening again forgets what the buttons did, as the NexLev card does
    js = read("app.js")
    start = js.index("  async function loadSettings(")
    load = js[start:js.index("\n  }\n", start)]
    assert "cookieResult();" in load
    # No toasts left for the logins
    part = js[js.index("  // ---- browser login\n"):js.index("  // ---- results in a card\n")]
    assert "toast(" not in part and "toastError(" not in part


# ----------------------------------------------------------------------------- the notes under the menu

NOTES = r"""
function main(cases) {
  return cases.map(([platform, browser, s]) => {
    STATUS = { platform }; SETTINGS = s;
    $('#s-browser').value = browser;
    browserOptions(); fillCookies(s);
    return { locked: view('#s-locked-note'), unused: view('#s-browser-unused') };
  });
}
"""


@needs_node
def test_the_notes_under_the_menu_follow_the_saved_logins():
    nothing, ig, two = saved(), saved("Instagram"), saved("Instagram", "Facebook")
    unreadable = {**saved(), "cookies_file": True, "cookies_unreadable": True}
    got = run_js(page_code() + NOTES, [["win32", "chrome", nothing], ["win32", "chrome", ig],
                                       ["win32", "firefox", ig], ["win32", "firefox", two], ["win32", "", ig],
                                       ["win32", "firefox", nothing], ["linux", "chrome", ig],
                                       ["win32", "firefox", unreadable]])
    hidden = {"hidden": True, "text": ""}
    # Chrome saved by an older version: in red until its login is saved from a file (the steps)
    assert got[0]["locked"]["hidden"] is False and got[0]["unused"] == hidden
    assert got[1] == {"locked": hidden, "unused": hidden}
    # Firefox picked while files are saved: it isn't used, and how to use it
    assert got[2]["unused"] == {"hidden": False, "text": "Your saved logins (below) are used for every site, so "
                                                         "Firefox isn't used. To use Firefox instead, press Remove file "
                                                         "below."}
    assert got[3]["unused"]["text"].endswith("press Remove all below.")
    assert got[4]["unused"] == hidden and got[5]["unused"] == hidden
    assert got[6]["unused"]["text"].startswith("Your saved logins (below) are used for every site, so Chrome isn't "
                                               "used.")
    # A saved file with nothing the app can use is still the one that's read (it has no logins to speak of)
    assert got[7]["unused"] == {"hidden": False, "text": "Firefox isn't used while your cookies.txt file (below) is "
                                                         "saved. To use Firefox, press Remove file below."}


@needs_node
def test_an_upload_takes_the_red_note_away():
    code = page_code() + UPLOAD + r"""
    async function main() {
      STATUS = { platform: 'win32' };
      const s = { cookies_file: false, cookies_sites: [], cookies_site_count: 0, cookies_browser: 'chrome' };
      SETTINGS = s; $('#s-browser').value = 'chrome'; browserOptions(); fillCookies(s);
      const before = view('#s-locked-note').hidden;
      await pick(['instagram.txt'], [{ ...s, cookies_file: true, cookies_sites: ['Instagram'], cookies_site_count: 1,
                                      added: ['Instagram'], replaced: [] }]);
      const after = view('#s-locked-note').hidden;
      await $('#s-cookie-remove').fire('click');
      await $('#s-cookie-confirm-yes').fire('click');
      return [before, after, view('#s-locked-note').hidden];
    }
    """
    assert run_js(code, None) == [False, True, False]  # and back once the files are gone


def test_the_note_for_a_browser_that_isnt_used():
    login = card("s-login")
    assert '<p class="small warn-note" id="s-browser-unused" hidden></p>' in login
    at = [login.index(f'id="{name}"') for name in ("s-cookie-check", "s-browser-unused", "s-cookie-result")]
    assert at == sorted(at)


# ----------------------------------------------------------------------------- "What's set up"

@needs_node
def test_whats_set_up_says_which_sites_arent_logged_in_and_that_a_browser_isnt_used():
    unreadable = {"cookies_file": True, "cookies_sites": [], "cookies_site_count": 0, "cookies_unreadable": True}
    got = setup_rows([[WINDOWS, {**CLAUDE, **saved("Instagram", "Reddit"), "cookies_logged_out": ["Reddit"]}],
                      [WINDOWS, {**CLAUDE, **saved("Instagram", "TikTok", "Reddit"),
                                 "cookies_logged_out": ["TikTok", "Reddit"]}],
                      [WINDOWS, {**CLAUDE, **saved("Instagram"), "cookies_browser": "firefox"}],
                      [WINDOWS, {**CLAUDE, **saved("Instagram"), "cookies_browser": "chrome"}],
                      [WINDOWS, {**CLAUDE, **unreadable}],
                      [WINDOWS, {**CLAUDE, **unreadable, "cookies_browser": "firefox"}],
                      [WINDOWS, {**CLAUDE, **saved(), "cookies_file": True, "cookies_browser": "firefox"}]])
    upload = [["Upload a new file", "btn small", {"card": "#s-login", "focus": "#s-cookie-upload"}]]
    assert got[0][LOGIN] == {
        "kind": "warn", "name": LOGIN, "state": "Using your saved logins: Instagram, Reddit.", "nowrap": [],
        "fixes": ["Reddit: not logged in. Log in to Reddit in your browser, then export its file again and upload it."],
        "buttons": upload}
    assert got[1][LOGIN]["fixes"] == ["TikTok and Reddit: not logged in. Log in to them in your browser, then export "
                                      "their files again and upload them."]
    assert (got[2][LOGIN]["kind"], got[2][LOGIN]["state"]) == (
        "ok", "Using your saved logins: Instagram. Firefox isn't used while they're saved.")
    # Chrome (saved by an older version) can't be used on Windows anyway: nothing to say about it
    assert got[3][LOGIN]["state"] == "Using your saved logins: Instagram."
    assert got[4][LOGIN] == {
        "kind": "warn", "name": LOGIN,
        "state": "Your saved cookies.txt file has no logins the app can read. Export the file again and upload it.",
        "nowrap": [], "fixes": [], "buttons": upload}
    # Firefox picked meanwhile: the file is still the one that's read, so removing it is the other way
    assert (got[5][LOGIN]["kind"], got[5][LOGIN]["state"], got[5][LOGIN]["buttons"]) == (
        "warn", "Your saved cookies.txt file has no logins the app can read. Export the file again and upload it, or "
                "remove it to use Firefox.", upload)
    # A file with logins for none of the app's sites: one file, so "it"
    assert (got[6][LOGIN]["kind"], got[6][LOGIN]["state"]) == (
        "ok", "Using your cookies.txt file. Firefox isn't used while it's saved.")
