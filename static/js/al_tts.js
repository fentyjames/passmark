/* ─────────────────────────────────────────────────────────────────────────
 * AlTTS — shared text-to-speech controller for the AI Tutor.
 *
 * One source of truth for spoken replies and voice settings, used by BOTH the
 * floating popup window (ai_tutor.js) and the /ai-tutor/ page (chat.html).
 *
 * Browser speech synthesis only exposes the voices installed on the device and
 * has no semantic "child / adult" categories, so the four user-facing voices are
 * VOICE PROFILES: each resolves to the best available installed voice (matched by
 * name + gender heuristic) and is shaped with pitch/rate. Child = a real
 * same-gender voice pitched up and spoken a little faster.
 *
 * Adding a voice or language = append to VOICE_PROFILES. No structural change.
 *
 * Persistence: localStorage (instant, offline) + server merge endpoint
 * /api/v1/users/ai-tts-prefs/ (follows the account across devices).
 *
 * Sync: every change dispatches a window `al:tts-change` event so the window and
 * the page reflect each other instantly (they are separate Alpine components in
 * the same document, where the `storage` event does not fire). `storage` still
 * covers cross-tab sync.
 * ───────────────────────────────────────────────────────────────────────── */
(function () {
  'use strict';
  if (window.AlTTS) return;

  var LS_KEY = 'al_tts_prefs';
  var SERVER_URL = '/api/v1/users/ai-tts-prefs/';
  var SAMPLE = 'Hi! This is how I sound. I can read the tutor’s answers aloud for you.';

  /* Voice profiles — order is the order shown in the selector.
   * pitch/rate are the BASE shaping for the profile; the user sliders multiply
   * on top of these. `match` are case-insensitive substrings of preferred
   * installed voice names; gender drives the heuristic fallback. */
  var VOICE_PROFILES = [
    {
      id: 'adult-female', label: 'Adult Female', icon: '👩',
      category: 'adult', gender: 'female', age: 'adult', lang: 'en',
      rate: 1.0, pitch: 1.0,
      match: ['samantha', 'zira', 'hazel', 'susan', 'catherine', 'karen', 'moira', 'tessa', 'victoria', 'fiona', 'female', 'aria', 'jenny', 'sonia'],
    },
    {
      id: 'adult-male', label: 'Adult Male', icon: '👨',
      category: 'adult', gender: 'male', age: 'adult', lang: 'en',
      rate: 1.0, pitch: 0.92,
      match: ['david', 'mark', 'george', 'daniel', 'alex', 'fred', 'guy', 'james', 'ryan', 'aaron', 'tom', 'male'],
    },
    {
      id: 'child-female', label: 'Child Female', sub: '10–16 yrs', icon: '👧',
      category: 'child', gender: 'female', age: 'child', lang: 'en',
      rate: 1.08, pitch: 1.7,
      match: ['samantha', 'zira', 'hazel', 'susan', 'catherine', 'karen', 'tessa', 'victoria', 'female', 'aria', 'jenny'],
    },
    {
      id: 'child-male', label: 'Child Male', sub: '10–16 yrs', icon: '👦',
      category: 'child', gender: 'male', age: 'child', lang: 'en',
      rate: 1.06, pitch: 1.55,
      match: ['david', 'mark', 'george', 'daniel', 'alex', 'guy', 'james', 'ryan', 'tom', 'male'],
    },
  ];

  /* Name heuristics for gender when a profile's `match` list misses. */
  var MALE_HINTS = ['david', 'mark', 'george', 'daniel', 'alex', 'fred', 'guy', 'james', 'ryan', 'aaron', 'tom', 'paul', 'eric', 'rishi', ' male', 'man'];
  var FEMALE_HINTS = ['samantha', 'zira', 'hazel', 'susan', 'catherine', 'karen', 'moira', 'tessa', 'victoria', 'fiona', 'aria', 'jenny', 'sonia', 'female', 'woman', 'girl'];

  var DEFAULTS = { profileId: 'adult-female', rate: 1, pitch: 1, volume: 1 };

  function clamp(n, lo, hi) { n = parseFloat(n); if (isNaN(n)) return lo; return Math.min(hi, Math.max(lo, n)); }

  /* base.html defines `Auth` as a top-level `const` in a classic script — it is
   * reachable as a bareword from other classic scripts but is NOT `window.Auth`.
   * Resolve it defensively (guarding the ReferenceError if it isn't loaded yet). */
  function getAuth() {
    try { if (typeof Auth !== 'undefined' && Auth && Auth.apiFetch) return Auth; } catch (e) {}
    if (typeof window !== 'undefined' && window.Auth && window.Auth.apiFetch) return window.Auth;
    return null;
  }

  var AlTTS = {
    supported: typeof window !== 'undefined' && 'speechSynthesis' in window,
    _state: Object.assign({}, DEFAULTS),
    _voices: [],
    _speakingId: null,
    _saveTimer: null,

    profiles: function () { return VOICE_PROFILES.slice(); },
    getState: function () { return Object.assign({}, this._state); },
    profileById: function (id) { return VOICE_PROFILES.filter(function (p) { return p.id === id; })[0] || VOICE_PROFILES[0]; },

    init: function () {
      if (this._inited) return; this._inited = true;
      // localStorage first — instant + offline.
      try {
        var raw = localStorage.getItem(LS_KEY);
        if (raw) this._apply(JSON.parse(raw), false);
      } catch (e) {}
      this._loadVoices();
      if (this.supported && typeof speechSynthesis !== 'undefined') {
        try { speechSynthesis.onvoiceschanged = this._loadVoices.bind(this); } catch (e) {}
      }
      // Cross-tab sync.
      window.addEventListener('storage', function (e) {
        if (e.key === LS_KEY && e.newValue) {
          try { AlTTS._apply(JSON.parse(e.newValue), false); AlTTS._emit(); } catch (er) {}
        }
      });
      // Server copy (account-level) — wins if present, mirrored back to local.
      this._loadServer();
    },

    _loadVoices: function () {
      if (!this.supported) return;
      try { this._voices = speechSynthesis.getVoices() || []; } catch (e) { this._voices = []; }
      this._emit();   // resolved voice names may have just become available
    },

    _loadServer: function () {
      var A = getAuth();
      if (!A || (A.anonPublic && A.anonPublic())) return;
      A.apiFetch(SERVER_URL).then(function (res) {
        if (!res || !res.ok) return res;
        return res.json().then(function (d) {
          if (d && d.profileId) { AlTTS._apply(d, false); AlTTS._saveLocal(); AlTTS._emit(); }
        });
      }).catch(function () {});
    },

    _apply: function (obj, fromUser) {
      obj = obj || {};
      var s = this._state;
      if (obj.profileId && VOICE_PROFILES.some(function (p) { return p.id === obj.profileId; })) s.profileId = obj.profileId;
      if (obj.rate != null) s.rate = clamp(obj.rate, 0.5, 2);
      if (obj.pitch != null) s.pitch = clamp(obj.pitch, 0, 2);
      if (obj.volume != null) s.volume = clamp(obj.volume, 0, 1);
    },

    /* ── voice resolution + graceful fallback ─────────────────────────── */
    resolveVoice: function (profile) {
      profile = profile || this.profileById(this._state.profileId);
      var voices = this._voices || [];
      if (!voices.length) return null;
      var en = voices.filter(function (v) { return /^en/i.test(v.lang || ''); });
      var pool = en.length ? en : voices;
      var lc = function (v) { return (v.name || '').toLowerCase(); };
      // 1) preferred names for this profile
      for (var i = 0; i < profile.match.length; i++) {
        var needle = profile.match[i];
        for (var j = 0; j < pool.length; j++) { if (lc(pool[j]).indexOf(needle) !== -1) return pool[j]; }
      }
      // 2) gender heuristic
      var hints = profile.gender === 'male' ? MALE_HINTS : FEMALE_HINTS;
      for (var k = 0; k < pool.length; k++) {
        var name = lc(pool[k]);
        for (var h = 0; h < hints.length; h++) { if (name.indexOf(hints[h]) !== -1) return pool[k]; }
      }
      // 3) any en / default voice
      var def = pool.filter(function (v) { return v.default; })[0];
      return def || pool[0] || null;
    },

    /* Human label for the resolved device voice (or a hint that it's simulated). */
    resolvedLabel: function (profileId) {
      if (!this.supported) return 'Not supported';
      if (!this._voices.length) return 'Loading…';
      var p = this.profileById(profileId);
      var v = this.resolveVoice(p);
      if (!v) return 'Device default';
      var simulated = p.age === 'child';
      return v.name + (simulated ? ' · simulated' : '');
    },

    /* ── setters (persist + broadcast) ────────────────────────────────── */
    setProfile: function (id) { this._apply({ profileId: id }, true); this._persist(); },
    setRate: function (v) { this._apply({ rate: v }, true); this._persist(); },
    setPitch: function (v) { this._apply({ pitch: v }, true); this._persist(); },
    setVolume: function (v) { this._apply({ volume: v }, true); this._persist(); },
    reset: function () { this._state = Object.assign({}, DEFAULTS); this._persist(); },

    _persist: function () { this._saveLocal(); this._saveServer(); this._emit(); },

    _saveLocal: function () { try { localStorage.setItem(LS_KEY, JSON.stringify(this._state)); } catch (e) {} },

    _saveServer: function () {
      clearTimeout(this._saveTimer);
      var body = JSON.stringify(this._state);
      this._saveTimer = setTimeout(function () {
        var A = getAuth();
        if (!A) return;
        A.apiFetch(SERVER_URL, { method: 'PUT', body: body }).catch(function () {});
      }, 500);
    },

    _emit: function () {
      try { window.dispatchEvent(new CustomEvent('al:tts-change', { detail: this.getState() })); } catch (e) {}
    },

    /* ── content preprocessing ────────────────────────────────────────────
     * AI replies and chat messages are Markdown and frequently contain code,
     * HTML and programming symbols. Spoken verbatim, a TTS voice mangles those
     * (reading "asterisk asterisk", spelling out `{}`/`=>`, narrating URLs and
     * code line by line). cleanForSpeech strips all non-natural-language markup
     * and code, keeping only meaningful prose with its sentence punctuation so
     * the narration sounds human. Idempotent + safe on plain text.
     * ─────────────────────────────────────────────────────────────────────── */
    cleanForSpeech: function (raw) {
      var t = String(raw == null ? '' : raw);
      if (!t) return '';
      t = t.replace(/\r\n?/g, '\n');

      // 1) Fenced code blocks (``` … ``` / ~~~ … ~~~, incl. language hint) — skip
      //    entirely; an unclosed fence drops to end of text.
      t = t.replace(/```[\s\S]*?```/g, ' ')
           .replace(/~~~[\s\S]*?~~~/g, ' ')
           .replace(/```[\s\S]*$/g, ' ')
           .replace(/~~~[\s\S]*$/g, ' ');

      // 2) Images: keep the alt text, drop the URL.  ![alt](url) -> alt
      t = t.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1');
      // 3) Links: keep the visible label, drop the URL.  [label](url) -> label
      t = t.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
           .replace(/\[([^\]]+)\]\[[^\]]*\]/g, '$1');
      // 4) Inline code: keep the inner word (often a real term), drop backticks.
      t = t.replace(/`+([^`]*)`+/g, '$1');

      // 5) HTML / XML tags + comments -> removed (any inner text is kept).
      t = t.replace(/<!--[\s\S]*?-->/g, ' ')
           .replace(/<\/?[a-zA-Z][^>]*>/g, ' ');
      // 6) HTML entities -> readable equivalents.
      t = t.replace(/&nbsp;/gi, ' ')
           .replace(/&amp;/gi, ' and ')
           .replace(/&lt;/gi, ' ').replace(/&gt;/gi, ' ')
           .replace(/&quot;/gi, '"').replace(/&#39;|&apos;/gi, "'")
           .replace(/&#\d+;/g, ' ').replace(/&[a-z]+;/gi, ' ');

      // 7) Bare URLs / emails -> dropped (never read a raw link aloud).
      t = t.replace(/\bhttps?:\/\/[^\s)]+/gi, ' ')
           .replace(/\bwww\.[^\s)]+/gi, ' ')
           .replace(/\b[\w.+-]+@[\w-]+\.[\w.-]+\b/g, ' ');

      // 8) Line-level block markers (headings, lists, quotes, rules, tables).
      var lines = t.split('\n');
      var parts = [];
      for (var i = 0; i < lines.length; i++) {
        var line = lines[i].replace(/^\s+|\s+$/g, '');
        if (!line) continue;
        // Horizontal rule (---, ***, ___) -> skip.
        if (/^([-*_])(?:\s*\1){2,}$/.test(line)) continue;
        // Table separator row (|---|:--:|) -> skip.
        if (line.indexOf('|') !== -1 && /^[\s:|-]+$/.test(line) && line.indexOf('-') !== -1) continue;

        var structural = false;
        var m = line.match(/^#{1,6}\s+(.*)$/);          // ATX heading
        if (m) { line = m[1]; structural = true; }
        line = line.replace(/^(?:\s*>)+\s?/, '');         // blockquote(s)
        // Ordered list item -> KEEP the number so it is read aloud
        // ("1. Education, 2. Communication"); bullet markers (-, *, +) carry no
        // spoken meaning, so they are dropped but the item text is kept.
        var om = line.match(/^(\d+)[.)]\s+(.*)$/);
        if (om) { line = om[1] + '. ' + om[2]; structural = true; }
        else {
          var um = line.match(/^[-*+]\s+(.*)$/);
          if (um) { line = um[1]; structural = true; }
        }
        if (line.indexOf('|') !== -1) {                   // table row -> comma list
          var cells = line.split('|').map(function (c) { return c.replace(/^\s+|\s+$/g, ''); })
                          .filter(function (c) { return c.length; });
          if (cells.length) line = cells.join(', ');
        }

        // 9) Inline emphasis -> keep inner text; remaining markup/code symbols
        //    -> spaces. Natural punctuation ( . , ! ? : ' " ( ) - … ) is kept.
        line = line.replace(/(\*\*|__)(.*?)\1/g, '$2')    // bold
                   .replace(/(\*|_)(.*?)\1/g, '$2')        // italic
                   .replace(/~~(.*?)~~/g, ' ');            // strikethrough = retracted -> skip
        line = line.replace(/[`*_#~^=<>{}\[\]|\\/@+]/g, ' '); // symbol noise
        line = line.replace(/\s*;\s*/g, ', ');            // semicolon -> comma pause
        line = line.replace(/\s{2,}/g, ' ').replace(/^\s+|\s+$/g, '');
        if (!line) continue;
        // Headings / list items get a trailing pause so they don't run together.
        if (structural && !/[.!?:,]$/.test(line)) line += '.';
        parts.push(line);
      }

      // 10) Join + tidy punctuation spacing.
      var result = parts.join(' ')
        .replace(/\(\s*\)/g, ' ')              // empty parens left by stripped code
        .replace(/\s+([.,!?:;])/g, '$1')       // no space before punctuation
        .replace(/([.,!?:;])\1+/g, '$1')       // collapse duplicated punctuation
        .replace(/\s{2,}/g, ' ')
        .replace(/^\s+|\s+$/g, '');
      return result;
    },

    /* ── speaking ─────────────────────────────────────────────────────── */
    _utter: function (text, profile) {
      var s = this._state;
      var u = new SpeechSynthesisUtterance(String(text || ''));
      var v = this.resolveVoice(profile);
      if (v) { u.voice = v; u.lang = v.lang; }
      u.rate = clamp(profile.rate * s.rate, 0.1, 2.5);
      u.pitch = clamp(profile.pitch * s.pitch, 0, 2);
      u.volume = clamp(s.volume, 0, 1);
      return u;
    },

    /* Speak arbitrary text in the current voice. `id` lets callers track/toggle. */
    speak: function (text, opts) {
      opts = opts || {};
      if (!this.supported) { if (opts.onerror) opts.onerror(); return null; }
      var id = opts.id != null ? opts.id : 'tts';
      // toggle: same id already speaking -> stop
      if (this._speakingId === id) { this.cancel(); return null; }
      this.cancel();
      // Strip Markdown / code / HTML / symbol noise unless the caller opts out.
      var clean = opts.raw ? String(text == null ? '' : text) : this.cleanForSpeech(text);
      if (!clean) {                 // nothing speakable (e.g. a code-only reply)
        if (opts.onend) opts.onend();
        return null;
      }
      var u = this._utter(clean, this.profileById(this._state.profileId));
      var self = this;
      this._speakingId = id;
      if (opts.onstart) opts.onstart();
      u.onend = function () { if (self._speakingId === id) { self._speakingId = null; if (opts.onend) opts.onend(); } };
      u.onerror = function () { if (self._speakingId === id) { self._speakingId = null; if (opts.onerror) opts.onerror(); } };
      try { speechSynthesis.speak(u); } catch (e) { this._speakingId = null; if (opts.onerror) opts.onerror(); }
      return id;
    },

    /* Preview a specific profile (does NOT change the selection). */
    preview: function (profileId) {
      if (!this.supported) return;
      this.cancel();
      var u = this._utter(SAMPLE, this.profileById(profileId));
      this._speakingId = 'preview:' + profileId;
      var self = this;
      u.onend = u.onerror = function () { if (self._speakingId === 'preview:' + profileId) self._speakingId = null; };
      try { speechSynthesis.speak(u); } catch (e) { this._speakingId = null; }
    },

    isSpeaking: function (id) { return this._speakingId === id; },

    cancel: function () {
      if (!this.supported) return;
      try { speechSynthesis.cancel(); } catch (e) {}
      this._speakingId = null;
    },
  };

  window.AlTTS = AlTTS;
  if (document.readyState !== 'loading') AlTTS.init();
  else document.addEventListener('DOMContentLoaded', function () { AlTTS.init(); });
})();
