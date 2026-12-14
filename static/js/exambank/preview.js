/* Exam bank file preview (templates/admin_tools/exam_bank.html).
 *
 * XbPreview.render(container, blob, kind, opts) draws a PDF (pdf.js, page
 * canvases), a Word document (docx-preview) or an image into `container`
 * and returns a dispose() function. The blob is either a File the reviewer
 * has just chosen (preview before upload) or the stored paper fetched with
 * Auth.apiFetch from /api/v1/exam-bank/papers/<id>/file/ (JWT, so not a
 * plain <iframe src>).
 *
 * The viewer libraries are self-hosted in static/vendor/ and loaded only
 * when the first preview of that kind is opened. pdf.js document objects
 * stay out of Alpine state: reactive proxies break its private fields.
 *
 * opts.msg: translated strings from the template — {page, pagesShown, failed, altImage}.
 */
(function () {
  'use strict';
  const PDFJS = '/static/vendor/pdfjs-3.11.174/';
  const JSZIP = '/static/vendor/jszip-3.10.1.min.js';
  const DOCX = '/static/vendor/docx-preview-0.3.2.min.js';
  const MAX_PDF_PAGES = 30;
  const _loading = {};

  function inject(src) {
    if (!_loading[src]) {
      _loading[src] = new Promise((res, rej) => {
        const s = document.createElement('script');
        s.src = src; s.onload = res;
        s.onerror = (e) => { delete _loading[src]; s.remove(); rej(e); };
        document.head.appendChild(s);
      });
    }
    return _loading[src];
  }

  async function loadPdfJs() {
    if (!window.pdfjsLib) await inject(PDFJS + 'pdf.min.js');
    if (!pdfjsLib.GlobalWorkerOptions.workerSrc) {
      const wsrc = PDFJS + 'pdf.worker.min.js';
      try {
        const code = await (await fetch(wsrc)).text();
        pdfjsLib.GlobalWorkerOptions.workerSrc = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
      } catch (e) { pdfjsLib.GlobalWorkerOptions.workerSrc = wsrc; }
    }
  }

  function kind(nameOrExt) {
    const ext = String(nameOrExt || '').toLowerCase().split('.').pop();
    if (ext === 'pdf') return 'pdf';
    if (ext === 'docx') return 'docx';
    if (['png', 'jpg', 'jpeg', 'webp'].includes(ext)) return 'image';
    return null;
  }

  function note(container, text, cls) {
    const p = document.createElement('p');
    p.className = 'xbp-note' + (cls ? ' ' + cls : '');
    p.textContent = text;
    container.appendChild(p);
    return p;
  }

  async function renderPdf(container, blob, msg, alive) {
    await loadPdfJs();
    const data = new Uint8Array(await blob.arrayBuffer());
    const doc = await pdfjsLib.getDocument({ data, isEvalSupported: false }).promise;
    if (!alive()) { doc.destroy(); return () => {}; }
    const shown = Math.min(doc.numPages, MAX_PDF_PAGES);
    const width = Math.max(240, container.clientWidth - 2);
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    for (let n = 1; n <= shown; n++) {
      if (!alive()) break;
      const page = await doc.getPage(n);
      const base = page.getViewport({ scale: 1 });
      const vp = page.getViewport({ scale: (width / base.width) * ratio });
      const fig = document.createElement('figure');
      fig.className = 'xbp-page';
      const canvas = document.createElement('canvas');
      canvas.width = Math.floor(vp.width); canvas.height = Math.floor(vp.height);
      canvas.style.width = '100%';
      canvas.setAttribute('role', 'img');
      canvas.setAttribute('aria-label', msg.page + ' ' + n);
      const cap = document.createElement('figcaption');
      cap.textContent = msg.page + ' ' + n + ' / ' + doc.numPages;
      fig.appendChild(canvas); fig.appendChild(cap);
      container.appendChild(fig);
      await page.render({ canvasContext: canvas.getContext('2d'), viewport: vp }).promise;
      page.cleanup();
    }
    if (doc.numPages > shown && alive()) note(container, msg.pagesShown.replace('%s', shown).replace('%s', doc.numPages));
    return () => { try { doc.destroy(); } catch (e) {} };
  }

  async function renderDocx(container, blob) {
    if (!window.JSZip) await inject(JSZIP);
    if (!(window.docx && window.docx.renderAsync)) await inject(DOCX);
    const host = document.createElement('div');
    host.className = 'xbp-docx';
    container.appendChild(host);
    await window.docx.renderAsync(blob, host, null, {
      className: 'docx', inWrapper: true, ignoreWidth: false, breakPages: true, experimental: true,
    });
    return () => {};
  }

  function renderImage(container, blob, msg) {
    const url = URL.createObjectURL(blob);
    const img = document.createElement('img');
    img.className = 'xbp-img';
    img.alt = msg.altImage;
    img.src = url;
    container.appendChild(img);
    return () => URL.revokeObjectURL(url);
  }

  let _token = 0;

  async function render(container, blob, k, opts) {
    const msg = Object.assign({ page: 'Page', pagesShown: 'First %s of %s pages shown.',
                                failed: 'This file could not be shown.', altImage: 'Uploaded paper' },
                              (opts && opts.msg) || {});
    const mine = ++_token;
    const state = { dead: false };
    const alive = () => !state.dead && mine === _token && container.isConnected;
    container.replaceChildren();
    container.setAttribute('aria-busy', 'true');
    let dispose = () => {};
    try {
      if (k === 'pdf') dispose = await renderPdf(container, blob, msg, alive);
      else if (k === 'docx') dispose = await renderDocx(container, blob);
      else if (k === 'image') dispose = renderImage(container, blob, msg);
      else note(container, msg.failed, 'xbp-error');
    } catch (e) {
      if (alive()) { container.replaceChildren(); note(container, msg.failed, 'xbp-error'); }
    } finally {
      container.removeAttribute('aria-busy');
    }
    return () => { state.dead = true; try { dispose(); } catch (e) {} };
  }

  function download(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = filename || 'paper';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  window.XbPreview = { kind, render, download };
})();
