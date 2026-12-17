/* ════════════════════════════════════════════════════════════════
   View-only original past paper (markup: templates/partials/paper_view.html)

     AlPaperView.open(paperId)        or click any [data-paper-view="<uuid>"]

   Pages arrive as server-watermarked images (never the PDF). While open:
   right-click, drag, Ctrl/Cmd+P/S/C are blocked, printing prints a notice,
   and pages blur when the window loses focus. Browsers cannot stop OS
   screenshots or cameras; the watermark makes a leaked page traceable.
   Staff (meta.can_download) also get the staff download link.
════════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  const API = '/api/v1/exam-bank/paper-view/';
  const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  let lastFocus = null;

  function el() { return document.getElementById('paperview'); }
  function t(key) { const r = el(); return (r && r.dataset['t' + key]) || ''; }

  function setBlur(on) {
    const r = el();
    if (!r || !r.classList.contains('is-open')) return;
    r.classList.toggle('paper-view--blurred', on);
    const msg = r.querySelector('[data-pv-blurmsg]');
    if (msg) msg.textContent = on ? t('Blurred') : '';
  }

  // A page image that failed (e.g. a brief 429 or a network blip): retry once
  // on its own, then offer a tap-to-retry placeholder instead of a broken image.
  function pageImage(url, n) {
    const img = document.createElement('img');
    img.className = 'pv-page';
    img.loading = 'lazy';
    img.decoding = 'async';
    img.draggable = false;
    img.alt = t('Page') + ' ' + n;
    let tries = 0;
    img.onerror = () => {
      tries += 1;
      if (tries === 1) { setTimeout(() => { img.src = url + '?r=' + Date.now(); }, 2000); return; }
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.className = 'pv-retry';
      retry.textContent = t('Page') + ' ' + n + ' — ' + t('Retry');
      retry.addEventListener('click', () => { tries = 0; retry.replaceWith(img); img.src = url + '?r=' + Date.now(); });
      img.replaceWith(retry);
    };
    img.src = url;
    return img;
  }

  function blockKeys(e) {
    if (!el() || !el().classList.contains('is-open')) return;
    const k = (e.key || '').toLowerCase();
    if ((e.ctrlKey || e.metaKey) && (k === 'p' || k === 's' || k === 'c')) {
      e.preventDefault(); e.stopPropagation();
    } else if (k === 'escape') {
      close();
    } else if (k === 'printscreen') {
      setBlur(true);
    }
  }

  function blockEvent(e) {
    if (el() && el().classList.contains('is-open') && el().contains(e.target)) e.preventDefault();
  }

  function close() {
    const r = el();
    if (!r) return;
    r.classList.remove('is-open', 'paper-view--blurred');
    document.documentElement.classList.remove('paper-view-open');
    r.querySelector('[data-pv-pages]').replaceChildren();
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  function status(box, text) {
    const p = document.createElement('p');
    p.className = 'pv-status';
    p.textContent = text;
    box.replaceChildren(p);
  }

  async function open(paperId) {
    const r = el();
    if (!r || !UUID_RE.test(String(paperId || ''))) return;
    lastFocus = document.activeElement;
    const box = r.querySelector('[data-pv-pages]');
    const dl = r.querySelector('[data-pv-download]');
    const note = r.querySelector('[data-pv-note]');
    const staffNote = r.querySelector('[data-pv-staff-note]');
    const title = r.querySelector('#pv-title');
    dl.hidden = true; dl.removeAttribute('href');
    note.hidden = false; staffNote.hidden = true;
    title.textContent = '';
    status(box, t('Loading'));
    r.classList.add('is-open');
    document.documentElement.classList.add('paper-view-open');
    title.focus();

    let meta = null;
    try {
      // apiFetch refreshes an expired sign-in first, so the page images
      // below (plain <img>, same cookies) load with a fresh session.
      const res = await Auth.apiFetch(API + paperId + '/');
      if (res.ok) meta = await res.json();
    } catch (_e) { meta = null; }
    if (!meta) { status(box, t('Error')); return; }

    title.textContent = [meta.exam_type, meta.subject, meta.year, meta.paper_label].filter(Boolean).join(' ');
    if (meta.can_download) {
      dl.href = '/api/v1/exam-bank/papers/' + meta.id + '/file/?download=1';
      dl.hidden = false;
      note.hidden = true; staffNote.hidden = false;
    }
    box.replaceChildren();
    for (let n = 1; n <= (meta.page_count || 1); n++) {
      box.appendChild(pageImage(API + meta.id + '/page/' + n + '/', n));
    }
  }

  document.addEventListener('click', (e) => {
    const trigger = e.target.closest && e.target.closest('[data-paper-view]');
    if (trigger) { e.preventDefault(); open(trigger.getAttribute('data-paper-view')); return; }
    if (e.target.closest && e.target.closest('[data-pv-close]')) close();
  });
  document.addEventListener('keydown', blockKeys, true);
  // Windows reports PrintScreen on keyup only.
  document.addEventListener('keyup', (e) => { if ((e.key || '').toLowerCase() === 'printscreen') setBlur(true); }, true);
  document.addEventListener('contextmenu', blockEvent, true);
  document.addEventListener('dragstart', blockEvent, true);
  document.addEventListener('copy', blockEvent, true);
  window.addEventListener('blur', () => setBlur(true));
  window.addEventListener('focus', () => setBlur(false));
  document.addEventListener('visibilitychange', () => setBlur(document.visibilityState !== 'visible'));
  window.addEventListener('beforeprint', () => setBlur(true));

  window.AlPaperView = { open, close };
})();
