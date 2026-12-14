/* ════════════════════════════════════════════════════════════════
   window.AlAi — the shared AI Tutor engine
   (single source of truth for every AI chat surface on the platform)

   Every surface — the global pop-out window (ai_tutor.js), the
   /ai-tutor/ page (chat.html), and the context-panel Assistant tab
   (context_panel.html) — is a *thin view* over this module. They all
   read from AlAi.state and re-render on the `al:ai-change` event, so a
   message typed in one appears in all, and switching sessions in one
   switches them everywhere.

   Mirrors the AlTTS / AlPdf convention: one window.* singleton plus a
   same-document CustomEvent for live sync (the `storage` event does NOT
   fire in the same document, so we dispatch our own).

   State is server-backed via the existing /api/ai-tutor/chat-sessions/
   endpoints — no API or migration changes. The active session id and the
   unsent draft are mirrored to localStorage so they survive navigation.
════════════════════════════════════════════════════════════════ */
(function () {
  'use strict';

  const SESSION_KEY = 'al_ai_session';
  const DRAFT_KEY = 'al_ai_draft';
  const MODEL_KEY = 'al_ai_model';
  // The unsent draft is private: keep it per user (Auth.userKey) so a shared
  // device doesn't show it to the next person. null when signed out.
  function draftKey() { try { return Auth.userKey(DRAFT_KEY); } catch { return null; } }

  /* ── helpers ─────────────────────────────────────────────────── */

  function renderMd(text) {
    try {
      var raw = window.marked ? marked.parse(text || '') : escapeHtml(text || '');
      return (window.DOMPurify && typeof DOMPurify.sanitize === 'function')
        ? DOMPurify.sanitize(raw)
        : raw;
    } catch {
      return escapeHtml(text || '');
    }
  }
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
  }
  function stripInternalContext(s) {
    if (!s) return '';
    return String(s).replace(/^\[Context:[^\]]*\](?:\r?\n\r?\n|\r?\n)?/, '');
  }
  function decorate(m) {
    var displayContent = m.role === 'user' ? stripInternalContext(m.content) : m.content;
    return {
      ...m,
      displayContent: displayContent,
      html: m.role === 'assistant' ? renderMd(m.content) : ''
    };
  }
  function api(path, opts) {
    // `Auth` is a base.html top-level const, reachable as a bareword from
    // classic scripts (same pattern as ai_tutor.js). Guard just in case.
    try { return Auth.apiFetch(path, opts); }
    catch { return Promise.resolve(null); }
  }

  /* ── canonical state ─────────────────────────────────────────── */

  const S = {
    sessionId: null,
    messages: [],          // [{id, role, content, html, created_at}]
    sessions: [],          // [{id, title, updated_at}]
    models: [],            // [{name, label}]
    model: localStorage.getItem(MODEL_KEY) || '',
    thinking: false,
    booted: false,
    draft: (draftKey() && localStorage.getItem(draftKey())) || '',
    _lessonCtxSent: false, // inject lesson context once per session view
  };

  function emit() { window.dispatchEvent(new CustomEvent('al:ai-change')); }

  function persistSession() {
    try {
      if (S.sessionId) localStorage.setItem(SESSION_KEY, S.sessionId);
      else localStorage.removeItem(SESSION_KEY);
    } catch {}
  }

  /* ── loading ─────────────────────────────────────────────────── */

  async function loadModels() {
    try {
      const res = await api('/api/ai-tutor/models/');
      if (res && res.ok) {
        const d = await res.json();
        S.models = (d.models || [])
          .filter(m => m.name && !m.name.includes('embed'))
          .map(m => ({
            name: m.name,
            label: m.name + (m.size ? ' · ' + (m.size / 1e9).toFixed(1) + ' GB' : ''),
          }));
        const serverDefault = (d.default_model && S.models.some(m => m.name === d.default_model))
          ? d.default_model
          : ((S.models[0] && S.models[0].name) || '');
        const saved = S.model;
        S.model = (saved && S.models.some(m => m.name === saved))
          ? saved
          : serverDefault;
        try { if (S.model) localStorage.setItem(MODEL_KEY, S.model); } catch {}
        emit();
      }
    } catch {}
  }

  async function loadSessions() {
    try {
      const res = await api('/api/ai-tutor/chat-sessions/?page_size=30');
      if (res && res.ok) {
        const d = await res.json();
        S.sessions = (d.results || d).map(s => ({
          id: s.id, title: s.title || 'Untitled chat', updated_at: s.updated_at || s.created_at,
        }));
        emit();
      }
    } catch {}
  }

  async function loadMessages(id) {
    let ok = false;
    try {
      const res = await api('/api/ai-tutor/chat-sessions/' + id + '/messages/');
      if (res && res.ok) {
        const d = await res.json();
        const list = Array.isArray(d) ? d : (d.results || []);
        S.messages = list
          .sort((a, b) => new Date(a.created_at) - new Date(b.created_at))
          .map(decorate);
        ok = true;
      } else if (res && (res.status === 404 || res.status === 403)) {
        if (S.sessionId === id) {
          S.sessionId = null;
          S.messages = [];
          persistSession();
        }
        ok = false;
      }
    } catch {}
    emit();
    return ok;
  }

  // Restore the conversation the user was last in (persisted across
  // navigation), else fall back to their most recent server session.
  async function loadLatest() {
    let id = null;
    try { id = localStorage.getItem(SESSION_KEY) || null; } catch {}
    // If cached id is not in S.sessions (when sessions exist), ignore it
    if (id && S.sessions.length && !S.sessions.some(s => s.id === id)) {
      id = null;
      try { localStorage.removeItem(SESSION_KEY); } catch {}
    }
    if (!id) {
      if (S.sessions.length) {
        id = S.sessions[0].id;
      } else {
        try {
          const res = await api('/api/ai-tutor/chat-sessions/?page_size=1');
          if (res && res.ok) {
            const d = await res.json();
            const ss = d.results || d;
            if (ss.length) id = ss[0].id;
          }
        } catch {}
      }
    }
    if (id) {
      S.sessionId = id;
      persistSession();
      const loaded = await loadMessages(id);
      if (!loaded && S.sessions.length) {
        const fallback = S.sessions.find(s => s.id !== id);
        if (fallback) {
          S.sessionId = fallback.id;
          persistSession();
          await loadMessages(fallback.id);
        } else {
          S.sessionId = null;
          persistSession();
          emit();
        }
      }
    } else {
      S.sessionId = null;
      persistSession();
      emit();
    }
  }

  async function boot() {
    if (S.booted) return;
    S.booted = true;
    await loadModels();
    await loadSessions();
    await loadLatest();
  }

  /* ── conversation management ─────────────────────────────────── */

  function newChat() {
    S.sessionId = null; S.messages = []; S._lessonCtxSent = false;
    persistSession(); emit();
  }

  async function switchSession(id) {
    if (id === S.sessionId) return;
    S.sessionId = id; S.messages = []; S._lessonCtxSent = false;
    persistSession(); emit();
    await loadMessages(id);
  }

  async function rename(s, title) {
    title = (title || '').trim();
    if (!title || title === s.title) return;
    const entry = S.sessions.find(x => x.id === s.id);
    if (entry) entry.title = title;
    s.title = title;
    emit();
    try {
      await api('/api/ai-tutor/chat-sessions/' + s.id + '/', {
        method: 'PATCH', body: JSON.stringify({ title }),
      });
    } catch {}
  }

  async function deleteSession(s) {
    try { await api('/api/ai-tutor/chat-sessions/' + s.id + '/', { method: 'DELETE' }); } catch {}
    S.sessions = S.sessions.filter(x => x.id !== s.id);
    if (s.id === S.sessionId) newChat();
    else emit();
  }

  async function ensureSession(firstText) {
    if (S.sessionId) return S.sessionId;
    const title = (firstText || '').trim().slice(0, 60) ||
      ('AI Tutor — ' + new Date().toLocaleDateString(document.documentElement.lang || undefined));
    const res = await api('/api/ai-tutor/chat-sessions/', {
      method: 'POST', body: JSON.stringify({ title }),
    });
    if (res && res.ok) {
      const d = await res.json();
      S.sessionId = d.id; persistSession();
      S.sessions.unshift({ id: d.id, title, updated_at: new Date().toISOString() });
    }
    return S.sessionId;
  }

  /* ── lesson context ──────────────────────────────────────────── */

  function lessonCtx() { return (typeof window !== 'undefined' && window.__lessonCtx) || null; }

  function ctxPrefix() {
    const c = lessonCtx();
    if (!c || !c.title) return '';
    let p = '[Context: course "' + (c.course || '') + '", module "' + (c.module || '') +
      '", lesson "' + c.title + '".';
    if (c.excerpt) p += ' Lesson excerpt: ' + c.excerpt;
    return p + ']\n\n';
  }

  /* ── sending ─────────────────────────────────────────────────── */

  function pushError(msg) {
    S.messages.push(decorate({
      id: Date.now() + 1, role: 'assistant', content: msg,
      created_at: new Date().toISOString(),
    }));
  }

  async function send(text, opts) {
    opts = opts || {};
    text = (text || '').trim();
    if (!text || S.thinking) return;
    if (window.AL_AI_ENABLED === false) { window.alAiOff(); return; }   // turned off by a super admin

    // The lesson FAB path asks us to prime the model with lesson context the
    // first time it is used in a given session (cleared on new/switch/lesson-change).
    let message = text;
    if (opts.withLesson && !S._lessonCtxSent) {
      const pre = ctxPrefix();
      if (pre) { message = pre + text; S._lessonCtxSent = true; }
    }

    S.messages.push(decorate({
      id: Date.now(), role: 'user', content: text,
      created_at: new Date().toISOString(),
    }));
    S.draft = ''; try { const k = draftKey(); if (k) localStorage.removeItem(k); } catch {}
    S.thinking = true; emit();

    try {
      let sid = await ensureSession(text);
      if (!sid) throw new Error('no session');
      let res = await api('/api/ai-tutor/chat-sessions/' + sid + '/send_message/', {
        method: 'POST', body: JSON.stringify({ message, model: S.model || '' }),
      });

      // Auto-recovery: If the session was deleted or invalid (404),
      // clear the stale session ID, create a fresh session, and retry sending!
      if (res && res.status === 404) {
        S.sessionId = null;
        persistSession();
        sid = await ensureSession(text);
        if (sid) {
          res = await api('/api/ai-tutor/chat-sessions/' + sid + '/send_message/', {
            method: 'POST', body: JSON.stringify({ message, model: S.model || '' }),
          });
        }
      }

      if (res && res.ok) {
        const d = await res.json();
        const content = (d.message && d.message.content) || d.response || 'No response.';
        S.messages.push(decorate({
          id: Date.now() + 1, role: 'assistant', content,
          created_at: new Date().toISOString(),
        }));
      } else {
        let errText = 'Sorry, I encountered an error. Please try again.';
        try {
          const errData = await res.json();
          if (errData && errData.error) errText = errData.error;
          else if (errData && errData.detail) errText = errData.detail;
        } catch {}
        pushError(errText);
      }
    } catch {
      pushError('Connection error — the AI runs locally on this server.');
    }

    S.thinking = false; emit();
  }

  /* ── study tools (crafted prompts → the chat stream) ─────────── */

  const TOOL_PROMPTS = {
    summarize: 'Summarise the key points of your last answer as concise bullet points.',
    simpler: 'Explain that again more simply, in plain language for a beginner.',
    example: 'Give a concrete, worked example to illustrate this.',
    quiz: 'Ask me 3 short quiz questions about what we have discussed, one at a time, and wait for my answer before revealing the solution.',
  };

  function applyTool(kind) {
    const p = TOOL_PROMPTS[kind];
    if (p) send(p);
  }

  function translateLast(lang) {
    lang = (lang || '').trim();
    if (!lang) return;
    const last = [...S.messages].reverse().find(m => m.role === 'assistant');
    send(last
      ? ('Translate the following into ' + lang + ':\n\n' + last.content)
      : ('Reply to me in ' + lang + ' from now on.'));
  }

  function explainText(text) {
    text = (text || '').trim();
    if (!text) return false;
    send('Explain this clearly and simply:\n\n' + text);
    return true;
  }

  function askAboutLesson() {
    const c = lessonCtx();
    if (!c) return false;
    const ctx = [
      c.title ? 'Lesson: ' + c.title : '',
      c.module ? 'Module: ' + c.module : '',
      c.course ? 'Course: ' + c.course : '',
      c.excerpt ? '\nLesson content:\n' + c.excerpt : '',
    ].filter(Boolean).join('\n');
    send('Using the lesson context below, give a clear overview of the key points, '
      + 'then offer to answer any questions about it.\n\n' + ctx);
    return true;
  }

  /* ── lab (notebook) context — published by /labs/ as window.__labCtx ── */

  function labCtx() { return (typeof window !== 'undefined' && window.__labCtx) || null; }

  function labHeader(c) {
    const bits = ['Notebook: "' + (c.title || 'Untitled') + '" (' + (c.language || 'python')
      + ', kernel ' + (c.kernelState || 'idle') + ', ' + (c.cellCount || 0) + ' cells)'];
    if (c.variables && c.variables.length) {
      bits.push('Live variables: ' + c.variables.slice(0, 20).join(', '));
    }
    return bits.join('\n');
  }

  function askAboutLab() {
    const c = labCtx();
    if (!c) return false;
    send('I am working in a Python notebook. Using the notebook context below, explain what '
      + 'this notebook does step by step, point out problems if any, then offer to help.\n\n'
      + labHeader(c) + (c.cellsText ? '\n\nNotebook cells:\n' + c.cellsText : ''));
    return true;
  }

  function explainActiveCell() {
    const c = labCtx();
    const a = c && c.activeCell;
    if (!a || !(a.source || '').trim()) return false;
    send('Explain this notebook cell (cell ' + (a.index + 1) + ') clearly and simply'
      + (a.output ? ', including why it produced this output' : '') + ':\n\n```python\n'
      + a.source + '\n```' + (a.output ? '\n\nOutput:\n```\n' + a.output + '\n```' : ''));
    return true;
  }

  /* ── misc ────────────────────────────────────────────────────── */

  function setModel(m) {
    S.model = m;
    try { localStorage.setItem(MODEL_KEY, m); } catch {}
    emit();
  }

  function setDraft(d) {
    S.draft = d || '';
    try {
      const k = draftKey();
      if (k) { if (d) localStorage.setItem(k, d); else localStorage.removeItem(k); }
    } catch {}
  }

  function exportChat() {
    if (!S.messages.length) return;
    const lines = ['# AI Tutor conversation', ''];
    for (const m of S.messages) {
      lines.push('**' + (m.role === 'user' ? 'You' : 'AI Tutor') + ':**', '', m.content, '');
    }
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = 'ai-tutor-chat-' + new Date().toISOString().slice(0, 10) + '.md';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function formatTime(iso) {
    if (!iso) return '';
    return new Date(iso).toLocaleTimeString(document.documentElement.lang || undefined, { hour: '2-digit', minute: '2-digit' });
  }

  /* ── cross-tab sync + lesson context reset ───────────────────── */

  window.addEventListener('storage', (e) => {
    if (e.key === MODEL_KEY && e.newValue && e.newValue !== S.model) {
      S.model = e.newValue; emit();
    }
    if (e.key === SESSION_KEY && e.newValue && e.newValue !== S.sessionId) {
      S.sessionId = e.newValue; S._lessonCtxSent = false; loadMessages(e.newValue);
    }
  });
  // A new lesson view re-arms the one-time lesson-context injection.
  ['lesson-changed', 'lesson-swap'].forEach(ev =>
    window.addEventListener(ev, () => { S._lessonCtxSent = false; }));

  /* ── public surface ──────────────────────────────────────────── */

  window.AlAi = {
    state: S,
    boot, loadModels, loadSessions, loadLatest,
    newChat, switchSession, rename, deleteSession,
    send, applyTool, translateLast, explainText, askAboutLesson,
    askAboutLab, explainActiveCell,
    setModel, setDraft, exportChat,
    renderMd, formatTime,
    get lessonCtx() { return lessonCtx(); },
    get labCtx() { return labCtx(); },
  };
})();
