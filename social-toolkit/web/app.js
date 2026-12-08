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

  // ------------------------------------------------------------------ formatting
  const nf = new Intl.NumberFormat();
  const cf = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });
  const isNum = v => typeof v === 'number' && Number.isFinite(v);
  const fmt = {
    int: n => (isNum(n) ? nf.format(Math.round(n)) : '–'),
    compact: n => (isNum(n) ? (Math.abs(n) < 10000 ? nf.format(Math.round(n)) : cf.format(n)) : '–'),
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
    catch { throw new Error('The app has stopped. Start it again with the Start file.'); }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Error ${r.status}`);
    return data;
  }
  const api = {
    get: p => call('GET', p),
    post: (p, b) => call('POST', p, b ?? {}),
    del: p => call('DELETE', p),
    upload: (p, form) => call('POST', p, form, true),
  };

  function toast(msg) {
    const t = $('#toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.remove('show'), 2400);
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); }
    catch {
      const ta = h('textarea', { style: 'position:fixed;opacity:0' });
      ta.value = text;
      document.body.append(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    toast('Copied to clipboard');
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
  const watched = new Map();
  const isFinal = j => ['done', 'error', 'cancelled'].includes(j.status);

  function watch(job, cb) {
    cb(job);
    if (!isFinal(job)) watched.set(job.id, cb);
  }

  async function poll() {
    if (!watched.size) return;
    try {
      const { jobs } = await api.get('/api/jobs?ids=' + [...watched.keys()].join(','));
      setOnline(true);
      const seen = new Set();
      for (const j of jobs) {
        seen.add(j.id);
        const cb = watched.get(j.id);
        if (!cb) continue;
        if (isFinal(j)) watched.delete(j.id);
        cb(j);
      }
      for (const id of [...watched.keys()]) {
        if (seen.has(id)) continue;
        const cb = watched.get(id);
        watched.delete(id);
        cb({ id, status: 'error', error: 'This task was lost because the app was restarted.', hint: 'Run it again.' });
      }
    } catch { setOnline(false); }
  }
  setInterval(poll, 900);

  const cancelJob = id => api.post(`/api/jobs/${id}/cancel`).catch(err => toast(err.message));

  const STORE = 'social-toolkit-jobs';
  const remembered = () => { try { return JSON.parse(sessionStorage.getItem(STORE) || '[]'); } catch { return []; } };
  function remember(id, kind, options, url) {
    const list = remembered().filter(x => kind !== 'analytics' || x.kind !== 'analytics');
    list.push({ id, kind, options, url });
    sessionStorage.setItem(STORE, JSON.stringify(list.slice(-80)));
  }
  const forget = id => sessionStorage.setItem(STORE, JSON.stringify(remembered().filter(x => x.id !== id)));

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
    return h('div', { class: 'error-box' },
      h('div', { class: 'title' }, icon('alert'), h('span', { text: cancelled ? 'Cancelled' : (job.error || 'Something went wrong') })),
      job.hint && h('div', { class: 'hint', text: job.hint }),
      h('div', { class: 'btn-row' },
        onRetry && btn('Try again', onRetry, 'btn small', 'retry'),
        !cancelled && job.error && btn('Copy error', () => copyText(`${job.error}\n${job.hint || ''}\n${job.url || ''}`), 'btn small ghost'),
        onRemove && btn('Remove', onRemove, 'btn small ghost')));
  }

  function linkHeader(url) {
    const p = platformOf(url);
    return h('div', { class: 'result-top' },
      h('div', { class: 'result-title' },
        h('div', { class: 'meta' }, platformTag(p.key, p.name)),
        h('h3', null, h('a', { href: url, target: '_blank', rel: 'noopener noreferrer', text: url }))));
  }

  // ------------------------------------------------------------------ tabs & status
  function showTab(name) {
    for (const b of $$('.tabs button')) b.setAttribute('aria-selected', String(b.dataset.tab === name));
    for (const p of $$('main > .panel')) p.hidden = p.id !== 'tab-' + name;
    localStorage.setItem('social-toolkit-tab', name);
    if (name === 'settings') loadSettings();
    if (name === 'analytics' && lastAnalytics) requestAnimationFrame(() => redrawChart());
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

  let STATUS = null;
  let online = true;
  async function loadStatus() {
    try {
      STATUS = await api.get('/api/status');
      online = true;
      $('#d-folder').textContent = STATUS.download_dir;
      const warnings = [];
      if (!STATUS.ffmpeg) warnings.push('Video converter missing');
      if (STATUS.engine === 'local' && !STATUS.local_ai) warnings.push('AI transcriber not installed');
      const pill = $('#status-pill');
      pill.classList.toggle('warn', warnings.length > 0);
      $('.label', pill).textContent = warnings[0] || 'Ready';
      pill.title = warnings.length ? warnings.join('\n') + '\nSee Settings for details.' : `Ready · yt-dlp ${STATUS.ytdlp}`;
    } catch { setOnline(false); }
  }
  function setOnline(ok) {
    if (ok && !online) loadStatus();
    online = ok;
    if (!ok) {
      const pill = $('#status-pill');
      pill.classList.add('warn');
      $('.label', pill).textContent = 'App not running';
      pill.title = 'Start the app again with the Start file, then reload this page.';
    }
  }

  // ------------------------------------------------------------------ transcripts
  const tCards = new Map();

  $('#transcript-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('#t-urls').value.trim();
    if (!text) { toast('Paste at least one link'); $('#t-urls').focus(); return; }
    const options = {
      language: $('#t-lang').value,
      translate: $('#t-translate').checked,
      force_ai: $('#t-force-ai').checked,
      reddit_comments: Number($('#t-reddit').value),
    };
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'transcript', urls: text, options });
      $('#t-urls').value = '';
      for (const job of jobs.slice().reverse()) { addTranscriptCard(job, options); remember(job.id, 'transcript', options, job.url); }
    } catch (err) { toast(err.message); }
  });

  function addTranscriptCard(job, options, atEnd = false) {
    const card = h('article', { class: 'card result' });
    const entry = { card, job, options, showTs: false, result: null };
    tCards.set(job.id, entry);
    atEnd ? $('#t-results').append(card) : $('#t-results').prepend(card);
    $('#t-head').hidden = false;
    watch(job, j => { entry.job = j; renderTranscript(entry); });
  }

  function removeTranscript(entry) {
    tCards.delete(entry.job.id);
    forget(entry.job.id);
    entry.card.remove();
    $('#t-head').hidden = tCards.size === 0;
  }

  async function retryTranscript(entry) {
    removeTranscript(entry);
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'transcript', urls: entry.job.url, options: entry.options });
      jobs.forEach(j => { addTranscriptCard(j, entry.options); remember(j.id, 'transcript', entry.options, j.url); });
    } catch (err) { toast(err.message); }
  }

  function renderTranscript(entry) {
    const { card, job } = entry;
    if (!isFinal(job)) {
      if (card.dataset.state !== 'running') { card.replaceChildren(linkHeader(job.url)); card.dataset.state = 'running'; }
      updateProgress(card, job, () => cancelJob(job.id));
      return;
    }
    card.dataset.state = job.status;
    if (job.status !== 'done') {
      card.replaceChildren(linkHeader(job.url), errorBox(job, { onRetry: () => retryTranscript(entry), onRemove: () => removeTranscript(entry) }));
      return;
    }
    entry.result = job.result;
    drawTranscript(entry);
  }

  const tsLabel = sec => fmt.dur(sec);
  function timestampedText(r) {
    return (r.segments || []).map(s => `[${tsLabel(s.start)}] ${s.text}`).join('\n');
  }
  function srtText(r) {
    const t = sec => {
      const ms = Math.round(sec * 1000);
      const hh = Math.floor(ms / 3600000), mm = Math.floor((ms % 3600000) / 60000), ss = Math.floor((ms % 60000) / 1000), mmm = ms % 1000;
      return `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')},${String(mmm).padStart(3, '0')}`;
    };
    return (r.segments || []).map((s, i) => `${i + 1}\n${t(s.start)} --> ${t(Math.max(s.end, s.start + 0.5))}\n${s.text}\n`).join('\n');
  }
  function transcriptHeader(r) {
    const bits = [r.author, r.platform_name, r.duration ? fmt.dur(r.duration) : null,
      `${fmt.int(r.stats.words)} words`, r.stats.wpm ? `${r.stats.wpm} wpm` : null].filter(Boolean);
    return `${r.title}\n${r.url}\n${bits.join(' · ')}\nSource: ${r.source}`;
  }

  function drawTranscript(entry) {
    const r = entry.result;
    const st = r.stats || {};
    const tall = r.platform === 'tiktok' || r.platform === 'instagram' || /\/shorts\//.test(r.url);
    const body = h('div', { class: 'transcript', tabindex: '0' });
    const fillBody = () => {
      body.replaceChildren();
      if (!entry.showTs || !(r.segments || []).length) { body.textContent = r.text || '(empty)'; return; }
      const vid = r.platform === 'youtube' ? youtubeId(r.url) : null;
      for (const s of r.segments) {
        const label = `[${tsLabel(s.start)}]`;
        body.append(vid
          ? h('a', { class: 'ts', href: `https://www.youtube.com/watch?v=${vid}&t=${Math.floor(s.start)}s`, target: '_blank', rel: 'noopener noreferrer', text: label })
          : h('span', { class: 'ts', text: label }), s.text + '\n');
      }
    };
    fillBody();
    const tsToggle = r.segments && r.segments.length
      ? h('label', { class: 'check small' }, h('input', { type: 'checkbox', onchange: e => { entry.showTs = e.target.checked; fillBody(); } }), 'Timestamps')
      : null;
    const chips = h('div', { class: 'chips' },
      h('span', { class: 'chip' }, h('b', { text: fmt.int(st.words) }), ' words'),
      st.post_words != null && h('span', { class: 'chip' }, h('b', { text: fmt.int(st.post_words) }), ' in the post itself'),
      st.wpm && h('span', { class: 'chip', title: 'Words per minute of video' }, h('b', { text: st.wpm }), ' wpm'),
      st.read_minutes ? h('span', { class: 'chip', title: 'At 150 words per minute' }, '≈ ', h('b', { text: st.read_minutes }), ' min to read aloud') : null,
      h('span', { class: 'chip', text: r.source }),
      r.language && h('span', { class: 'chip', text: 'Language: ' + r.language }));
    const notes = (r.notes || []).length ? h('ul', { class: 'notes' }, r.notes.map(n => h('li', { text: n }))) : null;
    const toolbar = h('div', { class: 'toolbar' },
      btn('Copy', () => copyText(entry.showTs ? timestampedText(r) : r.text), 'btn small', 'copy'),
      tsToggle,
      h('span', { class: 'grow' }),
      btn('.txt', () => saveFile(safeName(r.title) + '.txt', transcriptHeader(r) + '\n\n' + (entry.showTs ? timestampedText(r) : r.text)), 'btn small ghost', 'download'),
      r.segments && r.segments.length ? btn('.srt', () => saveFile(safeName(r.title) + '.srt', srtText(r)), 'btn small ghost', 'download') : null,
      h('a', { class: 'btn small ghost', href: r.url, target: '_blank', rel: 'noopener noreferrer' }, icon('external'), 'Open'),
      btn('Remove', () => removeTranscript(entry), 'btn small ghost danger'));
    const meta = h('div', { class: 'meta' },
      platformTag(r.platform, r.platform_name),
      r.author && h('span', { text: r.author }),
      r.duration && h('span', { text: fmt.dur(r.duration) }),
      r.timestamp && h('span', { text: fmt.date(r.timestamp) }),
      isNum(r.views) && h('span', { text: fmt.compact(r.views) + ' views' }));
    const top = h('div', { class: 'result-top' },
      img(r.thumbnail, tall ? 'thumb tall' : 'thumb'),
      h('div', { class: 'result-title' }, meta,
        h('h3', null, h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', text: r.title })),
        chips));
    entry.card.replaceChildren(...[top, notes, toolbar, body].filter(Boolean)); // a bare null would print "null"
  }

  function finishedTranscripts() {
    return [...$('#t-results').children].map(c => [...tCards.values()].find(e => e.card === c)).filter(e => e && e.result);
  }
  const allTranscriptsText = () => finishedTranscripts()
    .map(e => transcriptHeader(e.result) + '\n\n' + e.result.text).join('\n\n' + '='.repeat(64) + '\n\n');
  $('#t-copy-all').addEventListener('click', () => {
    const text = allTranscriptsText();
    text ? copyText(text) : toast('No finished transcripts yet');
  });
  $('#t-save-all').addEventListener('click', () => {
    const text = allTranscriptsText();
    text ? saveFile(`transcripts-${new Date().toISOString().slice(0, 10)}.txt`, text) : toast('No finished transcripts yet');
  });
  $('#t-clear').addEventListener('click', () => {
    for (const e of [...tCards.values()]) if (isFinal(e.job)) removeTranscript(e);
  });

  // ------------------------------------------------------------------ downloads
  const dCards = new Map();
  $('#d-playlist').addEventListener('change', e => { $('#d-max-wrap').hidden = !e.target.checked; });

  $('#download-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('#d-urls').value.trim();
    if (!text) { toast('Paste at least one link'); $('#d-urls').focus(); return; }
    const options = {
      quality: $('#d-quality').value,
      thumbnail: $('#d-thumb').checked,
      allow_playlist: $('#d-playlist').checked,
      max_items: Number($('#d-max').value),
    };
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'download', urls: text, options });
      $('#d-urls').value = '';
      for (const job of jobs.slice().reverse()) { addDownloadCard(job, options); remember(job.id, 'download', options, job.url); }
    } catch (err) { toast(err.message); }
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
    removeDownload(entry);
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'download', urls: entry.job.url, options: entry.options });
      jobs.forEach(j => { addDownloadCard(j, entry.options); remember(j.id, 'download', entry.options, j.url); });
    } catch (err) { toast(err.message); }
  }
  const openFolder = path => api.post('/api/open-folder', path ? { path } : {}).catch(err => toast(err.message));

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
    const files = h('div', { class: 'files' }, r.files.map(f => h('div', { class: 'file' },
      icon(f.kind === 'audio' ? 'audio' : f.kind === 'image' ? 'image' : 'video'),
      h('span', { class: 'name', title: f.name, text: f.name }),
      h('span', { class: 'muted small num', text: fmt.bytes(f.size) }),
      h('a', { class: 'btn small ghost', href: f.url, target: '_blank', rel: 'noopener' }, icon('play'), 'Open'),
      btn('Show in folder', () => openFolder(f.path), 'btn small ghost', 'folder'),
      h('a', { class: 'btn small ghost', href: f.url + '?download=1', download: f.name }, icon('download'), 'Save copy'))));
    card.replaceChildren(
      h('div', { class: 'result-top' },
        img(r.thumbnail, r.platform === 'tiktok' || r.platform === 'instagram' ? 'thumb tall' : 'thumb'),
        h('div', { class: 'result-title' },
          h('div', { class: 'meta' }, platformTag(r.platform, r.platform_name), r.author && h('span', { text: r.author }),
            r.duration && h('span', { text: fmt.dur(r.duration) }),
            h('span', null, icon('check'), r.files.length === 1 ? 'Saved' : `${r.files.length} files saved`)),
          h('h3', null, h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', text: r.title })))),
      files,
      h('div', { class: 'toolbar' }, h('span', { class: 'grow' }), btn('Remove from list', () => removeDownload(entry), 'btn small ghost')));
    $$('.meta svg', card).forEach(s => s.classList.add('ok-icon'));
  }
  $('#d-clear').addEventListener('click', () => { for (const e of [...dCards.values()]) if (isFinal(e.job)) removeDownload(e); });
  $('#d-open-folder').addEventListener('click', () => openFolder());

  // ------------------------------------------------------------------ analytics
  let lastAnalytics = null; // { result, state }

  $('#analytics-form').addEventListener('submit', async e => {
    e.preventDefault();
    const url = $('#a-url').value.trim();
    if (!url) { toast('Paste a link to analyze'); $('#a-url').focus(); return; }
    const options = {
      limit: Number($('#a-limit').value),
      youtube_tab: $('#a-tab').value,
      deep: $('#a-deep').checked,
      deep_limit: Math.min(Number($('#a-limit').value), 100),
      reddit_sort: $('#a-rsort').value,
      reddit_time: $('#a-rtime').value,
    };
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'analytics', urls: url, options });
      if (jobs[0]) { startAnalytics(jobs[0], options); remember(jobs[0].id, 'analytics', options, jobs[0].url); }
    } catch (err) { toast(err.message); }
  });

  function startAnalytics(job, options) {
    const host = $('#a-results');
    const card = h('article', { class: 'card result' }, linkHeader(job.url));
    host.replaceChildren(card);
    lastAnalytics = null;
    watch(job, j => {
      if (!isFinal(j)) { updateProgress(card, j, () => cancelJob(j.id)); return; }
      if (j.status !== 'done') {
        card.replaceChildren(linkHeader(job.url), errorBox(j, {
          onRetry: async () => {
            try {
              const { jobs } = await api.post('/api/jobs', { type: 'analytics', urls: job.url, options });
              if (jobs[0]) { startAnalytics(jobs[0], options); remember(jobs[0].id, 'analytics', options, jobs[0].url); }
            } catch (err) { toast(err.message); }
          },
        }));
        return;
      }
      j.result.kind === 'profile' ? renderProfile(j.result) : renderPost(j.result);
    });
  }

  function sendTo(tab, urls) {
    if (!urls.length) { toast('Tick at least one post first'); return; }
    showTab(tab);
    const box = tab === 'transcripts' ? $('#t-urls') : $('#d-urls');
    box.value = urls.join('\n');
    (tab === 'transcripts' ? $('#transcript-form') : $('#download-form')).requestSubmit();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function tile(label, value, sub, title) {
    return h('div', { class: 'tile', title }, h('span', { class: 'label', text: label }), h('span', { class: 'value', text: value }), sub && h('span', { class: 'sub', text: sub }));
  }

  function renderPost(r) {
    const tiles = h('div', { class: 'metrics' }, (r.metrics || []).map(m => tile(m.label, fmt.value(m.value, m.type, true), m.hint, m.hint)));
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
        r.media && btn('Get transcript', () => sendTo('transcripts', [r.url]), 'btn small', 'text'),
        r.media && btn('Download', () => sendTo('download', [r.url]), 'btn small', 'download'),
        h('a', { class: 'btn small ghost', href: r.url, target: '_blank', rel: 'noopener noreferrer' }, icon('external'), 'Open')));
    $('#a-results').replaceChildren(card);
  }

  const METRIC_WORD = { views: 'views', likes: 'likes', score: 'upvotes' };
  function followersLabel(r) {
    if (r.profile.followers_label) return r.profile.followers_label;
    return r.platform === 'youtube' ? 'Subscribers' : 'Followers';
  }

  function renderProfile(r) {
    const p = r.profile, sm = r.summary, metric = r.metric, word = METRIC_WORD[metric] || metric;
    const state = { sort: r.items.some(it => it.timestamp) ? 'timestamp' : null, dir: -1, selected: new Set() };
    lastAnalytics = { result: r, state };

    const head = h('article', { class: 'card' },
      h('div', { class: 'profile-head' },
        img(p.avatar, 'avatar'),
        h('div', { class: 'who' },
          h('div', { class: 'meta' }, platformTag(r.platform, r.platform_name), h('span', { text: r.source })),
          h('h2', null, h('a', { href: p.url, target: '_blank', rel: 'noopener noreferrer', text: p.name || p.handle || 'Profile' })),
          (p.handle || p.subtitle) && h('div', { class: 'muted small', text: [p.handle, p.subtitle].filter(Boolean).join(' · ') }),
          p.description && h('div', { class: 'desc', text: p.description }))));

    const tiles = h('div', { class: 'tiles' },
      isNum(p.followers) && tile(followersLabel(r), fmt.compact(p.followers), isNum(p.online) ? `${fmt.compact(p.online)} online now` : null),
      isNum(p.total_views) && tile('Total channel views', fmt.compact(p.total_views)),
      isNum(p.total_likes) && tile('Total likes', fmt.compact(p.total_likes)),
      isNum(p.karma) && tile('Karma', fmt.compact(p.karma)),
      isNum(p.total_posts) && tile('Posts on account', fmt.compact(p.total_posts)),
      tile('Posts analyzed', fmt.int(sm.count), sm.first && sm.last ? `${fmt.date(sm.first)} – ${fmt.date(sm.last)}` : null),
      isNum(sm.average) && tile(`Average ${word}`, fmt.compact(sm.average), isNum(sm.median) ? `median ${fmt.compact(sm.median)}` : null),
      isNum(sm.avg_engagement) && tile('Average engagement', fmt.pct(sm.avg_engagement),
        sm.engagement_by === 'followers' ? 'likes + comments ÷ followers' : 'interactions ÷ views'),
      isNum(sm.uploads_per_week) && tile('Posts per week', sm.uploads_per_week >= 10 ? fmt.int(sm.uploads_per_week) : sm.uploads_per_week.toFixed(1)),
      isNum(sm.median) && tile('Outliers', fmt.int(sm.outliers), `posts with 2× the median ${word} or more`),
      (sm.best_hours || []).length ? tile('Best hours to post', sm.best_hours.map(b => String(b.hour).padStart(2, '0') + ':00').join(', '), 'UTC, by average upvotes') : null);

    const notes = (r.notes || []).length ? h('ul', { class: 'notes' }, r.notes.map(n => h('li', { text: n }))) : null;

    const chartHost = h('div', { class: 'chart' });
    const chartCard = r.items.some(it => isNum(it[metric])) ? h('article', { class: 'card chart-card' },
      h('div', { class: 'chart-head' },
        h('h2', { text: `${word[0].toUpperCase() + word.slice(1)} per post` }),
        h('span', { class: 'muted small', text: 'oldest → newest' }),
        h('div', { class: 'legend' },
          h('span', null, h('i', { class: 'sw', style: 'background:var(--accent)' }), '2× the median or more'),
          h('span', null, h('i', { class: 'sw', style: 'background:var(--bar-muted)' }), 'Other posts'),
          h('span', null, h('i', { class: 'ln' }), 'Median'))),
      chartHost) : null;

    const tableCard = h('article', { class: 'card table-card' });
    $('#a-results').replaceChildren(h('div', { class: 'panel' }, head, tiles, notes, chartCard, tableCard));
    if (chartCard) drawChart(chartHost, r.items, metric, sm.median, word);
    drawTable(tableCard, r, state);
  }

  function redrawChart() {
    if (!lastAnalytics) return;
    const host = $('#a-results .chart');
    if (host) drawChart(host, lastAnalytics.result.items, lastAnalytics.result.metric, lastAnalytics.result.summary.median, METRIC_WORD[lastAnalytics.result.metric] || lastAnalytics.result.metric);
  }
  let resizeTimer;
  window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(redrawChart, 150); });

  function niceTicks(max, count = 4) {
    if (!(max > 0)) return [0, 1];
    const raw = max / count;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const norm = raw / mag;
    const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10) * mag;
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
    const m = { t: 14, r: 84, b: 28, l: 52 };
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
      'aria-label': `${word} per post for ${n} posts, oldest to newest. Median ${fmt.int(median)}. Use the left and right arrow keys to read each post; the table below lists every value.`,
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
      const path = svgEl('path', { d: barPath(x, yt, bw, m.t + ph - yt, 4), class: median && v >= 2 * median ? 'b-out' : 'b-norm' });
      svg.append(path);
      return path;
    });
    if (median) {
      const my = Math.round(y(median)) + 0.5;
      svg.append(svgEl('line', { class: 'median', x1: m.l, x2: m.l + pw, y1: my, y2: my }));
      svg.append(svgEl('text', { x: m.l + pw + 8, y: my + 4 }, 'Median ' + fmt.compact(median)));
    }
    if (ordered[0].timestamp && ordered[n - 1].timestamp) {
      const approx = ordered.some(d => d.approx_date);
      svg.append(svgEl('text', { x: m.l, y: H - 8 }, (approx ? '≈ ' : '') + fmt.month(ordered[0].timestamp)));
      svg.append(svgEl('text', { x: m.l + pw, y: H - 8, 'text-anchor': 'end' }, (approx ? '≈ ' : '') + fmt.month(ordered[n - 1].timestamp)));
    } else {
      svg.append(svgEl('text', { x: m.l, y: H - 8 }, 'Older'));
      svg.append(svgEl('text', { x: m.l + pw, y: H - 8, 'text-anchor': 'end' }, 'Newer'));
    }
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
      if (e.key === 'Enter' && active >= 0) { window.open(ordered[active].url, '_blank', 'noopener'); return; }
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

  function drawTable(card, r, state) {
    const cols = r.columns;
    const count = h('span', { class: 'muted small' });
    const refreshCount = () => { count.textContent = state.selected.size ? `${state.selected.size} selected` : `${r.items.length} posts`; };
    const urlsSelected = () => [...state.selected].sort((a, b) => a - b).map(i => r.items[i].url).filter(Boolean);
    const tools = h('div', { class: 'table-tools' },
      h('h2', { text: 'All posts' }), count, h('span', { class: 'grow' }),
      isNum(r.summary.median) && btn('Select outliers', () => {
        state.selected = new Set(r.items.map((it, i) => ((it.outlier || 0) >= 2 ? i : -1)).filter(i => i >= 0));
        drawTable(card, r, state);
      }),
      btn('Select none', () => { state.selected.clear(); drawTable(card, r, state); }, 'btn small ghost'),
      r.platform !== 'reddit' || r.items.some(it => it.type === 'video') ? btn('Transcribe selected', () => sendTo('transcripts', urlsSelected()), 'btn small', 'text') : btn('Get selected posts as text', () => sendTo('transcripts', urlsSelected()), 'btn small', 'text'),
      btn('Download selected', () => sendTo('download', urlsSelected()), 'btn small', 'download'),
      btn('CSV', () => saveFile(safeName(r.profile.name || 'analytics') + '.csv', toCSV(r), 'text/csv'), 'btn small ghost', 'download'),
      btn('JSON', () => saveFile(safeName(r.profile.name || 'analytics') + '.json', JSON.stringify(r, null, 2), 'application/json'), 'btn small ghost', 'download'));

    const header = (label, key, numeric) => {
      if (!key) return h('th', { class: numeric ? 'n' : null, text: label });
      const arrow = state.sort === key ? (state.dir > 0 ? '▲' : '▼') : '';
      return h('th', {
        class: 'sortable' + (numeric ? ' n' : ''), tabindex: 0, 'aria-sort': state.sort === key ? (state.dir > 0 ? 'ascending' : 'descending') : 'none',
        onclick: () => { state.dir = state.sort === key ? -state.dir : -1; state.sort = key; drawTable(card, r, state); },
        onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.currentTarget.click(); } },
      }, label, ' ', h('span', { class: 'arrow', text: arrow }));
    };
    const allBox = h('input', { type: 'checkbox', 'aria-label': 'Select all' });
    allBox.checked = state.selected.size === r.items.length && r.items.length > 0;
    allBox.addEventListener('change', () => {
      state.selected = allBox.checked ? new Set(r.items.map((_, i) => i)) : new Set();
      drawTable(card, r, state);
    });
    const thead = h('thead', null, h('tr', null,
      h('th', null, allBox), h('th', null), header('Post', 'title', false), header('Date', 'timestamp', false),
      cols.map(c => header(c.label, c.key, true))));
    const tbody = h('tbody');
    for (const i of sortedItems(r, state)) {
      const it = r.items[i];
      const box = h('input', { type: 'checkbox', 'aria-label': 'Select post' });
      box.checked = state.selected.has(i);
      box.addEventListener('change', () => { box.checked ? state.selected.add(i) : state.selected.delete(i); refreshCount(); allBox.checked = state.selected.size === r.items.length; });
      tbody.append(h('tr', null,
        h('td', null, box),
        h('td', null, img(it.thumbnail, 'row-thumb')),
        h('td', { class: 'title-cell' }, h('a', { href: it.url, target: '_blank', rel: 'noopener noreferrer', title: it.title || '' },
          it.type && h('span', { class: 'type', text: it.type }), it.title || '(no caption)')),
        h('td', { class: 'num' + (it.approx_date ? ' approx' : ''), style: 'white-space:nowrap', text: fmt.date(it.timestamp, it.approx_date) }),
        cols.map(c => {
          const v = it[c.key];
          if (c.type === 'x') {
            const hi = isNum(v) && v >= 2;
            return h('td', { class: 'n' }, h('span', { class: 'out' + (hi ? ' hi' : '') }, hi && h('i', { title: '2× the median or more' }), fmt.x(v)));
          }
          return h('td', { class: 'n', text: fmt.value(v, c.type) });
        })));
    }
    card.replaceChildren(tools, r.items.length
      ? h('div', { class: 'table-wrap' }, h('table', { class: 'data' }, thead, tbody))
      : h('div', { class: 'empty', text: 'No posts to show.' }));
    refreshCount();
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
  const KEY_FIELDS = { groq_api_key: '#s-groq-key', openai_api_key: '#s-openai-key', youtube_api_key: '#s-youtube-key' };
  const KEY_PLACEHOLDERS = { groq_api_key: 'Groq API key (gsk_…)', openai_api_key: 'OpenAI API key (sk-…)', youtube_api_key: 'YouTube Data API key (AIza…)' };

  function fillSettings(s) {
    SETTINGS = s;
    $('#s-download-dir').value = s.download_dir || '';
    for (const r of $$('input[name="engine"]')) r.checked = r.value === s.transcribe_engine;
    $('#s-model').value = s.whisper_model;
    for (const [key, sel] of Object.entries(KEY_FIELDS)) {
      const input = $(sel);
      input.value = '';
      input.placeholder = s[key + '_set'] ? `Saved (${s[key + '_hint']}). Paste a new key to replace it.` : KEY_PLACEHOLDERS[key];
      const clear = $(`[data-clear="${key}"]`);
      if (clear) clear.hidden = !s[key + '_set'];
    }
    $('#s-browser').value = s.cookies_browser || '';
    $('#s-cookie-state').textContent = s.cookies_file ? 'A cookies.txt file is saved (it is used instead of the browser setting).' : 'No cookies.txt file saved.';
    $('#s-cookie-remove').hidden = !s.cookies_file;
    if (!$('#s-lang').options.length) for (const o of $('#t-lang').options) $('#s-lang').append(new Option(o.text, o.value));
    $('#s-lang').value = s.transcript_language || 'en';
    $('#s-proxy').value = s.proxy || '';
    engineRows();
  }

  function engineRows() {
    const engine = ($('input[name="engine"]:checked') || {}).value || 'local';
    $('#s-model-row').hidden = engine !== 'local';
    $('#s-groq-row').hidden = engine !== 'groq';
    $('#s-openai-row').hidden = engine !== 'openai';
  }
  $$('input[name="engine"]').forEach(r => r.addEventListener('change', engineRows));

  async function loadSettings() {
    try { fillSettings(await api.get('/api/settings')); } catch (err) { toast(err.message); }
    loadStatusList();
  }

  async function loadStatusList() {
    await loadStatus();
    if (!STATUS) return;
    const row = (label, ok, text) => [h('dt', { text: label }), h('dd', { class: ok === true ? 'badge-ok' : ok === false ? 'badge-warn' : null }, ok === true ? icon('check') : ok === false ? icon('alert') : null, text)];
    $('#s-status').replaceChildren(...[
      row('App version', null, STATUS.version),
      row('Video engine (yt-dlp)', true, STATUS.ytdlp),
      row('Video converter (ffmpeg)', STATUS.ffmpeg, STATUS.ffmpeg ? 'Installed' : 'Missing: run the Start file again'),
      row('YouTube helper (Deno)', STATUS.js_runtime, STATUS.js_runtime ? 'Installed' : 'Missing: some YouTube downloads may fail'),
      row('AI transcriber', STATUS.local_ai, STATUS.local_ai ? 'Installed' : 'Not installed: use Groq/OpenAI, or run the Start file again'),
      row('AI model', STATUS.model_cached ? true : null, STATUS.model_cached ? 'Downloaded' : 'Downloads automatically the first time it is needed'),
      row('Python', null, STATUS.python),
    ].flat());
  }

  $('#s-save').addEventListener('click', async () => {
    const body = {
      download_dir: $('#s-download-dir').value,
      transcribe_engine: ($('input[name="engine"]:checked') || {}).value || 'local',
      whisper_model: $('#s-model').value,
      cookies_browser: $('#s-browser').value,
      transcript_language: $('#s-lang').value,
      proxy: $('#s-proxy').value,
    };
    for (const [key, sel] of Object.entries(KEY_FIELDS)) if ($(sel).value.trim()) body[key] = $(sel).value.trim();
    try {
      fillSettings(await api.post('/api/settings', body));
      $('#t-lang').value = SETTINGS.transcript_language;
      $('#s-saved').textContent = 'Saved.';
      setTimeout(() => { $('#s-saved').textContent = ''; }, 2500);
      toast('Settings saved');
      loadStatusList();
    } catch (err) { toast(err.message); }
  });
  $$('[data-clear]').forEach(b => b.addEventListener('click', async () => {
    try { fillSettings(await api.post('/api/settings', { [b.dataset.clear]: '' })); toast('Key removed'); }
    catch (err) { toast(err.message); }
  }));
  $('#s-open-folder').addEventListener('click', () => openFolder());
  $('#s-cookie-upload').addEventListener('click', () => $('#s-cookie-file').click());
  $('#s-cookie-file').addEventListener('change', async e => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    const form = new FormData();
    form.append('file', file);
    try { fillSettings(await api.upload('/api/cookies', form)); toast('cookies.txt saved'); }
    catch (err) { toast(err.message); }
  });
  $('#s-cookie-remove').addEventListener('click', async () => {
    try { fillSettings(await api.del('/api/cookies')); toast('cookies.txt removed'); }
    catch (err) { toast(err.message); }
  });

  // ------------------------------------------------------------------ start up
  async function restore() {
    const list = remembered();
    if (!list.length) return;
    let jobs = [];
    try { ({ jobs } = await api.get('/api/jobs?ids=' + list.map(x => x.id).join(','))); } catch { return; }
    const byId = new Map(jobs.map(j => [j.id, j]));
    const kept = [];
    for (const item of list) {
      const job = byId.get(item.id);
      if (!job) continue;
      kept.push(item);
      if (item.kind === 'transcript') addTranscriptCard(job, item.options);
      else if (item.kind === 'download') addDownloadCard(job, item.options);
      else if (item.kind === 'analytics') { $('#a-url').value = job.url; startAnalytics(job, item.options); }
    }
    sessionStorage.setItem(STORE, JSON.stringify(kept));
  }

  (async function init() {
    showTab(localStorage.getItem('social-toolkit-tab') || 'transcripts');
    await loadStatus();
    try {
      const s = await api.get('/api/settings');
      SETTINGS = s;
      if ([...$('#t-lang').options].some(o => o.value === s.transcript_language)) $('#t-lang').value = s.transcript_language;
    } catch { /* shown by the status pill */ }
    restore();
  })();
})();
