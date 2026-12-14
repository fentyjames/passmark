/* ──────────────────────────────────────────────────────────────────────
   Global Chat pop-out window — available on every page.
   (markup: templates/partials/chat_window.html)

     AlChat.open()    show / restore the floating window
     AlChat.close()   hide it (iframe state retained while loaded)
     AlChat.toggle()  open if closed, close if open

   The window hosts the full /chat/ page inside an <iframe src="/chat/?embed=1">,
   so every chat feature (rooms, live WebSocket, attachments, the per-file
   delete + PDF thumbnails) is reused as-is. Same-origin, so the iframe shares
   the parent's localStorage auth tokens.

   Mirrors the AlAiTutor convention: a thin window.* event dispatcher plus an
   Alpine component for the draggable / resizable shell. Visually distinct from
   the AI Tutor (teal accent + chat-bubble icon) so the two are never confused.
────────────────────────────────────────────────────────────────────── */
(function () {
  const WIN_KEY = 'al_chat_win';      // persisted geometry {left, top, width, height}
  const OPEN_KEY = 'al_chat_open';    // persist open-state across navigation
  const SRC = '/chat/?embed=1';

  window.AlChat = {
    open() { window.dispatchEvent(new CustomEvent('al:chat-open')); },
    close() { window.dispatchEvent(new CustomEvent('al:chat-close')); },
    toggle() { window.dispatchEvent(new CustomEvent('al:chat-toggle')); },
  };

  window.alChatWindow = function () {
    return {
      open: false,
      maximized: false,
      minimized: false,
      loaded: false,     // iframe src set (lazy, on first open)
      ready: false,      // iframe finished loading
      _ro: null, _roT: null,

      init() {
        // Alpine can run init() twice; wire window listeners only once so the
        // toggle events don't register twice (duplicates would cancel pairwise).
        // NB: use a component-unique flag name — a generic `_wired` collides
        // with the AI-tutor window component and is read as already-true through
        // Alpine's scope resolution, silently skipping this whole body.
        if (this._cwWired) return;
        this._cwWired = true;

        window.addEventListener('al:chat-open', () => this.show());
        window.addEventListener('al:chat-close', () => this.hide());
        window.addEventListener('al:chat-toggle', () => this.open ? this.hide() : this.show());

        window.addEventListener('keydown', (e) => {
          // Esc closes only when focus is on the parent doc; keystrokes inside
          // the iframe fire in its own document and never reach here.
          if (e.key === 'Escape' && this.open && !this.minimized) this.hide();
        });

        window.addEventListener('resize', () => { if (this.open) this.clampToViewport(); });

        // Re-apply the correct mode when crossing the mobile breakpoint.
        window.addEventListener('al:viewport-change', (e) => {
          if (!this.open) return;
          if (e.detail && e.detail.isMobile) this._clearGeom();
          else this.$nextTick(() => { this.restoreGeometry(); this.clampToViewport(); });
        });

        // Persist open-state so the window survives page navigation.
        if (localStorage.getItem(OPEN_KEY) === '1') this.$nextTick(() => this.show());
      },

      show() {
        this.open = true; this.minimized = false;
        try { localStorage.setItem(OPEN_KEY, '1'); } catch (e) {}
        if (!this.loaded) {
          this.loaded = true;
          this.$nextTick(() => { const f = this.$refs.frame; if (f && !f.getAttribute('src')) f.src = SRC; });
        }
        this.restoreGeometry();
        this.$nextTick(() => { this.clampToViewport(); this.watchResize(); });
      },

      hide() {
        this.open = false;
        try { localStorage.setItem(OPEN_KEY, '0'); } catch (e) {}
      },

      reload() { const f = this.$refs.frame; if (f) { this.ready = false; f.src = SRC; } },
      openFull() { window.location.href = '/chat/'; },

      /* ── geometry: drag, resize, persist (mirrors AlAiTutor) ──────── */

      _clearGeom(win) {
        win = win || this.$refs.win; if (!win) return;
        ['left', 'top', 'right', 'bottom', 'width', 'height'].forEach(p => win.style.removeProperty(p));
      },

      restoreGeometry() {
        const win = this.$refs.win;
        if (!win) return;
        if (window.AlViewport && AlViewport.isMobile) { this._clearGeom(win); return; }
        let g = null;
        try { g = JSON.parse(localStorage.getItem(WIN_KEY) || 'null'); } catch (e) {}
        if (g && typeof g.left === 'number') {
          win.style.left = g.left + 'px';
          win.style.top = g.top + 'px';
          win.style.right = 'auto'; win.style.bottom = 'auto';
          if (g.width) win.style.width = g.width + 'px';
          if (g.height) win.style.height = g.height + 'px';
        }
      },

      saveGeometry() {
        const win = this.$refs.win;
        if (!win || this.maximized || (window.AlViewport && AlViewport.isMobile)) return;
        const r = win.getBoundingClientRect();
        try {
          localStorage.setItem(WIN_KEY, JSON.stringify({
            left: Math.round(r.left), top: Math.round(r.top),
            width: Math.round(r.width), height: Math.round(r.height),
          }));
        } catch (e) {}
      },

      clampToViewport() {
        const win = this.$refs.win;
        if (!win) return;
        if (window.AlViewport && AlViewport.isMobile) return;
        const r = win.getBoundingClientRect();
        let left = r.left, top = r.top;
        left = Math.max(8 - r.width * 0.6, Math.min(window.innerWidth - 60, left));
        top = Math.max(0, Math.min(window.innerHeight - 48, top));
        win.style.left = left + 'px';
        win.style.top = top + 'px';
        win.style.right = 'auto'; win.style.bottom = 'auto';
      },

      startDrag(e) {
        if (this.maximized || (window.AlViewport && AlViewport.isMobile)) return;
        if (e.target.closest('button, select, a, input')) return;
        const win = this.$refs.win;
        const rect = win.getBoundingClientRect();
        win.style.left = rect.left + 'px';
        win.style.top = rect.top + 'px';
        win.style.right = 'auto'; win.style.bottom = 'auto';
        const ox = e.clientX - rect.left, oy = e.clientY - rect.top;
        // While dragging, the iframe would swallow pointer events — block it.
        const frame = this.$refs.frame;
        if (frame) frame.style.pointerEvents = 'none';
        const move = (ev) => {
          win.style.left = Math.max(8 - rect.width * 0.6, Math.min(window.innerWidth - 60, ev.clientX - ox)) + 'px';
          win.style.top = Math.max(0, Math.min(window.innerHeight - 48, ev.clientY - oy)) + 'px';
        };
        const up = () => {
          document.removeEventListener('pointermove', move);
          document.removeEventListener('pointerup', up);
          document.removeEventListener('pointercancel', up);
          if (frame) frame.style.pointerEvents = '';
          this.saveGeometry();
        };
        document.addEventListener('pointermove', move);
        document.addEventListener('pointerup', up);
        document.addEventListener('pointercancel', up);
      },

      watchResize() {
        const win = this.$refs.win;
        if (!win || this._ro || !window.ResizeObserver) return;
        this._ro = new ResizeObserver(() => {
          clearTimeout(this._roT);
          this._roT = setTimeout(() => { if (this.open) this.saveGeometry(); }, 250);
        });
        this._ro.observe(win);
      },

      toggleMaximize() {
        this.maximized = !this.maximized;
        if (!this.maximized) this.$nextTick(() => { this.restoreGeometry(); this.clampToViewport(); });
      },
      toggleMinimize() { this.minimized = !this.minimized; },
    };
  };
})();
