"""Round 4 of the page: polish across the whole page.

- E1 tabs: the app's own icons on the tabs, the tab shown marked clearly, one row of five in a narrow window
  ("Describe" for "Describe video", one name for screen readers at every width), only the tab shown reached by Tab,
  and scroll-padding-top that matches the top bar.
- E2 one action row at the end of the Transcripts, Describe video and Download forms, the main button on the right,
  and the main boxes' names in 14px/600.
- E3 box edges and placeholders that can be seen (--field-border, --placeholder).
- E4 one focus ring, choices that show the keyboard, and less motion when the computer asks for it (in the CSS and in
  every scroll the page makes).
- E5 a panel under each empty results box that says what will show up there.
- E6 errors next to the form: a red line under each form's button; error toasts stay 7 s and close on a click.
- E7 progress in the window's title, and a count on a tab that got new results while another one was shown.
- E8 Ctrl+Enter (⌘+Enter on a Mac) starts a form, as its main button does.

Most checks run pieces of web/app.js in Node.js (skipped when it isn't installed); the rest read index.html, style.css
and the README. Nothing here reaches the network: the one request is to the app itself, in this process.
"""

import re
from html.parser import HTMLParser

from fastapi.testclient import TestClient

from test_web_round3_tools import js_block
from test_web_round_analytics import ROOT, js_const, js_function, needs_node, read, run_js
from toolkit import server

TOOLS = ("transcripts", "describe", "download", "analytics")
FORMS = {"t": "transcript-form", "v": "describe-form", "d": "download-form", "a": "analytics-form"}
ICONS = {"transcripts": "text", "describe": "eye", "download": "download", "analytics": "chart", "settings": "sliders"}
# The words under each empty results box (round 4 addendum, decision 1)
FIRST_TIME = {
    "t": "Your transcripts will show up here, ready to copy. Each one is also saved in your Social Toolkit folder, "
         "under Transcripts.",
    "v": "Each video will be written out here shot by shot, with times, on-screen text and what's said. Each one is "
         "also saved in your Social Toolkit folder, under Video descriptions.",
    "d": "Downloads will show up here. Finished files go to your download folder.",
    "a": "Tip: paste a channel link, press Select them on the Outliers tile, then Transcribe selected to get the words "
         "of the videos that took off.",
}


# ---------------------------------------------------------------- the page as a tree

class El:
    def __init__(self, tag: str, attrs: list, parent: "El | None"):
        self.tag, self.attrs, self.parent, self.kids = tag, dict(attrs), parent, []

    @property
    def elements(self) -> list["El"]:
        return [k for k in self.kids if isinstance(k, El)]

    @property
    def text(self) -> str:
        return "".join(k if isinstance(k, str) else k.text for k in self.kids)

    @property
    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()

    def spoken(self) -> str:
        """What a screen reader reads: the words, without parts hidden from it."""
        return "".join(k if isinstance(k, str) else ("" if k.attrs.get("aria-hidden") == "true" or "hidden" in k.attrs
                                                     else k.spoken()) for k in self.kids)

    def walk(self):
        for k in self.elements:
            yield k
            yield from k.walk()

    def find_all(self, test) -> list["El"]:
        return [e for e in self.walk() if test(e)]

    def next_element(self) -> "El | None":
        around = self.parent.elements
        at = around.index(self)
        return around[at + 1] if at + 1 < len(around) else None


class Page(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def __init__(self, page: str):
        super().__init__(convert_charrefs=True)
        self.root = self.at = El("#page", [], None)
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        el = El(tag, attrs, self.at)
        self.at.kids.append(el)
        if tag not in self.VOID:
            self.at = el

    def handle_startendtag(self, tag, attrs):
        self.at.kids.append(El(tag, attrs, self.at))

    def handle_endtag(self, tag):
        el = self.at
        while el is not self.root and el.tag != tag:
            el = el.parent
        if el is not self.root:
            self.at = el.parent

    def handle_data(self, data):
        self.at.kids.append(data)

    def find_all(self, test) -> list[El]:
        return self.root.find_all(test)

    def by_id(self, element_id: str) -> El:
        found = self.root.find_all(lambda e: e.attrs.get("id") == element_id)
        assert len(found) == 1, element_id
        return found[0]


def page() -> Page:
    return Page(read("index.html"))


def css_rule(selector: str, css: str | None = None) -> str:
    """The declarations of the first rule written exactly `selector { ... }`."""
    found = re.search(r"(?m)^\s*" + re.escape(selector) + r" \{([^}]*)\}", css if css is not None else read("style.css"))
    assert found, selector
    return found.group(1)


def media_blocks(query: str) -> list[str]:
    """The rules inside each `@media <query> { ... }`, as written in style.css."""
    css, blocks = read("style.css"), []
    for found in re.finditer(re.escape(f"@media {query} {{"), css):
        depth, at = 1, found.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(css[at], 0)
            at += 1
        blocks.append(css[found.end():at - 1])
    return blocks


def media_block(query: str) -> str:
    """The rules of the first `@media <query> { ... }`."""
    return media_blocks(query)[0]


def calls_of(name: str, js: str) -> list[str]:
    """What each call `name(...)` in js is given (not `.name(` nor `othername(`)."""
    given = []
    for found in re.finditer(rf"(?<![\w.]){name}\(", js):
        depth, at = 1, found.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(js[at], 0)
            at += 1
        given.append(js[found.end():at - 1])
    return given


def icon_paths() -> dict:
    js = read("app.js")
    table = js[js.index("const ICON_PATHS = {"):js.index("\n  };", js.index("const ICON_PATHS = {"))]
    return dict(re.findall(r"^    (\w+): '([^']*)',", table, re.M))


ICON_ATTRS = {"viewBox": "0 0 24 24", "fill": "none", "stroke": "currentColor", "stroke-width": "2",
              "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"}


def svg_inside(element_html: str) -> tuple[dict, str]:
    """The first inline icon in a piece of index.html: its attributes and what it draws."""
    found = re.search(r"<svg ([^>]*)>(.*?)</svg>", element_html, re.S)
    return dict(re.findall(r'([\w-]+)="([^"]*)"', found.group(1))), found.group(2)


# ---------------------------------------------------------------- E1 tabs

def test_each_tab_has_the_apps_own_icon_and_one_name_at_every_width():
    html, paths, tree = read("index.html"), icon_paths(), page()
    tabs = tree.find_all(lambda e: e.attrs.get("role") == "tab")
    assert [t.attrs["data-tab"] for t in tabs] == [*TOOLS, "settings"]
    names = {"transcripts": "Transcripts", "describe": "Describe video", "download": "Download",
             "analytics": "Analytics", "settings": "Settings"}
    for tab in tabs:
        name = tab.attrs["data-tab"]
        markup = re.search(rf'<button role="tab" id="tabbtn-{name}".*?</button>', html, re.S).group(0)
        attrs, drawn = svg_inside(markup)
        assert attrs == ICON_ATTRS and drawn == paths[ICONS[name]], name  # the same icons the page draws itself
        assert tab.elements[0].tag == "svg", name  # the icon first, then the name
        # One name for screen readers at every width: the short one is hidden from them, the badge is empty
        assert tab.spoken().strip() == names[name], name
    describe = tree.by_id("tabbtn-describe")
    assert [(e.classes, e.text, e.attrs.get("aria-hidden")) for e in describe.elements[1:3]] == \
        [(["long"], "Describe video", None), (["short"], "Describe", "true")]
    for name in TOOLS:
        badge = [e for e in tree.by_id(f"tabbtn-{name}").elements if "tab-badge" in e.classes]
        assert len(badge) == 1 and "hidden" in badge[0].attrs and badge[0].text == "", name
    assert not tree.by_id("tabbtn-settings").find_all(lambda e: "tab-badge" in e.classes)  # nothing comes in there
    for name, icon in ICONS.items():
        if name != "settings":
            assert icon in paths, icon


def test_only_the_tab_shown_is_reached_by_tab():
    tree = page()
    tabs = tree.find_all(lambda e: e.attrs.get("role") == "tab")
    assert [(t.attrs["aria-selected"], t.attrs["tabindex"]) for t in tabs] == \
        [("true", "0")] + [("false", "-1")] * 4  # the page opens on Transcripts
    show = js_function("showTab")
    assert "b.tabIndex = b.dataset.tab === name ? 0 : -1;" in show
    assert "if (newResults[name]) { newResults[name] = 0; drawProgress(); }" in show
    keys = js_block("$('.tabs').addEventListener('keydown', e => {", "\n  });\n")
    assert "ArrowRight" in keys and "ArrowLeft" in keys  # the arrow keys move between them


@needs_node
def test_showing_a_tab_moves_the_keyboard_stop_and_clears_its_count():
    code = "\n".join([DOM4, js_function("h"), progress_code(), js_function("showTab"), """
        const localStorage = { setItem: () => {} };
        const stopNexlevPoll = () => {}, drawSelection = () => {}, loadSettings = () => Promise.resolve();
        let lastAnalytics = null;
        async function main() {
          const out = [];
          const state = () => TOOL_TABS.map(t => [t, tabs[t].getAttribute('aria-selected'), tabs[t].tabIndex,
            badgeOf(t), panels[t].hidden]);
          showTab('describe');
          await begin([{ id: 'a', kind: 'transcript', status: 'queued' }, { id: 'b', kind: 'download', status: 'queued' }]);
          jobEnded({ id: 'a', status: 'done' });
          jobEnded({ id: 'b', status: 'done' });
          out.push(state());
          showTab('transcripts');
          out.push(state());
          return out;
        }"""])
    before, after = run_js(code, None)
    assert before == [["transcripts", "false", -1, "1", True], ["describe", "true", 0, "", False],
                      ["download", "false", -1, "1", True], ["analytics", "false", -1, "", True],
                      ["settings", "false", -1, "", True]]
    assert after == [["transcripts", "true", 0, "", False], ["describe", "false", -1, "", True],
                     ["download", "false", -1, "1", True], ["analytics", "false", -1, "", True],
                     ["settings", "false", -1, "", True]]


def test_the_tab_shown_is_clear_and_the_tabs_keep_one_row():
    css = read("style.css")
    button = css_rule(".tabs button")
    for part in ("position: relative", "display: inline-flex", "align-items: center", "gap: 7px", "white-space: nowrap"):
        assert part in button, part
    assert "width: 16px; height: 16px;" in css_rule(".tabs button > svg")
    shown = css_rule('.tabs button[aria-selected="true"]')
    assert "background: var(--surface)" in shown
    assert "box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08), inset 0 -2px 0 var(--accent)" in shown
    assert "color: var(--accent)" in css_rule('.tabs button[aria-selected="true"] > svg')
    assert '@media (prefers-color-scheme: dark) { .tabs button[aria-selected="true"] { background: var(--surface-3); } }' in css
    # A narrow window: one row of five, each icon over its name, "Describe" shown and "Describe video" read out
    narrow = media_block("(max-width: 760px)")
    assert "grid-template-columns: repeat(5, minmax(0, 1fr))" in css_rule(".tabs", narrow)
    stacked = css_rule(".tabs button", narrow)
    assert "flex-direction: column" in stacked and "font-size: 12px" in stacked and "min-width: 0" in stacked
    assert "width: 18px; height: 18px;" in css_rule(".tabs button > svg", narrow)
    assert "clip-path: inset(50%)" in css_rule(".tabs button .long", narrow)  # out of sight, still read out
    assert "display: inline" in css_rule(".tabs button .short", narrow)
    assert "display: none" in css_rule(".tabs button .short")
    tiny = media_block("(max-width: 380px)")
    assert "font-size: 11px" in css_rule(".tabs button", tiny)  # "Transcripts" fits a fifth of 320 px
    # The header keeps one row: the tabs move closer, the status button's label gets shorter (not at 1280 px, so
    # it still says what's wrong there), then the tabs get a row of their own
    closer = media_block("(max-width: 1320px)")
    assert "column-gap: 16px" in css_rule(".topbar", closer) and "padding-left: 11px" in css_rule(".tabs button", closer)
    assert ".status-pill .wide { display: none; }" in media_block("(max-width: 1265px)")
    assert "width: 100%" in css_rule(".tabs", media_block("(max-width: 1050px)"))


def test_jump_links_stop_below_the_top_bar():
    """The top bar is 62 px tall, 102 px with the tabs on a row of their own, 113 px with each icon over its name
    (measured in Chromium at 1280, 900 and 390 px): scroll-padding-top leaves 14 px more (15 px)."""
    css = read("style.css")
    assert css_rule("html").strip() == "scroll-padding-top: 76px; scroll-padding-bottom: 8px;"
    assert "html { scroll-padding-top: 116px; }" in media_block("(max-width: 1050px)")
    assert "html { scroll-padding-top: 128px; }" in media_block("(max-width: 760px)")
    assert "152px" not in css and "137 px" not in css  # the two-row header of before


# ---------------------------------------------------------------- E2 one action row

def test_the_three_forms_end_with_one_action_row():
    tree = page()
    notes = {"t": lambda e: "platform-row" in e.classes, "v": lambda e: e.attrs.get("id") == "v-ai-note",
             "d": lambda e: "folder-line" in e.classes}
    for prefix in ("t", "v", "d"):
        form = tree.by_id(FORMS[prefix])
        *_, actions, error = form.elements
        assert actions.classes == ["form-actions"], prefix
        note, end = actions.elements
        assert notes[prefix](note), prefix  # its note on the left
        assert end.classes == ["form-start"], prefix  # the hint and the button never part
        hint, start = end.elements
        assert hint.classes == ["start-hint"] and hint.text == "or press Ctrl+Enter", prefix
        assert (start.tag, start.attrs.get("type"), start.classes) == ("button", "submit", ["btn", "primary"]), prefix
        assert error.attrs == {"class": "form-error", "id": f"{prefix}-error", "role": "alert"} and not error.kids
        # The main box's name stands out
        label = form.find_all(lambda e: e.tag == "label" and e.attrs.get("for") == f"{prefix}-urls")[0]
        assert label.classes == ["field-label"], prefix
    assert tree.by_id("d-folder") and tree.by_id("d-open-folder")  # the code finds them by id
    html, css = read("index.html"), read("style.css")
    assert 'class="spacer"' not in html and ".options .spacer" not in css
    rule = css_rule(".form-actions")
    for part in ("display: flex", "align-items: center", "flex-wrap: wrap", "gap: 10px 16px", "margin-top: 14px",
                 "padding-top: 14px", "border-top: 1px solid var(--border)"):
        assert part in rule, part
    assert "flex: 1 1 260px; min-width: 0;" in css_rule(".form-actions > :not(.form-start)")  # the note wraps beside
    assert "margin-left: auto" in css_rule(".form-start")
    assert "flex: 1 1 100%" in css_rule(".form-start", media_block("(max-width: 400px)"))
    assert "overflow-wrap: anywhere" in css_rule(".folder-line code")  # a long folder fits a phone
    label = css_rule(".field-label")
    assert "font-size: 14px" in label and "font-weight: 600" in label and "color: var(--text)" in label


def test_analytics_keeps_its_layout_with_the_error_line_under_its_button():
    tree = page()
    form = tree.by_id("analytics-form")
    row = form.find_all(lambda e: "url-row" in e.classes)[0]
    assert [e.tag for e in row.elements][-1] == "button" and row.elements[-1].attrs["type"] == "submit"
    error = row.next_element()
    assert error.attrs == {"class": "form-error", "id": "a-error", "role": "alert"}
    assert not form.find_all(lambda e: "form-actions" in e.classes or "start-hint" in e.classes)
    assert tree.by_id("a-url").attrs["aria-describedby"] == "a-site"  # round 2's site line still describes the box


# ---------------------------------------------------------------- E3 edges and placeholders

def luminance(hex_colour: str) -> float:
    def channel(c: int) -> float:
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_colour.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def tokens(dark: bool) -> dict:
    css = read("style.css")
    root = css[css.index(":root {"):css.index("}", css.index(":root {"))]
    if dark:
        start = css.index("@media (prefers-color-scheme: dark) {\n  :root {")
        root = css[start:css.index("}", start)]
    return dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6})\b", root))


def test_box_edges_and_placeholders_can_be_seen():
    light, dark = tokens(False), tokens(True)
    assert (light["--field-border"], light["--placeholder"]) == ("#8a8a8a", "#707070")
    assert (dark["--field-border"], dark["--placeholder"]) == ("#6e6e6e", "#8f8f8f")
    for t in (light, dark):
        # A box's edge: 3:1 at least (it was 1.57:1); its placeholder: 4.5:1 at least, on the box's own background
        assert contrast(t["--field-border"], t["--surface"]) >= 3.0
        assert contrast(t["--placeholder"], t["--surface"]) >= 4.5
    assert round(contrast(light["--field-border"], light["--surface"]), 2) == 3.45
    assert round(contrast(dark["--placeholder"], dark["--surface"]), 2) == 5.44
    css = read("style.css")
    boxes = 'textarea, input[type="text"], input[type="password"], input[type="url"], input[type="search"], select'
    assert "border: 1px solid var(--field-border);" in css_rule(boxes)
    assert "border: 1px solid var(--field-border);" in css_rule('input[type="number"]')
    assert "border: 1px solid var(--field-border);" in css_rule(".radio-cards > label")
    assert "border: 1px solid var(--field-border);" in css_rule(".radio-cards.list")
    assert css_rule("::placeholder").strip() == "color: var(--placeholder); opacity: 1;"
    assert re.search(r"\):hover:not\(:focus\) \{ border-color: var\(--text-2\); \}", css)
    assert "border-color: var(--text-2)" in css_rule(".radio-cards:not(.list) > label:hover")
    # Cards, dividers and the drop zone keep their lighter edges
    assert "var(--field-border)" not in css_rule(".drop") and "var(--field-border)" not in css_rule(".card")


def wash_over(wash: str, under: str) -> str:
    """The colour an rgba() wash gives over a solid colour, as #rrggbb."""
    r, g, b, a = (float(x) for x in re.fullmatch(r"rgba\((\d+), (\d+), (\d+), ([\d.]+)\)", wash).groups())
    base = [int(under[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(c + a * (w - c)):02x}" for c, w in zip(base, (r, g, b)))


def test_a_box_edge_on_the_picked_choices_blue_row_can_be_seen():
    """The Claude key box and the model menu sit on the picked choice's blue row: in dark mode their edge is a little
    lighter there, to keep 3:1 against the row (2.86:1 with --field-border) and against their own fill."""
    css = read("style.css")
    assert "background: var(--accent-wash)" in css_rule(".choice-settings")
    dark_rows = [b for b in media_blocks("(prefers-color-scheme: dark)") if ".choice-settings {" in b]
    assert len(dark_rows) == 1 and css_rule(".choice-settings", dark_rows[0]).strip() == "--field-border: #767676;"
    for dark, edge in ((False, tokens(False)["--field-border"]), (True, "#767676")):
        root = css[css.index(":root {"):]
        if dark:
            root = css[css.index("@media (prefers-color-scheme: dark) {\n  :root {"):]
        wash = re.search(r"--accent-wash: (rgba\([^)]*\));", root).group(1)
        surface = tokens(dark)["--surface"]
        row = wash_over(wash, surface)
        assert contrast(edge, row) >= 3.0 and contrast(edge, surface) >= 3.0, (dark, row)
    assert wash_over("rgba(51, 140, 237, 0.15)", "#191919") == "#1d2a39"
    assert round(contrast(tokens(True)["--field-border"], "#1d2a39"), 2) < 3.0  # the token alone isn't enough there
    assert round(contrast("#767676", "#1d2a39"), 2) == 3.21 and round(contrast("#767676", "#191919"), 2) == 3.87


# ---------------------------------------------------------------- E4 focus and motion

def test_one_focus_ring_and_choices_show_the_keyboard():
    css = read("style.css")
    ring = css_rule(':where(button, a, summary, [role="tab"], th[tabindex], .transcript[tabindex]):focus-visible')
    assert "outline: 2px solid var(--accent); outline-offset: 2px;" in ring
    choice = css_rule('.radio-cards > label:has(input[type="radio"]:focus-visible)')
    assert "outline: 2px solid var(--accent); outline-offset: 2px;" in choice
    assert "outline: none" in css_rule('.radio-cards > label input[type="radio"]:focus-visible')
    # Inside a box that cuts off what sticks out, the ring is drawn inside
    assert "overflow: hidden" in css_rule(".radio-cards.list") and "overflow: auto" in css_rule(".table-wrap")
    assert "outline-offset: -3px" in css_rule('.radio-cards.list > label:has(input[type="radio"]:focus-visible)')
    assert "outline-offset: -2px" in css_rule("table.data th[tabindex]:focus-visible")
    assert ".radio-cards label" not in css  # a key box inside a choice's settings keeps its own ring


def test_a_focus_ring_is_never_cut_off():
    """The status button keeps its round shape with its ring (the shared ring has 6 px corners); tabbing down the page
    stops a little above the window's bottom edge; a time reached by Tab in a long transcript stops inside its box."""
    css = read("style.css")
    pill = css_rule(".status-pill:focus-visible")
    assert "border-radius: 999px" in pill and "border-radius: 999px" in css_rule(".status-pill")
    shared = ':where(button, a, summary, [role="tab"], th[tabindex], .transcript[tabindex]):focus-visible {'
    assert css.index(".status-pill:focus-visible {") < css.index(shared)  # weightier, so it wins though it comes first
    assert "scroll-padding-bottom: 8px;" in css_rule("html")
    assert "scroll-padding: 8px;" in css_rule(".transcript") and "overflow: auto;" in css_rule(".transcript")


@needs_node
def test_a_column_name_reached_by_tab_shows_whole_in_the_table():
    """In a narrow window the table scrolls sideways, and the browser doesn't move it for a column name it can partly
    see: the table moves until the whole name shows with its ring, clear of the fade at the right edge (32 px)."""
    code = js_function("cellInView") + """
        function main(cases) {
          return cases.map(([[left, right], scrollLeft, tag]) => {
            const wrap = { scrollLeft, clientLeft: 1, clientWidth: 358, getBoundingClientRect: () => ({ left: 16, right: 376 }) };
            const cell = { getBoundingClientRect: () => ({ left, right }) };
            // The keyboard on the cell itself (a column name), or on a box inside one (a row's tick box)
            const target = tag === 'th' ? { closest: () => cell } : { closest: sel => (sel === 'th, td' ? cell : null) };
            cellInView(wrap, target);
            return wrap.scrollLeft;
          });
        }"""
    # What shows of the table: 17..375; a cell is moved to 25..335 at least
    got = run_js(code, [[[300, 380], 100, "th"], [[-50, 20], 100, "th"], [[30, 300], 100, "th"],
                        [[100, 500], 0, "th"], [[310, 340], 40, "input"]])
    assert got == [145, 25, 100, 75, 45]
    table = js_function("drawTable")
    assert "wrap.addEventListener('focusin', e => { if (byKeyboard(e.target)) cellInView(wrap, e.target); });" in table
    # A held Enter on a column name sorts it once, not back and forth
    assert "if (!e.repeat) e.currentTarget.click();" in table


@needs_node
def test_a_click_or_a_tap_on_a_column_name_cut_at_the_edge_sorts_the_table():
    """A click or a tap focuses a column name on the press: if the table moved then (to show the whole name), the
    release would land on the next column and nothing would sort. So the table moves for the keyboard only, and a
    redraw (a column sorted, posts ticked) keeps it where it was moved sideways."""
    code = js_function("byKeyboard") + """
        function main(cases) {
          return cases.map(how => byKeyboard({ matches: sel => {
            if (sel !== ':focus-visible' || how === 'an older browser') throw new SyntaxError(sel);
            return how === 'keyboard';
          } }));
        }"""
    assert run_js(code, ["keyboard", "mouse", "an older browser"]) == [True, False, False]
    table = js_function("drawTable")
    assert "const sideways = $('.table-wrap', card)?.scrollLeft || 0;" in table
    assert table.index("wrap.scrollLeft = sideways;") < table.index("tableEdge(wrap);\n    }")


def test_less_motion_when_the_computer_asks_for_it():
    css = read("style.css")
    less = media_block("(prefers-reduced-motion: reduce)")
    everything = css_rule("*, *::before, *::after", less)
    for part in ("animation-duration: 0.01ms !important", "animation-iteration-count: 1 !important",
                 "transition-duration: 0.01ms !important", "scroll-behavior: auto !important"):
        assert part in everything, part
    # The busy bar stands still, full and pale; it comes after the rule that makes it slide, so it wins
    assert "width: 100%; opacity: 0.5;" in css_rule(".bar.indeterminate > i", less)
    assert css.index(".bar.indeterminate > i {") < css.index("@media (prefers-reduced-motion: reduce)")


def test_every_scroll_the_page_makes_goes_through_one_helper():
    js = read("app.js")
    helper = js_function("scrollPage")
    rest = js.replace(helper, "")
    for call in ("scrollIntoView(", "scrollTo(", "scrollBy(", "behavior: 'smooth'", "scroll-behavior"):
        assert call not in rest, call
    calls = re.findall(r"scrollPage\(([^;]*?)\);", rest)
    assert len(calls) == 14
    for wanted in ("card", "'top'", "form", "window.scrollY + b.bottom - end", "tableCard",
                   "target, { block: 'center' }", "box, { smooth: false }", "entry.card, { smooth: false }", "box",
                   "keys", "line, { block: 'end' }"):
        assert wanted in calls, wanted
    for name, call in (("showCard", "scrollPage(card);"), ("showNew", "scrollPage('top');"),
                       ("showNew", "scrollPage(card);"), ("addToDescribe", "showStart($('#describe-form'), $('#describe-form button[type=\"submit\"]'));"),
                       ("showStart", "scrollPage(form);"), ("showStart", "scrollPage(window.scrollY + b.bottom - end);"),
                       ("renderProfile", "scrollPage(tableCard);"), ("inSight", "scrollPage(box);"),
                       ("inSight", "scrollPage(keys);"), ("inSight", "scrollPage(line, { block: 'end' });")):
        assert call in js_function(name), name
    for name, call in (("sendLinks", "showNew("), ("analyzeLink", "showNew(")):
        assert call in js_function(name) and "scrollPage" not in js_function(name), name


@needs_node
def test_scrolling_jumps_when_the_computer_asks_for_less_motion():
    code = js_function("scrollPage") + """
        function main(cases) {
          return cases.map(([reduce, target, options]) => {
            const seen = [];
            globalThis.window = {
              matchMedia: reduce === null ? undefined
                : q => ({ matches: reduce && q === '(prefers-reduced-motion: reduce)' }),
              scrollTo: o => seen.push(['top', o]),
            };
            const el = { scrollIntoView: o => seen.push(['element', o]) };
            scrollPage(target === 'card' ? el : target, options || undefined);
            return seen;
          });
        }"""
    got = run_js(code, [[False, "card", None], [True, "card", None], [False, "top", None], [True, "top", None],
                        [False, "card", {"block": "center"}], [True, "card", {"block": "center"}],
                        [False, "card", {"smooth": False}], [None, "card", None], [False, 640, None],
                        [True, 640, None], [False, -20, None]])
    assert got == [
        [["element", {"block": "start", "behavior": "smooth"}]],
        [["element", {"block": "start", "behavior": "auto"}]],
        [["top", {"top": 0, "behavior": "smooth"}]],
        [["top", {"top": 0, "behavior": "auto"}]],
        [["element", {"block": "center", "behavior": "smooth"}]],
        [["element", {"block": "center", "behavior": "auto"}]],
        [["element", {"block": "start", "behavior": "auto"}]],  # a jump that is never animated
        [["element", {"block": "start", "behavior": "smooth"}]],  # an older browser that can't say
        [["top", {"top": 640, "behavior": "smooth"}]],  # 640 px down the page
        [["top", {"top": 640, "behavior": "auto"}]],
        [["top", {"top": 0, "behavior": "smooth"}]],  # never above the top
    ]


# ---------------------------------------------------------------- E5 empty results

def test_a_panel_under_each_empty_results_box_says_what_will_show_up():
    tree, paths, html = page(), icon_paths(), read("index.html")
    icons = {"t": "text", "v": "eye", "d": "download", "a": "chart"}
    for prefix, words in FIRST_TIME.items():
        results = tree.by_id(f"{prefix}-results")
        panel = results.next_element()  # right after the results box
        assert panel.attrs == {"class": "first-time", "id": f"{prefix}-first"}, prefix
        assert " ".join(panel.text.split()) == words, prefix
        attrs, drawn = svg_inside(re.search(rf'<div class="first-time" id="{prefix}-first">.*?</div>', html, re.S).group(0))
        assert attrs == ICON_ATTRS and drawn == paths[icons[prefix]], prefix
        if prefix in ("t", "v"):
            assert panel.next_element().attrs["id"] == f"{prefix}-earlier"  # and before the Earlier list
        if prefix != "a":
            assert results.classes == ["results"], prefix
    # The tip names the buttons as the page has them
    js = read("app.js")
    assert "'Outliers')" in js and "btn('Select them'" in js and ": 'Transcribe selected');" in js
    # No welcome card
    assert "welcome" not in js.lower() and "welcome" not in html.lower()


def test_the_panel_goes_while_a_card_is_there_and_comes_back():
    """Only a card hides it (new, brought back after a reload or opened from an Earlier list): not spaces, not the
    results' header (#t-head and #v-head sit before the box) and not the note after a restart (before the header)."""
    css = read("style.css")
    assert css_rule(".results:has(> .card) + .first-time, #a-results:has(> *) + .first-time").strip() == "display: none;"
    box = css_rule(".first-time")
    for part in ("border: 1.5px dashed var(--border-strong)", "border-radius: 12px", "padding: 24px 20px",
                 "justify-items: center", "text-align: center", "color: var(--text-2)", "max-width: 560px"):
        assert part in box, part
    tree = page()
    for prefix in ("t", "v", "d"):
        assert tree.by_id(f"{prefix}-head").next_element().attrs["id"] == f"{prefix}-results"
    # Every card the page puts in a results box is a .card, whatever made it
    for name in ("addTranscriptCard", "addDownloadCard", "addDescribeCard", "startAnalytics"):
        assert "const card = h('article', { class: 'card result" in js_function(name), name
    assert "$(tab === 'describe' ? '#v-head' : '#t-head').before(note);" in js_function("restartNote")


# ---------------------------------------------------------------- E6 errors next to the form

def error_code(*parts: str) -> str:
    """formError and what it uses, on the small page below: the four forms, their main boxes and their red lines."""
    return "\n".join([DOM4, js_function("h"), "let STATUS = { start_file: 'Start-Windows' };", js_const("startFile"),
                      js_function("fileSafe"), js_const("FORMS"), js_const("BOXES"), js_const("WAIT_FOR_UPLOADS"),
                      js_const("waitForUploads"), js_function("formError"), js_function("tieToLine"),
                      js_function("inSight"), js_const("TEXT_BOXES"),
                      js_block("for (const [prefix, form] of Object.entries(FORMS)) {"), js_function("uploadsSettled"), """
        const window = { innerHeight: 800, scrollY: 0 };
        document.documentElement = { scrollHeight: 5000 };  // how tall the page is
        // The page's scroll padding (under the top bar), and a box's scroll margin (the room for its name over it)
        let paddingTop = '76px', marginTop = '0px';
        const getComputedStyle = el => (el === document.documentElement ? { scrollPaddingTop: paddingTop } : { scrollMarginTop: marginTop });
        const scrolls = [];
        let jumps = false;  // with less motion on, the page jumps at once (and stops at its end)
        const scrollPage = (target, options) => {
          scrolls.push([target.id, options || null]);
          if (jumps && options && options.block === 'end') window.scrollY += Math.min(target.rect.bottom - (window.innerHeight - 8),
            document.documentElement.scrollHeight - window.innerHeight - window.scrollY);
        };
        // Transcripts', Describe's and Download's main boxes take lines of links; Analytics' takes one link
        for (const [p, tag] of [['t', 'textarea'], ['v', 'textarea'], ['d', 'textarea'], ['a', 'input']]) {
          PAGE[BOXES[p]] = Object.assign(new El(tag), { id: BOXES[p].slice(1), form: $(FORMS[p]) });
          PAGE[`#${p}-error`] = Object.assign(new El('p'), { id: `${p}-error` });
          $(FORMS[p]).querySelector('button[type="submit"]').id = `${p}-start`;  // the form's main button
        }
        PAGE['#a-url'].setAttribute('type', 'text');
        PAGE['#a-url'].setAttribute('aria-describedby', 'a-site');  // the line that names the link's site
        const element = (tag, type) => { const el = new El(tag); if (type) el.setAttribute('type', type); return el; };
        """, *parts])


@needs_node
def test_a_forms_error_line_shows_until_the_form_is_changed():
    """The line stays until the form is changed: typed in, an option picked, a box ticked. A box of text also says
    "change" when the keyboard leaves it after typing, which isn't a change since the line came: the line stays then.
    While it shows, the form's main box is marked as wrong for screen readers and is described by it."""
    code = error_code("""
        function main() {
          const line = p => { const el = $(`#${p}-error`); return [el.kids.map(k => k.className || k.tag),
            el.textContent, el.replaced || 0]; };
          const box = p => [$(BOXES[p]).getAttribute('aria-invalid'), $(BOXES[p]).getAttribute('aria-describedby')];
          const out = [];
          formError('t', 'Paste a link or choose a file');
          formError('a', 'Paste a link to analyze');
          out.push([...line('t'), ...box('t')], [...line('a'), ...box('a')]);
          $('#transcript-form').fire('input', { target: $('#t-urls') });  // typed in: only its own line goes
          out.push([...line('t'), ...box('t')], [...line('a'), ...box('a')]);
          formError('v', 'Describe up to 10 videos at a time.');
          $('#describe-form').fire('change', { target: $('#v-urls') });  // the keyboard left the box of links
          $('#describe-form').fire('change', { target: element('input', 'text') });  // ...or "Write in"
          out.push(line('v'));
          $('#describe-form').fire('change', { target: element('select') });  // an option picked
          out.push([...line('v'), ...box('v')]);
          formError('a', 'Paste a link to analyze');
          $('#analytics-form').fire('change', { target: $('#a-url') });
          out.push(line('a'));
          $('#analytics-form').fire('change', { target: element('input', 'checkbox') });  // Deep scan ticked
          out.push([...line('a'), ...box('a')]);
          formError('d', 'First');
          formError('d', 'Second');  // the newer message only
          out.push([...line('d'), ...box('d')]);
          formError('d');  // the next start worked
          formError('d');  // nothing left to clear: the line isn't touched again
          out.push([...line('d'), ...box('d')]);
          return out;
        }""")
    got = run_js(code, None)
    assert got[0] == [["icon-alert", "span"], "Paste a link or choose a file", 1, "true", "t-error"]
    assert got[1] == [["icon-alert", "span"], "Paste a link to analyze", 1, "true", "a-site a-error"]
    assert got[2] == [[], "", 2, None, None] and got[3] == got[1]
    assert got[4] == [["icon-alert", "span"], "Describe up to 10 videos at a time.", 1]
    assert got[5] == [[], "", 2, None, None]
    assert got[6] == [["icon-alert", "span"], "Paste a link to analyze", 2]
    assert got[7] == [[], "", 3, None, "a-site"]  # the site's line still describes Analytics' box
    assert got[8] == [["icon-alert", "span"], "Second", 2, "true", "d-error"]
    assert got[9] == [[], "", 3, None, None]


@needs_node
def test_a_forms_error_line_keeps_the_start_files_name_whole_and_goes_when_the_files_are_uploaded():
    code = error_code("""
        function main() {
          const out = [];
          formError('t', 'The app has stopped. Double-click Start-Windows to start it again, then reload this page.');
          out.push($('#t-error').kids[1].kids.map(k => (k.className ? [k.className, k.textContent] : k.textContent)));
          // "Wait for the files to finish uploading" goes once they are all uploaded (or failed); another line stays.
          // It says "the file" when one is still on its way, and nothing is wrong in the box (not marked, not tied)
          const marks = p => [$(BOXES[p]).getAttribute('aria-invalid'), $(BOXES[p]).getAttribute('aria-describedby')];
          formError('v', waitForUploads({ left: () => 2 }), { tie: false });
          out.push([$('#v-error').textContent, ...marks('v')]);
          uploadsSettled('v');
          out.push($('#v-error').textContent);
          formError('t', 'Paste a link or choose a file');  // the box was marked: the wait line takes that back
          formError('t', waitForUploads({ left: () => 1 }), { tie: false });
          out.push([$('#t-error').textContent, ...marks('t')]);
          uploadsSettled('t');
          out.push($('#t-error').textContent);
          formError('v', 'Describe up to 10 videos at a time.');
          uploadsSettled('v');
          out.push($('#v-error').textContent);
          return out;
        }""")
    assert run_js(code, None) == [
        ["The app has stopped. Double-click ", ["nowrap", "Start-Windows"], " to start it again, then reload this page."],
        ["Wait for the files to finish uploading", None, None], "",
        ["Wait for the file to finish uploading", None, None], "", "Describe up to 10 videos at a time.",
    ]


@needs_node
def test_a_forms_error_line_is_brought_into_sight():
    """A press that starts nothing never seems to do nothing: the line comes into the window (in a narrow one it can
    be below the bottom edge, as the button ends a tall form; after a hand-over from Analytics, above the top). After
    an empty press the box gets the keyboard too, when the box and the line fit in the window together; in a phone,
    where the box is far above the button, the line comes first and the keyboard stays where it was."""
    code = error_code("""
        function main(cases) {
          return cases.map(([[width, height, bar, pad], boxAt, lineAt, empty, more]) => {
            more = more || {};
            window.innerHeight = height;
            paddingTop = pad + 'px';
            marginTop = more.margin || '0px';
            document.documentElement.scrollHeight = more.page || 5000;
            window.scrollY = 0;
            jumps = !!more.jumps;
            PAGE['.topbar'] = Object.assign(new El('header'), { rect: { bottom: bar } });
            const line = $('#t-error'), box = $('#t-urls'), pressed = new El('button');
            const start = $('#transcript-form').querySelector('button[type="submit"]');
            line.replaceChildren();
            const rect = ([top, bottom]) => ({ top, bottom, height: bottom - top });
            box.rect = rect(boxAt);
            line.rect = rect(lineAt);
            start.rect = more.keys ? rect(more.keys) : undefined;
            (more.inBox ? box : pressed).focus();  // Ctrl+Enter in the box, or the button pressed
            scrolls.length = 0;
            formError('t', 'Paste a link or choose a file', { empty, keys: more.keys ? start : null });
            const at = document.activeElement;
            const keyboard = at === box ? ['box', box.focusedWith] : at === pressed ? 'button'
              : at === start ? ['start', start.focusedWith] : null;
            return [width, [...scrolls], keyboard];
          });
        }""")
    phone, tablet, laptop = [390, 664, 113, 128], [683, 657, 102, 116], [1280, 800, 62, 76]
    tall_phone, zoomed = [390, 800, 113, 128], [640, 360, 113, 128]  # a laptop's window at 200%: 640 x 360
    got = run_js(code, [
        [phone, [-320, -200], [894, 914], True],  # the box far above, the line below: the line comes up, no keyboard
        [tablet, [250, 400], [700, 720], True],  # both fit: the box gets the keyboard, the line comes up
        [laptop, [200, 400], [600, 620], True],  # both in sight already: only the keyboard moves
        [laptop, [-100, 50], [300, 320], True],  # the box under the top bar: it comes down below it
        [laptop, [-500, -300], [-40, -20], False],  # a hand-over the app refused: the line was above the top
        [laptop, [200, 400], [600, 620], False],  # an app's refusal in sight: nothing moves
        [laptop, [0, 0], [0, 0], True],  # its tab isn't shown
        # The box's name ("Links", 30 px over it) under the top bar: the box comes down with its name
        [tall_phone, [120, 220], [600, 620], True, {"margin": "30px"}],
        [tall_phone, [150, 250], [600, 620], True, {"margin": "30px"}],  # its name in sight: nothing moves
        # Ctrl+Enter in the box: the line comes up and would take the box under the top bar: the keyboard goes to
        # the button over the line; when the button was pressed it stays there
        [zoomed, [150, 250], [560, 580], True, {"margin": "30px", "inBox": True}],
        [zoomed, [150, 250], [560, 580], True, {"margin": "30px"}],
        [phone, [200, 320], [800, 820], True, {"inBox": True}],  # enough of the box stays in sight: it keeps it
        [zoomed, [150, 250], [560, 580], True, {"inBox": True, "page": 460}],  # the page ends: it can't go that far
        # With less motion the page jumps at once: where the box ends is worked out before it moves
        [zoomed, [150, 250], [560, 580], True, {"inBox": True, "page": 700, "jumps": True}],
        # A hand-over the app refused: the keyboard goes to the form's button, in sight with the line under it
        [[683, 657, 113, 128], [-400, -300], [155, 175], False, {"keys": [106, 145]}],  # under the top bar
        [laptop, [-400, -300], [810, 830], False, {"keys": [760, 799]}],  # the line below the window
        [laptop, [-400, -300], [500, 520], False, {"keys": [450, 490]}],  # both in sight
    ])
    end, held = {"block": "end"}, {"preventScroll": True}
    assert got == [
        [390, [["t-error", end]], "button"],
        [683, [["t-error", end]], ["box", held]],
        [1280, [], ["box", held]],
        [1280, [["t-urls", None]], ["box", held]],
        [1280, [["t-error", end]], "button"],
        [1280, [], "button"],
        [1280, [], "button"],
        [390, [["t-urls", None]], ["box", held]],
        [390, [], ["box", held]],
        [640, [["t-error", end]], ["start", held]],
        [640, [["t-error", end]], "button"],
        [390, [["t-error", end]], ["box", None]],
        [640, [["t-error", end]], ["box", None]],
        [640, [["t-error", end]], ["start", held]],
        [683, [["t-start", None]], ["start", held]],
        [1280, [["t-error", end]], ["start", held]],
        [1280, [], ["start", held]],
    ]
    # Room for a box's name over it, wherever the page brings the box into sight
    assert "scroll-margin-top: 30px;" in css_rule(".field-label + textarea")
    assert all("<label for=\"%s\" class=\"field-label\">" % box in read("index.html") for box in ("t-urls", "v-urls", "d-urls"))
    # The page's own checks say the press found nothing (the box may get the keyboard); the app's refusals don't
    for form, check in (("transcript-form", "formError('t', 'Paste a link or choose a file', { empty: true })"),
                        ("describe-form", "formError('v', 'Paste a link or choose a video file', { empty: true })"),
                        ("download-form", "formError('d', 'Paste at least one link', { empty: true })"),
                        ("analytics-form", "formError('a', 'Paste a link to analyze', { empty: true })")):
        handler = js_block(f"$('#{form}').addEventListener('submit', ", "\n  });\n")
        assert check in handler and ".focus(" not in handler, form
    # Tabbing down stops a little above the window's bottom, with its ring
    assert "scroll-padding-bottom: 8px;" in css_rule("html")


@needs_node
def test_the_wait_for_the_files_line_goes_once_the_last_file_is_uploaded():
    """Start pressed while files upload says to wait for them; when the last one is uploaded (or failed), that line
    is out of date: it goes. (A file chosen or removed clears the line itself, through onChange.)"""
    code = "\n".join([js_const("MEDIA_EXT"), js_const("AUDIO_EXT"), js_const("dragHasFiles"),
                      js_function("makeUploader"), """
        class Bit {
          constructor(tag) { this.tag = tag; this.on = {}; this.kids = []; this.style = {}; this.classList = { add() {}, remove() {} }; }
          addEventListener(type, fn) { this.on[type] = fn; }
          append(...kids) { this.kids.push(...kids); }
          replaceChildren(...kids) { this.kids = kids; }
          replaceWith() {}
          remove() {}
          click() {}
          closest() { return form; }
        }
        const form = new Bit('form'), PAGE = {};
        const $ = sel => PAGE[sel] || (PAGE[sel] = new Bit(sel));
        const h = tag => new Bit(tag), icon = () => new Bit('svg'), btn = () => new Bit('button');
        const fmt = { bytes: n => `${n} bytes` };
        const performance = { now: () => 0 };
        const toastError = () => {};
        const api = { del: async () => {} };
        const sent = [];
        class XMLHttpRequest {
          constructor() { this.upload = {}; sent.push(this); }
          open() {} setRequestHeader() {} send() {} abort() {}
          answer(status, body) { this.status = status; this.responseText = JSON.stringify(body); this.onload(); }
        }
        const settled = [];
        const uploadsSettled = prefix => settled.push(prefix);
        function main() {
          const up = makeUploader('v', { videoOnly: true, max: 10 });
          $('#v-file').files = [{ name: 'a.mp4', type: 'video/mp4', size: 10 }, { name: 'b.mp4', type: 'video/mp4', size: 20 },
            { name: 'c.mp4', type: 'video/mp4', size: 30 }];
          $('#v-file').on.change();
          const out = [[up.busy(), sent.length, settled.length]];
          sent[0].answer(200, { id: 'u1' });  // the first is uploaded: two to go
          out.push([up.busy(), sent.length, settled.length]);
          sent[1].onerror();  // the second stopped: one to go
          out.push([up.busy(), sent.length, settled.length]);
          sent[2].answer(500, { detail: 'Not a video' });  // the last one failed: nothing to wait for now
          out.push([up.busy(), sent.length, [...settled], up.ready()]);
          return out;
        }"""])
    assert run_js(code, None) == [[True, 1, 0], [True, 2, 0], [True, 3, 0], [False, 3, ["v"], [{"id": "u1", "name": "a.mp4"}]]]


def uploader_code(*parts: str) -> str:
    """makeUploader on a page of plain objects: the keyboard (document.activeElement), rows with their Remove button,
    and uploads that the check answers (sent[i].answer)."""
    return "\n".join([js_const("MEDIA_EXT"), js_const("AUDIO_EXT"), js_const("dragHasFiles"),
                      js_function("makeUploader"), """
        const document = { activeElement: null };
        class Bit {
          constructor(tag) { this.tag = tag; this.on = {}; this.kids = []; this.style = {}; this.classList = { add() {}, remove() {} }; }
          addEventListener(type, fn) { this.on[type] = fn; }
          append(...kids) { this.kids.push(...kids); }
          replaceChildren(...kids) { this.kids = kids; }
          replaceWith() {}
          remove() { this.gone = true; }
          click() { if (this.press) this.press(); }
          focus() { document.activeElement = this; }
          contains(other) { return other === this || this.kids.some(k => k instanceof Bit && k.contains(other)); }
          querySelector(sel) { return this.kids.find(k => k instanceof Bit && k.tag === sel) || null; }
          closest() { return form; }
        }
        const form = new Bit('form'), PAGE = {};
        const $ = sel => PAGE[sel] || (PAGE[sel] = new Bit(sel));
        const h = tag => new Bit(tag), icon = () => new Bit('svg');
        const btn = (label, press) => Object.assign(new Bit('button'), { press });
        const fmt = { bytes: n => `${n} bytes` };
        const performance = { now: () => 0 };
        const toastError = () => {};
        const api = { del: async () => {} };
        const sent = [];
        class XMLHttpRequest {
          constructor() { this.upload = {}; sent.push(this); }
          open() {} setRequestHeader() {} send() {} abort() {}
          answer(status, body) { this.status = status; this.responseText = JSON.stringify(body); this.onload(); }
        }
        const uploadsSettled = () => {};
        const choose = (up, ...names) => {
          $('#v-file').files = names.map(name => ({ name, type: 'video/mp4', size: 10 }));
          $('#v-file').on.change();
        };
        """, *parts])


@needs_node
def test_a_file_removed_with_the_keyboard_leaves_it_on_the_next_files_remove_button():
    """Remove pressed with the keyboard: the row goes, and the keyboard goes to the next file's Remove button, or the
    one before's, or "Choose video files" when none is left (not lost at the top of the page). A start takes only the
    files chosen when it was pressed out of the list: one chosen while the start was on its way stays, with the
    keyboard on it if it was on a file that went."""
    code = uploader_code("""
        function main() {
          const out = [];
          const up = makeUploader('v', { videoOnly: true, max: 10 });
          const removeOf = i => $('#v-chosen').kids[i].kids[4];  // a row: icon, name, size, status, Remove
          const where = () => { const at = document.activeElement; if (at === $('#v-pick')) return 'choose';
            const i = $('#v-chosen').kids.findIndex(row => !row.gone && row.kids[4] === at); return i < 0 ? null : i; };
          const live = () => $('#v-chosen').kids.filter(row => !row.gone).length;
          choose(up, 'a.mp4', 'b.mp4', 'c.mp4');
          sent[0].answer(200, { id: 'u1' }); sent[1].answer(200, { id: 'u2' }); sent[2].answer(200, { id: 'u3' });
          removeOf(1).focus(); removeOf(1).click();  // b: the keyboard goes to c's Remove
          out.push([where(), live(), up.ready().map(f => f.name)]);
          removeOf(2).click();  // c, the last one: to the one before (a)
          out.push([where(), live(), up.ready().map(f => f.name)]);
          removeOf(0).click();  // a, the only one left: to "Choose video files"
          out.push([where(), live(), up.count()]);
          // A click elsewhere had the keyboard: it stays there
          choose(up, 'd.mp4');
          sent[3].answer(200, { id: 'u4' });
          const elsewhere = $('#v-urls');
          elsewhere.focus();
          removeOf(3).click();
          out.push([document.activeElement === elsewhere, up.count()]);
          // A start takes the files chosen when it was pressed: e (ready) goes, f (chosen while the start was on its
          // way) stays, and the keyboard on e's Remove goes to f's
          choose(up, 'e.mp4');
          sent[4].answer(200, { id: 'u5' });
          const mark = up.mark();
          choose(up, 'f.mp4');
          out.push([up.left(), up.busy()]);
          removeOf(4).focus();
          up.clear(mark);
          out.push([where(), up.count(), up.ready().map(f => f.name), up.left()]);
          sent[5].answer(200, { id: 'u6' });
          up.clear();  // no mark: every file that's ready or failed
          out.push([where(), up.count(), up.left()]);
          return out;
        }""")
    assert run_js(code, None) == [
        [2, 2, ["a.mp4", "c.mp4"]],
        [0, 1, ["a.mp4"]],
        ["choose", 0, 0],
        [True, 0],
        [1, True],
        [5, 1, [], 1],
        ["choose", 0, 0],
    ]


@needs_node
def test_after_describe_selected_its_button_shows_clear_of_the_message():
    """"Describe 5 selected" (or a card's Describe) shows the Describe form with the keyboard on its button, and a
    message at the bottom of the window for 7 s. When the form fits in the window, its top comes to the top; in a
    phone, where it is taller, the button comes up just over the message (not left below the window or under it)."""
    code = js_function("scrollPage") + js_function("showStart") + """
        function main(cases) {
          return cases.map(([[height, pad], formTop, button, message]) => {
            const seen = [];
            globalThis.window = { innerHeight: height, scrollY: 1000, matchMedia: () => ({ matches: false }),
              scrollTo: o => seen.push(['page', o.top]) };
            globalThis.document = { documentElement: {} };
            const box = (rect, more) => ({ getBoundingClientRect: () => rect, ...more });
            // the message: where it is across the window, how tall, and whether it shows
            const toast = box({ left: message[0], right: message[1] }, { offsetHeight: message[2],
              classList: { contains: c => c === 'show' && message[3] } });
            globalThis.$ = sel => (sel === '#toast' ? toast : null);
            globalThis.getComputedStyle = el => (el === toast ? { bottom: '24px' } : { scrollPaddingTop: pad + 'px' });
            const form = box({ top: formTop }, { scrollIntoView: o => seen.push(['form', o.block]) });
            const go = box({ top: button[0], bottom: button[1], left: button[2], right: button[3] },
              { focus: o => seen.push(['keyboard', o]) });
            showStart(form, go);
            return seen;
          });
        }"""
    held = ["keyboard", {"preventScroll": True}]
    got = run_js(code, [
        # A phone (390 x 664): the button 919 px under the form's top; a message of two lines (62 px) under it
        [[664, 128], 200, [1080, 1119, 16, 374], [16, 374, 62, True]],
        # A taller phone (390 x 800): the form's top would leave the button under the message
        [[800, 128], 200, [753, 792, 16, 374], [16, 374, 62, True]],
        # A laptop: the form fits, and the message is in the middle, not under the button on the right
        [[800, 76], 300, [700, 740, 1100, 1200], [360, 920, 40, True]],
        # A narrow window: the message is under the button, and the form still fits over it
        [[657, 128], 300, [650, 690, 16, 667], [16, 667, 40, True]],
        # No message showing: the button only has to be in the window
        [[664, 128], 200, [660, 699, 16, 374], [16, 374, 62, False]],
    ])
    assert got == [
        [held, ["page", 1000 + 1119 - (664 - 24 - 62 - 8)]],
        [held, ["page", 1000 + 792 - (800 - 24 - 62 - 8)]],
        [held, ["form", "start"]],
        [held, ["form", "start"]],
        [held, ["form", "start"]],
    ]


@needs_node
def test_enter_held_on_a_chart_bar_opens_its_post_once():
    """Enter on a bar of the chart opens its post in a new tab; held down, its repeats open nothing more."""
    keys = js_block("  svg.addEventListener('keydown', e => {", "\n    });\n")
    code = """
        const opened = [];
        const window = { open: (...how) => opened.push(how) };
        let heard = null, active = 1;
        const svg = { addEventListener: (type, fn) => { heard = fn; } };
        const ordered = [{ url: 'https://example.com/a' }, { url: 'https://example.com/b' }], n = 2;
        const bars = [{ getBoundingClientRect: () => ({ left: 0, width: 10, top: 0 }) }, { getBoundingClientRect: () => ({ left: 20, width: 10, top: 0 }) }];
        const setActive = i => { active = i; };
        """ + keys + """
        function main(cases) {
          return cases.map(([key, repeat, at]) => {
            opened.length = 0; active = at;
            let stopped = false;
            heard({ key, repeat, preventDefault: () => { stopped = true; } });
            return [opened.map(how => how[0]), stopped];
          });
        }"""
    got = run_js(code, [["Enter", False, 1], ["Enter", True, 1], ["Enter", True, 1], ["Enter", False, -1],
                        ["ArrowRight", False, 0]])
    assert got == [[["https://example.com/b"], True], [[], True], [[], True], [[], False], [[], True]]


@needs_node
def test_a_refused_start_and_a_failed_hand_over_say_it_in_the_form():
    """The app's own words ("Paste up to 50 links at a time (you pasted 63).") go under the button of the form that
    started, a hand-over from Analytics included; the next start that works clears them."""
    client = TestClient(server.app, base_url="http://127.0.0.1:8765")
    links = "\n".join(f"https://www.youtube.com/watch?v=v{i:010d}" for i in range(63))
    refused = client.post("/api/jobs", json={"type": "transcript", "urls": links}, headers={"X-Toolkit": "1"})
    assert refused.status_code == 400
    said = refused.json()["detail"]
    assert said == "Paste up to 50 links at a time (you pasted 63)."
    code = error_code(js_function("startTranscripts"), js_function("startDownloads"), js_function("startAnalysis"), """
        let refuse = null;
        const startJobs = async body => { if (refuse) throw new Error(refuse); return { jobs: [{ id: 'j', url: 'u' }] }; };
        const transcriptOptions = () => ({}), downloadOptions = () => ({}), analyticsOptions = () => ({});
        const addTranscriptCard = () => {}, addDownloadCard = () => {}, startAnalytics = () => {}, remember = () => {};
        const normalizeLink = u => u;
        async function main(said) {
          const out = [];
          const link = ['https://www.youtube.com/watch?v=x'];
          // A hand-over from Analytics gives the form's button (it gets the keyboard if the app says no)
          for (const [start, prefix, handOver] of [[startTranscripts, 't', keys => startTranscripts(link, [], null, keys)],
              [startDownloads, 'd', keys => startDownloads(link, keys)], [startAnalysis, 'a', keys => startAnalysis(link, keys)]]) {
            const pressed = new El('button'), button = $(FORMS[prefix]).querySelector('button[type="submit"]');
            $(`#${prefix}-error`).rect = { top: 300, bottom: 320, height: 20 };  // its tab is shown
            pressed.focus();
            refuse = said;
            const failed = await start(link);
            const shown = $(`#${prefix}-error`).textContent, stayed = document.activeElement === pressed;
            await handOver(button);
            const moved = document.activeElement === button;
            refuse = null;
            const worked = await start(link);
            out.push([failed, shown, stayed, moved, worked, $(`#${prefix}-error`).textContent]);
          }
          return out;
        }""")
    assert run_js(code, said) == [[False, said, True, True, True, ""]] * 3
    # The page's own checks, when the button (or Ctrl+Enter) is pressed, go there too: none of them is a toast now
    for prefix, form, checks in (
            ("t", "transcript-form", ["formError('t', waitForUploads(tUploader), { tie: false })",
                                      "formError('t', 'Paste a link or choose a file', { empty: true })"]),
            ("v", "describe-form", ["formError('v', waitForUploads(vUploader), { tie: false })",
                                    "formError('v', 'Paste a link or choose a video file', { empty: true })",
                                    "formError('v');", "catch (err) { formError('v', err.message); return false; }"]),
            ("d", "download-form", ["formError('d', 'Paste at least one link', { empty: true })"]),
            ("a", "analytics-form", ["formError('a', 'Paste a link to analyze', { empty: true })"])):
        handler = js_block(f"$('#{form}').addEventListener('submit', ", "\n  });\n")
        for check in checks:
            assert check in handler, check
        assert "toast" not in handler, form
    # A file chosen or removed clears the line as well
    js = read("app.js")
    assert ("const WAIT_FOR_UPLOADS = ['Wait for the file to finish uploading', 'Wait for the files to finish "
            "uploading'];") in js
    assert "makeUploader('t', { max: 50, onChange: () => { tAiNote(); formError('t'); } })" in js
    assert "makeUploader('v', { videoOnly: true, max: 10, onChange: () => formError('v') })" in js


@needs_node
def test_error_toasts_stay_7_seconds_and_close_on_a_click():
    code = "\n".join([DOM4, js_function("toast"), js_const("toastError"),
                      js_block("$('#toast').addEventListener('click', e => {", "\n  });\n"), """
        const fileSafe = text => [text];
        const timers = [];
        globalThis.setTimeout = (fn, ms) => { timers.push({ fn, ms, cleared: false }); return timers.length - 1; };
        globalThis.clearTimeout = id => { if (timers[id]) timers[id].cleared = true; };
        function main() {
          const t = $('#toast');
          const state = () => [t.className, t.textContent, timers[timers.length - 1].ms];
          const out = [];
          toast('Copied to clipboard');
          out.push(state());
          t.fire('click');  // a confirmation isn't closed by a click: it goes by itself
          out.push(state());
          toastError('Up to 10 files at a time');
          out.push(state());
          t.fire('click');
          out.push([t.className, timers[timers.length - 1].cleared]);
          toastError('The app stopped.', 10000);
          out.push(state());
          toast('cookies.txt saved');  // a confirmation after a problem: no longer red
          out.push(state());
          return out;
        }"""])
    assert run_js(code, None) == [
        ["show", "Copied to clipboard", 2400],
        ["show", "Copied to clipboard", 2400],
        ["show error", "Up to 10 files at a time", 7000],
        ["error", True],
        ["error show", "The app stopped.", 10000],
        ["show", "cookies.txt saved", 2400],
    ]
    assert css_rule("#toast.show.error").strip() == "pointer-events: auto; cursor: pointer;"


def test_errors_are_error_toasts_and_confirmations_stay_as_they_were():
    js = read("app.js")
    # What is left of plain toasts: confirmations, as they were (copyText says a problem in red when asked to)
    assert calls_of("toast", js) == [
        "msg, ms = 2400, error = false", "msg, ms, true", "message, error ? 7000 : 2400, error", "'Copied to clipboard'",
        "done", "done", "said", "[added, 'Check the AI and detail, then press Describe.', left].filter(Boolean).join(' '), 7000",
        # (Round 5: the cookies.txt upload and Remove all answer in their card, see tests/test_web_round5_logins.py)
        "'Copied. It includes the links of videos that failed, but not your keys, passwords or the name of your user "
        "folder.', 7000"]
    assert "if (copied) { if (a.missed) toastError(said); else toast(said); }" in js
    assert "await copyText(a.text, said, !!a.missed);" in js
    for problem in ("toastError('No finished transcripts yet')", "toastError('No finished descriptions yet')",
                    "toastError(stoppedHelp(), 10000)", "toastError(`Up to ${max} files at a time`)",
                    "toastError(\"Couldn't open it. Was the file moved or deleted?\")",
                    "toastError('Tick at least one post first')"):
        assert problem in js, problem


# ---------------------------------------------------------------- E7 progress in the title and on the tabs

def progress_code() -> str:
    return "\n".join([js_const("isFinal"), "let online = true; // the app answers", js_block("const TITLE = 'Social Toolkit';", "\n  });\n"), """
        const api = { answer: null, refuse: null, post: async (path, body) => {
          if (api.refuse) throw new Error(api.refuse);
          return api.answer;
        } };
        async function begin(jobs) { api.answer = { jobs }; return startJobs({ type: 'x', urls: '' }); }
        const badgeOf = t => { const b = PAGE[`#tabbtn-${t} .tab-badge`]; return !b || b.hidden ? '' : b.kids[0].textContent; }
        """])


@needs_node
def test_the_title_and_the_tabs_say_how_jobs_are_going():
    code = "\n".join([DOM4, js_function("h"), progress_code(), """
        async function main() {
          const log = [];
          const say = what => log.push([what, document.title, ...TOOL_TABS.slice(0, 4).map(badgeOf)]);
          select('transcripts');
          drawProgress();
          say('at the start');
          await begin([{ id: 'a', kind: 'transcript', status: 'queued' }, { id: 'b', kind: 'transcript', status: 'queued' },
            { id: 'c', kind: 'transcript', status: 'running' }, { id: 'z', kind: 'transcript', status: 'done' }]);
          say('three started (one already done is not counted)');
          jobEnded({ id: 'a', status: 'done' });
          say('one done on its own tab');
          select('describe');
          jobEnded({ id: 'b', status: 'done' });
          say('one done while Describe video is shown');
          document.hidden = true;
          jobEnded({ id: 'c', status: 'error' });
          say('the last one fails in the background');
          document.hidden = false; document.fire('visibilitychange');
          say('looked at again');
          jobEnded({ id: 'restored', status: 'done' });
          say('a job brought back at start-up ends');
          await begin([{ id: 'd', kind: 'download', status: 'queued' }, { id: 'e', kind: 'download', status: 'queued' }]);
          jobEnded({ id: 'd', status: 'cancelled' });  // stopped: not a failure, and nothing new to see
          say('one cancelled');
          document.hidden = true;
          jobEnded({ id: 'e', status: 'done' });
          say('the other done in the background');
          document.hidden = false; document.fire('visibilitychange');
          say('looked at again');
          await begin([{ id: 'f', kind: 'analytics', status: 'queued' }]);
          jobEnded({ id: 'f', status: 'error' });
          say('a failure while the page is looked at');
          await begin([{ id: 'g', kind: 'analytics', status: 'queued' }]);
          document.hidden = true;
          jobEnded({ id: 'g', status: 'done' });
          say('the next one done in the background');
          document.fire('visibilitychange');
          say('still in the background');
          document.hidden = false; document.fire('visibilitychange');
          api.refuse = 'Paste at least one link (starting with https://).';
          const refused = await begin([]).then(() => 'started', err => err.message);
          say('a start the app refuses: ' + refused);
          api.refuse = null;
          return log;
        }"""])
    got = run_js(code, None)
    assert got == [
        ["at the start", "Social Toolkit", "", "", "", ""],
        ["three started (one already done is not counted)", "(3 working) Social Toolkit", "", "", "", ""],
        ["one done on its own tab", "(2 working) Social Toolkit", "", "", "", ""],
        ["one done while Describe video is shown", "(1 working) Social Toolkit", "1", "", "", ""],
        ["the last one fails in the background", "(1 failed) Social Toolkit", "2", "", "", ""],
        ["looked at again", "Social Toolkit", "2", "", "", ""],
        ["a job brought back at start-up ends", "Social Toolkit", "2", "", "", ""],
        ["one cancelled", "(1 working) Social Toolkit", "2", "", "", ""],
        ["the other done in the background", "(Done) Social Toolkit", "2", "", "1", ""],
        ["looked at again", "Social Toolkit", "2", "", "1", ""],
        ["a failure while the page is looked at", "Social Toolkit", "2", "", "1", "1"],
        ["the next one done in the background", "(Done) Social Toolkit", "2", "", "1", "2"],
        ["still in the background", "(Done) Social Toolkit", "2", "", "1", "2"],
        ["a start the app refuses: Paste at least one link (starting with https://).", "Social Toolkit", "2", "",
         "1", "2"],
    ]


@needs_node
def test_the_title_says_when_the_app_stopped_while_jobs_were_working():
    """Jobs that were working can't go on while the app has stopped: the title doesn't count them as working then
    (the header says how to start it again), and counts them again once it's back."""
    code = "\n".join([DOM4, js_function("h"), progress_code(), """
        async function main() {
          const log = [];
          const say = what => log.push([what, document.title]);
          select('transcripts');
          await begin([{ id: 'a', kind: 'transcript', status: 'queued' }, { id: 'b', kind: 'transcript', status: 'queued' }]);
          say('two working');
          online = false; drawProgress();
          say('the app stopped');
          online = true; drawProgress();
          say('it is back');
          jobEnded({ id: 'a', status: 'done' });
          jobEnded({ id: 'b', status: 'done' });
          online = false; drawProgress();
          say('it stopped with nothing working');
          return log;
        }"""])
    assert run_js(code, None) == [["two working", "(2 working) Social Toolkit"],
                                  ["the app stopped", "(App stopped) Social Toolkit"],
                                  ["it is back", "(2 working) Social Toolkit"],
                                  ["it stopped with nothing working", "Social Toolkit"]]
    # The title is drawn again when the app stops answering and when it answers again
    assert "if (changed) drawProgress();" in js_function("setOnline")
    assert "if (wasStopped) { backOnline(); drawProgress(); }" in js_function("loadStatus")


@needs_node
def test_a_badge_says_new_results_to_screen_readers():
    code = "\n".join([DOM4, js_function("h"), progress_code(), """
        async function main() {
          select('settings');
          const out = [];
          for (const n of [1, 2]) {
            await begin([{ id: 'j' + n, kind: 'download', status: 'queued' }]);
            jobEnded({ id: 'j' + n, status: 'done' });
            const b = PAGE['#tabbtn-download .tab-badge'];
            out.push([b.hidden, b.dataset.n, b.kids.map(k => [k.getAttribute('aria-hidden'), k.className, k.textContent])]);
          }
          return out;
        }"""])
    assert run_js(code, None) == [
        [False, "1", [["true", "", "1"], [None, "vh", " 1 new result"]]],
        [False, "2", [["true", "", "2"], [None, "vh", " 2 new results"]]],
    ]


def test_the_badge_never_changes_a_tabs_size():
    css = read("style.css")
    badge = css_rule(".tab-badge")
    # On the tab's top corner: inside the grey row of tabs (4 px of it around them; with its 2 px ring) and inside
    # its own tab, so not over the next one's corner
    for part in ("position: absolute", "top: -2px", "right: 0", "min-width: 18px", "height: 18px",
                 "box-shadow: 0 0 0 2px var(--surface-2)", "background: var(--accent-strong)", "color: #fff",
                 "pointer-events: none"):
        assert part in badge, part
    assert "padding: 4px;" in css_rule(".tabs")
    assert "position: relative" in css_rule(".tabs button")
    assert "top: 1px; right: auto; left: calc(50% + 5px);" in css_rule(".tab-badge", media_block("(max-width: 760px)"))
    # A wide window, where a tab is as wide as its name: a smaller badge, and the name moves over to make room for
    # it, as much as it gives on the other side (the tab keeps its size)
    wide, narrower = media_block("(min-width: 1051px)"), media_block("(min-width: 1051px) and (max-width: 1320px)")
    assert "min-width: 16px; height: 16px;" in css_rule(".tab-badge", wide)
    has_badge = ".tabs button:has(> .tab-badge:not([hidden]))"
    sides = lambda rule: [int(n) for n in re.findall(r"padding-(?:left|right): (\d+)px", rule)]
    assert sides(css_rule(".tabs button")) == [] and "padding: 6px 14px;" in css_rule(".tabs button")
    assert sum(sides(css_rule(has_badge, wide))) == 14 + 14 and sides(css_rule(has_badge, wide))[1] >= 16 + 2
    assert sum(sides(css_rule(has_badge, narrower))) == 11 + 11 and sides(css_rule(has_badge, narrower))[1] >= 16 + 2
    assert "padding-left: 11px; padding-right: 11px;" in css_rule(".tabs button", media_block("(max-width: 1320px)"))
    # White on the badge's blue: 4.5:1 at least in both modes
    for t in (tokens(False), tokens(True)):
        assert contrast("#ffffff", t["--accent-strong"]) >= 4.5


def test_only_jobs_this_page_starts_are_counted():
    js = read("app.js")
    assert js.count("api.post('/api/jobs'") == 1 and "api.post('/api/jobs'" in js_function("startJobs")
    assert js.count("await startJobs({") == 8  # the four forms (and hand-overs), and Try again on each kind
    poll = js_function("poll")
    assert "w.cb(j);\n          if (isFinal(j)) jobEnded(j);" in poll
    assert "w.cb(lost);\n          jobEnded(lost);" in poll
    assert "jobEnded({ id: previous, status: 'cancelled' });" in js_function("startAnalytics")
    for name in ("restore", "openEarlier", "addTranscriptCard", "addDescribeCard", "addDownloadCard"):
        assert "startJobs" not in js_function(name), name


# ---------------------------------------------------------------- E8 Ctrl+Enter

@needs_node
def test_ctrl_enter_starts_a_form_like_its_button():
    """Ctrl+Enter (⌘+Enter on a Mac) starts the form once, however long it is held. Enter alone starts nothing from
    Transcripts, Describe video or Download (a description can cost money): in their boxes of one line it does
    nothing, on a tick box it ticks it, and in a box of links it adds a line. On a menu it does what the browser
    does (in Windows it opens the menu), except on a Mac, where the browser would start the form: there it does
    nothing. Analytics' link box still starts on Enter (that costs nothing)."""
    code = "let MAC = false;\n" + js_function("formKeys") + """
        function main(cases) {
          return cases.map(([event, where]) => {
            const did = [];
            MAC = !!where.mac;
            const form = { id: where.form || 'describe-form',
              requestSubmit: where.old ? undefined : () => did.push('start'),
              querySelector: sel => ({ click: () => did.push('click ' + sel) }) };
            const target = { tagName: where.tag || 'TEXTAREA', type: where.type || 'textarea', click: () => did.push('tick') };
            formKeys({ key: 'Enter', ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false,
              keyCode: 13, repeat: false, ...event, target, currentTarget: form, preventDefault: () => did.push('preventDefault') });
            return did;
          });
        }"""
    links = {}
    write_in, tick = {"tag": "INPUT", "type": "text"}, {"tag": "INPUT", "type": "checkbox"}
    link, deep = {"tag": "INPUT", "type": "text", "form": "analytics-form"}, {**tick, "form": "analytics-form"}
    menu, button = {"tag": "SELECT", "type": "select-one"}, {"tag": "BUTTON", "type": "submit"}
    got = run_js(code, [
        [{"ctrlKey": True}, links],
        [{"metaKey": True}, links],
        [{"ctrlKey": True, "shiftKey": True}, links],
        [{}, links],  # Enter alone adds a line
        [{"ctrlKey": True, "altKey": True}, links],  # AltGr on some keyboards
        [{"ctrlKey": True, "isComposing": True}, links],  # an input method is putting a word together
        [{"ctrlKey": True, "keyCode": 229}, links],  # the same, from an older browser
        [{"ctrlKey": True, "key": "a"}, links],
        [{"ctrlKey": True}, {"old": True}],  # a browser without requestSubmit: the button itself
        [{"ctrlKey": True, "repeat": True}, links],  # held down: it started once, the repeats start nothing
        [{"repeat": True}, links],  # Enter held in the box of links: more lines
        [{}, write_in],  # "Write in": nothing starts
        [{"repeat": True}, write_in],
        [{}, tick],  # "Always transcribe with AI": ticked, nothing starts
        [{"shiftKey": True}, tick],
        [{"altKey": True}, tick],
        [{"repeat": True}, tick],  # held: ticked once
        [{"ctrlKey": True}, tick],  # Ctrl+Enter starts from anywhere in the form
        [{}, link],  # Analytics' link box: Enter starts the analysis, as before
        [{"repeat": True}, link],  # ...once
        [{}, deep],  # Deep scan: ticked, nothing starts
        [{}, menu],
        [{}, button],  # the button does what it does
        [{"repeat": True}, button],  # ...once
        # On a Mac: Enter on a menu (Detail, AI…) starts nothing; Analytics' menus as before; ⌘+Enter starts
        [{}, {**menu, "mac": True}],
        [{}, {**menu, "mac": True, "form": "transcript-form"}],
        [{}, {**menu, "mac": True, "form": "download-form"}],
        [{}, {**menu, "mac": True, "form": "analytics-form"}],
        [{"metaKey": True}, {**menu, "mac": True}],
        [{"repeat": True}, {**menu, "mac": True}],
        [{}, {**links, "mac": True}],  # a line, as anywhere
        [{}, {**write_in, "mac": True}],
    ])
    start, stop = ["preventDefault", "start"], ["preventDefault"]
    assert got == [start, start, start, [], [], [], [], [], ["preventDefault", 'click button[type="submit"]'],
                   stop, [], stop, stop, ["preventDefault", "tick"], ["preventDefault", "tick"], stop, stop, start,
                   [], stop, ["preventDefault", "tick"], [], [], stop,
                   stop, stop, stop, [], start, stop, [], stop]


@needs_node
def test_a_held_enter_never_presses_a_button_again():
    """One press of "Select them" or "Describe 5 selected" moves the keyboard to the button of the next step: the
    repeats of a held Enter would press that one too (transcripts or descriptions, which can cost money)."""
    guard = js_block("document.addEventListener('keydown', e => {", "\n  }, true);\n")
    code = """
        class Element {
          constructor(tag, parent = null) { this.tag = tag; this.parent = parent; }
          closest(sel) { for (let el = this; el; el = el.parent) if (el.tag === sel) return el; return null; }
        }
        let heard = null;
        const document = { addEventListener: (type, fn, capture) => { heard = { type, fn, capture }; } };
        """ + guard + """
        function main(cases) {
          const button = new Element('button'), inside = new Element('svg', button), box = new Element('textarea');
          const on = { button, inside, box, window: {} };
          return [heard.type, heard.capture, cases.map(([key, repeat, where]) => {
            let stopped = false;
            heard.fn({ key, repeat, target: on[where], preventDefault: () => { stopped = true; } });
            return stopped;
          })];
        }"""
    got = run_js(code, [["Enter", True, "button"], ["Enter", False, "button"], ["Enter", True, "inside"],
                        [" ", True, "button"], ["Enter", True, "box"], ["Enter", True, "window"]])
    # Seen first (before the button's own handlers), and only a repeated Enter on a button is stopped
    assert got == ["keydown", True, [True, False, True, False, False, False]]


def press_code() -> str:
    """The four forms' submit handlers and the press guard, on a page of plain objects. Each start stays on its way
    (a busy computer) until the check settles it: settle(true) for a start that worked, settle(false) for one the app
    said no to. A form started again by the page (requestSubmit) runs its handler, as the browser does."""
    handlers = [js_block(f"$('#{form}').addEventListener('submit', ", "\n  });\n") for form in FORMS.values()]
    return "\n".join([js_const("FORMS"), js_const("WAIT_FOR_UPLOADS"), js_const("waitForUploads"),
                      js_const("pressing"), js_const("SLIP_MS"), js_function("slip"), js_function("pressed"),
                      js_function("takeOut"), """
        let now = 100000;
        Date.now = () => now;
        const PAGE = {}, said = [], starts = [];
        const $ = sel => PAGE[sel] || (PAGE[sel] = { value: '', checked: false,
          addEventListener(type, fn) { this[type] = fn; }, requestSubmit() { this.submit({ preventDefault() {} }); } });
        const uploader = () => ({ count: () => 0, busy: () => false, left: () => 0, ready: () => [], mark: () => 0, clear() {} });
        const tUploader = uploader(), vUploader = uploader();
        const formError = (prefix, msg) => { if (msg) said.push(msg); };
        const answers = [];  // what settles each start on its way, the first one first
        const later = what => new Promise(resolve => { starts.push(what); answers.push(resolve); });
        const startTranscripts = text => later(text), startDownloads = text => later(text), startAnalysis = url => later(url);
        const startJobs = body => later(body.urls).then(ok => { if (!ok) throw new Error('Refused'); return { jobs: [] }; });
        const addDescribeCard = () => {}, remember = () => {};
        let posts = 50;  // one of Analytics' options
        const analyticsOptions = () => ({ limit: posts });
        """, *handlers, """
        const BOX = { t: '#t-urls', v: '#v-urls', d: '#d-urls', a: '#a-url' };
        const press = p => $(FORMS[p]).submit({ preventDefault() {} });
        const settle = async ok => { answers.shift()(ok); for (let i = 0; i < 10; i++) await null; };
        const link = id => `https://www.youtube.com/watch?v=${id.repeat(11)}`;
        """])


@needs_node
def test_a_second_press_straight_after_the_first_is_let_go():
    """A double-click, Enter pressed twice, a busy computer: a press while the form's start is still on its way, with
    the same in the form, starts nothing more, and an empty press just after a start that worked (the form was
    emptied) says nothing. Analytics keeps its link: pressed again straight after, with the same link and options, it
    starts nothing either. Later, or after a start the app refused, an empty press says what's missing."""
    code = press_code() + """
        async function main() {
          const out = [];
          for (const p of ['t', 'v', 'd', 'a']) {
            starts.length = 0; said.length = 0;
            $(BOX[p]).value = link('a');
            press(p);
            press(p);  // the first is still on its way
            const twice = starts.length;
            await settle(true);
            const kept = $(BOX[p]).value;  // emptied by the start; Analytics keeps its link
            press(p);  // straight after: a slip
            const slipped = [starts.length, said.length];
            $(BOX[p]).value = '';
            now += 1600;
            press(p);  // a while later: it says what's missing
            const later = [...said];
            said.length = 0;
            $(BOX[p]).value = link('b');
            press(p);
            await settle(false);  // the app said no: the form is as it was
            const refused = $(BOX[p]).value;
            $(BOX[p]).value = '';
            press(p);  // straight after a refusal: it says what's missing
            out.push([p, twice, kept, slipped, later, refused, said.filter(m => m !== 'Refused'), starts.length]);
          }
          return out;
        }"""
    a, b = "https://www.youtube.com/watch?v=" + "a" * 11, "https://www.youtube.com/watch?v=" + "b" * 11
    assert run_js(code, None) == [
        ["t", 1, "", [1, 0], ["Paste a link or choose a file"], b, ["Paste a link or choose a file"], 2],
        ["v", 1, "", [1, 0], ["Paste a link or choose a video file"], b, ["Paste a link or choose a video file"], 2],
        ["d", 1, "", [1, 0], ["Paste at least one link"], b, ["Paste at least one link"], 2],
        ["a", 1, a, [1, 0], ["Paste a link to analyze"], b, ["Paste a link to analyze"], 2],
    ]
    for prefix, form in FORMS.items():
        handler = js_block(f"$('#{form}').addEventListener('submit', ", "\n  });\n")
        assert handler.count("await pressed(") == 1 and handler.count(f"slip('{prefix}', ") == 1, form


@needs_node
def test_a_link_added_while_a_start_is_on_its_way_is_kept_and_a_press_for_it_starts_it_after():
    """A busy computer: links pasted while a start is on its way stay in the box (only what started goes), and a press
    for them isn't lost: once that start has worked, the form starts again with what's left. After a start the app
    said no to, nothing more starts (its red line says why) and the box keeps everything. In Analytics a press with
    another link, or the same link with other options, starts that one; the same again a while later starts too."""
    code = press_code() + """
        async function main() {
          const out = [];
          for (const p of ['t', 'v', 'd']) {
            starts.length = 0;
            now += 5000;
            const box = $(BOX[p]);
            box.value = link('a');
            press(p);
            box.value = link('a') + '\\n' + link('b') + '\\n';  // a link added while the first is on its way...
            press(p);  // ...and pressed: nothing more starts now
            const meanwhile = starts.length;
            await settle(true);  // the first worked: only its link goes, and the form starts again with the rest
            const then = [[...starts], box.value];
            await settle(true);
            const after = [starts.length, box.value];
            now += 5000;
            box.value = link('c');
            press(p);
            box.value = link('c') + '\\n' + link('d');
            press(p);
            await settle(false);  // the app said no: nothing more starts, the box keeps it all
            const refused = [starts.length, box.value];
            now += 5000;
            box.value = 'my notes\\n' + link('e');
            press(p);
            box.value = 'my notes\\n' + link('e') + '\\n' + link('f');  // added, not pressed
            await settle(true);
            out.push([p, meanwhile, then, after, refused, [starts.length, box.value]]);
          }
          // Analytics: another link pressed while the first is on its way starts once that one has worked
          starts.length = 0;
          now += 5000;
          $('#a-url').value = link('a');
          press('a');
          $('#a-url').value = link('b');
          press('a');
          const meanwhile = starts.length;
          await settle(true);
          const then = [...starts];
          await settle(true);
          press('a');  // the same link and options straight after: a slip
          const same = starts.length;
          posts = 100;
          press('a');  // other options: it starts
          await settle(true);
          const other = starts.length;
          now += 1600;
          press('a');  // the same a while later: it starts again
          await settle(true);
          out.push(['a', meanwhile, then, same, other, starts.length]);
          return out;
        }"""
    a, b, c, d, e, f = ("https://www.youtube.com/watch?v=" + x * 11 for x in "abcdef")
    expected = [meanwhile, then, after, refused, last] = [1, [[a, b], b], [2, ""], [3, f"{c}\n{d}"], [4, f"{f}"]]
    got = run_js(code, None)
    for p, row in zip("tvd", got[:3]):
        assert row == [p, *expected], p
    assert got[3] == ["a", 1, [a, b], 2, 3, 4]
    # A box with lines that aren't links (notes) keeps them when its links have started; only the started words go
    code = js_function("takeOut") + """
        function main(cases) { return cases.map(([now, started]) => { const box = { value: now }; takeOut(box, started); return box.value; }); }"""
    assert run_js(code, [[f"{a}\n{b}", f"{a}\n{b}"], [f"  {a}\n{b}\n\n", f"{a}\n{b}"], [f"{a}\n{b}\n{c}", f"{a}\n{b}"],
                         [f"{c}\n{a}\n{b}", f"{a}\n{b}"], [f"notes: {a} {c}", f"notes: {a}"], [f"{a}\n{a}", a],
                         [b, f"{a}\n{b}"]]) == ["", "", c, c, c, a, ""]


@needs_node
def test_ctrl_enter_is_on_the_four_forms_and_the_hint_says_which_keys():
    code = "\n".join([DOM4, js_const("FORMS"), js_const("MAC"), js_const("START_KEYS"), js_function("formKeys"),
                      js_block("for (const form of Object.values(FORMS)) {"),
                      js_block("for (const hint of $$('.start-hint')) {"), """
        function main() {
          return [MAC, START_KEYS, Object.values(FORMS).map(f => [f, ($(f).listeners.keydown || []).length,
              $(f).sub['button[type="submit"]'].getAttribute('aria-keyshortcuts')]),
            HINTS.map(h => [h.textContent, h.parentElement.sub['button[type="submit"]'].title])];
        }"""])
    for platform, mac in (("Win32", False), ("Linux x86_64", False), ("MacIntel", True), ("iPhone", True)):
        got = run_js(f"const navigator = {{ platform: {platform!r} }};\n" + code, None)
        keys = "⌘+Enter" if mac else "Ctrl+Enter"
        assert got[:2] == [mac, keys]
        assert got[2] == [[f"#{form}", 1, "Meta+Enter" if mac else "Control+Enter"] for form in FORMS.values()]
        assert got[3] == [[f"or press {keys}", f"Or press {keys}"]] * 3
    got = run_js("const navigator = { userAgentData: { platform: 'macOS' }, platform: '' };\n" + code, None)
    assert got[:2] == [True, "⌘+Enter"]
    js = read("app.js")
    assert js.count("addEventListener('keydown', formKeys)") == 1
    # Outside the four forms only a held Enter is stopped, on a button (see test_a_held_enter_never_presses_a_button_again)
    assert js.count("document.addEventListener('keydown'") == 1 and "window.addEventListener('keydown'" not in js
    assert "document.addEventListener('keydown', e => {\n    if (e.key === 'Enter' && e.repeat && " in js


def test_the_hint_shows_next_to_three_buttons_and_not_on_phones():
    tree = page()
    hints = tree.find_all(lambda e: "start-hint" in e.classes)
    assert [h.parent.parent.parent.attrs["id"] for h in hints] == [FORMS["t"], FORMS["v"], FORMS["d"]]  # not Analytics
    hint = css_rule(".start-hint")
    assert "color: var(--text-2)" in hint and "font-size: 13px" in hint and "white-space: nowrap" in hint
    assert any(".start-hint { display: none; }" in block for block in media_blocks("(max-width: 560px)"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.count("Ctrl+Enter") == 1 and "**⌘+Enter** on a Mac" in readme


# ---------------------------------------------------------------- forced colours and plain words

def test_forced_colours_keep_the_tab_shown_and_the_badges():
    forced = media_block("(forced-colors: active)")
    assert "border-bottom: 2px solid Highlight" in css_rule('.tabs button[aria-selected="true"]', forced)
    assert "border: 1px solid CanvasText" in css_rule(".tab-badge", forced)


def test_the_new_words_are_plain():
    js, html = read("app.js"), " ".join(read("index.html").split())
    for words in FIRST_TIME.values():
        assert words in html, words
    for said in ("`or press ${START_KEYS}`", "`Or press ${START_KEYS}`", "'⌘+Enter'", "'Ctrl+Enter'",
                 "` ${n} new result${n === 1 ? '' : 's'}`", "`(${working.size} working) ${TITLE}`",
                 "`(${failedHere ? `${failedHere} failed` : 'Done'}) ${TITLE}`", "const TITLE = 'Social Toolkit';",
                 "`(App stopped) ${TITLE}`"):
        assert said in js, said
    developer = re.compile(r"\b(IME|requestSubmit|keyCode|localStorage|API|JSON|job|jobs|poll|badge|tab-badge)\b")
    for words in [*FIRST_TIME.values(), "or press Ctrl+Enter", "or press ⌘+Enter", "1 new result", "2 new results",
                  "(3 working) Social Toolkit", "(Done) Social Toolkit", "(1 failed) Social Toolkit",
                  "(App stopped) Social Toolkit", "Wait for the files to finish uploading"]:
        assert not developer.search(words), words


# ---------------------------------------------------------------- a small page for the code above

DOM4 = r"""
class Node {}
class Text extends Node { constructor(t) { super(); this.data = String(t); } get textContent() { return this.data; } }
class El extends Node {
  constructor(tag) { super(); this.tag = tag; this.kids = []; this.attrs = {}; this.className = ''; this.listeners = {};
    this.hidden = false; this.dataset = {}; this.title = ''; this.tabIndex = 0; this.parent = null; this.sub = {}; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  fire(type, more = {}) { for (const fn of this.listeners[type] || []) fn({ currentTarget: this, target: this, ...more }); }
  // Where it is in the window (rect: set by a check; nothing set: not shown), and the keyboard
  getBoundingClientRect() { return this.rect || { top: 0, bottom: 0, left: 0, right: 0, height: 0 }; }
  focus(options) { document.activeElement = this; this.focusedWith = options || null; }
  // Selectors like 'textarea, input:not([type]), input[type="text"]'
  matches(sel) {
    return sel.split(',').some(one => {
      const [, tag, type, none] = /^\s*(\w+)(?:\[type="(\w+)"\]|(:not\(\[type\]\)))?\s*$/.exec(one) || [];
      return tag === this.tag && (type ? this.attrs.type === type : none ? !('type' in this.attrs) : true);
    });
  }
  append(...kids) {
    for (let k of kids) { if (typeof k === 'string') k = new Text(k); if (k instanceof El) k.parent = this; this.kids.push(k); }
  }
  replaceChildren(...kids) { this.replaced = (this.replaced || 0) + 1; this.kids = []; this.append(...kids); }
  get firstChild() { return this.kids[0] || null; }
  get parentElement() { return this.parent; }
  set textContent(v) { this.kids = [new Text(v)]; }
  get textContent() { return this.kids.map(k => k.textContent).join(''); }
  querySelector(sel) { return this.sub[sel] || null; }
  get classList() {
    const el = this, names = () => el.className.split(' ').filter(Boolean);
    const set = list => { el.className = [...new Set(list)].join(' '); };
    return { contains: c => names().includes(c), add: c => set([...names(), c]), remove: c => set(names().filter(x => x !== c)),
      toggle: (c, on = !names().includes(c)) => { set(on ? [...names(), c] : names().filter(x => x !== c)); return !!on; } };
  }
}
const document = {
  createElement: tag => new El(tag), createTextNode: t => new Text(t), title: '', hidden: false, listeners: {},
  activeElement: null, documentElement: null,
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
  fire(type) { for (const fn of this.listeners[type] || []) fn({}); },
};
const icon = name => { const el = new El('svg'); el.className = 'icon-' + name; return el; };
// The app's tabs and their panels; a form with its main button, and the hint in its last row
const TOOL_TABS = ['transcripts', 'describe', 'download', 'analytics', 'settings'];
const tabs = {}, panels = {};
for (const t of TOOL_TABS) {
  tabs[t] = new El('button'); tabs[t].dataset.tab = t;
  panels[t] = new El('section'); panels[t].id = 'tab-' + t;
}
const select = t => { for (const n of TOOL_TABS) tabs[n].setAttribute('aria-selected', String(n === t)); };
const PAGE = {};
const HINTS = [];
for (const f of ['#transcript-form', '#describe-form', '#download-form', '#analytics-form']) {
  const form = PAGE[f] = new El('form'), start = new El('button');
  form.sub['button[type="submit"]'] = start;
  if (f !== '#analytics-form') {
    const row = new El('div'), hint = new El('span');
    row.sub['button[type="submit"]'] = start;
    row.append(hint);
    HINTS.push(hint);
  }
}
const $ = sel => {
  if (sel === '.tabs [aria-selected="true"]') return Object.values(tabs).find(b => b.getAttribute('aria-selected') === 'true') || null;
  return PAGE[sel] || (PAGE[sel] = new El(sel));
};
const $$ = (sel, root) => (sel === '.tabs button' ? Object.values(tabs) : sel === 'main > .panel' ? Object.values(panels)
  : sel === '.start-hint' ? HINTS : []);
const requestAnimationFrame = fn => fn();
"""
