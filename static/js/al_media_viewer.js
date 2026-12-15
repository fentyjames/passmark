/* ════════════════════════════════════════════════════════════════
   Global inline media viewer (markup: templates/partials/media_viewer.html)

   Open programmatically:
     AlMedia.open(url, title, { kind, name, download, revoke })
   kind ∈ {video, doc, sheet, slides, csv}. PDFs use AlPdf; images use a
   page-level lightbox. Renderers are lazy-loaded from /static/vendor/ on first use and
   degrade to a download link if the library is unavailable.
════════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  // Self-hosted (static/vendor/); versions kept in sync with static/js/lessons/player.js.
  const JSZIP = '/static/vendor/jszip-3.10.1.min.js';
  const DOCX = '/static/vendor/docx-preview-0.3.2.min.js';
  const PPTX = '/static/vendor/pptx-preview-1.0.2.umd.js';
  const XLSX = '/static/vendor/xlsx-0.18.5.full.min.js';

  // pptx-preview holds non-serializable internals — keep it out of Alpine state.
  let _pptx = null;

  // One promise per URL: a second caller while the script is still
  // downloading must wait for it, not resolve early (it used to see the
  // <script> tag already in the page and carry on before the library had
  // run — "Preview unavailable" for PowerPoint/Excel). A failed load is
  // forgotten so a later call can retry.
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

  const ICONS = { video: '🎬', doc: '📝', sheet: '📊', slides: '📽', csv: '📊', audio: '🎧', image: '🖼' };

  // Minimal RFC-4180-ish CSV parser (handles quotes, commas, newlines).
  function parseCsv(text) {
    const rows = [[]];
    let field = '', i = 0, inQuotes = false;
    while (i < text.length) {
      const c = text[i];
      if (inQuotes) {
        if (c === '"') {
          if (text[i + 1] === '"') { field += '"'; i += 2; continue; }
          inQuotes = false; i++; continue;
        }
        field += c; i++; continue;
      }
      if (c === '"') { inQuotes = true; i++; continue; }
      if (c === ',') { rows[rows.length - 1].push(field); field = ''; i++; continue; }
      if (c === '\r') { i++; continue; }
      if (c === '\n') { rows[rows.length - 1].push(field); field = ''; rows.push([]); i++; continue; }
      field += c; i++;
    }
    rows[rows.length - 1].push(field);
    if (rows.length && rows[rows.length - 1].length === 1 && rows[rows.length - 1][0] === '') rows.pop();
    return rows;
  }

  function tableHtml(rows) {
    const cells = r => r.map(c => `<td>${String(c == null ? '' : c)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')}</td>`).join('');
    return `<table class="alm-grid"><tbody>${
      rows.slice(0, 2000).map(r => `<tr>${cells(r)}</tr>`).join('')}</tbody></table>`;
  }

  window.AlMedia = {
    open(url, title, opts) {
      window.dispatchEvent(new CustomEvent('al:media-open', {
        detail: { url, title: title || '', opts: opts || {} },
      }));
    },
    close() { window.dispatchEvent(new CustomEvent('al:media-close')); },
  };

  window.alMediaViewer = function () {
    return {
      open: false, mode: 'overlay',
      title: '', name: '', url: '', downloadUrl: '', revoke: false,
      kind: '', icon: '', loading: false,
      _token: 0,

      init() {
        window.addEventListener('al:media-open', (e) => this.show(e.detail));
        window.addEventListener('al:media-close', () => { if (this.open) this.close(); });
        window.addEventListener('keydown', (e) => {
          if (e.key === 'Escape' && this.open && !alFsEl()) this.close();
        });
      },

      async show({ url, title, opts }) {
        if (this.open) this.cleanup();
        const token = ++this._token;
        this.open = true; this.mode = 'overlay';
        this.url = url;
        this.kind = opts.kind || 'video';
        this.name = opts.name || this.fileName();
        this.title = title || this.name;
        this.downloadUrl = opts.download || '';
        this.revoke = !!opts.revoke;
        this.icon = ICONS[this.kind] || '📎';
        ['left', 'top', 'width', 'height'].forEach(p => this.$refs.win.style.removeProperty(p));
        this.$nextTick(() => this.render(token));
      },

      async render(token) {
        const body = this.$refs.body;
        if (!body) return;
        body.innerHTML = '<div class="alm-msg">Loading…</div>';
        try {
          if (this.kind === 'video') this.renderVideo(body);
          else if (this.kind === 'csv') await this.renderCsv(body, token);
          else if (this.kind === 'sheet') await this.renderSheet(body, token);
          else if (this.kind === 'doc') await this.renderDoc(body, token);
          else if (this.kind === 'slides') await this.renderSlides(body, token);
          else if (this.kind === 'audio') this.renderAudio(body);
          else if (this.kind === 'image') this.renderImage(body);
          else this.renderFallback(body);
        } catch (e) {
          console.warn('AlMedia render failed:', e);
          if (token === this._token) this.renderFallback(body);
        }
      },

      renderVideo(body) {
        body.innerHTML = '';
        const v = document.createElement('video');
        v.controls = true; v.src = this.url; v.preload = 'metadata';
        body.appendChild(v);
      },

      renderAudio(body) {
        body.innerHTML = '';
        const a = document.createElement('audio');
        a.controls = true; a.src = this.url; a.preload = 'metadata';
        a.style.width = '100%';
        body.appendChild(a);
      },

      renderImage(body) {
        body.innerHTML = '';
        const img = document.createElement('img');
        img.src = this.url; img.alt = this.title || this.name;
        img.style.maxWidth = '100%'; img.style.margin = '0 auto'; img.style.display = 'block';
        body.appendChild(img);
      },

      async renderCsv(body, token) {
        const text = await (await fetch(this.url)).text();
        if (token !== this._token) return;
        body.innerHTML = tableHtml(parseCsv(text));
      },

      async renderSheet(body, token) {
        await inject(XLSX);
        const buf = await (await fetch(this.url)).arrayBuffer();
        if (token !== this._token) return;
        const wb = window.XLSX.read(buf, { type: 'array' });
        const names = wb.SheetNames || [];
        const tabs = document.createElement('div'); tabs.className = 'alm-tabs';
        const grid = document.createElement('div');
        const draw = (idx) => {
          const rows = window.XLSX.utils.sheet_to_json(wb.Sheets[names[idx]], { header: 1 });
          grid.innerHTML = tableHtml(rows);
          [...tabs.children].forEach((b, i) => b.classList.toggle('on', i === idx));
        };
        names.forEach((n, i) => {
          const b = document.createElement('button');
          b.className = 'alm-tab'; b.textContent = n || ('Sheet ' + (i + 1));
          b.addEventListener('click', () => draw(i));
          tabs.appendChild(b);
        });
        body.innerHTML = '';
        if (names.length > 1) body.appendChild(tabs);
        body.appendChild(grid);
        if (names.length) draw(0); else body.innerHTML = '<div class="alm-msg">Empty workbook.</div>';
      },

      async renderDoc(body, token) {
        if (!window.JSZip) await inject(JSZIP);
        if (!(window.docx && window.docx.renderAsync)) await inject(DOCX);
        const blob = await (await fetch(this.url)).blob();
        if (token !== this._token) return;
        body.innerHTML = '';
        await window.docx.renderAsync(blob, body, null, {
          className: 'docx', inWrapper: true, ignoreWidth: false,
          breakPages: true, experimental: true,
        });
      },

      async renderSlides(body, token) {
        await inject(PPTX);
        const buf = await (await fetch(this.url)).arrayBuffer();
        if (token !== this._token) return;
        body.innerHTML = '';
        const w = Math.max(480, (body.clientWidth || 720) - 24);
        _pptx = window.pptxPreview.init(body, { width: w, height: Math.round(w * 0.5625) });
        await _pptx.preview(buf);
      },

      renderFallback(body) {
        // Built with DOM APIs: the file name is decoded from the URL, so
        // interpolating it into HTML could inject attributes/handlers.
        const href = this.downloadUrl || this.url || '';
        let safeHref = '#';
        try {
          const u = new URL(href, window.location.href);
          if (['http:', 'https:', 'blob:'].includes(u.protocol)) safeHref = u.href;
        } catch { /* leave '#' */ }
        const msg = document.createElement('div');
        msg.className = 'alm-msg';
        msg.appendChild(document.createTextNode('Preview unavailable. '));
        const a = document.createElement('a');
        a.className = 'underline';
        a.href = safeHref;
        a.download = this.name || 'file';
        a.setAttribute('data-no-inline', '');
        a.textContent = 'Download it instead';
        msg.appendChild(a);
        msg.appendChild(document.createTextNode('.'));
        body.replaceChildren(msg);
      },

      fileName() {
        try {
          const base = (this.url || '').split('#')[0].split('?')[0].split('/').pop();
          return decodeURIComponent(base) || 'file';
        } catch { return 'file'; }
      },

      togglePop() {
        this.mode = this.mode === 'pop' ? 'overlay' : 'pop';
        ['left', 'top', 'width', 'height'].forEach(p => this.$refs.win.style.removeProperty(p));
      },

      toggleFullscreen() {
        if (alFsEl()) document.exitFullscreen();
        else this.$refs.win.requestFullscreen().catch(() => {});
      },

      startDrag(e) {
        if (this.mode !== 'pop' || e.target.closest('.alm-btn, a')) return;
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
        };
        document.addEventListener('pointermove', move);
        document.addEventListener('pointerup', up);
      },

      cleanup() {
        this._token++;
        try { _pptx = null; } catch {}
        if (this.revoke && this.url && this.url.startsWith('blob:')) {
          try { URL.revokeObjectURL(this.url); } catch {}
        }
        if (this.$refs.body) this.$refs.body.innerHTML = '';
      },

      close() {
        if (alFsEl()) { try { document.exitFullscreen(); } catch {} }
        this.cleanup();
        this.open = false;
      },
    };
  };
})();
