/* Full exams, candidate side.
 *
 *   fullExamStart  the exam hall's "Full exams" section: start a full exam
 *   fullExam       /exams/full/<attempt>/: continue to the next paper, or stop
 *   writtenRunner  a written paper (Essay / Theory, Alternative to Practical)
 *   fullExamResult the finished attempt's result: get a shareable certificate
 *
 * API: /api/v1/exam-bank/ (apps/exambank/full_exam_views.py). Everything goes
 * through Auth.apiFetch, so photos reach AlUpload (progress, cancel, 401 refresh).
 * The clock is the server's: remaining = deadline_at - (Date.now() + offset).
 * The marking scheme and model answers never reach this page. Strings come from
 * window.FX_T (templates/exams/_written_runner.html) and window.EXAM_T.
 * Loaded before Alpine (templates/base.html).
 */
(function () {
  'use strict';
  var API = '/api/v1/exam-bank/';

  function interp(fmt, args) {
    var i = 0;
    return String(fmt).replace(/%s/g, function () { return args[i++]; });
  }
  function pad(n) { return String(n).padStart(2, '0'); }

  async function api(path, opts) {
    var res = await Auth.apiFetch(API + path, opts || {});
    if (!res) return { res: null, body: null };
    var body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    return { res: res, body: body };
  }
  function post(data) { return { method: 'POST', body: JSON.stringify(data || {}) }; }
  function pageConfig() {
    var el = document.getElementById('fx-page');
    try { return el ? JSON.parse(el.textContent) : {}; } catch (e) { return {}; }
  }
  function fxT() { return window.FX_T || {}; }

  document.addEventListener('alpine:init', function () {

    // ── Hall: start a full exam ──────────────────────────────────────────
    Alpine.data('fullExamStart', function () {
      return {
        busy: false, err: '', unlock: false, resumeUrl: '',
        async start(id, opener) {
          if (this.busy) return;
          this.busy = true; this.err = ''; this.unlock = false; this.resumeUrl = '';
          try {
            var r = await api('full-exams/' + id + '/start/', post({}));
            if (!r.res) return;                     // bounced to sign-in
            var b = r.body || {};
            if (r.res.ok) {
              var s = b.session, a = b.attempt;
              // The Objective paper opens in the exam hall's runner; written papers on the exam's page.
              if (s && s.kind !== 'written' && !b.resumed) location.href = '/exams/practice/?session=' + encodeURIComponent(s.id);
              else location.href = '/exams/full/' + encodeURIComponent(a.id) + '/';
              return;
            }
            if (r.res.status === 401) { location.href = '/login/?next=' + encodeURIComponent(location.pathname); return; }
            this.err = b.detail || (window.EXAM_T && EXAM_T.cantStart) || '';
            if (b.error_type === 'full_exam_needs_access') this.unlock = true;
            if (b.error_type === 'exam_in_progress' && b.session_id) this.resumeUrl = '/exams/practice/?session=' + encodeURIComponent(b.session_id);
          } catch (e) {
            this.err = (window.EXAM_T && EXAM_T.offline) || '';
          } finally { this.busy = false; }
        },
      };
    });

    // ── Between papers ───────────────────────────────────────────────────
    Alpine.data('fullExam', function () {
      var cfg = pageConfig();
      return {
        busy: false, confirmingStop: false, announce: '', stopOpener: null,
        openStop(opener) {
          this.stopOpener = opener; this.confirmingStop = true;
          this.$nextTick(function () { var h = document.getElementById('fx-stop-h'); if (h) h.focus(); });
        },
        closeStop() {
          this.confirmingStop = false;
          var o = this.stopOpener;
          if (o) this.$nextTick(function () { o.focus(); });
        },
        async next(opener) {
          if (this.busy) return;
          this.busy = true;
          try {
            var r = await api('full-exam-attempts/' + cfg.attemptId + '/next/', post({}));
            if (!r.res) return;
            if (r.res.ok) {
              var s = r.body.session;
              if (s && s.kind !== 'written') location.href = '/exams/practice/?session=' + encodeURIComponent(s.id);
              else location.reload();
              return;
            }
            AlDialog.apiError(r.body, { title: (window.EXAM_T && EXAM_T.cantStart) || '', returnFocus: opener });
            if (r.body && /^(attempt_closed|window_closed|grant_revoked|no_more_papers)$/.test(r.body.error_type || '')) location.reload();
          } catch (e) {
            AlDialog.apiError(null, { title: (window.EXAM_T && EXAM_T.cantStart) || '', returnFocus: opener });
          } finally { this.busy = false; }
        },
        async stop(opener) {
          if (this.busy) return;
          this.busy = true;
          try {
            var r = await api('full-exam-attempts/' + cfg.attemptId + '/stop/', post({}));
            if (!r.res) return;
            if (r.res.ok) { location.reload(); return; }
            AlDialog.apiError(r.body, { title: (window.EXAM_T && EXAM_T.cantStart) || '', returnFocus: opener });
          } catch (e) {
            AlDialog.apiError(null, { title: (window.EXAM_T && EXAM_T.cantStart) || '', returnFocus: opener });
          } finally { this.busy = false; }
        },
      };
    });

    // ── A written paper ──────────────────────────────────────────────────
    Alpine.data('writtenRunner', function () {
      var cfg = pageConfig(), F = fxT();
      var T = {
        loadFail: F.loadFail, saving: F.saving, saved: F.saved, saveRetry: F.saveRetry, timeLeft: F.timeLeft,
        diagramAlt: F.diagramAlt, photoAlt: F.photoAlt,
        answerOf: function (a, b) { return interp(F.fAnswerOf, [a, b]); },
        picked: function (a, b) { return interp(F.fPicked, [a, b]); },
        question: function (n) { return interp(F.fQuestion, [n]); },
        marks: function (n) { return interp(n === 1 ? F.fMarks1 : F.fMarksN, [n]); },
        answered: function (a, b) { return interp(F.fAnswered, [a, b]); },
      };
      // Unsaved text and timers stay out of Alpine's reactive state.
      var dirty = {}, selVersion = 0, savedSel = 0, chain = Promise.resolve();
      var debounceId = null, tickId = null, syncId = null, retryId = null, closing = false;
      // retryOk: automatic retries (online event, 10 s timer) run only after a transient failure
      // (offline, 5xx, 429). A refused save (other 4xx) waits for the candidate's next edit.
      var comp = null, retryOk = true, shownErr = '';
      // Unsaved work that blocks submit. Text left in a question the candidate has not chosen
      // (its textarea is disabled) does not count: those answers are not marked.
      function unsaved() {
        if (selVersion !== savedSel) return true;
        return Object.keys(dirty).some(function (k) { return comp ? comp.keyChosen(k) : true; });
      }
      function anyDirty() { return Object.keys(dirty).length > 0 || selVersion !== savedSel; }

      return {
        T: T, st: null, items: [], sections: [], texts: {}, chosen: {}, photos: {}, limited: {},
        loadErr: '', saveState: '', remaining: 0, offset: 0, submitting: false,

        init() {
          var self = this;
          comp = this;
          this.load();
          document.addEventListener('visibilitychange', function () { if (document.hidden) self.flush(); });
          // keepalive lets the last save outlive the page (Auth.apiFetch passes fetch options through).
          window.addEventListener('pagehide', function () { self.flush(true); });
          window.addEventListener('beforeunload', function (e) {
            if (unsaved() && !closing) { e.preventDefault(); e.returnValue = ''; }
          });
          // A save that did not land is tried again when the connection returns and every 10 s.
          window.addEventListener('online', function () { if (retryOk && anyDirty()) self.flush(); });
          retryId = setInterval(function () { if (retryOk && anyDirty() && navigator.onLine !== false) self.flush(); }, 10000);
        },

        // ── Loading ─────────────────────────────────────────
        async load() {
          this.loadErr = '';
          try {
            var r = await api('sessions/' + cfg.sessionId + '/');
            if (!r.res) return;
            if (!r.res.ok || !r.body) throw new Error('load');
            this.apply(r.body);
          } catch (e) { this.loadErr = T.loadFail; }
        },
        apply(d) {
          // A closed paper (submitted, or time ran out) is not written on: the page moves on.
          if (d.status !== 'active') { location.reload(); return; }
          this.st = d;
          this.items = d.items || [];
          var texts = {}, chosen = {}, photos = {}, limited = {}, self = this;
          (d.section_rules || []).forEach(function (r) {
            if (r.answer && r.answer < (r.questions || []).length) (r.questions || []).forEach(function (n) { limited[n] = true; });
          });
          this.items.forEach(function (it) {
            texts[it.key] = dirty[it.key] !== undefined ? dirty[it.key] : (it.text || '');
            if (limited[it.number] && it.selected) chosen[it.number] = true;
            if (it.has_photo) photos[it.key] = Object.assign({}, self.photos[it.key] || {}, { url: it.photo_url, busy: false });
          });
          this.texts = texts; this.limited = limited; this.photos = Object.assign({}, this.photos, photos);
          if (!selVersion || selVersion === savedSel) this.chosen = chosen;   // keep ticks that are not saved yet
          this.buildSections();
          this.syncClock(d);
          this.startTimers();
        },
        buildSections() {
          var byNumber = {}, order = [], self = this;
          this.items.forEach(function (it) {
            var g = byNumber[it.number];
            if (!g) { g = byNumber[it.number] = { number: it.number, parent_stem: '', diagram: '', items: [] }; order.push(g); }
            if (it.parent_stem && !g.parent_stem) g.parent_stem = it.parent_stem;
            if (it.diagram && !g.diagram) g.diagram = it.diagram;
            g.items.push(it);
          });
          var used = {}, secs = [];
          (this.st.section_rules || []).forEach(function (r, i) {
            var groups = (r.questions || []).map(function (n) { used[n] = true; return byNumber[n]; }).filter(Boolean);
            if (!groups.length) return;
            var total = (r.questions || []).length;
            secs.push({ key: 's' + i, label: r.label || '', answer: r.answer || total, total: total,
                        limited: !!(r.answer && r.answer < total), picked: 0, groups: groups });
          });
          var rest = order.filter(function (g) { return !used[g.number]; });
          if (rest.length) secs.push({ key: 'rest', label: '', answer: rest.length, total: rest.length, limited: false, picked: 0, groups: rest });
          this.sections = secs;
          this.updatePicked();
        },
        updatePicked() {
          var self = this;
          this.sections.forEach(function (sec) {
            sec.picked = sec.groups.filter(function (g) { return self.chosen[g.number]; }).length;
          });
        },

        // ── Clock ───────────────────────────────────────────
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
        startTimers() {
          var self = this;
          if (tickId) return;
          tickId = setInterval(function () { self.onTick(); }, 1000);
          syncId = setInterval(function () { self.resync(); }, 60000);
        },
        onTick() {
          if (!this.st) return;
          this.remaining = this.calcRemaining();
          if (this.remaining <= 0 && !closing) { closing = true; this.timeUp(); }
        },
        async resync() {
          try {
            var r = await api('sessions/' + cfg.sessionId + '/');
            if (!r.res || !r.res.ok) return;
            if (r.body.status !== 'active') { location.reload(); return; }
            this.st = Object.assign({}, this.st, { now: r.body.now, deadline_at: r.body.deadline_at });
            this.syncClock(r.body);
          } catch (e) { /* offline: keep counting on the last offset */ }
        },
        // The server closes the sitting itself once its grace period is over; send what we have
        // and keep asking until it is closed.
        async timeUp() {
          await this.flush();            // one last save; the server's deadline and grace decide what it keeps
          for (var i = 0; i < 12; i++) {
            try {
              var s = await api('sessions/' + cfg.sessionId + '/submit/', post({}));
              if (s.res && s.res.ok) { location.reload(); return; }
              var r = await api('sessions/' + cfg.sessionId + '/');
              if (r.res && r.res.ok && r.body.status !== 'active') { location.reload(); return; }
            } catch (e) { /* retry */ }
            await new Promise(function (ok) { setTimeout(ok, 5000); });
          }
          closing = false;
        },

        // ── Writing ─────────────────────────────────────────
        get isLocked() { return !this.st || this.st.status !== 'active' || closing || this.submitting; },
        keyChosen(key) {
          var it = this.items.find(function (x) { return x.key === key; });
          return !it || this.isChosen(it.number);
        },
        isChosen(n) { return !this.limited[n] || !!this.chosen[n]; },
        get chosenCount() { var self = this; return this.items.filter(function (it) { return self.isChosen(it.number); }).length; },
        get answeredCount() {
          var self = this;
          return this.items.filter(function (it) {
            return self.isChosen(it.number) && (((self.texts[it.key] || '').trim()) || (self.photos[it.key] && self.photos[it.key].url));
          }).length;
        },
        get saveLabel() { return { saving: T.saving, saved: T.saved, offline: T.saveRetry, failed: T.saveRetry }[this.saveState] || ''; },
        onInput(it, ev) {
          var v = ev.target.value;
          this.texts[it.key] = v;
          dirty[it.key] = v;
          retryOk = true; shownErr = '';
          this.saveState = 'saving';
          var self = this;
          if (debounceId) clearTimeout(debounceId);
          debounceId = setTimeout(function () { self.flush(); }, 3000);   // autosave 3 s after the last keystroke; also on blur
        },
        toggle(g, sec, ev) {
          var on = ev.target.checked;
          if (on && sec.picked >= sec.answer) { ev.target.checked = false; this.announceLimit(); return; }
          this.chosen = Object.assign({}, this.chosen);
          if (on) this.chosen[g.number] = true; else delete this.chosen[g.number];
          selVersion++;
          retryOk = true; shownErr = '';
          this.updatePicked();
          this.saveState = 'saving';
          var self = this;
          if (debounceId) clearTimeout(debounceId);
          debounceId = setTimeout(function () { self.flush(); }, 800);
        },
        announceLimit() {
          try { var root = window.Alpine && Alpine.$data(document.documentElement); if (root && root.showToast) root.showToast(fxT().limitHit, 'info'); } catch (e) { /* ignore */ }
        },
        // Saves run one after another: a call waits for the save already in flight, then sends
        // whatever is still unsaved. It resolves when that is done; check unsaved() for the outcome.
        flush(keepalive) {
          if (debounceId) { clearTimeout(debounceId); debounceId = null; }
          var self = this;
          chain = chain.then(function () { return self.flushOnce(keepalive); }, function () { return self.flushOnce(keepalive); });
          return chain;
        },
        async flushOnce(keepalive) {
          if (!this.st) return;
          var keys = Object.keys(dirty), selNow = selVersion;
          if (!keys.length && selNow === savedSel) return;
          var answers = {};
          keys.forEach(function (k) { answers[k] = { text: dirty[k] }; });
          var body = { answers: answers };
          if (selNow !== savedSel) body.selected = Object.keys(this.chosen).map(Number);
          var opts = post(body);
          // keepalive bodies are capped (~64 KB) by browsers; a bigger one would fail silently.
          if (keepalive && opts.body.length < 60000) opts.keepalive = true;
          try {
            var r = await api('sessions/' + cfg.sessionId + '/written/', opts);
            if (!r.res) return;
            if (r.res.ok) {
              keys.forEach(function (k) { if (dirty[k] === answers[k].text) delete dirty[k]; });
              savedSel = selNow;
              retryOk = true; shownErr = '';
              this.st = Object.assign({}, this.st, { now: r.body.now, deadline_at: r.body.deadline_at });
              this.syncClock(r.body);
              this.saveState = anyDirty() ? 'saving' : 'saved';
              return;
            }
            var st = r.res.status, code = (r.body && r.body.error_type) || '';
            if (st === 409) { location.reload(); return; }      // the sitting closed while we were writing
            if (st >= 500 || st === 429) { this.saveState = 'failed'; return; }   // transient: the timer retries
            // Refused (the server rejects the whole batch). Say so once, drop the part that cannot be
            // kept, and send the rest again so the other answers still save.
            retryOk = false;
            this.saveState = 'failed';
            this.warnOnce(code, r.body);
            if (code === 'section_limit') {
              selVersion = savedSel = 0;                 // the server's choice stands
              await this.load();
              retryOk = true;
              if (Object.keys(dirty).length) await this.flushOnce();
            } else if (code === 'text_too_long') {
              var self = this;
              keys.forEach(function (k) {
                if (dirty[k].length > 10000) { dirty[k] = dirty[k].slice(0, 10000); self.texts[k] = dirty[k]; }
              });
              retryOk = true;
              await this.flushOnce();
            }
          } catch (e) {
            this.saveState = 'offline';              // network failure: the answers stay in `dirty`; the timer retries
          }
        },
        warnOnce(code, body) {
          if (shownErr === code) return;
          shownErr = code;
          AlDialog.apiError(body, { title: fxT().cantSave });
        },

        // ── Photos of drawings and tables ───────────────────
        photoNote(it) {
          var p = this.photos[it.key], F2 = fxT();
          if (!p) return '';
          if (p.busy) return F2.photoBusy + (p.pct != null ? ' ' + p.pct + '%' : '');
          return p.url ? F2.photoOk : '';
        },
        async pickPhoto(it, ev) {
          var file = ev.target.files && ev.target.files[0], self = this;
          ev.target.value = '';
          if (!file || this.isLocked) return;
          var payload = new FormData();
          payload.append('key', it.key);
          payload.append('photo', file);
          this.photos = Object.assign({}, this.photos);
          this.photos[it.key] = Object.assign({}, this.photos[it.key] || {}, { busy: true, pct: 0 });
          try {
            var res = await Auth.apiFetch(API + 'sessions/' + cfg.sessionId + '/written/photo/', {
              method: 'POST', body: payload, uploadLabel: file.name,
              onProgress: function (pct) { self.photos[it.key].pct = pct; },
            });
            if (!res) return;
            var b = null;
            try { b = await res.json(); } catch (e) { b = null; }
            if (res.ok && b) {
              this.photos[it.key] = { busy: false, pct: 100, url: b.photo_url + '?t=' + Date.now() };
              this.saveState = 'saved';
            } else if (res.status === 409) {
              location.reload();
            } else {
              this.photos[it.key] = Object.assign({}, this.photos[it.key], { busy: false });
              AlDialog.apiError(b, { title: fxT().photoFail });
            }
          } catch (e) {
            this.photos[it.key] = Object.assign({}, this.photos[it.key], { busy: false });
            AlDialog.apiError(null, { title: fxT().photoFail });
          }
        },

        // ── Submit ──────────────────────────────────────────
        async confirmSubmit(opener) {
          var F2 = fxT();
          var r = await AlDialog.confirm({
            icon: 'question', title: F2.submitTitle, text: F2.submitText,
            confirmText: F2.submitConfirm, cancelText: F2.keepGoing, returnFocus: opener,
          });
          if (r && r.isConfirmed) this.doSubmit(opener);
        },
        async doSubmit(opener) {
          if (this.submitting) return;
          this.submitting = true;
          try {
            await this.flush();
            // A paper cannot be reopened after it is submitted: never submit with answers that did not save.
            if (unsaved()) {
              AlDialog.warning(fxT().cantSubmit, fxT().unsavedText, { returnFocus: opener });
              return;
            }
            var r = await api('sessions/' + cfg.sessionId + '/submit/', post({}));
            if (!r.res) return;
            if (r.res.ok || r.res.status === 409) { location.reload(); return; }
            AlDialog.apiError(r.body, { title: fxT().cantSubmit, returnFocus: opener });
          } catch (e) {
            AlDialog.apiError(null, { title: fxT().cantSubmit, returnFocus: opener });
          } finally { this.submitting = false; }
        },
      };
    });

    // ── Result: certificate for a final attempt with every paper taken ───
    Alpine.data('fullExamResult', function () {
      return {
        busy: false, cert: null, announce: '',
        async getCertificate(opener) {
          var el = this.$root, d = el.dataset;
          if (this.busy) return;
          this.busy = true;
          try {
            var r = await api('certificates/', post({ full_attempt_id: d.attemptId }));
            if (!r.res) return;
            if (r.res.ok) { this.cert = r.body; this.announce = d.certReady || ''; }
            else AlDialog.apiError(r.body, { title: d.certFail, returnFocus: opener });
          } catch (e) {
            AlDialog.apiError(null, { title: d.certFail, returnFocus: opener });
          } finally { this.busy = false; }
        },
      };
    });
  });

})();
