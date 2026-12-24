/* Free exam page (/exams/free/): a short wizard in front of the shared exam runner.
 *
 *   choose paper -> instructions -> details + consent -> 6-digit code -> (start) -> exam -> result
 *
 * The runner, timer, autosave, review and results are examHall() from exam-hall.js; this file
 * extends that component for a visitor. The only visitor credential is the HttpOnly `al_xv`
 * cookie set by POST visitors/verify/. The typed contact lives only in this component's
 * memory (never in browser storage) and is cleared once it is verified.
 * Loaded before Alpine; strings come from window.EXAM_T.
 */
(function () {
  'use strict';
  var API = '/api/v1/exam-bank/';
  var RESEND_DEFAULT = 60;

  function interp(fmt, args) {
    if (window.interpolate) return window.interpolate(fmt, args);
    var i = 0;
    return fmt.replace(/%s/g, function () { return args[i++]; });
  }
  function ngt(a, b, n) { return window.ngettext ? window.ngettext(a, b, n) : (n === 1 ? a : b); }
  async function call(path, opts) {
    opts = opts || {};
    var res = await fetch(API + path, Object.assign({}, opts, { credentials: 'same-origin',
      headers: Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {}) }));
    if (!res) return { res: null, body: null };
    var body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    return { res: res, body: body };
  }

  window.examFree = function examFree() {
    var base = window.examHall();
    var T = base.T;
    T.questions = function (n) { return interp(ngt('%s question', '%s questions', n), [n]); };
    T.resendIn = function (n) { return interp(ngt('Resend the code in %s second', 'Resend the code in %s seconds', n), [n]); };
    T.confirmedAs = function (name, masked) { return interp(T.fConfirmed, [name, masked]); };
    var baseInit = base.init;
    var countdownId = null;

    var ext = {
      step: 'choose',            // choose | intro | details | code | ready  (the exam itself is view 'run')
      visitor: null, checking: false, mocks: [], devCode: '',
      form: { name: '', kind: 'phone', contact: '', consent: false, remember: false, err: '', suggest: '', busy: false },
      codeStep: { code: '', err: '', busy: false, resendIn: 0, sent: '' },

      init: function () {
        baseInit.call(this);
        this.loadVisitor();
        this.loadMocks();
      },

      // Public platform mock exams (GET mocks/public/): exam mode only, chosen instead of a paper.
      async loadMocks() {
        try {
          var r = await call('mocks/public/');
          if (r.res && r.res.ok && r.body) this.mocks = r.body.results || [];
        } catch (e) { /* offline: papers only */ }
      },
      get chosenMock() { var id = this.sel.mock_id; return this.mocks.find(function (m) { return m.id === id; }) || null; },
      mockLabel: function (m) { return m.title + ' · ' + m.exam_type + ' ' + m.subject; },

      get stepLabels() { return [T.stepChoose, T.stepRead, T.stepDetails, T.stepConfirm, T.stepExam, T.stepResult]; },
      get stepNo() {
        if (this.view === 'result') return 6;
        if (this.view === 'run') return 5;
        return { choose: 1, intro: 2, details: 3, code: 4, ready: 4 }[this.step] || 1;
      },
      get selectionLine() {
        var s = this.sel, m = this.chosenMock;
        if (s.mock_id && m) return T.mockTag + ': ' + m.title + ' · ' + m.exam_type + ' · ' + m.subject;
        return s.exam_type + ' · ' + s.subject + (s.year ? ' · ' + s.year : '');
      },

      goStep: function (name) {
        this.step = name;
        window.scrollTo({ top: 0 });
        var id = { intro: 'xf-intro-h', details: 'xf-details-h', code: 'xf-code-h', ready: 'xf-ready-h', choose: 'xf-choose-h' }[name];
        this.$nextTick(function () { var h = document.getElementById(id); if (h) h.focus({ preventScroll: true }); });
      },

      // A verified browser (cookie from an earlier visit) skips the details and code steps.
      async loadVisitor() {
        try {
          var r = await call('visitors/me/');
          if (r.res && r.res.ok && r.body && r.body.visitor) {
            this.visitor = r.body.visitor;
            this.loadSessions();
          }
        } catch (e) { /* offline: the wizard asks again when needed */ }
      },
      async afterIntro() {
        if (this.visitor) { await this.enterReady(); return; }
        this.goStep('details');
      },
      async enterReady() {
        this.step = 'ready';
        this.checking = true;
        try { await this.refreshSide(); } finally { this.checking = false; }
        this.goStep('ready');
      },

      validDetails: function () {
        var f = this.form;
        f.err = ''; f.suggest = '';
        if ((f.name || '').trim().length < 2) { f.err = T.nameShort; return false; }
        if (!(f.contact || '').trim()) { f.err = T.contactNeeded; return false; }
        if (!f.consent) { f.err = T.consentNeeded; return false; }
        return true;
      },
      async sendCode(resend, opener) {
        var f = this.form;
        if (!this.validDetails()) return;
        f.busy = true;
        try {
          var r = await call('visitors/start/', { method: 'POST', body: JSON.stringify({
            full_name: f.name.trim(), contact: f.contact.trim(), consent: true }) });
          if (!r.res) return;
          if (r.res.ok) {
            var b = r.body || {};
            this.devCode = b.dev_code || '';
            this.codeStep.code = b.dev_code || '';
            this.codeStep.err = '';
            var sentMsg = interp(T.fSent, [b.contact_masked || '']);
            if (b.dev_code) {
              sentMsg += ' (Local Test Code: ' + b.dev_code + ')';
            }
            this.codeStep.sent = sentMsg;
            this.startCountdown(b.resend_after || RESEND_DEFAULT);
            this.announce = this.codeStep.sent;
            if (!resend || this.step !== 'code') this.goStep('code');
            return;
          }
          var type = r.body && r.body.error_type;
          if (type === 'too_soon' && this.step === 'code') {
            this.codeStep.err = r.body.detail || '';
            return;
          }
          if (r.res.status === 503 || type === 'sms_unavailable' || type === 'email_unavailable') {
            f.err = (r.body && r.body.detail) || T.cantSend;
            f.suggest = type === 'sms_unavailable' ? 'email' : (type === 'email_unavailable' ? 'phone' : '');
            if (this.step !== 'details') this.goStep('details');
            return;
          }
          f.err = (r.body && r.body.detail) || T.offline;
          if (type === 'contact_kind_not_allowed') f.suggest = f.kind === 'phone' ? 'email' : 'phone';
          if (this.step !== 'details') this.goStep('details');
        } catch (e) {
          f.err = T.offline;
        } finally { f.busy = false; }
      },
      useOtherKind: function () {
        this.form.kind = this.form.suggest === 'email' ? 'email' : 'phone';
        this.form.contact = ''; this.form.err = ''; this.form.suggest = '';
        this.$nextTick(function () { var i = document.getElementById('xf-contact'); if (i) i.focus(); });
      },
      startCountdown: function (secs) {
        var self = this;
        if (countdownId) clearInterval(countdownId);
        this.codeStep.resendIn = Math.max(0, Math.round(secs));
        countdownId = setInterval(function () {
          if (self.codeStep.resendIn > 0) self.codeStep.resendIn -= 1;
          if (self.codeStep.resendIn <= 0) { clearInterval(countdownId); countdownId = null; }
        }, 1000);
      },
      async verifyCode(opener) {
        var c = this.codeStep, digits = (c.code || '').replace(/\D/g, '');
        c.err = '';
        if (digits.length < 6) { c.err = T.codeShort; return; }
        c.busy = true;
        try {
          var r = await call('visitors/verify/', { method: 'POST', body: JSON.stringify({
            contact: this.form.contact.trim(), code: digits, remember_me: this.form.remember }) });
          if (!r.res) return;
          if (r.res.ok && r.body && r.body.visitor) {
            this.visitor = r.body.visitor;
            c.code = ''; this.form.contact = '';            // the cookie is the credential now
            if (countdownId) { clearInterval(countdownId); countdownId = null; }
            this.loadSessions();
            await this.enterReady();
            return;
          }
          c.err = (r.body && r.body.detail) || T.offline;
        } catch (e) { c.err = T.offline; } finally { c.busy = false; }
      },
      async signOutVisitor() {
        try { await call('visitors/sign-out/', { method: 'POST', body: '{}' }); } catch (e) { /* ignore */ }
        this.visitor = null; this.access = null; this.active = [];
        this.form.name = ''; this.form.contact = ''; this.form.consent = false; this.form.remember = false;
        this.goStep('details');
      },
    };

    // Object.assign would call getters; copy the descriptors instead.
    Object.defineProperties(base, Object.getOwnPropertyDescriptors(ext));
    return base;
  };
})();
