/* ════════════════════════════════════════════════════════════════
   Global inline PDF viewer (markup: templates/partials/pdf_viewer.html)

   Open programmatically:
     AlPdf.open(url, title, { download: url, revoke: true })
   or automatically: clicks on same-origin <a href="*.pdf"> links are
   intercepted (opt out with the `download` attribute or data-no-inline).
════════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  const ALPDF_PDFJS_VER = '3.11.174';

  // PDF.js objects live outside Alpine: reactive proxies break the
  // library's private class fields.
  let _alpDoc = null;

  async function loadPdfJsLib() {
    if (!window.pdfjsLib) {
      await new Promise((res, rej) => {
        const s = document.createElement('script');
        s.src = `/static/vendor/pdfjs-${ALPDF_PDFJS_VER}/pdf.min.js`;
        s.onload = res; s.onerror = rej;
        document.head.appendChild(s);
      });
    }
    if (!pdfjsLib.GlobalWorkerOptions.workerSrc) {
      // Cross-origin worker URLs can't be constructed directly; load via blob.
      const wsrc = `/static/vendor/pdfjs-${ALPDF_PDFJS_VER}/pdf.worker.min.js`;
      try {
        const code = await (await fetch(wsrc)).text();
        pdfjsLib.GlobalWorkerOptions.workerSrc =
          URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
      } catch { pdfjsLib.GlobalWorkerOptions.workerSrc = wsrc; }
    }
  }

  window.AlPdf = {
    open(url, title, opts) {
      window.dispatchEvent(new CustomEvent('al:pdf-open', {
        detail: { url, title: title || '', opts: opts || {} },
      }));
    },
    async openAuth(url, title, opts) {
      opts = opts || {};
      try {
        const res = (window.Auth && Auth.apiFetch)
          ? await Auth.apiFetch(url)
          : await fetch(url, { credentials: 'same-origin' });
        if (!res || !res.ok) {
          if (opts.errorToast) window.dispatchEvent(new CustomEvent('al:toast', { detail: opts.errorToast }));
          return false;
        }
        if (res.redirected && /\/login\b/i.test(res.url)) {
          window.location.href = res.url;
          return false;
        }
        const ct = (res.headers.get('Content-Type') || '').toLowerCase();
        if (ct && !ct.includes('pdf') && !ct.includes('octet-stream')) {
          if (opts.errorToast) window.dispatchEvent(new CustomEvent('al:toast', { detail: opts.errorToast }));
          return false;
        }
        const blob = await res.blob();
        const cd = res.headers.get('Content-Disposition') || '';
        const m = cd.match(/filename="([^"]+)"/);
        const filename = (m && m[1]) || opts.filename || ((title || 'report').replace(/[^\w\-]+/g, '_') + '.pdf');
        const blobUrl = URL.createObjectURL(blob);
        this.open(blobUrl, title || filename, Object.assign({}, opts, { revoke: true, filename }));
        return true;
      } catch (e) {
        if (opts.errorToast) window.dispatchEvent(new CustomEvent('al:toast', { detail: opts.errorToast }));
        return false;
      }
    },
    close() { window.dispatchEvent(new CustomEvent('al:pdf-close')); },
    // Ensure PDF.js (+ worker) is loaded; lets other surfaces render
    // thumbnails/previews without opening the viewer. Resolves to pdfjsLib.
    async ensureLib() { await loadPdfJsLib(); return window.pdfjsLib; },
  };

  window.alPdfViewer = function () {
    return {
      open: false, mode: 'overlay',
      title: '', url: '', downloadUrl: '', filename: '', revoke: false,
      numPages: 0, curPage: 1, zoom: 1, fitWidth: true,
      loading: false, failed: false,
      q: '', hits: [], hitIdx: -1, searching: false, searched: false, searchOpen: false,
      _renderToken: 0, _textIndex: null,

      init() {
        window.addEventListener('al:pdf-open', (e) => this.show(e.detail));
        window.addEventListener('al:pdf-close', () => { if (this.open) this.close(); });
        window.addEventListener('keydown', (e) => {
          if (e.key === 'Escape' && this.open && !alFsEl()) this.close();
          if (e.key === 'Tab' && this.open && this.mode === 'overlay') this.trapTab(e);
        });
      },

      // aria-modal overlay: keep keyboard focus inside the viewer window.
      // (The pop-out mode is a movable window beside the page, so no trap.)
      trapTab(e) {
        const win = this.$refs.win;
        if (!win) return;
        const items = Array.from(win.querySelectorAll(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
          'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        )).filter(el => el.offsetParent !== null || el === document.activeElement);
        const active = document.activeElement;
        if (!items.length) { e.preventDefault(); win.focus(); return; }
        const first = items[0], last = items[items.length - 1];
        if (!win.contains(active)) { e.preventDefault(); first.focus(); return; }
        if (e.shiftKey && (active === first || active === win)) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && active === last) { e.preventDefault(); first.focus(); }
      },

      async show({ url, title, opts }) {
        // Remember what opened the viewer so closing hands focus back to it.
        if (!this.open) this._opener = document.activeElement;
        if (this.open) this.cleanup();          // replace current document
        this.open = true; this.mode = 'overlay';
        this.url = url;
        this.filename = (opts && opts.filename) || '';
        this.title = title || this.fileName();
        this.downloadUrl = opts.download || '';
        this.revoke = !!opts.revoke;
        this.loading = true; this.failed = false;
        this.numPages = 0; this.curPage = 1; this.zoom = 1; this.fitWidth = true;
        this.q = ''; this.hits = []; this.hitIdx = -1; this.searched = false; this.searchOpen = false;
        this._textIndex = null;
        this.$refs.pages.innerHTML = '';
        ['left', 'top', 'width', 'height'].forEach(p => this.$refs.win.style.removeProperty(p));

        try {
          await loadPdfJsLib();
          _alpDoc = await pdfjsLib.getDocument(this.url).promise;
          this.numPages = _alpDoc.numPages;
          this.loading = false;
          await this.renderAll();
          this.watchScroll();
          this.watchResize();
          this.$nextTick(() => this.$refs.win.focus());
        } catch (err) {
          console.warn('AlPdf: failed to load PDF:', err);
          this.loading = false; this.failed = true;
        }
      },

      fileName() {
        if (this.filename) return this.filename.endsWith('.pdf') ? this.filename : (this.filename + '.pdf');
        try {
          if ((this.url || '').startsWith('blob:')) {
            const clean = (this.title || 'document').replace(/[^\w\-]+/g, '_');
            return clean.endsWith('.pdf') ? clean : (clean + '.pdf');
          }
          const base = (this.url || '').split('#')[0].split('?')[0].split('/').pop();
          const fallback = ((this.title || 'document').replace(/[^\w\-]+/g, '_')) || 'document';
          const name = decodeURIComponent(base) || fallback;
          return name.endsWith('.pdf') ? name : (name + '.pdf');
        } catch { return 'document.pdf'; }
      },

      printPdf() {
        if (!this.url) return;
        const w = window.open(this.url, '_blank');
        if (w) {
          w.addEventListener('load', () => { try { w.focus(); w.print(); } catch {} });
        }
      },

      async renderAll() {
        const token = ++this._renderToken;
        const cont = this.$refs.pages;
        if (!cont || !_alpDoc) return;
        cont.innerHTML = '';
        const first = await _alpDoc.getPage(1);
        const baseVp = first.getViewport({ scale: 1 });
        const scale = this.fitWidth
          ? Math.max(0.4, (this.$refs.scroll.clientWidth - 32) / baseVp.width)
          : this.zoom;
        this.zoom = scale;
        for (let p = 1; p <= this.numPages; p++) {
          if (token !== this._renderToken) return;   // superseded
          const page = await _alpDoc.getPage(p);
          const vp = page.getViewport({ scale });
          const canvas = document.createElement('canvas');
          canvas.dataset.page = p;
          const dpr = window.devicePixelRatio || 1;
          canvas.width = vp.width * dpr;
          canvas.height = vp.height * dpr;
          canvas.style.width = vp.width + 'px';
          canvas.style.height = vp.height + 'px';
          cont.appendChild(canvas);
          const ctx = canvas.getContext('2d');
          ctx.scale(dpr, dpr);
          await page.render({ canvasContext: ctx, viewport: vp }).promise;
        }
      },

      watchScroll() {
        if (this._scrollBound) return;
        this._scrollBound = true;
        this.$refs.scroll.addEventListener('scroll', () => {
          const top = this.$refs.scroll.getBoundingClientRect().top;
          let best = 1, bestDist = Infinity;
          this.$refs.pages.querySelectorAll('canvas').forEach(c => {
            const d = Math.abs(c.getBoundingClientRect().top - top);
            if (d < bestDist) { bestDist = d; best = +c.dataset.page; }
          });
          this.curPage = best;
        }, { passive: true });
      },

      // Re-fit on any panel size change: pop-out CSS resize, fullscreen,
      // window resize, mode switches. Debounced with a jitter guard.
      watchResize() {
        if (this._ro || !window.ResizeObserver) return;
        this._lastW = this.$refs.scroll.clientWidth;
        this._ro = new ResizeObserver(() => {
          const w = this.$refs.scroll.clientWidth;
          if (Math.abs(w - this._lastW) < 6) return;
          this._lastW = w;
          clearTimeout(this._roT);
          this._roT = setTimeout(() => {
            if (this.open && this.fitWidth) this.renderAll();
          }, 160);
        });
        this._ro.observe(this.$refs.scroll);
      },

      goPage(p) {
        p = Math.min(this.numPages, Math.max(1, parseInt(p) || 1));
        this.curPage = p;
        const c = this.$refs.pages.querySelector(`canvas[data-page="${p}"]`);
        if (c) c.scrollIntoView({ block: 'start', behavior: 'smooth' });
      },

      async zoomBy(f) {
        this.fitWidth = false;
        this.zoom = Math.min(4, Math.max(0.3, this.zoom * f));
        await this.renderAll();
      },
      async fitToWidth() { this.fitWidth = true; await this.renderAll(); },

      async buildTextIndex() {
        if (this._textIndex) return;
        const idx = [];
        for (let p = 1; p <= this.numPages; p++) {
          const page = await _alpDoc.getPage(p);
          const tc = await page.getTextContent();
          idx.push({ page: p, text: tc.items.map(i => i.str).join(' ') });
        }
        this._textIndex = idx;
      },

      async runSearch() {
        const q = this.q.trim().toLowerCase();
        this.hits = []; this.hitIdx = -1; this.searched = false;
        if (!q || !_alpDoc) return;
        this.searching = true;
        try {
          await this.buildTextIndex();
          for (const pg of this._textIndex) {
            let pos = pg.text.toLowerCase().indexOf(q);
            while (pos !== -1) {
              this.hits.push({ page: pg.page });
              pos = pg.text.toLowerCase().indexOf(q, pos + q.length);
            }
          }
          this.searched = true;
          if (this.hits.length) this.jumpHit(0);
        } catch {}
        this.searching = false;
      },

      jumpHit(i) {
        if (!this.hits.length) return;
        this.hitIdx = ((i % this.hits.length) + this.hits.length) % this.hits.length;
        this.goPage(this.hits[this.hitIdx].page);
      },

      togglePop() {
        this.mode = this.mode === 'pop' ? 'overlay' : 'pop';
        // drop any drag/resize inline sizing so the mode's CSS applies
        ['left', 'top', 'width', 'height'].forEach(p => this.$refs.win.style.removeProperty(p));
        this.$nextTick(() => { if (this.fitWidth) this.renderAll(); });
      },

      toggleFullscreen() {
        if (alFsEl()) document.exitFullscreen();
        else this.$refs.win.requestFullscreen().catch(() => {});
      },

      onKey(e) {
        if (e.target.tagName === 'INPUT') return;
        if (e.key === 'ArrowRight' || e.key === 'PageDown') { e.preventDefault(); e.stopPropagation(); this.goPage(this.curPage + 1); }
        if (e.key === 'ArrowLeft' || e.key === 'PageUp')   { e.preventDefault(); e.stopPropagation(); this.goPage(this.curPage - 1); }
      },

      startDrag(e) {
        if (this.mode !== 'pop' || e.target.closest('.alpdf-btn, .alpdf-input, a')) return;
        const win = this.$refs.win;
        const rect = win.getBoundingClientRect();
        win.style.left = rect.left + 'px';
        win.style.top = rect.top + 'px';
        win.style.right = 'auto';
        const ox = e.clientX - rect.left, oy = e.clientY - rect.top;
        const move = (ev) => {
          win.style.left = Math.max(8 - rect.width * 0.8, Math.min(window.innerWidth - 60, ev.clientX - ox)) + 'px';
          win.style.top = Math.max(0, Math.min(window.innerHeight - 48, ev.clientY - oy)) + 'px';
        };
        const up = () => {
          document.removeEventListener('pointermove', move);
          document.removeEventListener('pointerup', up);
          document.removeEventListener('pointercancel', up);
        };
        document.addEventListener('pointermove', move);
        document.addEventListener('pointerup', up);
        document.addEventListener('pointercancel', up);
      },

      cleanup() {
        this._renderToken++;
        if (this.revoke && this.url && this.url.startsWith('blob:')) {
          try { URL.revokeObjectURL(this.url); } catch {}
        }
        try { _alpDoc && _alpDoc.destroy(); } catch {}
        _alpDoc = null;
        this._textIndex = null;
      },

      close() {
        if (alFsEl()) { try { document.exitFullscreen(); } catch {} }
        this.cleanup();
        this.open = false;
        this.$refs.pages.innerHTML = '';
        const opener = this._opener;
        this._opener = null;
        if (opener && typeof opener.focus === 'function' && document.contains(opener)) {
          this.$nextTick(() => opener.focus());
        }
      },
    };
  };

  /* ── Intercept same-origin PDF links platform-wide ───────────────── */
  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button !== 0 ||
        e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest('a[href]');
    if (!a || a.hasAttribute('download') || a.hasAttribute('data-no-inline')) return;
    const href = a.getAttribute('href') || '';
    let abs;
    try { abs = new URL(href, location.href); } catch { return; }
    if (abs.origin !== location.origin) return;        // CORS would block PDF.js
    const explicit = a.hasAttribute('data-pdf-preview');
    if (!explicit && !/\.pdf$/i.test(abs.pathname)) return;
    e.preventDefault();
    const label = (a.dataset.pdfTitle || a.textContent || '').trim();
    const title = label || decodeURIComponent(abs.pathname.split('/').filter(Boolean).pop() || 'report');
    if (explicit) {
      if (a.getAttribute('aria-busy') === 'true') return;
      a.setAttribute('aria-busy', 'true');
      AlPdf.openAuth(abs.href, title, {
        errorToast: a.dataset.pdfError || '',
      }).then((ok) => {
        if (!ok && !a.dataset.pdfError) window.location.href = abs.href;
      }).finally(() => {
        a.removeAttribute('aria-busy');
      });
      return;
    }
    AlPdf.open(abs.href, title);
  });
})();
