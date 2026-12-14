/* Course finance UI (apps/finance). Shared helpers (window.Fin) + one Alpine
 * component per page. Loaded by templates/finance/*.html above Alpine (see
 * CLAUDE.md §10). Every action is re-checked server-side; `caps` only decides
 * which buttons to show. Labels come from two JSON islands: #finance-labels
 * (model choices, {% finance_labels %}) and #finance-i18n (UI strings,
 * templates/finance/_i18n.html). */
(function () {
  'use strict';

  function island(id) {
    try { return JSON.parse(document.getElementById(id).textContent); } catch (e) { return {}; }
  }
  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
      var r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });
  }

  var Fin = {
    _L: null, _T: null,
    get L() { return this._L || (this._L = island('finance-labels')); },
    get T() { return this._T || (this._T = island('finance-i18n')); },
    label: function (group, key) {
      var g = this.L[group] || {};
      return (key && g[key]) || key || '—';
    },
    t: function (key, vars) {
      var s = this.T[key] || key;
      if (vars) Object.keys(vars).forEach(function (k) { s = s.split('{' + k + '}').join(vars[k]); });
      return s;
    },
    money: function (v, cur) {
      if (v === null || v === undefined || v === '') return '—';
      var n = Number(v);
      var s = isNaN(n) ? String(v) : n.toLocaleString(document.documentElement.lang || undefined,
        { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      return cur ? s + ' ' + cur : s;
    },
    num: function (v) { var n = Number(v); return isNaN(n) ? 0 : n; },
    // "≈ 7.93 USD" in the viewer's chosen equivalent currency ($store.fx,
    // static/js/currency.js); '' when off, same currency or no rate. Indicative only.
    approx: function (v, cur) {
      var fx = window.Alpine && Alpine.store('fx');
      var s = fx ? fx.approx(v, cur) : '';
      return s ? '≈ ' + s : '';
    },
    date: function (d) {
      if (!d) return '—';
      try { return new Date(d).toLocaleDateString(document.documentElement.lang || undefined, { year: 'numeric', month: 'short', day: 'numeric' }); }
      catch (e) { return d; }
    },
    dateTime: function (d) {
      if (!d) return '—';
      try { return new Date(d).toLocaleString(document.documentElement.lang || undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }); }
      catch (e) { return d; }
    },
    qs: function (obj) {
      var p = new URLSearchParams();
      Object.keys(obj || {}).forEach(function (k) {
        var v = obj[k];
        if (v !== null && v !== undefined && v !== '') p.set(k, v);
      });
      return p.toString();
    },
    uuid: uuid,
    api: async function (url, opts) {
      opts = opts || {};
      var init = { method: opts.method || 'GET' };
      if (opts.body instanceof FormData) init.body = opts.body;
      else if (opts.body !== undefined) init.body = JSON.stringify(opts.body);
      var res;
      try {
        res = opts.queued ? await Auth.apiFetchQueued(url, init, { kind: 'finance', client_id: opts.clientId })
                          : await Auth.apiFetch(url, init);
      } catch (e) {
        return { ok: false, status: 0, data: { detail: Fin.t('network') } };
      }
      if (!res) return { ok: false, status: 401, data: {} };
      if (res.queued) return { ok: false, queued: true, status: 0, data: {} };
      var data = {};
      try { data = await res.json(); } catch (e) { /* empty body */ }
      return { ok: res.ok, status: res.status, data: data || {} };
    },
    post: function (url, body) { return Fin.api(url, { method: 'POST', body: body || {} }); },
    err: function (r) {
      var d = (r && r.data) || {};
      if (typeof d.detail === 'string') return d.detail;
      if (d.field_errors) {
        var k = Object.keys(d.field_errors)[0];
        var v = d.field_errors[k];
        return k + ': ' + (Array.isArray(v) ? v.join(' ') : v);
      }
      var keys = Object.keys(d);
      if (keys.length && Array.isArray(d[keys[0]])) return keys[0] + ': ' + d[keys[0]].join(' ');
      return Fin.t('failed', { code: r ? r.status : 0 });
    },
    // A refused or failed request as an AlDialog (offline message when no answer came back).
    fail: function (r, opts) {
      return AlDialog.apiError(r && r.status ? r.data : null, opts);
    },
    toast: function (msg) { window.dispatchEvent(new CustomEvent('al:toast', { detail: msg })); },
    openPdf: async function (url, title) { if (window.AlPdf && window.AlPdf.openAuth) { var ok = await window.AlPdf.openAuth(url, title || 'Finance Report'); if (!ok) Fin.toast(Fin.t('failed', { code: 0 })); return; } return Fin.download(url, title); },
    download: async function (url, name) {
      try {
        var res = await Auth.apiFetch(url);
        if (!res || !res.ok) {
          var data = {};
          try { data = await res.json(); } catch (e) { /* not JSON */ }
          Fin.toast(Fin.err({ status: res ? res.status : 0, data: data }));
          return;
        }
        var blob = await res.blob();
        var cd = res.headers.get('Content-Disposition') || '';
        var m = cd.match(/filename="([^"]+)"/);
        var href = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = href;
        a.download = (m && m[1]) || name || 'download';
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () { URL.revokeObjectURL(href); }, 1000);
      } catch (e) {
        Fin.toast(Fin.t('network'));
      }
    },
    /* Reason/amount dialog (templates/finance/_dialog.html). Resolves to
       {reason, amount, extra} or null when cancelled. */
    ask: function (opts) {
      var dlg = document.getElementById('fin-dialog');
      if (!dlg) return Promise.resolve(null);
      opts = opts || {};
      var $ = function (sel) { return dlg.querySelector(sel); };
      $('[data-fin="title"]').textContent = opts.title || '';
      $('[data-fin="message"]').textContent = opts.message || '';
      $('[data-fin="message"]').hidden = !opts.message;
      var reasonWrap = $('[data-fin="reason-wrap"]');
      var reason = $('#fin-dialog-reason');
      reasonWrap.hidden = opts.reason === false;
      reason.value = opts.reasonValue || '';
      reason.required = !!opts.reasonRequired;
      $('[data-fin="reason-label"]').textContent = opts.reasonLabel || Fin.t('reason');
      $('[data-fin="reason-req"]').hidden = !opts.reasonRequired;
      var amountWrap = $('[data-fin="amount-wrap"]');
      var amount = $('#fin-dialog-amount');
      amountWrap.hidden = !opts.amount;
      amount.value = opts.amountValue || '';
      amount.required = !!opts.amountRequired;
      $('[data-fin="amount-label"]').textContent = opts.amountLabel || Fin.t('amount');
      var extraWrap = $('[data-fin="extra-wrap"]');
      var extra = $('#fin-dialog-extra');
      extraWrap.hidden = !opts.extraLabel;
      extra.value = opts.extraValue || '';
      $('[data-fin="extra-label"]').textContent = opts.extraLabel || '';
      var ok = $('[data-fin="ok"]');
      ok.textContent = opts.okLabel || Fin.t('confirm');
      ok.className = 'al-btn ' + (opts.danger ? 'al-btn-danger' : 'al-btn-primary');
      var opener = document.activeElement;
      return new Promise(function (resolve) {
        var form = $('form');
        function done(val) {
          form.removeEventListener('submit', onSubmit);
          dlg.removeEventListener('close', onClose);
          if (dlg.open) dlg.close();
          if (opener && opener.focus) opener.focus();
          resolve(val);
        }
        function onSubmit(e) {
          e.preventDefault();
          if (!form.reportValidity()) return;
          done({ reason: reason.value.trim(), amount: amount.value.trim(), extra: extra.value.trim() });
        }
        function onClose() { done(null); }
        form.addEventListener('submit', onSubmit);
        dlg.addEventListener('close', onClose);
        dlg.showModal();
        (opts.amount ? amount : (opts.reason === false ? ok : reason)).focus();
      });
    },
    loadCaps: async function () {
      var r = await Fin.api('/api/v1/finance/staff/me/');
      return r.ok ? r.data : { capabilities: [], platform_wide: false };
    },
    standingClass: function (s) {
      return {
        paid: 'fin-pill fin-pill--ok', covered: 'fin-pill fin-pill--ok', credit: 'fin-pill fin-pill--info',
        partial: 'fin-pill fin-pill--warn', unpaid: 'fin-pill fin-pill--bad', cancelled: 'fin-pill',
        verified: 'fin-pill fin-pill--ok', completed: 'fin-pill fin-pill--ok', applied: 'fin-pill fin-pill--ok',
        approved: 'fin-pill fin-pill--info', committed: 'fin-pill fin-pill--info', issued: 'fin-pill fin-pill--info',
        pending: 'fin-pill fin-pill--warn', requested: 'fin-pill fin-pill--warn', due: 'fin-pill fin-pill--warn',
        overdue: 'fin-pill fin-pill--bad', rejected: 'fin-pill fin-pill--bad', reversed: 'fin-pill fin-pill--bad',
        revoked: 'fin-pill fin-pill--bad', void: 'fin-pill', withdrawn: 'fin-pill',
        critical: 'fin-pill fin-pill--bad', warning: 'fin-pill fin-pill--warn', info: 'fin-pill fin-pill--info'
      }[s] || 'fin-pill';
    },
    nowLocal: function () {
      var d = new Date();
      d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
      return d.toISOString().slice(0, 16);
    }
  };
  window.Fin = Fin;

  /* Shared bits mixed into every staff page component. */
  function base() {
    return {
      Fin: Fin,
      loading: true,
      denied: false,
      caps: [],
      platformWide: false,
      busy: {},
      can: function (c) { return this.caps.indexOf(c) !== -1; },
      opts: function (group) {
        var g = Fin.L[group] || {};
        return Object.keys(g).map(function (k) { return { k: k, v: g[k] }; });
      },
      async bootCaps(required) {
        var me = await Fin.loadCaps();
        this.caps = me.capabilities || [];
        this.platformWide = !!me.platform_wide;
        if (required && !this.can(required)) { this.denied = true; this.loading = false; return false; }
        return true;
      },
      async act(key, fn) {
        if (this.busy[key]) return null;
        this.busy = Object.assign({}, this.busy, { [key]: true });
        try { return await fn(); } finally {
          var b = Object.assign({}, this.busy); delete b[key]; this.busy = b;
        }
      }
    };
  }

  // ─────────────────────────────────────────────────────────────
  // Dashboard
  // ─────────────────────────────────────────────────────────────
  window.financeDashboard = function () {
    return Object.assign(base(), {
      filters: { currency: '', organization: '', course: '', student: '', payment_status: '',
                 funding_source: '', date_from: '', date_to: '' },
      studentLabel: '', studentQuery: '', studentResults: [],
      orgs: [], courses: [], summary: null, accounts: [], page: { page: 1, pages: 1, count: 0 },
      exportReport: 'statements',
      kpis: ['course_price', 'discounts', 'scholarships', 'net_payable', 'cash_collected', 'refunds',
             'net_cash', 'outstanding'],
      async init() {
        if (!(await this.bootCaps('can_view'))) return;
        var qs = new URLSearchParams(location.search);
        Object.keys(this.filters).forEach(function (k) { if (qs.get(k)) this.filters[k] = qs.get(k); }, this);
        var self = this;
        Fin.api('/api/v1/courses/?page_size=100&is_free=false').then(function (r) {
          if (r.ok) self.courses = (r.data.results || r.data || []);
        });
        if (this.platformWide) {
          Fin.api('/api/v1/organizations/?page_size=100').then(function (r) {
            if (r.ok) self.orgs = (r.data.results || r.data || []);
          });
        }
        await this.load();
      },
      async load() {
        this.loading = true;
        var q = Fin.qs(this.filters);
        history.replaceState(null, '', q ? '?' + q : location.pathname);
        var r = await Fin.api('/api/v1/finance/reports/summary/?' + q);
        if (r.status === 403) { this.denied = true; this.loading = false; return; }
        this.summary = r.ok ? r.data : null;
        await this.loadAccounts(1);
        this.loading = false;
      },
      async loadAccounts(p) {
        var f = Object.assign({}, this.filters, { page: p, page_size: 20 });
        delete f.funding_source; delete f.date_from; delete f.date_to; delete f.organization;
        var r = await Fin.api('/api/v1/finance/accounts/?' + Fin.qs(f));
        if (r.ok) {
          this.accounts = r.data.results || [];
          this.page = { page: r.data.page || p, pages: r.data.pages || 1, count: r.data.count || 0 };
        }
      },
      currencies() { return this.summary ? Object.keys(this.summary.currencies) : []; },
      cur(c) { return this.summary.currencies[c]; },
      reset() {
        Object.keys(this.filters).forEach(function (k) { this.filters[k] = ''; }, this);
        this.studentLabel = '';
        this.load();
      },
      async searchStudents() {
        var q = this.studentQuery.trim();
        if (q.length < 2) { this.studentResults = []; return; }
        var r = await Fin.api('/api/v1/finance/students/?q=' + encodeURIComponent(q));
        this.studentResults = r.ok ? r.data.results : [];
      },
      pickStudent(s) {
        this.filters.student = s.id;
        this.studentLabel = s.name + ' (' + s.email + ')';
        this.studentQuery = ''; this.studentResults = [];
        this.load();
      },
      clearStudent() { this.filters.student = ''; this.studentLabel = ''; this.load(); },
      exportUrl(fmt) {
        return '/api/v1/finance/reports/export/?' + Fin.qs(Object.assign({ report: this.exportReport, fmt: fmt }, this.filters));
      },
      doExport(fmt) { return this.act('export-' + fmt, () => fmt === 'pdf' ? Fin.openPdf(this.exportUrl('pdf'), this.exportReport) : Fin.download(this.exportUrl(fmt))); },
      statusEntries(c) {
        var counts = this.cur(c).status_counts || {};
        return Object.keys(counts).filter(function (k) { return counts[k] > 0; })
          .map(function (k) { return { key: k, n: counts[k] }; });
      }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // Payments: record + verification queue
  // ─────────────────────────────────────────────────────────────
  window.financePayments = function () {
    return Object.assign(base(), {
      status: 'pending', q: '', payments: [], page: { page: 1, pages: 1, count: 0 },
      filters: { method: '', payer_type: '', date_from: '', date_to: '', sort: '-received_at' },
      filtersActive() { var f = this.filters; return !!(f.method || f.payer_type || f.date_from || f.date_to || f.sort !== '-received_at'); },
      clearFilters() { this.filters = { method: '', payer_type: '', date_from: '', date_to: '', sort: '-received_at' }; this.load(1); },
      form: null, accountQuery: '', accountResults: [], account: null, formError: '', needsConfirm: false,
      blankForm() {
        return { amount: '', method: 'mobile_money', provider: '', transaction_reference: '', payer_type: 'student',
                 payer_name: '', received_at: Fin.nowLocal(), fee_amount: '', notes: '', confirm_duplicate: false,
                 allow_overpayment: false };
      },
      async init() {
        if (!(await this.bootCaps('can_view'))) return;
        this.form = this.blankForm();
        var acc = new URLSearchParams(location.search).get('account');
        if (acc) {
          var r = await Fin.api('/api/v1/finance/accounts/' + encodeURIComponent(acc) + '/');
          if (r.ok) this.account = r.data;
        }
        await this.load(1);
      },
      async load(p) {
        this.loading = true;
        var r = await Fin.api('/api/v1/finance/payments/?' + Fin.qs(Object.assign(
          { status: this.status === 'all' ? '' : this.status, q: this.q, page: p }, this.filters)));
        if (r.status === 403) { this.denied = true; }
        if (r.ok) {
          this.payments = r.data.results || [];
          this.page = { page: r.data.page || p, pages: r.data.pages || 1, count: r.data.count || 0 };
        }
        this.loading = false;
      },
      setStatus(s) { this.status = s; this.load(1); },
      async searchAccounts() {
        var q = this.accountQuery.trim();
        if (q.length < 2) { this.accountResults = []; return; }
        var r = await Fin.api('/api/v1/finance/accounts/?' + Fin.qs({ q: q, status: 'open', page_size: 10 }));
        this.accountResults = r.ok ? r.data.results : [];
      },
      async pickAccount(a) {
        var r = await Fin.api('/api/v1/finance/accounts/' + a.id + '/');
        this.account = r.ok ? r.data : null;
        this.accountQuery = ''; this.accountResults = [];
      },
      async submit() {
        if (!this.account) return;
        this.formError = '';
        var file = this.$refs.evidence && this.$refs.evidence.files[0];
        var body = Object.assign({}, this.form, {
          account: this.account.id,
          received_at: new Date(this.form.received_at).toISOString(),
          fee_amount: this.form.fee_amount || '0',
          client_id: Fin.uuid()
        });
        var r;
        if (file) {
          var fd = new FormData();
          Object.keys(body).forEach(function (k) { fd.append(k, body[k]); });
          fd.append('evidence', file);
          r = await this.act('record', () => Fin.api('/api/v1/finance/payments/', { method: 'POST', body: fd }));
        } else {
          // No file: safe to queue offline -- client_id makes the replay idempotent.
          r = await this.act('record', () => Fin.api('/api/v1/finance/payments/', { method: 'POST', body: body, queued: true, clientId: body.client_id }));
        }
        if (!r) return;
        if (r.queued) { Fin.toast(Fin.t('queued')); this.resetForm(); return; }
        if (!r.ok) {
          this.needsConfirm = r.data && r.data.code === 'possible_duplicate';
          // A possible duplicate is answered inline with the "record anyway" box.
          if (this.needsConfirm) this.formError = Fin.err(r); else Fin.fail(r);
          return;
        }
        Fin.toast(Fin.t('payment_recorded'));
        this.resetForm();
        this.setStatus('pending');
      },
      resetForm() {
        this.form = this.blankForm(); this.account = null; this.needsConfirm = false; this.formError = '';
        if (this.$refs.evidence) this.$refs.evidence.value = '';
      },
      async verify(p) {
        var ans = await Fin.ask({ title: Fin.t('verify_title'), message: Fin.t('verify_msg', { amount: Fin.money(p.amount, p.currency), ref: p.transaction_reference || '—' }), reasonLabel: Fin.t('note_optional'), okLabel: Fin.t('verify') });
        if (!ans) return;
        var r = await this.act(p.id, () => Fin.post('/api/v1/finance/payments/' + p.id + '/verify/', { note: ans.reason }));
        Fin.toast(r.ok ? Fin.t('verified_toast', { n: r.data.receipt_number }) : Fin.err(r));
        if (r.ok) this.load(this.page.page);
      },
      async reject(p) {
        var ans = await Fin.ask({ title: Fin.t('reject_title'), reasonRequired: true, okLabel: Fin.t('reject'), danger: true });
        if (!ans) return;
        var r = await this.act(p.id, () => Fin.post('/api/v1/finance/payments/' + p.id + '/reject/', { reason: ans.reason }));
        Fin.toast(r.ok ? Fin.t('done') : Fin.err(r));
        if (r.ok) this.load(this.page.page);
      },
      async reverse(p) {
        var ans = await Fin.ask({ title: Fin.t('reverse_title'), message: Fin.t('reverse_msg'), reasonRequired: true, okLabel: Fin.t('reverse'), danger: true });
        if (!ans) return;
        var r = await this.act(p.id, () => Fin.post('/api/v1/finance/payments/' + p.id + '/reverse/', { reason: ans.reason }));
        Fin.toast(r.ok ? Fin.t('done') : Fin.err(r));
        if (r.ok) this.load(this.page.page);
      },
      receipt(p) { return Fin.openPdf('/api/v1/finance/payments/' + p.id + '/receipt/', p.receipt_number || 'Receipt'); },
      evidence(p) { return Fin.download('/api/v1/finance/payments/' + p.id + '/evidence/'); },
      refMethods: ['mobile_money', 'bank_transfer', 'card', 'cheque'],
      refRequired() { return this.refMethods.indexOf(this.form.method) !== -1; }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // Refunds
  // ─────────────────────────────────────────────────────────────
  window.financeRefunds = function () {
    return Object.assign(base(), {
      status: 'requested', refunds: [], page: { page: 1, pages: 1, count: 0 },
      async init() {
        if (!(await this.bootCaps('can_view'))) return;
        await this.load(1);
      },
      async load(p) {
        this.loading = true;
        var r = await Fin.api('/api/v1/finance/refunds/?' + Fin.qs({ status: this.status === 'all' ? '' : this.status, page: p }));
        if (r.ok) {
          this.refunds = r.data.results || [];
          this.page = { page: r.data.page || p, pages: r.data.pages || 1, count: r.data.count || 0 };
        }
        this.loading = false;
      },
      setStatus(s) { this.status = s; this.load(1); },
      async decide(rf, approve) {
        var ans = await Fin.ask({ title: approve ? Fin.t('approve_refund') : Fin.t('reject_refund'),
          message: Fin.money(rf.amount, rf.currency) + ' — ' + rf.reason,
          reasonLabel: approve ? Fin.t('note_optional') : Fin.t('reason'), reasonRequired: !approve,
          okLabel: approve ? Fin.t('approve') : Fin.t('reject'), danger: !approve });
        if (!ans) return;
        var r = await this.act(rf.id, () => Fin.post('/api/v1/finance/refunds/' + rf.id + '/' + (approve ? 'approve' : 'reject') + '/', { note: ans.reason }));
        Fin.toast(r.ok ? Fin.t('done') : Fin.err(r));
        if (r.ok) this.load(this.page.page);
      },
      async complete(rf) {
        var ans = await Fin.ask({ title: Fin.t('complete_refund'), message: Fin.t('complete_refund_msg', { amount: Fin.money(rf.amount, rf.currency) }),
          reasonLabel: Fin.t('payout_reference'), reasonRequired: true, okLabel: Fin.t('mark_paid_out') });
        if (!ans) return;
        var r = await this.act(rf.id, () => Fin.post('/api/v1/finance/refunds/' + rf.id + '/complete/', { transaction_reference: ans.reason }));
        Fin.toast(r.ok ? Fin.t('done') : Fin.err(r));
        if (r.ok) this.load(this.page.page);
      }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // Scholarships: programmes, applications, awards
  // ─────────────────────────────────────────────────────────────
  window.financeScholarships = function () {
    return Object.assign(base(), {
      tab: 'programmes', scholarships: [], applications: [], awards: [], courses: [],
      edit: null, editError: '', awardFor: null, awardForm: { student: '', studentLabel: '', course: '' },
      studentQuery: '', studentResults: [], appStatus: 'pending', awardStatus: '',
      async init() {
        if (!(await this.bootCaps('can_view'))) return;
        var self = this;
        Fin.api('/api/v1/courses/?page_size=100&is_free=false').then(function (r) {
          if (r.ok) self.courses = (r.data.results || r.data || []);
        });
        var t = new URLSearchParams(location.search).get('tab');
        if (t) this.tab = t;
        await this.load();
      },
      async load() {
        this.loading = true;
        if (this.tab === 'programmes') {
          var r = await Fin.api('/api/v1/finance/scholarships/?page_size=100');
          this.scholarships = r.ok ? (r.data.results || []) : [];
        } else if (this.tab === 'applications') {
          var r2 = await Fin.api('/api/v1/finance/scholarship-applications/?' + Fin.qs({ status: this.appStatus, page_size: 100 }));
          this.applications = r2.ok ? (r2.data.results || []) : [];
        } else {
          var r3 = await Fin.api('/api/v1/finance/scholarship-awards/?' + Fin.qs({ status: this.awardStatus, page_size: 100 }));
          this.awards = r3.ok ? (r3.data.results || []) : [];
        }
        this.loading = false;
      },
      setTab(t) { this.tab = t; this.load(); },
      coverageText(s) {
        if (s.coverage_type === 'full') return Fin.label('coverage', 'full');
        return s.coverage_mode === 'percent' ? Fin.num(s.coverage_value) + '%' : Fin.money(s.coverage_value, s.currency);
      },
      openEdit(s) {
        this.editError = '';
        this.edit = s ? JSON.parse(JSON.stringify(s)) : {
          name: '', funder_name: '', funder_type: 'institution', coverage_type: 'full', coverage_mode: 'percent',
          coverage_value: '', currency: '', courses: [], max_awards: 0, budget_amount: '', eligibility_criteria: '',
          description: '', accepts_applications: true, opens_at: '', closes_at: '', is_active: true
        };
        ['opens_at', 'closes_at'].forEach(function (k) { if (this.edit[k]) this.edit[k] = this.edit[k].slice(0, 16); }, this);
        this.$nextTick(() => this.$refs.editDialog.showModal());
      },
      async saveEdit() {
        var body = Object.assign({}, this.edit);
        ['opens_at', 'closes_at'].forEach(function (k) { body[k] = body[k] ? new Date(body[k]).toISOString() : null; });
        if (body.budget_amount === '') body.budget_amount = null;
        if (body.coverage_value === '') body.coverage_value = 0;
        delete body.utilisation;
        var url = '/api/v1/finance/scholarships/' + (body.id ? body.id + '/' : '');
        var r = await this.act('save', () => Fin.api(url, { method: body.id ? 'PATCH' : 'POST', body: body }));
        if (!r.ok) { Fin.fail(r); return; }
        this.$refs.editDialog.close();
        Fin.toast(Fin.t('saved'));
        this.load();
      },
      openAward(s) {
        this.awardFor = s; this.awardForm = { student: '', studentLabel: '', course: '' }; this.editError = '';
        this.$nextTick(() => this.$refs.awardDialog.showModal());
      },
      async searchStudents() {
        var q = this.studentQuery.trim();
        if (q.length < 2) { this.studentResults = []; return; }
        var r = await Fin.api('/api/v1/finance/students/?q=' + encodeURIComponent(q));
        this.studentResults = r.ok ? r.data.results : [];
      },
      pickStudent(s) {
        this.awardForm.student = s.id; this.awardForm.studentLabel = s.name + ' (' + s.email + ')';
        this.studentQuery = ''; this.studentResults = [];
      },
      async saveAward() {
        var r = await this.act('award', () => Fin.post('/api/v1/finance/scholarships/' + this.awardFor.id + '/award/',
          { student: this.awardForm.student, course: this.awardForm.course }));
        if (!r.ok) { Fin.fail(r); return; }
        this.$refs.awardDialog.close();
        Fin.toast(Fin.t('awarded', { n: r.data.letter_number }));
        this.load();
      },
      async decide(a, approve) {
        var ans = await Fin.ask({ title: approve ? Fin.t('approve_application') : Fin.t('reject_application'),
          message: a.student_name + ' — ' + a.course_title + ': ' + a.statement,
          reasonLabel: approve ? Fin.t('note_optional') : Fin.t('reason'), reasonRequired: !approve,
          okLabel: approve ? Fin.t('approve') : Fin.t('reject'), danger: !approve });
        if (!ans) return;
        var r = await this.act(a.id, () => Fin.post('/api/v1/finance/scholarship-applications/' + a.id + '/' + (approve ? 'approve' : 'reject') + '/', { note: ans.reason }));
        Fin.toast(r.ok ? Fin.t('done') : Fin.err(r));
        if (r.ok) this.load();
      },
      async revoke(a) {
        var ans = await Fin.ask({ title: Fin.t('revoke_award'), message: Fin.t('revoke_award_msg'), reasonRequired: true, okLabel: Fin.t('revoke'), danger: true });
        if (!ans) return;
        var r = await this.act(a.id, () => Fin.post('/api/v1/finance/scholarship-awards/' + a.id + '/revoke/', { reason: ans.reason }));
        Fin.toast(r.ok ? Fin.t('done') : Fin.err(r));
        if (r.ok) this.load();
      },
      letter(a) { return Fin.openPdf('/api/v1/finance/scholarship-awards/' + a.id + '/letter/', a.letter_number || 'Award Confirmation'); }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // Discounts
  // ─────────────────────────────────────────────────────────────
  window.financeDiscounts = function () {
    return Object.assign(base(), {
      discounts: [], courses: [], edit: null, editError: '',
      async init() {
        if (!(await this.bootCaps('can_view'))) return;
        var self = this;
        Fin.api('/api/v1/courses/?page_size=100&is_free=false').then(function (r) {
          if (r.ok) self.courses = (r.data.results || r.data || []);
        });
        await this.load();
      },
      async load() {
        this.loading = true;
        var r = await Fin.api('/api/v1/finance/discounts/?page_size=100');
        this.discounts = r.ok ? (r.data.results || []) : [];
        this.loading = false;
      },
      valueText(d) { return d.kind === 'percent' ? Fin.num(d.value) + '%' : Fin.money(d.value, d.currency); },
      expired(d) { return d.valid_until && new Date(d.valid_until) < new Date(); },
      openEdit(d) {
        this.editError = '';
        this.edit = d ? JSON.parse(JSON.stringify(d)) : { name: '', code: '', kind: 'percent', value: '', currency: '',
          courses: [], eligibility: '', valid_from: '', valid_until: '', max_uses: 0, self_service: false, is_active: true };
        ['valid_from', 'valid_until'].forEach(function (k) { if (this.edit[k]) this.edit[k] = this.edit[k].slice(0, 16); }, this);
        this.$nextTick(() => this.$refs.editDialog.showModal());
      },
      async saveEdit() {
        var body = Object.assign({}, this.edit);
        ['valid_from', 'valid_until'].forEach(function (k) { body[k] = body[k] ? new Date(body[k]).toISOString() : null; });
        delete body.uses;
        var url = '/api/v1/finance/discounts/' + (body.id ? body.id + '/' : '');
        var r = await this.act('save', () => Fin.api(url, { method: body.id ? 'PATCH' : 'POST', body: body }));
        if (!r.ok) { Fin.fail(r); return; }
        this.$refs.editDialog.close();
        Fin.toast(Fin.t('saved'));
        this.load();
      },
      async remove(d) {
        var ans = await Fin.ask({ title: Fin.t('delete_discount'), message: Fin.t('delete_discount_msg'), reason: false, okLabel: Fin.t('delete'), danger: true });
        if (!ans) return;
        var r = await this.act(d.id, () => Fin.api('/api/v1/finance/discounts/' + d.id + '/', { method: 'DELETE' }));
        Fin.toast(r.ok || r.status === 204 ? Fin.t('done') : Fin.err(r));
        this.load();
      }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // Reconciliation & controls
  // ─────────────────────────────────────────────────────────────
  window.financeControls = function () {
    return Object.assign(base(), {
      exceptions: [], integrity: null, runs: [], result: null, recon: { currency: 'SLE', period_start: '', period_end: '' },
      reconError: '', audit: [], auditPage: { page: 1, pages: 1 }, severity: '',
      async init() {
        if (!(await this.bootCaps('can_view'))) return;
        await Promise.all([this.loadExceptions(), this.loadRuns(), this.loadAudit(1)]);
        this.loading = false;
      },
      async loadExceptions() {
        var r = await Fin.api('/api/v1/finance/reports/exceptions/');
        this.exceptions = r.ok ? r.data.results : [];
        var i = await Fin.api('/api/v1/finance/reports/integrity/');
        this.integrity = i.ok ? i.data : null;
      },
      shownExceptions() {
        var s = this.severity;
        return s ? this.exceptions.filter(function (e) { return e.severity === s; }) : this.exceptions;
      },
      async loadRuns() {
        var r = await Fin.api('/api/v1/finance/reports/runs/');
        this.runs = r.ok ? r.data.results : [];
      },
      async loadAudit(p) {
        var r = await Fin.api('/api/v1/finance/audit/?page=' + p);
        if (r.ok) { this.audit = r.data.results || []; this.auditPage = { page: r.data.page || p, pages: r.data.pages || 1 }; }
      },
      async reconcile() {
        this.reconError = '';
        var file = this.$refs.statement.files[0];
        if (!file) { this.reconError = Fin.t('choose_file'); return; }
        var fd = new FormData();
        fd.append('statement', file);
        Object.keys(this.recon).forEach((k) => { if (this.recon[k]) fd.append(k, this.recon[k]); });
        var r = await this.act('recon', () => Fin.api('/api/v1/finance/reports/reconcile/', { method: 'POST', body: fd }));
        if (!r.ok) { Fin.fail(r); return; }
        this.result = r.data;
        this.loadRuns();
        this.loadExceptions();
      },
      // Audit action codes (PAYMENT_VERIFIED, ...) are stable identifiers kept
      // verbatim in the record and exports; shown here as readable words.
      auditAction(e) {
        var t = String(e.action || '').replace(/_/g, ' ').toLowerCase();
        return t.charAt(0).toUpperCase() + t.slice(1);
      },
      diff(e) {
        var parts = [];
        var keys = Object.keys(Object.assign({}, e.before || {}, e.after || {}));
        keys.forEach(function (k) {
          var b = (e.before || {})[k], a = (e.after || {})[k];
          if (JSON.stringify(b) !== JSON.stringify(a)) {
            parts.push(k + ': ' + (b === undefined ? '∅' : JSON.stringify(b)) + ' → ' + (a === undefined ? '∅' : JSON.stringify(a)));
          }
        });
        return parts.join('; ');
      }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // Settings (superadmin): course policies + finance staff grants
  // ─────────────────────────────────────────────────────────────
  window.financeSettings = function () {
    return Object.assign(base(), {
      policies: [], courses: [], defaults: {}, staff: [], edit: null, editError: '',
      userQuery: '', userResults: [], fxEdit: {},
      capFields: ['can_view', 'can_export', 'can_record_payments', 'can_verify_payments', 'can_request_refunds',
                  'can_approve_refunds', 'can_manage_scholarships', 'can_manage_discounts', 'can_adjust_accounts',
                  'can_issue_invoices', 'can_send_reminders', 'can_reconcile'],
      async init() {
        if (!(await this.bootCaps('can_manage_pricing'))) return;
        var results = await Promise.all([
          Fin.api('/api/v1/finance/policies/?page_size=100'),
          Fin.api('/api/v1/courses/?page_size=100&is_free=false'),
          Fin.api('/api/v1/finance/policies/defaults/'),
          Fin.api('/api/v1/finance/staff/?page_size=100')
        ]);
        this.policies = results[0].ok ? (results[0].data.results || []) : [];
        this.courses = results[1].ok ? (results[1].data.results || results[1].data || []) : [];
        this.defaults = results[2].ok ? results[2].data : {};
        this.staff = results[3].ok ? (results[3].data.results || []) : [];
        await this.$store.fx.load(true);
        this.fillRates();
        this.loading = false;
      },
      fillRates() {
        var e = {};
        this.$store.fx.rows.forEach(function (r) { e[r.currency] = r.units_per_usd; });
        this.fxEdit = e;
      },
      fxInverse(v) {
        var n = Number(String(v || '').replace(/,/g, ''));
        return n > 0 ? (1 / n).toLocaleString(document.documentElement.lang || undefined, { maximumSignificantDigits: 4 }) + ' USD' : '—';
      },
      async saveRate(r) {
        var r2 = await this.act('fx' + r.currency, () => Fin.post('/api/v1/finance/exchange-rates/set/',
          { currency: r.currency, units_per_usd: String(this.fxEdit[r.currency]).replace(/,/g, '') }));
        if (!r2.ok) { Fin.fail(r2); return; }
        this.$store.fx.apply(r2.data);
        this.fillRates();
        Fin.toast(Fin.t('done'));
      },
      rows() {
        var byCourse = {};
        this.policies.forEach(function (p) { byCourse[p.course] = p; });
        return this.courses.map(function (c) { return { course: c, policy: byCourse[c.id] || null }; });
      },
      openPolicy(row) {
        this.editError = '';
        this.edit = Object.assign({ course: row.course.id, _title: row.course.title }, this.defaults, row.policy || {});
        this.$nextTick(() => this.$refs.policyDialog.showModal());
      },
      async savePolicy() {
        var body = Object.assign({}, this.edit);
        var id = body.id;
        delete body._title; delete body.id; delete body.course_title; delete body.course_slug; delete body.updated_at;
        var r = await this.act('policy', () => Fin.api('/api/v1/finance/policies/' + (id ? id + '/' : ''), { method: id ? 'PATCH' : 'POST', body: body }));
        if (!r.ok) { Fin.fail(r); return; }
        this.$refs.policyDialog.close();
        Fin.toast(Fin.t('saved'));
        this.init();
      },
      async resetPolicy(row) {
        var ans = await Fin.ask({ title: Fin.t('reset_policy'), message: Fin.t('reset_policy_msg'), reason: false, okLabel: Fin.t('reset') });
        if (!ans) return;
        var r = await this.act(row.policy.id, () => Fin.api('/api/v1/finance/policies/' + row.policy.id + '/', { method: 'DELETE' }));
        Fin.toast(r.ok || r.status === 204 ? Fin.t('done') : Fin.err(r));
        this.init();
      },
      async searchUsers() {
        var q = this.userQuery.trim();
        if (q.length < 2) { this.userResults = []; return; }
        var r = await Fin.api('/api/v1/users/?search=' + encodeURIComponent(q));
        var list = r.ok ? (r.data.results || []) : [];
        this.userResults = list.filter(function (u) { return ['admin', 'superadmin', 'auditor'].indexOf(u.role) !== -1; });
      },
      async grant(u) {
        var r = await this.act('grant', () => Fin.post('/api/v1/finance/staff/', { user: u.id }));
        Fin.toast(r.ok ? Fin.t('saved') : Fin.err(r));
        this.userQuery = ''; this.userResults = [];
        if (r.ok) this.init();
      },
      async toggleCap(s, cap) {
        var body = {}; body[cap] = !s[cap];
        var r = await this.act(s.id + cap, () => Fin.api('/api/v1/finance/staff/' + s.id + '/', { method: 'PATCH', body: body }));
        if (r.ok) Object.assign(s, r.data); else Fin.toast(Fin.err(r));
      },
      async revokeStaff(s) {
        var ans = await Fin.ask({ title: Fin.t('remove_access'), message: s.user_email, reason: false, okLabel: Fin.t('remove'), danger: true });
        if (!ans) return;
        var r = await this.act(s.id, () => Fin.api('/api/v1/finance/staff/' + s.id + '/', { method: 'DELETE' }));
        Fin.toast(r.ok || r.status === 204 ? Fin.t('done') : Fin.err(r));
        this.init();
      }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // Student financial profile (staff)
  // ─────────────────────────────────────────────────────────────
  function accountsMixin() {
    return {
      openAcc: {},
      toggle(id) { var o = Object.assign({}, this.openAcc); o[id] = !o[id]; this.openAcc = o; },
      kv(a) {
        var t = a.totals;
        return [
          ['course_price', t.course_price], ['discounts', t.discounts], ['scholarships', t.scholarships],
          ['cancellations', t.cancellations], ['adjustments', t.adjustments], ['net_payable', t.net_payable],
          ['cash_collected', t.cash_collected], ['paid_by_student', t.paid_by_student],
          ['paid_by_third_parties', t.paid_by_third_parties], ['refunds', t.refunds],
          ['outstanding', t.outstanding], ['credit', t.credit]
        ].filter(function (p) { return Fin.num(p[1]) !== 0 || ['course_price', 'net_payable', 'outstanding'].indexOf(p[0]) !== -1; });
      },
      summaryCurrencies() { return this.profile ? Object.keys(this.profile.summary) : []; }
    };
  }

  window.financeStudent = function (studentId) {
    return Object.assign(base(), accountsMixin(), {
      profile: null, discounts: [],
      async init() {
        if (!(await this.bootCaps('can_view'))) return;
        await this.load();
        if (this.can('can_manage_discounts')) {
          var r = await Fin.api('/api/v1/finance/discounts/?page_size=100');
          this.discounts = r.ok ? (r.data.results || []).filter(function (d) { return d.is_active; }) : [];
        }
      },
      async load() {
        var r = await Fin.api('/api/v1/finance/students/' + studentId + '/');
        if (r.status === 404 || r.status === 403) { this.denied = true; }
        this.profile = r.ok ? r.data : null;
        if (this.profile && this.profile.accounts.length === 1) this.openAcc[this.profile.accounts[0].id] = true;
        this.loading = false;
      },
      async run(key, url, body, msg) {
        var r = await this.act(key, () => Fin.post(url, body));
        Fin.toast(r.ok ? (msg || Fin.t('done')) : Fin.err(r));
        if (r.ok) await this.load();
        return r;
      },
      async adjust(a) {
        var ans = await Fin.ask({ title: Fin.t('adjust_title'), message: Fin.t('adjust_msg'), amount: true, amountRequired: true,
          amountLabel: Fin.t('signed_amount', { cur: a.currency }), reasonRequired: true });
        if (ans) this.run(a.id, '/api/v1/finance/accounts/' + a.id + '/adjust/', { amount: ans.amount, reason: ans.reason });
      },
      async applyDiscount(a, discountId) {
        if (!discountId) return;
        var ans = await Fin.ask({ title: Fin.t('apply_discount'), reasonLabel: Fin.t('note_optional') });
        if (ans) this.run(a.id, '/api/v1/finance/accounts/' + a.id + '/apply-discount/', { discount: discountId, reason: ans.reason });
      },
      async cancel(a) {
        var ans = await Fin.ask({ title: Fin.t('cancel_title'), message: Fin.t('cancel_msg'), amount: true,
          amountLabel: Fin.t('credit_amount', { cur: a.currency }), reasonRequired: true, okLabel: Fin.t('cancel_enrolment'), danger: true });
        if (ans) this.run(a.id, '/api/v1/finance/accounts/' + a.id + '/cancel/', { reason: ans.reason, credit_amount: ans.amount || null });
      },
      async invoice(a) {
        var ans = await Fin.ask({ title: Fin.t('issue_invoice'), message: Fin.t('invoice_msg'), reason: false, amount: true,
          amountLabel: Fin.t('instalment_number_optional'), extraLabel: Fin.t('due_date_optional') });
        if (ans) this.run(a.id, '/api/v1/finance/accounts/' + a.id + '/invoice/', { instalment_number: ans.amount || null, due_date: ans.extra || null }, Fin.t('invoice_issued'));
      },
      async remind(a) {
        var r = await this.act('remind' + a.id, () => Fin.post('/api/v1/finance/accounts/' + a.id + '/remind/', {}));
        if (!r.ok && r.data.code === 'reminder_not_sent') {
          var ans = await Fin.ask({ title: Fin.t('remind_again'), message: Fin.err(r), reason: false, okLabel: Fin.t('send_anyway') });
          if (ans) await this.run('remind' + a.id, '/api/v1/finance/accounts/' + a.id + '/remind/', { force: true }, Fin.t('reminder_sent'));
          return;
        }
        Fin.toast(r.ok ? Fin.t('reminder_sent') : Fin.err(r));
      },
      async reverseEntry(a, e) {
        var ans = await Fin.ask({ title: Fin.t('reverse_entry'), message: Fin.label('entry', e.type) + ' ' + Fin.money(e.amount, a.currency), reasonRequired: true, okLabel: Fin.t('reverse'), danger: true });
        if (ans) this.run(e.id, '/api/v1/finance/accounts/' + a.id + '/reverse-entry/', { entry: e.id, reason: ans.reason });
      },
      async requestRefund(a, p) {
        var ans = await Fin.ask({ title: Fin.t('request_refund'), message: Fin.t('refund_msg', { credit: Fin.money(a.totals.credit, a.currency) }),
          amount: true, amountRequired: true, amountValue: a.totals.credit !== '0.00' ? a.totals.credit : '',
          amountLabel: Fin.t('amount_cur', { cur: a.currency }), reasonRequired: true });
        if (ans) this.run(p.id, '/api/v1/finance/refunds/', { payment: p.id, amount: ans.amount, reason: ans.reason }, Fin.t('refund_requested'));
      },
      async openAccount(e) {
        this.run(e.enrollment_id, '/api/v1/finance/accounts/open/', { enrollment: e.enrollment_id }, Fin.t('account_opened'));
      },
      async voidInvoice(inv) {
        var ans = await Fin.ask({ title: Fin.t('void_invoice'), reasonRequired: true, okLabel: Fin.t('void'), danger: true });
        if (ans) this.run(inv.id, '/api/v1/finance/invoices/' + inv.id + '/void/', { reason: ans.reason });
      },
      receipt(p) { return Fin.openPdf('/api/v1/finance/payments/' + p.id + '/receipt/', p.receipt_number || 'Receipt'); },
      invoicePdf(i) { return Fin.openPdf('/api/v1/finance/invoices/' + i.id + '/pdf/', i.number || 'Invoice'); },
      letter(w) { return Fin.openPdf('/api/v1/finance/scholarship-awards/' + w.id + '/letter/', w.letter_number || 'Award Confirmation'); },
      statementUrl(fmt) { return '/api/v1/finance/reports/export/?' + Fin.qs({ report: 'statements', student: studentId, fmt: fmt }); },
      transactionsUrl(fmt) { return '/api/v1/finance/reports/export/?' + Fin.qs({ report: 'transactions', student: studentId, fmt: fmt }); }
    });
  };

  // ─────────────────────────────────────────────────────────────
  // My finances (student self-service)
  // ─────────────────────────────────────────────────────────────
  window.myFinance = function () {
    return Object.assign(base(), accountsMixin(), {
      profile: null, report: null, reportError: '', scholarshipCourse: '', scholarshipList: [],
      applyFor: null, applyStatement: '', applyError: '', courseOptions: [],
      async init() {
        this.$store.fx.load();
        var r = await Fin.api('/api/v1/finance/me/');
        this.profile = r.ok ? r.data : null;
        if (this.profile && this.profile.accounts.length === 1) this.openAcc[this.profile.accounts[0].id] = true;
        var r2 = await Fin.api('/api/v1/enrollments/?page_size=100');
        var list = r2.ok ? (r2.data.results || r2.data || []) : [];
        this.courseOptions = list.map(function (e) { return { slug: e.course_slug, title: e.course_title }; })
          .filter(function (c) { return c.slug; });
        // Arriving from a course page (?course=<slug>): offer that course even
        // before enrolment -- an approved award is applied when the student enrols.
        var want = new URLSearchParams(location.search).get('course');
        if (want && !this.scholarshipCourse) {
          if (!this.courseOptions.some(function (c) { return c.slug === want; })) {
            this.courseOptions.unshift({ slug: want, title: new URLSearchParams(location.search).get('title') || want });
          }
          this.scholarshipCourse = want;
          this.findScholarships();
        }
        this.loading = false;
      },
      openReport(a) {
        this.reportError = '';
        this.report = { account: a, amount: a.totals.outstanding, method: 'mobile_money', provider: '',
                        transaction_reference: '', payer_type: 'student', payer_name: '', received_at: Fin.nowLocal() };
        this.$nextTick(() => this.$refs.reportDialog.showModal());
      },
      // All outstanding balances in one currency (indicative); null if a rate is missing.
      outstandingTotal() {
        var fx = this.$store.fx, to = fx.show, by = {};
        if (!this.profile || !to) return null;
        var curs = this.summaryCurrencies();
        if (curs.length < 2) return null;
        curs.forEach((c) => { by[c] = this.profile.summary[c].outstanding; });
        var t = fx.total(by, to);
        return t === null ? null : fx.fmt(t, to);
      },
      async submitReport() {
        var body = Object.assign({}, this.report, { account: this.report.account.id, client_id: Fin.uuid(),
          received_at: new Date(this.report.received_at).toISOString() });
        var r = await this.act('report', () => Fin.api('/api/v1/finance/me/payments/', { method: 'POST', body: body, queued: true, clientId: body.client_id }));
        if (r.queued) { this.$refs.reportDialog.close(); Fin.toast(Fin.t('queued')); return; }
        if (!r.ok) { Fin.fail(r); return; }
        this.$refs.reportDialog.close();
        Fin.toast(Fin.t('payment_reported'));
        this.init();
      },
      async findScholarships() {
        this.scholarshipList = [];
        if (!this.scholarshipCourse) return;
        var r = await Fin.api('/api/v1/finance/me/scholarships/?course=' + encodeURIComponent(this.scholarshipCourse));
        this.scholarshipList = r.ok ? r.data.results : [];
      },
      openApply(s) {
        this.applyFor = s; this.applyStatement = ''; this.applyError = '';
        this.$nextTick(() => this.$refs.applyDialog.showModal());
      },
      async submitApply() {
        var r = await this.act('apply', () => Fin.post('/api/v1/finance/me/apply/', { scholarship: this.applyFor.id, course_slug: this.scholarshipCourse, statement: this.applyStatement }));
        if (!r.ok) { Fin.fail(r); return; }
        this.$refs.applyDialog.close();
        Fin.toast(Fin.t('application_sent'));
        this.init();
      },
      async withdraw(a) {
        var r = await this.act(a.id, () => Fin.post('/api/v1/finance/me/applications/' + a.id + '/withdraw/', {}));
        Fin.toast(r.ok ? Fin.t('done') : Fin.err(r));
        if (r.ok) this.init();
      },
      coverageText(s) {
        if (s.coverage_type === 'full') return Fin.label('coverage', 'full');
        return s.coverage_mode === 'percent' ? Fin.num(s.coverage_value) + '%' : Fin.money(s.coverage_value, s.currency);
      },
      receipt(p) { return Fin.openPdf('/api/v1/finance/me/receipts/' + p.id + '/', p.receipt_number || 'Receipt'); },
      invoicePdf(i) { return Fin.openPdf('/api/v1/finance/me/invoices/' + i.id + '/', i.number || 'Invoice'); },
      letter(w) { return Fin.openPdf('/api/v1/finance/me/awards/' + w.id + '/', w.letter_number || 'Award Confirmation'); },
      statementPdf() { return Fin.openPdf('/api/v1/finance/me/statement-pdf/', 'Financial Statement'); }
    });
  };
  // ─────────────────────────────────────────────────────────────
  // All payments: course, exam and school fees in one read-only list
  // (apps/finance/all_payments.py decides who sees which rows).
  // ─────────────────────────────────────────────────────────────
  window.financeAllPayments = function () {
    var FILTERS = ['q', 'kind', 'status', 'method', 'payer_type', 'currency', 'organization',
                   'date_from', 'date_to', 'amount_min', 'amount_max'];
    function blank() { var f = {}; FILTERS.forEach(function (k) { f[k] = ''; }); return f; }
    function viewKey() { return Auth.userKey('al-fin-all-payments-view'); }
    return Object.assign(base(), {
      filters: blank(),
      sortKey: 'received_at', sortDesc: true, view: 'table', pageSize: 20,
      payments: [], totals: [], current: null, page: { page: 1, pages: 1, count: 0 },
      meta: { kinds: [], currencies: [], can_export: false, platform_wide: false, organizations: [] },
      _seq: 0,
      async init() {
        var qs = new URLSearchParams(location.search);
        FILTERS.forEach(function (k) { if (qs.get(k)) this.filters[k] = qs.get(k); }, this);
        var sort = qs.get('sort');
        if (sort) { this.sortDesc = sort.charAt(0) === '-'; this.sortKey = sort.replace(/^-/, ''); }
        var size = parseInt(qs.get('page_size'), 10);
        if ([20, 50, 100].indexOf(size) !== -1) this.pageSize = size;
        var saved = null;
        try { saved = localStorage.getItem(viewKey()); } catch (e) { /* storage off */ }
        if (saved === 'cards' || saved === 'table') this.view = saved;
        // Phones start in cards unless the user chose otherwise.
        else if (window.matchMedia && matchMedia('(max-width:640px)').matches) this.view = 'cards';
        await this.load(parseInt(qs.get('page'), 10) || 1);
      },
      sortParam() { return (this.sortDesc ? '-' : '') + this.sortKey; },
      query(extra) {
        return Fin.qs(Object.assign({}, this.filters, { sort: this.sortParam() }, extra || {}));
      },
      async load(p) {
        var seq = ++this._seq;
        this.loading = true;
        var q = this.query({ page: p > 1 ? p : '', page_size: this.pageSize !== 20 ? this.pageSize : '' });
        history.replaceState(null, '', q ? '?' + q : location.pathname);
        var r = await Fin.api('/api/v1/finance/all-payments/?' + this.query({ page: p, page_size: this.pageSize }));
        if (seq !== this._seq) return;   // a newer request has started
        if (r.status === 403) { this.denied = true; this.loading = false; return; }
        if (r.status === 404 && p > 1) { return this.load(1); }   // filters shrank the result
        if (r.ok) {
          this.payments = r.data.results || [];
          this.totals = r.data.totals || [];
          this.meta = Object.assign(this.meta, r.data.meta || {});
          this.page = { page: r.data.page || p, pages: r.data.pages || 1, count: r.data.count || 0 };
        } else {
          Fin.fail(r);
        }
        this.loading = false;
      },
      activeFilters() { return FILTERS.some(function (k) { return !!this.filters[k]; }, this); },
      reset() { this.filters = blank(); this.load(1); },
      sortBy(key) {
        if (this.sortKey === key) this.sortDesc = !this.sortDesc;
        else { this.sortKey = key; this.sortDesc = key === 'received_at' || key === 'amount' || key === 'recorded_at'; }
        this.load(1);
      },
      applySort() { this.load(1); },
      toggleDir() { this.sortDesc = !this.sortDesc; this.load(1); },
      ariaSort(key) { return this.sortKey !== key ? 'none' : (this.sortDesc ? 'descending' : 'ascending'); },
      arrow(key) { return this.sortKey === key && !this.sortDesc ? 'M6 3l4 5H2z' : 'M6 9L2 4h8z'; },
      setView(v) {
        this.view = v;
        try { localStorage.setItem(viewKey(), v); } catch (e) { /* storage off */ }
      },
      countLabel(n) {
        return interpolate(ngettext('%s payment', '%s payments', n), [n]);
      },
      open(p) {
        this.current = p;
        this.$nextTick(() => { if (!this.$refs.drawer.open) this.$refs.drawer.showModal(); });
      },
      openReceipt(p) {
        // Close the modal drawer first: the PDF viewer would open underneath it.
        var url = p.receipt_url, title = p.receipt_number;
        this.$refs.drawer.close();
        return Fin.openPdf(url, title);
      },
      exportAs(fmt) {
        return this.act('x-' + fmt, () => Fin.download('/api/v1/finance/all-payments/export/?' + this.query({ fmt: fmt })));
      }
    });
  };
})();
