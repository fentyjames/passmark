/* Presentation Studio editor engine. Depends on window.StudioRender + Auth. */
(function () {
  const R = window.StudioRender;
  const uid = () => (crypto.randomUUID ? crypto.randomUUID()
    : 's' + Date.now() + Math.random().toString(16).slice(2));

  class Editor {
    constructor(pid, opts = {}) {
      this.pid = pid;
      this.api = `/api/v1/presentations/${pid}`;
      this.deck = null;             // {id,title,theme,slides:[...]}
      this.assets = {};             // assetId -> url
      this.cur = 0;                 // current slide index
      this.selId = null;            // selected element id
      this.undoStack = []; this.redoStack = [];
      this.saveTimers = {};         // slideId -> timeout
      this.on = opts.on || (() => {});  // event callback(name, payload)
      this.stage = document.getElementById('st-stage');
      this.rail = document.getElementById('st-rail');
    }

    /* ---- load ---- */
    async load() {
      const r = await Auth.apiFetch(this.api + '/');
      this.deck = await r.json();
      (this.deck.slides || []).forEach(s => { s.elements = s.elements || []; });
      if (!this.deck.slides.length) await this.addSlide('blank');
      this.cur = 0;
      this.renderAll();
      this.on('loaded', this.deck);
    }

    slide() { return this.deck.slides[this.cur]; }
    assetUrlOf(id) { return this.assets[id]; }

    /* ---- render ---- */
    renderAll() { this.renderStage(); this.renderRail(); }

    renderStage() {
      const s = this.slide();
      R.paintSlide(this.stage, s, id => this.assetUrlOf(id));
      // make each rendered node interactive
      Array.from(this.stage.children).forEach((node, i) => {
        const el = [...(s.elements || [])].sort((a, b) => (a.z || 0) - (b.z || 0))[i];
        if (el) this._wire(node, el);
      });
      if (this.selId) this._drawSelection();
      this.on('slide', { index: this.cur, slide: s });
    }

    renderRail() {
      if (!this.rail) return;
      this.rail.innerHTML = '';
      this.deck.slides.forEach((s, i) => {
        const t = document.createElement('div');
        t.className = 'st-thumb' + (i === this.cur ? ' is-active' : '');
        t.draggable = true; t.dataset.index = String(i);
        const mini = document.createElement('div');
        mini.className = 'st-thumb-stage';
        R.paintSlide(mini, s, id => this.assetUrlOf(id));
        t.appendChild(mini);
        const num = document.createElement('span');
        num.className = 'st-thumb-num'; num.textContent = String(i + 1);
        t.appendChild(num);
        t.addEventListener('click', () => this.goTo(i));
        this._wireDrag(t);
        this.rail.appendChild(t);
      });
    }

    /* ---- selection + manipulation ---- */
    _wire(node, el) {
      node.addEventListener('mousedown', e => {
        if (node.isContentEditable) return;
        e.stopPropagation();
        this.select(el.id);
        this._startDrag(e, el);
      });
      if (el.type === 'text') {
        node.addEventListener('dblclick', () => {
          node.contentEditable = 'true'; node.focus();
          node.addEventListener('blur', () => {
            node.contentEditable = 'false';
            this.update(el.id, { text: node.innerText });
          }, { once: true });
        });
      }
    }

    _startDrag(e, el) {
      const sx = e.clientX, sy = e.clientY, ox = el.x, oy = el.y;
      const scale = this._scale();
      const move = ev => {
        this.update(el.id, {
          x: Math.round(ox + (ev.clientX - sx) / scale),
          y: Math.round(oy + (ev.clientY - sy) / scale),
        }, true);
      };
      const up = () => {
        document.removeEventListener('mousemove', move);
        document.removeEventListener('mouseup', up);
        this.renderStage();
        this._scheduleSave();
      };
      this._snapshot();
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
    }

    _scale() {
      return (this.stage.getBoundingClientRect().width || R.STAGE_W) / R.STAGE_W;
    }

    _drawSelection() {
      const s = this.slide();
      const idx = (s.elements || []).slice().sort((a, b) => (a.z || 0) - (b.z || 0))
        .findIndex(e => e.id === this.selId);
      const node = this.stage.children[idx];
      if (!node) return;
      node.classList.add('st-selected');
      ['nw', 'ne', 'sw', 'se'].forEach(dir => {
        const h = document.createElement('div');
        h.className = 'st-handle st-' + dir;
        h.addEventListener('mousedown', e => this._startResize(e, dir));
        node.appendChild(h);
      });
    }

    _startResize(e, dir) {
      e.stopPropagation();
      const el = this._sel(); if (!el) return;
      const sx = e.clientX, sy = e.clientY;
      const o = { x: el.x, y: el.y, w: el.w, h: el.h };
      const scale = this._scale();
      this._snapshot();
      const move = ev => {
        const dx = (ev.clientX - sx) / scale, dy = (ev.clientY - sy) / scale;
        let { x, y, w, h } = o;
        if (dir.includes('e')) w = Math.max(20, o.w + dx);
        if (dir.includes('s')) h = Math.max(20, o.h + dy);
        if (dir.includes('w')) { const nw = Math.max(20, o.w - dx); x = o.x + (o.w - nw); w = nw; }
        if (dir.includes('n')) { const nh = Math.max(20, o.h - dy); y = o.y + (o.h - nh); h = nh; }
        this.update(el.id, { x: Math.round(x), y: Math.round(y),
          w: Math.round(w), h: Math.round(h) }, true);
      };
      const up = () => {
        document.removeEventListener('mousemove', move);
        document.removeEventListener('mouseup', up); this.renderStage();
        this._scheduleSave();
      };
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
    }

    select(id) { this.selId = id; this.renderStage();
      this.on('select', this._sel()); }
    deselect() { this.selId = null; this.renderStage(); this.on('select', null); }
    _sel() { return (this.slide().elements || []).find(e => e.id === this.selId); }

    /* ---- element CRUD ---- */
    _nodeFor(id) {
      const ordered = (this.slide().elements || []).slice()
        .sort((a, b) => (a.z || 0) - (b.z || 0));
      const idx = ordered.findIndex(e => e.id === id);
      return idx >= 0 ? this.stage.children[idx] : null;
    }

    update(id, patch, transient) {
      const el = (this.slide().elements || []).find(e => e.id === id);
      if (!el) return;
      Object.assign(el, patch);
      if (transient) {
        // live-move the active node only; full re-render happens on commit
        const node = this._nodeFor(id);
        if (node) {
          node.style.left = el.x + 'px'; node.style.top = el.y + 'px';
          node.style.width = el.w + 'px'; node.style.height = el.h + 'px';
        }
      } else {
        this.renderStage();
      }
      this._scheduleSave();
    }

    addElement(el) {
      this._snapshot();
      const s = this.slide();
      el.id = el.id || uid();
      el.z = (s.elements || []).reduce((m, e) => Math.max(m, e.z || 0), 0) + 1;
      s.elements = (s.elements || []).concat(el);
      this.select(el.id); this._commit();
    }

    addText() {
      this.addElement({ type: 'text', x: 120, y: 200, w: 480, h: 80,
        rotation: 0, text: 'New text', fontFamily: 'Source Sans 3, Arial, sans-serif',
        fontSize: 28, color: '#1f2937', bold: false, italic: false,
        underline: false, align: 'left', bullet: 'none', lineHeight: 1.25, fill: '' });
    }
    addShape(shape) {
      this.addElement({ type: 'shape', shape, x: 200, y: 160, w: 240, h: 160,
        rotation: 0, fill: shape === 'line' ? '' : '#dbeafe',
        stroke: '#1d4ed8', strokeWidth: 2, radius: shape === 'rect' ? 8 : 0 });
    }
    addImage(assetId, url, w, h) {
      this.assets[assetId] = url;
      const sw = Math.min(520, w || 400), sh = (h && w) ? Math.round(sw * h / w) : 300;
      this.addElement({ type: 'image', assetId, x: 220, y: 120, w: sw, h: sh,
        rotation: 0, fit: 'contain' });
    }
    deleteSelected() {
      if (!this.selId) return;
      this._snapshot();
      const s = this.slide();
      s.elements = (s.elements || []).filter(e => e.id !== this.selId);
      this.selId = null; this.renderStage(); this._commit();
    }
    bringForward(dir) {
      const el = this._sel(); if (!el) return;
      this._snapshot(); el.z = (el.z || 1) + (dir === 'back' ? -1 : 1);
      this.renderStage(); this._commit();
    }

    /* ---- slides ---- */
    async addSlide(layout = 'blank') {
      const body = { layout };
      const r = await Auth.apiFetch(this.api + '/slides/',
        { method: 'POST', body: JSON.stringify(body) });
      const s = await r.json(); s.elements = s.elements || [];
      this.deck.slides.push(s); this.cur = this.deck.slides.length - 1;
      this.renderAll(); return s;
    }
    async duplicateSlide() {
      const s = this.slide();
      const r = await Auth.apiFetch(
        `${this.api}/slides/${s.id}/duplicate/`, { method: 'POST' });
      const copy = await r.json(); copy.elements = copy.elements || [];
      this.deck.slides.splice(this.cur + 1, 0, copy);
      this.goTo(this.cur + 1);
    }
    async deleteSlide() {
      if (this.deck.slides.length <= 1) return;
      const s = this.slide();
      await Auth.apiFetch(`${this.api}/slides/${s.id}/`, { method: 'DELETE' });
      this.deck.slides.splice(this.cur, 1);
      this.cur = Math.max(0, this.cur - 1); this.selId = null; this.renderAll();
    }
    goTo(i) { this.cur = Math.max(0, Math.min(i, this.deck.slides.length - 1));
      this.selId = null; this.renderAll(); }
    next() { if (this.cur < this.deck.slides.length - 1) this.goTo(this.cur + 1); }
    prev() { if (this.cur > 0) this.goTo(this.cur - 1); }

    setNotes(text) { this.slide().notes = text; this._scheduleSave(); }
    setBackground(value) {
      this.slide().background = { type: 'color', value };
      this.renderStage(); this._scheduleSave();
    }

    async reorder(fromIdx, toIdx) {
      const arr = this.deck.slides;
      const [m] = arr.splice(fromIdx, 1); arr.splice(toIdx, 0, m);
      this.cur = toIdx; this.renderAll();
      await Auth.apiFetch(this.api + '/slides/reorder/', {
        method: 'POST',
        body: JSON.stringify({ order: arr.map(s => s.id) }),
      });
    }
    _wireDrag(thumb) {
      thumb.addEventListener('dragstart', e =>
        e.dataTransfer.setData('idx', thumb.dataset.index));
      thumb.addEventListener('dragover', e => e.preventDefault());
      thumb.addEventListener('drop', e => {
        e.preventDefault();
        const from = parseInt(e.dataTransfer.getData('idx'), 10);
        const to = parseInt(thumb.dataset.index, 10);
        if (!isNaN(from) && !isNaN(to) && from !== to) this.reorder(from, to);
      });
    }

    /* ---- auto-save ---- */
    _scheduleSave() {
      const s = this.slide(); const id = s.id;
      this.on('save', 'saving');
      clearTimeout(this.saveTimers[id]);
      this.saveTimers[id] = setTimeout(() => this._saveSlide(s), 1400);
    }
    async _saveSlide(s) {
      try {
        const resp = await Auth.apiFetch(`${this.api}/slides/${s.id}/`, {
          method: 'PATCH',
          body: JSON.stringify({ elements: s.elements, notes: s.notes || '',
            background: s.background || {}, layout: s.layout }),
        });
        if (!resp || !resp.ok) { this.on('save', 'error'); return; }
        this.on('save', 'saved');
      } catch (e) { this.on('save', 'error'); }
    }

    async saveTitle(title) {
      this.deck.title = title;
      await Auth.apiFetch(this.api + '/',
        { method: 'PATCH', body: JSON.stringify({ title }) });
    }
    async snapshotVersion(label) {
      await Auth.apiFetch(this.api + '/versions/',
        { method: 'POST', body: JSON.stringify({ label: label || '' }) });
      this.on('save', 'saved');
    }

    /* ---- undo/redo (whole-slide snapshots) ---- */
    _snapshot() {
      this.undoStack.push(JSON.stringify(this.slide().elements));
      if (this.undoStack.length > 50) this.undoStack.shift();
      this.redoStack = [];
    }
    _commit() { this._scheduleSave(); }
    undo() {
      if (!this.undoStack.length) return;
      this.redoStack.push(JSON.stringify(this.slide().elements));
      this.slide().elements = JSON.parse(this.undoStack.pop());
      this.selId = null; this.renderStage(); this._scheduleSave();
    }
    redo() {
      if (!this.redoStack.length) return;
      this.undoStack.push(JSON.stringify(this.slide().elements));
      this.slide().elements = JSON.parse(this.redoStack.pop());
      this.selId = null; this.renderStage(); this._scheduleSave();
    }
  }

  window.StudioEditor = Editor;
})();
