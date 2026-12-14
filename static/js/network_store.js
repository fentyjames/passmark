/* PassMark Online — bandwidth/network detection (window.AlNetwork). */
(function () {
  const PREF_KEY = 'al_quality_pref';       // 'auto' | 'hd' | 'sd' | 'low' | 'audio' | 'text'
  const SAVER_KEY = 'al_data_saver';        // 'true' | 'false'
  const PROBE_URL = '/api/v1/ping/';
  const PROBE_INTERVAL_MS = 10000;

  function readPref(key, fallback) {
    try { return localStorage.getItem(key) || fallback; } catch { return fallback; }
  }
  function writePref(key, val) {
    try { localStorage.setItem(key, val); } catch {}
  }

  // Mirror of apps/lessons/network_policy.classify_network — keep in lockstep
  // (tests/test_network_classify_parity.py runs both over the same table).
  // Worst signal wins; an RTT-only reading (no Network Information API:
  // iOS Safari, Firefox) can downgrade but never earns good/excellent.
  function classify(effectiveType, downlinkMbps, rttMs) {
    const downlink = (downlinkMbps != null && downlinkMbps > 0) ? downlinkMbps : null;
    const rtt = rttMs != null ? rttMs : null;
    if (effectiveType == null && downlink == null && rtt == null) return 'unknown';
    if (effectiveType === 'slow-2g' || (rtt != null && rtt >= 2000)
        || (downlink != null && downlink < 0.1)) return 'very_poor';
    if (effectiveType === '2g' || (rtt != null && rtt >= 800)
        || (downlink != null && downlink < 0.7)) return 'poor';
    if (effectiveType === '4g' && downlink != null && downlink > 1.5
        && rtt != null && rtt < 150) return 'excellent';
    if (effectiveType === '3g' && downlink != null && downlink <= 1.5
        && rtt != null && rtt < 400) return 'good';
    return 'moderate';
  }
  const QUALITY_TO_TIER = {
    excellent: 'hd', good: 'sd', moderate: 'sd',
    poor: 'low', very_poor: 'audio', offline: 'audio', unknown: 'sd',
  };

  const AlNetwork = {
    connectionState: navigator.onLine ? 'online' : 'offline',
    effectiveType: null, downlink: null, rtt: null,
    quality: 'unknown',
    recommendedTier: 'sd',
    manualOverride: readPref(PREF_KEY, 'auto'),
    dataSaver: readPref(SAVER_KEY, 'false') === 'true',
    _probeTimer: null,
    _rttSamples: [],
    _initialized: false,

    init() {
      if (this._initialized) return;
      this._initialized = true;
      const conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
      if (conn) {
        this._readConnection(conn);
        conn.addEventListener('change', () => this._readConnection(conn));
      } else {
        this._startProbe();
      }
      window.addEventListener('online', () => { this.connectionState = 'online'; this._recompute(); });
      window.addEventListener('offline', () => { this.connectionState = 'offline'; this._recompute(); });
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) this._stopProbe();
        else if (!conn) this._startProbe();
      });
      this._recompute();
    },

    _readConnection(conn) {
      this.effectiveType = conn.effectiveType || null;
      this.downlink = typeof conn.downlink === 'number' ? conn.downlink : null;
      this.rtt = typeof conn.rtt === 'number' ? conn.rtt : null;
      if (conn.saveData) this.setDataSaver(true);
      this._recompute();
    },

    async _probeOnce() {
      if (document.hidden || !navigator.onLine) return;
      const start = performance.now();
      try {
        await fetch(PROBE_URL, { method: 'GET', cache: 'no-store' });
        // Median of the last 3 probes: one slow server response must not
        // downgrade a lesson that's playing fine.
        this._rttSamples = this._rttSamples.concat(Math.round(performance.now() - start)).slice(-3);
        this.rtt = this._rttSamples.slice().sort((a, b) => a - b)[Math.floor((this._rttSamples.length - 1) / 2)];
        this._recompute();
      } catch { /* offline or blocked — leave last known state */ }
    },

    _startProbe() {
      if (this._probeTimer) return;
      this._probeOnce();
      this._probeTimer = setInterval(() => this._probeOnce(), PROBE_INTERVAL_MS);
    },
    _stopProbe() {
      clearInterval(this._probeTimer);
      this._probeTimer = null;
    },

    _recompute() {
      this.quality = this.connectionState === 'offline'
        ? 'offline' : classify(this.effectiveType, this.downlink, this.rtt);
      const next = QUALITY_TO_TIER[this.quality] || 'sd';
      if (next !== this.recommendedTier) {
        this.recommendedTier = next;
        document.dispatchEvent(new CustomEvent('tier:changed', { detail: { tier: next, quality: this.quality } }));
      }
    },

    setManualOverride(tier) {
      this.manualOverride = tier;
      writePref(PREF_KEY, tier);
      document.dispatchEvent(new CustomEvent('tier:changed', { detail: { tier: this.effectiveTier(), manual: true } }));
    },
    setDataSaver(on) {
      this.dataSaver = !!on;
      writePref(SAVER_KEY, String(!!on));
      document.dispatchEvent(new CustomEvent('tier:changed', { detail: { tier: this.effectiveTier(), manual: true } }));
    },

    /* The tier a consumer should actually request right now, folding in
       manual override + Data Saver ahead of the raw network recommendation. */
    effectiveTier() {
      if (this.dataSaver && this.manualOverride === 'auto') return 'audio';
      if (this.manualOverride !== 'auto') return this.manualOverride;
      return this.recommendedTier;
    },
  };

  AlNetwork.classify = classify;
  window.AlNetwork = AlNetwork;
  document.addEventListener('DOMContentLoaded', () => AlNetwork.init());
  document.addEventListener('alpine:init', () => {
    if (!window.Alpine) return;
    window.Alpine.store('network', AlNetwork);
    // Alpine.store() wraps AlNetwork in its own reactive proxy internally
    // but doesn't mutate this module's AlNetwork reference in place — the
    // registered store and window.AlNetwork would otherwise be two
    // different object identities. Repoint window.AlNetwork at the
    // registered (reactive) handle so every existing window.AlNetwork.*
    // consumer — including Alpine x-text bindings elsewhere that need to
    // reactively re-render when manualOverride/dataSaver changes —
    // observes the same object Alpine's effect system actually tracks.
    window.AlNetwork = window.Alpine.store('network');
  });
})();
