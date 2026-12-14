/* Registration pages helper (docs/registration.md).
 *
 * Drafts: a form's plain fields are saved per user (Auth.userKey) in
 * localStorage so a dropped connection or closed tab loses nothing. Drafts
 * never hold passwords, files, codes or ID numbers -- callers pass only the
 * fields that are safe to keep (see SAFE_SKIP).
 *
 * Submission: `AlReg.submit()` sends through Auth.apiFetchQueued with a
 * stable client_id, so a request made offline waits in the outbox and an
 * outbox replay of the same submission is recognised by the server (one
 * application, never two). The result says which state the user is in:
 * 'submitted', 'queued' (saved on this device, waiting to sync) or 'error'.
 */
(function () {
  const SAFE_SKIP = /pass|code|token|national|secret|file|logo|evidence/i;

  function store() {
    try { return window.localStorage; } catch (e) { return null; }
  }

  function key(name) {
    return (typeof Auth !== 'undefined' && Auth.userKey) ? Auth.userKey('al-reg-draft-' + name) : null;
  }

  function clean(fields) {
    const out = {};
    Object.keys(fields || {}).forEach((k) => {
      const v = fields[k];
      if (SAFE_SKIP.test(k)) return;
      if (v === null || ['string', 'number', 'boolean'].includes(typeof v)) out[k] = v;
    });
    return out;
  }

  function newClientId() {
    return (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
      : 'c' + Date.now().toString(16) + Math.random().toString(16).slice(2);
  }

  function firstError(data, fallback) {
    if (!data || typeof data !== 'object') return fallback;
    if (data.detail) return String(data.detail);
    const fe = data.field_errors || data;
    for (const k of Object.keys(fe)) {
      const v = fe[k];
      if (Array.isArray(v) && v.length) return String(v[0]);
      if (typeof v === 'string') return v;
    }
    return fallback;
  }

  window.AlReg = {
    loadDraft(name) {
      const k = key(name), s = store();
      if (!k || !s) return null;
      try { return JSON.parse(s.getItem(k) || 'null'); } catch (e) { return null; }
    },
    saveDraft(name, fields) {
      const k = key(name), s = store();
      if (!k || !s) return false;
      try { s.setItem(k, JSON.stringify({ fields: clean(fields), saved_at: new Date().toISOString() })); return true; }
      catch (e) { return false; }
    },
    clearDraft(name) {
      const k = key(name), s = store();
      if (!k || !s) return;
      try { s.removeItem(k); } catch (e) {}
    },
    newClientId,
    firstError,

    // Explain a failed submit()/upload()/post() result in an AlDialog: the
    // server's errors when it answered, otherwise the offline message.
    fail(res, opts) {
      const answered = res && res.status && res.state !== 'offline';
      return AlDialog.apiError(answered ? (res.data || {}) : null, opts);
    },

    // POST JSON with offline fallback. `clientId` must stay the same for the
    // same submission (keep it in the draft) so retries are deduplicated.
    async submit(url, body, clientId, kind) {
      const payload = Object.assign({}, body, { client_id: clientId });
      try {
        const res = await Auth.apiFetchQueued(url, { method: 'POST', body: JSON.stringify(payload) },
                                              { kind: kind || 'registration', client_id: clientId });
        if (!res) return { state: 'error', message: '' };
        if (res.queued) return { state: 'queued' };
        const data = await res.json().catch(() => ({}));
        if (res.ok) return { state: 'submitted', data };
        return { state: 'error', status: res.status, data, message: firstError(data, '') };
      } catch (e) {
        return { state: 'error', message: '' };
      }
    },

    // Multipart upload (online only: files are never queued on the device).
    async upload(url, fields) {
      if (!navigator.onLine) return { state: 'offline' };
      const fd = new FormData();
      Object.keys(fields).forEach((k) => { if (fields[k]) fd.append(k, fields[k]); });
      try {
        const res = await Auth.apiFetch(url, { method: 'POST', body: fd });
        const data = res ? await res.json().catch(() => ({})) : {};
        if (res && res.ok) return { state: 'submitted', data };
        return { state: 'error', status: res && res.status, data, message: firstError(data, '') };
      } catch (e) {
        return { state: 'error', message: '' };
      }
    },

    async post(url, body) {
      try {
        const res = await Auth.apiFetch(url, { method: 'POST', body: JSON.stringify(body || {}) });
        const data = res ? await res.json().catch(() => ({})) : {};
        return { ok: !!(res && res.ok), status: res && res.status, data, message: firstError(data, '') };
      } catch (e) {
        return { ok: false, status: 0, data: {}, message: '' };
      }
    },

    // Evidence and logos sit behind the API's auth (Bearer), so a plain
    // <a href> would 401. Fetch the bytes and hand the browser a blob URL;
    // nothing is written to an offline cache (the SW keeps /api/ network-only
    // for these paths and the response is Cache-Control: no-store).
    async openFile(url) {
      try {
        const res = await Auth.apiFetch(url);
        if (!res || !res.ok) return false;
        const blob = await res.blob();
        const href = URL.createObjectURL(blob);
        const w = window.open(href, '_blank', 'noopener');
        if (!w) { const a = document.createElement('a'); a.href = href; a.download = ''; a.click(); }
        setTimeout(() => URL.revokeObjectURL(href), 60000);
        return true;
      } catch (e) { return false; }
    },

    fmtDate(iso) {
      if (!iso) return '';
      try {
        return new Date(iso).toLocaleDateString(document.documentElement.lang || undefined,
          { year: 'numeric', month: 'short', day: 'numeric' });
      } catch (e) { return String(iso).slice(0, 10); }
    },

    // Debounced institution search (approved institutions only, public fields).
    async searchInstitutions(q) {
      q = (q || '').trim();
      if (q.length < 2) return [];
      try {
        const res = await Auth.apiFetch('/api/v1/registrations/institutions/search/?q=' + encodeURIComponent(q));
        if (!res || !res.ok) return [];
        return (await res.json()).results || [];
      } catch (e) { return []; }
    },
  };
})();
