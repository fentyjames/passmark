/* ════════════════════════════════════════════════════════════════
   Global AI Tutor pop-out window
   (markup: templates/partials/ai_tutor_window.html)

   Open programmatically from any page:
     AlAiTutor.open()      show / restore the floating window
     AlAiTutor.close()     hide it (state retained in memory)
     AlAiTutor.toggle()    open if closed, close if open

   Shares one conversation with the /ai-tutor/ page: both read the
   latest chat session from /api/ai-tutor/chat-sessions/ and write to
   the same send_message endpoint.

   Mirrors the AlPdf convention: a thin window.* event dispatcher plus
   an Alpine component mounted once in base.html.
════════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  const WIN_KEY = 'al_ai_win';      // persisted geometry {left, top, width, height}
  const OPEN_KEY = 'al_ai_open';    // persist open-state so it survives navigation

  window.AlAiTutor = {
    open() { window.dispatchEvent(new CustomEvent('al:ai-open')); },
    close() { window.dispatchEvent(new CustomEvent('al:ai-close')); },
    toggle() { window.dispatchEvent(new CustomEvent('al:ai-toggle')); },
  };

  function renderMd(text) {
    try {
      var raw = window.marked ? marked.parse(text || '') : escapeHtml(text || '');
      return (window.DOMPurify && typeof DOMPurify.sanitize === 'function')
        ? DOMPurify.sanitize(raw)
        : raw;
    } catch {
      return escapeHtml(text || '');
    }
  }
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
  }

  window.alAiTutorWindow = function () {
    return {
      open: false, minimized: false, maximized: false,
      // chat state mirrors window.AlAi (the shared engine) — see _syncAi().
      messages: [], input: '', thinking: false, sessionId: null,
      sessions: [], showHistory: false, renamingId: null, renameText: '',
      recording: false, recSecs: 0, _voice: null, _recBase: '', speakingId: null,
      voiceState: 'idle', voiceErr: '',
      showTools: false, showTransOpts: false, transLang: '', hasLesson: false,
      showVoice: false, tts: { profileId: 'adult-female', rate: 1, pitch: 1, volume: 1 },
      ttsProfiles: [], ttsLabels: {},
      models: [], model: '',
      get sttSupported() { return !!(window.AlVoiceBar && AlVoiceBar.supported); },
      get recTime() { return window.AlVoiceBar ? AlVoiceBar.fmt(this.recSecs) : '0:00'; },
      get ttsSupported() { return typeof window !== 'undefined' && 'speechSynthesis' in window; },
      get lessonCtx() { return (typeof window !== 'undefined' && window.__lessonCtx) || null; },
      suggestions: [
        'Explain this topic in simple terms',
        'Give me a worked example',
        'Quiz me on what I just learned',
        'Summarise the key points',
      ],

      init() {
        // Alpine can run init() twice (the <html> x-data double-init gotcha);
        // guard so window listeners aren't registered twice — duplicate toggle
        // listeners would cancel each other out (open then immediately close).
        if (this._wired) return;
        this._wired = true;
        // While a super admin has the AI tutor off, opening it explains why instead.
        const showOrExplain = () => (window.AL_AI_ENABLED === false ? window.alAiOff() : this.show());
        window.addEventListener('al:ai-open', showOrExplain);
        window.addEventListener('al:ai-close', () => this.hide());
        window.addEventListener('al:ai-toggle', () => this.open ? this.hide() : showOrExplain());
        // Mirror the shared AI engine; re-render whenever any surface changes it.
        this.input = (window.AlAi && AlAi.state.draft) || '';
        this._syncAi();
        window.addEventListener('al:ai-change', () => this._syncAi());
        // Re-apply the correct mode when crossing the mobile breakpoint
        // (e.g. tablet rotation) while the window is open.
        window.addEventListener('al:viewport-change', (e) => {
          if (!this.open) return;
          if (e.detail && e.detail.isMobile) this._clearGeom();
          else this.$nextTick(() => { this.restoreGeometry(); this.clampToViewport(); });
        });
        window.addEventListener('keydown', (e) => {
          if (e.key === 'Escape' && this.open && !this.isTopPdfOpen()) {
            if (this.recording) this.voiceCancel(); else this.hide();
          }
        });
        // lessonCtx is a non-reactive global set async by the lesson player;
        // mirror it into a reactive flag so the "This lesson" chip can appear.
        ['lesson-changed', 'lesson-swap', 'lesson-loaded'].forEach(ev =>
          window.addEventListener(ev, () => { this.hasLesson = !!window.__lessonCtx; }));
        // Remember the last text selected OUTSIDE the window, so "Explain
        // selection" still works after the click collapses the live selection.
        document.addEventListener('selectionchange', () => {
          try {
            const s = window.getSelection();
            const t = (s && s.toString() || '').trim();
            if (!t) return;
            const a = s.anchorNode, el = a && (a.nodeType === 1 ? a : a.parentElement);
            if (el && el.closest && el.closest('#al-ai-win')) return;   // ignore in-window selections
            this._lastSelection = t;
          } catch {}
        });
        // Shared TTS controller — keep the panel reflecting settings changed
        // anywhere (here, the /ai-tutor/ page, another tab).
        this.ttsProfiles = (window.AlTTS && AlTTS.profiles()) || [];
        this._syncTts();
        window.addEventListener('al:tts-change', () => this._syncTts());
        // Persist "open" across navigation: re-show on page load if the user
        // had it open — only an explicit close clears it.
        if (localStorage.getItem(OPEN_KEY) === '1') this.$nextTick(() => this.show());
      },

      // Pull the latest chat state from the shared engine into this view.
      _syncAi() {
        if (!window.AlAi) return;
        const s = AlAi.state;
        this.messages = s.messages.slice();
        this.sessionId = s.sessionId;
        this.sessions = s.sessions.slice();
        this.models = s.models.slice();
        this.thinking = s.thinking;
        if (s.model) this.model = s.model;
        this.$nextTick(() => { this.scrollBottom(); this.enhanceCode(); });
      },

      /* ── voice (text-to-speech) settings, via shared window.AlTTS ───── */

      _syncTts() {
        if (!window.AlTTS) return;
        this.tts = AlTTS.getState();
        const labels = {};
        (this.ttsProfiles.length ? this.ttsProfiles : AlTTS.profiles()).forEach(p => { labels[p.id] = AlTTS.resolvedLabel(p.id); });
        this.ttsLabels = labels;
      },
      get ttsReady() { return !!window.AlTTS && AlTTS.supported; },
      toggleVoicePanel() {
        this.showVoice = !this.showVoice;
        if (this.showVoice) { this.showTools = false; this.showHistory = false; this._syncTts(); }
      },
      pickVoice(id) { if (window.AlTTS) AlTTS.setProfile(id); },
      previewVoice(id) { if (window.AlTTS) AlTTS.preview(id); },
      setTtsRate(v) { if (window.AlTTS) AlTTS.setRate(v); },
      setTtsPitch(v) { if (window.AlTTS) AlTTS.setPitch(v); },
      setTtsVolume(v) { if (window.AlTTS) AlTTS.setVolume(v); },
      resetTts() { if (window.AlTTS) AlTTS.reset(); },

      isTopPdfOpen() {
        const pdf = document.getElementById('alpdf');
        return !!(pdf && pdf.style.display !== 'none' && pdf.offsetParent !== null
                  && pdf.classList.contains('overlay'));
      },

      async show() {
        this.open = true; this.minimized = false;
        try { localStorage.setItem(OPEN_KEY, '1'); } catch {}
        this.hasLesson = !!(typeof window !== 'undefined' && window.__lessonCtx);
        this.restoreGeometry();
        if (window.AlAi) await AlAi.boot();
        this.$nextTick(() => {
          this.clampToViewport(); this.watchResize();
          this.scrollBottom(); this.enhanceCode(); this.focusInput();
        });
      },

      hide() {
        this.open = false;
        try { localStorage.setItem(OPEN_KEY, '0'); } catch {}
        if (window.AlTTS) AlTTS.cancel();
        else if (this.ttsSupported) { try { window.speechSynthesis.cancel(); } catch {} }
        this.speakingId = null;
        if (this.recording) this.voiceCancel();
      },

      focusInput() { const el = this.$refs.input; if (el) el.focus(); },

      /* ── geometry: drag, resize, persist ─────────────────────────── */

      _clearGeom(win) {
        win = win || this.$refs.win; if (!win) return;
        ['left', 'top', 'right', 'bottom', 'width', 'height'].forEach(p => win.style.removeProperty(p));
      },

      restoreGeometry() {
        const win = this.$refs.win;
        if (!win) return;
        if (window.AlViewport && AlViewport.isMobile) { this._clearGeom(win); return; }
        let g = null;
        try { g = JSON.parse(localStorage.getItem(WIN_KEY) || 'null'); } catch {}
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
        if (!r.width || !r.height) return;   // hidden — nothing meaningful to persist
        try {
          localStorage.setItem(WIN_KEY, JSON.stringify({
            left: Math.round(r.left), top: Math.round(r.top),
            width: Math.round(r.width), height: Math.round(r.height),
          }));
        } catch {}
      },

      clampToViewport() {
        const win = this.$refs.win;
        if (!win) return;
        if (window.AlViewport && AlViewport.isMobile) return;
        const r = win.getBoundingClientRect();
        // Not laid out yet (x-show still hidden, e.g. the auto-show race on
        // page load): clamping a zero rect would pin the window to (8, 0).
        if (!r.width || !r.height) return;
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
        const move = (ev) => {
          win.style.left = Math.max(8 - rect.width * 0.6, Math.min(window.innerWidth - 60, ev.clientX - ox)) + 'px';
          win.style.top = Math.max(0, Math.min(window.innerHeight - 48, ev.clientY - oy)) + 'px';
        };
        const up = () => {
          document.removeEventListener('pointermove', move);
          document.removeEventListener('pointerup', up);
          document.removeEventListener('pointercancel', up);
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
      toggleMinimize() { this.minimized = !this.minimized; if (!this.minimized) this.$nextTick(() => this.scrollBottom()); },

      /* ── chat (delegated to the shared window.AlAi engine) ───────── */

      saveModel() { if (window.AlAi) AlAi.setModel(this.model); },

      loadSessions() { if (window.AlAi) AlAi.loadSessions(); },

      newChat() {
        this.input = ''; this.showHistory = false; this.renamingId = null;
        if (window.AlAi) AlAi.newChat();
        this.$nextTick(() => this.focusInput());
      },

      switchSession(id) {
        this.showHistory = false;
        if (window.AlAi) AlAi.switchSession(id);
      },

      startRename(s) { this.renamingId = s.id; this.renameText = s.title; },
      commitRename(s) {
        const title = (this.renameText || '').trim();
        this.renamingId = null;
        if (window.AlAi) AlAi.rename(s, title);
      },

      deleteSession(s) { if (window.AlAi) AlAi.deleteSession(s); },

      exportChat() { if (window.AlAi) AlAi.exportChat(); },

      async send() {
        const text = this.input.trim();
        if (!text || this.thinking) return;
        this.input = '';
        this.$nextTick(() => this.autoGrow());
        if (window.AlAi) await AlAi.send(text);
      },

      sendSuggestion(s) { if (window.AlAi) AlAi.send(s); },

      // Add a copy button to freshly rendered code blocks (local, no global marked mutation).
      enhanceCode() {
        const root = this.$refs.scroll;
        if (!root) return;
        root.querySelectorAll('pre').forEach(pre => {
          if (pre.dataset.enhanced) return;
          pre.dataset.enhanced = '1';
          const btn = document.createElement('button');
          btn.className = 'alai-copy'; btn.type = 'button'; btn.textContent = 'Copy';
          btn.addEventListener('click', () => {
            const code = pre.querySelector('code');
            navigator.clipboard.writeText(code ? code.innerText : pre.innerText).then(() => {
              btn.textContent = 'Copied'; setTimeout(() => { btn.textContent = 'Copy'; }, 1200);
            }).catch(() => {});
          });
          pre.appendChild(btn);
        });
      },

      copyMessage(content, ev) {
        const b = ev.currentTarget;   // capture now: currentTarget is null inside the async .then()
        navigator.clipboard.writeText(content || '').then(() => {
          if (!b) return;
          const t = b.textContent; b.textContent = '✓ Copied';
          setTimeout(() => { b.textContent = t; }, 1200);
        }).catch(() => {});
      },

      /* ── input: textarea auto-grow + Shift+Enter ─────────────────── */

      autoGrow() {
        if (window.AlAi) AlAi.setDraft(this.input);   // survive navigation
        const el = this.$refs.input;
        if (!el || el.tagName !== 'TEXTAREA') return;
        el.style.height = 'auto';
        el.style.height = Math.min(120, el.scrollHeight) + 'px';
      },
      onInputKey(e) {
        // On phones/tablets Enter inserts a newline — only the Send button submits.
        if (window.AlCoarsePointer && window.AlCoarsePointer()) return;
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this.send(); }
      },

      /* ── voice message (record bar → dictation → send) ───────────── */

      voiceStart() {
        if (this.recording) return;
        if (!this.sttSupported) {
          this.voiceErr = window.AlVoiceBar ? AlVoiceBar.errorText('unsupported') : 'Voice input is not supported here.';
          return;
        }
        this._recBase = this.input || '';
        this.recording = true; this.recSecs = 0; this.voiceState = 'requesting'; this.voiceErr = '';
        this.$nextTick(() => {
          this._voice = AlVoiceBar.start(this.$refs.wave, {
            onReady: () => { this.voiceState = 'recording'; },
            onTick: (s) => { this.recSecs = s; },
            onError: (kind) => {
              this.recording = false; this.recSecs = 0; this.voiceState = 'idle'; this._voice = null;
              this.input = this._recBase;
              this.voiceErr = AlVoiceBar.errorText(kind);
              this.$nextTick(() => { this.autoGrow(); this.focusInput(); });
            },
            onEnd: (reason, text) => {
              this.recording = false; this.recSecs = 0; this.voiceState = 'idle'; this._voice = null;
              if (reason === 'cancel') {
                this.input = this._recBase;
                this.$nextTick(() => { this.autoGrow(); this.focusInput(); });
                return;
              }
              const full = ((this._recBase ? this._recBase.trimEnd() + ' ' : '') + (text || '')).trim();
              if (full) {
                this.input = '';
                this.$nextTick(() => this.autoGrow());
                if (window.AlAi) AlAi.send(full);
              } else {
                this.input = this._recBase;
                this.$nextTick(() => { this.autoGrow(); this.focusInput(); });
              }
            },
          });
        });
      },
      voiceConfirm() { if (this._voice) this._voice.confirm(); },
      voiceCancel() { if (this._voice) this._voice.cancel(); else { this.recording = false; this.voiceState = 'idle'; } },
      clearVoiceErr() { if (this.voiceErr) this.voiceErr = ''; },

      /* ── read aloud (speech synthesis) ───────────────────────────── */

      speakMessage(msg) {
        if (window.AlTTS) {
          // Delegate to the shared controller so the selected voice/rate/pitch apply.
          if (AlTTS.isSpeaking(msg.id)) { AlTTS.cancel(); this.speakingId = null; return; }
          this.speakingId = msg.id;
          AlTTS.speak(msg.content || '', {
            id: msg.id,
            onend: () => { if (this.speakingId === msg.id) this.speakingId = null; },
            onerror: () => { if (this.speakingId === msg.id) this.speakingId = null; },
          });
          return;
        }
        if (!this.ttsSupported) return;
        if (this.speakingId === msg.id) { window.speechSynthesis.cancel(); this.speakingId = null; return; }
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(msg.content || '');
        u.onend = () => { if (this.speakingId === msg.id) this.speakingId = null; };
        u.onerror = () => { if (this.speakingId === msg.id) this.speakingId = null; };
        this.speakingId = msg.id;
        window.speechSynthesis.speak(u);
      },

      /* ── study tools (crafted prompts → the chat stream) ─────────── */

      quickTool(kind) { this.showTools = false; if (window.AlAi) AlAi.applyTool(kind); },

      toggleTranslate() {
        this.showTransOpts = !this.showTransOpts;
        if (this.showTransOpts) this.$nextTick(() => { const e = this.$refs.transInput; if (e) e.focus(); });
      },
      translateReply() {
        const lang = (this.transLang || '').trim();
        if (!lang) return;
        this.showTransOpts = false; this.showTools = false;
        if (window.AlAi) AlAi.translateLast(lang);
      },

      /* ── context-aware (selection + current lesson) ──────────────── */

      explainSelection() {
        let sel = '';
        try { sel = (window.getSelection && window.getSelection().toString() || '').trim(); } catch {}
        if (!sel) sel = this._lastSelection || '';
        this.showTools = false;
        if (!(window.AlAi && AlAi.explainText(sel))) {
          window.dispatchEvent(new CustomEvent('al:toast', {
            detail: { msg: 'Select some text on the page first, then click “Explain selection”.', type: 'info' },
          }));
        }
      },

      askAboutLesson() {
        this.showTools = false;
        if (window.AlAi) AlAi.askAboutLesson();
      },

      scrollBottom() { const el = this.$refs.scroll; if (el) el.scrollTop = el.scrollHeight; },

      formatTime(iso) {
        if (!iso) return '';
        return new Date(iso).toLocaleTimeString(document.documentElement.lang || undefined, { hour: '2-digit', minute: '2-digit' });
      },
    };
  };
})();
