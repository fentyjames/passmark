/* Exam hall (/exams/practice/ for signed-in users).
 *
 * Chooser from GET /api/v1/exam-bank/catalog/, then a server-side sitting:
 *   POST sessions/ -> GET sessions/<id>/ -> PATCH sessions/<id>/answers/ -> POST sessions/<id>/submit/
 * The clock is the SERVER's: remaining = deadline_at - (Date.now() + offset), where
 * offset = server `now` - client time when the response arrived; resynced every 60 s.
 * Answer keys never reach the browser in exam mode until the sitting is submitted.
 *
 * Loaded before Alpine (see templates/curriculum/_exam_hall.html); strings come
 * from window.EXAM_T, plurals from ngettext().
 */
(function () {
  'use strict';
  var API = '/api/v1/exam-bank/';

  function interp(fmt, args) {
    if (window.interpolate) return window.interpolate(fmt, args);
    var i = 0;
    return fmt.replace(/%s/g, function () { return args[i++]; });
  }
  function ngt(a, b, n) { return window.ngettext ? window.ngettext(a, b, n) : (n === 1 ? a : b); }
  function gt(s) { return window.gettext ? window.gettext(s) : s; }
  function qs(o) {
    return Object.keys(o).filter(function (k) { return o[k] !== '' && o[k] != null; })
      .map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(o[k]); }).join('&');
  }
  function pad(n) { return String(n).padStart(2, '0'); }
  function randomSeed() {
    try { var a = new Uint32Array(1); crypto.getRandomValues(a); return a[0].toString(16); }
    catch (e) { return Math.floor(Math.random() * 4294967295).toString(16); }
  }
  // Auth.apiFetch resolves null when it had to bounce to the sign-in page.
  // Visitors (no account) never send a Bearer token: a stale one from an earlier sign-in would make
  // Auth.apiFetch bounce them to the sign-in page. Their only credential is the HttpOnly cookie.
  var anonymous = false;
  async function api(path, opts) {
    var csrfMatch = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    var csrf = csrfMatch ? decodeURIComponent(csrfMatch[1]) : '';
    var customOpts = Object.assign({}, opts || {});
    if (csrf) {
      customOpts.headers = Object.assign({ 'X-CSRFToken': csrf }, customOpts.headers || {});
    }
    var res = anonymous ? await plainFetch(API + path, customOpts) : await Auth.apiFetch(API + path, customOpts);
    if (!res) return { res: null, body: null };
    var body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    return { res: res, body: body };
  }

  async function plainFetch(url, opts) {
    var csrfMatch = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    var csrf = csrfMatch ? decodeURIComponent(csrfMatch[1]) : '';
    var headers = Object.assign({ 'Content-Type': 'application/json' }, csrf ? { 'X-CSRFToken': csrf } : {}, opts.headers || {});
    return fetch(url, Object.assign({}, opts, { headers: headers, credentials: 'same-origin' }));
  }

  window.examHall = function examHall() {
    var cfg = JSON.parse(document.getElementById('xh-config').textContent);
    anonymous = !!cfg.visitor;
    var T = Object.assign({}, window.EXAM_T || {});
    T.progress = function (a, b) { return interp(T.fProgress, [a, b]); };
    T.questionOf = function (a, b) { return interp(T.fQuestionOf, [a, b]); };
    T.reviewSummary = function (a, b) { return interp(T.fReview, [a, b]); };
    T.goTo = function (n) { return interp(T.fGoTo, [n]); };
    T.scoreLine = function (a, b) { return interp(T.fScore, [a, b]); };
    T.minutes = function (n) { return interp(ngt('%s minute', '%s minutes', n), [n]); };
    T.purchaseTerms = function (a) {
      if (!a || !a.price) return '';
      var n = a.exams_per_purchase || 1, d = a.purchase_valid_days || 0;
      return interp(T.fTerms, [a.price, a.currency || '', interp(ngt('%s exam', '%s exams', n), [n]),
                               interp(ngt('%s day', '%s days', d), [d])]);
    };
    T.purchaseOpened = function (p) { return p ? interp(T.fOpened, [p.amount, p.currency, p.outstanding, p.currency]) : ''; };
    // Timers and the unsaved-answer buffer stay out of Alpine's reactive state.
    var tickId = null, syncId = null, saveId = null, debounceId = null;
    var dirty = {}, flushing = false, flushAgain = false, warned = {}, accessToken = 0;

    return {
      T: T, cfg: cfg,
      view: 'choose',          // choose | run | result
      view2: 'q',              // q | review (inside run)
      catalog: [], loadingCat: true, catErr: '', active: [],
      sel: {
        exam_type: cfg.tier, subject: cfg.subject, year: cfg.year ? String(cfg.year) : '', paper_label: '',
        mock_id: '', topic: cfg.topic || '', difficulty: cfg.difficulty || '', source: cfg.source || 'all',
        count: cfg.count || 20, ecount: cfg.count || 20,
      },
      access: null, preview: null, busy: false, announce: '', cert: null, certBusy: false,
      redeem: { code: '', busy: false, err: '', ok: '' }, purchase: { busy: false, res: null },
      vc: { contact: '', code: '', consent: false, sent: '', busy: false, err: '' },
      st: null, items: [], cur: 0, answers: {}, flags: {}, seenIntro: false,
      remaining: 0, offset: 0, saveState: '', submitting: false, reviewFilter: 'all',
      showPdfUpgradeModal: false,
      // Guest accounts: daily allowance (services/guest_quota.py), shared with the exam bar.
      guestLocked: !!(cfg.guestQuota && cfg.guestQuota.applies && cfg.guestQuota.locked),

      init() {
        var hall = this;
        window.addEventListener('al:exam-quota', function (e) {
          var q = e.detail || {};
          hall.guestLocked = !!(q.applies && q.locked);
        });
        this.loadCatalog();
        this.loadSessions();
        // /exams/practice/?session=<id> opens that sitting (the review list starts drills this way).
        try {
          var sid = new URLSearchParams(location.search).get('session');
          if (sid && /^[0-9a-f-]{36}$/i.test(sid)) this.resume(sid);
        } catch (e) { /* old browser: stay on the chooser */ }
        var self = this;
        window.addEventListener('keydown', function (e) { self.onKey(e); });
        document.addEventListener('visibilitychange', function () { if (document.hidden) self.flush(); });
        window.addEventListener('pagehide', function () { self.flush(); });
      },

      // ── Chooser ─────────────────────────────────────────
      get catType() { return this.catalog.find(function (e) { return e.exam_type === this.sel.exam_type; }, this) || null; },
      get subjects() {
        var t = this.catType;
        return t ? t.subjects.filter(function (s) { return s.published > 0 || s.ai_published > 0 || s.mock || s.mock_only; }) : [];
      },
      get subj() { return this.subjects.find(function (s) { return s.subject === this.sel.subject; }, this) || null; },
      get years() {
        var s = this.subj;
        return s ? s.years.filter(function (y) { return y.published > 0; }).sort(function (a, b) { return b.year - a.year; }) : [];
      },
      get yearObj() { return this.years.find(function (y) { return String(y.year) === String(this.sel.year); }, this) || null; },
      get papers() { var y = this.yearObj; return y ? y.papers.filter(function (p) { return p.paper_label && p.published > 0; }) : []; },
      get topics() {
        var s = this.subj;
        if (s && s.topics) return s.topics;
        return (this.sel.exam_type === cfg.tier && this.sel.subject === cfg.subject) ? (cfg.topics || []) : [];
      },
      // The paper a year selects: the chosen label, else the first (a year with one paper has no dropdown).
      get chosenPaper() {
        var ps = this.papers;
        return ps.find(function (p) { return p.paper_label === this.sel.paper_label; }, this) || ps[0] || null;
      },
      get sourceChoices() {
        var s = this.subj, out = ['all'];
        if (s && s.published > 0) out.push('past');
        if (s && s.ai_published > 0) out.push('ai');
        return out;
      },
      get wholePaper() { return !!this.sel.year; },
      get subjectBlurb() { return this.subj ? this.subjectLabel(this.subj, true) : ''; },

      subjectLabel(s, blurbOnly) {
        var parts;
        if (s.published > 0) {
          var ys = (s.years || []).filter(function (y) { return y.published > 0; }).map(function (y) { return y.year; });
          var lo = Math.min.apply(null, ys), hi = Math.max.apply(null, ys);
          if (!ys.length) parts = interp(ngt('%s past question', '%s past questions', s.published), [s.published]);
          else if (lo === hi) parts = interp(ngt('%s past question · year %s', '%s past questions · year %s', s.published), [s.published, lo]);
          else parts = interp(ngt('%s past question · years %s–%s', '%s past questions · years %s–%s', s.published), [s.published, lo, hi]);
        } else if (s.ai_published > 0) {
          parts = interp(ngt('%s AI practice question', '%s AI practice questions', s.ai_published), [s.ai_published]);
        } else {
          parts = T.mockOnly;
        }
        return blurbOnly ? parts : s.subject + ' — ' + parts;
      },
      yearLabel(y) { return interp(ngt('%s · %s question', '%s · %s questions', y.published), [y.year, y.published]); },
      paperLabel(p) { return interp(ngt('%s · %s question', '%s · %s questions', p.published), [p.paper_label, p.published]); },
      optLabel(o) { return typeof o === 'string' ? o : ((o && (o.label || o.message || o.kind)) || ''); },

      async loadCatalog() {
        this.loadingCat = true; this.catErr = '';
        try {
          var r = await api('catalog/');
          if (!r.res || !r.res.ok) throw new Error('catalog');
          this.catalog = r.body.exam_types || [];
          this.fixSelection();
        } catch (e) {
          this.catErr = T.loadFail;
        } finally { this.loadingCat = false; }
      },
      fixSelection() {
        var cur = this.catType;
        if (!cur || cur.allowed === false) {
          var first = this.catalog.find(function (e) { return e.allowed !== false; });
          if (first) this.sel.exam_type = first.exam_type;
        }
        if (!this.subj && this.subjects.length) this.sel.subject = this.subjects[0].subject;
        if (this.sel.year && !this.yearObj) this.sel.year = '';
        if (this.sel.source !== 'all' && this.sourceChoices.indexOf(this.sel.source) < 0) this.sel.source = 'all';
        this.refreshSide();
      },
      onTier() {
        this.sel.year = ''; this.sel.paper_label = ''; this.sel.topic = ''; this.sel.source = 'all';
        this.sel.subject = this.subjects.length ? this.subjects[0].subject : '';
        this.refreshSide();
      },
      onSubject() { this.sel.year = ''; this.sel.paper_label = ''; this.sel.topic = ''; this.sel.source = 'all'; this.refreshSide(); },
      onYear() { this.sel.paper_label = ''; this.refreshSide(); },
      onPaper() { this.refreshSide(); },

      // Access status (slice B) and duration preview: both optional. A 404/401 just hides the extras.
      async refreshSide() {
        var token = ++accessToken, s = this.sel;
        this.access = null; this.preview = null;
        if (!s.subject && !s.mock_id) return;
        var sp = this.specParams();
        try {
          var a = await api('access/status/?' + qs({ exam_type: sp.exam_type, subject: sp.subject, year: sp.year, mock_id: sp.mock_id, mode: 'exam' }));
          if (token === accessToken && a.res && a.res.ok) this.access = a.body;
        } catch (e) { /* offline: leave unknown */ }
        try {
          var p = await api('durations/preview/?' + qs(sp));
          if (token === accessToken && p.res && p.res.ok && p.body) {
            var secs = p.body.duration_seconds || 0;
            this.preview = {
              duration_label: p.body.duration_label || '', basis: p.body.duration_basis || 'estimated',
              minutes: p.body.minutes || (secs ? Math.round(secs / 60) : 0),
              is_complete_paper: !!p.body.is_complete_paper, question_count: p.body.question_count || 0,
            };
          }
        } catch (e) { /* offline or empty paper: no preview */ }
      },
      // The sitting this selection would start (same fields as POST sessions/).
      specParams() {
        var s = this.sel;
        if (s.mock_id) return { kind: 'mock', mock_id: s.mock_id };
        var p = { exam_type: s.exam_type, subject: s.subject };
        if (s.year) {
          var cp = this.chosenPaper;
          p.kind = 'paper'; p.year = s.year; p.paper_label = cp ? cp.paper_label : '';
          if (cp && cp.paper_id) p.paper_id = cp.paper_id;
        } else { p.kind = 'set'; p.count = s.ecount; }
        return p;
      },
      basisBadge(b) { return b === 'official' ? T.basisOfficial : (b === 'recommended' ? T.basisRecommended : T.basisEstimated); },
      hasOpt(k) { return !!(this.access && (this.access.unlock_options || []).indexOf(k) >= 0); },
      get purchaseInfo() { return this.purchase.res || (this.access && this.access.pending_purchase) || null; },
      signInUrl() { return '/login/?next=' + encodeURIComponent(location.pathname + location.search); },
      async redeemCode(opener) {
        var r = this.redeem, code = (r.code || '').trim();
        r.err = ''; r.ok = '';
        if (!code) { r.err = T.codeFirst; return; }
        r.busy = true;
        try {
          var res = await api('access/redeem/', { method: 'POST', body: JSON.stringify({ code: code }) });
          if (!res.res) return;
          if (res.res.ok) { r.ok = T.redeemOk; r.code = ''; this.announce = T.redeemOk; await this.refreshSide(); }
          else r.err = (res.body && res.body.detail) || T.offline;
        } catch (e) { r.err = T.offline; } finally { r.busy = false; }
      },
      // Signed-in account with no confirmed contact ('verify_contact'): same code flow as a visitor.
      async vcSend() {
        var v = this.vc;
        v.err = '';
        if (!(v.contact || '').trim()) { v.err = T.vcContact; return; }
        if (!v.consent) { v.err = T.vcConsent; return; }
        v.busy = true;
        try {
          var r = await api('access/verify-contact/start/', { method: 'POST', body: JSON.stringify({ contact: v.contact.trim(), consent: true }) });
          if (!r.res) return;
          if (r.res.ok) { v.sent = interp(T.vcSent, [(r.body && r.body.contact_masked) || '']); v.code = ''; this.announce = v.sent; }
          else v.err = (r.body && r.body.detail) || T.offline;
        } catch (e) { v.err = T.offline; } finally { v.busy = false; }
      },
      async vcConfirm() {
        var v = this.vc, digits = (v.code || '').replace(/\D/g, '');
        v.err = '';
        if (digits.length < 6) { v.err = T.vcCodeShort; return; }
        v.busy = true;
        try {
          var r = await api('access/verify-contact/confirm/', { method: 'POST', body: JSON.stringify({ contact: v.contact.trim(), code: digits }) });
          if (!r.res) return;
          if (r.res.ok) { v.contact = ''; v.code = ''; v.sent = ''; this.announce = T.vcDone; await this.refreshSide(); }
          else v.err = (r.body && r.body.detail) || T.offline;
        } catch (e) { v.err = T.offline; } finally { v.busy = false; }
      },
      async buyAccess(opener) {
        this.purchase.busy = true;
        try {
          var res = await api('access/purchase/', { method: 'POST', body: '{}' });
          if (!res.res) return;
          if (res.res.ok) this.purchase.res = res.body;
          else AlDialog.apiError(res.body, { title: T.cantBuy, returnFocus: opener });
        } catch (e) { AlDialog.apiError(null, { title: T.cantBuy, returnFocus: opener }); }
        finally { this.purchase.busy = false; }
      },

      async loadSessions() {
        try {
          var r = await api('sessions/');
          if (r.res && r.res.ok) this.active = r.body.results || [];
        } catch (e) { /* offline */ }
      },

      // ── Start / resume ──────────────────────────────────
      async start(mode, opener) {
        if (this.busy) return;
        var s = this.sel;
        var body = { mode: mode, exam_type: s.exam_type, subject: s.subject, kind: 'set', seed: randomSeed() };
        if (s.mock_id) body = { mode: 'exam', kind: 'mock', mock_id: s.mock_id };
        if (s.mock_id) {
          /* a mock (exam mode only): the server reads everything else from the mock */
        } else if (mode === 'practice') {
          body.count = s.count; body.topic = s.topic; body.difficulty = s.difficulty;
          body.source = s.source; if (s.year) body.year = Number(s.year);
        } else if (s.year) {
          var p = this.chosenPaper;
          body.kind = 'paper'; body.year = Number(s.year); body.paper_label = p ? p.paper_label : '';
          if (p && p.paper_id) body.paper_id = p.paper_id;
        } else if (s.mock_id) {
          /* a mock: the server reads everything else from the mock */
        } else {
          body.count = s.ecount;
        }
        this.busy = true;
        try {
          var r = await api('sessions/', { method: 'POST', body: JSON.stringify(body) });
          if (!r.res) return;
          if (r.res.status === 429 && r.body && r.body.error_type === 'guest_daily_limit') {
            if (window.alSetExamQuota) window.alSetExamQuota(r.body.guest_quota || { locked: true, remaining: 0 });
            return;
          }
          if (!r.res.ok) { AlDialog.apiError(r.body, { title: T.cantStart, returnFocus: opener }); return; }
          if (r.body.guest_quota && window.alSetExamQuota) window.alSetExamQuota(r.body.guest_quota);
          // A running paper of a full exam is sat from the full exam's page, not as a standalone sitting.
          if (r.body.resumed && r.body.full_exam_attempt_id) { location.href = '/exams/full/' + r.body.full_exam_attempt_id + '/'; return; }
          if (r.body.resumed) this.toast(T.resumedNote);
          this.loadState(r.body);
        } catch (e) {
          AlDialog.apiError(null, { title: T.cantStart, returnFocus: opener });
        } finally { this.busy = false; }
      },
      async resume(id) {
        this.busy = true;
        try {
          var r = await api('sessions/' + id + '/');
          if (r.res && r.res.ok) this.loadState(r.body);
          else AlDialog.apiError(r.body, { title: T.cantStart });
        } catch (e) { AlDialog.apiError(null, { title: T.cantStart }); } finally { this.busy = false; }
      },

      // ── State ───────────────────────────────────────────
      flagKey() { return (typeof Auth !== 'undefined' && Auth.userKey && this.st) ? Auth.userKey('al-xh-flags-' + this.st.id) : null; },
      loadState(d) {
        // Written papers (Essay / Theory, Alternative to Practical) have their own runner on the full exam page.
        if (d.kind === 'written' && d.full_exam_attempt_id) { location.href = '/exams/full/' + d.full_exam_attempt_id + '/'; return; }
        this.stopTimers();
        this.st = d;
        this.items = d.items || [];
        var a = {};
        Object.keys(d.answers || {}).forEach(function (k) { if (d.answers[k] !== null && d.answers[k] !== undefined) a[k] = d.answers[k]; });
        this.answers = a;
        dirty = {};
        this.syncClock(d);
        this.saveState = '';
        this.view2 = 'q';
        if (d.status !== 'active') {
          this.view = 'result'; this.reviewFilter = 'all';
          this.loadFlags();
          window.scrollTo({ top: 0 });
          var self = this;
          this.$nextTick(function () { var h = document.getElementById('xh-result-h'); if (h) h.focus({ preventScroll: true }); });
          this.loadSessions();
          return;
        }
        var first = this.items.findIndex(function (it) { return a[it.key] === undefined; });
        this.cur = first < 0 ? 0 : first;
        this.loadFlags();
        warned = {};
        var rem = this.remaining;
        (d.warn_minutes || []).forEach(function (m) { if (rem <= m * 60) warned[m] = true; });
        this.view = 'run';
        window.scrollTo({ top: 0 });
        if (d.mode === 'exam') this.startTimers();
        else this.startAutosave();
        this.focusQuestion();
      },
      loadFlags() {
        this.flags = {};
        var k = this.flagKey();
        if (!k) return;
        try { this.flags = JSON.parse(localStorage.getItem(k) || '{}') || {}; } catch (e) { /* private mode */ }
      },
      saveFlags() {
        var k = this.flagKey();
        if (!k) return;
        try { localStorage.setItem(k, JSON.stringify(this.flags)); } catch (e) { /* ignore */ }
      },
      syncClock(d) {
        if (d && d.now) this.offset = Date.parse(d.now) - Date.now();
        this.remaining = this.calcRemaining();
      },
      calcRemaining() {
        if (!this.st || !this.st.deadline_at) return 0;
        return Math.max(0, Math.ceil((Date.parse(this.st.deadline_at) - (Date.now() + this.offset)) / 1000));
      },
      get clock() {
        var s = this.remaining, h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
        return (h ? h + ':' + pad(m) : pad(m)) + ':' + pad(s % 60);
      },

      // ── Timers ──────────────────────────────────────────
      startTimers() {
        var self = this;
        this.stopTimers();
        tickId = setInterval(function () { self.onTick(); }, 1000);
        syncId = setInterval(function () { self.resync(); }, 60000);
        this.startAutosave();
      },
      startAutosave() {
        var self = this;
        if (saveId) clearInterval(saveId);
        saveId = setInterval(function () { self.flush(); }, 15000);
      },
      stopTimers() {
        [tickId, syncId, saveId, debounceId].forEach(function (t) { if (t) { clearInterval(t); clearTimeout(t); } });
        tickId = syncId = saveId = debounceId = null;
      },
      onTick() {
        if (!this.st || this.st.status !== 'active' || this.st.mode !== 'exam') return;
        this.remaining = this.calcRemaining();
        var self = this, rem = this.remaining, hit = null;
        (this.st.warn_minutes || []).forEach(function (m) {
          if (!warned[m] && rem <= m * 60) { warned[m] = true; if (hit === null || m < hit) hit = m; }
        });
        if (hit !== null && rem > 0) {
          var msg = interp(ngt('%s minute left.', '%s minutes left.', hit), [hit]);
          this.announce = msg; this.toast(msg);
        }
        if (rem <= 0) { self.doSubmit(true); }
      },
      async resync() {
        if (!this.st || this.st.status !== 'active') return;
        try {
          var r = await api('sessions/' + this.st.id + '/');
          if (!r.res || !r.res.ok) return;
          if (r.body.status !== 'active') { this.loadState(r.body); return; }
          this.st = Object.assign({}, this.st, { now: r.body.now, deadline_at: r.body.deadline_at, remaining_seconds: r.body.remaining_seconds });
          this.syncClock(r.body);
        } catch (e) { /* offline: keep counting on the last offset */ }
      },
      toast(msg) {
        try { var root = window.Alpine && Alpine.$data(document.documentElement); if (root && root.showToast) root.showToast(msg, 'info'); } catch (e) { /* ignore */ }
      },

      // ── Answering ───────────────────────────────────────
      get item() { return this.items[this.cur] || null; },
      get answeredCount() { var a = this.answers; return Object.keys(a).filter(function (k) { return a[k] !== null && a[k] !== undefined; }).length; },
      get minAnswers() { return (this.st && this.st.min_answers) || Math.max(1, Math.ceil(this.items.length * 0.2)); },
      get canFinish() { return this.answeredCount >= this.minAnswers; },
      get unansweredList() { var a = this.answers; return this.items.map(function (it, i) { return a[it.key] === undefined ? i + 1 : 0; }).filter(Boolean); },
      get flaggedList() { var f = this.flags; return this.items.map(function (it, i) { return f[it.key] ? i + 1 : 0; }).filter(Boolean); },
      get minHint() {
        if (this.canFinish) return gt('You can finish and submit now.');
        return interp(ngt(
          'Answer at least %s question (20% of the paper) before you can submit. %s answered so far.',
          'Answer at least %s questions (20% of the paper) before you can submit. %s answered so far.', this.minAnswers),
          [this.minAnswers, this.answeredCount]);
      },
      get saveLabel() {
        return { saving: T.saving, saved: T.saved, offline: T.saveRetry, failed: T.saveRetry }[this.saveState] || '';
      },
      revealed(it) { return it && it.correct_index !== undefined && it.correct_index !== null; },
      locked(it) { return !this.st || this.st.status !== 'active' || (this.st.mode === 'practice' && this.revealed(it)); },
      optText(o) { return typeof o === 'string' ? o : ((o && o.text) || ''); },

      choose(it, oi) {
        if (this.locked(it)) return;
        this.answers = Object.assign({}, this.answers, (function () { var o = {}; o[it.key] = oi; return o; })());
        dirty[it.key] = oi;
        this.saveState = 'saving';
        var self = this;
        if (debounceId) clearTimeout(debounceId);
        // Practice shows feedback straight away; the exam batches saves (~800 ms).
        debounceId = setTimeout(function () { self.flush(); }, this.st.mode === 'practice' ? 0 : 800);
      },
      async flush() {
        if (!this.st || this.st.status !== 'active') return;
        var keys = Object.keys(dirty);
        if (!keys.length) return;
        if (flushing) { flushAgain = true; return; }
        flushing = true;
        var payload = {};
        keys.forEach(function (k) { payload[k] = dirty[k]; });
        var id = this.st.id;
        try {
          var r = await api('sessions/' + id + '/answers/', { method: 'PATCH', body: JSON.stringify({ answers: payload }) });
          if (!r.res || !this.st || this.st.id !== id) return;
          if (r.res.ok) {
            keys.forEach(function (k) { if (dirty[k] === payload[k]) delete dirty[k]; });
            this.mergePatch(r.body);
            this.saveState = Object.keys(dirty).length ? 'saving' : 'saved';
          } else if (r.res.status === 409 && r.body && r.body.error_type === 'time_up' && r.body.session) {
            this.loadState(r.body.session);
            this.toast(T.timeUpAuto);
          } else if (r.res.status === 409 && r.body && r.body.error_type === 'answer_locked' && r.body.session) {
            // A practice answer is final once its key is shown: take the server's answers and feedback.
            // Drop only the locked keys; anything else in the batch is sent again.
            var srv = r.body.session.answers || {};
            keys.forEach(function (k) { if (srv[k] !== undefined && srv[k] !== null) delete dirty[k]; });
            this.applyServerAnswers(r.body.session);
            if (Object.keys(dirty).length) flushAgain = true;
            this.saveState = Object.keys(dirty).length ? 'saving' : 'saved';
          } else if (r.res.status === 409) {
            await this.resync();
          } else {
            this.saveState = 'failed';
          }
        } catch (e) {
          this.saveState = 'offline';           // the answers stay in `dirty` and go with the next flush
        } finally {
          flushing = false;
          if (flushAgain) { flushAgain = false; this.flush(); }
        }
      },
      applyServerAnswers(d) {
        var a = {};
        Object.keys(d.answers || {}).forEach(function (k) { if (d.answers[k] !== null && d.answers[k] !== undefined) a[k] = d.answers[k]; });
        Object.keys(dirty).forEach(function (k) { if (a[k] === undefined) a[k] = dirty[k]; });
        this.answers = a;
        this.mergePatch(d);
      },
      mergePatch(d) {
        if (!d) return;
        this.st = Object.assign({}, this.st, { now: d.now, deadline_at: d.deadline_at, answered: d.answered, last_saved_at: d.last_saved_at });
        this.syncClock(d);
        if (this.st.mode === 'practice' && d.items) this.items = d.items;   // feedback for answered questions
      },

      // Bookmark a bank question into the review list (POST review/bookmark/). Signed-in only.
      async toggleBookmark(item) {
        if (!item || anonymous) return;
        var want = !item.bookmarked;
        item.bookmarked = want;
        try {
          var r = await api('review/bookmark/', { method: 'POST', body: JSON.stringify({ key: item.key, bookmarked: want }) });
          if (!r.res || !r.res.ok) { item.bookmarked = !want; if (r.res) AlDialog.apiError(r.body, { title: T.bookmarkFail }); }
          else this.announce = want ? T.bookmarked : T.bookmark;
        } catch (e) { item.bookmarked = !want; AlDialog.apiError(null, { title: T.bookmarkFail }); }
      },
      async getCertificate() {
        var res = this.st && this.st.result;
        if (!res || !res.attempt_id || this.certBusy) return;
        this.certBusy = true;
        try {
          var r = await api('certificates/', { method: 'POST', body: JSON.stringify({ attempt_id: res.attempt_id }) });
          if (r.res && r.res.ok) { this.cert = r.body; this.announce = T.certReady; }
          else AlDialog.apiError(r.body, { title: T.certFail });
        } catch (e) { AlDialog.apiError(null, { title: T.certFail }); }
        finally { this.certBusy = false; }
      },
      async copyCertLink() {
        if (!this.cert) return;
        try { await navigator.clipboard.writeText(this.cert.verify_url); this.announce = T.certCopied; }
        catch (e) { window.prompt('', this.cert.verify_url); }
      },
      toggleFlag(key) {
        this.flags = Object.assign({}, this.flags);
        if (this.flags[key]) delete this.flags[key]; else this.flags[key] = true;
        this.saveFlags();
      },
      focusQuestion() {
        this.$nextTick(function () { var h = document.getElementById('xh-question'); if (h) h.focus({ preventScroll: true }); });
      },
      go(i) { if (i < 0 || i >= this.items.length) return; this.cur = i; this.view2 = 'q'; this.focusQuestion(); },
      jump(i) { this.go(i); },
      onKey(e) {
        if (this.view !== 'run' || this.view2 !== 'q' || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('.al-dlg')) return;
        var t = e.target, tag = (t && t.tagName) || '';
        if (tag === 'TEXTAREA' || tag === 'SELECT' || (tag === 'INPUT' && t.type !== 'radio') || (t && t.isContentEditable)) return;
        var it = this.item;
        if (!it) return;
        var k = e.key.toLowerCase(), n = (it.options || []).length, idx = -1;
        if (k >= '1' && k <= '9') idx = Number(k) - 1;
        else if (k.length === 1 && k >= 'a' && k <= 'e') idx = k.charCodeAt(0) - 97;
        if (idx >= 0 && idx < n) { this.choose(it, idx); e.preventDefault(); return; }
        if (k === 'f' && this.st.mode === 'exam') { this.toggleFlag(it.key); e.preventDefault(); return; }
        if (tag === 'INPUT') return;           // arrows move between radios natively
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          var rtl = document.documentElement.dir === 'rtl';
          this.go(this.cur + (((e.key === 'ArrowRight') !== rtl) ? 1 : -1));
          e.preventDefault();
        }
      },

      // ── Review / submit ─────────────────────────────────
      toReview(opener) {
        if (this.st.mode !== 'exam') { this.confirmSubmit(opener); return; }
        this.view2 = 'review';
        this.$nextTick(function () { var h = document.getElementById('xh-review-h'); if (h) h.focus({ preventScroll: true }); });
      },
      async confirmSubmit(opener) {
        if (!this.canFinish) {
          var need = this.minAnswers, left = need - this.answeredCount;
          AlDialog.warning(T.tooFewTitle, interp(ngt(
            'You must answer at least 20% of the paper (%s question) before submitting. Answer %s more.',
            'You must answer at least 20% of the paper (%s questions) before submitting. Answer %s more.', need), [need, left]),
            { returnFocus: opener });
          return;
        }
        var open = this.items.length - this.answeredCount;
        var r = await AlDialog.confirm({
          icon: open ? 'warning' : 'question', title: T.submitTitle,
          text: open ? interp(ngt('You still have %s unanswered question. Submit anyway?',
                                  'You still have %s unanswered questions. Submit anyway?', open), [open]) : T.submitReady,
          confirmText: T.submitConfirm, cancelText: T.keepGoing, returnFocus: opener,
        });
        if (r && r.isConfirmed) this.doSubmit(false);
      },
      // Retake a failed timed exam (POST sessions/<id>/retake/; services/retake.py).
      retakeNote() {
        var rt = this.st && this.st.result && this.st.result.retake;
        if (!rt) return '';
        if (rt.attempts_left === null) return T.retakeUnlimited;
        return interp(ngt('Uses 1 attempt. %s attempt left on your plan.',
                          'Uses 1 attempt. %s attempts left on your plan.', rt.attempts_left), [rt.attempts_left]);
      },
      async retake(opener) {
        if (this.busy || !this.st || !this.st.result || !this.st.result.retake) return;
        var c = await AlDialog.confirm({
          icon: 'question', title: T.retakeTitle, text: T.retakeText + ' ' + this.retakeNote(),
          confirmText: T.retakeConfirm, cancelText: T.keepGoing, returnFocus: opener,
        });
        if (!c || !c.isConfirmed) return;
        this.busy = true;
        try {
          var r = await api('sessions/' + this.st.id + '/retake/', { method: 'POST', body: '{}' });
          if (!r.res) return;
          if (!r.res.ok) { AlDialog.apiError(r.body, { title: T.cantStart, returnFocus: opener }); return; }
          if (r.body.resumed) this.toast(T.resumedNote);
          this.loadState(r.body);
        } catch (e) {
          AlDialog.apiError(null, { title: T.cantStart, returnFocus: opener });
        } finally { this.busy = false; }
      },
      async doSubmit(auto) {
        if (this.submitting || !this.st || this.st.status !== 'active') return;
        this.submitting = true;
        if (tickId) clearInterval(tickId);
        try {
          if (debounceId) clearTimeout(debounceId);
          flushAgain = false;
          await this.flush();
          if (!this.st || this.st.status !== 'active') return;      // the flush already learned it was closed
          var r = await api('sessions/' + this.st.id + '/submit/', { method: 'POST', body: '{}' });
          if (!r.res) return;
          if (r.res.ok) { this.loadState(r.body); window.dispatchEvent(new CustomEvent('al:notif-refresh')); if (auto) this.toast(T.timeUpAuto); return; }
          if (r.res.status === 409 && r.body && r.body.session) { this.loadState(r.body.session); return; }
          if (r.res.status === 409) { await this.resync(); return; }
          if (auto && this.remaining <= 0) await this.resync();
          AlDialog.apiError(r.body, { title: T.cantSave });
          if (this.st && this.st.status === 'active' && this.st.mode === 'exam') this.startTimers();
        } catch (e) {
          AlDialog.apiError(null, { title: T.cantSave });
          if (this.st && this.st.status === 'active' && this.st.mode === 'exam') this.startTimers();
        } finally { this.submitting = false; }
      },
      async pause() {
        await this.flush();
        this.backToChooser();
      },
      backToChooser() {
        this.stopTimers();
        this.st = null; this.items = []; this.answers = {}; this.view = 'choose'; this.view2 = 'q';
        window.scrollTo({ top: 0 });
        this.loadSessions();
        this.refreshSide();
      },

      // ── Presentation ────────────────────────────────────
      originLabel(it) {
        var o = (it && it.origin) || '';
        if (o === 'past' || o === 'past_paper') return T.srcPast + (it.source_label ? ' · ' + it.source_label : (it.year ? ' · ' + it.year : ''));
        if (o === 'ai' || o === 'ai_generated') return T.srcAi;
        if (o === 'teacher') return T.srcTeacher;
        if (o === 'school') return T.srcSchool;
        if (o === 'mock') return T.srcMock;
        if (o === 'generated') return T.srcGenerated;
        return o ? T.srcNational : '';
      },
      basisText(it) { return it.answer_verified ? T.verified : (it.answer_basis || T.unverified); },
      navClass(it, i) {
        var c = [];
        if (this.cur === i && this.view2 === 'q') c.push('is-cur');
        if (this.st && this.st.mode === 'practice' && this.revealed(it)) c.push(it.is_correct ? 'is-ok' : 'is-bad');
        else if (this.answers[it.key] !== undefined) c.push('is-ans');
        if (this.flags[it.key]) c.push('is-flag');
        return c;
      },
      navLabel(it, i) {
        var l = T.question + ' ' + (i + 1) + ', ' + (this.answers[it.key] !== undefined ? T.answered : T.notAnswered);
        if (this.st && this.st.mode === 'practice' && this.revealed(it)) l += ', ' + (it.is_correct ? T.correct : T.incorrect);
        return l + (this.flags[it.key] ? ', ' + T.flagged : '');
      },
      optClass(it, oi) {
        var c = [], chosen = this.answers[it.key] === oi;
        if (this.revealed(it)) {
          c.push('xh-opt--locked');
          if (it.correct_index === oi) c.push('xh-opt--ok'); else if (chosen) c.push('xh-opt--bad');
        } else if (chosen) c.push('xh-opt--sel');
        return c;
      },
      remark(g) {
        var map = { A1: 'A1', B2: 'B2', B3: 'B3', C4: 'C', C5: 'C', C6: 'C', D7: 'P', E8: 'P', F9: 'F9' };
        return (T.remarks || {})[map[g] || 'F9'] || '';
      },
      fmtUsed(sec) { sec = Math.max(0, Math.round(sec || 0)); return Math.floor(sec / 60) + 'm ' + (sec % 60) + 's'; },
      showInReview(it) {
        if (this.reviewFilter === 'wrong') return !it.is_correct;
        if (this.reviewFilter === 'flagged') return !!this.flags[it.key];
        return true;
      },
      get topicStats() {
        var by = {}, g = T.general;
        this.items.forEach(function (it) {
          var k = it.topic || g;
          by[k] = by[k] || { topic: k, correct: 0, total: 0 };
          by[k].total++;
          if (it.is_correct) by[k].correct++;
        });
        return Object.keys(by).map(function (k) { var s = by[k]; s.pct = Math.round(s.correct / s.total * 100); return s; })
          .sort(function (a, b) { return a.pct - b.pct || b.total - a.total; });
      },
      get weakTopics() { return this.topicStats.filter(function (s) { return s.pct < 50; }); },
    };
  };
})();
