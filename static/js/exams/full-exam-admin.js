/* Full exam admin (/admin-tools/full-exams/): list, assemble, checklist, publish.
 * API: /api/v1/exam-bank/full-exams/ (apps/exambank/full_exam_views.py).
 * Loaded before Alpine (templates/base.html); strings via gettext(). */
(function () {
  'use strict';
  var API = '/api/v1/exam-bank/';
  function gt(s) { return window.gettext ? window.gettext(s) : s; }
  function fmt(s, args, named) {
    if (window.interpolate) return window.interpolate(s, args, named);
    if (named) return s.replace(/%\((\w+)\)s/g, function (m, k) { return args[k]; });
    var a = args.slice(); return s.replace(/%s/g, function () { return a.shift(); });
  }

  async function api(path, opts) {
    var res = await Auth.apiFetch(API + path, opts || {});
    if (!res) return { res: null, body: null };
    var body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    return { res: res, body: body };
  }
  function json(method, data) {
    return { method: method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data || {}) };
  }

  window.fullExamAdmin = function () {
    return {
      T: {
        exams: gt('full exams'), published: gt('Published'), draft: gt('Draft'), toFix: gt('things to fix'),
        edit: gt('Edit this full exam'), create: gt('New full exam'), removePaper: gt('Remove this paper'),
        cantLoad: gt('Could not load the full exams. Try again.'),
        checklist: gt('Before publishing'),
        preview: gt('Preview'), diagram: gt('Diagram for this question'), minutes: gt('min'),
        maxMarks: gt('marks'), weight: gt('weight'), questions: gt('questions'),
        drawing: gt('Answer by drawing (photo upload)'), written: gt('Written answer'),
        markOne: gt('1 mark'), markMany: gt('%s marks'),
        rule: gt('%(label)s: answer %(answer)s of questions %(questions)s'),
        deleteQ: gt('Delete this full exam?'), delete: gt('Delete'), cancel: gt('Cancel'),
        roles: { objective: gt('Objective'), theory: gt('Essay / Theory'), practical: gt('Alternative to Practical') }
      },
      list: { rows: [], count: 0, loading: false },
      papers: [], form: null, check: null, pv: null, pvAnswers: false, loadErr: '', _opener: null,

      init() { this.load(); this.loadPapers(); },
      roleName(r) { return this.T.roles[r] || r; },
      paperName(p) {
        return (p.paper_label || p.title) + ' (' + (this.T.roles[p.paper_role] || '?') + (p.year ? ', ' + p.year : '') + ')';
      },
      async load() {
        this.list.loading = true;
        try {
          var r = await api('full-exams/?page_size=50');
          if (!r.res || !r.res.ok) throw new Error('load');
          this.list.rows = r.body.results || []; this.list.count = r.body.count || 0; this.loadErr = '';
        } catch (e) { this.loadErr = this.T.cantLoad; } finally { this.list.loading = false; }
      },
      async loadPapers() {
        var subject = this.form && this.form.d.subject ? '&subject=' + encodeURIComponent(this.form.d.subject) : '';
        var r = await api('papers/?page_size=100' + subject);
        if (r.res && r.res.ok) this.papers = (r.body.results || []).filter(function (p) { return p.paper_role; });
      },
      blank() {
        return { title: '', exam_type: 'WASSCE', subject: '', year: '', sitting: '', attempt_window_days: 14,
                 papers: [{ position: 1, paper_id: '', weight: '' }] };
      },
      newExam(opener) { this._opener = opener; this.form = { id: null, d: this.blank(), busy: false, locked: false, sat: false }; this.loadPapers(); },
      editExam(r, opener) {
        this._opener = opener;
        var d = { title: r.title, exam_type: r.exam_type, subject: r.subject, year: r.year || '', sitting: r.sitting,
                  attempt_window_days: r.attempt_window_days,
                  papers: r.papers.map(function (p) { return { position: p.position, paper_id: p.paper_id, weight: p.weight || '', max_marks: p.max_marks }; }) };
        this.form = { id: r.id, d: d, busy: false, locked: r.is_published || !!r.has_attempts, sat: !!r.has_attempts };
        this.loadPapers();
      },
      closeForm() { this.form = null; if (this._opener) this._opener.focus(); },
      addPaper() {
        var next = this.form.d.papers.reduce(function (m, p) { return Math.max(m, p.position || 0); }, 0) + 1;
        this.form.d.papers.push({ position: next, paper_id: '', weight: '' });
      },
      removePaper(i) { this.form.d.papers.splice(i, 1); },
      async save() {
        var f = this.form; if (!f || f.busy) return;
        f.busy = true;
        var d = f.d;
        var body = { title: d.title, sitting: d.sitting, attempt_window_days: d.attempt_window_days };
        if (!f.sat) { body.exam_type = d.exam_type; body.subject = d.subject; body.year = d.year || null; }
        if (!f.locked) {
          body.papers = d.papers.filter(function (p) { return p.paper_id; }).map(function (p) {
            return { paper_id: p.paper_id, position: p.position, weight: p.weight === '' ? null : p.weight };
          });
        }
        var r = await api('full-exams/' + (f.id ? f.id + '/' : ''), json(f.id ? 'PATCH' : 'POST', body));
        f.busy = false;
        if (!r.res || !r.res.ok) { window.AlDialog && AlDialog.apiError(r.body, { returnFocus: this._opener }); return; }
        this.closeForm(); this.load();
      },
      async showChecklist(r) {
        var c = await api('full-exams/' + r.id + '/checklist/');
        if (c.res && c.res.ok) this.check = { title: this.T.checklist + ': ' + r.title, messages: c.body.messages || [] };
      },
      async showPreview(r, opener) {
        this._opener = opener || null;
        this.pv = { title: r.title, papers: [], loading: true };
        var c = await api('full-exams/' + r.id + '/preview/');
        if (!c.res || !c.res.ok) { this.pv = null; window.AlDialog && AlDialog.apiError(c.body, { returnFocus: opener }); return; }
        this.pv = { title: c.body.title, papers: c.body.papers || [], loading: false };
        this.$nextTick(() => { if (this.$refs.pv) this.$refs.pv.focus(); });
      },
      closePreview() {
        this.pv = null; this.pvAnswers = false;
        if (this._opener && this._opener.focus) this._opener.focus();
      },
      paperFacts(p) {
        return [this.roleName(p.role), p.minutes + ' ' + this.T.minutes, p.questions.length + ' ' + this.T.questions,
                p.max_marks + ' ' + this.T.maxMarks, this.T.weight + ' ' + p.weight].join(' · ');
      },
      ruleText(rule) {
        return fmt(this.T.rule, { label: rule.label || '', answer: rule.answer,
                                          questions: (rule.questions || []).join(', ') }, true);
      },
      writtenFacts(q) {
        var kind = q.answer_format === 'drawing' ? this.T.drawing : this.T.written;
        if (q.marks == null) return kind;
        return kind + ' · ' + (q.marks === 1 ? this.T.markOne : fmt(this.T.markMany, [q.marks]));
      },
      async publish(r) {
        var c = await api('full-exams/' + r.id + '/publish/', json('POST'));
        if (c.res && c.res.ok) { this.check = null; this.load(); return; }
        if (c.body && c.body.error_type === 'not_ready') {
          this.check = { title: this.T.checklist + ': ' + r.title, messages: (c.body.errors && c.body.errors.messages) || [] };
          return;
        }
        window.AlDialog && AlDialog.apiError(c.body);
      },
      async unpublish(r) {
        var c = await api('full-exams/' + r.id + '/unpublish/', json('POST'));
        if (c.res && c.res.ok) this.load(); else window.AlDialog && AlDialog.apiError(c.body);
      },
      async remove(r) {
        var ok = await AlDialog.confirm({ icon: 'warning', title: this.T.deleteQ, text: r.title, danger: true,
                                          confirmText: this.T.delete, cancelText: this.T.cancel });
        if (!ok || !ok.isConfirmed) return;
        var c = await api('full-exams/' + r.id + '/', { method: 'DELETE' });
        if (c.res && (c.res.ok || c.res.status === 204)) this.load(); else window.AlDialog && AlDialog.apiError(c.body);
      }
    };
  };
})();
