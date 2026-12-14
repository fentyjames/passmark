/* PassMark Online — offline outbox replay driver (window.AlSync). */
(function () {
  let draining = false;

  async function replayEntry(entry) {
    // Inject client_id into JSON bodies so the server can dedupe.
    let body = entry.body;
    if (body && typeof body === 'string' && entry.client_id) {
      try { const o = JSON.parse(body); o.client_id = entry.client_id; body = JSON.stringify(o); }
      catch { /* non-JSON body: leave as-is */ }
    }
    if (entry.kind === 'quiz_attempt') return replayQuiz(entry);
    return Auth.apiFetch(entry.url, {
      method: entry.method,
      headers: { 'Content-Type': 'application/json' },
      body,
    });
  }

  async function replayQuiz(entry) {
    // Composite: start (idempotent via client_id) then submit (idempotent via client_id).
    const payload = (typeof entry.body === 'string') ? JSON.parse(entry.body) : (entry.body || {});
    const quizId = payload.quiz_id;
    const cid = entry.client_id;
    const s = await Auth.apiFetch('/api/v1/quizzes/' + quizId + '/start/', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_id: cid }),
    });
    if (!s || (!s.ok && s.status >= 500)) throw new Error('start failed');
    return Auth.apiFetch('/api/v1/quizzes/' + quizId + '/submit/', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers: payload.answers,
                             time_spent_seconds: payload.time_spent_seconds || 0,
                             client_id: cid }),
    });
  }

  const AlSync = {
    async drain() {
      if (draining || !window.AlOffline || !navigator.onLine) return;
      // Only replay the signed-in user's own actions: on a shared device,
      // another learner's queued quiz answers must wait for *them* to sign
      // back in, never be submitted under this session. Entries queued
      // before user tagging existed (no user_id) replay as before.
      const me = window.AlOffline.currentUserId();
      if (!me) return;
      draining = true;
      let had4xx = false, sent = 0;
      try {
        const entries = (await window.AlOffline.peekAll())   // FIFO (seq asc)
          .filter((e) => !e.user_id || e.user_id === me);
        for (const entry of entries) {
          let res;
          try { res = await replayEntry(entry); }
          catch (e) { break; }                              // network error → stop, retry later
          if (res && res.queued) break;                     // still offline mid-drain
          const code = res ? res.status : 0;
          if (code === 401) break;                          // session expired → keep it, retry after sign-in
          if (res && (res.ok || (code >= 400 && code < 500))) {
            if (code >= 400) had4xx = true;
            await window.AlOffline.dequeue(entry.seq);
            sent++;
          } else {
            break;                                          // 5xx/0 → stop, retry later
          }
        }
      } finally {
        draining = false;
      }
      if (had4xx)
        document.dispatchEvent(new CustomEvent('al:toast',
          { detail: { message: 'Some offline changes could not sync.', type: 'error' } }));
      // Only when something was actually sent: listeners (notes, flashcards,
      // quiz, sync pill) refetch on this, and it used to fire on every page
      // load with an empty outbox — a second copy of their first fetch.
      if (sent) document.dispatchEvent(new CustomEvent('al:synced'));
    },
  };

  window.AlSync = AlSync;
  window.addEventListener('online', () => AlSync.drain());
  document.addEventListener('DOMContentLoaded', () => { if (navigator.onLine) AlSync.drain(); });
})();
