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

  function toast(msg, ms = 2400) {
    const t = $('#toast');
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.remove('show'), ms);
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
  const watched = new Map(); // job id -> { cb, job: the last state seen }
  const isFinal = j => ['done', 'error', 'cancelled'].includes(j.status);
  const MAX_LINKS = 50; // links per request (server.py MAX_URLS)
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
        }
        // Only ids this answer was asked about; jobs added while it was on its way are checked next time.
        for (const id of asked) {
          const w = watched.get(id);
          if (seen.has(id) || !w) continue;
          watched.delete(id);
          // Keep the link and file, so the card still says what failed and "Try again" can run it.
          w.cb({ ...w.job, status: 'error', result: null, error: 'This task was lost because the app was restarted.', hint: 'Run it again.' });
        }
      }
    } catch { setOnline(false); }
    finally { polling = false; }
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
  function makeUploader(prefix, { videoOnly = false, max = 50 } = {}) {
    const input = $(`#${prefix}-file`), zone = $(`#${prefix}-drop`), list = $(`#${prefix}-chosen`);
    const form = zone.closest('form');
    const items = [];
    let active = null;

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
        if (items.length >= max) { toast(`Up to ${max} files at a time`); break; }
        const item = { file, id: null, state: 'waiting', error: '', loaded: 0, xhr: null };
        item.row = h('div', { class: 'file upload-row' });
        items.push(item);
        list.append(item.row);
        draw(item);
      }
      if (skipped.length) toast(`${skipped.length === 1 ? skipped[0] + ' is' : skipped.length + ' files are'} not ${videoOnly ? 'a video' : 'audio or video'}`);
      next();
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
      items.splice(i, 1);
      item.row.remove();
      if (item.xhr) { const x = item.xhr; item.xhr = null; x.abort(); }
      if (active === item) { active = null; next(); }
      if (item.id) api.del('/api/upload/' + item.id).catch(() => {});
    }

    return {
      busy: () => items.some(i => i.state === 'waiting' || i.state === 'uploading'),
      ready: () => items.filter(i => i.state === 'ready').map(i => ({ id: i.id, name: i.file.name })),
      count: () => items.length,
      // After the jobs are made the saved files belong to them, so only the list is cleared here.
      clear() {
        for (const item of items.filter(i => i.state === 'ready' || i.state === 'error')) {
          items.splice(items.indexOf(item), 1);
          item.row.remove();
        }
      },
    };
  }
  // A failed or cancelled job keeps its uploaded file so it can be tried again; removing its card deletes it.
  const dropUpload = job => { if (job.upload_id && job.status !== 'done') api.del('/api/upload/' + job.upload_id).catch(() => {}); };

  // ------------------------------------------------------------------ tabs & status
  // keyFor: the AI whose key row Settings should show (from the Describe tab's note).
  function showTab(name, keyFor = null) {
    for (const b of $$('.tabs button')) b.setAttribute('aria-selected', String(b.dataset.tab === name));
    for (const p of $$('main > .panel')) p.hidden = p.id !== 'tab-' + name;
    localStorage.setItem('social-toolkit-tab', name);
    if (name === 'analytics' && lastAnalytics) requestAnimationFrame(() => redrawChart());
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

  let STATUS = null;
  let online = true;
  async function loadStatus() {
    try {
      STATUS = await api.get('/api/status');
      online = true;
      $('#d-folder').textContent = STATUS.download_dir;
      const warnings = [];
      if (STATUS.folder_ok === false) warnings.push("Download folder can't be used");
      if (!STATUS.ffmpeg) warnings.push('Video converter missing');
      if (STATUS.engine === 'local' && !STATUS.local_ai) warnings.push('AI transcriber not installed');
      const pill = $('#status-pill');
      pill.classList.toggle('warn', warnings.length > 0);
      $('.label', pill).textContent = warnings[0] || 'Ready';
      pill.title = warnings.length ? warnings.join('\n') + '\nSee Settings for details.' : `Ready · yt-dlp ${STATUS.ytdlp}`;
      browserOptions();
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

  const tUploader = makeUploader('t', { max: 50 });
  $('#transcript-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('#t-urls').value.trim();
    if (tUploader.busy()) { toast('Wait for the files to finish uploading'); return; }
    const files = tUploader.ready();
    if (!text && !files.length) { toast('Paste a link or choose a file'); $('#t-urls').focus(); return; }
    const options = {
      language: $('#t-lang').value,
      translate: $('#t-translate').checked,
      force_ai: $('#t-force-ai').checked,
      reddit_comments: Number($('#t-reddit').value),
    };
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'transcript', urls: text, uploads: files.map(f => f.id), options });
      $('#t-urls').value = '';
      tUploader.clear();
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

  function removeTranscript(entry, keepUpload = false) {
    if (!keepUpload) dropUpload(entry.job);
    tCards.delete(entry.job.id);
    forget(entry.job.id);
    entry.card.remove();
    $('#t-head').hidden = tCards.size === 0;
  }

  // The old card stays until the new job exists, so a failed retry doesn't lose the link.
  async function retryTranscript(entry) {
    if (entry.retrying) return;
    entry.retrying = true;
    try {
      const target = entry.job.upload_id ? { uploads: [entry.job.upload_id] } : { urls: entry.job.url };
      const { jobs } = await api.post('/api/jobs', { type: 'transcript', ...target, options: entry.options });
      removeTranscript(entry, true);
      jobs.forEach(j => { addTranscriptCard(j, entry.options); remember(j.id, 'transcript', entry.options, j.url); });
    } catch (err) { toast(err.message); }
    finally { entry.retrying = false; }
  }

  function renderTranscript(entry) {
    const { card, job } = entry;
    if (!isFinal(job)) {
      if (card.dataset.state !== 'running') { card.replaceChildren(linkHeader(job.url, !!job.upload_id)); card.dataset.state = 'running'; }
      updateProgress(card, job, () => cancelJob(job.id));
      return;
    }
    card.dataset.state = job.status;
    if (job.status !== 'done') {
      card.replaceChildren(linkHeader(job.url, !!job.upload_id), errorBox(job, { onRetry: () => retryTranscript(entry), onRemove: () => removeTranscript(entry) }));
      return;
    }
    entry.result = job.result;
    drawTranscript(entry);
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
    return [r.title, r.url, bits.join(' · '), `Source: ${r.source}`].filter(Boolean).join('\n');
  }

  function drawTranscript(entry) {
    const r = entry.result;
    const st = r.stats || {};
    const tall = r.platform === 'tiktok' || r.platform === 'instagram' || /\/shorts\//.test(r.url || '');
    const body = h('div', { class: 'transcript', tabindex: '0' });
    const fillBody = () => {
      body.replaceChildren();
      if (!entry.showTs || !(r.segments || []).length) { body.textContent = r.text || '(empty)'; return; }
      const thread = threadText(r);
      if (thread) body.append(`${thread}\n\n${VIDEO_DIVIDER}\n\n`);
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
      r.url && h('a', { class: 'btn small ghost', href: r.url, target: '_blank', rel: 'noopener noreferrer' }, icon('external'), 'Open'),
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
        h('h3', null, r.url ? h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', text: r.title }) : r.title),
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
    if (entry.retrying) return;
    entry.retrying = true;
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'download', urls: entry.job.url, options: entry.options });
      removeDownload(entry);
      jobs.forEach(j => { addDownloadCard(j, entry.options); remember(j.id, 'download', entry.options, j.url); });
    } catch (err) { toast(err.message); }
    finally { entry.retrying = false; }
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
      (r.notes || []).length ? h('ul', { class: 'notes' }, r.notes.map(n => h('li', { text: n }))) : null,
      h('div', { class: 'toolbar' }, h('span', { class: 'grow' }), btn('Remove from list', () => removeDownload(entry), 'btn small ghost')));
    $$('.meta svg', card).forEach(s => s.classList.add('ok-icon'));
  }
  $('#d-clear').addEventListener('click', () => { for (const e of [...dCards.values()]) if (isFinal(e.job)) removeDownload(e); });
  $('#d-open-folder').addEventListener('click', () => openFolder());

  // ------------------------------------------------------------------ describe a video
  const vCards = new Map();
  const vUploader = makeUploader('v', { videoOnly: true, max: 10 });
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

  function aiNote() {
    const note = $('#v-ai-note');
    const p = $('#v-provider').value;
    const s = SETTINGS || {};
    const goSettings = h('a', { href: '#', onclick: e => { e.preventDefault(); openKeySettings(p); } }, 'Open Settings');
    note.classList.remove('warn');
    let parts;
    if (p === 'claude') {
      const model = s.claude_model || 'claude-opus-5-5';
      // A sign-in with ant auth login, or ANTHROPIC_API_KEY, works without a saved key.
      if (!s.anthropic_api_key_set && !(STATUS && STATUS.claude_ready)) { note.classList.add('warn'); parts = ['Add a Claude API key first (or sign in with Anthropic\'s ant auth login tool). ', goSettings]; }
      else {
        const share = CLAUDE_PRICE_SHARE[model] ?? 1;
        parts = [`${CLAUDE_NAMES[model] || model}. Rough cost at Standard detail: about ${money(0.3 * share)} for a 1-minute Short and ${money(1 * share)} for a 10-minute video. `
          + 'High sends up to 2× the frames and Maximum up to 4×. The exact cost is shown when it finishes.'];
      }
    } else if (p === 'gemini') {
      parts = s.gemini_api_key_set
        ? [`Gemini (${s.gemini_model || 'default model'}). On the free tier, long videos wait between parts when Google asks the app to slow down.`]
        : ['Add a Gemini API key first. ', goSettings];
      if (!s.gemini_api_key_set) note.classList.add('warn');
    } else if (p === 'openai') {
      parts = s.openai_api_key_set
        ? [`OpenAI (${s.openai_vision_model || 'default model'}). Paid per use from your OpenAI account.`]
        : ['Add an OpenAI API key first. ', goSettings];
      if (!s.openai_api_key_set) note.classList.add('warn');
    } else if (p === 'ollama') {
      parts = [`Ollama on this computer (${s.ollama_model || 'qwen3-vl'}). Free and private; Ollama must be running with that model downloaded. Slow without a strong graphics card.`];
    } else {
      parts = ['No AI: you get the frames on a timeline with the transcript, but nothing written about them.'];
    }
    note.replaceChildren(...parts);
  }
  $('#v-provider').addEventListener('change', aiNote);

  $('#describe-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('#v-urls').value.trim();
    if (vUploader.busy()) { toast('Wait for the files to finish uploading'); return; }
    const files = vUploader.ready();
    if (!text && !files.length) { toast('Paste a link or choose a video file'); $('#v-urls').focus(); return; }
    const options = {
      detail: $('#v-detail').value,
      provider: $('#v-provider').value,
      language: $('#v-language').value.trim() || 'English',
      force_ai: $('#v-force-ai').checked,
    };
    try {
      const { jobs } = await api.post('/api/jobs', { type: 'describe', urls: text, uploads: files.map(f => f.id), options });
      $('#v-urls').value = '';
      vUploader.clear();
      for (const job of jobs.slice().reverse()) { addDescribeCard(job, options); remember(job.id, 'describe', options, job.url); }
    } catch (err) { toast(err.message); }
  });

  function addDescribeCard(job, options, atEnd = false) {
    const card = h('article', { class: 'card result describe' });
    const entry = { card, job, options, result: null };
    vCards.set(job.id, entry);
    atEnd ? $('#v-results').append(card) : $('#v-results').prepend(card);
    $('#v-head').hidden = false;
    watch(job, j => { entry.job = j; renderDescribe(entry); });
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
      const { jobs } = await api.post('/api/jobs', { type: 'describe', ...target, options: entry.options });
      removeDescribe(entry, true);
      jobs.forEach(j => { addDescribeCard(j, entry.options); remember(j.id, 'describe', entry.options, j.url); });
    } catch (err) { toast(err.message); }
    finally { entry.retrying = false; }
  }

  function renderDescribe(entry) {
    const { card, job } = entry;
    if (!isFinal(job)) {
      if (card.dataset.state !== 'running') { card.replaceChildren(linkHeader(job.url, !!job.upload_id)); card.dataset.state = 'running'; }
      updateProgress(card, job, () => cancelJob(job.id));
      return;
    }
    card.dataset.state = job.status;
    if (job.status !== 'done') {
      card.replaceChildren(linkHeader(job.url, !!job.upload_id), errorBox(job, { onRetry: () => retryDescribe(entry), onRemove: () => removeDescribe(entry) }));
      return;
    }
    entry.result = job.result;
    drawDescription(entry);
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
    try { await copyText(await text); } catch { toast("Couldn't read the saved file. Was it moved or deleted?"); }
  }

  function drawDescription(entry) {
    const r = entry.result;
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
    const notes = (r.notes || []).length ? h('ul', { class: 'notes' }, r.notes.map(n => h('li', { text: n }))) : null;
    const dl = (f, label, title) => f && f.url && h('a', { class: 'btn small ghost', href: f.url + '?download=1', download: f.name, title }, icon('download'), label);
    const toolbar = h('div', { class: 'toolbar' },
      files.txt && btn('Copy all', () => copyFile(files.txt.url), 'btn small', 'copy'),
      h('span', { class: 'grow' }),
      dl(files.csv, 'Shot list (spreadsheet)', 'One row per moment. Opens in Excel or Google Sheets.'),
      dl(files.av, 'A/V script', "What's seen beside what's heard, as a page to open, print, or copy into Google Docs or Word."),
      dl(files.txt, '.txt'), dl(files.md, '.md'), dl(files.srt, '.srt'), dl(files.json, '.json'),
      files.txt && btn('Show in folder', () => openFolder(files.txt.path), 'btn small ghost', 'folder'),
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
      target.scrollIntoView({ behavior: 'smooth', block: 'center' });
      target.classList.remove('flash');
      void target.offsetWidth;
      target.classList.add('flash');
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
      summary = h('details', { class: 'section summary-box', open: true },
        h('summary', null, h('span', { text: 'Summary' })),
        s.overview && h('p', { class: 'overview', text: s.overview }),
        h('div', { class: 'sum-grid' },
          block('Hook (first seconds)', s.hook),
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

    // ---- full transcript
    const transcript = segs.length ? h('details', { class: 'section' },
      h('summary', null, h('span', { text: `Transcript: ${segs.length} lines` })),
      h('div', { class: 'transcript', tabindex: '0' }, segs.map(sg => [timeLink(sg.start, `[${vClock(sg.start)}]`), sg.text + '\n']).flat())) : null;

    entry.card.replaceChildren(...[top, notes, toolbar, summary, pacing, bRoll, items, sounds, onScreen, timeline, transcript].filter(Boolean));
  }

  $('#v-clear').addEventListener('click', () => { for (const e of [...vCards.values()]) if (isFinal(e.job)) removeDescribe(e); });

  // ------------------------------------------------------------------ analytics
  let lastAnalytics = null; // { result, state }
  let currentAnalyticsId = null; // only this job may draw into the results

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
    // A newer analysis replaces the one still running, which would otherwise draw over it when it ends.
    const previous = currentAnalyticsId;
    if (previous && previous !== job.id && watched.has(previous)) {
      watched.delete(previous);
      api.post(`/api/jobs/${previous}/cancel`).catch(() => {});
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
      j.result.kind === 'profile' ? renderProfile(j.result, options) : renderPost(j.result);
    });
  }

  function sendTo(tab, urls) {
    if (!urls.length) { toast('Tick at least one post first'); return; }
    if (urls.length > MAX_LINKS) { toast(`Select up to ${MAX_LINKS} posts at a time (you selected ${urls.length}).`); return; }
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

  function renderProfile(r, options = {}) {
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
      isNum(sm.average) && tile(`Average ${word}`, fmt.small(sm.average), isNum(sm.median) ? `median ${fmt.small(sm.median)}` : null),
      isNum(sm.avg_engagement) && tile('Average engagement', fmt.pct(sm.avg_engagement),
        sm.engagement_by === 'followers' ? 'likes + comments ÷ followers' : 'interactions ÷ views'),
      isNum(sm.uploads_per_week) && tile('Posts per week', sm.uploads_per_week >= 10 ? fmt.int(sm.uploads_per_week) : sm.uploads_per_week.toFixed(1),
        sm.pinned ? `not counting ${sm.pinned} pinned` : null),
      isNum(sm.median) && tile('Outliers', fmt.int(sm.outliers), `posts with 2× the median ${word} or more`),
      (sm.best_hours || []).length ? tile('Best hours to post', sm.best_hours.map(b => String(b.hour).padStart(2, '0') + ':00').join(', '), 'UTC, by average upvotes') : null);

    let noteList = [...(r.notes || [])];
    // Deep scan opens at most deep_limit videos; say so, or the blank rows look like a failed scan.
    const deepLimit = Number(options.deep_limit) || 0;
    const deepRan = options.deep && r.platform === 'youtube' && /deep scan/i.test(r.source || '');
    if (deepRan) noteList = noteList.map(n => n.replace(/\s*Deep scan or a YouTube API key gives exact dates\.?/, '')); // it just ran
    if (deepRan && deepLimit && r.items.length > deepLimit) {
      const which = /^playlist/i.test(p.subtitle || '') ? 'first' : 'newest'; // a playlist keeps its own order
      noteList.unshift(`Deep scan opened the ${which} ${fmt.int(deepLimit)} of ${fmt.int(r.items.length)} videos. The others have no likes or comments, and their dates are approximate.`);
    }
    const notes = noteList.length ? h('ul', { class: 'notes' }, noteList.map(n => h('li', { text: n }))) : null;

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
      const path = svgEl('path', { d: barPath(x, yt, bw, m.t + ph - yt, 4), class: median && v >= 2 * median ? 'b-out' : 'b-norm' });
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
    // The redraw replaces every control, so remember which one had focus and focus its new copy after.
    const focused = card.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    const cols = r.columns;
    const count = h('span', { class: 'muted small' });
    const refreshCount = () => { count.textContent = state.selected.size ? `${state.selected.size} selected` : `${r.items.length} posts`; };
    const urlsSelected = () => [...state.selected].sort((a, b) => a - b).map(i => r.items[i].url).filter(Boolean);
    const tools = h('div', { class: 'table-tools' },
      h('h2', { text: 'All posts' }), count, h('span', { class: 'grow' }),
      isNum(r.summary.median) && btn('Select outliers', () => {
        state.selected = new Set(r.items.map((it, i) => ((it.outlier || 0) >= 2 ? i : -1)).filter(i => i >= 0));
        drawTable(card, r, state);
      }, 'btn small', null, { 'data-focus': 'outliers' }),
      btn('Select none', () => { state.selected.clear(); drawTable(card, r, state); }, 'btn small ghost', null, { 'data-focus': 'none' }),
      r.platform !== 'reddit' || r.items.some(it => it.type === 'video') ? btn('Transcribe selected', () => sendTo('transcripts', urlsSelected()), 'btn small', 'text') : btn('Get selected posts as text', () => sendTo('transcripts', urlsSelected()), 'btn small', 'text'),
      btn('Download selected', () => sendTo('download', urlsSelected()), 'btn small', 'download'),
      btn('CSV', () => saveFile(safeName(r.profile.name || 'analytics') + '.csv', toCSV(r), 'text/csv'), 'btn small ghost', 'download'),
      btn('JSON', () => saveFile(safeName(r.profile.name || 'analytics') + '.json', JSON.stringify(r, null, 2), 'application/json'), 'btn small ghost', 'download'));

    const header = (label, key, numeric) => {
      if (!key) return h('th', { class: numeric ? 'n' : null, text: label });
      const arrow = state.sort === key ? (state.dir > 0 ? '▲' : '▼') : '';
      return h('th', {
        class: 'sortable' + (numeric ? ' n' : ''), tabindex: 0, 'data-focus': 'sort-' + key,
        'aria-sort': state.sort === key ? (state.dir > 0 ? 'ascending' : 'descending') : 'none',
        onclick: () => { state.dir = state.sort === key ? -state.dir : -1; state.sort = key; drawTable(card, r, state); },
        onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.currentTarget.click(); } },
      }, label, ' ', h('span', { class: 'arrow', text: arrow }));
    };
    const allBox = h('input', { type: 'checkbox', 'aria-label': 'Select all', 'data-focus': 'all' });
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
        })));
    }
    card.replaceChildren(tools, r.items.length
      ? h('div', { class: 'table-wrap' }, h('table', { class: 'data' }, thead, tbody))
      : h('div', { class: 'empty', text: 'No posts to show.' }));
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
  // Each saved key and the input(s) for it (the OpenAI key is used for transcripts and descriptions).
  const KEY_FIELDS = {
    groq_api_key: ['#s-groq-key'], openai_api_key: ['#s-openai-key', '#s-openai-key-v'], youtube_api_key: ['#s-youtube-key'],
    anthropic_api_key: ['#s-anthropic-key'], gemini_api_key: ['#s-gemini-key'],
  };
  const KEY_PLACEHOLDERS = {
    groq_api_key: 'Groq API key (gsk_…)', openai_api_key: 'OpenAI API key (sk-…)', youtube_api_key: 'YouTube Data API key (AIza…)',
    anthropic_api_key: 'Claude API key (sk-ant-…)', gemini_api_key: 'Gemini API key (AQ.… or AIza…)',
  };

  let settingsDirty = false; // the form has edits that aren't saved yet

  function fillKey(s, key) {
    for (const sel of KEY_FIELDS[key]) {
      const input = $(sel);
      input.value = '';
      input.placeholder = s[key + '_set'] ? `Saved (${s[key + '_hint']}). Paste a new key to replace it.` : KEY_PLACEHOLDERS[key];
    }
    for (const clear of $$(`[data-clear="${key}"]`)) clear.hidden = !s[key + '_set'];
  }

  function fillCookies(s) {
    $('#s-cookie-state').textContent = s.cookies_file ? 'A cookies.txt file is saved (it is used instead of the browser setting).' : 'No cookies.txt file saved.';
    $('#s-cookie-remove').hidden = !s.cookies_file;
  }

  // Windows locks away Chrome's, Edge's and Brave's logins (since 2024), so there they are shown but can't be
  // picked, and Firefox moves up. Safari only exists on a Mac. An older app version doesn't say its system.
  function browserOptions() {
    const select = $('#s-browser');
    const platform = STATUS && typeof STATUS.platform === 'string' ? STATUS.platform : null;
    for (const o of select.options) {
      if (o.dataset.label == null) o.dataset.label = o.text;
      const locked = platform === 'win32' && ['chrome', 'edge', 'brave'].includes(o.value);
      o.disabled = locked;
      o.text = o.dataset.label + (locked ? ' (not on Windows)' : '');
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
  // The notes under the menu follow the browser picked there.
  function browserNotes() {
    const value = $('#s-browser').value, platform = STATUS && STATUS.platform;
    // The Windows note is only for Windows (an older app version doesn't say its system, so there it stays).
    $('#s-windows-note').hidden = !!platform && platform !== 'win32';
    $('#s-windows-note').classList.toggle('bad-note', platform === 'win32' && ['chrome', 'edge', 'brave'].includes(value));
    $('#s-safari-note').hidden = !(platform === 'darwin' && value === 'safari');
  }
  $('#s-browser').addEventListener('change', () => { browserNotes(); showLogin(null); });

  // What "Check login" found: one sentence, then (in red) what's wrong and what to do. null hides it.
  function showLogin(report, error = '') {
    const summary = report && typeof report.summary === 'string' ? report.summary : '';
    const problem = error || (report && typeof report.problem === 'string' ? report.problem : '');
    $('#s-cookie-summary').textContent = summary;
    $('#s-cookie-summary').hidden = !summary;
    $('#s-cookie-problem').textContent = problem;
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
      // The browser picked here is saved first, so the check reads that one.
      SETTINGS = await api.post('/api/settings', { cookies_browser: $('#s-browser').value });
      showLogin(await api.post('/api/cookies/check'));
    } catch (err) {
      showLogin(null, /^not found$/i.test(err.message) ? "Couldn't check the login. " + OLD_SERVER : err.message);
    } finally { checkingLogin = false; button.removeAttribute('aria-disabled'); }
  });

  function fillSettings(s) {
    SETTINGS = s;
    $('#s-download-dir').value = s.download_dir || '';
    for (const r of $$('input[name="engine"]')) r.checked = r.value === s.transcribe_engine;
    $('#s-model').value = s.whisper_model;
    for (const key of Object.keys(KEY_FIELDS)) fillKey(s, key);
    for (const r of $$('input[name="vprovider"]')) r.checked = r.value === s.describe_provider;
    $('#s-claude-model').value = s.claude_model || 'claude-opus-5-5';
    $('#s-gemini-model').value = s.gemini_model || '';
    $('#s-gemini-listen').checked = s.gemini_listen !== false; // on unless turned off (older versions don't send it)
    $('#s-openai-model').value = s.openai_vision_model || '';
    $('#s-ollama-url').value = s.ollama_url || '';
    $('#s-ollama-model').value = s.ollama_model || '';
    $('#s-describe-lang').value = s.describe_language || 'English';
    $('#s-browser').value = s.cookies_browser || '';
    browserOptions();
    fillCookies(s);
    if (!$('#s-lang').options.length) for (const o of $('#t-lang').options) $('#s-lang').append(new Option(o.text, o.value));
    $('#s-lang').value = s.transcript_language || 'en';
    $('#s-proxy').value = s.proxy || '';
    engineRows();
    describeRows();
    aiNote();
    settingsDirty = false;
  }
  for (const type of ['input', 'change']) {
    $('#tab-settings').addEventListener(type, e => { if (e.target.id !== 's-cookie-file') settingsDirty = true; });
  }

  // The AI picked in the Describe tab when its note sent the user here: its key row shows too, without changing
  // the saved default AI. Cleared when the user picks an AI here, or comes back to Settings with nothing unsaved.
  let keyRowFor = null;
  const KEY_INPUT = { claude: '#s-anthropic-key', gemini: '#s-gemini-key', openai: '#s-openai-key-v' };

  function describeRows() {
    const p = ($('input[name="vprovider"]:checked') || {}).value || 'claude';
    const shown = name => p === name || keyRowFor === name;
    $('#s-claude-row').hidden = !shown('claude');
    $('#s-gemini-row').hidden = !shown('gemini');
    $('#s-openai-v-row').hidden = !shown('openai');
    $('#s-ollama-row').hidden = p !== 'ollama';
    if (p === 'ollama') loadOllamaModels();
  }
  $$('input[name="vprovider"]').forEach(r => r.addEventListener('change', () => { keyRowFor = null; describeRows(); }));

  async function openKeySettings(provider) {
    await showTab('settings', provider); // the form is filled first, so nothing moves after the scroll
    const input = $(KEY_INPUT[provider] || '#s-describe');
    $('#s-describe').scrollIntoView({ block: 'start' }); // html's scroll-padding-top keeps it below the top bar
    if (input.getBoundingClientRect().bottom > window.innerHeight) input.scrollIntoView({ block: 'center' }); // phones
    input.focus({ preventScroll: true });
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
  $$('input[name="engine"]').forEach(r => r.addEventListener('change', engineRows));

  async function loadSettings(keyFor = null) {
    if (keyFor || !settingsDirty) keyRowFor = keyFor;
    // Coming back to the tab must not wipe edits that haven't been saved yet.
    if (!settingsDirty) {
      try { fillSettings(await api.get('/api/settings')); } catch (err) { toast(err.message); }
    } else describeRows();
    loadStatusList();
  }

  async function loadStatusList() {
    await loadStatus();
    if (!STATUS) return;
    const row = (label, ok, text) => [h('dt', { text: label }), h('dd', { class: ok === true ? 'badge-ok' : ok === false ? 'badge-warn' : null }, ok === true ? icon('check') : ok === false ? icon('alert') : null, text)];
    $('#s-status').replaceChildren(...[
      row('App version', null, STATUS.version),
      STATUS.folder_ok === false ? row('Download folder', false, STATUS.folder_problem === 'mac_privacy'
        ? 'macOS is blocking the app from saving in this folder. Open System Settings > Privacy & Security > Files and Folders > Terminal (or the app you started Social Toolkit from) and turn on the folder you picked (Downloads Folder, Desktop Folder or Documents Folder), or choose another folder above.'
        : "Can't be used. Is the drive connected? Or choose another folder above.") : [],
      row('Video engine (yt-dlp)', true, STATUS.ytdlp && STATUS.ytdlp + (/dev/.test(STATUS.ytdlp) ? ' (nightly build)' : '')),
      row('Video converter (ffmpeg)', STATUS.ffmpeg, STATUS.ffmpeg ? 'Installed' : 'Missing: run the Start file again'),
      row('YouTube helper', STATUS.js_runtime, STATUS.js_runtime ? 'Installed' : 'Missing: some YouTube downloads may fail'),
      row('AI transcriber', STATUS.local_ai, STATUS.local_ai ? 'Installed' : 'Not installed: use Groq/OpenAI, or run the Start file again'),
      'ocr' in STATUS ? row('On-screen text reader', STATUS.ocr, STATUS.ocr ? 'Installed' : 'Not installed: the AI reads on-screen text by itself. Run the Start file again to install it') : [],
      row('AI model', STATUS.model_cached ? true : null, STATUS.model_cached ? 'Downloaded' : 'Downloads automatically the first time it is needed'),
      row('Claude connector', STATUS.claude_connector, STATUS.claude_connector ? 'Installed' : 'Missing: run the Start file again to describe videos with Claude'),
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
      describe_provider: ($('input[name="vprovider"]:checked') || {}).value || 'claude',
      claude_model: $('#s-claude-model').value,
      gemini_model: $('#s-gemini-model').value.trim(),
      gemini_listen: $('#s-gemini-listen').checked,
      openai_vision_model: $('#s-openai-model').value.trim(),
      ollama_url: $('#s-ollama-url').value.trim(),
      ollama_model: $('#s-ollama-model').value.trim(),
      describe_language: $('#s-describe-lang').value.trim(),
    };
    for (const [key, sels] of Object.entries(KEY_FIELDS)) {
      const typed = sels.map(sel => $(sel).value.trim()).find(Boolean);
      if (typed) body[key] = typed;
    }
    const before = SETTINGS || {};
    try {
      const s = await api.post('/api/settings', body);
      fillSettings(s);
      // The other tabs keep what the user picked there (say Gemini, after adding its key from the Describe tab's
      // note), unless this save changed the default itself.
      if (s.transcript_language !== before.transcript_language) $('#t-lang').value = s.transcript_language;
      if (s.describe_provider !== before.describe_provider) $('#v-provider').value = s.describe_provider || 'claude';
      if (s.describe_language !== before.describe_language) $('#v-language').value = s.describe_language || 'English';
      aiNote();
      $('#s-saved').textContent = 'Saved.';
      setTimeout(() => { $('#s-saved').textContent = ''; }, 2500);
      toast('Settings saved');
      loadStatusList().then(aiNote); // a saved or removed key can change whether Claude is ready
    } catch (err) { toast(err.message); }
  });
  // Key and cookie buttons update only what they change, so other edits not saved yet stay on the page.
  $$('[data-clear]').forEach(b => b.addEventListener('click', async () => {
    try {
      SETTINGS = await api.post('/api/settings', { [b.dataset.clear]: '' });
      fillKey(SETTINGS, b.dataset.clear);
      aiNote();
      toast('Key removed');
      loadStatusList().then(aiNote);
    }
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
    try {
      const { login, ...saved } = await api.upload('/api/cookies', form);
      SETTINGS = saved;
      fillCookies(saved);
      showLogin(login || null); // what the file is logged in to (older versions don't say)
      toast('cookies.txt saved');
    }
    catch (err) { toast(err.message); }
  });
  $('#s-cookie-remove').addEventListener('click', async () => {
    try { SETTINGS = await api.del('/api/cookies'); fillCookies(SETTINGS); showLogin(null); toast('cookies.txt removed'); }
    catch (err) { toast(err.message); }
  });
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
      toast(/^not found$/i.test(err.message) ? "Couldn't collect the details. " + OLD_SERVER : err.message, 5000);
    }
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
      else if (item.kind === 'describe') addDescribeCard(job, item.options);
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
      if (s.describe_provider) $('#v-provider').value = s.describe_provider;
      if (s.describe_language) $('#v-language').value = s.describe_language;
    } catch { /* shown by the status pill */ }
    aiNote();
    restore();
  })();
})();
