/* Currency helpers: Alpine store `$store.fx` (apps/finance/currency.py).
 *
 * - Indicative "≈" equivalents from the exchange rates a super admin sets on
 *   Finance > Settings (units per 1 USD). Display only: the ledger never
 *   converts, and what a learner owes stays in the course's own currency.
 * - The 2022 leone redenomination: 1,000 old leones (SLL) = 1 new leone (SLE).
 *   `looksOld()` flags a leone figure that was probably typed in old leones.
 *
 * Load non-deferred, before Alpine (CLAUDE.md §10). Rates load on first use
 * (`$store.fx.load()`), through Auth.apiFetch so the service worker can serve
 * the last copy offline. Strings live in the templates, not here.
 */
(function () {
  'use strict';

  var OLD_LEONE_FACTOR = 1000;
  // A leone figure at or above this is almost certainly in old leones: 50,000
  // new leones is over 2,000 US dollars.
  var OLD_LEONE_SUSPECT = 50000;
  var PREF_KEY = 'al-fx-show';

  function num(v) {
    if (v === null || v === undefined || v === '') return NaN;
    return Number(String(v).replace(/,/g, ''));
  }
  function fmt(n, cur) {
    var s = n.toLocaleString(document.documentElement.lang || undefined,
      { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return cur ? s + ' ' + cur : s;
  }
  function prefKey() {
    try { return (window.Auth && Auth.userKey) ? Auth.userKey(PREF_KEY) : PREF_KEY; } catch (e) { return PREF_KEY; }
  }

  var store = {
    rates: null,          // {code: units per USD}
    rows: [],
    currencies: [],
    show: 'USD',          // equivalent currency the viewer picked ('' = off)
    _loading: null,

    init: function () {
      try { var v = localStorage.getItem(prefKey()); if (v !== null) this.show = v; } catch (e) { /* storage off */ }
    },
    load: function (force) {
      if (this.rates && !force) return Promise.resolve(this);
      if (this._loading && !force) return this._loading;
      var self = this;
      this._loading = (async function () {
        try {
          var res = await Auth.apiFetch('/api/v1/finance/exchange-rates/');
          if (res && res.ok) self.apply(await res.json());
        } catch (e) { /* offline with nothing cached: no equivalents shown */ }
        return self;
      })();
      return this._loading;
    },
    apply: function (data) {
      if (!data || !data.rates) return;
      var r = {};
      Object.keys(data.rates).forEach(function (k) { r[k] = num(data.rates[k]); });
      this.rates = r;
      this.rows = data.rows || [];
      this.currencies = data.currencies || [];
    },
    setShow: function (code) {
      this.show = code || '';
      try { localStorage.setItem(prefKey(), this.show); } catch (e) { /* storage off */ }
    },
    // Old leones -> new leones; other currencies unchanged.
    current: function (amount, cur) {
      var n = num(amount);
      if (cur === 'SLL') return { amount: n / OLD_LEONE_FACTOR, currency: 'SLE' };
      return { amount: n, currency: cur };
    },
    convert: function (amount, from, to) {
      var c = this.current(amount, from);
      var dst = to === 'SLL' ? 'SLE' : to;
      if (isNaN(c.amount)) return null;
      if (c.currency === dst) return c.amount;
      if (!this.rates || !this.rates[c.currency] || !this.rates[dst]) return null;
      return c.amount / this.rates[c.currency] * this.rates[dst];
    },
    // "7.93 USD" in the viewer's chosen currency (or `to`); '' when there is
    // nothing useful to show (same currency, no rate, no amount).
    approx: function (amount, from, to) {
      var dst = to || this.show;
      if (!dst || !from || dst === from) return '';
      var v = this.convert(amount, from, dst);
      return v === null || isNaN(v) ? '' : fmt(v, dst);
    },
    // Sum {currency: amount} into one total in `to`; null if any rate is missing.
    total: function (byCurrency, to) {
      var self = this, sum = 0, ok = true;
      Object.keys(byCurrency || {}).forEach(function (cur) {
        var v = self.convert(byCurrency[cur], cur, to);
        if (v === null) ok = false; else sum += v;
      });
      return ok ? sum : null;
    },
    fmt: fmt,
    looksOld: function (amount, cur) {
      var n = num(amount);
      return (cur === 'SLE' || cur === 'SLL') && !isNaN(n) && n >= OLD_LEONE_SUSPECT;
    },
    toNew: function (amount) {
      var n = num(amount);
      return isNaN(n) ? '' : (Math.round(n / OLD_LEONE_FACTOR * 100) / 100).toFixed(2);
    },
    rateFor: function (cur) {
      return this.rates && this.rates[cur] ? this.rates[cur] : null;
    },
  };

  document.addEventListener('alpine:init', function () {
    window.Alpine.store('fx', store);
  });
  window.AlFx = store;
})();
