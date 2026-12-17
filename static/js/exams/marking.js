/* Marking queue for written papers: /exams/marking/ (templates/exams/marking.html).
 *
 *   markingQueue  the page: "Confirm all AI marks on this script"
 *   markingRow    one part: confirm the AI mark, or change it with a comment
 *
 * API: /api/v1/exam-bank/marking/ (apps/exambank/full_exam_views.py), always
 * through Auth.apiFetch (cookies + CSRF, 401 refresh). The server decides who
 * may mark and checks every mark (whole or half marks, comment on a change).
 * Strings come from window.MK_T. Loaded before Alpine (templates/base.html).
 */
(function () {
  'use strict';
  var API = '/api/v1/exam-bank/marking/';

  function T() { return window.MK_T || {}; }

  async function post(path, data) {
    var res = await Auth.apiFetch(API + path, { method: 'POST', body: JSON.stringify(data || {}) });
    if (!res) return { res: null, body: null };
    var body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    return { res: res, body: body };
  }

  document.addEventListener('alpine:init', function () {

    Alpine.data('markingQueue', function () {
      return {
        busy: false, err: '', announce: '',
        async confirmAll(sessionId) {
          if (this.busy || !sessionId) return;
          this.busy = true; this.err = '';
          try {
            var r = await post(encodeURIComponent(sessionId) + '/confirm-all/', {});
            if (!r.res) return;
            if (r.res.ok) {
              location.reload();   // the server renders the confirmed marks
              return;
            }
            this.err = (r.body && r.body.detail) || T().offline || '';
          } catch (e) {
            this.err = T().offline || '';
          } finally { this.busy = false; }
        },
      };
    });

    Alpine.data('markingRow', function (cfg) {
      cfg = cfg || {};
      return {
        id: cfg.id, ai: cfg.ai, max: cfg.max, status: cfg.status, finalMarks: cfg.finalMarks,
        final: !!cfg.final, marks: cfg.finalMarks !== null && cfg.finalMarks !== undefined ? cfg.finalMarks : (cfg.ai || ''),
        comment: '', busy: false, err: '', T: T(),
        changing() {
          if (this.marks === '' || this.marks === null) return false;
          return this.ai === null || Number(this.marks) !== Number(this.ai);
        },
        async save() {
          if (this.busy || this.final) return;
          this.busy = true; this.err = '';
          var data = { comment: this.comment };
          if (this.marks !== '' && this.marks !== null) data.marks = String(this.marks);
          try {
            var r = await post('answers/' + encodeURIComponent(this.id) + '/confirm/', data);
            if (!r.res) return;
            var b = r.body || {};
            if (r.res.ok) {
              this.status = b.status; this.finalMarks = b.final_marks; this.marks = b.final_marks;
              this.final = b.attempt_status === 'final';
              this.$dispatch('mk-announce', T().saved || '');
              return;
            }
            this.err = b.detail || T().offline || '';
          } catch (e) {
            this.err = T().offline || '';
          } finally { this.busy = false; }
        },
      };
    });
  });
})();
