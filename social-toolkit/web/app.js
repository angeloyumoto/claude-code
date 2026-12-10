/* Social Toolkit front end. Plain JavaScript, no build step. Untrusted text always goes through textContent. */
'use strict';
(() => {
  // ------------------------------------------------------------------ helpers
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : String(v));
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  const SVGNS = 'http://www.w3.org/2000/svg';
  function svgEl(tag, attrs, text) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, String(v));
    if (text != null) el.textContent = text;
    return el;
  }

  const ICON_PATHS = {
    copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 10l5 5 5-5"/><path d="M12 15V3"/>',
    external: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6"/><path d="M10 14L21 3"/>',
    folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    alert: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    check: '<path d="M20 6L9 17l-5-5"/>',
    video: '<rect x="2" y="5" width="15" height="14" rx="2"/><path d="M17 10l5-3v10l-5-3z"/>',
    audio: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="M21 15l-5-5L5 21"/>',
    retry: '<path d="M1 4v6h6"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>',
    text: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h6"/>',
    chart: '<path d="M3 3v18h18"/><path d="M7 16v-5M12 16V8M17 16v-3"/>',
    circle: '<circle cx="12" cy="12" r="8"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    // Also drawn in index.html, with text, download and chart: the tabs, and the panels under empty results
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  };
  function icon(name) {
    const el = document.createElementNS(SVGNS, 'svg');
    el.setAttribute('viewBox', '0 0 24 24');
    el.setAttribute('fill', 'none');
    el.setAttribute('stroke', 'currentColor');
    el.setAttribute('stroke-width', '2');
    el.setAttribute('stroke-linecap', 'round');
    el.setAttribute('stroke-linejoin', 'round');
    el.setAttribute('aria-hidden', 'true');
    el.innerHTML = ICON_PATHS[name]; // constant, trusted markup
    return el;
  }
  const btn = (label, onclick, cls = 'btn small', iconName = null, attrs = {}) =>
    h('button', { type: 'button', class: cls, onclick, ...attrs }, iconName && icon(iconName), label);

  // Puts new content in el only when it differs from what's there: parts of the page are redrawn every few
  // seconds, and replacing a link or button that has the keyboard focus would take the focus away.
  function replaceKids(el, kids) {
    const next = h('div', null, kids);
    const same = el.childNodes.length === next.childNodes.length
      && [...el.childNodes].every((node, i) => node.isEqualNode(next.childNodes[i]));
    if (!same) el.replaceChildren(...next.childNodes);
  }

  // ------------------------------------------------------------------ formatting
  const nf = new Intl.NumberFormat();
  const cf = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });
  const isNum = v => typeof v === 'number' && Number.isFinite(v);
  const fmt = {
    int: n => (isNum(n) ? nf.format(Math.round(n)) : '–'),
    compact: n => (isNum(n) ? (Math.abs(n) < 10000 ? nf.format(Math.round(n)) : cf.format(n)) : '–'),
    small: n => (isNum(n) && Math.abs(n) < 10 ? nf.format(Math.round(n * 10) / 10) : fmt.compact(n)), // 2.5 stays 2.5
    pct: x => (isNum(x) ? (x * 100).toFixed(x < 0.1 ? 2 : 1) + '%' : '–'),
    x: x => (isNum(x) ? (x >= 10 ? Math.round(x) : x.toFixed(1)) + '×' : '–'),
    ratio: x => (isNum(x) ? x.toFixed(2) : '–'),
    days: d => (isNum(d) ? (d === 1 ? '1 day' : nf.format(d) + ' days') : '–'),
    dur(sec) {
      if (!isNum(sec)) return '–';
      sec = Math.round(sec);
      const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60), ss = sec % 60;
      return hh ? `${hh}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')}` : `${mm}:${String(ss).padStart(2, '0')}`;
    },
    date: (ts, approx) => (ts ? (approx ? '≈ ' : '') + new Date(ts * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '–'),
    month: ts => new Date(ts * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'short' }),
    bytes(n) {
      if (!isNum(n)) return '';
      const units = ['B', 'KB', 'MB', 'GB'];
      let i = 0;
      while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
      return (i < 2 ? Math.round(n) : n.toFixed(1)) + ' ' + units[i];
    },
    value(v, type, compact = false) {
      switch (type) {
        case 'pct': return fmt.pct(v);
        case 'x': return fmt.x(v);
        case 'dur': return fmt.dur(v);
        case 'days': return fmt.days(v);
        case 'ratio': return fmt.ratio(v);
        default: return compact ? fmt.compact(v) : fmt.int(v);
      }
    },
  };

  const PLATFORMS = [
    [/(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$/, 'youtube', 'YouTube'],
    [/(^|\.)tiktok\.com$/, 'tiktok', 'TikTok'],
    [/(^|\.)(instagram\.com|instagr\.am)$/, 'instagram', 'Instagram'],
    [/(^|\.)(reddit\.com|redd\.it)$/, 'reddit', 'Reddit'],
    [/(^|\.)(facebook\.com|fb\.watch|fb\.com)$/, 'facebook', 'Facebook'],
    [/(^|\.)(x\.com|twitter\.com)$/, 'x', 'X / Twitter'],
  ];
  function platformOf(url) {
    let host = '';
    try { host = new URL(url).hostname.toLowerCase(); } catch { /* not a URL */ }
    for (const [re, key, name] of PLATFORMS) if (re.test(host)) return { key, name };
    return { key: 'other', name: 'Web' };
  }
  const platformTag = (key, name) => h('span', null, h('i', { class: 'platform-dot p-' + (key || 'other') }), name);
  // The sites whose channels and profiles Analytics can list (analytics.py): not Facebook pages or X profiles
  const ANALYTICS_SITES = ['youtube', 'tiktok', 'instagram', 'reddit'];

  function img(src, cls) {
    if (!src) return null;
    const el = h('img', { class: cls, src, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' });
    el.addEventListener('error', () => {
      if (!el.dataset.proxied) { el.dataset.proxied = '1'; el.src = '/api/thumb?url=' + encodeURIComponent(src); }
      else el.style.visibility = 'hidden';
    });
    return el;
  }

  function youtubeId(url) {
    const m = String(url).match(/(?:v=|youtu\.be\/|shorts\/|live\/|embed\/)([A-Za-z0-9_-]{11})/);
    return m ? m[1] : null;
  }
  /* Which video a link is about, to find the same video in another form of its link: on YouTube its id (watch?v=,
     youtu.be, Shorts, the phone site); elsewhere the link without its #part and a last /, and on the sites whose
     links carry only sharing details after the ? (TikTok, Instagram, Reddit, X) without those either. */
  function videoKey(url) {
    const site = platformOf(url).key;
    const id = site === 'youtube' && youtubeId(url);
    if (id) return 'youtube ' + id;
    let u;
    try { u = new URL(url); } catch { return String(url); }
    const query = ['tiktok', 'instagram', 'reddit', 'x'].includes(site) ? '' : u.search;
    return u.hostname.toLowerCase().replace(/^(www|m|mobile|old|new)\./, '') + u.pathname.replace(/\/+$/, '') + query;
  }

  // The links in a box of text, the way the app reads them (platforms.py split_urls and normalize_url): each one once,
  // with https:// added when it's missing and the punctuation after a link left off.
  const LINK_RE = /(?:https?:\/\/|www\.)[^\s<>"']+|(?:youtu\.be|(?:m\.|music\.)?youtube\.com|(?:vm\.|vt\.)?tiktok\.com|instagram\.com|(?:old\.|new\.)?reddit\.com|redd\.it|v\.redd\.it|facebook\.com|fb\.watch|x\.com|twitter\.com)\/[^\s<>"']*/gi;
  function normalizeLink(raw) {
    const url = String(raw || '').trim().replace(/^[<>"']+|[<>"']+$/g, '').replace(/[.,;:!)\]}>'"]+$/, '');
    return !url ? '' : /^[a-z][a-z0-9+.-]*:\/\//i.test(url) ? url : 'https://' + url;
  }
  const linksIn = text => [...new Set((String(text || '').match(LINK_RE) || []).map(normalizeLink).filter(Boolean))];

  // ------------------------------------------------------------------ API
  async function call(method, path, body, isForm = false) {
    const opts = { method, headers: {} };
    if (method !== 'GET') opts.headers['X-Toolkit'] = '1';
    if (body !== undefined) {
      if (isForm) opts.body = body;
      else { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    }
    let r;
    try { r = await fetch(path, opts); }
    catch {
      const stopped = new Error(stoppedHelp()); // nothing answered: the black window was closed
      stopped.offline = true;
      throw stopped;
    }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const refused = new Error(typeof data.detail === 'string' ? data.detail : `Error ${r.status}`);
      refused.status = r.status;
      throw refused;
    }
    return data;
  }
  const api = {
    get: p => call('GET', p),
    post: (p, b) => call('POST', p, b ?? {}),
    del: p => call('DELETE', p),
    upload: (p, form) => call('POST', p, form, true),
  };

  /* A message at the bottom of the window. A confirmation ("Copied to clipboard") goes by itself after 2.4 s; one
     that says something went wrong (toastError) stays 7 s, and a click closes it. */
  function toast(msg, ms = 2400, error = false) {
    const t = $('#toast');
    t.replaceChildren(...fileSafe(String(msg)));
    t.classList.toggle('error', error);
    t.classList.add('show');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.remove('show'), ms);
  }
  const toastError = (msg, ms = 7000) => toast(msg, ms, true);
  $('#toast').addEventListener('click', e => {
    if (!e.currentTarget.classList.contains('error')) return;
    clearTimeout(toast.timer);
    e.currentTarget.classList.remove('show');
  });

  /* Every scroll the page makes goes through here: smooth, unless the computer asks for less motion (then it jumps).
     target: an element, 'top' for the top of the page, or how far down the page to go (in px). smooth: false for a
     jump that is never animated. */
  function scrollPage(target, { block = 'start', smooth = true } = {}) {
    const less = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    const behavior = smooth && !less ? 'smooth' : 'auto';
    if (target === 'top') window.scrollTo({ top: 0, behavior });
    else if (typeof target === 'number') window.scrollTo({ top: Math.max(0, target), behavior });
    else target.scrollIntoView({ block, behavior });
  }

  /* Why a press of a form's main button (or Ctrl+Enter) started nothing: in red under the button, with an alert icon,
     read out by screen readers at once, and brought into sight (see inSight). While it shows, the form's main box is
     marked as wrong for screen readers and described by it (tie: false when nothing is wrong in the box, as when the
     line only says to wait for the files). It stays until the form is changed (typed in, an option picked, a file
     chosen or removed, links added from Analytics) or the next start from it works. prefix: t, v, d or a
     (Transcripts, Describe video, Download, Analytics). No message: the line goes. empty: the press found nothing to
     start, so the box may get the keyboard. keys: the button that gets the keyboard (after a hand-over from
     Analytics that the app said no to, the form's main button, next to the line). */
  const FORMS = { t: '#transcript-form', v: '#describe-form', d: '#download-form', a: '#analytics-form' };
  const BOXES = { t: '#t-urls', v: '#v-urls', d: '#d-urls', a: '#a-url' };
  const WAIT_FOR_UPLOADS = ['Wait for the file to finish uploading', 'Wait for the files to finish uploading'];
  // A press while files are still uploading: "the file" when only one is still on its way
  const waitForUploads = uploader => WAIT_FOR_UPLOADS[uploader.left() === 1 ? 0 : 1];
  function formError(prefix, msg = '', { empty = false, tie = true, keys = null } = {}) {
    const line = $(`#${prefix}-error`), box = $(BOXES[prefix]);
    if (!line) return;
    if (!msg) {
      if (!line.firstChild) return;
      line.replaceChildren();
      tieToLine(box, line, false);
      return;
    }
    line.replaceChildren(icon('alert'), h('span', null, ...fileSafe(String(msg)))); // "Start-Windows" on one line
    tieToLine(box, line, tie);
    inSight(line, empty ? box : null, keys);
  }
  // The box is "invalid" for screen readers, and described by the line, while the line shows (Analytics' box keeps
  // the site line that describes it too)
  function tieToLine(box, line, on) {
    if (!box) return;
    const ids = (box.getAttribute('aria-describedby') || '').split(/\s+/).filter(id => id && id !== line.id);
    if (on) ids.push(line.id);
    if (ids.length) box.setAttribute('aria-describedby', ids.join(' '));
    else box.removeAttribute('aria-describedby');
    if (on) box.setAttribute('aria-invalid', 'true');
    else box.removeAttribute('aria-invalid');
  }
  /* The line in sight, so a press never seems to do nothing: in a narrow window it can be below the bottom edge (the
     button ends a tall form), and after a hand-over from Analytics above the top. box (an empty press): the box gets
     the keyboard too when it fits in the window with the line (and with its name above it: see style.css), and both
     are brought into sight. In a phone the box is far above the button: the line comes first, and the keyboard stays
     where it was, unless that's the box and it would end up under the top bar (a short window, or zoomed in): then it
     goes to the form's main button, over the line. keys: that button gets the keyboard, and shows with the line
     (not under the top bar). */
  function inSight(line, box = null, keys = null) {
    const l = line.getBoundingClientRect();
    if (!l.height) return; // its tab isn't shown
    const bar = $('.topbar').getBoundingClientRect().bottom;
    const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || bar;
    const end = window.innerHeight;
    if (keys) {
      if (keys.getBoundingClientRect().top < bar) scrollPage(keys); // the line is just under it
      else if (l.bottom > end) scrollPage(line, { block: 'end' });
      keys.focus({ preventScroll: true });
      return;
    }
    const b = box && box.getBoundingClientRect();
    const top = b && b.top - (parseFloat(getComputedStyle(box).scrollMarginTop) || 0); // the box's name too
    const both = !!b && l.bottom - top <= end - pad - 8;
    if (both && document.activeElement !== box) box.focus({ preventScroll: true });
    if (both && top < bar) scrollPage(box);
    else if (l.top < bar || l.bottom > end) {
      // how far the page goes (it can't go past its end), and where that leaves the box: worked out first, as with
      // less motion on the page jumps at once
      const down = Math.min(l.bottom - (end - 8), document.documentElement.scrollHeight - end - window.scrollY);
      const lost = !!b && document.activeElement === box && b.bottom - down < bar + 24;
      scrollPage(line, { block: 'end' });
      if (lost) box.form.querySelector('button[type="submit"]').focus({ preventScroll: true });
    }
  }
  const TEXT_BOXES = 'textarea, input:not([type]), input[type="text"], input[type="url"], input[type="search"]';
  for (const [prefix, form] of Object.entries(FORMS)) {
    // Typed in, an option picked, a box ticked: the line goes. A box of text also says "change" when the keyboard
    // leaves it after it was typed in, which isn't a change since the line came: that one doesn't count.
    $(form).addEventListener('input', () => formError(prefix));
    $(form).addEventListener('change', e => { if (!e.target.matches(TEXT_BOXES)) formError(prefix); });
  }
  // The files of a form are all uploaded (or failed): "Wait for the files to finish uploading" is out of date
  function uploadsSettled(prefix) {
    const line = $(`#${prefix}-error`);
    if (line && WAIT_FOR_UPLOADS.includes(line.textContent)) formError(prefix);
  }

  /* A second press of a form's main button straight after the first is a slip (a double-click, Enter pressed twice):
     while the first start is still on its way (a busy computer) it would start the same links again, and just after a
     start that worked it finds the form emptied and would say to paste a link (or, in Analytics, which keeps its
     link, start the same analysis again). Such a press is let go without a word. A press while a start is on its way
     with something else in the form (a link added to it) isn't lost: once that start has worked, the form starts
     again with what's left in it. pressing[prefix]: whether a start from that form is on its way, what it's of,
     whether a press with something else waits for it, and when the last start worked. */
  const pressing = Object.fromEntries(Object.keys(FORMS).map(p => [p, { busy: false, what: null, again: false, at: 0 }]));
  const SLIP_MS = 1500;
  // what: what the form would start now (its links, files and options, as text); empty: it has nothing to start
  function slip(prefix, what, empty) {
    const p = pressing[prefix];
    if (p.busy) {
      if (!empty && what !== p.what) p.again = true;
      return true;
    }
    return Date.now() - p.at < SLIP_MS && (empty || what === p.what);
  }
  // A start from the form's button: run gives true when it worked (and has taken what started out of the form)
  async function pressed(prefix, what, run) {
    const p = pressing[prefix];
    Object.assign(p, { busy: true, what, again: false });
    let ok = false;
    try {
      ok = await run();
      if (ok) p.at = Date.now();
      return ok;
    } finally {
      // The press that waited starts now; not after a start the app said no to (its red line says why)
      const again = p.again && ok;
      p.busy = false;
      p.again = false;
      if (again) {
        const form = $(FORMS[prefix]);
        if (form.requestSubmit) form.requestSubmit();
        else form.querySelector('button[type="submit"]').click(); // an older browser: the button itself
      }
    }
  }
  /* After a start: the box keeps only what was put in it while the start was on its way (a link added), without
     what started. started: the box's text when it was pressed. */
  function takeOut(box, started) {
    if (box.value.trim() === started) { box.value = ''; return; }
    const left = new Map(); // each word of what started, and how many times it's still to take out
    for (const word of started.split(/\s+/)) if (word) left.set(word, (left.get(word) || 0) + 1);
    box.value = box.value.split('\n').map(row => row.split(/(\s+)/).filter(part => {
      if (!left.get(part)) return true;
      left.set(part, left.get(part) - 1);
      return false;
    }).join('').trim()).filter(Boolean).join('\n');
  }

  /* Keys in those forms. Ctrl+Enter (⌘+Enter on a Mac) starts the form, as its main button does, with the same checks;
     not while an input method is still putting a word together (Chinese, Japanese, Korean…): that Enter picks the word.
     Enter alone in a box or on a tick box of Transcripts, Describe video or Download (Write in, Always transcribe with
     AI…) starts nothing: a description can cost money, so those start from their button or Ctrl+Enter only. On a Mac
     that goes for their menus too (Detail, AI…), where the browser would start the form on Enter (in Windows it opens
     the menu). Enter on a tick box ticks it, in Analytics too, whose link box still starts on Enter (that costs
     nothing). A key held down repeats: a repeat never starts the form again (Enter held in a box of links still adds
     lines). The hint next to the button (and its tooltip) says which keys; phones don't show it. */
  const MAC = /mac|iphone|ipad|ipod/i.test((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || '');
  const START_KEYS = MAC ? '⌘+Enter' : 'Ctrl+Enter';
  function formKeys(e) {
    if (e.key !== 'Enter' || e.isComposing || e.keyCode === 229) return;
    const form = e.currentTarget, el = e.target;
    const start = (e.ctrlKey || e.metaKey) && !e.altKey;
    if (e.repeat) { if (start || el.tagName !== 'TEXTAREA') e.preventDefault(); return; }
    if (start) {
      e.preventDefault();
      if (form.requestSubmit) form.requestSubmit();
      else form.querySelector('button[type="submit"]').click(); // an older browser: the button itself
    } else if (el.type === 'checkbox') {
      e.preventDefault();
      if (!e.ctrlKey && !e.metaKey && !e.altKey) el.click();
    } else if (form.id !== 'analytics-form' && (el.tagName === 'INPUT' || (el.tagName === 'SELECT' && MAC))) e.preventDefault();
  }
  for (const form of Object.values(FORMS)) {
    $(form).addEventListener('keydown', formKeys);
    $(form).querySelector('button[type="submit"]').setAttribute('aria-keyshortcuts', MAC ? 'Meta+Enter' : 'Control+Enter');
  }
  /* A repeated Enter (the key held down) never presses a button. One press of "Select them" or "Describe 5 selected"
     moves the keyboard to the button of the next step, and the repeats would press that one too: transcripts or
     descriptions, which can cost money, started without being asked for. */
  document.addEventListener('keydown', e => {
    if (e.key === 'Enter' && e.repeat && e.target instanceof Element && e.target.closest('button')) e.preventDefault();
  }, true);
  for (const hint of $$('.start-hint')) {
    hint.textContent = `or press ${START_KEYS}`;
    hint.parentElement.querySelector('button[type="submit"]').title = `Or press ${START_KEYS}`;
  }

  async function copyText(text, message = 'Copied to clipboard', error = false) {
    try { await navigator.clipboard.writeText(text); }
    catch {
      const ta = h('textarea', { style: 'position:fixed;opacity:0' });
      ta.value = text;
      document.body.append(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    toast(message, error ? 7000 : 2400, error);
  }

  function saveFile(name, text, type = 'text/plain') {
    const url = URL.createObjectURL(new Blob([text], { type: type + ';charset=utf-8' }));
    const a = h('a', { href: url, download: name });
    document.body.append(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1500);
  }
  const safeName = s => (String(s || 'file').replace(/[\\/:*?"<>|\r\n\t]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 80) || 'file');

  // ------------------------------------------------------------------ background jobs
  const watched = new Map(); // job id -> { cb, job: the last state seen }
  const isFinal = j => ['done', 'error', 'cancelled'].includes(j.status);
  const MAX_LINKS = 50; // links per request (server.py MAX_URLS)
  const MAX_DESCRIBE = 10; // videos per Describe request (server.py MAX_DESCRIBE)
  const POLL_CHUNK = 200; // ids per status request (server.py MAX_POLL_IDS)

  function watch(job, cb) {
    cb(job);
    if (!isFinal(job)) watched.set(job.id, { cb, job });
  }

  let polling = false;
  async function poll() {
    if (polling || !watched.size) return; // a slow answer must not overlap the next one
    polling = true;
    try {
      const ids = [...watched.keys()];
      for (let i = 0; i < ids.length; i += POLL_CHUNK) {
        const asked = ids.slice(i, i + POLL_CHUNK);
        const { jobs } = await api.get('/api/jobs?ids=' + asked.join(','));
        setOnline(true);
        const seen = new Set();
        for (const j of jobs) {
          seen.add(j.id);
          const w = watched.get(j.id);
          if (!w) continue;
          w.job = j;
          if (isFinal(j)) watched.delete(j.id);
          w.cb(j);
          if (isFinal(j)) jobEnded(j);
        }
        // Only ids this answer was asked about; jobs added while it was on its way are checked next time.
        for (const id of asked) {
          const w = watched.get(id);
          if (seen.has(id) || !w) continue;
          watched.delete(id);
          // Keep the link and file, so the card still says what failed and "Try again" can run it.
          const lost = { ...w.job, status: 'error', result: null, error: 'This task was lost because the app was restarted.', hint: 'Run it again.' };
          w.cb(lost);
          jobEnded(lost);
        }
      }
    } catch { setOnline(false); }
    finally { polling = false; }
  }
  setInterval(poll, 900);

  /* Progress outside the page: the window's title says how many jobs are working ("(3 working) Social Toolkit"), and
     when the last one ends while the page is in the background, "(Done)" or "(1 failed)" until the page is looked at
     again. A tab of the app gets a count of the results that came in there while another tab was shown, until it is
     opened. Only jobs this page started count (its forms, the hand-overs between tabs, Try again), while they run:
     not results brought back at start-up, nor cards opened from an Earlier list. */
  const TITLE = 'Social Toolkit';
  const TAB_OF = { transcript: 'transcripts', describe: 'describe', download: 'download', analytics: 'analytics' };
  const working = new Map(); // job id -> the tab its result shows in
  const newResults = { transcripts: 0, describe: 0, download: 0, analytics: 0 };
  let failedHere = 0; // jobs that failed since the title last said just "Social Toolkit" (a cancelled one hasn't)
  let endedUnseen = false; // the last job ended while the page was in the background
  const shownTab = () => { const b = $('.tabs [aria-selected="true"]'); return b ? b.dataset.tab : null; };

  // Every job this page starts goes through here (Try again too), so it counts while it runs.
  async function startJobs(body) {
    const answer = await api.post('/api/jobs', body);
    for (const j of answer.jobs || []) if (j && TAB_OF[j.kind] && !isFinal(j)) working.set(j.id, TAB_OF[j.kind]);
    if (working.size && endedUnseen) { endedUnseen = false; failedHere = 0; }
    drawProgress();
    return answer;
  }
  // A counted job ended (or was dropped: cancelled = it doesn't count as failed, nor as a new result)
  function jobEnded(job) {
    const tab = working.get(job.id);
    if (!tab) return;
    working.delete(job.id);
    if (job.status === 'error') failedHere++;
    if (job.status !== 'cancelled' && shownTab() !== tab) newResults[tab]++;
    if (!working.size) {
      endedUnseen = document.hidden;
      if (!endedUnseen) failedHere = 0;
    }
    drawProgress();
  }
  // While the app has stopped, jobs that were working can't go on: the title says so (the header says how to restart)
  function drawProgress() {
    document.title = working.size ? (online ? `(${working.size} working) ${TITLE}` : `(App stopped) ${TITLE}`)
      : endedUnseen ? `(${failedHere ? `${failedHere} failed` : 'Done'}) ${TITLE}` : TITLE;
    for (const [tab, n] of Object.entries(newResults)) {
      const badge = $(`#tabbtn-${tab} .tab-badge`);
      if (!badge || badge.dataset.n === String(n)) continue;
      badge.dataset.n = String(n);
      badge.hidden = !n;
      // The number shows; screen readers get "2 new results" after the tab's name
      badge.replaceChildren(...(n ? [h('span', { 'aria-hidden': 'true', text: String(n) }),
        h('span', { class: 'vh', text: ` ${n} new result${n === 1 ? '' : 's'}` })] : []));
    }
  }
  // Looked at again: the title says just "Social Toolkit" (the count stays while jobs still run)
  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !endedUnseen) return;
    endedUnseen = false;
    failedHere = 0;
    drawProgress();
  });

  const cancelJob = id => api.post(`/api/jobs/${id}/cancel`).catch(err => toastError(err.message));

  /* The results the page brings back when it's opened again (a reload, or a new tab: starting the app again opens
     one): [{ id, kind, options, url, facts, saved, run }], in localStorage, which every tab of the app shares. Each
     change reads the list as it is at that moment and writes it back at once, so two open tabs don't undo each other's
     changes.
     facts: what Analytics knew about a transcript's post (see factsLine), so a reload keeps it.
     saved, run: a finished transcript or description, which the app saved (Earlier transcripts and descriptions), and
     which start of the app made it (STATUS.run_id): see restore. */
  const STORE = 'social-toolkit-jobs';
  const MAX_REMEMBERED = 200; // the app keeps its last 300 jobs, and says how 200 are doing in one answer
  function readStore(store) {
    try {
      const list = JSON.parse(store.getItem(STORE) || '[]');
      return Array.isArray(list) ? list.filter(x => x && typeof x.id === 'string') : [];
    } catch { return []; }
  }
  const remembered = () => readStore(localStorage);
  function keepList(list) {
    try { localStorage.setItem(STORE, JSON.stringify(list.slice(-MAX_REMEMBERED))); } catch { /* full, or turned off */ }
  }
  /* Two tabs that change the list within a few milliseconds of each other (a browser opening both again at once) each
     read it before the other's change reached them, and the second write would undo the first. So a tab keeps its own
     changes for a few seconds, and when another tab writes the list meanwhile without one of them, it makes it again.
     Once another tab's write has it, that tab has seen it: what it writes later is meant (a card it removed stays
     removed). Two tabs that keep disagreeing about one result stop after a few tries. */
  const CHANGES_KEPT_MS = 5000;
  const myChanges = new Map(); // id -> { item: what the list holds for it (null: nothing), add, until, tries }
  // add: the item goes back in the list when it's missing (else only its saved mark is put back)
  function keepChanges(changes, add = true) {
    const until = Date.now() + CHANGES_KEPT_MS;
    for (const [id, item] of changes) myChanges.set(id, { item, add, until, tries: 0 });
  }
  function redoChanges() {
    const now = Date.now();
    const list = remembered();
    let redone = false;
    for (const [id, c] of myChanges) {
      const at = list.findIndex(x => x.id === id);
      const has = !c.item ? at < 0 : at >= 0 && (!c.item.saved || !!list[at].saved);
      // seen by the tab that wrote, too late or tried enough; a saved mark on a result that's gone; one analysis at
      // a time (the one there stays)
      if (has || c.until < now || c.tries >= 3 || (c.item && at < 0 && (!c.add
        || (c.item.kind === 'analytics' && list.some(x => x.kind === 'analytics'))))) {
        myChanges.delete(id);
        continue;
      }
      c.tries++;
      redone = true;
      if (!c.item) list.splice(at, 1);
      else if (at >= 0) list[at] = { ...list[at], saved: true, run: c.item.run };
      else list.push(c.item);
    }
    if (redone) keepList(list);
  }
  // Another tab wrote the list (or cleared what the site keeps)
  function storageChanged(e) {
    if ((e.key === STORE || e.key === null) && (!e.storageArea || e.storageArea === localStorage)) redoChanges();
  }
  window.addEventListener('storage', storageChanged);
  // instead: the id of a result this one replaces where it stands (Redo with AI), so a reload keeps the order
  function remember(id, kind, options, url, facts = null, instead = null) {
    const item = facts ? { id, kind, options, url, facts } : { id, kind, options, url };
    const before = remembered();
    const list = before.filter(x => x.id !== id && (kind !== 'analytics' || x.kind !== 'analytics'));
    const at = instead ? list.findIndex(x => x.id === instead) : -1;
    if (at >= 0) list.splice(at, 1, item);
    else list.push(item);
    keepList(list);
    const kept = new Set(list.map(x => x.id));
    keepChanges([[id, item], ...before.filter(x => !kept.has(x.id)).map(x => [x.id, null])]);
  }
  function forget(id) {
    keepList(remembered().filter(x => x.id !== id));
    keepChanges([[id, null]]);
  }
  // A finished transcript or description, which the app saved: if it's gone the next time the page is opened, the
  // note says where to find it (restore)
  function markSaved(id) {
    const list = remembered();
    const at = list.findIndex(x => x.id === id);
    if (at < 0 || list[at].saved) return;
    list[at] = { ...list[at], saved: true, run: (STATUS && STATUS.run_id) || null };
    keepList(list);
    keepChanges([[id, list[at]]], false);
  }
  // The version before kept the list in each tab's sessionStorage: a page open while the app was updated moves its
  // list over once, so it loses nothing.
  (function moveOldList() {
    let old;
    try { old = readStore(sessionStorage); sessionStorage.removeItem(STORE); } catch { return; }
    if (!old.length) return;
    const list = remembered();
    const ids = new Set(list.map(x => x.id));
    const analysis = list.some(x => x.kind === 'analytics'); // one analysis at a time
    const moved = old.filter(x => !ids.has(x.id) && !(analysis && x.kind === 'analytics'));
    keepList([...list, ...moved]);
    keepChanges(moved.map(x => [x.id, x]));
  })();

  function updateProgress(container, job, onCancel) {
    let p = container.querySelector(':scope > .progress');
    if (!p) {
      p = h('div', { class: 'progress' },
        h('div', { class: 'bar' }, h('i')),
        h('div', { class: 'stage' }, h('span', { class: 'grow' }), onCancel && btn('Cancel', onCancel, 'btn small ghost')));
      container.append(p);
    }
    const bar = $('.bar', p);
    bar.classList.toggle('indeterminate', job.progress == null);
    bar.firstChild.style.width = job.progress == null ? '' : Math.max(2, job.progress * 100) + '%';
    $('.stage .grow', p).textContent = job.status === 'queued' ? 'Waiting in line…' : (job.stage || 'Working…');
  }

  function errorBox(job, { onRetry, onRemove } = {}) {
    const cancelled = job.status === 'cancelled';
    const fix = !cancelled && settingsTarget(job.error, job.hint); // they send the user to Settings: a button takes them
    // A channel or profile link where one video was needed: its hint says to use the Analytics tab, and a button opens
    // the link there (on the sites whose profiles Analytics lists: not a Facebook page or an X profile)
    const toAnalytics = !cancelled && job.kind !== 'analytics' && !job.upload_id && !!job.url && /Analytics tab/.test(job.hint || '')
      && ANALYTICS_SITES.includes(platformOf(job.url).key);
    return h('div', { class: 'error-box' },
      h('div', { class: 'title' }, icon('alert'), h('span', null, ...fileSafe(cancelled ? 'Cancelled' : (job.error || 'Something went wrong')))),
      job.hint && h('div', { class: 'hint' }, ...fileSafe(job.hint)),
      h('div', { class: 'btn-row' },
        toAnalytics && btn('Open in Analytics', () => sendLinks('analytics', [job.url]), 'btn small', 'chart'),
        onRetry && btn('Try again', onRetry, 'btn small', 'retry'),
        fix && fixButton(fix, 'btn small'),
        !cancelled && job.error && btn('Copy error', () => copyText(`${job.error}\n${job.hint || ''}\n${job.url || ''}`), 'btn small ghost'),
        onRemove && btn('Remove', onRemove, 'btn small ghost')));
  }

  // One line of a result's notes. A note that sends the user to Settings ends with a button that opens the right card.
  function noteItem(text) {
    const fix = settingsTarget(text);
    return h('li', null, ...fileSafe(text), fix && fixButton(fix, 'btn small ghost note-btn'));
  }

  /* The button to the fix a hint names: "Open Settings", or "Set up Groq" when the fix is a Groq key and Groq isn't
     picked for transcripts yet (its key box only shows once it is picked, so the button picks it). */
  function fixButton(fix, cls) {
    if (fix.focus === '#s-groq-key' && transcribeEngine() !== 'groq') return btn('Set up Groq', setUpGroq, cls);
    return btn('Open Settings', () => goToSetting(fix), cls);
  }

  function linkHeader(url, isFile = false) {
    if (isFile) {
      return h('div', { class: 'result-top' },
        h('div', { class: 'result-title' },
          h('div', { class: 'meta' }, platformTag('other', 'Your file')),
          h('h3', { text: url })));
    }
    const p = platformOf(url);
    return h('div', { class: 'result-top' },
      h('div', { class: 'result-title' },
        h('div', { class: 'meta' }, platformTag(p.key, p.name)),
        h('h3', null, h('a', { href: url, target: '_blank', rel: 'noopener noreferrer', text: url }))));
  }

  // ------------------------------------------------------------------ files from this computer
  const MEDIA_EXT = /\.(mp4|m4v|mov|mkv|webm|avi|wmv|flv|mpe?g|ts|mts|m2ts|3gp|ogv|mp3|m4a|wav|ogg|oga|opus|flac|aac|wma|aiff?)$/i;
  const AUDIO_EXT = /\.(mp3|m4a|wav|ogg|oga|opus|flac|aac|wma|aiff?)$/i;

  // Keeps the browser from opening a file that is dropped outside a drop area (that would leave the app).
  const dragHasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
  window.addEventListener('dragover', e => {
    if (dragHasFiles(e) && !e.defaultPrevented) { e.preventDefault(); e.dataTransfer.dropEffect = 'none'; }
  });
  window.addEventListener('drop', e => { if (dragHasFiles(e)) e.preventDefault(); });

  /* A file picker with drag and drop. Each chosen file is sent to the app right away (one at a time, with
     progress), so pressing the main button only has to name the saved files. */
  function makeUploader(prefix, { videoOnly = false, max = 50, onChange = () => {} } = {}) {
    const input = $(`#${prefix}-file`), zone = $(`#${prefix}-drop`), list = $(`#${prefix}-chosen`);
    const form = zone.closest('form');
    const items = [];
    let active = null;
    let chosen = 0; // how many files were chosen so far: each one's number (see mark)

    $(`#${prefix}-pick`).addEventListener('click', () => input.click());
    input.addEventListener('change', () => { add([...input.files]); input.value = ''; });
    let depth = 0;
    const hasFiles = dragHasFiles;
    form.addEventListener('dragenter', e => { if (hasFiles(e)) { depth++; zone.classList.add('over'); } });
    form.addEventListener('dragleave', e => { if (hasFiles(e) && --depth <= 0) { depth = 0; zone.classList.remove('over'); } });
    form.addEventListener('dragover', e => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
    form.addEventListener('drop', e => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      zone.classList.remove('over');
      add([...e.dataTransfer.files]);
    });

    function accepts(file) {
      const type = file.type || '';
      if (videoOnly) return type.startsWith('video/') || (!type.startsWith('audio/') && MEDIA_EXT.test(file.name) && !AUDIO_EXT.test(file.name));
      return type.startsWith('video/') || type.startsWith('audio/') || MEDIA_EXT.test(file.name);
    }

    function add(files) {
      const skipped = [];
      for (const file of files) {
        if (!accepts(file)) { skipped.push(file.name); continue; }
        if (items.length >= max) { toastError(`Up to ${max} files at a time`); break; }
        const item = { file, n: ++chosen, id: null, state: 'waiting', error: '', loaded: 0, xhr: null };
        item.row = h('div', { class: 'file upload-row' });
        items.push(item);
        list.append(item.row);
        draw(item);
      }
      if (skipped.length) toastError(`${skipped.length === 1 ? skipped[0] + ' is' : skipped.length + ' files are'} not ${videoOnly ? 'a video' : 'audio or video'}`);
      next();
      onChange();
    }

    /* The row is built once; only its status part is swapped when the state changes, and progress just moves the
       bar. Rebuilding it on every progress event would replace the Remove button under the mouse and drop focus. */
    function draw(item) {
      const pct = item.file.size ? Math.min(100, Math.round((item.loaded / item.file.size) * 100)) : 0;
      if (item.drawn === item.state) {
        if (item.bar) { item.bar.style.width = pct + '%'; item.pct.textContent = pct + '%'; }
        return;
      }
      item.drawn = item.state;
      item.bar = item.pct = null;
      let status;
      if (item.state === 'ready') status = h('span', { class: 'muted small num' }, icon('check'), 'Ready');
      else if (item.state === 'error') status = h('span', { class: 'small bad', title: item.error, text: item.error });
      else if (item.state === 'waiting') status = h('span', { class: 'muted small', text: 'Waiting…' });
      else {
        item.bar = h('i', { style: `width:${pct}%` });
        item.pct = h('span', { class: 'muted small num', text: pct + '%' });
        status = h('span', { class: 'upload-progress' }, h('span', { class: 'mini-bar' }, item.bar), item.pct);
      }
      if (item.status) { item.status.replaceWith(status); item.status = status; return; }
      item.status = status;
      item.row.replaceChildren(
        icon(AUDIO_EXT.test(item.file.name) || (item.file.type || '').startsWith('audio/') ? 'audio' : 'video'),
        h('span', { class: 'name', title: item.file.name, text: item.file.name }),
        h('span', { class: 'muted small num', text: fmt.bytes(item.file.size) }),
        status,
        btn('Remove', () => drop(item), 'btn small ghost', null, { 'aria-label': 'Remove ' + item.file.name }));
    }

    function next() {
      if (active) return;
      const item = items.find(i => i.state === 'waiting');
      if (!item) return;
      active = item;
      item.state = 'uploading';
      const xhr = new XMLHttpRequest();
      item.xhr = xhr;
      xhr.open('POST', '/api/upload');
      xhr.setRequestHeader('X-Toolkit', '1');
      xhr.setRequestHeader('X-File-Name', encodeURIComponent(item.file.name));
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      let last = 0;
      xhr.upload.onprogress = e => {
        item.loaded = e.loaded;
        const now = performance.now();
        if (now - last > 150) { last = now; draw(item); }
      };
      const finish = (ok, error) => {
        if (item.xhr !== xhr) return; // removed while uploading
        item.xhr = null;
        item.state = ok ? 'ready' : 'error';
        item.error = error || '';
        item.loaded = item.file.size;
        active = null;
        draw(item);
        next();
        if (!busy()) uploadsSettled(prefix); // the last one: nothing to wait for any more
      };
      xhr.onload = () => {
        let data = {};
        try { data = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
        if (xhr.status === 200 && data.id) { item.id = data.id; finish(true); }
        else finish(false, typeof data.detail === 'string' ? data.detail : `Upload failed (error ${xhr.status})`);
      };
      xhr.onerror = () => finish(false, 'The upload stopped. Is the app still running?');
      draw(item);
      xhr.send(item.file);
    }

    function drop(item) {
      const i = items.indexOf(item);
      if (i < 0) return;
      keepKeys([item], items[i + 1] || items[i - 1]);
      items.splice(i, 1);
      item.row.remove();
      if (item.xhr) { const x = item.xhr; item.xhr = null; x.abort(); }
      if (active === item) { active = null; next(); }
      if (item.id) api.del('/api/upload/' + item.id).catch(() => {});
      onChange();
    }

    // Rows that go with the keyboard in them (on a Remove button): it moves to the Remove button of the file next to
    // them, or to "Choose … files" when none is left, so it isn't lost (a screen reader would start from the top)
    function keepKeys(going, near) {
      if (!going.some(i => i.row.contains(document.activeElement))) return;
      const to = near ? near.row.querySelector('button') : null;
      (to || $(`#${prefix}-pick`)).focus();
    }

    const left = () => items.filter(i => i.state === 'waiting' || i.state === 'uploading').length;
    function busy() { return left() > 0; }

    return {
      busy,
      left, // how many are still to upload
      ready: () => items.filter(i => i.state === 'ready').map(i => ({ id: i.id, name: i.file.name })),
      count: () => items.length,
      mark: () => chosen, // the files chosen up to now: clear(mark) leaves the ones chosen after
      // After the jobs are made the saved files belong to them, so only the list is cleared here: the files that were
      // chosen when the button was pressed (upTo), not one chosen while the start was on its way.
      clear(upTo = Infinity) {
        const going = items.filter(i => i.n <= upTo && (i.state === 'ready' || i.state === 'error'));
        keepKeys(going, items.find(i => !going.includes(i)));
        for (const item of going) {
          items.splice(items.indexOf(item), 1);
          item.row.remove();
        }
        onChange();
      },
    };
  }
  // A failed or cancelled job keeps its uploaded file so it can be tried again; removing its card deletes it.
  const dropUpload = job => { if (job.upload_id && job.status !== 'done') api.del('/api/upload/' + job.upload_id).catch(() => {}); };

  // ------------------------------------------------------------------ tabs & status
  // keyFor: the AI whose key row Settings should show (from the Describe tab's note).
  function showTab(name, keyFor = null) {
    for (const b of $$('.tabs button')) {
      b.setAttribute('aria-selected', String(b.dataset.tab === name));
      b.tabIndex = b.dataset.tab === name ? 0 : -1; // Tab reaches the tab shown; the arrow keys move between them
    }
    if (newResults[name]) { newResults[name] = 0; drawProgress(); } // its new results are seen now
    for (const p of $$('main > .panel')) {
      // A tab hidden while something in it was lighting up would light it up again each time it is shown.
      if (p.hidden && p.id === 'tab-' + name) for (const el of $$('.flash', p)) el.classList.remove('flash');
      p.hidden = p.id !== 'tab-' + name;
    }
    localStorage.setItem('social-toolkit-tab', name);
    if (name !== 'settings') stopNexlevPoll(); // the NexLev card closes: it asks again when Settings opens
    // Analytics measures its chart and table again (a hidden tab has no width), and shows NexLev's part as it is now
    if (name === 'analytics' && lastAnalytics) {
      requestAnimationFrame(() => { redrawChart(); $$('#a-results .table-wrap').forEach(tableEdge); drawNexlevNumbers(); });
    }
    drawSelection(); // words selected in the tab that was shown: the pill goes with it
    return name === 'settings' ? loadSettings(keyFor) : Promise.resolve();
  }
  $$('.tabs button').forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));
  $('.tabs').addEventListener('keydown', e => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const tabs = $$('.tabs button');
    const i = tabs.findIndex(b => b.getAttribute('aria-selected') === 'true');
    const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
    next.focus();
    showTab(next.dataset.tab);
  });

  /* Opens Settings at one card: scrolls to it, focuses the box named (or the card itself, when the box is hidden
     behind a choice that isn't picked) and flashes the card. focus may be a list: the first one shown is focused.
     keyFor shows that AI's key box under its choice; prepare runs once the form is filled (for example to pick Groq,
     so its key box shows). */
  async function goToSetting({ card = '#s-setup', focus = null, keyFor = null, prepare = null } = {}) {
    await showTab('settings', keyFor); // the form is filled first, so nothing moves after the scroll
    if (prepare) prepare();
    const box = $(card) || $('#s-setup');
    let target = [focus].flat().map(sel => sel && $(sel)).find(el => el && !el.closest('[hidden]')) || null;
    if (!target) { box.tabIndex = -1; target = box; }
    scrollPage(box, { smooth: false }); // html's scroll-padding-top keeps it below the top bar
    // A box further down a tall card (in a narrow window) is brought into view with as little scrolling as possible,
    // so the card's title stays in sight when it can. The card itself stays at the top: its top matters most (in
    // "What's set up", the most serious problem is first).
    if (target !== box && target.getBoundingClientRect().bottom > window.innerHeight) scrollPage(target, { block: 'nearest', smooth: false });
    target.focus({ preventScroll: true });
    flash(box);
  }

  // Lights an element up once: a card a button sent you to, or a moment in the timeline. The class goes when the
  // animation ends (and showTab takes it off a tab that was hidden meanwhile), or showing the tab again would replay it.
  function flash(el) {
    el.classList.remove('flash');
    void el.offsetWidth; // restarts the animation when the same element is flashed twice
    el.classList.add('flash');
  }
  document.addEventListener('animationend', e => {
    if (e.target instanceof Element && /^(card-)?flash$/.test(e.animationName)) e.target.classList.remove('flash');
  });

  let STATUS = null;
  let online = true;
  // Plain words for the parts of the setup, from the last status (an older app version doesn't send them all).
  const pyVersion = () => (STATUS && typeof STATUS.python === 'string' ? STATUS.python.split('.').slice(0, 2).join('.') : '');
  const pyNeeded = () => (STATUS && typeof STATUS.local_ai_python === 'string' && STATUS.local_ai_python) || '3.14';
  const startFile = () => (STATUS && typeof STATUS.start_file === 'string' && STATUS.start_file) || 'the Start file';
  const tooNew = () => !!(STATUS && STATUS.local_ai_too_new);
  // After "doesn't work with Python 3.15": "yet", or "on an Intel Mac", where they stopped at an older Python.
  const pyYet = () => (STATUS && typeof STATUS.local_ai_yet === 'string' && STATUS.local_ai_yet) || 'yet';
  function stoppedHelp() {
    const file = startFile();
    const how = file === 'the Start file' ? 'Start it again with the Start file' : file.endsWith('.sh') ? `Run ${file} to start it again` : `Double-click ${file} to start it again`;
    return `The app has stopped. ${how}, then reload this page.`;
  }
  /* Text to show, with the Start file's name kept on one line: "Start-" at the end of a line and "Windows" on the
     next would be hard to find. Returns the parts to put in an element. */
  function fileSafe(text) {
    const file = startFile();
    if (!file.includes('-') || !text.includes(file)) return [text];
    return text.split(file).flatMap((part, i) => (i ? [h('span', { class: 'nowrap', text: file }), part] : [part]));
  }

  // What the header button warns about, most serious first. The transcriber only counts while it is the one picked;
  // Groq or OpenAI without its key (or with a key they turned down) can't transcribe either.
  function setupProblems() {
    if (!STATUS) return [];
    const problems = [];
    if (STATUS.folder_ok === false) problems.push('Download folder problem');
    if (!STATUS.ffmpeg) problems.push('Video converter missing');
    const t = transcriberState();
    if (!t.ok) {
      const name = ENGINE_NAMES[t.engine];
      problems.push(t.why === 'no_key' ? `${name} key missing` : t.why === 'refused' ? `${name} key not accepted` : 'AI transcriber missing');
    }
    return problems;
  }
  const ENGINE_KEYS = { groq: 'groq_api_key', openai: 'openai_api_key' };
  const ENGINE_NAMES = { local: 'On this computer', groq: 'Groq', openai: 'OpenAI' };

  /* The header button: "Ready", or what's wrong with an underlined "How to fix" (a shorter form in a narrow
     window, so the header keeps one row on a phone), or "App stopped". A click opens "What's set up". */
  function drawPill() {
    const pill = $('#status-pill');
    const label = (text, cls = 'label') => h('span', { class: cls, text });
    pill.classList.remove('warn', 'stopped');
    if (!online) {
      pill.classList.add('stopped');
      pill.replaceChildren(icon('alert'), label('App stopped'), label('How to restart', 'fix wide'));
      pill.title = stoppedHelp();
      return;
    }
    if (!STATUS) return;
    const problems = setupProblems();
    if (!problems.length) {
      pill.replaceChildren(h('span', { class: 'dot' }), label('Ready'));
      pill.title = `Ready · yt-dlp ${STATUS.ytdlp}\nClick to see what's set up.`;
      return;
    }
    pill.classList.add('warn');
    const more = problems.length - 1;
    pill.replaceChildren(icon('alert'),
      h('span', { class: 'wide' }, label(problems[0] + (more ? ` and ${more} more` : '')), ' ', label('How to fix', 'fix')),
      h('span', { class: 'narrow' }, label(problems.length === 1 ? '1 problem' : `${problems.length} problems`), ' · ', label('Fix', 'fix')));
    pill.title = problems.join('\n') + '\nClick to see how to fix it.';
  }
  $('#status-pill').addEventListener('click', async () => {
    if (!online) await loadStatus(); // it may have been started again since the last check
    if (!online) { toastError(stoppedHelp(), 10000); return; }
    goToSetting({ card: '#s-setup' });
  });

  /* The app's status. Besides the header button it feeds "What's set up", the setup list and the notes on the
     tabs, so each answer redraws them. An answer that arrives after a newer question was asked is dropped. */
  let statusAsked = 0, statusBusy = 0;
  async function loadStatus() {
    const ask = ++statusAsked;
    statusBusy++;
    try {
      const st = await api.get('/api/status');
      if (ask !== statusAsked) return;
      const platformChanged = !STATUS || STATUS.platform !== st.platform;
      const wasStopped = !online;
      STATUS = st;
      online = true;
      $('#d-folder').textContent = STATUS.download_dir;
      if (platformChanged) browserOptions();
      if (!SETTINGS) { // the first time, or the app wasn't running when the page opened
        try { await fetchSettings(); } catch { /* read again with the next status */ }
        if (ask !== statusAsked) return;
      }
      drawPill();
      statusViews();
      if (wasStopped) { backOnline(); drawProgress(); }
    } catch {
      if (ask === statusAsked) setOnline(false);
    } finally { statusBusy--; }
  }
  function setOnline(ok) {
    const back = ok && !online, changed = ok !== online;
    online = ok;
    if (back) { loadStatus(); backOnline(); }
    if (!ok) drawPill();
    if (changed) drawProgress(); // the window's title: "(App stopped)" while jobs were working, then their count again
  }
  // While nothing runs the status is read again every 15 s and when the window comes back into view, so a closed
  // black window shows as "App stopped" within seconds. (While a job runs, its own checks notice it.)
  const statusAgain = () => { if (!statusBusy && !document.hidden) loadStatus(); };
  setInterval(() => { if (!watched.size) statusAgain(); }, 15000);
  window.addEventListener('focus', statusAgain);
  document.addEventListener('visibilitychange', statusAgain);

  // ------------------------------------------------------------------ transcripts
  const tCards = new Map();

  const tUploader = makeUploader('t', { max: 50, onChange: () => { tAiNote(); formError('t'); } }); // a file chosen or removed

  /* Whether AI transcription (videos without captions, and files) can run: { ok, engine, why }, where why is
     'too_new' (this Python is too new for the free transcriber), 'not_installed', 'no_key' (Groq or OpenAI without
     its key) or 'refused' (its company turned the saved key down when it was checked). null until the status is
     known. (The video converter is needed too: that is a problem of its own.) */
  function transcriberState() {
    if (!STATUS) return null;
    const engine = transcribeEngine();
    if (engine === 'local') return STATUS.local_ai ? { ok: true, engine } : { ok: false, engine, why: tooNew() ? 'too_new' : 'not_installed' };
    if (SETTINGS && ENGINE_KEYS[engine]) {
      if (!SETTINGS[ENGINE_KEYS[engine] + '_set']) return { ok: false, engine, why: 'no_key' };
      if (keyRefused(ENGINE_KEYS[engine])) return { ok: false, engine, why: 'refused' };
    }
    return { ok: true, engine };
  }
  // The transcription engine picked in Settings (the status says it before the settings are read).
  const transcribeEngine = () => (SETTINGS && SETTINGS.transcribe_engine) || (STATUS && STATUS.engine) || 'local';
  const noteLink = (text, go) => h('a', { href: '#', onclick: e => { e.preventDefault(); go(); } }, text);

  // Under the Transcripts form, only when something is wrong: what can't be transcribed yet, and a way to fix it.
  function tAiNote() {
    const note = $('#t-ai-note');
    const st = transcriberState();
    note.classList.toggle('warn', !!st && !st.ok);
    if (!st || st.ok) { replaceKids(note, []); return; }
    const name = ENGINE_NAMES[st.engine];
    const py = pyVersion() ? 'Python ' + pyVersion() : 'this Python';
    const fix = st.why === 'too_new' ? noteLink('Set up Groq', setUpGroq)
      : st.why === 'not_installed' ? noteLink('How to fix', () => goToSetting({ card: '#s-setup' }))
        : noteLink('Open Settings', () => goToSetting(ENGINE_KEY_SETTING[st.engine]));
    // Files from this computer (and "Always use AI") need the AI even when a video has captions.
    const lead = tUploader.count() ? "Files from your computer need AI transcription, which can't run yet: "
      : $('#t-force-ai').checked ? "“Always use AI” needs AI transcription, which can't run yet: " : '';
    let text;
    if (st.why === 'too_new') {
      text = (lead || "Videos without captions (most TikToks, Reels and Reddit videos) can't be transcribed: ")
        + `the free AI transcriber doesn't work with ${py} ${pyYet()}. Use a free Groq key instead. `;
    } else if (st.why === 'not_installed') {
      text = (lead || "Videos without captions can't be transcribed yet: ") + "the free AI transcriber isn't installed. ";
    } else if (st.why === 'refused') {
      text = (lead || "Videos without captions can't be transcribed: ") + `${name} didn't accept your key. Paste it again. `;
    } else {
      text = lead ? `${lead}add your ${name} key first. ` : `Add your ${name} key to transcribe videos without captions. `;
    }
    replaceKids(note, [text, fix]);
  }
  $('#t-force-ai').addEventListener('change', tAiNote);

  const transcriptOptions = () => ({
    language: $('#t-lang').value,
    translate: $('#t-translate').checked,
    force_ai: $('#t-force-ai').checked,
    reddit_comments: Number($('#t-reddit').value),
  });
  /* Starts transcripts of these links (a list, or pasted text) and files, with the tab's options as they are now.
     facts: what Analytics knew about each link (see factsLine). keys: the button that gets the keyboard if the app
     says no (see formError). True when the jobs were made. */
  async function startTranscripts(urls, uploads = [], facts = null, keys = null) {
    const options = transcriptOptions();
    try {
      const { jobs } = await startJobs({ type: 'transcript', urls, uploads, options });
      for (const job of jobs.slice().reverse()) {
        const known = (facts && facts[normalizeLink(job.url)]) || null;
        addTranscriptCard(job, options, false, known);
        remember(job.id, 'transcript', options, job.url, known);
      }
      formError('t');
      return true;
    } catch (err) { formError('t', err.message, { keys }); return false; } // a hand-over that fails says it here too
  }

  $('#transcript-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('#t-urls').value.trim(), files = tUploader.ready(), upTo = tUploader.mark();
    const what = JSON.stringify([text, files.map(f => f.id), tUploader.count()]);
    if (slip('t', what, !text && !tUploader.count())) return;
    if (tUploader.busy()) { formError('t', waitForUploads(tUploader), { tie: false }); return; }
    if (!text && !files.length) { formError('t', 'Paste a link or choose a file', { empty: true }); return; }
    await pressed('t', what, async () => {
      if (!await startTranscripts(text, files.map(f => f.id))) return false;
      takeOut($('#t-urls'), text);
      tUploader.clear(upTo);
      return true;
    });
  });

  /* saved: for a transcript opened from Earlier transcripts, { from: its JSON's link, at: when it was saved }; it has
     no job in the app (and nothing to remember). */
  function addTranscriptCard(job, options, atEnd = false, facts = null, saved = null) {
    const card = h('article', { class: 'card result' });
    const entry = { card, job, options, facts, saved, times: savedTimes(), expanded: false, result: null };
    tCards.set(job.id, entry);
    atEnd ? $('#t-results').append(card) : $('#t-results').prepend(card);
    $('#t-head').hidden = false;
    watch(job, j => { entry.job = j; renderTranscript(entry); });
    return entry;
  }

  function removeTranscript(entry, keepUpload = false) {
    if (!keepUpload) dropUpload(entry.job);
    tCards.delete(entry.job.id);
    forget(entry.job.id);
    entry.card.remove();
    $('#t-head').hidden = tCards.size === 0;
  }

  /* The old card stays until the new job exists, so a failed retry doesn't lose the link. options: the new job's
     (Redo with AI changes one of them). inPlace: the new card takes the old one's place, and the keyboard goes to it
     (the button pressed goes away with the old card). */
  async function retryTranscript(entry, options = entry.options, inPlace = false) {
    if (entry.retrying) return;
    entry.retrying = true;
    try {
      const target = entry.job.upload_id ? { uploads: [entry.job.upload_id] } : { urls: entry.job.url };
      const { jobs } = await startJobs({ type: 'transcript', ...target, options });
      const at = entry.card.nextSibling; // where the card was
      // In place: the new one is remembered where the old one was (before the old one is forgotten)
      for (const j of jobs) remember(j.id, 'transcript', options, j.url, entry.facts, inPlace ? entry.job.id : null);
      removeTranscript(entry, true);
      jobs.forEach(j => {
        const added = addTranscriptCard(j, options, false, entry.facts);
        if (inPlace) { $('#t-results').insertBefore(added.card, at && at.parentNode ? at : null); focusCard(added.card); }
      });
    } catch (err) { toastError(err.message); }
    finally { entry.retrying = false; }
  }

  function renderTranscript(entry) {
    const { card, job } = entry;
    if (!isFinal(job)) {
      if (card.dataset.state !== 'running') { card.replaceChildren(linkHeader(job.url, !!job.upload_id)); card.dataset.state = 'running'; }
      updateProgress(card, job, () => cancelJob(job.id));
      return;
    }
    const finished = card.dataset.state === 'running'; // just now, rather than before the page was opened
    card.dataset.state = job.status;
    if (job.status !== 'done') {
      card.replaceChildren(linkHeader(job.url, !!job.upload_id), errorBox(job, { onRetry: () => retryTranscript(entry), onRemove: () => removeTranscript(entry) }));
      return;
    }
    entry.result = entry.saved ? savedTranscript(job.result) : job.result;
    drawTranscript(entry);
    if (entry.saved || !(job.result && job.result.saved)) return; // opened from Earlier, or it couldn't be saved
    markSaved(job.id);
    if (finished) earlierChanged('transcripts'); // the app saved it: Earlier transcripts has one more
  }

  const tsLabel = sec => fmt.dur(sec);
  // A Reddit result holds the post and comments, then the video transcript; only the video has timestamps.
  const VIDEO_DIVIDER = '──────── Video transcript ────────';
  function threadText(r) {
    if (r.platform !== 'reddit' || !(r.segments || []).length) return '';
    if (r.extra && typeof r.extra.thread_text === 'string') return r.extra.thread_text;
    const at = (r.text || '').lastIndexOf(VIDEO_DIVIDER);
    return at > 0 ? r.text.slice(0, at).trimEnd() : '';
  }
  function timestampedText(r) {
    const lines = (r.segments || []).map(s => `[${tsLabel(s.start)}] ${s.text}`).join('\n');
    const thread = threadText(r);
    return thread ? `${thread}\n\n${VIDEO_DIVIDER}\n\n${lines}` : lines;
  }
  // The clean paragraphs, each starting with its time: "[0:22] And here's the strange part…"
  function paragraphText(r) {
    const paras = (r.paragraphs || []).map(p => `[${tsLabel(p.start)}] ${p.text}`).join('\n\n');
    const thread = threadText(r);
    return thread ? `${thread}\n\n${VIDEO_DIVIDER}\n\n${paras}` : paras;
  }
  function srtText(r) {
    const t = sec => {
      const ms = Math.round(sec * 1000);
      const hh = Math.floor(ms / 3600000), mm = Math.floor((ms % 3600000) / 60000), ss = Math.floor((ms % 60000) / 1000), mmm = ms % 1000;
      return `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')},${String(mmm).padStart(3, '0')}`;
    };
    return (r.segments || []).map((s, i) => `${i + 1}\n${t(s.start)} --> ${t(Math.max(s.end, s.start + 0.5))}\n${s.text}\n`).join('\n');
  }

  /* "Times: None · Paragraphs · Every line" on each transcript card: what its box, Copy, .txt and "Copy all" show.
     New cards start with the last choice made. A result without paragraphs (from an older version) shows every line
     instead of paragraphs. */
  const TIMES = [['none', 'None'], ['paragraphs', 'Paragraphs'], ['lines', 'Every line']];
  const TIMES_KEY = 'social-toolkit-times';
  function savedTimes() {
    let times = null;
    try { times = localStorage.getItem(TIMES_KEY); } catch { /* storage turned off */ }
    return TIMES.some(([key]) => key === times) ? times : 'none';
  }
  function timesOf(entry) {
    const r = entry.result;
    if (!(r.segments || []).length) return 'none';
    return entry.times === 'paragraphs' && !(r.paragraphs || []).length ? 'lines' : entry.times;
  }
  const transcriptText = (r, times) => (times === 'lines' ? timestampedText(r) : times === 'paragraphs' ? paragraphText(r) : r.text || '');

  // Words counted the way the app counts them (captions.py _WORD_RE), so the page and the app give the same numbers.
  const WORD_RE = /[\p{L}\p{N}_'’]+(?:[-–][\p{L}\p{N}_'’]+)*/gu;
  const wordsIn = text => String(text || '').match(WORD_RE) || [];
  const countWords = text => wordsIn(text).length;
  // Caption lines joined the way the app joins them into a paragraph (captions.py to_plain_text)
  const joinLines = lines => lines.join(' ').replace(/\s+/g, ' ').replace(/\s+([,.!?;:])/g, '$1').trim();
  // How long a video is: its length, or else where its last line ends
  const videoLength = r => (isNum(r.duration) && r.duration > 0 ? r.duration
    : (r.segments || []).reduce((end, s) => Math.max(end, isNum(s.end) ? s.end : 0), 0));
  // m:ss for a number of words read at a pace (words a minute)
  const sayTime = (words, wpm) => fmt.dur(words / wpm * 60);

  /* The hook: what's said in the first 15, 30 or 60 seconds (the choice is kept for every card). It's every timed line
     that starts before then, finished to the end of its sentence when that comes within 8 seconds more, with the
     paragraphs' clean-up. A video under 20 seconds is all hook: no strip; choices longer than the video aren't
     offered. */
  const HOOK_KEY = 'social-toolkit-hook';
  const HOOK_CHOICES = [15, 30, 60];
  const HOOK_MORE = 8;
  const HOOK_MIN = 20;
  const ENDS_SENTENCE = /(?:[.!?]["”]|[.!?…])$/; // captions.py _ends_sentence
  const SENTENCE_END = /(?:[.!?]["”]|[.!?…])(?=\s|$)/;
  const hookChoices = length => (length >= HOOK_MIN ? HOOK_CHOICES.filter(n => n < length) : []);
  function hookSeconds(length) {
    const choices = hookChoices(length);
    let wanted = 30;
    try { wanted = Number(localStorage.getItem(HOOK_KEY)) || 30; } catch { /* storage turned off */ }
    return choices.includes(wanted) ? wanted : choices.filter(n => n <= wanted).pop() || choices[0] || null;
  }
  // { text, words, end: when it stops (seconds), sentence: it ends a sentence }; no text when nothing is said by then
  function hookOf(segs, sec) {
    let i = 0;
    while (i < segs.length && segs[i].start < sec) i++;
    const lines = segs.slice(0, i).map(s => s.text);
    if (!lines.length) return { text: '', words: 0, end: 0, sentence: false };
    let end = Math.max(...segs.slice(0, i).map(s => (isNum(s.end) ? s.end : s.start)));
    let sentence = ENDS_SENTENCE.test(joinLines(lines));
    if (!sentence) {
      const more = [];
      for (const s of segs.slice(i)) {
        if (s.start >= sec + HOOK_MORE) break;
        const m = s.text.match(SENTENCE_END);
        more.push(m ? s.text.slice(0, m.index + m[0].length) : s.text);
        if (m) { lines.push(...more); end = isNum(s.end) ? s.end : s.start; sentence = true; break; }
      }
    }
    const text = joinLines(lines);
    return { text, words: countWords(text), end, sentence };
  }
  // Every card's hook follows the choice: the transcript cards and the line in the descriptions' summaries
  function setHook(sec, button) {
    const card = button && button.closest('.card'); // the button pressed is drawn again: the keyboard stays on it
    try { localStorage.setItem(HOOK_KEY, String(sec)); } catch { /* storage turned off */ }
    for (const e of [...tCards.values(), ...vCards.values()]) if (e.redrawHook) e.redrawHook();
    const again = card && $(`.hook-bar .seg button[data-sec="${sec}"]`, card);
    if (again) again.focus();
  }
  function hookBar(r, onChange) {
    const segs = r.segments || [];
    const sec = segs.length ? hookSeconds(videoLength(r)) : null;
    if (!sec) return null;
    const hook = hookOf(segs, sec);
    const words = `${fmt.int(hook.words)} ${hook.words === 1 ? 'word' : 'words'}`;
    return h('div', { class: 'hook-bar' },
      h('span', { class: 'hook-label', text: 'Hook' }),
      h('span', { class: 'seg', role: 'group', 'aria-label': 'Hook length' },
        hookChoices(videoLength(r)).map(n => h('button', {
          type: 'button', 'aria-pressed': String(n === sec), 'data-sec': n, onclick: e => onChange(n, e.currentTarget),
        }, `${n} s`))),
      hook.words
        ? h('span', { class: 'hook-count', title: `What's said in the first ${sec} seconds${hook.sentence ? ', to the end of that sentence' : ''} (up to ${fmt.dur(hook.end)}).` },
          `First ${sec} s: `, h('b', { text: words }))
        : h('span', { class: 'hook-count', text: `Nothing is said in the first ${sec} s.` }),
      hook.words ? btn('Copy hook', () => copyText(hook.text, `Hook copied (${words})`), 'btn small', 'copy') : null);
  }
  /* Shades the hook in a transcript box, in whichever view it shows: from the video's first word to the hook's last
     (and the punctuation after it), across the pieces of text between the time links. skip: the post and comments
     above a Reddit video. Only when the box's first words are the hook's words, so a box that reads differently is
     left as it is rather than shaded wrongly. */
  function markHook(box, hook, skip = null) {
    const want = wordsIn(hook && hook.text).map(w => w.toLowerCase());
    if (!want.length) return;
    const cut = []; // [text node, where the shading ends in it]
    let n = 0;
    for (const node of [...box.childNodes]) {
      if (node.nodeType !== 3 || node === skip) continue;
      const re = new RegExp(WORD_RE.source, 'gu');
      let m, end = 0;
      while ((m = re.exec(node.data)) && n < want.length) {
        if (m[0].toLowerCase() !== want[n++]) return;
        end = m.index + m[0].length;
      }
      if (n === want.length) {
        cut.push([node, end + node.data.slice(end).match(/^[^\s\p{L}\p{N}_]*/u)[0].length]);
        break;
      }
      if (end) cut.push([node, node.data.trimEnd().length]);
    }
    if (n < want.length) return;
    for (const [node, end] of cut) {
      if (end < node.data.length) node.splitText(end);
      const mark = h('mark', { class: 'hook' });
      node.replaceWith(mark);
      mark.append(node);
    }
  }

  // Captions with almost no full stops (YouTube's automatic ones often): AI transcription gives proper sentences.
  // Taken from captions (not from AI), at least 150 words, and fewer than 1 sentence end in 50 words. Not for Thai,
  // which isn't written with full stops.
  function fewFullStops(r) {
    const source = String(r.source || '');
    if (!/captions/i.test(source) || /^AI transcription/i.test(source) || /^th\b/i.test(String(r.language || ''))) return false;
    const said = (r.segments || []).map(s => s.text).join(' ');
    const words = countWords(said);
    return words >= 150 && (said.match(/[.!?…。]+/g) || []).length * 50 < words;
  }
  // The note's button: "Redo with AI" when AI transcription can run, else the way to set it up
  function redoKids(entry) {
    const st = transcriberState();
    return ['These captions have almost no full stops. AI transcription gives proper sentences.',
      !st || st.ok
        ? btn('Redo with AI', () => redoWithAI(entry), 'btn small note-btn', 'retry',
          { title: 'Transcribes the audio again with AI: about 1 to 5 minutes on this computer, a few seconds with Groq.' })
        : btn('Set up AI transcription', () => setUpTranscription(st), 'btn small note-btn')];
  }
  // The AI transcription card in Settings, at the box that needs the user (round 1's ways there)
  function setUpTranscription(st) {
    if (st.why === 'too_new') return setUpGroq(); // the free transcriber can't run on this Python: Groq can
    if (st.why === 'no_key' || st.why === 'refused') return goToSetting(ENGINE_KEY_SETTING[st.engine]);
    return goToSetting({ card: '#s-transcribe', focus: 'input[name="engine"]:checked' });
  }
  // The same link again, transcribed with AI, with the card's other options; the new card takes this one's place.
  function redoWithAI(entry) {
    const options = entry.options && Object.keys(entry.options).length ? entry.options : transcriptOptions();
    return retryTranscript(entry, { ...options, force_ai: true }, true);
  }
  // The notes follow the setup (a key saved in Settings, the free transcriber installed…)
  function redoNotes() {
    for (const e of tCards.values()) if (e.redoNote && e.redoNote.isConnected) replaceKids(e.redoNote, redoKids(e));
  }

  /* What Analytics knew about a post sent from its table (or its single-post view): { metric, value, outlier,
     timestamp, approx, group }, where group says whose median it is ("channel", "profile", "subreddit"…). A snapshot
     from when Analytics ran. As one line for the .txt and "Copy all": "293,424 views · 7.7× the channel's median ·
     Sep 7, 2026". */
  function factsLine(facts) {
    if (!facts || typeof facts !== 'object') return '';
    return [isNum(facts.value) ? `${fmt.int(facts.value)} ${METRIC_WORD[facts.metric] || 'views'}` : null,
      isNum(facts.outlier) ? `${fmt.x(facts.outlier)} the ${facts.group || 'channel'}'s median` : null,
      facts.timestamp ? fmt.date(facts.timestamp, facts.approx) : null].filter(Boolean).join(' · ');
  }
  function transcriptHeader(r, facts = null) {
    const bits = [r.author, r.platform_name, r.duration ? fmt.dur(r.duration) : null,
      `${fmt.int(r.stats.words)} words`, r.stats.wpm ? `${r.stats.wpm} words a minute` : null].filter(Boolean);
    return [r.title, r.url, bits.join(' · '), factsLine(facts), r.source ? `Source: ${r.source}` : null].filter(Boolean).join('\n');
  }

  /* The next steps on a result card made from a link (never from a file): the same video in another tab, or its
     channel in Analytics. Describe only fills its box, since it can cost money; the others start at once (sendLinks).
     "Channel numbers" only where Analytics can list the channel or profile: YouTube, TikTok and Instagram. */
  const NEXT_STEPS = { transcripts: ['Get transcript', 'text'], describe: ['Describe', 'video'], download: ['Download', 'download'] };
  function nextSteps(r, steps) {
    const out = steps.filter(step => NEXT_STEPS[step])
      .map(step => btn(NEXT_STEPS[step][0], () => sendLinks(step, [r.url]), 'btn small ghost', NEXT_STEPS[step][1]));
    if (steps.includes('channel') && typeof r.author_url === 'string' && /^https?:\/\//i.test(r.author_url)
      && ['youtube', 'tiktok', 'instagram'].includes(r.platform)) {
      const noun = r.platform === 'youtube' ? 'channel' : 'profile';
      out.push(btn(noun === 'channel' ? 'Channel numbers' : 'Profile numbers', () => sendLinks('analytics', [r.author_url]),
        'btn small ghost', 'chart', { title: `Open this ${noun} in Analytics: every video, with its outliers` }));
    }
    return out;
  }

  // "Dec 3", or "Dec 3, 2025" when it isn't this year (or with the year asked for)
  function savedDay(iso, withYear = false) {
    const d = new Date(iso);
    if (!iso || Number.isNaN(d.getTime())) return '';
    const year = withYear || d.getFullYear() !== new Date().getFullYear();
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', ...(year ? { year: 'numeric' } : {}) });
  }

  function drawTranscript(entry) {
    const r = entry.result;
    const st = r.stats || {};
    const tall = r.platform === 'tiktok' || r.platform === 'instagram' || /\/shorts\//.test(r.url || '');
    const body = h('div', { class: 'transcript' + (entry.expanded ? ' full' : ''), tabindex: '0', 'data-wpm': st.wpm || null });
    const vid = r.platform === 'youtube' ? youtubeId(r.url) : null;
    const timeAt = sec => (vid
      ? h('a', { class: 'ts', href: `https://www.youtube.com/watch?v=${vid}&t=${Math.floor(sec)}s`, target: '_blank', rel: 'noopener noreferrer', text: `[${tsLabel(sec)}]` })
      : h('span', { class: 'ts', text: `[${tsLabel(sec)}]` }));
    let hook = null; // what the hook strip shows, shaded in the box
    const fillBody = () => {
      body.replaceChildren();
      const view = timesOf(entry);
      const thread = threadText(r);
      // The post and comments above a Reddit video, then the video's words
      const above = thread ? document.createTextNode(`${thread}\n\n${VIDEO_DIVIDER}\n\n`) : null;
      if (view === 'none') {
        const at = above ? (r.text || '').lastIndexOf(VIDEO_DIVIDER) : -1;
        if (at >= 0) body.append(above, r.text.slice(at + VIDEO_DIVIDER.length).trim());
        else body.textContent = r.text || '(empty)';
      } else {
        if (above) body.append(above);
        const parts = view === 'paragraphs' ? r.paragraphs : r.segments;
        // A space after each time, so words selected and copied by hand read "[0:03] It turns out"
        parts.forEach((p, i) => body.append(timeAt(p.start), ' ', p.text + (i === parts.length - 1 ? '' : view === 'paragraphs' ? '\n\n' : '\n')));
      }
      if (hook) markHook(body, hook, above);
    };
    // "Show all (2,314 words)" under a box that holds more than it shows; "Show less" puts the limit back
    const more = h('button', { type: 'button', class: 'linkish show-all', hidden: true });
    const fit = () => {
      body.classList.toggle('full', entry.expanded);
      more.textContent = entry.expanded ? 'Show less' : `Show all (${fmt.int(st.words)} ${st.words === 1 ? 'word' : 'words'})`;
      more.setAttribute('aria-expanded', String(entry.expanded));
      more.hidden = !entry.expanded && body.scrollHeight <= body.clientHeight + 2;
    };
    more.addEventListener('click', () => {
      entry.expanded = !entry.expanded;
      fit();
      if (!entry.expanded && entry.card.getBoundingClientRect().top < 0) scrollPage(entry.card, { smooth: false });
    });
    // The box is measured once it's on the page and shown, and again when its size changes (a narrower window)
    if (window.ResizeObserver) new ResizeObserver(fit).observe(body);
    const times = (r.segments || []).length ? h('span', { class: 'seg times', role: 'group', 'aria-label': 'Times' },
      h('span', { class: 'seg-label', 'aria-hidden': 'true', text: 'Times:' }),
      TIMES.filter(([key]) => key !== 'paragraphs' || (r.paragraphs || []).length).map(([key, label]) => h('button', {
        type: 'button', 'aria-pressed': String(timesOf(entry) === key),
        title: key === 'paragraphs' ? 'Clean paragraphs, each with the time it starts' : null,
        onclick: e => {
          entry.times = key;
          try { localStorage.setItem(TIMES_KEY, key); } catch { /* storage turned off */ }
          for (const b of e.currentTarget.parentNode.querySelectorAll('button')) b.setAttribute('aria-pressed', String(b === e.currentTarget));
          fillBody();
          fit();
        },
      }, label))) : null;
    // Sent from Analytics: how it did there ("7.7× the median", with the blue dot of the outliers from 2×), and its
    // views and date when the result has none (YouTube's video details for captions don't give them)
    const f = entry.facts && typeof entry.facts === 'object' ? entry.facts : null;
    const views = isNum(r.views) ? r.views : f && f.metric === 'views' && isNum(f.value) ? f.value : null;
    const when = r.timestamp || (f && f.timestamp) || null;
    // Kept in the Transcripts folder: its .txt (or, when that was deleted, its .json)
    const savedFile = r.saved && typeof r.saved === 'object' ? [r.saved.txt, r.saved.json].find(fileEntry) : null;
    const saved = savedFile ? r.saved : null;
    const chips = h('div', { class: 'chips' },
      f && isNum(f.outlier) && h('span', {
        class: 'chip out-chip',
        title: `From Analytics: ${fmt.x(f.outlier).slice(0, -1)} times this ${f.group || 'channel'}'s median ${METRIC_WORD[f.metric] || 'views'}`,
      }, f.outlier >= 2 && h('i'), h('b', { text: fmt.x(f.outlier) }), ' the median'),
      h('span', { class: 'chip' }, h('b', { text: fmt.int(st.words) }), ' words'),
      st.post_words != null && h('span', { class: 'chip' }, h('b', { text: fmt.int(st.post_words) }), ' in the post itself'),
      st.wpm && h('span', { class: 'chip', title: `Words a minute in this video. At this speed, a 10-minute video is about ${fmt.int(st.wpm * 10)} words.` },
        h('b', { text: st.wpm }), ' words a minute'),
      st.words ? h('span', { class: 'chip', title: 'At 150 words a minute, a usual voice-over pace.' }, '≈ ', h('b', { text: sayTime(st.words, 150) }), ' read aloud') : null,
      r.source && h('span', { class: 'chip', text: r.source }),
      r.language && h('span', { class: 'chip', text: 'Language: ' + r.language }),
      saved && h('span', { class: 'chip saved-chip', title: `Saved in your Social Toolkit folder, under Transcripts: ${savedFile.name}` },
        icon('check'), 'Saved in Transcripts'));
    // A card opened from Earlier transcripts says when it was saved
    const savedOn = entry.saved && savedDay(entry.saved.at, true);
    const redo = !entry.job.upload_id && r.url && fewFullStops(r) ? h('li', { class: 'redo' }) : null;
    entry.redoNote = redo;
    if (redo) replaceKids(redo, redoKids(entry));
    const notes = savedOn || redo || (r.notes || []).length
      ? h('ul', { class: 'notes' }, savedOn && h('li', { text: `Saved on ${savedOn}.` }), (r.notes || []).map(noteItem), redo) : null;
    // A Reddit post without a video has only text: nothing to describe or download
    const video = r.platform !== 'reddit' || (r.segments || []).length > 0;
    const toolbar = h('div', { class: 'toolbar' },
      btn('Copy', () => copyText(transcriptText(r, timesOf(entry))), 'btn small', 'copy'),
      times,
      h('span', { class: 'grow' }),
      !entry.job.upload_id && r.url ? nextSteps(r, video ? ['describe', 'download', 'channel'] : ['channel']) : null,
      btn('.txt', () => saveFile(safeName(r.title) + '.txt', transcriptHeader(r, f) + '\n\n' + transcriptText(r, timesOf(entry))), 'btn small ghost', 'download'),
      r.segments && r.segments.length ? btn('.srt', () => saveFile(safeName(r.title) + '.srt', srtText(r)), 'btn small ghost', 'download') : null,
      saved && btn('Show in folder', () => openFolder(saved.folder || savedFile.path), 'btn small ghost', 'folder',
        { title: 'Show the saved transcript in your Social Toolkit folder' }),
      r.url && h('a', { class: 'btn small ghost', href: r.url, target: '_blank', rel: 'noopener noreferrer' }, icon('external'), 'Open'),
      btn('Remove', () => removeTranscript(entry), 'btn small ghost danger'));
    const meta = h('div', { class: 'meta' },
      platformTag(r.platform, r.platform_name),
      r.author && h('span', { text: r.author }),
      r.duration && h('span', { text: fmt.dur(r.duration) }),
      when && h('span', { text: fmt.date(when, !r.timestamp && !!f.approx) }),
      isNum(views) && h('span', { text: fmt.compact(views) + ' views' }));
    const top = h('div', { class: 'result-top' },
      img(r.thumbnail, tall ? 'thumb tall' : 'thumb'),
      h('div', { class: 'result-title' }, meta,
        h('h3', null, r.url ? h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', text: r.title }) : r.title),
        chips));
    // The hook strip, and its shading in the box, follow the hook length picked on any card
    let strip = null;
    entry.redrawHook = () => {
      const sec = (r.segments || []).length ? hookSeconds(videoLength(r)) : null;
      hook = sec ? hookOf(r.segments, sec) : null;
      const next = hookBar(r, setHook);
      if (strip && next) strip.replaceWith(next);
      else if (strip) strip.remove();
      else if (next && top.isConnected) top.after(next);
      strip = next;
      fillBody();
    };
    entry.redrawHook();
    entry.card.replaceChildren(...[top, strip, notes, toolbar, body, more].filter(Boolean)); // a bare null would print "null"
    fit();
  }

  function finishedTranscripts() {
    return [...$('#t-results').children].map(c => [...tCards.values()].find(e => e.card === c)).filter(e => e && e.result);
  }
  const allTranscriptsText = () => finishedTranscripts()
    .map(e => transcriptHeader(e.result, e.facts) + '\n\n' + transcriptText(e.result, timesOf(e))).join('\n\n' + '='.repeat(64) + '\n\n');
  $('#t-copy-all').addEventListener('click', () => {
    const text = allTranscriptsText();
    text ? copyText(text) : toastError('No finished transcripts yet');
  });
  /* "Copy all hooks": for every finished card with timed lines, its title, views and what Analytics knew when known,
     and link, then its hook (a video under 20 seconds is all hook), to compare how several videos open. */
  function allHooksText() {
    return finishedTranscripts().map(e => {
      const r = e.result, segs = r.segments || [];
      if (!segs.length) return null;
      const sec = hookSeconds(videoLength(r));
      const hook = sec ? hookOf(segs, sec).text : joinLines(segs.map(s => s.text));
      if (!hook) return null;
      const f = e.facts && typeof e.facts === 'object' ? e.facts : null;
      // What Analytics knew (views, how far above the median, the date), as the .txt says it (transcriptHeader)
      const views = isNum(r.views) && !(f && f.metric === 'views' && isNum(f.value)) ? `${fmt.int(r.views)} views` : null;
      const numbers = [views, factsLine(f)].filter(Boolean).join(' · ');
      return [r.title, numbers, r.url].filter(Boolean).join('\n') + '\n\n' + hook;
    }).filter(Boolean);
  }
  $('#t-copy-hooks').addEventListener('click', () => {
    const hooks = allHooksText();
    if (!hooks.length) { toastError(finishedTranscripts().length ? 'None of these has a video to take a hook from' : 'No finished transcripts yet'); return; }
    copyText(hooks.join('\n\n' + '='.repeat(64) + '\n\n'), `Copied ${hooks.length} ${hooks.length === 1 ? 'hook' : 'hooks'}`);
  });
  $('#t-save-all').addEventListener('click', () => {
    const text = allTranscriptsText();
    text ? saveFile(`transcripts-${new Date().toISOString().slice(0, 10)}.txt`, text) : toastError('No finished transcripts yet');
  });
  $('#t-clear').addEventListener('click', () => {
    for (const e of [...tCards.values()]) if (isFinal(e.job)) removeTranscript(e);
  });

  // ---- how long the selected words take to say
  /* While words in one transcript box are selected (on a transcript card, or in a description's Transcript part), a
     pill at the bottom of the window says how many and how long they take to say: at the video's own speed, and at
     150 words a minute. The times in the box ([0:03]) don't count. */
  let selectionWait = 0;
  document.addEventListener('selectionchange', () => { clearTimeout(selectionWait); selectionWait = setTimeout(drawSelection, 100); });
  function selectedWords() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    const boxOf = node => { const el = node && (node.nodeType === 1 ? node : node.parentElement); return el ? el.closest('.transcript') : null; };
    const range = sel.getRangeAt(0);
    const box = boxOf(range.commonAncestorContainer);
    if (!box || boxOf(sel.anchorNode) !== box || boxOf(sel.focusNode) !== box) return null;
    if (!box.getClientRects().length) return null; // in a tab that isn't shown (switching tabs keeps the selection)
    const part = range.cloneContents();
    for (const ts of part.querySelectorAll('.ts')) ts.remove();
    const words = countWords(part.textContent);
    return words ? { words, wpm: Number(box.dataset.wpm) || null } : null;
  }
  function drawSelection() {
    const pill = $('#sel-pill');
    const got = selectedWords();
    pill.hidden = !got;
    if (!got) return;
    pill.textContent = [`${fmt.int(got.words)} ${got.words === 1 ? 'word' : 'words'} selected`,
      got.wpm ? `${sayTime(got.words, got.wpm)} at this video's speed` : null,
      `${sayTime(got.words, 150)} at 150 words a minute`].filter(Boolean).join(' · ');
  }

  // ------------------------------------------------------------------ downloads
  const dCards = new Map();
  $('#d-playlist').addEventListener('change', e => { $('#d-max-wrap').hidden = !e.target.checked; });

  const downloadOptions = () => ({
    quality: $('#d-quality').value,
    thumbnail: $('#d-thumb').checked,
    allow_playlist: $('#d-playlist').checked,
    max_items: Number($('#d-max').value),
  });
  // Starts downloads of these links (a list, or pasted text) with the tab's options as they are now. keys: see
  // startTranscripts. True when the jobs were made.
  async function startDownloads(urls, keys = null) {
    const options = downloadOptions();
    try {
      const { jobs } = await startJobs({ type: 'download', urls, options });
      for (const job of jobs.slice().reverse()) { addDownloadCard(job, options); remember(job.id, 'download', options, job.url); }
      formError('d');
      return true;
    } catch (err) { formError('d', err.message, { keys }); return false; } // a hand-over that fails says it here too
  }

  $('#download-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('#d-urls').value.trim();
    if (slip('d', text, !text)) return;
    if (!text) { formError('d', 'Paste at least one link', { empty: true }); return; }
    await pressed('d', text, async () => {
      if (!await startDownloads(text)) return false;
      takeOut($('#d-urls'), text);
      return true;
    });
  });

  function addDownloadCard(job, options, atEnd = false) {
    const card = h('article', { class: 'card result' });
    const entry = { card, job, options };
    dCards.set(job.id, entry);
    atEnd ? $('#d-results').append(card) : $('#d-results').prepend(card);
    $('#d-head').hidden = false;
    watch(job, j => { entry.job = j; renderDownload(entry); });
  }
  function removeDownload(entry) {
    dCards.delete(entry.job.id);
    forget(entry.job.id);
    entry.card.remove();
    $('#d-head').hidden = dCards.size === 0;
  }
  async function retryDownload(entry) {
    if (entry.retrying) return;
    entry.retrying = true;
    try {
      const { jobs } = await startJobs({ type: 'download', urls: entry.job.url, options: entry.options });
      removeDownload(entry);
      jobs.forEach(j => { addDownloadCard(j, entry.options); remember(j.id, 'download', entry.options, j.url); });
    } catch (err) { toastError(err.message); }
    finally { entry.retrying = false; }
  }
  const openFolder = path => api.post('/api/open-folder', path ? { path } : {}).catch(err => toastError(err.message));

  function renderDownload(entry) {
    const { card, job } = entry;
    if (!isFinal(job)) {
      if (card.dataset.state !== 'running') { card.replaceChildren(linkHeader(job.url)); card.dataset.state = 'running'; }
      updateProgress(card, job, () => cancelJob(job.id));
      return;
    }
    card.dataset.state = job.status;
    if (job.status !== 'done') {
      card.replaceChildren(linkHeader(job.url), errorBox(job, { onRetry: () => retryDownload(entry), onRemove: () => removeDownload(entry) }));
      return;
    }
    const r = job.result;
    // The buttons are one group, so in a narrow window they move under the name together instead of pushing
    // the row past the edge of the page.
    const files = h('div', { class: 'files' }, r.files.map(f => h('div', { class: 'file saved-file' },
      icon(f.kind === 'audio' ? 'audio' : f.kind === 'image' ? 'image' : 'video'),
      h('span', { class: 'name', title: f.name, text: f.name }),
      h('span', { class: 'muted small num', text: fmt.bytes(f.size) }),
      h('span', { class: 'file-actions' },
        h('a', { class: 'btn small ghost', href: f.url, target: '_blank', rel: 'noopener' }, icon('play'), 'Open'),
        btn('Show in folder', () => openFolder(f.path), 'btn small ghost', 'folder'),
        h('a', { class: 'btn small ghost', href: f.url + '?download=1', download: f.name }, icon('download'), 'Save copy')))));
    card.replaceChildren(
      h('div', { class: 'result-top' },
        img(r.thumbnail, r.platform === 'tiktok' || r.platform === 'instagram' ? 'thumb tall' : 'thumb'),
        h('div', { class: 'result-title' },
          h('div', { class: 'meta' }, platformTag(r.platform, r.platform_name), r.author && h('span', { text: r.author }),
            r.duration && h('span', { text: fmt.dur(r.duration) }),
            h('span', null, icon('check'), r.files.length === 1 ? 'Saved' : `${r.files.length} files saved`)),
          h('h3', null, h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', text: r.title })))),
      files,
      (r.notes || []).length ? h('ul', { class: 'notes' }, r.notes.map(noteItem)) : null,
      h('div', { class: 'toolbar' }, h('span', { class: 'grow' }),
        // One video (not a whole playlist or profile): its transcript or description is a click away
        r.url && r.files.filter(f => f.kind !== 'image').length === 1 ? nextSteps(r, ['transcripts', 'describe']) : null,
        btn('Remove from list', () => removeDownload(entry), 'btn small ghost')));
    $$('.meta svg', card).forEach(s => s.classList.add('ok-icon'));
  }
  $('#d-clear').addEventListener('click', () => { for (const e of [...dCards.values()]) if (isFinal(e.job)) removeDownload(e); });
  $('#d-open-folder').addEventListener('click', () => openFolder());

  // ------------------------------------------------------------------ describe a video
  const vCards = new Map();
  const vUploader = makeUploader('v', { videoOnly: true, max: 10, onChange: () => formError('v') });
  const V_FIELDS = [['shot', 'Shot'], ['action', 'What happens'], ['people', 'People'], ['objects', 'Items'],
    ['on_screen_text', 'On-screen text'], ['editing', 'Editing'], ['sound', 'Sound']];
  const CLAUDE_NAMES = { 'claude-opus-5-5': 'Claude Opus 5.5', 'claude-sonnet-5-5': 'Claude Sonnet 5.5', 'claude-haiku-5-5': 'Claude Haiku 5.5' };
  // Rough cost at Standard detail with Opus, from frames × image tokens plus the written output.
  const CLAUDE_PRICE_SHARE = { 'claude-opus-5-5': 1, 'claude-sonnet-5-5': 0.5, 'claude-haiku-5-5': 0.025 };

  // 0:07, or 0:07.5 when the moment starts between seconds.
  function vClock(sec) {
    if (!isNum(sec)) return '–';
    const whole = Math.floor(sec + 1e-6), tenth = Math.floor((sec - whole) * 10 + 1e-6);
    return fmt.dur(whole) + (tenth > 0 ? '.' + tenth : '');
  }
  // ". Text on screen: A | B" for a frame's label, when the text reader found words in it ('' otherwise).
  function onScreenWords(frame) {
    const words = (Array.isArray(frame && frame.ocr) ? frame.ocr : []).filter(w => typeof w === 'string' && w.trim());
    return words.length ? '. Text on screen: ' + words.join(' | ') : '';
  }
  const money = usd => (usd < 0.01 ? '< $0.01' : '$' + (usd < 10 ? usd.toFixed(2) : usd.toFixed(0)));
  const oneDecimal = x => nf.format(Math.round(x * 10) / 10); // 4, or 6.7 when not whole

  function speechLabel(r, segs) {
    switch (r.speech_status) {
      case 'captions': return 'Speech: captions';
      case 'transcribed': return 'Speech: ' + ((r.transcript && r.transcript.source) || 'transcribed');
      case 'none_found': return 'No speech found';
      case 'no_audio': return 'No sound';
      case 'failed': return 'Speech not transcribed (see notes)';
      default: return segs.length ? 'Speech: ' + r.transcript.source : 'No speech found'; // saved before speech_status
    }
  }

  // Claude works with a saved key, or without one after a sign-in with Anthropic's own tool (or ANTHROPIC_API_KEY),
  // unless Anthropic turned it down the last time it was checked.
  const claudeReady = () => !!((SETTINGS && SETTINGS.anthropic_api_key_set) || (STATUS && STATUS.claude_ready))
    && !keyRefused('anthropic_api_key');
  // The AIs for Describe video that need a key, with their key, their name and their company.
  const AI_KEYS = { claude: 'anthropic_api_key', gemini: 'gemini_api_key', openai: 'openai_api_key' };
  const AI_NAMES = { claude: 'Claude', gemini: 'Gemini', openai: 'OpenAI' };
  const AI_COMPANIES = { claude: 'Anthropic', gemini: 'Google', openai: 'OpenAI' };
  // Whether an AI for Describe video can run as far as its key goes (No AI and Ollama need none).
  function aiReady(p) {
    if (p === 'claude') return claudeReady();
    return !(p in AI_KEYS) || (!!(SETTINGS && SETTINGS[AI_KEYS[p] + '_set']) && !keyRefused(AI_KEYS[p]));
  }
  // A saved key for that AI that its company turned down the last time it was checked.
  const aiKeyRefused = p => p in AI_KEYS && !!(SETTINGS && SETTINGS[AI_KEYS[p] + '_set']) && keyRefused(AI_KEYS[p]);

  function aiNote() {
    const note = $('#v-ai-note');
    const p = $('#v-provider').value;
    const s = SETTINGS || {};
    note.classList.remove('warn');
    let parts;
    if (aiKeyRefused(p)) {
      note.classList.add('warn');
      parts = [`${AI_COMPANIES[p]} didn't accept your ${AI_NAMES[p]} key. `, noteLink('Paste it again', () => openKeySettings(p))];
    } else if (p === 'claude') {
      const model = s.claude_model || 'claude-opus-5-5';
      if (!claudeReady()) {
        note.classList.add('warn');
        parts = ['Claude needs a key, paid per use. ', noteLink('Add a Claude key', () => openKeySettings('claude')), '. Want it free? ',
          noteLink('Use Gemini', useGemini), s.gemini_api_key_set ? ' (its key is saved)' : ' (free key from Google)',
          ', or pick No AI for frames and the transcript only.'];
      } else {
        const share = CLAUDE_PRICE_SHARE[model] ?? 1;
        parts = [`${CLAUDE_NAMES[model] || model}. Rough cost at Standard detail: about ${money(0.3 * share)} for a 1-minute Short and ${money(1 * share)} for a 10-minute video. `
          + 'High sends up to 2× the frames and Maximum up to 4×. The exact cost is shown when it finishes.'];
      }
    } else if (p === 'gemini') {
      parts = s.gemini_api_key_set
        ? [`Gemini (${s.gemini_model || 'default model'}). On the free tier, long videos wait between parts when Google asks the app to slow down.`]
        : ["Gemini needs a key. It's free from Google. ", noteLink('Add a Gemini key', () => openKeySettings('gemini'))];
      if (!s.gemini_api_key_set) note.classList.add('warn');
    } else if (p === 'openai') {
      parts = s.openai_api_key_set
        ? [`OpenAI (${s.openai_vision_model || 'default model'}). Paid per use from your OpenAI account.`]
        : ['OpenAI needs a key, paid per use. ', noteLink('Add an OpenAI key', () => openKeySettings('openai'))];
      if (!s.openai_api_key_set) note.classList.add('warn');
    } else if (p === 'ollama') {
      parts = [`Ollama on this computer (${s.ollama_model || 'qwen3-vl'}). Free and private; Ollama must be running with that model downloaded. Slow without a strong graphics card.`];
    } else {
      parts = ['No AI: you get the frames on a timeline with the transcript, but nothing written about them.'];
    }
    replaceKids(note, parts);
  }
  /* "Use Gemini" in the note changes this tab's menu, and the note follows it. When Gemini's key is saved and the
     AI saved for Describe video can't run, Gemini is saved as the default too, as after a key that works (see
     useWorkingAI), so it is still picked after a reload. */
  function useGemini() {
    $('#v-provider').value = 'gemini';
    aiNote();
    ($('a', $('#v-ai-note')) || $('#v-provider')).focus(); // the link that was clicked is gone
    return useWorkingAI('gemini');
  }
  // The AI menu says which AIs are ready to use. Only the words change: the values stay the same.
  function providerLabels() {
    if (!SETTINGS) return;
    for (const o of $('#v-provider').options) {
      if (!(o.value in AI_KEYS)) continue;
      if (o.dataset.label == null) o.dataset.label = o.text;
      o.text = `${o.dataset.label} (${aiReady(o.value) ? 'ready' : aiKeyRefused(o.value) ? 'key not accepted' : 'needs a key'})`;
    }
  }
  $('#v-provider').addEventListener('change', aiNote);

  $('#describe-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('#v-urls').value.trim(), files = vUploader.ready(), upTo = vUploader.mark();
    const what = JSON.stringify([text, files.map(f => f.id), vUploader.count()]);
    if (slip('v', what, !text && !vUploader.count())) return;
    if (vUploader.busy()) { formError('v', waitForUploads(vUploader), { tie: false }); return; }
    if (!text && !files.length) { formError('v', 'Paste a link or choose a video file', { empty: true }); return; }
    const options = {
      detail: $('#v-detail').value,
      provider: $('#v-provider').value,
      language: $('#v-language').value.trim() || 'English',
      force_ai: $('#v-force-ai').checked,
    };
    await pressed('v', what, async () => {
      try {
        const { jobs } = await startJobs({ type: 'describe', urls: text, uploads: files.map(f => f.id), options });
        takeOut($('#v-urls'), text);
        vUploader.clear(upTo);
        for (const job of jobs.slice().reverse()) { addDescribeCard(job, options); remember(job.id, 'describe', options, job.url); }
        formError('v');
        return true;
      } catch (err) { formError('v', err.message); return false; }
    });
  });

  // saved: for a description opened from Earlier descriptions, { from: its JSON's link, at: when it was saved }.
  function addDescribeCard(job, options, atEnd = false, saved = null) {
    const card = h('article', { class: 'card result describe' });
    const entry = { card, job, options, saved, result: null };
    vCards.set(job.id, entry);
    atEnd ? $('#v-results').append(card) : $('#v-results').prepend(card);
    $('#v-head').hidden = false;
    watch(job, j => { entry.job = j; renderDescribe(entry); });
    return entry;
  }

  function removeDescribe(entry, keepUpload = false) {
    if (!keepUpload) dropUpload(entry.job);
    vCards.delete(entry.job.id);
    forget(entry.job.id);
    entry.card.remove();
    $('#v-head').hidden = vCards.size === 0;
  }

  async function retryDescribe(entry) {
    if (entry.retrying) return;
    entry.retrying = true;
    try {
      const target = entry.job.upload_id ? { uploads: [entry.job.upload_id] } : { urls: entry.job.url };
      const { jobs } = await startJobs({ type: 'describe', ...target, options: entry.options });
      removeDescribe(entry, true);
      jobs.forEach(j => { addDescribeCard(j, entry.options); remember(j.id, 'describe', entry.options, j.url); });
    } catch (err) { toastError(err.message); }
    finally { entry.retrying = false; }
  }

  function renderDescribe(entry) {
    const { card, job } = entry;
    if (!isFinal(job)) {
      if (card.dataset.state !== 'running') { card.replaceChildren(linkHeader(job.url, !!job.upload_id)); card.dataset.state = 'running'; }
      updateProgress(card, job, () => cancelJob(job.id));
      return;
    }
    const finished = card.dataset.state === 'running'; // just now, rather than before the page was opened
    card.dataset.state = job.status;
    if (job.status !== 'done') {
      card.replaceChildren(linkHeader(job.url, !!job.upload_id), errorBox(job, { onRetry: () => retryDescribe(entry), onRemove: () => removeDescribe(entry) }));
      return;
    }
    entry.result = job.result;
    drawDescription(entry);
    const files = (!entry.saved && job.result && job.result.files) || {};
    if (!files.json) return; // opened from Earlier, or not saved
    markSaved(job.id);
    if (finished) earlierChanged('descriptions'); // saved: Earlier descriptions has one more
  }

  function momentText(m) {
    const lines = [`[${vClock(m.start)} - ${vClock(m.end)}]`];
    for (const [key, label] of V_FIELDS) if (m[key]) lines.push(`${label}: ${m[key]}`);
    if (m.speech) lines.push(`Said: "${m.speech}"`);
    return lines.join('\n');
  }

  async function copyFile(url) {
    const text = fetch(url).then(r => { if (!r.ok) throw new Error(); return r.text(); });
    text.catch(() => {});
    // Handing the clipboard a promise keeps the click's permission while the file loads (Safari needs this).
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      try {
        await navigator.clipboard.write([new ClipboardItem({ 'text/plain': text.then(t => new Blob([t], { type: 'text/plain' })) })]);
        toast('Copied to clipboard');
        return;
      } catch { /* fall back to copying once the file has loaded */ }
    }
    try { await copyText(await text); } catch { toastError("Couldn't read the saved file. Was it moved or deleted?"); }
  }

  /* "Copy A/V table": the A/V script's table (describe.py to_av_script, as Time | What's seen | What's heard) on the
     clipboard twice over: as a table (HTML), which Google Docs and Word paste as a table, and as text with a tab
     between the columns, which a spreadsheet pastes into columns. Every cell is written as text (textContent) and
     the browser writes out the table (XMLSerializer), so nothing in a description can turn into markup. */
  function avRows(r) {
    // [time, what's seen, what's heard], each a list of lines: [label or null, text, in italics]
    return (r.moments || []).filter(m => m && typeof m === 'object').map(m => {
      const seen = [m.shot, m.action].filter(Boolean).map(x => [null, String(x)]);
      for (const [key, label] of V_FIELDS) if (!['shot', 'action', 'sound'].includes(key) && m[key]) seen.push([label, String(m[key])]);
      const heard = [m.speech ? [null, `“${m.speech}”`] : [null, '(no speech)', true]];
      if (m.sound) heard.push(['Sound', String(m.sound)]);
      return [`${vClock(m.start)}–${vClock(m.end)}`, seen, heard];
    });
  }
  function avTable(r) {
    const style = 'border:1px solid #999;padding:6px 8px;vertical-align:top;text-align:left';
    const broken = text => String(text).split(/\r?\n/).flatMap((t, i) => (i ? [h('br'), t] : [t])); // a line break stays one
    const cell = lines => h('td', { style }, lines.flatMap(([label, text, em], i) => [i ? h('br') : null,
      ...(label ? [h('b', { text: label + ':' }), ' ', ...broken(text)] : em ? [h('i', null, broken(text))] : broken(text))]));
    const head = ['Time', "What's seen", "What's heard"];
    const rows = avRows(r);
    const table = h('table', { style: 'border-collapse:collapse' },
      h('thead', null, h('tr', null, head.map(t => h('th', { style: style + ';background:#eee', text: t })))),
      h('tbody', null, rows.map(([time, seen, heard]) => h('tr', null, cell([[null, time]]), cell(seen), cell(heard)))));
    const plain = lines => lines.map(([label, text]) => (label ? `${label}: ${text}` : text)).join('\n');
    const tsvCell = text => { const t = text.replace(/\t/g, ' '); return /[\n"]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
    const tsv = [head, ...rows.map(([time, seen, heard]) => [time, plain(seen), plain(heard)])]
      .map(row => row.map(tsvCell).join('\t')).join('\n');
    return { html: new XMLSerializer().serializeToString(table), tsv };
  }
  async function copyAvTable(r) {
    const { html, tsv } = avTable(r);
    const done = 'Table copied. Paste it into Google Docs or Word.';
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      try {
        await navigator.clipboard.write([new ClipboardItem({
          'text/html': new Blob([html], { type: 'text/html' }), 'text/plain': new Blob([tsv], { type: 'text/plain' }) })]);
        toast(done);
        return;
      } catch { /* the older way below */ }
    }
    // Without ClipboardItem: copying something hands both versions to the clipboard on the way
    const put = e => { e.clipboardData.setData('text/html', html); e.clipboardData.setData('text/plain', tsv); e.preventDefault(); };
    const holder = h('textarea', { style: 'position:fixed;opacity:0', 'aria-hidden': 'true' });
    holder.value = tsv;
    document.body.append(holder);
    holder.select();
    document.addEventListener('copy', put);
    let ok = false;
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    document.removeEventListener('copy', put);
    holder.remove();
    if (ok) toast(done);
    else toastError("Couldn't copy the table. Open the A/V script and copy it from there.");
  }

  function drawDescription(entry) {
    const r = entry.result;
    entry.redrawHook = null; // set with the summary's hook line
    const moments = r.moments || [];
    const vid = r.platform === 'youtube' ? youtubeId(r.url || '') : null;
    const tall = r.height > r.width;
    const files = r.files || {};
    const cost = r.usage && isNum(r.usage.cost_usd) ? r.usage.cost_usd : null;
    const tokens = r.usage ? `${fmt.int(r.usage.input_tokens)} tokens in, ${fmt.int(r.usage.output_tokens)} out` : '';
    const segs = (r.transcript && r.transcript.segments) || [];

    const chips = h('div', { class: 'chips' },
      h('span', { class: 'chip' }, h('b', { text: fmt.int(moments.length) }), moments.length === 1 ? ' moment' : ' moments'),
      h('span', { class: 'chip', title: 'Still frames the AI looked at' }, h('b', { text: fmt.int(r.frames_used) }), ' frames'),
      isNum(r.frame_interval) && r.frame_interval > 0 && h('span', { class: 'chip', title: 'Time between the regular frames. More are taken right after each cut.' },
        'A frame every ', h('b', { text: oneDecimal(r.frame_interval) }), ' s'),
      h('span', { class: 'chip', text: r.provider === 'none' || !r.described_by ? 'No AI' : 'By ' + r.described_by }),
      h('span', { class: 'chip', title: (r.transcript && r.transcript.source) || null, text: speechLabel(r, segs) }),
      cost != null && h('span', { class: 'chip', title: tokens }, '≈ ', h('b', { text: money(cost) })),
      cost == null && r.usage && h('span', { class: 'chip', text: tokens }),
      isNum(r.seconds) && h('span', { class: 'chip', text: 'took ' + fmt.dur(r.seconds) }));
    const meta = h('div', { class: 'meta' },
      platformTag(r.platform === 'upload' ? 'other' : r.platform, r.platform_name),
      r.author && (r.author_url ? h('a', { href: r.author_url, target: '_blank', rel: 'noopener noreferrer', text: r.author }) : h('span', { text: r.author })),
      isNum(r.duration) && h('span', { text: fmt.dur(r.duration) }),
      r.width && r.height ? h('span', { text: `${r.width}×${r.height}` }) : null,
      r.timestamp ? h('span', { text: fmt.date(r.timestamp) }) : null);
    const top = h('div', { class: 'result-top' },
      img(r.thumbnail, tall ? 'thumb tall' : 'thumb'),
      h('div', { class: 'result-title' }, meta,
        h('h3', null, r.url ? h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', text: r.title }) : r.title),
        chips));
    // A description opened from Earlier descriptions says when it was saved
    const savedOn = entry.saved && savedDay(entry.saved.at, true);
    const notes = savedOn || (r.notes || []).length
      ? h('ul', { class: 'notes' }, savedOn && h('li', { text: `Saved on ${savedOn}.` }), (r.notes || []).map(noteItem)) : null;
    const dl = (f, label, title) => f && f.url && h('a', { class: 'btn small ghost', href: f.url + '?download=1', download: f.name, title }, icon('download'), label);
    const toolbar = h('div', { class: 'toolbar' },
      files.txt && btn('Copy all', () => copyFile(files.txt.url), 'btn small', 'copy'),
      h('span', { class: 'grow' }),
      !entry.job.upload_id && r.platform !== 'upload' && r.url ? nextSteps(r, ['download', 'channel']) : null,
      dl(files.csv, 'Shot list (spreadsheet)', 'One row per moment. Opens in Excel or Google Sheets.'),
      dl(files.av, 'A/V script', "What's seen beside what's heard, as a page to open, print, or copy into Google Docs or Word."),
      moments.length ? btn('Copy A/V table', () => copyAvTable(r), 'btn small ghost', 'copy',
        { title: "A table of what's seen and what's heard, ready to paste into Google Docs or Word." }) : null,
      dl(files.txt, '.txt'), dl(files.md, '.md'), dl(files.srt, '.srt'), dl(files.json, '.json'),
      (files.txt || files.json) && btn('Show in folder', () => openFolder((files.txt || files.json).path), 'btn small ghost', 'folder'),
      btn('Remove', () => removeDescribe(entry), 'btn small ghost danger'));

    // ---- timeline
    const momentEls = [];
    const timeLink = (sec, label) => (vid
      ? h('a', { class: 'ts', href: `https://www.youtube.com/watch?v=${vid}&t=${Math.floor(sec)}s`, target: '_blank', rel: 'noopener noreferrer', title: 'Open the video at this point', text: label })
      : h('span', { class: 'ts', text: label }));
    const list = h('div', { class: 'moments' });
    moments.forEach((m, i) => {
      const frames = m.frames || [];
      const first = frames[0];
      const strip = frames.length > 1 ? h('div', { class: 'strip' },
        frames.slice(1, 9).map(f => h('a', { href: f.url, target: '_blank', rel: 'noopener', title: 'Frame at ' + vClock(f.t) + onScreenWords(f) },
          h('img', { src: f.url, alt: 'Frame at ' + vClock(f.t) + onScreenWords(f), loading: 'lazy' }))),
        frames.length > 9 && h('span', { class: 'muted small', text: `+${frames.length - 9}` })) : null;
      const fields = h('dl', { class: 'fields' }, V_FIELDS.filter(([k]) => m[k]).map(([k, label]) =>
        [h('dt', { text: label }), h('dd', { class: k === 'on_screen_text' ? 'onscreen' : null, text: m[k] })]).flat());
      const el = h('section', { class: 'moment' + (tall ? ' tall' : ''), 'data-start': m.start },
        h('div', { class: 'shot' },
          first && h('a', { href: first.url, target: '_blank', rel: 'noopener', title: 'Open this frame full size' + onScreenWords(first) },
            h('img', { src: first.url, alt: 'Frame at ' + vClock(first.t) + onScreenWords(first), loading: 'lazy' })),
          strip),
        h('div', { class: 'body' },
          h('div', { class: 'when' },
            h('span', { class: 'idx', text: '#' + (i + 1) }),
            timeLink(m.start, vClock(m.start)), h('span', { class: 'muted', text: ' – ' + vClock(m.end) }),
            h('span', { class: 'grow' }),
            btn('Copy', () => copyText(momentText(m)), 'btn small ghost', 'copy', { 'aria-label': `Copy moment ${i + 1}` })),
          m.missing && h('p', { class: 'muted small', text: "The AI didn't describe this part (see the notes above)." }),
          fields.childElementCount ? fields : null,
          m.speech && h('blockquote', { class: 'speech' }, h('span', { class: 'said', text: 'Said: ' }), m.speech)));
      el.dataset.search = (momentText(m)).toLowerCase();
      momentEls.push(el);
      list.append(el);
    });
    const count = h('span', { class: 'muted small' });
    const search = h('input', { type: 'search', class: 'short', placeholder: 'Find in the timeline…', 'aria-label': 'Find in the timeline' });
    const filter = () => {
      const q = search.value.trim().toLowerCase();
      let shown = 0;
      for (const el of momentEls) { const ok = !q || el.dataset.search.includes(q); el.hidden = !ok; if (ok) shown++; }
      count.textContent = q ? `${shown} of ${momentEls.length}` : '';
    };
    search.addEventListener('input', filter);
    const timeline = h('details', { class: 'section', open: true },
      h('summary', null, h('span', { text: `Timeline: ${moments.length} ${moments.length === 1 ? 'moment' : 'moments'}` })),
      moments.length > 3 && h('div', { class: 'toolbar slim' }, search, count),
      list);

    function jumpTo(sec) {
      if (search.value) { search.value = ''; filter(); }
      timeline.open = true;
      let target = momentEls[0];
      for (const el of momentEls) if (Number(el.dataset.start) <= sec + 0.05) target = el;
      if (!target) return;
      scrollPage(target, { block: 'center' });
      flash(target);
    }

    const jumpBtn = (sec, label) => h('button', { type: 'button', class: 'linkish ts', title: 'Show in the timeline', onclick: () => jumpTo(sec), text: label || vClock(sec) });
    const timedSection = (rows, title, open = true) => rows.length ? h('details', { class: 'section', open },
      h('summary', null, h('span', { text: `${title} (${rows.length})` })),
      // A time (when known) beside what happens then, like the fields of a moment.
      h('dl', { class: 'fields time-rows' }, rows.map(([time, what]) => [h('dt', null, time), h('dd', null, what)]).flat())) : null;

    // ---- overall summary
    let summary = null;
    const s = r.summary;
    // Everyone the AI kept track of stands in when the summary has no people (or there is no summary).
    const people = (s && s.people && s.people.length ? s.people : r.people || []).filter(p => p && p.label);
    const peopleList = people.length ? h('ul', null, people.map(p => h('li', null, h('b', { text: p.label }), p.description ? ' – ' + p.description : ''))) : null;
    if (s) {
      const block = (title, text) => text && h('div', { class: 'sum-block' }, h('h4', { text: title }), h('p', { text }));
      // Under the AI's note on the hook: what's said in the first seconds (the hook length picked on transcript cards)
      const saidHook = () => {
        const sec = segs.length ? hookSeconds(videoLength({ duration: r.duration, segments: segs })) : null;
        if (!sec) return null;
        const hook = hookOf(segs, sec);
        if (!hook.words) return h('p', { class: 'said-hook muted', text: `Nothing is said in the first ${sec} s.` });
        const words = `${fmt.int(hook.words)} ${hook.words === 1 ? 'word' : 'words'}`;
        return h('div', { class: 'said-hook' },
          h('div', { class: 'said-head' }, h('span', { text: `Said in the first ${sec} s:` }),
            btn('Copy', () => copyText(hook.text, `Hook copied (${words})`), 'btn small ghost', 'copy', { 'aria-label': `Copy what's said in the first ${sec} s` })),
          h('p', { text: hook.text }));
      };
      let said = saidHook();
      const hookBlock = (s.hook || said) && h('div', { class: 'sum-block' }, h('h4', { text: 'Hook (first seconds)' }), s.hook && h('p', { text: s.hook }), said);
      entry.redrawHook = () => {
        const next = saidHook();
        if (said && next) said.replaceWith(next);
        else if (said) said.remove();
        else if (next && hookBlock) hookBlock.append(next);
        said = next;
      };
      summary = h('details', { class: 'section summary-box', open: true },
        h('summary', null, h('span', { text: 'Summary' })),
        s.overview && h('p', { class: 'overview', text: s.overview }),
        h('div', { class: 'sum-grid' },
          hookBlock,
          block('Settings', s.settings),
          block('Visual style', s.visual_style),
          block('Sound', s.sound),
          peopleList && h('div', { class: 'sum-block' }, h('h4', { text: 'People' }), peopleList)),
        s.key_moments?.length ? h('div', { class: 'sum-block' }, h('h4', { text: 'Key moments' }),
          h('ul', { class: 'key-moments' }, s.key_moments.map(k => h('li', null, jumpBtn(k.time), ' ', k.what)))) : null);
    } else if (peopleList) {
      summary = h('details', { class: 'section summary-box', open: true },
        h('summary', null, h('span', { text: 'People' })), h('div', { class: 'sum-block' }, peopleList));
    }

    // ---- pacing: how fast it is edited
    let pacing = null;
    const pc = r.pacing;
    if (pc && isNum(pc.cuts)) {
      const approx = pc.measured === false && h('span', { class: 'muted', title: "Counted from where the moments start, because the cuts couldn't be measured in the video.", text: ' (approximate)' });
      const lines = [];
      if (pc.cuts > 0) {
        const bits = [`${fmt.int(pc.cuts)} ${pc.cuts === 1 ? 'cut' : 'cuts'}`];
        if (isNum(pc.cuts_per_minute)) bits.push(`${oneDecimal(pc.cuts_per_minute)} a minute`);
        if (isNum(pc.average_shot)) bits.push(`a shot lasts ${oneDecimal(pc.average_shot)} s on average` + (isNum(pc.median_shot) ? ` (median ${oneDecimal(pc.median_shot)} s)` : ''));
        lines.push(h('li', null, bits.join(' · '), approx));
        // Only the windows that fit inside the video (in a 20 s video, "the first 30 seconds" is all of it).
        const early = [[5, pc.first_5s], [10, pc.first_10s], [30, pc.first_30s]].filter(([w, n]) => isNum(n) && !(isNum(r.duration) && r.duration <= w));
        if (early.length) lines.push(h('li', { text: `Cuts in the first ${early.map(e => e[0]).join(' / ')} seconds: ${early.map(e => e[1]).join(' / ')}` }));
        const longest = (pc.longest || []).filter(x => x && isNum(x.start) && isNum(x.end));
        if (longest.length) {
          lines.push(h('li', null, longest.length === 1 ? 'Longest shot: ' : 'Longest shots: ', longest.map((x, i) => [i ? ', ' : '',
            jumpBtn(x.start, `${vClock(x.start)}–${vClock(x.end)}`), ` (${oneDecimal(isNum(x.seconds) ? x.seconds : x.end - x.start)} s)`]).flat()));
        }
      } else lines.push(h('li', null, 'No cuts: the video is one continuous shot', approx));
      pacing = h('details', { class: 'section', open: true }, h('summary', null, h('span', { text: 'Pacing' })), h('ul', { class: 'facts' }, lines));
    }

    // ---- b-roll ideas, items and the sound timeline
    const bRoll = timedSection((s && Array.isArray(s.b_roll) ? s.b_roll : []).filter(b => b && (b.shows || b.search_terms)).map(b => [
      isNum(b.time) ? jumpBtn(b.time) : null,
      [b.shows && h('div', { text: b.shows }),
        b.search_terms && h('div', { class: 'search-words' },
          h('span', { class: 'muted', text: 'Search words:' }), h('span', { class: 'terms', text: b.search_terms }),
          btn('Copy', () => copyText(b.search_terms), 'btn small ghost', 'copy', { 'aria-label': 'Copy the search words: ' + b.search_terms }))],
    ]), 'B-roll and stock footage ideas');
    const items = timedSection((s && Array.isArray(s.items) ? s.items : []).filter(it => it && it.item)
      .map(it => [isNum(it.time) ? jumpBtn(it.time) : null, it.item]), 'Items and products');
    const soundRows = (Array.isArray(r.sounds) ? r.sounds : []).filter(x => x && isNum(x.start) && x.label);
    const sounds = timedSection(soundRows.map(x => [jumpBtn(x.start, isNum(x.end) ? `${vClock(x.start)}–${vClock(x.end)}` : vClock(x.start)), x.label]),
      'Sounds', soundRows.length <= 12);
    // Text read from the frames themselves (null when the text reader didn't run).
    const textRows = (Array.isArray(r.on_screen_text) ? r.on_screen_text : [])
      .filter(x => x && isNum(x.start) && typeof x.text === 'string' && x.text.trim());
    const onScreen = timedSection(textRows.map(x => [
      jumpBtn(x.start, isNum(x.end) && x.end > x.start ? `${vClock(x.start)}–${vClock(x.end)}` : vClock(x.start)),
      h('div', { class: 'read-text' }, h('span', { text: x.text }),
        btn('Copy', () => copyText(x.text), 'btn small ghost', 'copy', { 'aria-label': 'Copy the text: ' + x.text }))]),
    'On-screen text, word for word', textRows.length <= 12);

    // ---- full transcript, with a transcript card's tools: its words and speed, Copy, Copy with times and .txt
    let transcript = null;
    if (segs.length) {
      const tr = r.transcript || {};
      // A description saved before it had the clean text: its lines, joined the same way
      const said = typeof tr.text === 'string' && tr.text.trim() ? tr.text : joinLines(segs.map(sg => sg.text));
      const trStats = tr.stats && typeof tr.stats === 'object' ? tr.stats : {};
      const words = isNum(trStats.words) ? trStats.words : countWords(said);
      const wpm = isNum(trStats.wpm) && trStats.wpm > 0 ? trStats.wpm
        : isNum(r.duration) && r.duration >= 5 && words ? Math.round(words / (r.duration / 60)) : null;
      const paras = (Array.isArray(tr.paragraphs) ? tr.paragraphs : []).filter(p => p && isNum(p.start) && typeof p.text === 'string');
      /* The paragraphs each with the time it starts (or every line with its time, before there were paragraphs), in
         whole seconds as on transcript cards (and in what Claude is given): "[0:22] And here's the strange part…" */
      const withTimes = () => (paras.length ? paras.map(p => `[${tsLabel(p.start)}] ${p.text}`).join('\n\n')
        : segs.map(sg => `[${tsLabel(sg.start)}] ${sg.text}`).join('\n'));
      const header = () => transcriptHeader({ title: r.title, url: r.url, author: r.author, platform_name: r.platform_name,
        duration: r.duration, stats: { words, wpm }, source: tr.source });
      transcript = h('details', { class: 'section said' },
        h('summary', null, h('span', { text: `Transcript: ${segs.length} lines` })),
        h('div', { class: 'said-tools' },
          h('div', { class: 'chips' },
            h('span', { class: 'chip' }, h('b', { text: fmt.int(words) }), words === 1 ? ' word' : ' words'),
            wpm && h('span', { class: 'chip', title: `Words a minute in this video. At this speed, a 10-minute video is about ${fmt.int(wpm * 10)} words.` },
              h('b', { text: wpm }), ' words a minute')),
          h('span', { class: 'grow' }),
          btn('Copy', () => copyText(said), 'btn small', 'copy', { 'aria-label': "Copy what's said" }),
          btn('Copy with times', () => copyText(withTimes()), 'btn small ghost', 'copy',
            { title: paras.length ? 'Clean paragraphs, each with the time it starts' : 'Every line, with the time it starts' }),
          btn('.txt', () => saveFile(`${safeName(r.title)} - transcript.txt`, header() + '\n\n' + said), 'btn small ghost', 'download',
            { title: "What's said, as a text file" })),
        h('div', { class: 'transcript', tabindex: '0', 'data-wpm': wpm || null },
          segs.map(sg => [timeLink(sg.start, `[${vClock(sg.start)}]`), ' ', sg.text + '\n']).flat()));
    }

    entry.card.replaceChildren(...[top, notes, toolbar, summary, pacing, bRoll, items, sounds, onScreen, timeline, transcript].filter(Boolean));
  }

  $('#v-clear').addEventListener('click', () => { for (const e of [...vCards.values()]) if (isFinal(e.job)) removeDescribe(e); });

  /* "Copy all" and "Download all (.txt)" over the descriptions: each finished card's description.txt, in the order
     shown, with the separator line the transcripts use. One that can't be read (its folder moved or deleted) is left
     out, and the message says so. */
  function finishedDescriptions() {
    return [...$('#v-results').children].map(c => [...vCards.values()].find(e => e.card === c))
      .filter(e => e && e.result && e.result.files && e.result.files.txt && e.result.files.txt.url);
  }
  async function readDescriptions(list) {
    const texts = await Promise.all(list.map(e => fetch(e.result.files.txt.url)
      .then(res => (res.ok ? res.text() : null)).catch(() => null)));
    const read = texts.filter(t => t != null);
    return { text: read.join('\n\n' + '='.repeat(64) + '\n\n'), read: read.length, missed: texts.length - read.length };
  }
  const unread = n => (n === 1 ? "1 description couldn't be read. Was its folder moved or deleted?"
    : `${n} descriptions couldn't be read. Were their folders moved or deleted?`);
  const copiedDescriptions = n => `Copied ${n} ${n === 1 ? 'description' : 'descriptions'}`;
  $('#v-copy-all').addEventListener('click', async () => {
    const list = finishedDescriptions();
    if (!list.length) { toastError('No finished descriptions yet'); return; }
    const all = readDescriptions(list);
    // Handing the clipboard a promise keeps the click's permission while the files load (as copyFile does)
    let copied = false;
    if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
      try {
        await navigator.clipboard.write([new ClipboardItem({ 'text/plain': all.then(a => {
          if (!a.read) throw new Error('nothing read');
          return new Blob([a.text], { type: 'text/plain' });
        }) })]);
        copied = true;
      } catch { /* below */ }
    }
    const a = await all;
    if (!a.read) { toastError(unread(a.missed)); return; }
    const said = a.missed ? `${copiedDescriptions(a.read)}. ${unread(a.missed)}` : copiedDescriptions(a.read);
    if (copied) { if (a.missed) toastError(said); else toast(said); } // some couldn't be read: that's a problem
    else await copyText(a.text, said, !!a.missed);
  });
  $('#v-save-all').addEventListener('click', async () => {
    const list = finishedDescriptions();
    if (!list.length) { toastError('No finished descriptions yet'); return; }
    const a = await readDescriptions(list);
    if (!a.read) { toastError(unread(a.missed)); return; }
    saveFile(`descriptions-${new Date().toISOString().slice(0, 10)}.txt`, a.text);
    if (a.missed) toastError(unread(a.missed));
  });

  // ------------------------------------------------------------------ earlier transcripts and descriptions
  /* "Earlier transcripts" and "Earlier descriptions", under each tab's results: what the app saved before (GET
     /api/history), newest first, 20 at a time, from the download folder and the ones used before it. Closed until
     opened; the title says how many there are. "Open" draws a saved one as a card at the top of the results, the way
     it looked when it was made. */
  const EARLIER = {
    transcripts: { prefix: 't', noun: 'transcripts', title: 'Earlier transcripts',
      empty: 'Nothing saved yet. Every transcript you get is kept here and in your Social Toolkit folder, under Transcripts.' },
    descriptions: { prefix: 'v', noun: 'descriptions', title: 'Earlier descriptions',
      empty: 'Nothing saved yet. Every description you make is kept here and in your Social Toolkit folder, under Video descriptions.' },
  };
  const EARLIER_PAGE = 20;
  /* kind -> { q, items, all (how many there are), total (how many match q), more, offset (where the next page starts
     in the app's list), asked } */
  const earlier = {};
  for (const [kind, e] of Object.entries(EARLIER)) {
    const state = earlier[kind] = { q: '', items: [], all: 0, total: null, more: false, offset: 0, asked: 0 };
    const box = $(`#${e.prefix}-earlier`);
    box.addEventListener('toggle', () => { if (box.open) loadEarlier(kind, { keep: true }); });
    let wait = 0; // the list is asked for 300 ms after the typing stops
    $(`#${e.prefix}-earlier-q`).addEventListener('input', ev => {
      clearTimeout(wait);
      wait = setTimeout(() => { state.q = ev.target.value.trim(); loadEarlier(kind); }, 300);
    });
    $(`#${e.prefix}-earlier-more`).addEventListener('click', () => loadEarlier(kind, { more: true }));
  }

  /* Asks for a list: the first page (a new search), the next page (more), or the rows shown again (keep: when the list
     is opened, or after a transcript or description was saved). A list made longer with Show more doesn't get shorter:
     its rows stay, with the ones saved since then on top. The first page stays the newest 20. The app answers 100 at
     most at a time. Only the answer to the latest question is drawn. */
  async function loadEarlier(kind, { more = false, keep = false } = {}) {
    const e = EARLIER[kind], state = earlier[kind];
    const ask = ++state.asked;
    const q = state.q;
    const before = state.items.length;
    const items = more ? [...state.items] : [];
    const seen = new Set(items.map(x => x.json_url));
    let want = more ? before + EARLIER_PAGE : keep ? Math.max(EARLIER_PAGE, before) : EARLIER_PAGE;
    let offset = more ? state.offset : 0, total = null, hasMore = false, first = true;
    while (items.length < want) {
      let page;
      try {
        page = await api.get(`/api/history?kind=${kind}&q=${encodeURIComponent(q)}&offset=${offset}&limit=${Math.min(100, want - items.length)}`);
      } catch (err) {
        // Said only when asked for (an app too old for the lists just doesn't show them)
        if (ask === state.asked && (more || $(`#${e.prefix}-earlier`).open)) toastError(err.message);
        return;
      }
      if (ask !== state.asked || !page || !Array.isArray(page.items)) return; // a newer question was asked meanwhile
      if (isNum(page.total)) {
        // Saved since a longer list was drawn (the same search): shown as well
        if (first && keep && before > EARLIER_PAGE && isNum(state.total)) want += Math.max(0, page.total - state.total);
        total = page.total;
      }
      first = false;
      offset += page.items.length;
      hasMore = !!page.has_more;
      for (const item of page.items) {
        if (item && !seen.has(item.json_url)) { seen.add(item.json_url); items.push(item); }
      }
      if (!page.items.length || !hasMore) break;
    }
    state.items = items;
    state.more = hasMore;
    state.offset = offset;
    state.total = total;
    if (!q && isNum(total)) state.all = total;
    drawEarlier(kind);
    // "Show more" may have gone: the keyboard goes to the first new row
    if (more) { const row = $(`#${e.prefix}-earlier-list`).children[before]; if (row) $('button', row).focus(); }
  }
  // A transcript or description was just saved: the list and its count are asked for again (once for several)
  const earlierWaits = {};
  function earlierChanged(kind) {
    clearTimeout(earlierWaits[kind]);
    earlierWaits[kind] = setTimeout(() => loadEarlier(kind, { keep: true }), 600);
  }

  function drawEarlier(kind) {
    const e = EARLIER[kind], state = earlier[kind];
    $(`#${e.prefix}-earlier`).hidden = false;
    $(`#${e.prefix}-earlier-title`).textContent = state.all ? `${e.title} (${fmt.int(state.all)})` : e.title;
    $(`#${e.prefix}-earlier-q`).closest('.earlier-find').hidden = !state.all && !state.q; // nothing to look through
    const rows = state.items.map(item => earlierRow(kind, item));
    if (!rows.length) rows.push(h('p', { class: 'earlier-empty', text: state.q ? `No earlier ${e.noun} match “${state.q}”.` : e.empty }));
    placeRows($(`#${e.prefix}-earlier-list`), rows);
    $(`#${e.prefix}-earlier-more`).hidden = !state.more;
  }
  /* Puts a list's rows in place. A row whose item is the same as before (row.key: its saved file; row.sig: what it
     shows and opens) stays as it is, so the keyboard focus stays on it; a changed or new one comes in. When the row
     with the focus had to go, the focus moves to the same button of its new row, or else of the row now in its place. */
  function placeRows(list, rows) {
    const active = document.activeElement;
    const had = active && active !== list && list.contains(active) ? active : null;
    const hadRow = had && had.closest('.earlier-row');
    const hadAt = hadRow ? [...list.children].indexOf(hadRow) : -1;
    const hadButton = hadRow ? $$('button', hadRow).indexOf(had) : -1;
    const old = new Map([...list.children].filter(el => el.key).map(el => [el.key, el]));
    const next = rows.map(row => {
      const was = row.key && old.get(row.key);
      if (!was || was.sig !== row.sig) return row;
      was.item = row.item; // the same files: the row's buttons read it when pressed
      return was;
    });
    const keep = new Set(next);
    for (const el of [...list.children]) if (!keep.has(el)) el.remove();
    let at = list.firstElementChild;
    for (const row of next) {
      if (row === at) at = at.nextElementSibling;
      else list.insertBefore(row, at);
    }
    if (!had || (document.activeElement === had && list.contains(had))) return;
    const again = (hadRow && hadRow.key && next.find(r => r.key === hadRow.key)) || next[Math.min(Math.max(hadAt, 0), next.length - 1)];
    const buttons = again ? $$('button', again) : [];
    const to = buttons[Math.min(Math.max(hadButton, 0), buttons.length - 1)];
    if (to) to.focus();
  }

  /* Title, then "Curious Nature · 10:12 · 1,690 words · Dec 3" (a description: the AI that wrote it and what it cost
     instead of words, "Curious Nature · 10:12 · By Gemini · $0.06 · Dec 3") */
  function earlierRow(kind, item) {
    const ai = kind !== 'descriptions' ? null : item.provider === 'none' ? 'No AI'
      : typeof item.described_by === 'string' && item.described_by ? 'By ' + item.described_by
        : AI_NAMES[item.provider] ? 'By ' + AI_NAMES[item.provider] : null;
    const facts = [item.channel, isNum(item.duration) && item.duration > 0 ? fmt.dur(item.duration) : null,
      kind === 'transcripts' ? (isNum(item.words) ? `${fmt.int(item.words)} ${item.words === 1 ? 'word' : 'words'}` : null) : ai,
      kind === 'descriptions' && isNum(item.cost) ? money(item.cost) : null,
      savedDay(item.saved_at)].filter(Boolean).join(' · ');
    const snippet = typeof item.snippet === 'string' && item.snippet ? item.snippet : '';
    const q = earlier[kind].q;
    const row = h('div', { class: 'earlier-row' },
      (item.thumbnail && img(item.thumbnail, 'earlier-thumb')) || h('div', { class: 'earlier-thumb' }),
      h('div', { class: 'earlier-text' },
        h('div', { class: 'earlier-name', text: item.title || 'Untitled' }),
        facts && h('div', { class: 'earlier-facts', text: facts }),
        snippet && h('div', { class: 'snippet' }, markWords(snippet, q))),
      h('div', { class: 'earlier-actions' },
        btn('Open', ev => busyButton(ev.currentTarget, () => openEarlier(kind, row.item)), 'btn small'),
        item.folder && btn('Show in folder', () => openFolder(row.item.folder), 'btn small ghost', 'folder')));
    // Its files may have been renamed, moved or deleted since the list was drawn: then the row is drawn again (placeRows)
    row.key = typeof item.json_url === 'string' ? item.json_url : null;
    row.sig = JSON.stringify([item.title, facts, snippet, q, item.thumbnail, item.folder, item.json_url,
      fileEntry(item.txt) ? item.txt.path : null, fileEntry(item.json) ? item.json.path : null]);
    row.item = item;
    return row;
  }
  /* The words looked for, each shaded where the snippet has it, as the app finds them (server.py _search_patterns): in
     any case and order, where a word starts (or anywhere in a script written without spaces), without the marks
     around a word, and with or without its apostrophes ("youre" finds "you’re"). As text: nothing in a snippet can
     become markup. */
  const APOSTROPHES = "'’‘ʼ";
  const NO_SPACES = /[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/u;
  function markWords(text, q) {
    const esc = c => c.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const found = []; // [start, end] of each word found
    for (const word of q.split(/\s+/).filter(Boolean)) {
      const bare = word.replace(/^[^\p{L}\p{N}_]+|[^\p{L}\p{N}_]+$/gu, '') || word;
      const letters = [...bare].filter(c => !APOSTROPHES.includes(c));
      const chars = letters.length ? letters : [...bare];
      const anywhere = !/[\p{L}\p{N}_]/u.test(chars[0]) || NO_SPACES.test(chars[0]);
      // where a word starts: after the text's start or a character that can't be part of a word (no lookbehind,
      // which older Safari can't read)
      const re = new RegExp(`(${anywhere ? '' : '^|[^\\p{L}\\p{N}_]'})(${chars.map(esc).join(`[${APOSTROPHES}]?`)})`, 'giu');
      for (const m of text.matchAll(re)) found.push([m.index + m[1].length, m.index + m[0].length]);
    }
    found.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
    const out = [];
    let at = 0;
    for (const [start, end] of found) {
      if (start < at) continue; // inside one already shaded
      out.push(text.slice(at, start), h('mark', { text: text.slice(start, end) }));
      at = end;
    }
    out.push(text.slice(at));
    return out;
  }

  /* "Open": the saved result (its JSON, through /api/files) as a card at the top of the results. It has no job in
     the app: nothing runs, and nothing is remembered for the next time the page is opened. When a card of it is there
     already (opened before, or the one that made it), that card is shown instead. */
  let savedCards = 0;
  async function openEarlier(kind, item) {
    const transcript = kind === 'transcripts';
    const savedAs = c => { // the saved file of a card's result
      const r = c.result, f = r && typeof r === 'object' ? (transcript ? r.saved && r.saved.json : r.files && r.files.json) : null;
      return f && typeof f === 'object' ? f.url : null;
    };
    const have = [...(transcript ? tCards : vCards).values()].find(c => (c.saved && c.saved.from === item.json_url)
      || (typeof item.json_url === 'string' && savedAs(c) === item.json_url));
    if (have) { showCard(have.card); return; }
    let r = null;
    try {
      const res = await fetch(item.json_url);
      if (res.ok) r = await res.json();
    } catch { r = null; }
    if (!r || typeof r !== 'object' || (transcript ? typeof r.text !== 'string' : !Array.isArray(r.moments))) {
      toastError("Couldn't open it. Was the file moved or deleted?");
      return;
    }
    // Its files are where the list found them: the file itself says where they were when it was saved
    r = transcript ? { ...r, saved: savedWhere(item) } : savedDescription(listedFiles(movedDescription(r, item), item));
    const job = { id: `saved-${++savedCards}`, kind: transcript ? 'transcript' : 'describe', status: 'done', progress: 1,
      url: (transcript ? safeLink(r.url) : r.url) || '', result: r };
    const saved = { from: item.json_url, at: item.saved_at };
    const entry = transcript ? addTranscriptCard(job, {}, false, null, saved) : addDescribeCard(job, {}, false, saved);
    showCard(entry.card);
  }
  function showCard(card) {
    scrollPage(card);
    focusCard(card);
    flash(card);
  }

  // Links from a saved file are only used when they're web links (the video's), or the app's own files (a description's)
  const safeLink = u => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : null);
  // (where the link really leads: "/api/files/../settings" is the app's settings, not a file)
  function appFile(u) {
    if (typeof u !== 'string' || !u.startsWith('/api/files/')) return false;
    try { return new URL(u, 'http://app.invalid').pathname.startsWith('/api/files/'); } catch { return false; }
  }
  // A file of the app's ({ name, path, url... }, as the app describes its files)
  const fileEntry = f => !!f && typeof f === 'object' && typeof f.name === 'string' && typeof f.path === 'string';
  /* Where a saved transcript's files are now, as the list found them: { folder (the file Show in folder selects),
     txt, json, saved_at }, or null. (The .txt may have been deleted: then the .json is shown in its folder.) */
  function savedWhere(item) {
    const txt = fileEntry(item.txt) ? item.txt : null, json = fileEntry(item.json) ? item.json : null;
    if (!txt && !json) return null;
    return { folder: typeof item.folder === 'string' && item.folder ? item.folder : (txt || json).path, txt, json,
      saved_at: item.saved_at };
  }
  /* A description whose folder was moved or renamed after it was saved: its links (files, frames, picture) lead to
     where the folder is now, which the list says (where its description.json is). */
  function movedDescription(r, item) {
    const was = r.files && typeof r.files === 'object' ? r.files.json : null, now = item.json;
    if (!fileEntry(was) || !fileEntry(now) || !appFile(was.url) || !appFile(now.url)) return r;
    const dir = s => s.slice(0, s.lastIndexOf('/') + 1);
    const [fromUrl, toUrl, fromPath, toPath] = [dir(was.url), dir(now.url), dir(was.path), dir(now.path)];
    if (fromUrl === toUrl) return r;
    const url = u => (typeof u === 'string' && u.startsWith(fromUrl) ? toUrl + u.slice(fromUrl.length) : u);
    const path = p => (typeof p === 'string' && fromPath && p.startsWith(fromPath) ? toPath + p.slice(fromPath.length) : p);
    const files = {};
    for (const [key, f] of Object.entries(r.files)) files[key] = f && typeof f === 'object' ? { ...f, url: url(f.url), path: path(f.path) } : f;
    const moments = r.moments.map(m => (m && typeof m === 'object' && Array.isArray(m.frames)
      ? { ...m, frames: m.frames.map(f => (f && typeof f === 'object' ? { ...f, url: url(f.url) } : f)) } : m));
    return { ...r, files, moments, thumbnail: url(r.thumbnail) };
  }
  /* A description's .txt and .json where the list found them: its description.txt may have been deleted (txt: null),
     and then Copy all and the .txt button go, and Show in folder shows the .json. */
  function listedFiles(r, item) {
    const files = { ...(r.files && typeof r.files === 'object' ? r.files : {}) };
    if (item.txt === null) delete files.txt;
    else if (fileEntry(item.txt)) files.txt = item.txt;
    if (fileEntry(item.json)) files.json = item.json;
    return { ...r, files };
  }
  /* A transcript saved by an older version may lack newer fields (or have odd ones): what the card needs is made
     from what's there. */
  function savedTranscript(r) {
    const segments = (Array.isArray(r.segments) ? r.segments : [])
      .filter(sg => sg && isNum(sg.start) && typeof sg.text === 'string').map(sg => ({ ...sg, end: isNum(sg.end) ? sg.end : sg.start }));
    const text = typeof r.text === 'string' ? r.text : joinLines(segments.map(sg => sg.text));
    const stats = { ...(r.stats && typeof r.stats === 'object' ? r.stats : {}) };
    if (!isNum(stats.words)) stats.words = countWords(text);
    const out = { ...r, url: safeLink(r.url), author_url: safeLink(r.author_url), segments, text, stats,
      title: typeof r.title === 'string' && r.title ? r.title : 'Untitled', source: typeof r.source === 'string' ? r.source : '',
      notes: (Array.isArray(r.notes) ? r.notes : []).filter(n => typeof n === 'string'),
      platform_name: typeof r.platform_name === 'string' && r.platform_name ? r.platform_name : platformOf(r.url || '').name };
    if (Array.isArray(r.paragraphs)) out.paragraphs = r.paragraphs.filter(pa => pa && isNum(pa.start) && typeof pa.text === 'string');
    else delete out.paragraphs;
    const saved = out.saved && typeof out.saved === 'object' ? out.saved : {};
    const txt = fileEntry(saved.txt) ? saved.txt : null, json = fileEntry(saved.json) ? saved.json : null;
    if (txt || json) out.saved = { ...saved, txt, json, folder: typeof saved.folder === 'string' && saved.folder ? saved.folder : (txt || json).path };
    else delete out.saved;
    return out;
  }
  // The same for a saved description (drawDescription copes with missing parts; its links must be the app's own)
  function savedDescription(r) {
    const files = {};
    for (const [key, f] of Object.entries(r.files && typeof r.files === 'object' ? r.files : {})) {
      if (f && typeof f === 'object' && appFile(f.url)) files[key] = f;
    }
    const moments = r.moments.filter(m => m && typeof m === 'object' && isNum(m.start)).map(m => ({ ...m,
      end: isNum(m.end) ? m.end : m.start, frames: (Array.isArray(m.frames) ? m.frames : []).filter(f => f && appFile(f.url)) }));
    const list = v => (Array.isArray(v) ? v.filter(x => x && typeof x === 'object') : []);
    // What's said: its timed lines as a transcript card takes them (its clean text, numbers and paragraphs are newer)
    const tr = r.transcript && typeof r.transcript === 'object' ? r.transcript : null;
    const transcript = tr && { ...tr, segments: list(tr.segments).filter(sg => isNum(sg.start) && typeof sg.text === 'string')
      .map(sg => ({ ...sg, end: isNum(sg.end) ? sg.end : sg.start })) };
    const summary = r.summary && typeof r.summary === 'object'
      ? { ...r.summary, people: list(r.summary.people), key_moments: list(r.summary.key_moments) } : null;
    const pacing = r.pacing && typeof r.pacing === 'object' ? { ...r.pacing, longest: list(r.pacing.longest) } : null;
    return { ...r, url: safeLink(r.url), author_url: safeLink(r.author_url), files, moments, transcript, summary, pacing,
      people: list(r.people), title: typeof r.title === 'string' && r.title ? r.title : 'Untitled',
      notes: (Array.isArray(r.notes) ? r.notes : []).filter(n => typeof n === 'string') };
  }

  // ------------------------------------------------------------------ analytics
  let lastAnalytics = null; // { result, state, id, url: the job's, nex: the NexLev part, nexBusy, nexError }
  let currentAnalyticsId = null; // only this job may draw into the results

  const analyticsOptions = () => ({
    limit: Number($('#a-limit').value),
    youtube_tab: $('#a-tab').value,
    deep: $('#a-deep').checked,
    deep_limit: Math.min(Number($('#a-limit').value), 100),
    reddit_sort: $('#a-rsort').value,
    reddit_time: $('#a-rtime').value,
  });
  // Starts an analysis of this link with the form's options as they are now. keys: see startTranscripts. True when
  // the job was made.
  async function startAnalysis(url, keys = null) {
    const options = analyticsOptions();
    try {
      const { jobs } = await startJobs({ type: 'analytics', urls: url, options });
      if (jobs[0]) { startAnalytics(jobs[0], options); remember(jobs[0].id, 'analytics', options, jobs[0].url); }
      formError('a');
      return true;
    } catch (err) { formError('a', err.message, { keys }); return false; } // "Channel numbers" and the like too
  }

  // The box keeps its link after a start: a second press straight after, with the same link and options, is a slip
  $('#analytics-form').addEventListener('submit', async e => {
    e.preventDefault();
    const url = $('#a-url').value.trim(), what = JSON.stringify([url, analyticsOptions()]);
    if (slip('a', what, !url)) return;
    if (!url) { formError('a', 'Paste a link to analyze', { empty: true }); return; }
    await pressed('a', what, () => startAnalysis(url));
  });

  /* Only the options that fit the pasted link show: the tab and Deep scan for YouTube, the sort for Reddit, and "Posts
     to scan" for every site. The site shows under the box. A hidden option keeps its value (the app only uses it for
     its own site). */
  const SITE_LINKS = { youtube: 'YouTube link', reddit: 'Reddit link', tiktok: 'TikTok link', instagram: 'Instagram link', facebook: 'Facebook link' };
  function analyticsSite() {
    const link = linksIn($('#a-url').value)[0];
    const key = link ? platformOf(link).key : '';
    for (const el of $$('#analytics-form [data-site]')) el.hidden = el.dataset.site !== key;
    replaceKids($('#a-site'), SITE_LINKS[key] ? [platformTag(key, SITE_LINKS[key])] : []);
  }
  $('#a-url').addEventListener('input', analyticsSite);
  // After a reload: the link and the options of the analysis that is shown.
  function fillAnalyticsForm(url, options) {
    const o = options && typeof options === 'object' ? options : {};
    const pick = (sel, v) => { if (v != null && [...$(sel).options].some(x => x.value === String(v))) $(sel).value = String(v); };
    $('#a-url').value = url || '';
    pick('#a-limit', o.limit);
    pick('#a-tab', o.youtube_tab);
    pick('#a-rsort', o.reddit_sort);
    pick('#a-rtime', o.reddit_time);
    if (typeof o.deep === 'boolean') $('#a-deep').checked = o.deep;
    analyticsSite();
  }

  function startAnalytics(job, options) {
    // A newer analysis replaces the one still running, which would otherwise draw over it when it ends.
    const previous = currentAnalyticsId;
    if (previous && previous !== job.id && watched.has(previous)) {
      watched.delete(previous);
      api.post(`/api/jobs/${previous}/cancel`).catch(() => {});
      jobEnded({ id: previous, status: 'cancelled' });
    }
    currentAnalyticsId = job.id;
    const host = $('#a-results');
    const card = h('article', { class: 'card result' }, linkHeader(job.url));
    host.replaceChildren(card);
    lastAnalytics = null;
    watch(job, j => {
      if (j.id !== currentAnalyticsId) return;
      if (!isFinal(j)) { updateProgress(card, j, () => cancelJob(j.id)); return; }
      if (j.status !== 'done') {
        const had = card.contains(document.activeElement) && document.activeElement !== card;
        card.replaceChildren(linkHeader(job.url), errorBox(j, {
          onRetry: async () => {
            try {
              const { jobs } = await startJobs({ type: 'analytics', urls: job.url, options });
              if (jobs[0]) { startAnalytics(jobs[0], options); remember(jobs[0].id, 'analytics', options, jobs[0].url); }
            } catch (err) { toastError(err.message); }
          },
        }));
        if (had) focusCard(card); // its Cancel button had the keyboard
        return;
      }
      j.result.kind === 'profile' ? renderProfile(j.result, options, j) : renderPost(j.result);
    });
  }

  // ---- links to the other tabs
  /* Every button that sends links to another tab goes through here. Transcripts and Download start at once with
     exactly these links and that tab's options, and leave what's typed in its box alone. Describe only adds them to its
     box (see addToDescribe). Analytics puts the link in its box and starts. facts: what Analytics knew about each link,
     for its transcript card (see factsLine); lengths and skipped: see addToDescribe. */
  async function sendLinks(tab, urls, { facts = null, lengths = null, skipped = 0 } = {}) {
    urls = [...new Set(urls.map(normalizeLink).filter(Boolean))];
    if (tab === 'describe') { addToDescribe(urls, { lengths, skipped }); return; }
    if (!urls.length) { toastError('Tick at least one post first'); return; }
    if (urls.length > MAX_LINKS) { toastError(`Select up to ${MAX_LINKS} posts at a time (you selected ${urls.length}).`); return; }
    if (tab === 'analytics') { await analyzeLink(urls[0]); return; }
    showTab(tab);
    // The button pressed is in a hidden tab now: the keyboard goes to the first new card, or, when the app said no, to
    // the button of the form whose red line says why (see formError)
    const keys = $(`${tab === 'transcripts' ? '#transcript-form' : '#download-form'} button[type="submit"]`);
    const started = tab === 'transcripts' ? await startTranscripts(urls, [], facts, keys) : await startDownloads(urls, keys);
    if (started) showNew($(tab === 'transcripts' ? '#t-results > .card' : '#d-results > .card'));
  }
  // The keyboard on a result card (it can't be tabbed to; a screen reader reads it out)
  function focusCard(card) {
    if (!card) return;
    card.setAttribute('tabindex', '-1');
    card.focus({ preventScroll: true });
  }
  /* After a hand-over: the top of the tab, with its form, when the first new card shows there too; otherwise (a phone,
     where the form is taller than the window) the new card at the top of the window. The keyboard goes to the card. */
  function showNew(card) {
    if (!card) return;
    if (card.getBoundingClientRect().bottom + window.scrollY <= window.innerHeight - 8) scrollPage('top');
    else scrollPage(card);
    focusCard(card);
  }

  // "1 h 32 min", "12 min" or "45 s": how long videos are, in the message after adding them to Describe.
  function lengthWords(sec) {
    const s = Math.round(sec);
    if (s < 60) return `${s} s`;
    const min = Math.round(s / 60);
    return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h` + (min % 60 ? ` ${min % 60} min` : '');
  }

  /* Adds video links to the Describe box, under what's in it and without the videos it has already (in whatever form
     of their link), then shows the form with the focus on its Describe button. It never starts by itself: a
     description can cost money, so the user checks the AI and the detail first. Nothing is added when Describe would
     have more than 10 videos. lengths: each link's length in seconds (the message gives the total when every one is
     known); skipped: how many ticked posts were left out because they aren't videos. */
  function addToDescribe(urls, { lengths = null, skipped = 0 } = {}) {
    const left = !skipped ? '' : skipped === 1 ? "Left out 1 post that isn't a video." : `Left out ${skipped} posts that aren't videos.`;
    if (!urls.length) { toastError(left ? `${left} Nothing was added to Describe video.` : 'Tick at least one post first'); return false; }
    const box = $('#v-urls');
    const have = linksIn(box.value);
    const known = new Set(have.map(videoKey));
    const fresh = [];
    for (const u of urls) {
      const key = videoKey(u);
      if (!known.has(key)) { known.add(key); fresh.push(u); }
    }
    const waiting = have.length + vUploader.count(); // the links in its box and the files chosen there
    if (waiting + fresh.length > MAX_DESCRIBE) {
      // The count is of videos: the table counts the ticked photos too
      const picked = `You picked ${urls.length} videos: untick some first.`;
      const others = !skipped ? '' : skipped === 1 ? " The post that isn't a video doesn't count."
        : ` The ${skipped} posts that aren't videos don't count.`;
      toastError((!waiting ? `Describe takes up to ${MAX_DESCRIBE} videos at a time. ${picked}`
        : `Describe takes up to ${MAX_DESCRIBE} videos at a time and already has ${waiting} waiting. `
          + (urls.length > 1 ? picked : 'Describe or remove some first.')) + others);
      return false;
    }
    const kept = box.value.replace(/\s+$/, '');
    if (fresh.length) {
      box.value = (kept ? kept + '\n' : '') + fresh.join('\n');
      formError('v'); // the form was changed: a line from before ("Paste a link…") is out of date
    }
    showTab('describe');
    const secs = fresh.map(u => (lengths ? lengths[u] : null));
    const length = secs.length && secs.every(s => isNum(s) && s > 0)
      ? ` (${lengthWords(secs.reduce((a, b) => a + b, 0))} ${secs.length === 1 ? 'long' : 'in total'})` : '';
    const there = urls.length - fresh.length;
    const added = !fresh.length ? (urls.length === 1 ? 'That video is already in Describe video.' : 'Those videos are already in Describe video.')
      : `${fresh.length === 1 ? '1 video' : `${fresh.length} videos`} added to Describe video${length}.`
        + (there ? ` ${there === 1 ? '1 was' : `${there} were`} there already.` : '');
    toast([added, 'Check the AI and detail, then press Describe.', left].filter(Boolean).join(' '), 7000);
    showStart($('#describe-form'), $('#describe-form button[type="submit"]'));
    return true;
  }
  /* A form in sight with its main button (go), which gets the keyboard: the form at the top of the window when the
     button then shows too, clear of the message at the bottom of the window; otherwise (a phone, where the form is
     taller than the window) the button just above the message. */
  function showStart(form, go) {
    const t = $('#toast');
    go.focus({ preventScroll: true });
    const f = form.getBoundingClientRect(), b = go.getBoundingClientRect(), m = t.getBoundingClientRect();
    // The message's top once it has slid up, when it's under the button
    const under = t.classList.contains('show') && m.left < b.right && m.right > b.left;
    const rise = under ? (parseFloat(getComputedStyle(t).bottom) || 0) + t.offsetHeight : 0;
    const end = window.innerHeight - rise - 8;
    const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    if (pad + b.bottom - f.top <= end) scrollPage(form);
    else scrollPage(window.scrollY + b.bottom - end);
  }

  // Opens a channel, profile or post in Analytics, and starts it with the form's options. The keyboard goes to its
  // card (and to the result once it's in: see renderPost and renderProfile).
  async function analyzeLink(url) {
    $('#a-url').value = url;
    analyticsSite();
    showTab('analytics');
    const started = await startAnalysis(url, $('#analytics-form button[type="submit"]')); // or: next to the red line
    if (started) showNew($('#a-results > .card'));
    return started;
  }

  // A number tile. text: the value is words ("14:00, 15:00"), a little smaller than a number.
  function tile(label, value, sub, title, text = false) {
    return h('div', { class: 'tile', title }, h('span', { class: 'label', text: label }), h('span', { class: text ? 'value text' : 'value', text: value }), sub && h('span', { class: 'sub', text: sub }));
  }
  /* Tiles in even rows: up to 4 in one row, more in two rows of about the same length (8 → 4 + 4, 7 → 4 + 3). A
     narrower window has at most 4 a row, in as few rows as can be (9 → 3 + 3 + 3, 11 → 4 + 4 + 3); a last row short
     by half or more shares out the whole width (10 → 4 + 4, then 2 that take 2 places each: they're marked "tail"),
     so it's as wide as the others. A phone has 2 a row (style.css). */
  function evenTiles(grid) {
    const kids = [...grid.children];
    const n = Math.max(1, kids.length);
    const narrow = n <= 4 ? n : n <= 8 ? Math.ceil(n / 2) : Math.ceil(n / 3) === Math.ceil(n / 4) ? 3 : 4;
    const last = n - narrow * (Math.ceil(n / narrow) - 1); // the tiles in the last row
    const span = last < narrow && narrow % last === 0 ? narrow / last : 1;
    grid.style.setProperty('--cols', String(n <= 4 ? n : Math.ceil(n / 2)));
    grid.style.setProperty('--cols-narrow', String(narrow));
    grid.style.setProperty('--tail-span', String(span));
    kids.forEach((tile, i) => tile.classList.toggle('tail', span > 1 && i >= n - last));
    return grid;
  }

  // A single post's numbers, for its transcript card (see factsLine).
  function postFacts(r) {
    const m = (r.metrics || []).find(x => x && (x.label === 'Views' || x.label === 'Upvotes') && isNum(x.value));
    return { [normalizeLink(r.url)]: { metric: m && m.label === 'Upvotes' ? 'score' : 'views', value: m ? m.value : null,
      outlier: null, timestamp: r.timestamp || null, approx: false, group: null } };
  }

  function renderPost(r) {
    const tiles = evenTiles(h('div', { class: 'metrics' }, (r.metrics || []).map(m => tile(m.label, fmt.value(m.value, m.type, true), m.hint, m.hint))));
    const card = h('article', { class: 'card result' },
      h('div', { class: 'result-top' },
        img(r.thumbnail, r.platform === 'tiktok' || r.platform === 'instagram' ? 'thumb tall' : 'thumb'),
        h('div', { class: 'result-title' },
          h('div', { class: 'meta' }, platformTag(r.platform, r.platform_name),
            r.author && (r.author_url ? h('a', { href: r.author_url, target: '_blank', rel: 'noopener noreferrer', text: r.author }) : h('span', { text: r.author })),
            r.timestamp && h('span', { text: fmt.date(r.timestamp) }),
            r.duration && h('span', { text: fmt.dur(r.duration) })),
          h('h3', null, h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', text: r.title })))),
      tiles,
      (r.tags || []).length ? h('div', { class: 'tags' }, r.tags.map(t => h('span', { text: '#' + String(t).replace(/^#/, '') }))) : null,
      r.description ? h('details', { class: 'desc' }, h('summary', { text: 'Description' }), h('p', { text: r.description })) : null,
      h('div', { class: 'toolbar' },
        r.media && btn('Get transcript', () => sendLinks('transcripts', [r.url], { facts: postFacts(r) }), 'btn small', 'text'),
        r.media && btn('Describe', () => sendLinks('describe', [r.url], { lengths: { [normalizeLink(r.url)]: r.duration } }), 'btn small', 'video'),
        r.media && btn('Download', () => sendLinks('download', [r.url]), 'btn small', 'download'),
        h('a', { class: 'btn small ghost', href: r.url, target: '_blank', rel: 'noopener noreferrer' }, icon('external'), 'Open')));
    const had = $('#a-results').contains(document.activeElement);
    $('#a-results').replaceChildren(card);
    if (had) focusCard(card); // the card that had the keyboard went: the result takes it
  }

  const METRIC_WORD = { views: 'views', likes: 'likes', score: 'upvotes' };
  function followersLabel(r) {
    if (r.profile.followers_label) return r.profile.followers_label;
    return r.platform === 'youtube' ? 'Subscribers' : 'Followers';
  }
  // Whose median it is, for "7.7× the channel's median".
  function groupWord(r) {
    const p = r.profile || {};
    if (r.platform === 'reddit') return /\/r\//.test(p.url || '') ? 'subreddit' : 'user';
    if (/^playlist/i.test(p.subtitle || '')) return 'playlist';
    return r.platform === 'youtube' ? 'channel' : 'profile';
  }
  // A post with 2× the median or more: the blue bars, the Outliers tile and "Select outliers" all count these.
  const isOutlier = (it, metric, median) => (isNum(it.outlier) ? it.outlier >= 2 : !!median && isNum(it[metric]) && it[metric] >= 2 * median);
  const outlierRows = r => new Set(r.items.map((it, i) => (isOutlier(it, r.metric, r.summary.median) ? i : -1)).filter(i => i >= 0));

  function renderProfile(r, options = {}, job = {}) {
    const p = r.profile, sm = r.summary, metric = r.metric, word = METRIC_WORD[metric] || metric;
    const state = { sort: r.items.some(it => it.timestamp) ? 'timestamp' : null, dir: -1, selected: new Set() };
    const tableCard = h('article', { class: 'card table-card' });
    lastAnalytics = { result: r, state, id: job.id || null, url: job.url || '', nex: nexlevPart(), nexBusy: false, nexError: null,
      nexSignIn: false };

    const head = h('article', { class: 'card' },
      h('div', { class: 'profile-head' },
        img(p.avatar, 'avatar'),
        h('div', { class: 'who' },
          h('div', { class: 'meta' }, platformTag(r.platform, r.platform_name), h('span', { text: r.source })),
          h('h2', null, h('a', { href: p.url, target: '_blank', rel: 'noopener noreferrer', text: p.name || p.handle || 'Profile' })),
          (p.handle || p.subtitle) && h('div', { class: 'muted small', text: [p.handle, p.subtitle].filter(Boolean).join(' · ') }),
          p.description && h('div', { class: 'desc', text: p.description }))));

    // The outliers come first, marked in the blue of the outlier bars: they're what most people come for. "Select
    // them" ticks them in the table, as its "Select outliers" does, and brings the table into view.
    const outliers = isNum(sm.median) ? h('div', { class: 'tile key' },
      h('span', { class: 'label' }, h('i', { class: 'key-mark', 'aria-hidden': 'true' }), 'Outliers'),
      h('span', { class: 'value', text: fmt.int(sm.outliers) }),
      h('span', { class: 'sub', text: sm.outliers ? `posts with 2× the median ${word} or more` : `no post got 2× the median ${word} yet` }),
      sm.outliers ? btn('Select them', () => {
        state.selected = outlierRows(r);
        drawTable(tableCard, r, state);
        scrollPage(tableCard);
        $('[data-focus="transcribe"]', tableCard)?.focus({ preventScroll: true }); // what to do with them next
      }, 'btn small', null, { title: 'Tick them in the table below' }) : null) : null;
    const tiles = evenTiles(h('div', { class: 'tiles' },
      outliers,
      isNum(p.followers) && tile(followersLabel(r), fmt.compact(p.followers), isNum(p.online) ? `${fmt.compact(p.online)} online now` : null),
      isNum(p.total_views) && tile('Total channel views', fmt.compact(p.total_views)),
      isNum(p.total_likes) && tile('Total likes', fmt.compact(p.total_likes)),
      isNum(p.karma) && tile('Karma', fmt.compact(p.karma)),
      isNum(p.total_posts) && tile('Posts on account', fmt.compact(p.total_posts)),
      tile('Posts analyzed', fmt.int(sm.count), sm.first && sm.last ? `${fmt.date(sm.first)} – ${fmt.date(sm.last)}` : null),
      isNum(sm.average) && tile(`Average ${word}`, fmt.small(sm.average), isNum(sm.median) ? `median ${fmt.small(sm.median)}` : null),
      isNum(sm.avg_engagement) && tile('Average engagement', fmt.pct(sm.avg_engagement),
        sm.engagement_by === 'followers' ? 'likes + comments ÷ followers' : 'interactions ÷ views'),
      isNum(sm.uploads_per_week) && tile('Posts per week', sm.uploads_per_week >= 10 ? fmt.int(sm.uploads_per_week) : sm.uploads_per_week.toFixed(1),
        sm.pinned ? `not counting ${sm.pinned} pinned` : null),
      (sm.best_hours || []).length ? tile('Best hours to post', sm.best_hours.map(b => String(b.hour).padStart(2, '0') + ':00').join(', '), 'UTC, by average upvotes', null, true) : null));

    let noteList = [...(r.notes || [])];
    // Deep scan opens at most deep_limit videos; say so, or the blank rows look like a failed scan.
    const deepLimit = Number(options.deep_limit) || 0;
    const deepRan = options.deep && r.platform === 'youtube' && /deep scan/i.test(r.source || '');
    if (deepRan) noteList = noteList.map(n => n.replace(/\s*Deep scan or a YouTube API key gives exact dates\.?/, '')); // it just ran
    if (deepRan && deepLimit && r.items.length > deepLimit) {
      const which = /^playlist/i.test(p.subtitle || '') ? 'first' : 'newest'; // a playlist keeps its own order
      noteList.unshift(`Deep scan opened the ${which} ${fmt.int(deepLimit)} of ${fmt.int(r.items.length)} videos. The others have no likes or comments, and their dates are approximate.`);
    }
    const notes = noteList.length ? h('ul', { class: 'notes' }, noteList.map(noteItem)) : null;

    const chartHost = h('div', { class: 'chart' });
    const outCount = r.items.filter(it => isNum(it[metric]) && isOutlier(it, metric, sm.median)).length;
    const chartCard = r.items.some(it => isNum(it[metric])) ? h('article', { class: 'card chart-card' },
      h('div', { class: 'chart-head' },
        h('h2', { text: `${word[0].toUpperCase() + word.slice(1)} per post` }),
        h('span', { class: 'muted small', text: 'oldest → newest' }),
        h('div', { class: 'legend' },
          h('span', null, h('i', { class: 'sw', style: 'background:var(--accent)' }), `2× the median or more (${outCount === 1 ? '1 post' : fmt.int(outCount) + ' posts'})`),
          h('span', null, h('i', { class: 'sw', style: 'background:var(--bar-muted)' }), 'Other posts'),
          h('span', null, h('i', { class: 'ln' }), 'Median'))),
      chartHost,
      h('p', { class: 'chart-caption', text: (outCount ? 'The number over a bar is how many times the median it got. ' : '') + 'Click a bar to open the post.' })) : null;

    const had = $('#a-results').contains(document.activeElement);
    $('#a-results').replaceChildren(h('div', { class: 'panel' }, head, tiles, lastAnalytics.nex.box, notes, chartCard, tableCard));
    if (had) focusCard(head); // the card that had the keyboard went: the result takes it
    if (chartCard) drawChart(chartHost, r.items, metric, sm.median, word);
    drawTable(tableCard, r, state);
    drawNexlevNumbers();
  }

  // ---- NexLev numbers for a YouTube channel
  /* With NexLev connected (Settings > NexLev), a YouTube channel's analysis gets a "NexLev numbers" button: NexLev's
     estimates of the channel (its money, its outlier score…). Only a click asks, never the page by itself: each lookup
     counts against the user's NexLev allowance. The answer is kept in the analysis, by the app too (so it's back after
     a reload), and goes into its JSON file. NexLev's words reach the page only as text. */
  const NEXLEV_CARD = { card: '#s-nexlev', focus: ['#s-nexlev-again', '#s-nexlev-connect'] };
  // The channel's id (UC and 22 more letters, digits, - or _) when the analysis is a whole YouTube channel, else null.
  function youtubeChannelId(r, url = '') {
    if (!r || r.kind !== 'profile' || r.platform !== 'youtube') return null;
    const p = r.profile || {};
    if (/^playlist/i.test(p.subtitle || '') || /[?&]list=|\/playlist\b/i.test(url || '')) return null;
    for (const id of [r.channel_id, p.channel_id, p.channelId, p.id]) {
      if (typeof id === 'string' && /^UC[\w-]{22}$/.test(id)) return id;
    }
    for (const link of [p.url, url]) {
      const m = /youtube\.com\/channel\/([\w-]{24})(?![\w-])/i.exec(String(link || ''));
      if (m && m[1].startsWith('UC')) return m[1];
    }
    return null;
  }
  // NexLev turned the kept sign-in down when it was last asked: Connect NexLev again (Settings). The status says so;
  // after the NexLev card read its own status (it leaves this out of STATUS.nexlev), that answer says it.
  function nexlevNeedsSignIn() {
    const st = STATUS && STATUS.nexlev;
    return st && 'needs_sign_in' in st ? !!st.needs_sign_in : !!(NEXLEV && NEXLEV.needs_sign_in);
  }
  // The part under the tiles, made once for each analysis, so a redraw keeps the button and its keyboard focus. A
  // screen reader hears what a lookup costs with the button, and what comes under it (busy, what went wrong).
  let nexlevParts = 0;
  function nexlevPart() {
    const id = `nexlev-${++nexlevParts}`;
    const button = btn('NexLev numbers', askNexlev, 'btn small', 'chart', { 'aria-describedby': id + '-cost' });
    const result = h('div', { class: 'card-result', 'aria-live': 'polite' });
    const ask = h('div', { class: 'nexlev-ask' }, button,
      h('p', { class: 'muted small', id: id + '-cost', text: 'Uses one NexLev channel lookup (Free accounts get 2 a day).' }), result);
    const again = h('p', { class: 'nexlev-again' }, icon('alert'),
      h('span', { id: id + '-again', text: 'NexLev needs you to connect again: Settings → NexLev' }),
      btn('Open Settings', () => goToSetting(NEXLEV_CARD), 'btn small', null, { 'aria-describedby': id + '-again' }));
    const answer = h('div', { class: 'nexlev-answer', tabindex: '-1' });
    return { box: h('div', { class: 'nexlev-box' }, ask, again, answer), ask, button, result, again, answer };
  }
  /* Shows what fits now: NexLev's numbers once they're in; otherwise, for a YouTube channel, the button while NexLev
     can be asked (busy while it is, with what went wrong last time under it), or "connect again" when NexLev needs a
     new sign-in: when the status says so, and after NexLev told a press so (409), also when it ended the sign-in
     itself, which leaves it not connected; otherwise (not connected) nothing. Drawn again after each status check
     (NexLev may have been connected or disconnected meanwhile). */
  function drawNexlevNumbers() {
    const a = lastAnalytics;
    if (!a || !a.nex) return;
    const { box, ask, button, result, again, answer } = a.nex;
    const saved = a.result.nexlev && typeof a.result.nexlev === 'object' ? a.result.nexlev : null;
    const forThis = !saved && !!a.id && !!youtubeChannelId(a.result, a.url);
    const usable = nexlevConnected() && !nexlevNeedsSignIn();
    const needs = forThis && !a.nexBusy && !usable && (nexlevNeedsSignIn() || !!a.nexSignIn);
    const had = ask.contains(document.activeElement) || again.contains(document.activeElement);
    ask.hidden = !forThis || !(a.nexBusy || usable);
    again.hidden = !needs;
    if (a.nexBusy) button.setAttribute('aria-disabled', 'true');
    else button.removeAttribute('aria-disabled');
    if (a.nexBusy) cardResult(result, 'wait', ['Asking NexLev… This can take a minute or two.']);
    else if (a.nexError && !a.nexSignIn) { // "connect again" is said by its own line, and goes once that's done
      const fix = settingsTarget(a.nexError); // "press Connect NexLev again in Settings → NexLev"
      cardResult(result, 'bad', [fix ? [a.nexError, ' ', fixButton(fix, 'btn small')] : a.nexError]);
    } else cardResult(result, '');
    replaceKids(answer, saved ? nexlevAnswer(saved) : []);
    box.hidden = ask.hidden && again.hidden && !saved;
    // The button that had the keyboard went: the focus goes to what took its place
    if (had && ask.hidden && again.hidden) answer.focus({ preventScroll: true });
    else if (had && ask.hidden) $('button', again).focus({ preventScroll: true });
  }
  // One request at a time: a click while NexLev is being asked does nothing. Nothing is asked again by itself.
  async function askNexlev() {
    const a = lastAnalytics;
    const id = a && youtubeChannelId(a.result, a.url);
    if (!a || a.nexBusy || !id || !a.id) return;
    a.nexBusy = true;
    a.nexError = null;
    a.nexSignIn = false;
    drawNexlevNumbers();
    try {
      const answer = await api.post('/api/nexlev/channel', { channel_id: id, job_id: a.id });
      if (answer && typeof answer === 'object') a.result.nexlev = answer; // the app keeps it in the analysis too
      else a.nexError = 'NexLev sent no answer. Try again later.';
    } catch (err) {
      a.nexError = err.message;
      a.nexSignIn = err.status === 409; // connect NexLev (again): this part says so until NexLev can be asked
      if (err.offline) setOnline(false);
      else await loadStatus(); // NexLev may have turned the sign-in down, or ended it: drawn once that's known
    } finally {
      a.nexBusy = false;
      drawNexlevNumbers();
    }
  }
  const usd = (v, cents = false) => new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD', minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: cents ? 2 : 0,
  }).format(v);
  // How old a channel is: "20 days", "8 months" or "3.2 years".
  function ageWords(days) {
    if (days < 61) return Math.round(days) === 1 ? '1 day' : `${nf.format(Math.round(days))} days`;
    if (days < 730) return `${Math.round(days / 30.44)} months`;
    return `${oneDecimal(days / 365.25)} years`;
  }
  // A country's name from its two-letter code ("US" → "United States"); anything else as it came.
  function countryName(value) {
    if (!/^[A-Za-z]{2}$/.test(value)) return value;
    try {
      const name = new Intl.DisplayNames(['en'], { type: 'region' }).of(value.toUpperCase());
      return name && name !== 'Unknown Region' ? name : value;
    } catch { return value; }
  }
  // NexLev's own words without the marks of its formatting (## headings, **bold**, `code`), still as plain text.
  const plainWords = text => text.replace(/^#{1,6}[ \t]+/gm, '').replace(/\*\*(.+?)\*\*|__(.+?)__/g, '$1$2').replace(/`([^`\n]+)`/g, '$1');
  /* NexLev's answer ({ fields, text, fetched }) as a second row of tiles marked "NexLev estimate", with only the numbers
     it gave (money in US dollars, rounded). When none could be read, NexLev's own words in a plain box. */
  function nexlevAnswer(n) {
    const f = n.fields && typeof n.fields === 'object' ? n.fields : n;
    const num = key => (isNum(f[key]) ? f[key] : null);
    const words = key => (typeof f[key] === 'string' && f[key].trim() ? f[key].trim() : null);
    const categories = Array.isArray(f.categories)
      ? f.categories.filter(c => typeof c === 'string' && c.trim()).map(c => c.trim()).join(', ') : words('categories');
    const fetched = typeof n.fetched === 'string' && !Number.isNaN(Date.parse(n.fetched)) ? Date.parse(n.fetched) : null;
    const age = num('channel_age_days');
    const tiles = [
      num('monthly_revenue') != null && tile('Monthly revenue', usd(f.monthly_revenue), 'from YouTube ads'),
      num('rpm') != null && tile('RPM', usd(f.rpm, true), 'earned per 1,000 views'),
      num('outlier_score') != null && tile('Outlier score', oneDecimal(f.outlier_score), 'compared with channels like it'),
      typeof f.monetized === 'boolean' && tile('Monetized', f.monetized ? 'Yes' : 'No'),
      num('avg_monthly_uploads') != null && tile('Uploads a month', oneDecimal(f.avg_monthly_uploads), 'on average'),
      num('avg_video_length_seconds') != null && tile('Average video length', fmt.dur(f.avg_video_length_seconds)),
      words('country') && tile('Country', countryName(words('country')), null, null, true),
      categories && tile('Categories', categories, null, null, true),
      age != null && tile('Channel age', ageWords(age), fetched ? 'since ' + fmt.month((fetched - age * 86400000) / 1000) : null),
    ].filter(Boolean);
    const text = typeof n.text === 'string' ? n.text.trim() : '';
    return [
      h('div', { class: 'nexlev-head' },
        h('span', { class: 'nexlev-mark', text: 'NexLev estimate' }),
        fetched && h('span', { class: 'muted small', text: 'Asked on ' + fmt.date(fetched / 1000) })),
      tiles.length ? evenTiles(h('div', { class: 'tiles nexlev-tiles' }, tiles))
        : text ? h('div', { class: 'nexlev-text', text: plainWords(text) })
          : h('p', { class: 'muted small', text: "NexLev didn't send any numbers for this channel." }),
    ];
  }

  function redrawChart() {
    if (!lastAnalytics) return;
    const host = $('#a-results .chart');
    if (host) drawChart(host, lastAnalytics.result.items, lastAnalytics.result.metric, lastAnalytics.result.summary.median, METRIC_WORD[lastAnalytics.result.metric] || lastAnalytics.result.metric);
  }
  let resizeTimer;
  window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(redrawChart, 150); });

  // The chart shows counts, so gridlines sit on whole numbers (no 2.5 or 0.5 steps, which would print rounded).
  function niceTicks(max, count = 4) {
    if (!(max > 0)) return [0, 1];
    const raw = max / count;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const norm = raw / mag;
    const nice = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? (mag >= 10 ? 2.5 : 2) : norm <= 5 ? 5 : 10;
    const step = Math.max(1, nice * mag);
    const ticks = [];
    for (let i = 0; i * step < max + step; i++) {
      ticks.push(Math.round(i * step * 1000) / 1000);
      if (i * step >= max) break;
    }
    return ticks;
  }

  function barPath(x, y, w, hgt, r) {
    if (hgt <= 0) return '';
    r = Math.max(0, Math.min(r, w / 2, hgt));
    return `M${x},${y + hgt}V${y + r}A${r},${r} 0 0 1 ${x + r},${y}H${x + w - r}A${r},${r} 0 0 1 ${x + w},${y + r}V${y + hgt}Z`;
  }

  function drawChart(host, items, metric, median, word) {
    const data = items.filter(it => isNum(it[metric]));
    if (data.length < 2) { host.replaceChildren(h('div', { class: 'empty', text: 'Not enough posts with numbers to draw a chart.' })); return; }
    const ordered = data.every(it => it.timestamp) ? [...data].sort((a, b) => a.timestamp - b.timestamp) : [...data].reverse();
    const W = Math.max(320, Math.round(host.clientWidth || 860));
    const H = 250;
    const m = { t: 24, r: 84, b: 28, l: 52 }; // room at the top for a label over the tallest bar
    const pw = W - m.l - m.r, ph = H - m.t - m.b;
    const max = Math.max(...ordered.map(d => d[metric]), median || 0);
    const ticks = niceTicks(max, 4);
    const top = ticks[ticks.length - 1] || 1;
    const y = v => m.t + ph - (v / top) * ph;
    const n = ordered.length;
    const slot = pw / n;
    const gap = slot >= 6 ? 2 : slot >= 3 ? 1 : 0;
    const bw = Math.max(1, Math.min(24, slot - gap));
    const svg = svgEl('svg', {
      viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', tabindex: 0,
      'aria-label': `${word} per post for ${n} posts, oldest to newest. Median ${fmt.small(median)}. Use the left and right arrow keys to read each post; the table below lists every value.`,
    });
    for (const t of ticks) {
      const ty = Math.round(y(t)) + 0.5;
      svg.append(svgEl('line', { class: t === 0 ? 'axis' : 'grid', x1: m.l, x2: m.l + pw, y1: ty, y2: ty }));
      svg.append(svgEl('text', { x: m.l - 8, y: ty + 4, 'text-anchor': 'end' }, fmt.compact(t)));
    }
    const bars = ordered.map((d, i) => {
      const v = d[metric];
      const x = m.l + i * slot + (slot - bw) / 2;
      const yt = y(v);
      const path = svgEl('path', { d: barPath(x, yt, bw, m.t + ph - yt, 4), class: isOutlier(d, metric, median) ? 'b-out' : 'b-norm' });
      svg.append(path);
      return path;
    });
    if (median) {
      const my = Math.round(y(median)) + 0.5;
      svg.append(svgEl('line', { class: 'median', x1: m.l, x2: m.l + pw, y1: my, y2: my }));
      svg.append(svgEl('text', { x: m.l + pw + 8, y: my + 4 }, 'Median ' + fmt.small(median)));
    }
    if (ordered[0].timestamp && ordered[n - 1].timestamp) {
      const approx = ordered.some(d => d.approx_date);
      svg.append(svgEl('text', { x: m.l, y: H - 8 }, (approx ? '≈ ' : '') + fmt.month(ordered[0].timestamp)));
      svg.append(svgEl('text', { x: m.l + pw, y: H - 8, 'text-anchor': 'end' }, (approx ? '≈ ' : '') + fmt.month(ordered[n - 1].timestamp)));
    } else {
      svg.append(svgEl('text', { x: m.l, y: H - 8 }, 'Older'));
      svg.append(svgEl('text', { x: m.l + pw, y: H - 8, 'text-anchor': 'end' }, 'Newer'));
    }
    // The 3 biggest outliers get their × value over the bar (from the data, not from the bar's height), in text colour,
    // biggest first and at least 40 px apart. Screen readers skip them: the chart's description and the table give
    // every value.
    const placed = [];
    ordered.map((d, i) => [d, i]).filter(([d]) => isNum(d.outlier) && d.outlier >= 2)
      .sort((a, b) => b[0].outlier - a[0].outlier)
      .forEach(([d, i]) => {
        const cx = Math.min(Math.max(m.l + i * slot + slot / 2, m.l + 16), m.l + pw - 16); // kept inside the plot
        if (placed.length >= 3 || placed.some(x => Math.abs(x - cx) < 40)) return;
        placed.push(cx);
        svg.append(svgEl('text', { class: 'out-label', x: Math.round(cx), y: Math.round(y(d[metric])) - 6, 'text-anchor': 'middle', 'aria-hidden': 'true' }, fmt.x(d.outlier)));
      });
    const overlay = svgEl('rect', { x: m.l, y: m.t, width: pw, height: ph, fill: 'transparent', style: 'cursor:pointer' });
    svg.append(overlay);

    let active = -1;
    const setActive = (i, cx, cy) => {
      if (active >= 0) bars[active].classList.remove('b-active');
      active = i;
      bars[i].classList.add('b-active');
      showTip(ordered[i], metric, word, cx, cy);
    };
    const clear = () => { if (active >= 0) bars[active].classList.remove('b-active'); active = -1; hideTip(); };
    const indexAt = clientX => {
      const rect = svg.getBoundingClientRect();
      const px = (clientX - rect.left) * (W / rect.width);
      return Math.min(n - 1, Math.max(0, Math.floor((px - m.l) / slot)));
    };
    overlay.addEventListener('pointermove', e => setActive(indexAt(e.clientX), e.clientX, e.clientY));
    overlay.addEventListener('pointerleave', clear);
    overlay.addEventListener('click', e => { const d = ordered[indexAt(e.clientX)]; if (d && d.url) window.open(d.url, '_blank', 'noopener'); });
    svg.addEventListener('keydown', e => {
      const keys = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity };
      // Enter opens the post shown, once: held down, its repeats would open a new tab each
      if (e.key === 'Enter' && active >= 0) {
        e.preventDefault();
        if (!e.repeat) window.open(ordered[active].url, '_blank', 'noopener');
        return;
      }
      if (!(e.key in keys)) return;
      e.preventDefault();
      let i = active < 0 ? (keys[e.key] > 0 ? 0 : n - 1) : active + keys[e.key];
      i = Math.min(n - 1, Math.max(0, isFinite(i) ? i : (keys[e.key] > 0 ? n - 1 : 0)));
      const br = bars[i].getBoundingClientRect();
      setActive(i, br.left + br.width / 2, br.top);
    });
    svg.addEventListener('blur', clear);
    host.replaceChildren(svg);
  }

  function showTip(d, metric, word, x, y) {
    const tip = $('#tooltip');
    tip.replaceChildren(
      h('div', { class: 'tv', text: `${fmt.int(d[metric])} ${word}` }),
      h('div', { class: 'tt', text: d.title || '(no caption)' }),
      h('div', { class: 'tt', text: [fmt.date(d.timestamp, d.approx_date), isNum(d.outlier) ? `${fmt.x(d.outlier)} the median` : null].filter(Boolean).join(' · ') }));
    tip.hidden = false;
    const r = tip.getBoundingClientRect();
    let left = x + 14, topPos = y - r.height - 12;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (topPos < 8) topPos = y + 18;
    tip.style.left = Math.max(8, left) + 'px';
    tip.style.top = topPos + 'px';
  }
  const hideTip = () => { $('#tooltip').hidden = true; };

  function sortedItems(r, state) {
    const idx = r.items.map((it, i) => i);
    if (!state.sort) return idx;
    const key = state.sort;
    return idx.sort((a, b) => {
      const va = r.items[a][key], vb = r.items[b][key];
      if (va == null && vb == null) return a - b;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (typeof va === 'string') return state.dir * va.localeCompare(vb);
      return state.dir * (va - vb);
    });
  }

  // The ticked posts, in the order the table shows them.
  const pickedRows = (r, state) => sortedItems(r, state).filter(i => state.selected.has(i));
  // Videos can be described; photos, carousels and text or link posts can't.
  const VIDEO_TYPES = ['video', 'short', 'live', 'reel'];
  const isVideoPost = it => !it.type || VIDEO_TYPES.includes(it.type);
  // A table that can scroll sideways fades at its right edge, until it's scrolled to the end.
  /* While the table can scroll sideways, its right edge fades: more columns are there. The fade lies over the table
     (style.css, .table-box::after), short of its scrollbars, which show at all times on Windows. */
  function tableEdge(wrap) {
    const more = wrap.scrollLeft + wrap.clientWidth < wrap.scrollWidth - 1;
    wrap.classList.toggle('more', more);
    const box = wrap.parentElement;
    if (!box) return;
    box.classList.toggle('more', more);
    box.style.setProperty('--bar-w', Math.max(0, wrap.offsetWidth - wrap.clientWidth) + 'px');
    box.style.setProperty('--bar-h', Math.max(0, wrap.offsetHeight - wrap.clientHeight) + 'px');
  }
  window.addEventListener('resize', () => $$('#a-results .table-wrap').forEach(tableEdge));
  /* The keyboard on a cell partly out of the table's sight (a column name, in a narrow window): the browser doesn't
     move the table for one it can partly see, so the table moves sideways here until the whole cell shows, clear of
     the fade at the right edge (32 px), with its ring. A cell wider than what shows keeps its start in sight. */
  function cellInView(wrap, el) {
    const cell = el.closest('th, td') || el;
    const r = cell.getBoundingClientRect(), b = wrap.getBoundingClientRect();
    const left = b.left + wrap.clientLeft + 8, right = b.left + wrap.clientLeft + wrap.clientWidth - 40;
    if (r.left < left) wrap.scrollLeft -= left - r.left;
    else if (r.right > right) wrap.scrollLeft += Math.min(r.right - right, r.left - left);
  }
  /* Whether the keyboard put the focus there (Tab, or Enter on a column name, which draws the table again). A click
     or a tap focuses a column name too, on the press: moving the table then would put the release on the next column,
     and nothing would sort. A browser that can't tell: as for a click. */
  function byKeyboard(el) {
    try { return el.matches(':focus-visible'); } catch { return false; }
  }

  // Sends the ticked posts to a tab, in the table's order: to Transcripts with what the table says about each one,
  // and to Describe only the videos, with their lengths.
  function sendPicked(r, state, tab) {
    const rows = pickedRows(r, state).filter(i => r.items[i].url);
    if (!rows.length) { toastError('Tick at least one post first'); return; }
    const link = i => normalizeLink(r.items[i].url);
    if (tab === 'describe') {
      const videos = rows.filter(i => isVideoPost(r.items[i]));
      sendLinks('describe', videos.map(link), {
        lengths: Object.fromEntries(videos.map(i => [link(i), r.items[i].duration])), skipped: rows.length - videos.length,
      });
      return;
    }
    const group = groupWord(r);
    const facts = tab === 'transcripts' ? Object.fromEntries(rows.map(i => {
      const it = r.items[i];
      return [link(i), { metric: r.metric, value: isNum(it[r.metric]) ? it[r.metric] : null, outlier: isNum(it.outlier) ? it.outlier : null,
        timestamp: it.timestamp || null, approx: !!it.approx_date, group }];
    })) : null;
    sendLinks(tab, rows.map(link), { facts });
  }

  // "Copy titles": the ticked posts (or every post, when none is ticked) in the table's order, one a line:
  // "Why cats knock things over — 293,424 views · 7.7× the median · Sep 7, 2026 — https://…".
  function copyTitles(r, state) {
    const ticked = pickedRows(r, state);
    const rows = ticked.length ? ticked : sortedItems(r, state);
    if (!rows.length) return;
    const word = METRIC_WORD[r.metric] || r.metric;
    const lines = rows.map(i => {
      const it = r.items[i];
      const facts = [isNum(it[r.metric]) ? `${fmt.int(it[r.metric])} ${word}` : null,
        isNum(it.outlier) ? `${fmt.x(it.outlier)} the median` : null,
        it.timestamp ? fmt.date(it.timestamp, it.approx_date) : null].filter(Boolean).join(' · ');
      return [String(it.title || '').replace(/\s+/g, ' ').trim() || '(no caption)', facts, it.url].filter(Boolean).join(' — ');
    });
    const n = rows.length;
    copyText(lines.join('\n'), n === 1 ? `Copied 1 title with its ${word} and link.`
      : `Copied ${ticked.length ? '' : 'all '}${fmt.int(n)} titles with their ${word} and links.`);
  }

  function drawTable(card, r, state) {
    // The redraw replaces every control, so remember which one had focus and focus its new copy after, and how far
    // the table was moved sideways (a column sorted with a click stays where it was)
    const focused = card.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    const sideways = $('.table-wrap', card)?.scrollLeft || 0;
    // "vs. median" comes right after the date, so it stays in sight in a narrow window (the CSV and JSON keep the order)
    const cols = [...r.columns.filter(c => c.key === 'outlier'), ...r.columns.filter(c => c.key !== 'outlier')];
    const count = h('span', { class: 'muted small' });
    const textOnly = r.platform === 'reddit' && !r.items.some(it => it.type === 'video');
    const tools = h('div', { class: 'table-tools' },
      h('h2', { text: 'All posts' }), count, h('span', { class: 'grow' }),
      isNum(r.summary.median) && btn('Select outliers', () => {
        state.selected = outlierRows(r);
        drawTable(card, r, state);
      }, 'btn small', null, { 'data-focus': 'outliers' }),
      btn('Select none', () => { state.selected.clear(); drawTable(card, r, state); }, 'btn small ghost', null, { 'data-focus': 'none' }),
      btn('CSV', () => saveFile(safeName(r.profile.name || 'analytics') + '.csv', toCSV(r), 'text/csv'), 'btn small ghost', 'download'),
      btn('JSON', () => saveFile(safeName(r.profile.name || 'analytics') + '.json', JSON.stringify(r, null, 2), 'application/json'), 'btn small ghost', 'download'));
    // What to do with the ticked posts, on a row of its own. Describe shows when the table has videos.
    const actLabel = h('span', { class: 'act-label' });
    const transcribe = btn(textOnly ? 'Get selected posts as text' : 'Transcribe selected', () => sendPicked(r, state, 'transcripts'), 'btn small', 'text', { 'data-focus': 'transcribe' });
    const describe = r.items.some(isVideoPost) ? btn('Describe selected', () => sendPicked(r, state, 'describe'), 'btn small', 'video', { 'data-focus': 'describe' }) : null;
    const download = btn('Download selected', () => sendPicked(r, state, 'download'), 'btn small', 'download', { 'data-focus': 'download' });
    const actions = h('div', { class: 'table-actions' }, actLabel, transcribe, describe, download,
      btn('Copy titles', () => copyTitles(r, state), 'btn small', 'copy', { 'data-focus': 'copy-titles', title: 'The ticked posts (or all of them), one a line, with their numbers and link' }));
    // The count, the row's words and the buttons follow the ticks: "Transcribe 9 selected" stands out once posts are ticked
    const label = (b, text) => { if (b) b.lastChild.textContent = text; };
    const refreshCount = () => {
      const n = state.selected.size, all = r.items.length, num = fmt.int(n);
      count.className = n ? 'sel-count' : 'muted small';
      count.textContent = n ? `${num} of ${fmt.int(all)} selected` : `${all} posts`;
      actLabel.textContent = n ? `With the ${num} selected ${n === 1 ? 'post' : 'posts'}:` : 'Tick posts in the table, then:';
      label(transcribe, textOnly ? (n ? `Get ${num} selected ${n === 1 ? 'post' : 'posts'} as text` : 'Get selected posts as text')
        : n ? `Transcribe ${num} selected` : 'Transcribe selected');
      transcribe.classList.toggle('primary', n > 0);
      label(describe, n ? `Describe ${num} selected` : 'Describe selected');
      label(download, n ? `Download ${num} selected` : 'Download selected');
    };

    const header = (label, key, numeric) => {
      if (!key) return h('th', { class: numeric ? 'n' : null, text: label });
      const arrow = state.sort === key ? (state.dir > 0 ? '▲' : '▼') : '';
      return h('th', {
        class: 'sortable' + (numeric ? ' n' : ''), tabindex: 0, 'data-focus': 'sort-' + key,
        'aria-sort': state.sort === key ? (state.dir > 0 ? 'ascending' : 'descending') : 'none',
        onclick: () => { state.dir = state.sort === key ? -state.dir : -1; state.sort = key; drawTable(card, r, state); },
        onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (!e.repeat) e.currentTarget.click(); } },
      }, label, ' ', h('span', { class: 'arrow', text: arrow }));
    };
    const allBox = h('input', { type: 'checkbox', 'aria-label': 'Select all', 'data-focus': 'all' });
    allBox.checked = state.selected.size === r.items.length && r.items.length > 0;
    allBox.addEventListener('change', () => {
      state.selected = allBox.checked ? new Set(r.items.map((_, i) => i)) : new Set();
      drawTable(card, r, state);
    });
    const thead = h('thead', null, h('tr', null,
      h('th', null, allBox), h('th', { class: 'thumb-col' }), header('Post', 'title', false), header('Date', 'timestamp', false),
      cols.map(c => header(c.label, c.key, true))));
    const tbody = h('tbody');
    for (const i of sortedItems(r, state)) {
      const it = r.items[i];
      const box = h('input', { type: 'checkbox', 'aria-label': 'Select post' });
      box.checked = state.selected.has(i);
      // A ticked row is washed in blue, with a blue edge
      const row = h('tr', { class: box.checked ? 'sel' : null },
        h('td', null, box),
        h('td', { class: 'thumb-col' }, img(it.thumbnail, 'row-thumb')),
        h('td', { class: 'title-cell' }, h('a', { href: it.url, target: '_blank', rel: 'noopener noreferrer', title: it.title || '' },
          it.pinned && h('span', { class: 'type pinned', text: 'pinned', title: 'Pinned to the top of the profile. Left out of the median and posts per week.' }),
          it.type && h('span', { class: 'type', text: it.type }), it.title || '(no caption)')),
        h('td', { class: 'num' + (it.approx_date ? ' approx' : ''), style: 'white-space:nowrap', text: fmt.date(it.timestamp, it.approx_date) }),
        cols.map(c => {
          const v = it[c.key];
          if (c.type === 'x') {
            const hi = isNum(v) && v >= 2;
            return h('td', { class: 'n' }, h('span', { class: 'out' + (hi ? ' hi' : '') }, hi && h('i', { title: '2× the median or more' }), fmt.x(v)));
          }
          return h('td', { class: 'n', text: fmt.value(v, c.type) });
        }));
      box.addEventListener('change', () => {
        box.checked ? state.selected.add(i) : state.selected.delete(i);
        row.classList.toggle('sel', box.checked);
        refreshCount();
        allBox.checked = state.selected.size === r.items.length;
      });
      tbody.append(row);
    }
    const wrap = r.items.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'data' }, thead, tbody)) : null;
    card.replaceChildren(...[tools, wrap && actions, wrap ? h('div', { class: 'table-box' }, wrap)
      : h('div', { class: 'empty', text: 'No posts to show.' })].filter(Boolean));
    if (wrap) {
      wrap.addEventListener('scroll', () => tableEdge(wrap), { passive: true });
      wrap.addEventListener('focusin', e => { if (byKeyboard(e.target)) cellInView(wrap, e.target); });
      wrap.scrollLeft = sideways;
      tableEdge(wrap);
    }
    refreshCount();
    if (focused) $(`[data-focus="${CSS.escape(focused)}"]`, card)?.focus({ preventScroll: true });
  }

  function csvCell(v, isText) {
    if (v == null) return '';
    let s = String(v);
    if (isText && /^[=+\-@\t\r]/.test(s)) s = "'" + s; // stop spreadsheet formula injection
    return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function toCSV(r) {
    const cols = r.columns;
    const head = ['Title', 'URL', 'Date', 'Date is approximate', 'Type', ...cols.map(c => c.type === 'dur' ? c.label + ' (seconds)' : c.label)];
    const rows = r.items.map(it => [
      csvCell(it.title, true), csvCell(it.url, true),
      it.timestamp ? new Date(it.timestamp * 1000).toISOString().slice(0, 10) : '',
      it.approx_date ? 'yes' : '', csvCell(it.type, true),
      ...cols.map(c => {
        const v = it[c.key];
        if (!isNum(v)) return '';
        return c.type === 'pct' ? v.toFixed(4) : c.type === 'x' ? v.toFixed(2) : Math.round(v);
      }),
    ].join(','));
    return '﻿' + [head.map(x => csvCell(x, true)).join(','), ...rows].join('\r\n');
  }

  // ------------------------------------------------------------------ settings
  let SETTINGS = null;
  // Each saved key and its box(es): the OpenAI key is used for transcripts and for descriptions, so it has two
  // boxes, kept in step. KEY_CHECK is the key's name for the Check key button.
  const KEY_FIELDS = {
    groq_api_key: ['#s-groq-key'], openai_api_key: ['#s-openai-key', '#s-openai-key-v'], youtube_api_key: ['#s-youtube-key'],
    anthropic_api_key: ['#s-anthropic-key'], gemini_api_key: ['#s-gemini-key'],
  };
  const KEY_CHECK = { groq_api_key: 'groq', openai_api_key: 'openai', youtube_api_key: 'youtube', anthropic_api_key: 'claude', gemini_api_key: 'gemini' };
  const keyFields = key => KEY_FIELDS[key].map(sel => $(sel).closest('.key-field'));
  // Where each AI's key goes: in Describe video, and for the transcription engines.
  const KEY_INPUT = { claude: '#s-anthropic-key', gemini: '#s-gemini-key', openai: '#s-openai-key-v' };
  const ENGINE_KEY_SETTING = { groq: { card: '#s-transcribe', focus: '#s-groq-key' }, openai: { card: '#s-transcribe', focus: '#s-openai-key' } };

  /* Settings save themselves: each change posts only its own field, one request at a time, so two quick changes
     can't overtake each other. A save that fails doesn't stop the ones after it. */
  let saveQueue = Promise.resolve();
  let settingsSaves = 0; // counts the saves, so an answer to an older read of the settings can't undo one
  function saveSettings(body, card = null) {
    const run = saveQueue.then(async () => {
      const before = SETTINGS || {};
      const s = await api.post('/api/settings', body);
      settingsSaves++;
      SETTINGS = s;
      // The other tabs keep what the user picked there (say Gemini, after adding its key from the Describe tab's
      // note), unless this save changed the default itself.
      if (s.transcript_language !== before.transcript_language) $('#t-lang').value = s.transcript_language;
      if (s.describe_provider !== before.describe_provider) $('#v-provider').value = s.describe_provider || 'claude';
      if (s.describe_language !== before.describe_language) $('#v-language').value = s.describe_language || 'English';
      settingsChanged();
      flashSaved(card);
      return s;
    });
    saveQueue = run.catch(() => {});
    return run.catch(err => { if (err.offline) setOnline(false); throw err; });
  }

  // After a save: the key chips, the cookies line, the header button, the notes and both setup lists follow it, then
  // the status is read again (a saved or removed key can change whether Claude is ready).
  function settingsChanged() {
    fillCookies(SETTINGS);
    drawPill();
    statusViews();
    loadStatus();
  }

  // "Saved" with a tick next to the card's title, for 3 seconds.
  function flashSaved(card) {
    const note = card && $('.saved-note', card);
    if (!note) return;
    note.replaceChildren(icon('check'), 'Saved');
    clearTimeout(note.timer);
    note.timer = setTimeout(() => note.replaceChildren(), 3000);
  }

  /* "Not saved: …" in red under a field (under its row, or under the list for a choice); no message removes it. A
     text box keeps what was typed, so it can be fixed. stopped: the app had stopped (see backOnline), as { field,
     base, value }: the setting, what was saved before, and what couldn't be saved. */
  function fieldError(el, message = '', stopped = null) {
    const anchor = el.closest('.radio-cards, .sub-option, .row') || el;
    let line = anchor.nextElementSibling;
    if (line && !line.classList.contains('field-error')) line = null;
    if (el.type === 'text') { if (message) el.setAttribute('aria-invalid', 'true'); else el.removeAttribute('aria-invalid'); }
    if (!message) { if (line) line.remove(); return; }
    if (!line) { line = h('p', { class: 'field-error', role: 'alert' }); anchor.after(line); }
    line.field = el;
    line.stopped = stopped || null;
    line.toggleAttribute('data-offline', !!stopped);
    line.replaceChildren(icon('alert'), h('span', null, ...fileSafe('Not saved: ' + message)));
  }
  // What a save that found the app stopped leaves for backOnline: the setting, what was saved then, and the value.
  const stoppedSave = (err, field, value) => (err.offline ? { field, base: SETTINGS ? SETTINGS[field] : undefined, value } : null);
  const CHANGED_ELSEWHERE = 'it was changed in another window meanwhile. Press Enter to save this instead.';

  /* The app answers again after it had stopped. What couldn't be saved meanwhile is saved now, if its box still
     holds what couldn't be saved and the setting is still as it was then: another window (the one the Start file
     opened, say) may have saved something newer meanwhile, which is kept, and the line says so. A box that was
     changed since (a download folder half typed, say) is left for the user to save. Under a menu or a choice (they
     went back to what's saved) and under a key that wasn't typed, the "app has stopped" line goes. One at a time,
     after reading what's saved now. */
  let backRun = Promise.resolve();
  function backOnline() {
    backRun = backRun.then(saveWhatWaited).catch(() => {});
    return backRun;
  }
  async function saveWhatWaited() {
    if (!$('#tab-settings .field-error[data-offline]') && !offlineKeys.size) return;
    await fetchSettings(); // if the app has stopped again, everything waits for the next time it answers
    drawPill();
    statusViews();
    for (const line of $$('#tab-settings .field-error[data-offline]')) {
      const el = line.field, was = line.stopped || {};
      if (!el || el.type !== 'text') { if (el) fieldError(el); else line.remove(); continue; }
      const value = el.value.trim();
      const saved = SETTINGS && was.field ? SETTINGS[was.field] : undefined;
      if (saved !== undefined && value === saved) fieldError(el); // saved already (in another window, say)
      else if (value !== was.value) {
        // Changed since: saved when the user says so (for the folder, "Use this folder" still shows)
        if (el === folderBox) fieldError(el); else fieldError(el, 'press Enter to save it.');
      } else if (was.base !== undefined && saved !== was.base) fieldError(el, CHANGED_ELSEWHERE);
      else if (el === folderBox) useFolder();
      else el.dispatchEvent(new Event('change'));
      if (el === folderBox) folderButton();
    }
    for (const key of [...offlineKeys]) {
      offlineKeys.delete(key);
      const box = KEY_FIELDS[key].map(sel => $(sel)).find(b => b.value.trim() && b.hasAttribute('aria-invalid'));
      if (!box) {
        if ($('.key-result', keyFields(key)[0]).classList.contains('bad')) keyResult(key, '', () => []);
        continue;
      }
      const was = box.stopped || {};
      const message = box.value.trim() !== was.value ? 'Not saved: press Enter to save it.'
        : was.base === undefined || keyEnd(key) === was.base ? ''
          : SETTINGS[key + '_set'] ? 'Not saved: another key was saved in another window meanwhile. Press Enter to save this one instead.'
            : 'Not saved: the key was removed in another window meanwhile. Press Enter to save this one instead.';
      if (message) keyResult(key, 'bad', () => [icon('alert'), h('span', null, message)]);
      else saveKey(key, box);
    }
  }

  /* Menus, tick boxes and text boxes save when they change (a text box when you leave it or press Enter), each with
     only its own field. */
  const AUTO_SAVE = {
    '#s-model': () => ({ whisper_model: $('#s-model').value }),
    '#s-claude-model': () => ({ claude_model: $('#s-claude-model').value }),
    '#s-gemini-model': () => ({ gemini_model: $('#s-gemini-model').value.trim() }),
    '#s-gemini-listen': () => ({ gemini_listen: $('#s-gemini-listen').checked }), // sent as a JSON boolean
    '#s-openai-model': () => ({ openai_vision_model: $('#s-openai-model').value.trim() }),
    '#s-ollama-url': () => ({ ollama_url: $('#s-ollama-url').value.trim() }),
    '#s-ollama-model': () => ({ ollama_model: $('#s-ollama-model').value.trim() }),
    '#s-describe-lang': () => ({ describe_language: $('#s-describe-lang').value.trim() }),
    '#s-browser': () => ({ cookies_browser: $('#s-browser').value }),
    '#s-lang': () => ({ transcript_language: $('#s-lang').value }),
    '#s-proxy': () => ({ proxy: $('#s-proxy').value.trim() }),
    '#s-claude-spend': () => ({ claude_can_spend: $('#s-claude-spend').checked }),
    // A number (NaN, sent as null, when the box is empty), so the app says what it takes
    '#s-claude-per-day': () => ({ claude_describe_per_day: $('#s-claude-per-day').valueAsNumber }),
  };
  for (const [sel, body] of Object.entries(AUTO_SAVE)) {
    const el = $(sel);
    el.addEventListener('change', () => autoSave(el, body()));
    // Enter saves a box showing "Not saved" even when its text wasn't changed since (no "change" then)
    if (el.type === 'text') el.addEventListener('keydown', e => { if (e.key === 'Enter' && el.hasAttribute('aria-invalid')) autoSave(el, body()); });
  }

  async function autoSave(el, body) {
    const [field, value] = Object.entries(body)[0];
    const typed = el.type === 'text';
    if (SETTINGS && SETTINGS[field] === value && !el.hasAttribute('aria-invalid')) return; // back to what's saved
    if (el.saving === value) return; // on its way already (Enter, then leaving the box)
    el.saving = value;
    try {
      const s = await saveSettings(body, el.closest('.card'));
      fieldError(el);
      // The box shows what was kept (an empty model name means the usual one), unless typing went on meanwhile.
      if (typed && el.value.trim() === value) el.value = s[field] ?? '';
      if (el.type === 'number' && el.valueAsNumber === value) el.value = s[field] ?? '';
      if (el.id === 's-ollama-url') loadOllamaModels();
      if (el.id === 's-claude-per-day') loadClaudeSetup(); // "N left today" follows the new number
    } catch (err) {
      fieldError(el, err.message, stoppedSave(err, field, value));
      // A menu, tick box or number goes back to what's saved (say Chrome on Windows); a text box keeps what was typed.
      if (!typed && SETTINGS) {
        // A tick box the app doesn't know yet (an older version) shows as it was made: Gemini's ticked, Claude's not
        if (el.type === 'checkbox') el.checked = field in SETTINGS ? SETTINGS[field] !== false : el.defaultChecked;
        else el.value = SETTINGS[field] ?? '';
      }
      if (el.id === 's-browser') browserNotes();
    } finally { el.saving = undefined; }
  }

  /* The AI choices: the settings of the one picked show right under it, and the choice saves at once. If it can't
     be saved, the saved choice comes back. */
  function saveChoice(name, field, redraw) {
    for (const radio of $$(`input[name="${name}"]`)) {
      radio.addEventListener('change', async () => {
        if (!radio.checked) return;
        redraw();
        try {
          await saveSettings({ [field]: radio.value }, radio.closest('.card'));
          fieldError(radio);
        } catch (err) {
          fieldError(radio, err.message, stoppedSave(err, field, radio.value));
          if (SETTINGS) for (const r of $$(`input[name="${name}"]`)) r.checked = r.value === SETTINGS[field];
          redraw();
        }
      });
    }
  }
  // Picks a choice as a click would: its settings show and it's saved.
  function pickChoice(name, value) {
    const radio = $$(`input[name="${name}"]`).find(r => r.value === value);
    if (!radio || radio.checked) return;
    radio.checked = true;
    radio.dispatchEvent(new Event('change'));
  }
  // "Set up Groq": pick it, save that, and put the cursor in its key box.
  function setUpGroq() {
    return goToSetting({ card: '#s-transcribe', focus: '#s-groq-key', prepare: () => pickChoice('engine', 'groq') });
  }
  // "Set up Gemini": the cursor goes in Gemini's key box, and Describe video keeps its AI until that key works (see
  // useWorkingAI), so a look doesn't change anything. "Use Gemini" (its key is already saved) picks it at once.
  function setUpGemini() {
    if (aiReady('gemini')) return goToSetting({ card: '#s-describe', focus: 'input[name="vprovider"]:checked', prepare: () => pickChoice('vprovider', 'gemini') });
    return openKeySettings('gemini');
  }

  // ---- keys
  /* Saved keys their company turned down the last time they were checked, each noted with the end of the key it
     was (for Claude without a key, the sign-in: no end). A YouTube key that Google knows but whose own restrictions
     keep the app out is noted as { end, why: 'blocked' }: pasting it again can't help. Such a key is saved but not
     ready, until it is checked again or another key is saved. Kept in this browser, so a reload still knows, and
     shared by its tabs: a note changes only its own key in what is kept now (another tab may have changed the
     rest), and what another tab notes shows here at once. Checks that say nothing about the key (no internet, the
     company in trouble) change nothing. */
  const REFUSED_STORE = 'social-toolkit-refused-keys';
  let refusedHere = null; // this page's own copy, once the browser wouldn't keep the notes
  function readRefused() {
    if (refusedHere) return refusedHere;
    try { const v = JSON.parse(localStorage.getItem(REFUSED_STORE) || '{}'); return v && typeof v === 'object' ? v : {}; }
    catch { return {}; }
  }
  let refusedKeys = readRefused();
  window.addEventListener('storage', e => {
    if (e.key !== REFUSED_STORE && e.key !== null) return; // null: the browser's storage for the page was cleared
    refusedKeys = readRefused();
    drawPill();
    statusViews();
  });
  const keyEnd = key => String((SETTINGS && SETTINGS[key + '_hint']) || '');
  // The note about a saved key, if it is about the key saved now: { end, why }, why being 'refused' or 'blocked'.
  // (Nothing is known before the settings are read.)
  function refusedNote(key) {
    if (!SETTINGS) return null;
    const v = refusedKeys[key];
    const note = typeof v === 'string' ? { end: v, why: 'refused' }
      : v && typeof v === 'object' && typeof v.end === 'string' ? { end: v.end, why: v.why === 'blocked' ? 'blocked' : 'refused' } : null;
    return note && note.end === keyEnd(key) ? note : null;
  }
  function keyRefused(key) {
    return !!refusedNote(key);
  }
  function keyBlocked(key) {
    const note = refusedNote(key);
    return !!note && note.why === 'blocked';
  }
  function noteRefused(key, refused, why = 'refused') {
    refusedKeys = { ...readRefused() };
    if (refused) refusedKeys[key] = why === 'blocked' ? { end: keyEnd(key), why } : keyEnd(key);
    else delete refusedKeys[key];
    try {
      localStorage.setItem(REFUSED_STORE, JSON.stringify(refusedKeys));
      refusedHere = null;
    } catch { refusedHere = refusedKeys; /* not kept: this page knows */ }
    drawPill();
    statusViews();
  }

  // The chip next to each key's name, and its Remove button: "Saved · ends in 1234", "No key saved yet", or (Claude
  // only) a sign-in with Anthropic's own tool; "not accepted" when its company turned it down. Keys are never shown,
  // only their last 4 characters.
  function drawKeys() {
    if (!SETTINGS) return;
    for (const key of Object.keys(KEY_FIELDS)) {
      const saved = !!SETTINGS[key + '_set'];
      const tail = String(SETTINGS[key + '_hint'] || '').replace(/^…/, '');
      const signedIn = !saved && key === 'anthropic_api_key' && !!(STATUS && STATUS.claude_ready);
      const refused = (saved || signedIn) && keyRefused(key);
      const savedText = tail && tail !== 'saved' ? 'Saved · ends in ' + tail : 'Saved';
      const why = keyBlocked(key) ? ' · blocked for this app' : ' · not accepted';
      for (const field of keyFields(key)) {
        const chip = $('.key-state', field);
        chip.classList.toggle('good', (saved || signedIn) && !refused);
        chip.classList.toggle('bad', refused);
        replaceKids(chip, refused ? [icon('alert'), saved ? savedText + why : 'Sign-in not accepted']
          : saved ? [icon('check'), savedText]
            : signedIn ? [icon('check'), "Signed in with Anthropic's tool, no key needed"] : ['No key saved yet']);
        $('[data-clear]', field).hidden = !saved;
      }
    }
  }

  // The line under a key's box: what the check (or the save) found, under each of the key's boxes.
  function keyResult(key, kind, build) {
    for (const field of keyFields(key)) {
      const line = $('.key-result', field);
      line.className = 'key-result' + (kind ? ' ' + kind : '');
      line.replaceChildren(...build());
    }
  }
  // While a check runs, its buttons say so and ignore more clicks (a disabled button would drop the keyboard focus).
  function checkButtons(key, busy) {
    for (const field of keyFields(key)) {
      const b = $('[data-check]', field);
      b.textContent = busy ? 'Checking…' : 'Check key';
      if (busy) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled');
    }
  }

  const keyChecks = {}; // the latest check of each key: an older answer must not replace a newer one
  const offlineKeys = new Set(); // keys whose last save, removal or check found the app stopped (see backOnline)
  /* Asks the company whether the key works: the one typed in the box if there is one, otherwise the saved one. What
     it says about the saved key is remembered (see refusedKeys). useFor: the AI whose box in Describe video this
     key was added in; once it works, Describe video switches to it if the AI saved there can't run. */
  async function checkKey(key, typed = '', waiting = 'Checking…', useFor = null) {
    const ask = keyChecks[key] = (keyChecks[key] || 0) + 1;
    checkButtons(key, true);
    keyResult(key, 'wait', () => [waiting]);
    let kind, build, r = null, switched = '';
    try {
      r = await api.post('/api/check-key', typed ? { which: KEY_CHECK[key], key: typed } : { which: KEY_CHECK[key] });
      if (ask !== keyChecks[key]) return null; // a newer check (or a removal) came after this one
      // accepted: the key itself works, though something else needs fixing ("The key works, but ...")
      if (!typed && (r.ok || r.accepted === true || r.refused === true)) {
        noteRefused(key, r.refused === true, r.blocked === true ? 'blocked' : 'refused');
      }
      if (!typed && r.ok && useFor) switched = await useWorkingAI(useFor);
      const link = r.link && typeof r.link.url === 'string' && /^https:\/\//.test(r.link.url) ? r.link : null;
      kind = r.ok ? 'ok' : 'bad';
      build = () => [icon(r.ok ? 'check' : 'alert'), h('span', null, String(r.message || ''), switched && ' ' + switched,
        link && [' ', h('a', { href: link.url, target: '_blank', rel: 'noopener noreferrer' }, String(link.text || 'Open'), icon('external'))])];
    } catch (err) {
      const text = /^not found$/i.test(err.message) ? "Couldn't check the key. " + OLD_SERVER : err.message;
      kind = 'bad';
      build = () => [icon('alert'), h('span', null, ...fileSafe(text))];
      if (err.offline) { offlineKeys.add(key); setOnline(false); } // cleared once the app is back (see backOnline)
    }
    if (ask !== keyChecks[key]) return null; // a newer check (or a removal) came after this one
    keyResult(key, kind, build);
    checkButtons(key, false);
    return r;
  }

  /* After a key added under another AI in Describe video works: when the AI saved for Describe video can't run (it
     has no key, or one that was turned down), Describe video switches to this one, and the result line says so.
     No AI and Ollama are left alone: they were picked on purpose and need no key. */
  async function useWorkingAI(provider) {
    refusedKeys = readRefused(); // what another tab found out about the keys counts too
    const saved = SETTINGS && SETTINGS.describe_provider;
    if (!saved || saved === provider || !(saved in AI_KEYS) || aiReady(saved) || !aiReady(provider)) return '';
    try {
      await saveSettings({ describe_provider: provider }, $('#s-describe'));
    } catch { return ''; }
    keyRowFor = null;
    for (const radio of $$('input[name="vprovider"]')) radio.checked = radio.value === SETTINGS.describe_provider;
    describeRows();
    return `Describe video will use ${AI_NAMES[provider]} now.`;
  }

  // The AI a key box in Describe video is for (see useWorkingAI); null for the other cards' boxes.
  const KEY_AI = { anthropic_api_key: 'claude', gemini_api_key: 'gemini', openai_api_key: 'openai' };
  const aiOfBox = (key, el) => (el.closest('#s-describe') && KEY_AI[key]) || null;

  /* A key box saves when a key is pasted, on Enter or when you leave the box, then the key is checked. The box is
     emptied once the key is saved; the chip then shows its last 4 characters. */
  const keySaving = {}; // the text each key is being saved with: leaving the box and clicking Check key save it once
  async function saveKey(key, input) {
    const value = input.value.trim();
    if (!value || keySaving[key] === value) return;
    keySaving[key] = value;
    offlineKeys.delete(key);
    try {
      await saveSettings({ [key]: value }, input.closest('.card'));
      noteRefused(key, false); // another key: what was found about the one before no longer counts
      for (const sel of KEY_FIELDS[key]) {
        const box = $(sel);
        if (box.value.trim() === value) { box.value = ''; box.removeAttribute('aria-invalid'); }
      }
      checkKey(key, '', 'Saved. Checking the key…', aiOfBox(key, input));
    } catch (err) {
      keyChecks[key] = (keyChecks[key] || 0) + 1;
      checkButtons(key, false);
      input.setAttribute('aria-invalid', 'true');
      keyResult(key, 'bad', () => [icon('alert'), h('span', null, ...fileSafe('Not saved: ' + err.message))]);
      // Saved by itself once the app is back, unless the box or the saved key changed meanwhile (see backOnline)
      input.stopped = err.offline ? { base: SETTINGS ? keyEnd(key) : undefined, value } : null;
      if (err.offline) offlineKeys.add(key);
    } finally { delete keySaving[key]; }
  }
  for (const [key, sels] of Object.entries(KEY_FIELDS)) {
    for (const sel of sels) {
      const input = $(sel);
      input.addEventListener('paste', () => setTimeout(() => saveKey(key, input))); // once the pasted text is in
      input.addEventListener('change', () => saveKey(key, input));
      input.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); saveKey(key, input); } });
    }
  }
  $$('[data-check]').forEach(b => b.addEventListener('click', () => {
    const key = b.dataset.check;
    if (b.getAttribute('aria-disabled') === 'true') return; // already checking
    const typed = $('input[type="password"]', b.closest('.key-field')).value.trim();
    if (typed && keySaving[key] === typed) return; // leaving the box is saving it, and the check follows the save
    offlineKeys.delete(key);
    checkKey(key, typed, 'Checking…', aiOfBox(key, b));
  }));
  $$('[data-clear]').forEach(b => b.addEventListener('click', async () => {
    const key = b.dataset.clear;
    const input = $('input[type="password"]', b.closest('.key-field'));
    try {
      await saveSettings({ [key]: '' }, b.closest('.card'));
      keyChecks[key] = (keyChecks[key] || 0) + 1; // an answer about the removed key no longer applies
      offlineKeys.delete(key);
      noteRefused(key, false);
      checkButtons(key, false);
      keyResult(key, '', () => ['Key removed.']);
      input.focus(); // the Remove button is gone now
    } catch (err) {
      keyResult(key, 'bad', () => [icon('alert'), h('span', null, ...fileSafe('Not removed: ' + err.message))]);
      if (err.offline) offlineKeys.add(key);
    }
  }));

  // ---- download folder
  /* The download folder saves only with "Use this folder" (or Enter). The button shows while the box differs from
     the saved folder, so a half-typed path is never saved (saving makes the folder). Esc puts the saved one back. */
  const folderBox = $('#s-download-dir'), folderUse = $('#s-folder-use');
  function folderButton() {
    const typed = folderBox.value.trim();
    folderUse.hidden = !SETTINGS || !typed || typed === SETTINGS.download_dir;
  }
  folderBox.addEventListener('input', folderButton);
  folderBox.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); useFolder(); }
    else if (e.key === 'Escape' && SETTINGS && !folderUse.hidden) {
      folderBox.value = SETTINGS.download_dir || '';
      fieldError(folderBox);
      folderButton();
    }
  });
  folderUse.addEventListener('click', useFolder);
  async function useFolder() {
    const value = folderBox.value.trim();
    if (!value || (SETTINGS && value === SETTINGS.download_dir)) return;
    try {
      const s = await saveSettings({ download_dir: value }, $('#s-folder'));
      fieldError(folderBox);
      if (folderBox.value.trim() === value) folderBox.value = s.download_dir || ''; // as saved: quotes dropped, ~ filled in
    } catch (err) { fieldError(folderBox, err.message, stoppedSave(err, 'download_dir', value)); }
    folderButton();
    if (folderUse.hidden && [folderUse, document.body].includes(document.activeElement)) folderBox.focus(); // the button is gone
  }
  $('#s-open-folder').addEventListener('click', () => openFolder());

  // ---- browser login
  /* "Instagram", "Instagram and Facebook", "Instagram, Facebook and Reddit". Past `most` names, the first ones and how
     many others (most 3 of 12): "Instagram, Facebook, Reddit and 9 more". */
  const andList = (names, most = Infinity) => (names.length > most
    ? names.slice(0, most).join(', ') + ` and ${nf.format(names.length - most)} more`
    : names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1]);
  const siteNames = list => (Array.isArray(list) ? list.filter(x => typeof x === 'string' && x) : []);
  /* The sites the saved cookies.txt file has logins for, as the server names them (the known ones first, at most
     12): "Instagram, Facebook and 3 more". '' when an older app version doesn't say. */
  function savedSites(s) {
    const names = siteNames(s && s.cookies_sites);
    const more = (isNum(s && s.cookies_site_count) ? s.cookies_site_count : names.length) - names.length;
    return !names.length ? '' : names.join(', ') + (more > 0 ? ` and ${nf.format(more)} more` : '');
  }
  // The same list in a sentence: "Instagram and Facebook", "Instagram, Facebook and 3 more"
  function savedList(s) {
    const names = siteNames(s && s.cookies_sites);
    const more = (isNum(s && s.cookies_site_count) ? s.cookies_site_count : names.length) - names.length;
    return more > 0 ? names.join(', ') + ` and ${nf.format(more)} more` : andList(names);
  }
  // The app's own sites saved from a file exported while logged out (or from another browser profile)
  const loggedOut = s => (s && s.cookies_file ? siteNames(s.cookies_logged_out) : []);
  /* "Reddit: not logged in. Log in to Reddit in your browser, then export its file again and upload it." */
  function notLoggedIn(names) {
    const one = names.length === 1;
    return `${andList(names)}: not logged in. Log in to ${one ? names[0] : 'them'} in your browser, then export `
      + (one ? 'its file again and upload it.' : 'their files again and upload them.');
  }
  // A file an older version saved (it kept any file with a line like a cookie's): none of its lines can be used
  const UNREADABLE = 'Your saved cookies.txt file has no logins the app can read.';
  function fillCookies(s) {
    if (!s) return;
    const sites = s.cookies_file ? savedSites(s) : '', out = loggedOut(s);
    $('#s-cookie-state').textContent = !s.cookies_file ? 'No cookies.txt file saved.'
      : s.cookies_unreadable ? UNREADABLE + ' Upload a new one, or remove it.'
        : sites ? `Saved logins: ${sites} (used instead of a browser).` + (out.length ? ` Not logged in: ${andList(out)}.` : '')
          : 'A cookies.txt file is saved (it is used instead of the browser setting).';
    const remove = $('#s-cookie-remove');
    if (!s.cookies_file) closeCookieConfirm(false);
    remove.hidden = !s.cookies_file || !$('#s-cookie-confirm').hidden; // while its question shows, it waits
    remove.textContent = s.cookies_site_count > 1 ? 'Remove all' : 'Remove file'; // either way the whole file goes
    browserNotes(); // the notes under the menu depend on whether logins are saved
  }
  /* What an upload did, in a few words: "Added Instagram.", "Replaced Instagram's login." or both. A file of every
     site in the browser (the add-on can export that too) has hundreds: the message names the first few (the app's own
     sites come first) and counts the others. */
  const NOTE_NAMES = 6;
  function cookieNote(added, replaced) {
    const notes = [];
    if (added.length) notes.push(`Added ${andList(added, NOTE_NAMES)}.`);
    if (replaced.length === 1) notes.push(`Replaced ${replaced[0]}'s login.`);
    else if (replaced.length) notes.push(`Replaced the logins for ${andList(replaced, NOTE_NAMES)}.`);
    return notes.join(' ');
  }

  // Windows locks away Chrome's, Edge's and Brave's logins (since 2024), so there they are shown but can't be
  // picked (their name points to the steps that work instead), and Firefox moves up. Safari only exists on a Mac.
  // An older app version doesn't say its system.
  const lockedOnWindows = browser => !!(STATUS && STATUS.platform === 'win32') && ['chrome', 'edge', 'brave'].includes(browser);
  function browserOptions() {
    const select = $('#s-browser');
    const platform = STATUS && typeof STATUS.platform === 'string' ? STATUS.platform : null;
    for (const o of select.options) {
      if (o.dataset.label == null) o.dataset.label = o.text;
      const locked = lockedOnWindows(o.value);
      o.disabled = locked;
      o.text = o.dataset.label + (locked ? ' (use the steps below)' : '');
    }
    const safari = $('option[value="safari"]', select);
    if (safari) {
      if (platform === 'darwin') safari.text = 'Safari (needs Mac permission)';
      safari.hidden = safari.disabled = !!platform && platform !== 'darwin' && select.value !== 'safari';
    }
    const firefox = $('option[value="firefox"]', select);
    if (platform === 'win32' && firefox && select.options[1] !== firefox) select.insertBefore(firefox, select.options[1]);
    browserNotes();
  }
  const browserName = value => {
    const o = [...$('#s-browser').options].find(x => x.value === value);
    return o ? o.dataset.label || o.text : value;
  };
  // The notes under the menu follow the browser picked there.
  function browserNotes() {
    const value = $('#s-browser').value, platform = STATUS && STATUS.platform;
    // The Chrome steps are only for Windows (an older app version doesn't say its system, so there they stay).
    // Elsewhere the menu reads Chrome's login, and a short note tells of cookies.txt files instead.
    const steps = $('#s-windows-note');
    steps.hidden = !!platform && platform !== 'win32';
    $('#s-cookies-txt-note').hidden = !steps.hidden;
    // A browser saved before it was locked away (an older version allowed it): it can't work, so say what does.
    // Once logins are saved from files (the steps), they are used instead and nothing is left to do.
    const files = !!(SETTINGS && SETTINGS.cookies_file);
    const locked = lockedOnWindows(value) && !files;
    $('#s-locked-note').textContent = locked ? `${browserName(value)}'s login can't be read on Windows. Save it to a file `
      + 'with the steps below, or pick Firefox above.' : '';
    $('#s-locked-note').hidden = !locked;
    // Saved logins from files are used for every site, so a browser picked meanwhile isn't read at all (nor when the
    // saved file has nothing the app can use: it's still the file that is read)
    const unused = files && !!value && !lockedOnWindows(value);
    const name = browserName(value), remove = $('#s-cookie-remove').textContent || 'Remove file';
    $('#s-browser-unused').textContent = !unused ? ''
      : SETTINGS.cookies_unreadable ? `${name} isn't used while your cookies.txt file (below) is saved. To use ${name}, `
        + `press ${remove} below.`
      : `Your saved logins (below) are used for every site, so ${name} isn't used. To use ${name} instead, press `
        + `${remove} below.`;
    $('#s-browser-unused').hidden = !unused;
    $('#s-safari-note').hidden = !(platform === 'darwin' && value === 'safari');
  }
  $('#s-browser').addEventListener('change', () => { browserNotes(); showLogin(null); });

  // What "Check login" found: one sentence, then (in red) what's wrong and what to do. null hides it.
  function showLogin(report, error = '') {
    const summary = report && typeof report.summary === 'string' ? report.summary : '';
    const problem = error || (report && typeof report.problem === 'string' ? report.problem : '');
    // The Start file's name is kept on one line (see fileSafe)
    $('#s-cookie-summary').replaceChildren(...fileSafe(summary));
    $('#s-cookie-summary').hidden = !summary;
    $('#s-cookie-problem').replaceChildren(...fileSafe(problem));
    $('#s-cookie-problem').hidden = !problem;
    $('#s-cookie-result').hidden = !summary && !problem;
  }
  const OLD_SERVER = "Close the app and start it again with the Start file, then try again.";
  // While a check runs the button stays focusable (a disabled button drops the keyboard focus); it just
  // ignores more clicks.
  let checkingLogin = false;
  $('#s-cookie-check').addEventListener('click', async e => {
    const button = e.currentTarget;
    if (checkingLogin) return;
    checkingLogin = true;
    button.setAttribute('aria-disabled', 'true');
    showLogin({ summary: 'Checking…' + (STATUS && STATUS.platform === 'darwin' ? ' If your Mac asks for your password, type it and click Always Allow.' : '') });
    try {
      await saveQueue; // the browser picked in the menu saves itself; the check reads the saved one
      showLogin(await api.post('/api/cookies/check'));
    } catch (err) {
      showLogin(null, /^not found$/i.test(err.message) ? "Couldn't check the login. " + OLD_SERVER : err.message);
      if (err.offline) setOnline(false); // the header says so too
    } finally { checkingLogin = false; button.removeAttribute('aria-disabled'); }
  });
  $('#s-cookie-upload').addEventListener('click', () => $('#s-cookie-file').click());
  /* What the last upload or Remove did, under the buttons until Settings opens again: what worked with a tick, then
     what didn't (or needs doing) in red with an alert sign. Nothing: it goes. */
  function cookieResult(done = '', trouble = []) {
    const part = (kind, lines) => {
      const el = h('div');
      cardResult(el, kind, lines);
      return el;
    };
    replaceKids($('#s-cookie-note'), [done && part('ok', [done]), trouble.length && part('bad', trouble)].filter(Boolean));
  }
  /* Each file adds its sites to the saved logins (a site saved before is replaced, unless only the saved one is
     logged in), so several files picked at once go one after the other. Then the card says what changed, and what
     didn't work. */
  $('#s-cookie-file').addEventListener('change', async e => {
    const files = [...e.target.files];
    e.target.value = '';
    if (!files.length) return;
    closeCookieConfirm(false);
    cookieResult(); // what the last one did goes (and the new answer is read out, even when it's the same)
    const added = [], replaced = [], kept = [], failed = [], skipped = [];
    let saved = null, login = null;
    for (const [i, file] of files.entries()) {
      const form = new FormData();
      form.append('file', file);
      try {
        // (no_login: the sites without a login are read from the saved logins after the last file, see `out` below:
        // a later file of these may be the login)
        const { login: report, added: newSites, replaced: oldSites, kept: keptSites, no_login: _, skipped: left,
          ...rest } = await api.upload('/api/cookies', form);
        saved = rest;
        login = report || null; // what the saved file is logged in to now (older versions don't say)
        for (const name of siteNames(newSites)) if (!added.includes(name)) added.push(name);
        // A site added by an earlier file of these and sent again is still just added
        for (const name of siteNames(oldSites)) if (!added.includes(name) && !replaced.includes(name)) replaced.push(name);
        for (const name of siteNames(keptSites)) if (!kept.includes(name)) kept.push(name);
        if (isNum(left) && left > 0) skipped.push(`Some lines of ${file.name} couldn't be read, so they were left out.`);
      } catch (err) {
        failed.push(files.length > 1 ? `${file.name} wasn't saved. ${err.message}` : err.message);
        if (err.offline) { // the app has stopped, so the other files can't go either
          setOnline(false);
          const rest = files.slice(i + 1).map(f => f.name);
          if (rest.length) failed.push(`${andList(rest)} ${rest.length > 1 ? "weren't" : "wasn't"} tried either.`);
          break;
        }
      }
    }
    if (saved) {
      SETTINGS = saved;
      settingsChanged();
      showLogin(login);
    }
    // Kept: a file without a login for a site whose saved login it would have replaced (a later file of these may
    // have replaced it after all). Not logged in: what these files saved for the app's sites, as the app has it now.
    const keptNow = kept.filter(name => !added.includes(name) && !replaced.includes(name));
    const out = loggedOut(saved).filter(name => added.includes(name) || replaced.includes(name));
    const one = keptNow.length === 1;
    const trouble = [
      keptNow.length && `${andList(keptNow)}: kept your saved ${one ? 'login' : 'logins'}. The `
        + `${files.length > 1 ? "files you picked aren't" : "file you picked isn't"} logged in to ${one ? keptNow[0] : 'them'}.`,
      out.length && notLoggedIn(out),
      ...skipped, ...failed].filter(Boolean);
    cookieResult(saved ? cookieNote(added, replaced) || (keptNow.length ? '' : 'cookies.txt saved.') : '', trouble);
  });
  // Remove all asks first, in the card: each site's file took a few steps to make.
  function closeCookieConfirm(refocus) {
    const box = $('#s-cookie-confirm');
    if (box.hidden) return;
    const had = box.contains(document.activeElement);
    box.hidden = true;
    $('#s-cookie-remove').hidden = !(SETTINGS && SETTINGS.cookies_file);
    if (refocus && had) $('#s-cookie-remove').focus();
  }
  $('#s-cookie-remove').addEventListener('click', () => {
    const s = SETTINGS || {}, list = s.cookies_file ? savedList(s) : '', several = s.cookies_site_count > 1;
    $('#s-cookie-confirm-text').textContent = !list ? 'Remove the saved cookies.txt file?'
      : `Remove your saved ${several ? 'logins' : 'login'} for ${list}? To use ${several ? 'them' : 'it'} again, you'd `
        + `export and upload ${several ? 'their files' : 'its file'} again.`;
    cookieResult();
    $('#s-cookie-confirm').hidden = false;
    $('#s-cookie-remove').hidden = true;
    $('#s-cookie-confirm-no').focus(); // the safe choice first
  });
  $('#s-cookie-confirm-no').addEventListener('click', () => closeCookieConfirm(true));
  $('#s-cookie-confirm').addEventListener('keydown', e => { if (e.key === 'Escape') closeCookieConfirm(true); });
  $('#s-cookie-confirm-yes').addEventListener('click', e => busyButton(e.currentTarget, async () => {
    const several = !!(SETTINGS && SETTINGS.cookies_site_count > 1);
    try {
      SETTINGS = await api.del('/api/cookies');
      settingsChanged(); // the question goes with the file
      showLogin(null);
      cookieResult(several ? 'All saved logins removed.' : 'cookies.txt removed.');
      $('#s-cookie-upload').focus(); // the Remove button is gone now
    } catch (err) {
      cookieResult('', [err.message]);
      if (err.offline) setOnline(false);
    }
  }));

  // ---- results in a card
  /* What a button in a card did, right under it: a tick, an alert sign or nothing (while it works), then the lines
     (a line: text, or text with elements such as a file path). kind '' empties it. */
  function cardResult(el, kind, lines = []) {
    el.className = 'card-result' + (kind ? ' ' + kind : '');
    const mark = { ok: icon('check'), bad: icon('alert'), note: icon('info') }[kind] || null;
    const line = parts => h('span', null, ...[parts].flat().filter(p => p != null && p !== false && p !== '')
      .flatMap(p => (typeof p === 'string' ? fileSafe(p) : [p])));
    replaceKids(el, kind ? [mark, h('div', { class: 'lines' }, lines.filter(Boolean).map(line))] : []);
  }
  const pathCode = path => h('code', { text: path });
  // A button whose request is on its way stays focusable (a disabled button drops the keyboard focus) and ignores
  // more clicks meanwhile.
  async function busyButton(button, run) {
    if (button.disabled || button.getAttribute('aria-disabled') === 'true') return;
    button.setAttribute('aria-disabled', 'true');
    try { await run(); } finally { button.removeAttribute('aria-disabled'); }
  }

  // ---- Use Social Toolkit in Claude
  /* The card asks the app each time Settings opens: whether the Claude part is installed (it's one of the parts the
     Start file installs), where the Claude app keeps its settings file, the line for Claude Code, the examples and
     how many videos Claude may still describe today. Its buttons answer in the card. */
  let CLAUDE_SETUP = null;
  let claudeAsked = 0, claudeSeenMcp;
  async function loadClaudeSetup() {
    const ask = ++claudeAsked;
    claudeSeenMcp = STATUS ? STATUS.mcp : undefined;
    try {
      const info = await api.get('/api/claude/setup');
      if (ask === claudeAsked) CLAUDE_SETUP = info;
    } catch (err) {
      if (err.offline) setOnline(false);
    }
    if (ask === claudeAsked) {
      drawClaude();
      renderSetup(); // its "Claude app" line
    }
  }
  // The card's own answer, or until it comes, the status (an older app version says neither: then it's left on).
  const claudePartReady = () => (CLAUDE_SETUP ? CLAUDE_SETUP.ready !== false : !(STATUS && STATUS.mcp === false));
  /* "Add to Claude app" opened Claude's install window for Social Toolkit in this folder. The app can't see Claude's
     extensions, so the page remembers it (for these paths: a moved folder has to be added again). */
  const CLAUDE_ADDED = 'social-toolkit-claude-added';
  function claudeAdded() {
    try {
      const added = JSON.parse(localStorage.getItem(CLAUDE_ADDED) || 'null');
      return !!(added && CLAUDE_SETUP && added.python === CLAUDE_SETUP.python && added.script === CLAUDE_SETUP.script);
    } catch { return false; }
  }
  const CLAUDE_BUTTONS = ['#s-claude-add', '#s-claude-test', '#s-claude-config-add', '#s-claude-config-remove', '#s-claude-command-copy'];

  function drawClaude() {
    const info = CLAUDE_SETUP || {};
    const ready = claudePartReady();
    const install = $('#s-claude-install');
    install.hidden = ready;
    // After 3 failed starts in a row, the Start file waits a day before it tries this part again (run.py)
    replaceKids(install, ready ? [] : fileSafe("The Claude app connection isn't installed yet. Close Social Toolkit (the black "
      + `window) and open it again with ${startFile()} to finish installing this part. If the black window then says `
      + 'the app will try again tomorrow, this part failed to install on the last few starts: start the app again '
      + 'tomorrow, with the internet connected.'));
    for (const sel of CLAUDE_BUTTONS) $(sel).disabled = !ready;
    // Only once the app has looked: "isn't on this computer" mustn't flash up while it's being asked
    const desktop = info.desktop && typeof info.desktop === 'object' ? info.desktop : null;
    $('#s-claude-get').hidden = !desktop || desktop.found !== false;
    replaceKids($('#s-claude-file'), desktop && desktop.found && typeof desktop.config_file === 'string' && desktop.config_file
      ? [`The ${desktop.where || 'Claude app'} reads this file: `, pathCode(desktop.config_file),
        desktop.in_config && h('span', { class: 'in-file' }, icon('check'), 'Social Toolkit is in it.')]
      : []);
    const command = info.code && typeof info.code.command === 'string' ? info.code.command : '';
    if ($('#s-claude-command').value !== command) $('#s-claude-command').value = command;
    const examples = Array.isArray(info.examples) ? info.examples.filter(x => typeof x === 'string' && x) : [];
    $('#s-claude-try').hidden = !examples.length;
    // Each Copy button is described by its example, so a screen reader says which one it copies
    replaceKids($('#s-claude-examples'), examples.map((text, i) => h('li', null,
      h('span', { class: 'example-text', id: 's-claude-example-' + i, text }),
      btn('Copy', () => copyText(text), 'btn small', 'copy', { 'aria-describedby': 's-claude-example-' + i }))));
    const left = info.describes_left_today;
    $('#s-claude-left').textContent = Number.isInteger(left) && left >= 0 ? `${nf.format(left)} left today` : '';
  }

  // "Add to Claude app", "Test" and the settings file's Add and Remove: what each did shows under its buttons.
  async function claudeAction(button, where, waiting, request, lines) {
    await busyButton(button, async () => {
      cardResult(where, 'wait', [waiting]);
      try {
        const r = await request();
        const kind = !r.ok ? 'bad' : r.opened === false ? 'note' : 'ok'; // saved, but Claude didn't open it
        cardResult(where, kind, lines(r));
      } catch (err) {
        cardResult(where, 'bad', [err.message]);
        if (err.offline) setOnline(false);
      }
    });
    loadClaudeSetup(); // Claude may have been installed meanwhile, and the file now lists Social Toolkit (or not)
  }
  const said = r => [typeof r.message === 'string' && r.message ? r.message : 'Something went wrong.'];
  $('#s-claude-add').addEventListener('click', e => claudeAction(e.currentTarget, $('#s-claude-result'),
    'Making the file for Claude and opening it…', async () => {
      const r = await api.post('/api/claude/bundle');
      if (r && r.ok && r.opened === true && CLAUDE_SETUP) {
        try { localStorage.setItem(CLAUDE_ADDED, JSON.stringify({ python: CLAUDE_SETUP.python, script: CLAUDE_SETUP.script })); } catch { /* private window */ }
      }
      return r;
    }, said));
  $('#s-claude-test').addEventListener('click', e => claudeAction(e.currentTarget, $('#s-claude-result'),
    'Starting it the way Claude does… (up to 30 seconds)', () => api.post('/api/claude/test'), said));
  for (const [sel, action] of [['#s-claude-config-add', 'add'], ['#s-claude-config-remove', 'remove']]) {
    $(sel).addEventListener('click', e => claudeAction(e.currentTarget, $('#s-claude-config-result'),
      action === 'add' ? 'Adding Social Toolkit to the file…' : 'Taking Social Toolkit out of the file…',
      () => api.post('/api/claude/config', { action }),
      r => [...said(r), typeof r.file === 'string' && r.file && ['File: ', pathCode(r.file)],
        typeof r.backup === 'string' && r.backup && ['Backup of the file from before: ', pathCode(r.backup)]]));
  }
  $('#s-claude-command-copy').prepend(icon('copy')); // like the examples' Copy buttons
  $('#s-claude-command-copy').addEventListener('click', () => {
    const line = $('#s-claude-command').value;
    if (line) copyText(line);
  });
  $('#s-claude-command').addEventListener('focus', e => e.target.select()); // to copy it by hand

  // ---- NexLev
  /* Connecting signs in on NexLev's own page, in a new tab. The tab is opened inside the click (a browser blocks one
     opened later) and sent to NexLev's page once the app has its address. Meanwhile the card asks how it went every
     2 seconds: until NexLev is connected or the sign-in failed, for at most 10 minutes, and only while Settings is
     open (it asks again when Settings opens). The page never sees the sign-in itself, only the account's name. */
  const NEXLEV_POLL_MS = 2000, NEXLEV_POLL_LIMIT_MS = 10 * 60 * 1000;
  let NEXLEV = null; // the last /api/nexlev/status: { connected, account, signing_in, needs_sign_in, error, captions }
  let nexlevNote = null; // what the last button here did: { kind, lines }, until Settings opens again
  let nexlevLink = null; // NexLev's sign-in page, when no tab could be opened for it
  let nexlevLinkUsed = false; // and whether that link was opened
  let nexlevTabClosed = false; // whether a tab was opened for it but closed before NexLev's page could load
  let nexlevUntil = 0; // when to stop asking about the sign-in started here
  let nexlevPoll = null; // while a sign-in runs: { until, timer, busy }
  let nexlevAsked = 0;
  const settingsShown = () => !$('#tab-settings').hidden;
  const nexlevConnected = () => !!((STATUS && STATUS.nexlev) || NEXLEV || {}).connected;

  async function loadNexlev() {
    const ask = ++nexlevAsked;
    let st;
    try { st = await api.get('/api/nexlev/status'); } catch (err) { if (err.offline) setOnline(false); return; }
    if (ask !== nexlevAsked || !st || typeof st !== 'object') return;
    const was = nexlevSetupLine();
    NEXLEV = st;
    if (STATUS) STATUS.nexlev = { connected: !!st.connected, account: st.account ?? null }; // the same file: both agree
    if (st.signing_in) { // connecting, or signing in again while connected
      if (!nexlevPoll && settingsShown()) pollNexlev(nexlevUntil > Date.now() ? nexlevUntil : Date.now() + NEXLEV_POLL_LIMIT_MS);
    } else {
      stopNexlevPoll();
      nexlevLink = null;
    }
    drawNexlev();
    if (was !== nexlevSetupLine()) renderSetup();
  }
  // What "What's set up" says about NexLev comes from these: it is drawn again when one of them changes.
  const nexlevSetupLine = () => [nexlevConnected(), ((STATUS && STATUS.nexlev) || {}).account, (NEXLEV || {}).error,
    !!(NEXLEV || {}).needs_sign_in].join('|');
  function pollNexlev(until) {
    if (nexlevPoll) nexlevPoll.until = until;
    else nexlevPoll = { until, timer: 0, busy: false };
    nextNexlevCheck();
  }
  function nextNexlevCheck(ms = NEXLEV_POLL_MS) {
    const poll = nexlevPoll;
    if (!poll || poll.busy) return;
    clearTimeout(poll.timer);
    poll.timer = setTimeout(async () => {
      if (nexlevPoll !== poll) return;
      if (Date.now() >= poll.until) {
        stopNexlevPoll();
        nexlevNote = { kind: 'bad', lines: ['Stopped waiting for the NexLev sign-in. Press Connect NexLev to try again.'] };
        drawNexlev();
        return;
      }
      poll.busy = true;
      try { await loadNexlev(); } finally { poll.busy = false; }
      if (nexlevPoll === poll) nextNexlevCheck();
    }, ms);
  }
  function stopNexlevPoll() {
    if (nexlevPoll) clearTimeout(nexlevPoll.timer);
    nexlevPoll = null;
  }
  // Back from NexLev's tab: ask at once
  const nexlevBack = () => { if (nexlevPoll && !document.hidden) nextNexlevCheck(0); };
  window.addEventListener('focus', nexlevBack);
  document.addEventListener('visibilitychange', nexlevBack);

  // Where the tab may be sent: a web page on https (NexLev's sign-in page), or the stand-in NexLev on this computer
  // in the tests. Never a script (javascript:) or a page made up on the spot (data:).
  function nexlevAddress(url) {
    try {
      const u = new URL(url);
      return u.protocol === 'https:' || (u.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(u.hostname));
    } catch { return false; }
  }

  function drawNexlev() {
    const brief = (STATUS && STATUS.nexlev) || NEXLEV || {};
    const connected = !!brief.connected;
    const off = $('#s-nexlev-off'), on = $('#s-nexlev-on'), again = $('#s-nexlev-again');
    const had = document.activeElement;
    // NexLev turned the kept sign-in down when it was last asked: the way out is signing in again
    const needs = connected && !!(NEXLEV && NEXLEV.needs_sign_in);
    const signingIn = !!(nexlevPoll || (NEXLEV && NEXLEV.signing_in));
    off.hidden = connected;
    on.hidden = !connected;
    again.hidden = !(connected && (needs || signingIn));
    $('#s-nexlev-account').classList.toggle('needs', needs);
    replaceKids($('#s-nexlev-account'), [icon(needs ? 'alert' : 'check'), h('span', { text: brief.account ? `Connected as ${brief.account}` : 'Connected' })]);
    if (!connected) closeNexlevConfirm(false);
    // The part that connects to NexLev comes with the Claude part (the Start file installs it)
    const missing = !!(STATUS && STATUS.mcp === false);
    $('#s-nexlev-install').hidden = !missing;
    replaceKids($('#s-nexlev-install'), missing ? fileSafe('Connecting NexLev needs a part of Social Toolkit that isn\'t '
      + `installed yet. Close Social Toolkit (the black window) and open it again with ${startFile()} to finish installing it. `
      + 'If the black window then says the app will try again tomorrow, this part failed to install on the last few '
      + 'starts: start the app again tomorrow, with the internet connected.') : []);
    $('#s-nexlev-connect').disabled = missing;
    again.disabled = missing;
    // Under it: what the last button here did, the sign-in on its way, or why the last one failed
    const state = $('#s-nexlev-state');
    if (nexlevNote) cardResult(state, nexlevNote.kind, nexlevNote.lines);
    else if (signingIn && nexlevLink) {
      // No tab could be opened (a blocker, or it was closed at once): NexLev's page opens from this link instead.
      // Once it's used, the card says what to do in that tab, and keeps the link for a tab closed too soon.
      const link = h('a', { href: nexlevLink, target: '_blank', rel: 'noopener noreferrer' }, "Open NexLev's sign-in page", icon('external'));
      link.addEventListener('click', () => setTimeout(() => { // after the browser opened it
        const had = document.activeElement === link;
        nexlevLinkUsed = true;
        drawNexlev();
        if (had && $('#s-nexlev-state a')) $('#s-nexlev-state a').focus(); // the new link keeps the keyboard
      }));
      cardResult(state, 'wait', nexlevLinkUsed ? ['Finish signing in in the NexLev tab…', link]
        : [nexlevTabClosed ? 'The NexLev tab was closed.' : "Your browser didn't open a new tab for NexLev.", [link, ' and sign in there.']]);
    } else if (signingIn) cardResult(state, 'wait', ['Finish signing in in the NexLev tab…']);
    else if (NEXLEV && typeof NEXLEV.error === 'string' && NEXLEV.error) cardResult(state, 'bad', [NEXLEV.error]);
    else cardResult(state, '');
    // The button that had the keyboard is gone: the focus goes to what took its place
    if (had && had !== document.body) {
      if (connected && (off.contains(had) || (had === again && again.hidden))) $('#s-nexlev-account').focus();
      else if (!connected && on.contains(had)) $('#s-nexlev-connect').focus();
    }
  }

  // Connect NexLev, and Connect NexLev again (shown while connected, when NexLev turned the kept sign-in down)
  let nexlevConnecting = false;
  async function connectNexlev(e) {
    const button = e.currentTarget;
    if (nexlevConnecting || button.disabled) return;
    nexlevConnecting = true;
    button.setAttribute('aria-disabled', 'true');
    let tab = null;
    try { tab = window.open('', '_blank'); } catch { tab = null; }
    if (tab) {
      try {
        tab.opener = null; // NexLev's page can't reach back into this one
        tab.document.title = 'NexLev';
        tab.document.documentElement.style.colorScheme = 'light dark';
        tab.document.body.style.font = '15px/1.5 system-ui, sans-serif';
        tab.document.body.style.margin = '32px';
        tab.document.body.textContent = "Opening NexLev's sign-in page…";
      } catch { /* the tab still works without the words */ }
    }
    nexlevNote = { kind: 'wait', lines: ["Opening NexLev's sign-in page…"] };
    nexlevLink = null;
    drawNexlev();
    try {
      const { url } = await api.post('/api/nexlev/connect');
      if (!nexlevAddress(url)) throw new Error("NexLev's sign-in page has an address Social Toolkit doesn't trust. Try again later.");
      if (tab && !tab.closed) tab.location.replace(url);
      else { nexlevLink = url; nexlevLinkUsed = false; nexlevTabClosed = !!tab; } // no tab (or it was closed): a link to open it
      nexlevNote = null;
      nexlevUntil = Date.now() + NEXLEV_POLL_LIMIT_MS;
      NEXLEV = { ...(NEXLEV || {}), signing_in: true, error: null };
      if (settingsShown()) pollNexlev(nexlevUntil);
    } catch (err) {
      if (tab && !tab.closed) tab.close();
      nexlevNote = { kind: 'bad', lines: [err.message] };
      if (err.offline) setOnline(false);
      else loadNexlev(); // the app keeps the same error, and What's set up says it too
    } finally {
      nexlevConnecting = false;
      button.removeAttribute('aria-disabled');
      drawNexlev();
    }
  }
  $('#s-nexlev-connect').addEventListener('click', connectNexlev);
  $('#s-nexlev-again').addEventListener('click', connectNexlev);

  // Disconnect asks first, in the card.
  function closeNexlevConfirm(refocus) {
    const box = $('#s-nexlev-confirm');
    if (box.hidden) return;
    const had = box.contains(document.activeElement);
    box.hidden = true;
    $('#s-nexlev-disconnect').hidden = false;
    if (refocus && had) $('#s-nexlev-disconnect').focus();
  }
  $('#s-nexlev-disconnect').addEventListener('click', () => {
    $('#s-nexlev-confirm').hidden = false;
    $('#s-nexlev-disconnect').hidden = true;
    $('#s-nexlev-confirm-no').focus(); // the safe choice first
  });
  $('#s-nexlev-confirm-no').addEventListener('click', () => closeNexlevConfirm(true));
  $('#s-nexlev-confirm').addEventListener('keydown', e => { if (e.key === 'Escape') closeNexlevConfirm(true); });
  $('#s-nexlev-confirm-yes').addEventListener('click', e => busyButton(e.currentTarget, async () => {
    try {
      await api.post('/api/nexlev/disconnect');
      stopNexlevPoll();
      nexlevLink = null;
      NEXLEV = { ...(NEXLEV || {}), connected: false, account: null, signing_in: false, needs_sign_in: false, error: null };
      if (STATUS) STATUS.nexlev = { connected: false, account: null };
      nexlevNote = { kind: 'ok', lines: ['NexLev is disconnected from Social Toolkit.'] };
      drawNexlev(); // the focus goes to Connect NexLev
      renderSetup();
      loadStatus();
    } catch (err) {
      nexlevNote = { kind: 'bad', lines: [err.message] };
      drawNexlev();
      if (err.offline) setOnline(false);
    }
  }));
  // "Use NexLev for YouTube captions" saves as it changes
  saveChoice('nexlev_captions', 'nexlev_captions', () => {});

  // ---- filling the form
  function fillSettings(s) {
    SETTINGS = s;
    // A box showing "Not saved" keeps what was typed, so it can be fixed.
    const put = (sel, value) => { const el = $(sel); if (!el.hasAttribute('aria-invalid')) el.value = value; };
    put('#s-download-dir', s.download_dir || '');
    folderButton();
    for (const r of $$('input[name="engine"]')) r.checked = r.value === s.transcribe_engine;
    $('#s-model').value = s.whisper_model;
    for (const r of $$('input[name="vprovider"]')) r.checked = r.value === s.describe_provider;
    $('#s-claude-model').value = s.claude_model || 'claude-opus-5-5';
    put('#s-gemini-model', s.gemini_model || '');
    $('#s-gemini-listen').checked = s.gemini_listen !== false; // on unless turned off (older versions don't send it)
    put('#s-openai-model', s.openai_vision_model || '');
    put('#s-ollama-url', s.ollama_url || '');
    put('#s-ollama-model', s.ollama_model || '');
    put('#s-describe-lang', s.describe_language || 'English');
    $('#s-browser').value = s.cookies_browser || '';
    browserOptions();
    fillCookies(s);
    if (!$('#s-lang').options.length) for (const o of $('#t-lang').options) $('#s-lang').append(new Option(o.text, o.value));
    $('#s-lang').value = s.transcript_language || 'en';
    put('#s-proxy', s.proxy || '');
    $('#s-claude-spend').checked = s.claude_can_spend === true;
    $('#s-claude-per-day').value = s.claude_describe_per_day ?? '';
    for (const r of $$('input[name="nexlev_captions"]')) r.checked = r.value === (s.nexlev_captions || 'blocked');
    engineRows();
    describeRows();
    statusViews();
  }

  // The AI whose key is being added (from the Describe tab's note, or "Set up Gemini"): its key row shows under its
  // choice instead of the settings of the AI picked, without changing the saved default AI. Cleared when the user
  // clicks an AI here, or comes back to Settings another way.
  let keyRowFor = null;

  // One set of AI settings shows at a time, so it's clear which key box to fill.
  function describeRows() {
    const p = ($('input[name="vprovider"]:checked') || {}).value || 'claude';
    const shown = name => (keyRowFor ? keyRowFor === name : p === name);
    $('#s-claude-row').hidden = !shown('claude');
    $('#s-gemini-row').hidden = !shown('gemini');
    $('#s-openai-v-row').hidden = !shown('openai');
    $('#s-ollama-row').hidden = !shown('ollama');
    if (shown('ollama')) loadOllamaModels();
  }
  saveChoice('vprovider', 'describe_provider', () => { keyRowFor = null; describeRows(); });
  // Clicking the AI that is already picked changes nothing, but brings its settings back.
  for (const radio of $$('input[name="vprovider"]')) {
    radio.addEventListener('click', () => { if (keyRowFor && radio.checked) { keyRowFor = null; describeRows(); } });
  }

  // The Describe tab's note: Settings opens at that AI's key box, which shows under its choice even when another
  // AI is the saved default, so adding a key there doesn't change the default.
  function openKeySettings(provider) {
    return goToSetting({ card: '#s-describe', focus: KEY_INPUT[provider], keyFor: provider });
  }

  async function loadOllamaModels() {
    const state = $('#s-ollama-state');
    state.textContent = 'Looking for Ollama…';
    try {
      const { models } = await api.get('/api/ollama-models');
      $('#s-ollama-models').replaceChildren(...models.map(m => h('option', { value: m })));
      state.textContent = models.length
        ? `Ollama is running with ${models.length === 1 ? '1 model' : models.length + ' models'}.`
        : "Ollama isn't running at the saved address, or has no models yet.";
    } catch { state.textContent = ''; }
  }

  function engineRows() {
    const engine = ($('input[name="engine"]:checked') || {}).value || 'local';
    $('#s-model-row').hidden = engine !== 'local';
    $('#s-groq-row').hidden = engine !== 'groq';
    $('#s-openai-row').hidden = engine !== 'openai';
  }
  saveChoice('engine', 'transcribe_engine', engineRows);

  async function fetchSettings() {
    await saveQueue; // a save on its way is answered first, so this read can't bring back the value before it
    const saves = settingsSaves;
    const s = await api.get('/api/settings');
    if (saves === settingsSaves) SETTINGS = s;
    return SETTINGS;
  }
  async function loadSettings(keyFor = null) {
    keyRowFor = keyFor;
    nexlevNote = null; // what a NexLev button did last time
    cookieResult(); // and what the last upload or Remove did
    try { fillSettings(await fetchSettings()); } catch (err) { toastError(err.message); }
    loadStatus();
    loadClaudeSetup();
    // Waited for: a button that sends the user to the NexLev card focuses what the card shows now (Connect NexLev
    // again after NexLev turned the sign-in down while another tab was open)
    await loadNexlev();
  }

  // ---- what's set up
  // Everything drawn from the status and the settings, redrawn after each status check and each save.
  function statusViews() {
    drawKeys();
    renderSetup();
    renderStatusList();
    tAiNote();
    aiNote();
    providerLabels();
    claudeNexlevViews();
    drawNexlevNumbers(); // Analytics' NexLev button: NexLev may have been connected or disconnected
    redoNotes(); // "Redo with AI" or "Set up AI transcription", as the setup is now
  }
  /* The Claude and NexLev cards follow the status, and ask again when it changed what they show: the app was started
     again with the Claude part installed, or NexLev was connected or disconnected in another window. */
  function claudeNexlevViews() {
    if (STATUS && settingsShown()) {
      if (CLAUDE_SETUP && 'mcp' in STATUS && STATUS.mcp !== claudeSeenMcp) loadClaudeSetup();
      if (STATUS.nexlev && NEXLEV && !!STATUS.nexlev.connected !== !!NEXLEV.connected) loadNexlev();
    }
    drawClaude();
    drawNexlev();
  }

  // How to run the Start file again, in words: "close the black window, then double-click Start-Windows again".
  function startAgain() {
    const file = startFile();
    if (file === 'the Start file') return 'close the black window, then start the app again with the Start file';
    return `close the black window, then ${file.endsWith('.sh') ? 'run ' + file : 'double-click ' + file} again`;
  }
  // The download folder's problem. where: where the folder box is, seen from the text ("above" or "below").
  function folderProblemText(where) {
    return STATUS.folder_problem === 'mac_privacy'
      ? 'macOS is blocking the app from saving in this folder. Open System Settings > Privacy & Security > Files and Folders > Terminal (or the app you started Social Toolkit from) and turn on the folder you picked (Downloads Folder, Desktop Folder or Documents Folder), or choose another folder ' + where + '.'
      : `The download folder can't be used. Is the drive connected? Or choose another folder ${where}.`;
  }

  /* "What's set up": a row per task, with a tick (ready), an amber "!" (needs you) or a grey circle (optional), a
     line on its state and a button to the right card. Problems that stop something working come first, in amber,
     with their cause and the fix. */
  function renderSetup() {
    if (!STATUS || !SETTINGS) return;
    const s = SETTINGS;
    const py = pyVersion() ? 'Python ' + pyVersion() : 'this Python';
    // Every button here has a border, so it reads as a button and lines up with the others.
    const go = (label, where) => btn(label, () => goToSetting(where), 'btn small');
    const change = where => go('Change', where);
    const ICONS = { ok: 'check', warn: 'alert', problem: 'alert', opt: 'circle', info: 'info' };
    // The parts of a line, with the Start file's name kept on one line (see fileSafe).
    const parts = x => [x].flat(2).flatMap(part => (typeof part === 'string' ? fileSafe(part) : [part]));
    const row = (kind, name, state, button = null, fixes = []) => h('li', { class: 'setup-row ' + kind },
      icon(ICONS[kind]),
      h('div', { class: 'setup-text' }, h('b', { text: name }), h('span', { class: 'state' }, ...parts(state)),
        fixes.map(fix => h('p', { class: 'fix' }, ...parts(fix)))),
      button);
    const problems = [], rows = [];
    // Downloads, AI transcription and Describe video need the video converter; transcripts from captions don't.
    const NEEDS_CONVERTER = 'Not ready: needs the video converter (see above).';

    if (STATUS.folder_ok === false) {
      problems.push(row('problem', 'Saving downloads', folderProblemText('below'), go('Change folder', { card: '#s-folder', focus: '#s-download-dir' })));
    }
    if (!STATUS.ffmpeg) {
      problems.push(row('problem', 'Video converter', 'Missing. Downloads, Describe video and transcripts of videos without captions need it. '
        + 'Caption transcripts still work.', null, [`To install it, ${startAgain()}.`]));
    }

    rows.push(row('ok', 'Transcripts from captions', 'Ready. YouTube captions need nothing.'));
    const t = transcriberState();
    const NO_CAPTIONS = 'Transcripts of videos without captions';
    const groq = text => [text, btn('Set up Groq', setUpGroq, 'btn small')];
    if (t.ok && !STATUS.ffmpeg) {
      rows.push(row('warn', NO_CAPTIONS, NEEDS_CONVERTER));
    } else if (t.ok) {
      rows.push(row('ok', NO_CAPTIONS, t.engine === 'local' ? 'Ready: free AI transcriber on this computer.' : `Ready: ${ENGINE_NAMES[t.engine]}.`,
        change({ card: '#s-transcribe', focus: 'input[name="engine"]:checked' })));
    } else if (t.why === 'no_key') {
      problems.push(row('problem', NO_CAPTIONS, `Not ready: add your ${ENGINE_NAMES[t.engine]} key.`,
        go(`Add ${ENGINE_NAMES[t.engine]} key`, ENGINE_KEY_SETTING[t.engine])));
    } else if (t.why === 'refused') {
      problems.push(row('problem', NO_CAPTIONS, `Not ready: ${ENGINE_NAMES[t.engine]} didn't accept your key. Paste it again.`,
        go('Change key', ENGINE_KEY_SETTING[t.engine])));
    } else if (t.why === 'too_new') {
      problems.push(row('problem', NO_CAPTIONS, `Not ready: the free AI transcriber doesn't work with ${py} ${pyYet()}. YouTube captions `
        + "still work, but videos without captions (most TikToks, Reels and Reddit videos) can't be transcribed.", null, [
        groq("Quickest fix: use Groq for transcripts. It's free and fast. "),
        [`Or install Python ${pyNeeded()} from python.org `,
          h('a', { class: 'btn small', href: 'https://www.python.org/downloads/', target: '_blank', rel: 'noopener noreferrer' }, 'Open python.org', icon('external')),
          `, then close the black window and start the app again with ${startFile()}: it switches over by itself.`],
      ]));
    } else {
      problems.push(row('problem', NO_CAPTIONS, "Not ready: the free AI transcriber didn't finish installing. YouTube captions still "
        + "work, but videos without captions can't be transcribed.", null, [
        `To install it, ${startAgain()}. It needs the internet for a few minutes.`,
        groq("Or use Groq for transcripts. It's free and fast. "),
      ]));
    }

    const p = s.describe_provider || 'claude';
    const DESCRIBE = 'Describe video';
    const pickAI = { card: '#s-describe', focus: 'input[name="vprovider"]:checked' };
    const keyBox = ai => ({ card: '#s-describe', focus: KEY_INPUT[ai], keyFor: ai });
    let describe;
    if (p === 'none') describe = ['opt', 'No AI picked: you get frames and the transcript only.', go('Pick an AI', pickAI)];
    else if (p === 'ollama') describe = ['ok', 'Set to Ollama on this computer. It must be running when you describe a video.', change(pickAI)];
    else if (aiReady(p)) describe = ['ok', `Ready: ${AI_NAMES[p]}.`, change(pickAI)];
    else if (aiKeyRefused(p)) {
      describe = ['warn', `Not ready: ${AI_COMPANIES[p]} didn't accept your ${AI_NAMES[p]} key. Paste it again.`, go('Change key', keyBox(p))];
    } else if (p === 'gemini') describe = ['warn', 'Needs a key. Gemini has a free one.', go('Add a Gemini key', keyBox('gemini'))];
    else {
      // Claude (picked from the start) or OpenAI without a key: add one, or move to the free Gemini.
      describe = ['warn', `Needs a key: ${AI_NAMES[p]} is paid per use.`, go(`Add ${p === 'openai' ? 'an' : 'a'} ${AI_NAMES[p]} key`, keyBox(p)), [
        aiReady('gemini') ? ['Or use Gemini: its key is saved. ', btn('Use Gemini', setUpGemini, 'btn small')]
          : ['Want it free? Gemini has a free key. ', btn('Set up Gemini', setUpGemini, 'btn small')],
      ]];
    }
    // Frames need the video converter, with any AI or none.
    if (!STATUS.ffmpeg && ['ok', 'opt'].includes(describe[0])) describe = ['warn', NEEDS_CONVERTER];
    const [kind, state, button, fixes] = describe;
    rows.push(row(kind, DESCRIBE, state, button, fixes));

    const LOGIN = 'Instagram, Facebook and Reddit';
    const checkLogin = () => btn('Check login', async () => {
      await goToSetting({ card: '#s-login', focus: '#s-cookie-check' });
      $('#s-cookie-check').click();
    }, 'btn small');
    const sites = s.cookies_file ? savedSites(s) : '', out = s.cookies_file ? loggedOut(s) : [];
    // A browser picked in the menu isn't read while a cookies.txt file is saved: the file is used for every site
    const other = s.cookies_file && s.cookies_browser && !lockedOnWindows(s.cookies_browser)
      ? browserName(s.cookies_browser) : '';
    const unused = saved => (other ? ` ${other} isn't used while ${saved} saved.` : '');
    if (s.cookies_file && s.cookies_unreadable) {
      const or = other ? `, or remove it to use ${other}` : '';
      rows.push(row('warn', LOGIN, `${UNREADABLE} Export the file again and upload it${or}.`,
        go('Upload a new file', { card: '#s-login', focus: '#s-cookie-upload' })));
    } else if (sites && out.length) {
      // A file exported while logged out (or from another browser profile): those sites still want a login
      rows.push(row('warn', LOGIN, `Using your saved logins: ${sites}.${unused("they're")}`,
        go('Upload a new file', { card: '#s-login', focus: '#s-cookie-upload' }), [notLoggedIn(out)]));
    } else if (sites) rows.push(row('ok', LOGIN, `Using your saved logins: ${sites}.${unused("they're")}`, checkLogin()));
    else if (s.cookies_file) rows.push(row('ok', LOGIN, `Using your cookies.txt file.${unused("it's")}`, checkLogin()));
    else if (lockedOnWindows(s.cookies_browser)) {
      // Saved by an older version: on Windows, the Chrome steps in the card (or Firefox) work instead
      rows.push(row('warn', LOGIN, `${browserName(s.cookies_browser)}'s login can't be read on Windows. Save it to a file instead, or pick `
        + 'Firefox (log in to the sites there once).', go('Show the steps', { card: '#s-login', focus: ['#s-windows-note', '#s-browser'] })));
    } else if (s.cookies_browser) rows.push(row('ok', LOGIN, `Using your ${browserName(s.cookies_browser)} login.`, checkLogin()));
    else rows.push(row('opt', LOGIN, 'Not set up. Only needed for these sites: they want you logged in.', go('Set up login', { card: '#s-login', focus: '#s-browser' })));

    const YOUTUBE = 'Exact YouTube channel numbers';
    const youtube = { card: '#s-youtube', focus: '#s-youtube-key' };
    if (s.youtube_api_key_set && keyBlocked('youtube_api_key')) {
      // Pasting it again can't help: the key's restrictions in Google Cloud Console must change
      const checkAgain = btn('Check key', async () => {
        await goToSetting(youtube);
        $('[data-check="youtube_api_key"]').click();
      }, 'btn small');
      rows.push(row('warn', YOUTUBE, 'Google knows your YouTube key, but its restrictions block this app.', checkAgain, [[
        'In Google Cloud Console (APIs & Services > Credentials), open the key, set Application restrictions to None, '
          + 'and under API restrictions allow YouTube Data API v3. ',
        h('a', { class: 'btn small', href: 'https://console.cloud.google.com/apis/credentials', target: '_blank', rel: 'noopener noreferrer' },
          'Open Google Cloud Console', icon('external')),
        ' Changes take a few minutes to work, then press Check key.']]));
    } else if (s.youtube_api_key_set && keyRefused('youtube_api_key')) rows.push(row('warn', YOUTUBE, "Google didn't accept your YouTube key. Paste it again.", go('Change key', youtube)));
    else if (s.youtube_api_key_set) rows.push(row('ok', YOUTUBE, 'YouTube key saved.', change(youtube)));
    else rows.push(row('opt', YOUTUBE, 'Optional: a free YouTube key makes channel stats exact and fast.', go('Add a key', youtube)));

    // NexLev and the Claude app (an older app version doesn't say: then there are no rows for them)
    if (STATUS.nexlev && typeof STATUS.nexlev === 'object') {
      const NEXLEV_ROW = 'NexLev';
      const connect = go('Set up NexLev', { card: '#s-nexlev', focus: '#s-nexlev-connect' });
      const failed = typeof NEXLEV === 'object' && NEXLEV && typeof NEXLEV.error === 'string' && NEXLEV.error;
      const needs = typeof NEXLEV === 'object' && NEXLEV && NEXLEV.needs_sign_in;
      if (STATUS.nexlev.connected && needs) {
        const who = STATUS.nexlev.account ? `Connected as ${STATUS.nexlev.account}, but` : 'Connected, but';
        rows.push(row('warn', NEXLEV_ROW, `${who} NexLev didn't accept the sign-in the last time it was asked for captions. Sign in again to keep using it.`,
          go('Sign in again', { card: '#s-nexlev', focus: '#s-nexlev-again' })));
      } else if (STATUS.nexlev.connected) {
        const who = STATUS.nexlev.account ? `Connected as ${STATUS.nexlev.account}.` : 'Connected.';
        const use = { first: 'Gets YouTube captions first, before YouTube is asked.', off: 'Not used for YouTube captions (Never is picked).' };
        rows.push(row('ok', NEXLEV_ROW, `${who} ${use[s.nexlev_captions] || 'Gets YouTube captions when YouTube blocks this app.'}`,
          change({ card: '#s-nexlev', focus: 'input[name="nexlev_captions"]:checked' })));
      } else if (STATUS.mcp === false) {
        rows.push(row('info', NEXLEV_ROW, `Not connected. Connecting needs a part that isn't installed yet: to install it, ${startAgain()}.`));
      } else if (failed) rows.push(row('warn', NEXLEV_ROW, `Not connected. ${failed}`, connect));
      else rows.push(row('opt', NEXLEV_ROW, 'Not connected. Optional: gets YouTube captions through your NexLev account when YouTube blocks this app.', connect));
    }
    if ('mcp' in STATUS) {
      const CLAUDE_APP = 'Claude app';
      const card = { card: '#s-claude', focus: '#s-claude-add' };
      const inFile = typeof CLAUDE_SETUP === 'object' && CLAUDE_SETUP && CLAUDE_SETUP.desktop && CLAUDE_SETUP.desktop.in_config;
      if (!claudePartReady()) rows.push(row('info', CLAUDE_APP, `Needs a restart to finish installing: ${startAgain()}.`));
      else if (inFile) rows.push(row('ok', CLAUDE_APP, "Added to the Claude app's settings file. Ask Claude in a chat while this app is open.", change(card)));
      // The page only knows that Claude's install window was opened, not whether the user installed it there
      else if (claudeAdded()) rows.push(row('ok', CLAUDE_APP, "Sent to Claude's install window. If you clicked Install there and confirmed, ask Claude in a chat while this app is open.", change(card)));
      else rows.push(row('opt', CLAUDE_APP, 'Ready to add. Then you can ask Claude for transcripts, downloads and channel numbers in a chat.', go('Add to Claude', card)));
    }

    // Not a problem: Describe video works without them.
    const noOcr = STATUS.ocr === false, noSounds = STATUS.sounds === false;
    if (noOcr || noSounds) {
      const they = noSounds ? 'they' : 'it';
      const name = noOcr && noSounds ? 'On-screen text reader and sound labels' : noOcr ? 'On-screen text reader' : 'Sound labels';
      const still = noOcr && noSounds ? "Describe video still works: the AI reads on-screen text by itself, but sounds aren't labelled."
        : noOcr ? 'Describe video still works: the AI reads on-screen text by itself.' : "Describe video still works, but sounds aren't labelled.";
      rows.push(row('info', name, tooNew()
        ? `Not installed: ${they} ${noSounds ? "don't" : "doesn't"} work with ${py} ${pyYet()}. ${still}`
        : `Not installed. ${still} To install ${noSounds ? 'them' : 'it'}, ${startAgain()}.`));
    }
    replaceKids($('#s-setup-list'), [...problems, ...rows]);
  }

  // "About this computer's setup": the parts, for support. A missing part is amber, with what to do about it.
  function renderStatusList() {
    if (!STATUS) return;
    // The text is one span (the line is a flex row), with the Start file's name kept on one line (see fileSafe).
    const row = (label, ok, text) => [h('dt', { text: label }), h('dd', { class: ok === true ? 'badge-ok' : ok === false ? 'badge-warn' : null },
      ok === true ? icon('check') : ok === false ? icon('alert') : null, h('span', null, ...(typeof text === 'string' ? fileSafe(text) : [text])))];
    const notYet = `it doesn't work with ${pyVersion() ? 'Python ' + pyVersion() : 'this Python'} ${pyYet()}`;
    replaceKids($('#s-status'), [
      row('App version', null, STATUS.version),
      STATUS.folder_ok === false ? row('Download folder', false, folderProblemText('above')) : [],
      row('Video engine (yt-dlp)', true, STATUS.ytdlp && STATUS.ytdlp + (/dev/.test(STATUS.ytdlp) ? ' (nightly build)' : '')),
      row('Video converter (ffmpeg)', STATUS.ffmpeg, STATUS.ffmpeg ? 'Installed' : `Missing: ${startAgain()}`),
      row('YouTube helper', STATUS.js_runtime, STATUS.js_runtime ? 'Installed' : 'Missing: some YouTube downloads may fail'),
      row('AI transcriber', STATUS.local_ai, STATUS.local_ai ? 'Installed'
        : tooNew() ? `Not installed: ${notYet}. Use Groq, or install Python ${pyNeeded()}.` : `Not installed: use Groq, or ${startAgain()} to finish installing`),
      'ocr' in STATUS ? row('On-screen text reader', STATUS.ocr, STATUS.ocr ? 'Installed'
        : tooNew() ? `Not installed: ${notYet}. The AI reads on-screen text by itself.` : `Not installed: the AI reads on-screen text by itself. To install it, ${startAgain()}`) : [],
      'sounds' in STATUS ? row('Sound labels (Describe video)', STATUS.sounds, STATUS.sounds ? 'Installed'
        : tooNew() ? `Not installed: ${notYet.replace("it doesn't", "they don't")}.` : `Not installed: to install them, ${startAgain()}`) : [],
      STATUS.local_ai ? row('AI model', STATUS.model_cached ? true : null, STATUS.model_cached ? 'Downloaded' : 'Downloads automatically the first time it is needed') : [],
      row('Claude connector (Describe video)', STATUS.claude_connector, STATUS.claude_connector ? 'Installed' : `Missing: to describe videos with Claude, ${startAgain()}`),
      'mcp' in STATUS ? row('Claude app connection', STATUS.mcp, STATUS.mcp ? 'Installed'
        : `Not installed: to use Social Toolkit in the Claude app (and to connect NexLev), ${startAgain()}`) : [],
      row('Python', null, STATUS.python),
    ].flat());
  }

  /* Where a hint or note that mentions Settings sends the user ({ card, focus, keyFor }), matched by its words, with
     the top of Settings when nothing matches. null when it doesn't mention the app's Settings: "System Settings" is
     the Mac's own, and "platform.claude.com (Settings > API keys)" a page on a company's website. (But "a free Groq
     key (Settings > AI transcription)" is the app's.) */
  function settingsTarget(...texts) {
    const t = texts.filter(x => typeof x === 'string').join(' ').replace(/System Settings/g, '')
      .replace(/\w\.(com|ai|org)\S*\s+\(Settings > [^)]*\)/g, '');
    if (!/\bSettings\b/.test(t)) return null;
    // Before the AIs: "Let Claude use paid services" names Claude, Ollama and "on this computer" too
    if (/Settings > NexLev|Connect NexLev/.test(t)) return { card: '#s-nexlev', focus: ['#s-nexlev-again', '#s-nexlev-connect'] };
    if (/Let Claude use paid services|Most videos Claude may describe a day|Use Social Toolkit in Claude/.test(t)) {
      return { card: '#s-claude', focus: /describe a day/.test(t) ? '#s-claude-per-day' : '#s-claude-spend' };
    }
    if (/proxy/i.test(t)) return { card: '#s-advanced', focus: '#s-proxy' };
    if (/download folder|another one in Settings/i.test(t)) return { card: '#s-folder', focus: '#s-download-dir' };
    if (/YouTube API key|YouTube key/i.test(t)) return { card: '#s-youtube', focus: '#s-youtube-key' };
    // Chrome, Edge or Brave on Windows: the steps that save the login to a file (elsewhere: the browser menu)
    if (/save your Chrome login to a file/.test(t)) return { card: '#s-login', focus: ['#s-windows-note', '#s-browser'] };
    if (/browser login|browser where|pick the browser|cookies\.txt|Check login|logged in|Firefox|Safari/i.test(t)) {
      return { card: '#s-login', focus: /Check login/.test(t) ? '#s-cookie-check' : '#s-browser' };
    }
    if (/AI transcription|On this computer|smaller model|Groq/i.test(t)) {
      const focus = /smaller model/i.test(t) ? '#s-model' : /Groq/.test(t) ? '#s-groq-key' : /OpenAI/.test(t) ? '#s-openai-key' : null;
      return { card: '#s-transcribe', focus };
    }
    if (/Describe video|Describe tab|Claude|Gemini|OpenAI|Ollama/.test(t)) {
      if (/Ollama/.test(t)) return { card: '#s-describe', focus: '#s-ollama-url' };
      if (/another AI|Pick one/.test(t)) return { card: '#s-describe', focus: 'input[name="vprovider"]:checked' };
      const model = /another (\w+ )?model|model name/i.test(t); // "Pick another Claude model", "Check the model name"
      for (const [name, keyFor, key, modelBox] of [['Claude', 'claude', '#s-anthropic-key', '#s-claude-model'],
        ['Gemini', 'gemini', '#s-gemini-key', '#s-gemini-model'], ['OpenAI', 'openai', '#s-openai-key-v', '#s-openai-model']]) {
        if (t.includes(name)) return { card: '#s-describe', focus: model ? modelBox : key, keyFor };
      }
      return { card: '#s-describe', focus: 'input[name="vprovider"]:checked' };
    }
    return { card: '#s-setup' };
  }

  $('#s-support').addEventListener('click', async () => {
    const details = api.get('/api/support-details').then(d => {
      if (typeof d.text !== 'string' || !d.text) throw new Error('Not Found');
      return d.text;
    });
    try {
      // Safari only copies during the click itself, so the text (still on its way) is handed over at once.
      let copied = false;
      if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
        try {
          await navigator.clipboard.write([new ClipboardItem({ 'text/plain': details.then(t => new Blob([t], { type: 'text/plain' })) })]);
          copied = true;
        } catch { /* copied the older way below */ }
      }
      if (!copied) await copyText(await details);
      toast('Copied. It includes the links of videos that failed, but not your keys, passwords or the name of your user folder.', 7000);
    } catch (err) {
      toastError(/^not found$/i.test(err.message) ? "Couldn't collect the details. " + OLD_SERVER : err.message);
    }
  });

  // ------------------------------------------------------------------ start up
  /* Brings back the remembered results the app still has. Those it doesn't have any more (made before it was started
     again, or older than the last 300 jobs it keeps) leave the list, and when transcripts or descriptions the app saved
     were among them, one note says where to find them. */
  async function restore() {
    const list = remembered();
    if (!list.length) return;
    const byId = new Map();
    try {
      for (let i = 0; i < list.length; i += POLL_CHUNK) {
        const { jobs } = await api.get('/api/jobs?ids=' + list.slice(i, i + POLL_CHUNK).map(x => x.id).join(','));
        for (const j of jobs) byId.set(j.id, j);
      }
    } catch { return; }
    const gone = [];
    for (const item of list) {
      const job = byId.get(item.id);
      if (!job) { gone.push(item); continue; }
      if (item.kind === 'transcript') addTranscriptCard(job, item.options, false, item.facts || null);
      else if (item.kind === 'download') addDownloadCard(job, item.options);
      else if (item.kind === 'describe') addDescribeCard(job, item.options);
      else if (item.kind === 'analytics') { fillAnalyticsForm(job.url, item.options); startAnalytics(job, item.options); }
    }
    if (!gone.length) return;
    const ids = new Set(gone.map(x => x.id));
    keepList(remembered().filter(x => !ids.has(x.id))); // as it is now: another tab may have added to it meanwhile
    keepChanges(gone.map(x => [x.id, null]));
    // Not one that failed, was stopped, or was made by a version that didn't save it: those aren't under Earlier
    const saved = gone.filter(x => x.saved && (x.kind === 'transcript' || x.kind === 'describe'));
    if (!saved.length) return;
    const lost = new Set(saved.map(x => x.kind));
    const shown = localStorage.getItem('social-toolkit-tab');
    // Made before the app was started again, or else only dropped by it (it keeps its last 300 jobs)
    const restarted = !!(STATUS && STATUS.run_id) && saved.some(x => x.run && x.run !== STATUS.run_id);
    restartNote(lost.has('describe') && (!lost.has('transcript') || shown === 'describe') ? 'describe' : 'transcripts', restarted);
  }

  // Said once, at the top of the results of the tab whose results were lost: where they are now.
  function restartNote(tab, restarted = true) {
    if ($('#restart-note')) return;
    const note = h('div', { class: 'restart-note', id: 'restart-note', role: 'status' },
      icon('info'),
      h('p', { text: (restarted ? "Results from before the app was restarted aren't shown here any more."
        : "Older results aren't shown here any more.")
        + ' Transcripts and descriptions are saved: find them under Earlier transcripts and Earlier descriptions.' }),
      btn('OK', () => {
        const had = note.contains(document.activeElement);
        note.remove();
        if (had) $(tab === 'describe' ? '#v-urls' : '#t-urls').focus({ preventScroll: true }); // not lost on the page
      }, 'btn small'));
    $(tab === 'describe' ? '#v-head' : '#t-head').before(note);
  }

  (async function init() {
    for (const a of $$('#tab-settings a[target="_blank"]')) a.append(icon('external')); // opens a new tab
    showTab(localStorage.getItem('social-toolkit-tab') || 'transcripts');
    await loadStatus(); // reads the settings too, the first time
    const s = SETTINGS;
    if (s) {
      if ([...$('#t-lang').options].some(o => o.value === s.transcript_language)) $('#t-lang').value = s.transcript_language;
      if (s.describe_provider) $('#v-provider').value = s.describe_provider;
      if (s.describe_language) $('#v-language').value = s.describe_language;
    }
    statusViews();
    restore();
    for (const kind of Object.keys(EARLIER)) loadEarlier(kind); // the count in each list's title
  })();
})();
