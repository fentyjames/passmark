/* labs-app.js — Alpine view for Code Labs; delegates all execution to KernelClient. */

const ENV_PACKAGES = {
  plain: [],
  datascience: ['numpy', 'pandas', 'matplotlib'],
  ml: ['numpy', 'pandas', 'matplotlib', 'scikit-learn'],
  nlp: ['numpy', 'regex', 'nltk'],
};

// Quote-aware single-line CSV parser (handles "a,b", "" escapes).
function parseCsvLine(line) {
  const out = [];
  let cur = '', q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) {
      if (ch === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else q = false; }
      else cur += ch;
    } else {
      if (ch === '"') q = true;
      else if (ch === ',') { out.push(cur); cur = ''; }
      else cur += ch;
    }
  }
  out.push(cur);
  return out;
}

function labsApp() {
  return {
    tab: 'notebooks',
    railOpen: localStorage.getItem('labs_rail') !== '0',
    railW: Math.min(560, Math.max(200, parseInt(localStorage.getItem('labs_rail_w'), 10) || 280)),
    fileGroupsOpen: { Images: true, Data: true, Documents: true, Media: true, Archives: true, Other: true },
    notebooks: [], templates: [], datasets: [],
    loading: true,
    nb: null, cells: [], env: (typeof localStorage !== 'undefined' && localStorage.getItem('labs_last_env')) || 'plain',
    dirty: false, saving: false,
    canUpload: false, uploading: false,

    kernel: null,
    busy: false,
    banner: '',
    _activeCell: null,
    _grading: false,         // true during a silent checkpoint-grading run
    _editors: Object.create(null),   // cellId -> CodeJar instance (NON-reactive: never inside Alpine cell objects)
    activeCellId: null,
    execCounter: 0,
    density: (typeof localStorage !== 'undefined' && localStorage.getItem('labs_density')) || 'compact',
    hideCode: false,         // toolbar toggle — hide all code cells
    hideMd: false,           // toolbar toggle — hide all markdown cells

    renderKey: 0,            // bumped on every notebook open to force a clean cell remount
    kernelState: 'idle',     // idle | loading | ready | error
    hubOnline: false,
    hubUrls: { lab_url: '#', vscode_url: '#' },
    loadedPackages: [],
    variables: [],
    authorMode: false,       // toolbar toggle — reveal checkpoint editors
    installNote: '',
    sessionStart: Date.now(),
    sessionTime: '0:00',
    offlineState: '',
    offlineBusy: false,       // true while a precache round-trip is in flight (drives the spinner/disabled state; offlineState is display-only)
    offlineReady: false,

    _dsMounted: false,       // datasets fetched + mounted into the kernel this session

    runMenuOpen: false,      // toolbar "Run ▼" dropdown (Run all / Restart)
    addMenuOpen: false,      // toolbar "Add Cell ▼" dropdown
    _cellClip: null,         // in-app cell clipboard payload {type, source, checkpoint?}
    renameKind: null,        // 'nb' | 'ds' while inline-renaming a list row
    renameId: null,          // id of the row being renamed
    renameVal: '',           // working rename text

    // Find & Replace (left rail "Search" tab) — operates over all cell sources.
    find: { q: '', repl: '', caseSensitive: false, matches: [], idx: -1 },

    // Toolbar menu button: fully hide/show the app's left sidebar (sets the
    // sidebar grid column to 0 via an <html> class) to maximise workspace.
    navHidden: false,
    toggleNav() {
      this.navHidden = !this.navHidden;
      document.documentElement.classList.toggle('labs-nav-hidden', this.navHidden);
    },

    // Theme picker (lab top toolbar) — bridges to the app shell's setTheme.
    themeMenuOpen: false,
    labTheme: 'light',
    get labThemes() {
      return [
        { id: 'system', label: gettext('System') }, { id: 'light', label: gettext('Light') }, { id: 'dark', label: gettext('Dark') }, { id: 'contrast', label: gettext('High Contrast') },
        { id: 'children', label: gettext('Children') }, { id: 'elderly', label: gettext('Elderly') },
      ];
    },
    setLabTheme(id) {
      this.labTheme = id;
      window.dispatchEvent(new CustomEvent('al:set-theme', { detail: id }));
      this.themeMenuOpen = false;
    },

    previewOpen: false,
    previewMeta: null,
    previewKind: '',         // table | image | video | audio | pdf | text | none
    previewUrl: '',          // served file URL for media previews
    previewText: '',         // text/json preview body
    previewCols: [],
    previewRows: [],
    previewNote: '',
    previewMax: false,       // preview window maximized
    previewX: null,          // null = centered; number = dragged position (fixed)
    previewY: null,

    get kernelLabel() {
      return { idle: gettext('Python kernel: on standby'), loading: gettext('Starting Python…'),
               ready: gettext('Python ready'), busy: gettext('Running…'), error: gettext('Kernel unavailable') }[this.busy ? 'busy' : this.kernelState];
    },
    get anyRunning() { return this.cells.some(c => c.running); },
    get busyState() { return this.busy; },

    async init() {
      // Alpine auto-invokes an init() method AND the template's x-init calls it —
      // without this guard every window listener below registers twice.
      if (this._inited) return;
      this._inited = true;
      this.kernel = new KernelClient({
        onStatus: (s) => { this.kernelState = (s === 'busy' ? 'ready' : s); this.busy = (s === 'busy'); this.publishLabCtx(); },
        onStream: ({ text }) => { if (this._activeCell && !this._grading) this._activeCell.out.text += text; },
        onInstall: (pkg) => { this.installNote = interpolate(gettext('Installing %(pkg)s…'), { pkg }, true); if (!this.loadedPackages.includes(pkg)) this.loadedPackages.push(pkg); },
      });

      // The stored preference (may be 'system'), not the resolved data-theme.
      try { this.labTheme = localStorage.getItem('al-theme') || 'system'; } catch (e) { this.labTheme = 'system'; }

      const u = Auth.getUser();
      this.canUpload = !!u;   // every signed-in user manages their own files
      setInterval(() => {
        const s = Math.floor((Date.now() - this.sessionStart) / 1000);
        this.sessionTime = Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
      }, 1000);
      this.$watch('env', (v) => {
        try { localStorage.setItem('labs_last_env', v); } catch {}
        // Offline-cache state is per-env: changing env invalidates the old badge.
        this.offlineState = ''; this.offlineReady = false; this.offlineBusy = false;
      });
      // Ctrl/Cmd+F opens in-notebook Find & Replace (like JupyterLab), overriding
      // the browser's page find while a notebook is open.
      window.addEventListener('keydown', (e) => {
        if ((e.ctrlKey || e.metaKey) && (e.key === 'f' || e.key === 'F') && this.nb) {
          e.preventDefault();
          this.openFind();
        }
      });

      // Context-panel bridge, panel → notebook: the AI Assistant dispatches
      // al:lab-insert with code extracted from a reply; drop it in as a new
      // code cell right after the active one (or at the end).
      window.addEventListener('al:lab-insert', (e) => {
        const code = String((e && e.detail && e.detail.code) || '');
        if (!code.trim() || !this.nb) return;
        const ai = this._activeIndex();
        const at = ai >= 0 ? ai + 1 : this.cells.length;
        this.addCell('code', at);
        this.cells[at].source = code;
        this.setActive(this.cells[at].id);
        this.dirty = true;
        this.showToast(gettext('Code inserted into the notebook'));
        this.$nextTick(() => {
          const el = this.$el.querySelector('.labs-cell-active');
          if (el && el.scrollIntoView) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
        });
      });

      await Promise.all([this.loadNotebooks(), this.loadTemplates(), this.loadDatasets()]);
      // C2: deep links — ?assignment=<lab-assignment-id> opens/starts an attempt;
      // ?submission=<submission-id> opens a read-only submitted snapshot (teacher review).
      const q = new URLSearchParams(location.search);
      try {
        if (q.get('submission')) await this.openSubmissionSnapshot(q.get('submission'));
        else if (q.get('assignment')) await this.openAssignment(q.get('assignment'), q.get('nb'));
      } catch {}
      this.loadLabAssignments();
      this.loading = false;
      this.checkHub();
    },

    async checkHub() {
      try {
        const res = await Auth.apiFetch('/api/v1/labs/hub/status/');
        if (res && res.ok) this.hubOnline = !!(await res.json()).online;
        if (this.hubOnline) {
          const lr = await Auth.apiFetch('/api/v1/labs/hub/launch/');
          if (lr && lr.ok) this.hubUrls = await lr.json();
        }
      } catch {}
    },

    /* ── left rail collapse ───────────────────────── */
    toggleRail() {
      this.railOpen = !this.railOpen;
      try { localStorage.setItem('labs_rail', this.railOpen ? '1' : '0'); } catch {}
    },
    openRailTab(t) {
      this.tab = t;
      if (!this.railOpen) this.toggleRail();
    },
    // Activity-bar click (JupyterLab behaviour): clicking the already-active
    // icon collapses the panel on desktop; anything else opens that panel.
    activityClick(t) {
      const lg = window.matchMedia('(min-width: 1024px)').matches;
      if (lg && this.railOpen && this.tab === t) { this.toggleRail(); return; }
      if (t === 'search') this.openFind();
      else this.openRailTab(t);
      if (t === 'history') this.loadVersions();
      if (t === 'shared') this.loadShared();
    },

    /* ── version history (Slice D) ─────────────────── */
    versions: [],
    versionsError: false,
    verLabelEditId: null,
    verLabelDraft: '',
    verPrevOpen: false,
    verPrev: null,           // full version incl. content
    verPrevChanged: {},      // cell id -> true when it differs from the editor now

    /* ── sharing (Slice D2) ────────────────────────── */
    sandbox: false,          // true when the open notebook is someone else's share
    shareOpen: false,
    shareScope: 'private',
    shareCourse: '',
    shareTargets: [],
    sharedNbs: [],
    sharedError: false,

    /* ── lab assignments (Slice C2) ─────────────────── */
    assignment: null,        // LabAssignment payload when opened via ?assignment=
    assignBusy: false,       // a grading round-trip is in flight
    assignOpen: false,       // teacher publish modal
    assignForm: { course: '', due_date: '', max_score: 100, late: false, penalty: 10 },
    teachCourses: [],
    myLabAssignments: [],    // rail list (student + teacher)
    submittedView: null,     // read-only submitted snapshot (?submission=)

    /* ── cell comments (Slice D2) ──────────────────── */
    comments: [],
    cmOpen: false,
    cmCellId: null,          // null in "all comments" mode
    cmDraft: '',
    cmReplyTo: null,
    cmReplyDraft: '',
    cmShowResolved: false,

    /* ── notebook list sorting (JupyterLab file-browser columns) ── */
    nbSortKey: 'updated',
    nbSortAsc: false,
    get sortedNotebooks() {
      const dir = this.nbSortAsc ? 1 : -1;
      return [...this.notebooks].sort((a, b) => this.nbSortKey === 'name'
        ? dir * String(a.title || '').localeCompare(String(b.title || ''), undefined, { sensitivity: 'base' })
        : dir * (new Date(a.updated_at || 0) - new Date(b.updated_at || 0)));
    },
    nbSortBy(k) {
      if (this.nbSortKey === k) this.nbSortAsc = !this.nbSortAsc;
      else { this.nbSortKey = k; this.nbSortAsc = (k === 'name'); }
    },

    /* ── version history (Slice D) ─────────────────── */
    async loadVersions() {
      this.versionsError = false;
      if (!this.nb || !this.nb.id) { this.versions = []; return; }
      if (this.sandbox) { this.versions = []; return; }   // history is owner-only
      let res = null;
      try { res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/versions/`); } catch {}
      if (res && res.ok) this.versions = await res.json();
      else { this.versions = []; this.versionsError = true; }
    },
    relTime(iso) {
      const s = Math.max(0, (Date.now() - new Date(iso)) / 1000);
      if (s < 60) return gettext('just now');
      if (s < 3600) { const n = Math.floor(s / 60); return interpolate(ngettext('%(n)s min ago', '%(n)s min ago', n), { n }, true); }
      if (s < 86400) { const n = Math.floor(s / 3600); return interpolate(ngettext('%(n)s h ago', '%(n)s h ago', n), { n }, true); }
      return new Date(iso).toLocaleDateString(document.documentElement.lang || undefined);
    },
    startVerLabel(v) { this.verLabelEditId = v.id; this.verLabelDraft = v.label || ''; },
    async saveVerLabel(v) {
      const label = (this.verLabelDraft || '').trim().slice(0, 120);
      this.verLabelEditId = null;
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/versions/${v.id}/label/`, {
          method: 'POST', body: JSON.stringify({ label }),
        });
      } catch {}
      if (res && res.ok) { v.label = label; this.showToast(label ? gettext('Version labeled') : gettext('Label removed')); }
      else this.showToast(gettext('Could not save label'), 'error');
    },

    /* ── sharing (Slice D2) ────────────────────────── */
    scopeChip() {
      if (!this.nb) return '';
      if (this.nb.visibility === 'public') return '🌍 ' + gettext('Public');
      if (this.nb.visibility === 'course')
        return '👥 ' + (this.nb.shared_course_title || gettext('Course'));
      return '🔒 ' + gettext('Private');
    },
    async openShare() {
      this.shareScope = this.nb.visibility || 'private';
      this.shareCourse = this.nb.shared_course || '';
      this.shareOpen = true;
      if (!this.shareTargets.length) {
        let res = null;
        try { res = await Auth.apiFetch('/api/v1/labs/notebooks/share_targets/'); } catch {}
        if (res && res.ok) this.shareTargets = await res.json();
      }
    },
    async applyShare() {
      const body = { visibility: this.shareScope };
      if (this.shareScope === 'course') {
        if (!this.shareCourse) { this.showToast(gettext('Choose a course first'), 'info'); return; }
        body.shared_course = this.shareCourse;
      }
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/`, {
          method: 'PATCH', body: JSON.stringify(body),
        });
      } catch {}
      if (res && res.ok) {
        const d = await res.json();
        this.nb.visibility = d.visibility;
        this.nb.shared_course = d.shared_course;
        this.nb.shared_course_title = d.shared_course_title;
        this.shareOpen = false;
        this.showToast(gettext('Sharing updated'));
      } else this.showToast(gettext('Could not update sharing'), 'error');
    },
    async loadShared() {
      this.sharedError = false;
      let res = null;
      try { res = await Auth.apiFetch('/api/v1/labs/notebooks/?shared=1'); } catch {}
      if (res && res.ok) { const d = await res.json(); this.sharedNbs = d.results || d; }
      else { this.sharedNbs = []; this.sharedError = true; }
    },
    get sharedByCourse() {
      const groups = {};
      for (const n of this.sharedNbs.filter(n => n.visibility === 'course')) {
        (groups[n.shared_course_title || 'Course'] ||= []).push(n);
      }
      return groups;
    },
    get sharedPublic() { return this.sharedNbs.filter(n => n.visibility === 'public'); },
    async forkNotebook() {
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/fork/`, {
          method: 'POST', body: JSON.stringify({}),
        });
      } catch {}
      if (res && res.ok) {
        this.openLoaded(await res.json());
        await this.loadNotebooks();
        this.showToast(gettext('Forked — this copy is yours'));
      } else this.showToast(gettext('Could not fork notebook'), 'error');
    },

    /* ── lab assignments: teacher publish (Slice C2) ── */
    get canAssign() {
      const u = Auth.getUser();
      return !!(u && ['teacher', 'admin', 'superadmin'].includes(u.role)
                && this.nb && this.nb.id && !this.sandbox && this.hasCheckpoints);
    },
    async openAssignModal() {
      if (!this.nb || !this.nb.id) return;
      this.assignOpen = true;
      const res = await Auth.apiFetch('/api/v1/courses/mine/');
      if (res && res.ok) {
        const d = await res.json();
        this.teachCourses = d.results || d;
      }
    },
    async publishAssignment() {
      if (!this.assignForm.course || !this.assignForm.due_date) {
        this.showToast(gettext('Pick a course and a due date'), 'error'); return;
      }
      await this.save();   // seal what is on screen, not a stale save
      const res = await Auth.apiFetch('/api/v1/labs/lab-assignments/', {
        method: 'POST',
        body: JSON.stringify({
          notebook: this.nb.id,
          course: this.assignForm.course,
          due_date: new Date(this.assignForm.due_date).toISOString(),
          max_score: this.assignForm.max_score,
          late_submission_allowed: this.assignForm.late,
          late_penalty_percent: this.assignForm.penalty,
        }),
      });
      if (res && res.ok) {
        this.assignOpen = false;
        this.showToast(gettext('Assignment published'));
        this.loadLabAssignments();
      } else {
        let msg = gettext('Could not publish');
        try { msg = Object.values(await res.json())[0]; } catch {}
        this.showToast(String(msg), 'error');
      }
    },
    async loadLabAssignments() {
      let res = null;
      try { res = await Auth.apiFetch('/api/v1/labs/lab-assignments/'); } catch {}
      if (res && res.ok) {
        const d = await res.json();
        this.myLabAssignments = d.results || d;
      }
    },

    /* ── lab assignments: student attempt (Slice C2) ── */
    async openAssignment(id, nbId) {
      const res = await Auth.apiFetch(`/api/v1/labs/lab-assignments/${id}/`);
      if (!res || !res.ok) { this.showToast(gettext('Assignment not found'), 'error'); return; }
      this.assignment = await res.json();
      let notebookId = nbId
        || (this.assignment.my_attempt && this.assignment.my_attempt.notebook_id);
      if (!notebookId) {
        const st = await Auth.apiFetch(
          `/api/v1/labs/lab-assignments/${id}/start/`, { method: 'POST', body: '{}' });
        if (st && st.ok) notebookId = (await st.json()).notebook_id;
      }
      if (notebookId) await this.openNotebook({ id: notebookId });
      this._applyServerResults(
        (this.assignment.my_attempt || {}).latest_results || {});
    },

    // Server results → per-cell badges (reuses the Slice C badge rendering).
    _applyServerResults(results) {
      for (const c of this.cells) {
        const r = results[c.id];
        if (r) c.out.check = { status: r.status, points: r.points, max: r.max, message: '' };
      }
    },

    _contentPayload() {
      this._flushEditors();
      return {
        cells: this.cells.map(c => {
          const o = { id: c.id, type: c.type, source: c.source };
          if (c.checkpoint) o.checkpoint = c.checkpoint;
          if (c.out && c.out.check) o.check = c.out.check;
          return o;
        }),
      };
    },

    // Run every code cell in order (builds the namespace), grading the sealed
    // checkpoints from the session's tests. Mirrors Slice C's silent-run guard.
    async _runSealedChecks(tests) {
      this._flushEditors();
      const results = {};
      for (const cell of this.cells) {
        if (cell.type !== 'code') continue;
        await this.runCell(cell);
        const t = tests[cell.id];
        if (!t) continue;
        if (cell.out.err) { results[cell.id] = { status: 'fail' }; continue; }
        if (t.kind === 'output') {
          const r = AlGrader.gradeOutput(
            cell, { kind: 'output', expected: t.expected, match: t.match, points: 1 });
          results[cell.id] = { status: r.status };
          continue;
        }
        this._grading = true;
        const prevActive = this._activeCell;
        this._activeCell = null;
        let res;
        try { res = await this.kernel.run(t.test, { timeoutMs: 30000 }); }
        finally { this._grading = false; this._activeCell = prevActive; }
        results[cell.id] =
          { status: res.interrupted ? 'error' : (res.error ? 'fail' : 'pass') };
      }
      return results;
    },

    async checkWork(submitting) {
      if (!this.assignment || this.assignBusy) return null;
      this.assignBusy = true;
      try {
        const sess = await Auth.apiFetch(
          `/api/v1/labs/lab-assignments/${this.assignment.id}/grading_session/`,
          { method: 'POST', body: '{}' });
        if (!sess || !sess.ok) {
          let msg = gettext('Could not start grading — try again');
          try { msg = (await sess.json()).detail || msg; } catch {}
          this.showToast(String(msg), 'error');
          return null;
        }
        const { token, tests } = await sess.json();
        const results = await this._runSealedChecks(tests);
        const body = submitting
          ? { token, results, content: this._contentPayload() }
          : { token, results };
        const res = await Auth.apiFetch(
          `/api/v1/labs/lab-assignments/${this.assignment.id}/${submitting ? 'submit' : 'grade'}/`,
          { method: 'POST', body: JSON.stringify(body) });
        if (!res || !res.ok) {
          let msg = gettext('Grading failed — try again');
          try { msg = (await res.json()).detail || msg; } catch {}
          this.showToast(String(msg), 'error');
          return null;
        }
        const out = await res.json();
        this._applyServerResults(out.results || {});
        return out;
      } finally {
        this.assignBusy = false;
      }
    },

    // Banner summary from the latest server-applied badges (sealed checkpoints
    // are invisible to AlGrader.summarize, so count via cells' server badges).
    get assignSummary() {
      let passed = 0, total = 0, earned = 0, possible = 0;
      for (const c of this.cells) {
        const cp = c.checkpoint;
        if (!cp || !cp.sealed) continue;
        total += 1; possible += (cp.points || 1);
        const chk = c.out && c.out.check;
        if (chk && chk.status === 'pass') { passed += 1; earned += chk.points || 0; }
      }
      return { passed, total, earned, possible };
    },

    async submitAssignment() {
      const ok = await this.swalConfirm({
        title: gettext('Submit assignment?'),
        text: gettext('Your notebook and checkpoint results will be graded and recorded. You can resubmit while the assignment is open.'),
        confirmText: gettext('Submit'),
      });
      if (!ok) return;
      const out = await this.checkWork(true);
      if (out) {
        this.assignment.my_submission = {
          id: out.submission_id, status: out.status, score: out.score,
          percentage: out.percentage, is_passed: out.is_passed, is_late: out.is_late,
        };
        this.showToast(interpolate(
          gettext('Submitted — score %(score)s (%(earned)s/%(possible)s pts)'),
          { score: out.score, earned: out.earned, possible: out.possible }, true));
      }
    },

    /* ── read-only submitted snapshot (teacher review / own receipt) ── */
    async openSubmissionSnapshot(id) {
      const res = await Auth.apiFetch(`/api/v1/labs/lab-submissions/${id}/snapshot/`);
      if (!res || !res.ok) { this.showToast(gettext('Could not load submission'), 'error'); return; }
      const d = await res.json();
      this.openLoaded({ id: null,
                        title: interpolate(gettext('%(title)s (submission)'), { title: d.title }, true),
                        content: d.notebook_snapshot, environment: d.environment });
      this.sandbox = true;          // openLoaded derives sandbox from id+is_owner; force read-only
      this.submittedView = d;
      this._applyServerResults(d.check_results || {});
    },

    /* ── cell comments (Slice D2) ──────────────────── */
    async loadComments() {
      if (!this.nb || !this.nb.id) { this.comments = []; return; }
      let res = null;
      try { res = await Auth.apiFetch(`/api/v1/labs/comments/?notebook=${this.nb.id}`); } catch {}
      this.comments = (res && res.ok) ? await res.json() : [];
    },
    cmTops(cellId) {
      return this.comments.filter(c => !c.parent && (cellId === null || c.cell_id === cellId));
    },
    cmReplies(topId) { return this.comments.filter(c => c.parent === topId); },
    cmCount(cellId) { return this.cmTops(cellId).filter(c => !c.resolved).length; },
    get cmTotal() { return this.cmTops(null).filter(c => !c.resolved).length; },
    cmCellLabel(cellId) {
      const i = this.cells.findIndex(c => c.id === cellId);
      return i >= 0 ? interpolate(gettext('Cell %(n)s'), { n: i + 1 }, true) : gettext('removed cell');
    },
    openCellComments(cell) { this.cmCellId = cell.id; this.cmOpen = true; this.cmReplyTo = null; },
    openAllComments() { this.cmCellId = null; this.cmOpen = true; this.cmReplyTo = null; },
    closeComments() { this.cmOpen = false; this.cmDraft = ''; this.cmReplyDraft = ''; this.cmReplyTo = null; },
    async postComment() {
      const body = (this.cmDraft || '').trim();
      if (!body || this.cmCellId === null) return;
      let res = null;
      try {
        res = await Auth.apiFetch('/api/v1/labs/comments/', {
          method: 'POST',
          body: JSON.stringify({ notebook: this.nb.id, cell_id: this.cmCellId, body }),
        });
      } catch {}
      if (res && res.ok) { this.comments.push(await res.json()); this.cmDraft = ''; }
      else this.showToast(gettext('Could not post comment'), 'error');
    },
    async postReply(top) {
      const body = (this.cmReplyDraft || '').trim();
      if (!body) return;
      let res = null;
      try {
        res = await Auth.apiFetch('/api/v1/labs/comments/', {
          method: 'POST',
          body: JSON.stringify({ notebook: this.nb.id, parent: top.id, body }),
        });
      } catch {}
      if (res && res.ok) { this.comments.push(await res.json()); this.cmReplyDraft = ''; this.cmReplyTo = null; }
      else this.showToast(gettext('Could not post reply'), 'error');
    },
    async toggleResolve(c) {
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/comments/${c.id}/resolve/`, {
          method: 'POST', body: JSON.stringify({ resolved: !c.resolved }),
        });
      } catch {}
      if (res && res.ok) { const d = await res.json(); c.resolved = d.resolved; }
      else this.showToast(gettext('Could not update thread'), 'error');
    },
    async deleteComment(c) {
      const ok = await this.swalConfirm({
        title: gettext('Delete this comment?'), text: gettext('Replies are removed with it.'), confirmText: gettext('Delete'),
      });
      if (!ok) return;
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/comments/${c.id}/`, { method: 'DELETE' });
      } catch {}
      if (res && (res.ok || res.status === 204)) {
        this.comments = this.comments.filter(x => x.id !== c.id && x.parent !== c.id);
      } else this.showToast(gettext('Could not delete comment'), 'error');
    },
    async openVersionPreview(v) {
      let res = null;
      try { res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/versions/${v.id}/`); } catch {}
      if (!res || !res.ok) { this.showToast(gettext('Could not load version'), 'error'); return; }
      const full = await res.json();
      this._flushEditors();
      const cur = {};
      for (const c of this.cells) cur[c.id] = c;
      const changed = {};
      for (const c of ((full.content && full.content.cells) || [])) {
        const now = cur[c.id];
        if (!now || now.source !== (c.source || '') || now.type !== (c.type || 'code')) changed[c.id] = true;
      }
      this.verPrev = full;
      this.verPrevChanged = changed;
      this.verPrevOpen = true;
    },
    closeVersionPreview() { this.verPrevOpen = false; this.verPrev = null; },
    async restoreVersion() {
      if (!this.verPrev) return;
      const warn = this.dirty
        ? gettext('You have UNSAVED edits — they will be lost. Only the last saved state is kept in history.')
        : gettext('Your current saved state stays in history, so this can be undone.');
      const ok = await this.swalConfirm({
        title: gettext('Restore this version?'), text: warn, confirmText: gettext('Restore'), icon: 'question',
      });
      if (!ok) return;
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/restore/`, {
          method: 'POST', body: JSON.stringify({ version_id: this.verPrev.id }),
        });
      } catch {}
      if (res && res.ok) {
        this.closeVersionPreview();
        this.openLoaded(await res.json());
        this.showToast(gettext('Restored — previous state saved to history'));
        this.loadNotebooks();
        if (this.tab === 'history') this.loadVersions();
      } else this.showToast(gettext('Could not restore version'), 'error');
    },
    // Grid column track for the rail (desktop only; CSS handles mobile/collapsed).
    get railStyle() { return this.railOpen ? `--labs-rail-w:${this.railW}px;` : ''; },
    startRailResize(ev) {
      ev.preventDefault();
      const startX = ev.clientX, startW = this.railW;
      const move = (e) => {
        this.railW = Math.min(560, Math.max(200, startW + (e.clientX - startX)));
      };
      const up = () => {
        try { localStorage.setItem('labs_rail_w', String(this.railW)); } catch {}
        window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up);
        document.body.style.userSelect = '';
      };
      document.body.style.userSelect = 'none';
      window.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
    },

    /* ── data loading ─────────────────────────────── */
    async loadNotebooks() {
      const res = await Auth.apiFetch('/api/v1/labs/notebooks/?mine=1');
      if (res && res.ok) { const d = await res.json(); this.notebooks = d.results || d; }
    },
    async loadTemplates() {
      const res = await Auth.apiFetch('/api/v1/labs/templates/');
      if (res && res.ok) { const d = await res.json(); this.templates = d.results || d; }
    },
    async loadDatasets() {
      const res = await Auth.apiFetch('/api/v1/labs/datasets/');
      if (res && res.ok) { const d = await res.json(); this.datasets = d.results || d; }
    },

    /* ── notebook CRUD ────────────────────────────── */
    // Distinct default titles so the sidebar never fills with identical
    // "Untitled notebook" rows — identical names make reopening ambiguous
    // (you click one and a different notebook's cells load).
    _nextUntitled() {
      const base = gettext('Untitled notebook');
      const taken = new Set((this.notebooks || []).map(n => n.title));
      if (!taken.has(base)) return base;
      let i = 2;
      while (taken.has(base + ' ' + i)) i++;
      return base + ' ' + i;
    },

    async createNotebook() {
      const title = this._nextUntitled();
      let res = null;
      try {
        res = await Auth.apiFetch('/api/v1/labs/notebooks/', {
          method: 'POST',
          body: JSON.stringify({ title, content: { cells: [] }, environment: this.env }),
        });
      } catch {}
      if (res && res.ok) {
        const n = await res.json();
        await this.loadNotebooks();
        this.openLoaded(n);
        this.addCell('code');
      } else {
        // Offline fallback: open an in-memory notebook (not persisted to server).
        this.openLoaded({ id: null, title, content: { cells: [] }, environment: this.env });
        this.addCell('code');
        try { this.showToast(gettext('Working offline — notebook will not be saved to server'), 'info'); } catch {}
      }
    },

    async openNotebook(n) {
      const res = await Auth.apiFetch(`/api/v1/labs/notebooks/${n.id}/`);
      if (res && res.ok) this.openLoaded(await res.json());
    },

    openLoaded(n) {
      this._destroyEditors();
      // Bump the render key so the keyed remount wrapper tears down the ENTIRE
      // previous cell subtree and rebuilds it. Without this, Alpine's keyed
      // x-for reuses DOM nodes whenever the reloaded cells share ids with what's
      // on screen (always true when reopening the same notebook) — so x-init
      // never re-runs and cells keep their destroyed editor + stale text.
      this.renderKey++;
      this.execCounter = 0;
      this.activeCellId = null;
      this.nb = n;
      this.sandbox = !!(n.id && n.is_owner === false);
      this.env = n.environment || 'plain';
      const raw = (n.content && n.content.cells) || [];
      this.cells = raw.map(c => ({
        id: c.id || this.uid(), type: c.type || 'code', source: c.source || '',
        out: { text: '', err: '', result: '', html: '', imgs: [], check: c.check || null }, running: false,
        checkpoint: c.checkpoint || null,
        editing: false,
        collapsed: false, execCount: null,
      }));
      this.dirty = false;
      this.clearFind();
      this.publishLabCtx();
      this.versions = [];
      if (this.tab === 'history') this.loadVersions();
      this.comments = [];
      this.loadComments();
      if (this.env !== 'plain') this.loadEnv();
    },

    async useTemplate(t) {
      const res = await Auth.apiFetch(`/api/v1/labs/templates/${t.id}/use/`, { method: 'POST', body: JSON.stringify({}) });
      if (res && res.ok) {
        const n = await res.json();
        await this.loadNotebooks();
        this.tab = 'notebooks';
        this.openLoaded(n);
        this.showToast(gettext('Notebook created from template'));
      }
    },

    async deleteNotebook(n) {
      const ok = await this.swalConfirm({
        title: gettext('Delete this notebook?'),
        text: interpolate(gettext('“%(name)s” will be permanently removed. This cannot be undone.'), { name: n.title }, true),
        confirmText: gettext('Delete'),
      });
      if (!ok) return;
      const res = await Auth.apiFetch(`/api/v1/labs/notebooks/${n.id}/`, { method: 'DELETE' });
      if (res && (res.ok || res.status === 204)) {
        if (this.nb && this.nb.id === n.id) { this.nb = null; this.cells = []; this.publishLabCtx(); }
        await this.loadNotebooks();
        this.swalToast(gettext('Notebook deleted'));
      } else { this.swalToast(gettext('Could not delete notebook'), 'error'); }
    },

    // Pull the freshest text out of every live CodeJar editor into cell.source.
    // CodeJar's onUpdate is async, so a Save fired immediately after a keystroke
    // could otherwise serialize stale source. Read jar.toString() (newline-safe).
    _flushEditors() {
      for (const c of this.cells) {
        const jar = this._editors[c.id];
        if (jar) { try { c.source = jar.toString(); } catch {} }
      }
    },

    async save() {
      if (!this.nb || this.sandbox) return;
      this._flushEditors();
      this.saving = true;
      const content = {
        cells: this.cells.map(c => {
          const o = { id: c.id, type: c.type, source: c.source };
          if (c.checkpoint) o.checkpoint = c.checkpoint;
          if (c.out && c.out.check) o.check = c.out.check;
          return o;
        }),
      };
      const res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/`, {
        method: 'PATCH',
        body: JSON.stringify({ title: this.nb.title, content, environment: this.env }),
      });
      this.saving = false;
      if (res && res.ok) {
        this.dirty = false; this.loadNotebooks();
        if (this.tab === 'history') this.loadVersions();
      }
      else this.showToast(gettext('Could not save notebook'), 'error');
    },

    exportIpynb() {
      if (!this.nb) return;
      this._flushEditors();
      const title = ((this.nb.title || 'notebook').trim()) || 'notebook';
      const doc = AlIpynb.toIpynb(this.cells, this.env, title);
      const blob = new Blob([JSON.stringify(doc, null, 1)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = title.replace(/[^\w.-]+/g, '_').replace(/\.ipynb$/i, '') + '.ipynb';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },

    triggerImport() { if (this.$refs.ipynbfile) this.$refs.ipynbfile.click(); },

    async importIpynb(ev) {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      let parsed;
      try {
        parsed = AlIpynb.fromIpynb(JSON.parse(await file.text()));
      } catch {
        this.showToast(gettext('Not a valid .ipynb file'), 'error');
        ev.target.value = '';
        return;
      }
      ev.target.value = '';
      const title = (parsed.title || file.name.replace(/\.ipynb$/i, '')) || gettext('Imported notebook');
      // Persist source-only to the server; outputs are display-only (not stored).
      const content = { cells: parsed.cells.map(c => ({ id: c.id, type: c.type, source: c.source })) };
      let serverNb = null;
      try {
        const res = await Auth.apiFetch('/api/v1/labs/notebooks/', {
          method: 'POST',
          body: JSON.stringify({ title, content, environment: parsed.environment }),
        });
        if (res && res.ok) serverNb = await res.json();
      } catch {}
      this.openImported({
        id: serverNb ? serverNb.id : null,
        title: serverNb ? serverNb.title : title,
        environment: parsed.environment,
        cells: parsed.cells,
      });
      if (serverNb) { await this.loadNotebooks(); this.showToast(gettext('Notebook imported')); }
      else { this.dirty = true; this.showToast(gettext('Imported (offline) — not saved to server'), 'info'); }
    },

    // Like openLoaded(), but the cells already carry full shape (incl. restored out/execCount),
    // so assign them directly rather than re-mapping source-only rows.
    openImported(nbObj) {
      this._destroyEditors();
      this.renderKey++;
      this.activeCellId = null;
      this.nb = { id: nbObj.id, title: nbObj.title, environment: nbObj.environment, content: { cells: [] }, execution_count: 0 };
      this.sandbox = false;
      this.env = nbObj.environment || 'plain';
      this.cells = nbObj.cells;
      this.execCounter = this.cells.reduce((m, c) => Math.max(m, c.execCount || 0), 0);
      this.dirty = false;
      this.clearFind();
      this.publishLabCtx();
      this.versions = [];
      if (this.tab === 'history') this.loadVersions();
      this.comments = [];
      this.loadComments();
      if (this.env !== 'plain') this.loadEnv();
    },

    /* ── cells ────────────────────────────────────── */
    uid() { return 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7); },
    addCell(type, at) {
      const cell = { id: this.uid(), type, source: '',
                     out: { text: '', err: '', result: '', html: '', imgs: [], check: null },
                     running: false, editing: type === 'markdown',
                     collapsed: false, execCount: null };
      if (at == null) this.cells.push(cell); else this.cells.splice(at, 0, cell);
      this.dirty = true;
      this.publishLabCtx();
    },
    removeCell(i) {
      const c = this.cells[i];
      if (c && this._editors[c.id]) { try { this._editors[c.id].destroy(); } catch {} delete this._editors[c.id]; }
      this.cells.splice(i, 1);
      this.dirty = true;
      this.publishLabCtx();
    },
    moveCell(i, dir) {
      const j = i + dir;
      if (j < 0 || j >= this.cells.length) return;
      const [c] = this.cells.splice(i, 1);
      this.cells.splice(j, 0, c);
      this.dirty = true;
    },

    /* ── in-cell toolbar actions (Task 4) ─────────── */
    duplicateCell(i) {
      const src = this.cells[i];
      if (!src) return;
      const copy = {
        id: this.uid(), type: src.type, source: src.source,
        out: { text: '', err: '', result: '', html: '', imgs: [], check: null }, running: false,
        editing: false, collapsed: false, execCount: null,
      };
      this.cells.splice(i + 1, 0, copy);
      this.dirty = true;
      this.setActive(copy.id);
    },

    toggleCollapse(cell) { cell.collapsed = !cell.collapsed; },

    /* ── markdown view state (Task 5) ─────────────── */
    renderMdCell(cell) { cell.editing = false; },

    enterMdEdit(cell) {
      cell.editing = true;
      this.setActive(cell.id);
      this.$nextTick(() => {
        const ta = this.$el.querySelector('.labs-md-edit');
        if (ta) this.autosize(ta);
      });
    },

    toggleMdEdit(cell) {
      if (cell.editing) this.renderMdCell(cell);
      else this.enterMdEdit(cell);
    },

    autosize(el) {
      el.style.height = 'auto';
      el.style.height = Math.min(el.scrollHeight + 2, 480) + 'px';
    },

    setActive(id) { this.activeCellId = id; this.publishLabCtx(); },

    /* ── context-panel bridge: publish live notebook state ──────────
       The AI Assistant (context panel / window / page) reads window.__labCtx
       the same way it reads window.__lessonCtx; `al:lab-changed` keeps its
       reactive flags fresh. Debounced — call freely after any state change. */
    _labCtxTimer: null,
    publishLabCtx() {
      clearTimeout(this._labCtxTimer);
      this._labCtxTimer = setTimeout(() => this._publishLabCtx(), 80);
    },
    _publishLabCtx() {
      const clip = (s, n) => { s = String(s || ''); return s.length > n ? s.slice(0, n) + '\n…' : s; };
      if (!this.nb) {
        window.__labCtx = null;
        window.dispatchEvent(new CustomEvent('al:lab-changed'));
        return;
      }
      try { this._flushEditors(); } catch {}
      const outOf = (c) => c.out ? clip([c.out.result, c.out.text, c.out.err].filter(Boolean).join('\n'), 1200) : '';
      const act = this.cells.find(c => c.id === this.activeCellId) || null;
      const cellsText = clip(this.cells.slice(0, 50).map((c, i) => {
        const o = outOf(c);
        return '--- cell ' + (i + 1) + ' [' + c.type + '] ---\n' + clip(c.source, 700) + (o ? '\noutput:\n' + clip(o, 300) : '');
      }).join('\n'), 9000);
      window.__labCtx = {
        kind: 'lab',
        title: this.nb.title || 'Untitled',
        language: 'python',
        environment: this.env,
        kernelState: this.busy ? 'busy' : this.kernelState,
        cellCount: this.cells.length,
        variables: (this.variables || []).map(v => v.name + ' (' + v.type + (v.info ? ', ' + v.info : '') + ')').slice(0, 20),
        activeCell: act ? {
          index: this.cells.indexOf(act), type: act.type,
          source: clip(act.source, 4000), output: outOf(act),
        } : null,
        cellsText,
        checkpoints: this.checkpointSummary,
      };
      window.dispatchEvent(new CustomEvent('al:lab-changed'));
    },

    gutterLabel(cell) {
      if (cell.running) return 'In [*]:';
      return cell.execCount ? ('In [' + cell.execCount + ']:') : 'In [ ]:';
    },

    hasOutput(cell) {
      return !!(cell.out && (cell.out.text || cell.out.err || cell.out.result || cell.out.html || (cell.out.imgs && cell.out.imgs.length)));
    },

    cellPreview(cell) {
      const first = (cell.source || '').trim().split('\n')[0] || gettext('(empty cell)');
      return first.slice(0, 80);
    },

    initEditor(cell, el) {
      // Seed content so it shows even before CodeJar/Prism are ready.
      el.textContent = cell.source || '';
      // Make the cell editable and wire Shift+Enter → run IMMEDIATELY and
      // unconditionally — independent of CodeJar. If the CodeJar module is slow
      // or never loads (e.g. offline before its cache entry is warm), the cell
      // is still typable and runnable; CodeJar later UPGRADES it with
      // highlighting. (Previously run-wiring lived inside the codejar-ready
      // handler, so a missing event left the cell unable to execute.)
      el.setAttribute('contenteditable', 'plaintext-only');
      // Read the cell's code robustly. Once CodeJar attaches it owns the DOM
      // (Prism wraps tokens in spans, and raw textContent can DROP newlines on
      // multi-line code — collapsing statements into a SyntaxError), so prefer
      // CodeJar's newline-correct jar.toString(); fall back to textContent only
      // before CodeJar has upgraded the element.
      const readSource = () => {
        const jar = this._editors[cell.id];
        return jar ? jar.toString() : el.textContent;
      };
      el.addEventListener('keydown', (e) => {
        if (e.shiftKey && e.key === 'Enter') {
          e.preventDefault();
          cell.source = readSource();   // sync source from the editor before running
          this.runCell(cell);
        }
      });
      el.addEventListener('input', () => {
        // Once CodeJar is attached its onUpdate keeps cell.source synced with
        // correct newlines; only sync from textContent in the pre-CodeJar fallback.
        if (!this._editors[cell.id]) { cell.source = el.textContent; this.dirty = true; }
      });
      const attach = () => {
        if (this._editors[cell.id]) return;           // already upgraded
        if (!window.CodeJar || !window.Prism || !window.Prism.languages.python) return;
        const jar = window.CodeJar(el, (editor) => {
          editor.innerHTML = window.Prism.highlight(editor.textContent, window.Prism.languages.python, 'python');
        }, { tab: '    ' });
        jar.updateCode(cell.source || '');
        jar.onUpdate((code) => { cell.source = code; this.dirty = true; });
        this._editors[cell.id] = jar;
      };
      if (window.CodeJar) attach();
      else window.addEventListener('codejar-ready', attach, { once: true });
    },

    _destroyEditors() {
      for (const k in this._editors) { try { this._editors[k].destroy(); } catch {} }
      this._editors = Object.create(null);
    },

    renderMd(src) {
      try { return DOMPurify.sanitize(marked.parse(src || '')); }
      catch { return ''; }
    },

    renderRich(html) {
      try {
        return DOMPurify.sanitize(html, {
          ADD_TAGS: ['table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption', 'colgroup', 'col', 'style',
                     'img', 'video', 'audio', 'source', 'embed', 'figure', 'figcaption'],
          ADD_ATTR: ['class', 'style', 'scope', 'colspan', 'rowspan',
                     'src', 'controls', 'alt', 'type', 'width', 'height', 'download', 'href', 'target', 'rel', 'loop', 'autoplay', 'muted', 'poster'],
          ADD_DATA_URI_TAGS: ['img', 'video', 'audio', 'source', 'embed'],
        });
      } catch { return ''; }
    },

    /* ── kernel / env ─────────────────────────────── */
    async loadEnv() {
      const pkgs = ENV_PACKAGES[this.env] || [];
      if (!pkgs.length) return;
      const missing = pkgs.filter(p => !this.loadedPackages.includes(p));
      if (!missing.length) return;
      this.installNote = interpolate(
        gettext('Preparing %(env)s environment (%(pkgs)s)…'),
        { env: this.envLabel(this.env), pkgs: missing.join(', ') }, true);
      try { await this.kernel.loadEnv(pkgs); this.loadedPackages = this.kernel.loadedPackages.slice(); }
      finally { this.installNote = ''; }
    },

    /* ── execution ────────────────────────────────── */
    async runCell(cell) {
      if (cell.type === 'markdown') { cell.editing = false; return; }
      if (this._grading) return;   // a silent grading run owns the stream slot — don't clobber it
      cell.running = true;
      cell.out = { text: '', err: '', result: '', html: '', imgs: [], check: null };
      this._activeCell = cell;
      try {
        await this.ensureDatasets();   // every account dataset is available at /data/<file> (and cwd)
        const res = await this.kernel.run(cell.source, { timeoutMs: 30000 });
        cell.out.result = res.result || '';
        cell.out.html = res.html || '';
        cell.out.imgs = res.imgs || [];
        cell.out.err = res.error || '';
        this.loadedPackages = this.kernel.loadedPackages.slice();
        if (res.interrupted) {
          this.variables = [];
          this.flashBanner(gettext('Kernel restarted — variables cleared.'));
        } else {
          this.variables = res.vars || [];
          cell.execCount = ++this.execCounter;
          if (this.nb) {
            Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/run/`, { method: 'POST', body: '{}' }).catch(() => {});
          }
        }
        if (!res.interrupted && AlGrader.isValidCheckpoint(cell.checkpoint)) {
          await this.gradeCheckpoint(cell);
        }
      } catch (e) {
        cell.out.err = String((e && e.message) || e);
      } finally {
        cell.running = false;
        this._activeCell = null;
        this.publishLabCtx();
      }
    },

    /* ── checkpoints (Slice C) ────────────────────── */
    async gradeCheckpoint(cell) {
      const cp = cell.checkpoint;
      if (!AlGrader.isValidCheckpoint(cp)) return;
      const max = AlGrader.maxPoints(cp);
      // Student's own cell errored → fail with their error; don't run a test against broken code.
      if (cell.out.err) {
        cell.out.check = { status: 'fail', points: 0, max, message: (cp.hint ? cp.hint + '\n' : '') + cell.out.err };
        return;
      }
      if (cp.kind === 'output') {
        cell.out.check = AlGrader.gradeOutput(cell, cp);
        return;
      }
      // assert: run the hidden test as a SILENT second run in the same namespace.
      this._grading = true;
      const prevActive = this._activeCell;
      this._activeCell = null;            // streams from the test have nowhere to write
      let res;
      try {
        res = await this.kernel.run(cp.test, { timeoutMs: 30000 });
      } finally {
        this._grading = false;
        this._activeCell = prevActive;
      }
      if (res.interrupted) {
        cell.out.check = { status: 'error', points: 0, max, message: gettext('Could not grade — run the cell again.') };
      } else if (res.error) {
        cell.out.check = { status: 'fail', points: 0, max, message: (cp.hint ? cp.hint + '\n' : '') + res.error };
      } else {
        cell.out.check = { status: 'pass', points: max, max, message: '' };
      }
    },

    makeCheckpoint(cell) {
      if (cell.type !== 'code') return;
      if (!cell.checkpoint) {
        cell.checkpoint = { kind: 'assert', test: '', expected: '', match: 'exact', points: 1, hint: '' };
      }
      this.dirty = true;
    },
    removeCheckpoint(cell) {
      cell.checkpoint = null;
      if (cell.out) cell.out.check = null;
      this.dirty = true;
    },
    markCheckpointDirty() { this.dirty = true; },
    isCkptValid(cell) { return AlGrader.isValidCheckpoint(cell && cell.checkpoint); },

    get checkpointSummary() { return AlGrader.summarize(this.cells); },
    get hasCheckpoints() { return this.checkpointSummary.total > 0; },

    async runAll() {
      this._flushEditors();
      for (const cell of this.cells) {
        if (cell.type !== 'code') { this.renderMdCell(cell); continue; }
        await this.runCell(cell);
        if (cell.out.err === 'Stopped.' || /Execution stopped after/.test(cell.out.err)) break;
      }
    },

    // Index of the active cell (-1 if none selected).
    _activeIndex() { return this.cells.findIndex(c => c.id === this.activeCellId); },

    // Toolbar "Run cell ▶": run the active cell, falling back to the last code cell.
    runActiveCell() {
      let cell = this.cells.find(c => c.id === this.activeCellId);
      if (!cell) cell = [...this.cells].reverse().find(c => c.type === 'code');
      if (!cell) { this.showToast(gettext('Add a code cell first'), 'info'); return; }
      if (cell.type !== 'code') { this.showToast(gettext('Select a code cell to run'), 'info'); this.runCell(cell); return; }
      this.setActive(cell.id);
      this._flushEditors();
      this.runCell(cell);
    },

    /* ── cell clipboard (cut / copy / paste) ──────────
       In-app clipboard, mirrored to sessionStorage so paste survives notebook
       switches within the session and works fully offline. */
    _clipPayload(c) {
      const p = { type: c.type, source: c.source };
      if (c.checkpoint) p.checkpoint = JSON.parse(JSON.stringify(c.checkpoint));
      return p;
    },
    copyCell(i) {
      const c = this.cells[i];
      if (!c) return;
      this._flushEditors();
      this._cellClip = this._clipPayload(c);
      try { sessionStorage.setItem('labs_cell_clip', JSON.stringify(this._cellClip)); } catch {}
      this.showToast(gettext('Cell copied'));
    },
    cutCell(i) {
      const c = this.cells[i];
      if (!c) return;
      this.copyCell(i);
      this.removeCell(i);
      this.showToast(gettext('Cell cut'));
    },
    get hasClipboard() {
      if (this._cellClip) return true;
      try { return !!sessionStorage.getItem('labs_cell_clip'); } catch { return false; }
    },
    pasteCell(at) {
      let p = this._cellClip;
      if (!p) { try { p = JSON.parse(sessionStorage.getItem('labs_cell_clip') || 'null'); } catch {} }
      if (!p) { this.showToast(gettext('Clipboard is empty'), 'info'); return; }
      const cell = { id: this.uid(), type: p.type, source: p.source,
                     out: { text: '', err: '', result: '', html: '', imgs: [], check: null },
                     running: false, editing: p.type === 'markdown', collapsed: false, execCount: null };
      if (p.checkpoint) cell.checkpoint = JSON.parse(JSON.stringify(p.checkpoint));
      const idx = (at == null) ? this.cells.length : at;
      this.cells.splice(idx, 0, cell);
      this.dirty = true;
      this.setActive(cell.id);
    },
    // Toolbar buttons operate on the active cell.
    cutActive()   { const i = this._activeIndex(); if (i < 0) { this.showToast(gettext('Select a cell first'), 'info'); return; } this.cutCell(i); },
    copyActive()  { const i = this._activeIndex(); if (i < 0) { this.showToast(gettext('Select a cell first'), 'info'); return; } this.copyCell(i); },
    pasteActive() { const i = this._activeIndex(); this.pasteCell(i < 0 ? null : i + 1); },

    // "Add Cell ▼": insert after the active cell (or append), then select it.
    addCellMenu(type) {
      const i = this._activeIndex();
      const at = i >= 0 ? i + 1 : null;
      this.addCell(type, at);
      const created = (at == null) ? this.cells[this.cells.length - 1] : this.cells[at];
      if (created) this.setActive(created.id);
      this.addMenuOpen = false;
    },

    /* ── inline rename (notebooks + files) ───────────── */
    startRename(kind, item) {
      this.renameKind = kind;
      this.renameId = item.id;
      this.renameVal = (kind === 'nb' ? item.title : item.name) || '';
      this.$nextTick(() => {
        const el = this.$el.querySelector('.labs-rename-input');
        if (el) { el.focus(); el.select(); }
      });
    },
    cancelRename() { this.renameKind = null; this.renameId = null; this.renameVal = ''; },
    async commitRename() {
      if (this.renameId == null) return;
      const kind = this.renameKind, id = this.renameId, val = (this.renameVal || '').trim();
      this.cancelRename();
      if (!val) return;
      if (kind === 'nb') {
        const res = await Auth.apiFetch(`/api/v1/labs/notebooks/${id}/`, { method: 'PATCH', body: JSON.stringify({ title: val }) });
        if (res && res.ok) {
          const n = this.notebooks.find(x => x.id === id); if (n) n.title = val;
          if (this.nb && this.nb.id === id) this.nb.title = val;
          this.showToast(gettext('Renamed'));
        } else this.showToast(gettext('Could not rename'), 'error');
      } else {
        const res = await Auth.apiFetch(`/api/v1/labs/datasets/${id}/`, { method: 'PATCH', body: JSON.stringify({ name: val }) });
        if (res && res.ok) {
          const d = this.datasets.find(x => x.id === id);
          if (d) { d.name = val; d.updated_at = new Date().toISOString(); }
          this._dsMounted = false;   // re-mount under the new logical name on next run
          this.showToast(gettext('Renamed'));
        } else this.showToast(gettext('Could not rename'), 'error');
      }
    },

    /* ── Find & Replace (left rail "Search" tab) ─────── */
    get findCount() { return this.find.matches.length; },
    _findRe() {
      return new RegExp(this.find.q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), this.find.caseSensitive ? 'g' : 'gi');
    },
    openFind() {
      this.tab = 'search';
      if (!this.railOpen) this.toggleRail();
      this.$nextTick(() => {
        const el = this.$el.querySelector('#labs-find-input');
        if (el) { el.focus(); el.select(); }
      });
    },
    clearFind() { this.find.q = ''; this.find.matches = []; this.find.idx = -1; },
    // Recompute every match across all cell sources; each = {cellId, index, len}.
    runFind() {
      this.find.matches = [];
      if (!this.find.q) { this.find.idx = -1; return; }
      const re = this._findRe();
      for (const cell of this.cells) {
        const src = cell.source || '';
        re.lastIndex = 0;
        let m;
        while ((m = re.exec(src)) !== null) {
          this.find.matches.push({ cellId: cell.id, index: m.index, len: m[0].length });
          if (m[0].length === 0) re.lastIndex++;
        }
      }
      this.find.idx = this.find.matches.length ? 0 : -1;
      if (this.find.idx === 0) this._gotoMatch();
    },
    findNext() {
      if (!this.find.matches.length) { this.runFind(); return; }
      this.find.idx = (this.find.idx + 1) % this.find.matches.length;
      this._gotoMatch();
    },
    findPrev() {
      if (!this.find.matches.length) { this.runFind(); return; }
      this.find.idx = (this.find.idx - 1 + this.find.matches.length) % this.find.matches.length;
      this._gotoMatch();
    },
    _gotoMatch() {
      const m = this.find.matches[this.find.idx];
      if (!m) return;
      this.setActive(m.cellId);
      this.$nextTick(() => {
        const cellEl = this.$el.querySelector(`[data-cell-id="${m.cellId}"]`);
        if (cellEl) cellEl.scrollIntoView({ block: 'center', behavior: 'smooth' });
        this._selectMatch(m);
      });
    },
    // Best-effort: highlight the match in its editor (textarea for markdown,
    // contenteditable text-node walk for code). Wrapped — never blocks find.
    _selectMatch(m) {
      const cell = this.cells.find(c => c.id === m.cellId);
      if (!cell) return;
      try {
        if (cell.type === 'markdown') {
          if (!cell.editing) this.enterMdEdit(cell);
          this.$nextTick(() => {
            const ta = this.$el.querySelector(`[data-cell-id="${m.cellId}"] .labs-md-edit`);
            if (ta) { ta.focus(); ta.setSelectionRange(m.index, m.index + m.len); }
          });
          return;
        }
        const ed = this.$el.querySelector(`[data-cell-id="${m.cellId}"] .cj-editor`);
        if (!ed) return;
        const walker = document.createTreeWalker(ed, NodeFilter.SHOW_TEXT, null);
        const wantStart = m.index, wantEnd = m.index + m.len;
        let pos = 0, startNode = null, startOff = 0, endNode = null, endOff = 0, n;
        while ((n = walker.nextNode())) {
          const len = n.nodeValue.length;
          if (startNode === null && pos + len > wantStart) { startNode = n; startOff = wantStart - pos; }
          if (startNode !== null && pos + len >= wantEnd) { endNode = n; endOff = wantEnd - pos; break; }
          pos += len;
        }
        if (startNode && endNode) {
          const range = document.createRange();
          range.setStart(startNode, startOff); range.setEnd(endNode, endOff);
          ed.focus();
          const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
        }
      } catch {}
    },
    _setCellSource(cell, next) {
      cell.source = next;
      const jar = this._editors[cell.id];
      if (jar) { try { jar.updateCode(next); } catch {} }
    },
    replaceCurrent() {
      const m = this.find.matches[this.find.idx];
      if (!m || !this.find.q) return;
      const cell = this.cells.find(c => c.id === m.cellId);
      if (!cell) { this.runFind(); return; }
      const src = cell.source || '';
      const seg = src.substr(m.index, m.len);
      const same = this.find.caseSensitive ? seg === this.find.q : seg.toLowerCase() === this.find.q.toLowerCase();
      if (!same) { this.runFind(); return; }   // source drifted — resync
      this._setCellSource(cell, src.slice(0, m.index) + this.find.repl + src.slice(m.index + m.len));
      this.dirty = true;
      this.runFind();
    },
    replaceAll() {
      if (!this.find.q) return;
      let total = 0;
      for (const cell of this.cells) {
        const src = cell.source || '';
        const next = src.replace(this._findRe(), () => { total++; return this.find.repl; });
        if (next !== src) this._setCellSource(cell, next);
      }
      if (total) {
        this.dirty = true;
        this.showToast(interpolate(
          ngettext('Replaced %(n)s occurrence', 'Replaced %(n)s occurrences', total), { n: total }, true));
      }
      else this.showToast(gettext('Nothing to replace'), 'info');
      this.runFind();
    },

    /* ── kernel controls ──────────────────────────── */
    stop() { this.kernel.interrupt(); },
    restartKernel() {
      this.kernel.restart();
      this.loadedPackages = [];
      this.execCounter = 0;
      this.variables = [];
      if (this.env !== 'plain') this.loadEnv();
      this.flashBanner(gettext('Kernel restarted — variables cleared.'));
    },
    clearAllOutputs() {
      this.cells.forEach(c => { c.out = { text: '', err: '', result: '', html: '', imgs: [] }; });
    },
    flashBanner(msg) { this.banner = msg; setTimeout(() => { this.banner = ''; }, 4000); },

    /* ── datasets ─────────────────────────────────── */
    // The stored file's basename — may carry Django's collision suffix
    // (e.g. "Tab1_Screening_Log_a1b2c3.csv").
    datasetFilename(d) {
      return (String(d.file_url || d.name).split('/').pop() || d.name).split('?')[0];
    },
    // The filename a user naturally types: their dataset name + the stored
    // extension. This is the original upload name, free of Django's suffix.
    datasetLogicalName(d) {
      const stored = this.datasetFilename(d);
      const m = stored.match(/(\.[^.\/?]+)$/);
      const ext = m ? m[1] : '';
      const base = String(d.name || stored).trim();
      return ext && !base.toLowerCase().endsWith(ext.toLowerCase()) ? base + ext : base;
    },
    // Names to mount a dataset under: the clean logical name first (what users
    // type), plus the suffixed storage basename as an alias. Deduped.
    datasetMountNames(d) {
      const names = [];
      const logical = this.datasetLogicalName(d);
      if (logical) names.push(logical);
      const stored = this.datasetFilename(d);
      if (stored && stored !== logical) names.push(stored);
      return names;
    },

    // Mount every account dataset into the kernel once per session. The kernel
    // keeps a copy and re-mounts after any respawn, so files stay available to
    // ALL notebooks at /data/<file> and the working directory.
    async ensureDatasets() {
      if (this._dsMounted || !this.datasets || !this.datasets.length) return;
      this._dsMounted = true;
      await this.mountAllDatasets();
    },
    // Keep auto-mount lightweight: data files + images (≤15MB). Big/media files
    // (video, archives) mount on demand via "Open in notebook".
    isAutoMountable(d) {
      return (d.file_size || 0) <= 15 * 1024 * 1024 && d.format !== 'video' && d.format !== 'zip';
    },
    async mountAllDatasets() {
      for (const d of this.datasets) {
        if (!this.isAutoMountable(d)) continue;
        try {
          const resp = await fetch(d.file_url);
          if (!resp.ok) continue;
          const buf = new Uint8Array(await resp.arrayBuffer());
          for (const nm of this.datasetMountNames(d)) await this.kernel.mount(nm, buf);
        } catch {}
      }
    },

    /* ── file explorer grouping (tree/list) ───────── */
    fileCategory(fmt) {
      return ({ image: 'Images', csv: 'Data', json: 'Data', xlsx: 'Data', sqlite: 'Data',
                txt: 'Documents', pdf: 'Documents', video: 'Media', audio: 'Media', zip: 'Archives' })[fmt] || 'Other';
    },
    get fileGroups() {
      const order = ['Images', 'Data', 'Documents', 'Media', 'Archives', 'Other'];
      const map = {};
      for (const d of this.datasets) (map[this.fileCategory(d.format)] ||= []).push(d);
      return order.filter(k => map[k]).map(k => ({ name: k, items: map[k] }));
    },
    toggleFileGroup(name) { this.fileGroupsOpen[name] = !this.fileGroupsOpen[name]; },
    fileEmoji(fmt) {
      return ({ image: '🖼️', video: '🎬', audio: '🔊', pdf: '📕', zip: '🗜️',
                csv: '📊', xlsx: '📊', sqlite: '🗄️', json: '🧾', txt: '📄' })[fmt] || '📎';
    },

    async openDataset(d) {
      this.installNote = interpolate(gettext('Loading dataset “%(name)s”…'), { name: d.name }, true);
      try {
        const resp = await fetch(d.file_url);
        if (!resp.ok) throw new Error('fetch failed');
        const buf = new Uint8Array(await resp.arrayBuffer());
        const names = this.datasetMountNames(d);
        for (const nm of names) await this.kernel.mount(nm, buf);
        const fname = names[0];   // clean logical name for the starter-cell hints
        Auth.apiFetch(`/api/v1/labs/datasets/${d.id}/mark_download/`, { method: 'POST', body: '{}' }).catch(() => {});
        if (!this.nb) await this.createNotebook();
        let hint;
        if (['image', 'video', 'audio', 'pdf'].includes(d.format)) {
          hint = `show("/data/${fname}")   # or show("${fname}") — renders inline`;
        } else if (d.format === 'csv') {
          hint = `import pandas as pd\ndf = pd.read_csv("/data/${fname}")   # or just "${fname}"\ndf.head()`;
        } else if (d.format === 'xlsx') {
          hint = `import pandas as pd\ndf = pd.read_excel("/data/${fname}")\ndf.head()`;
        } else if (d.format === 'json') {
          hint = `import json\nwith open("/data/${fname}") as f:\n    data = json.load(f)\ndata`;
        } else {
          hint = `# File at /data/${fname} (and "${fname}")\nopen("/data/${fname}", "rb").read(200)`;
        }
        this.addCell('code');
        this.cells[this.cells.length - 1].source = hint;
        this.showToast(interpolate(gettext('File ready at /data/%(name)s'), { name: fname }, true));
      } catch {
        this.showToast(gettext('Could not load dataset'), 'error');
      } finally {
        this.installNote = '';
      }
    },

    async previewDataset(d) {
      this.previewMeta = d;
      this.previewCols = []; this.previewRows = []; this.previewNote = ''; this.previewText = '';
      this.previewUrl = d.file_url || '';
      this.previewKind = '';
      this.previewMax = false; this.previewX = null; this.previewY = null;  // reset to centered
      this.previewOpen = true;

      // Media: render straight from the served URL (no base64 — efficient).
      if (d.format === 'image') { this.previewKind = 'image'; return; }
      if (d.format === 'video') { this.previewKind = 'video'; return; }
      if (d.format === 'audio') { this.previewKind = 'audio'; return; }
      if (d.format === 'pdf')   { this.previewKind = 'pdf'; return; }

      const isCsv = (d.format === 'csv') || /\.csv($|\?)/i.test(d.file_url || '');
      if (isCsv) {
        this.previewKind = 'table';
        try {
          let resp;
          try { resp = await fetch(d.file_url, { headers: { Range: 'bytes=0-65535' } }); }
          catch { resp = await fetch(d.file_url); }
          const text = await resp.text();
          const truncated = resp.status === 206 || text.length >= 65536;
          let lines = text.split(/\r?\n/);
          if (truncated && lines.length > 1) lines.pop();   // drop partial final line
          lines = lines.filter(l => l.length > 0);
          if (!lines.length) { this.previewNote = gettext('File is empty.'); return; }
          const rows = lines.slice(0, 21).map(parseCsvLine);
          this.previewCols = rows[0] || [];
          this.previewRows = rows.slice(1);
          if (!this.previewRows.length) this.previewNote = gettext('Only a header row found.');
        } catch {
          this.previewNote = gettext('Could not preview this file.');
        }
        return;
      }

      if (d.format === 'json' || d.format === 'txt') {
        this.previewKind = 'text';
        try {
          let resp;
          try { resp = await fetch(d.file_url, { headers: { Range: 'bytes=0-131071' } }); }
          catch { resp = await fetch(d.file_url); }
          this.previewText = (await resp.text()).slice(0, 131072);
          if (!this.previewText) this.previewNote = gettext('File is empty.');
        } catch { this.previewNote = gettext('Could not preview this file.'); }
        return;
      }

      this.previewKind = 'none';
      this.previewNote = gettext('Preview not available for this file type — download to view.');
    },
    closePreview() { this.previewOpen = false; },

    // Draggable / movable preview window (titlebar drag → switch to fixed position).
    get previewStyle() {
      if (this.previewMax) return 'position:fixed; left:3vw; top:4vh; width:94vw; height:88vh; max-height:none; margin:0;';
      if (this.previewX != null) return `position:fixed; left:${this.previewX}px; top:${this.previewY}px; margin:0;`;
      return '';
    },
    togglePreviewMax() { this.previewMax = !this.previewMax; },
    startPreviewDrag(ev) {
      if (this.previewMax) return;
      const win = ev.currentTarget.closest('.labs-prev-win');
      if (!win) return;
      ev.preventDefault();
      const r = win.getBoundingClientRect();
      this.previewX = r.left; this.previewY = r.top;   // pin to current spot, then follow cursor
      const ox = ev.clientX - r.left, oy = ev.clientY - r.top;
      const move = (e) => {
        this.previewX = Math.max(0, Math.min(window.innerWidth - 120, e.clientX - ox));
        this.previewY = Math.max(0, Math.min(window.innerHeight - 40, e.clientY - oy));
      };
      const up = () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); };
      window.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
    },

    async uploadDataset() {
      const input = this.$refs.dsfile;
      const file = input && input.files && input.files[0];
      if (!file) { this.showToast(gettext('Choose a file first'), 'info'); return; }
      this.uploading = true;
      const fd = new FormData();
      fd.append('file', file);
      fd.append('name', file.name.replace(/\.[^.]+$/, ''));
      const res = await Auth.apiFetch('/api/v1/labs/datasets/', { method: 'POST', body: fd });
      this.uploading = false;
      if (res && res.ok) {
        input.value = '';
        await this.loadDatasets();
        this._dsMounted = false;   // re-mount on next run so the new file is available everywhere
        this.swalToast(gettext('File uploaded'));
      } else if (res) {
        const d = await res.json().catch(() => ({}));
        this.swalToast(d.detail || gettext('Upload failed'), 'error');
      }
    },

    async deleteDataset(d) {
      const ok = await this.swalConfirm({
        title: gettext('Delete this file?'),
        text: interpolate(gettext('“%(name)s” will be permanently removed. This cannot be undone.'),
                          { name: this.datasetLogicalName(d) }, true),
        confirmText: gettext('Delete'),
      });
      if (!ok) return;
      const res = await Auth.apiFetch(`/api/v1/labs/datasets/${d.id}/`, { method: 'DELETE' });
      if (res && (res.ok || res.status === 204)) {
        this.datasets = this.datasets.filter(x => x.id !== d.id);
        this._dsMounted = false;   // drop the stale mount on the next run
        this.swalToast(gettext('File deleted'));
      } else {
        this.swalToast(gettext('Could not delete file'), 'error');
      }
    },

    /* ── feedback: shared toast + SweetAlert dialogs ──── */
    // labsApp is a nested Alpine component, so it can't call the appShell's
    // showToast directly — dispatch the al:toast event the shell listens for.
    showToast(msg, type) {
      window.dispatchEvent(new CustomEvent('al:toast', { detail: { msg, type } }));
    },
    _swalTheme() {
      const cs = getComputedStyle(document.documentElement);
      const v = (n, f) => (cs.getPropertyValue(n).trim() || f);
      return { background: v('--t-surface', '#ffffff'), color: v('--t-text', '#111827') };
    },
    // Confirm dialog. Falls back to native confirm() if SweetAlert hasn't
    // loaded (e.g. a first-ever offline visit before it was cached).
    async swalConfirm({ title, text, confirmText, icon = 'warning' }) {
      if (!confirmText) confirmText = gettext('Delete');
      if (typeof window.Swal === 'undefined') return window.confirm(text ? title + '\n\n' + text : title);
      const t = this._swalTheme();
      const r = await window.Swal.fire({
        title, text, icon,
        showCancelButton: true, reverseButtons: true, focusCancel: true,
        confirmButtonText: confirmText, cancelButtonText: gettext('Cancel'),
        confirmButtonColor: '#dc2626', cancelButtonColor: '#6b7280',
        background: t.background, color: t.color,
      });
      return !!r.isConfirmed;
    },
    // Success/info toast via SweetAlert (falls back to the shell toast).
    swalToast(title, icon = 'success') {
      if (typeof window.Swal === 'undefined') { this.showToast(title, icon === 'error' ? 'error' : 'success'); return; }
      const t = this._swalTheme();
      window.Swal.fire({
        toast: true, position: 'top-end', timer: 2200, timerProgressBar: true,
        showConfirmButton: false, icon, title, background: t.background, color: t.color,
      });
    },

    /* ── helpers ──────────────────────────────────── */
    setDensity(d) {
      this.density = d;
      try { localStorage.setItem('labs_density', d); } catch {}
    },
    envLabel(e) {
      return { plain: 'Python', datascience: gettext('Data Science'), ml: gettext('Machine Learning'), nlp: gettext('NLP') }[e] || 'Python';
    },
    formatSize(b) {
      if (!b) return '0 B';
      if (b < 1024) return b + ' B';
      if (b < 1048576) return (b / 1024).toFixed(1) + ' KB';
      return (b / 1048576).toFixed(1) + ' MB';
    },
    relTime(iso) {
      if (!iso) return '';
      const ip = (fmt, n) => interpolate(gettext(fmt), { n }, true);
      const s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
      if (s < 60) return gettext('now');
      const m = Math.floor(s / 60); if (m < 60) return ip('%(n)sm ago', m);
      const h = Math.floor(m / 60); if (h < 24) return ip('%(n)sh ago', h);
      const d = Math.floor(h / 24); if (d < 30) return ip('%(n)sd ago', d);
      const mo = Math.floor(d / 30); if (mo < 12) return ip('%(n)smo ago', mo);
      return ip('%(n)sy ago', Math.floor(mo / 12));
    },

    async downloadEnvOffline() {
      const pkgs = ENV_PACKAGES[this.env] || [];
      if (!pkgs.length) { this.showToast(gettext('Plain Python needs no extra download'), 'info'); return; }
      if (!navigator.serviceWorker || !navigator.serviceWorker.controller) {
        this.showToast(gettext('Offline cache unavailable (service worker not active)'), 'error'); return;
      }
      this.offlineBusy = true;
      this.offlineState = gettext('Caching…');
      // Resolve wheel file names for this env from the lockfile.
      let urls = [];
      try {
        const lock = await (await fetch('/static/pyodide/pyodide-lock.json')).json();
        const byName = {}; for (const k in lock.packages) byName[k.toLowerCase()] = lock.packages[k];
        const want = new Set(); const queue = pkgs.slice();
        while (queue.length) {
          const n = String(queue.pop()).toLowerCase();
          if (want.has(n) || !byName[n]) continue;
          want.add(n); (byName[n].depends || []).forEach(d => queue.push(d));
        }
        // The interpreter itself too — the service worker no longer
        // precaches it on install (sw.js), so "offline" must include it.
        urls = ['pyodide.js', 'pyodide.asm.js', 'pyodide.asm.wasm', 'python_stdlib.zip', 'pyodide-lock.json']
          .concat(Array.from(want).map(n => byName[n].file_name))
          .map(f => '/static/pyodide/' + f);
      } catch { this.offlineBusy = false; this.offlineState = ''; this.showToast(gettext('Could not read package list'), 'error'); return; }

      const done = new Promise((resolve, reject) => {
        let to = null;
        const h = (e) => { if (e.data && e.data.type === 'precache-pyodide-done') {
          clearTimeout(to); navigator.serviceWorker.removeEventListener('message', h); resolve(e.data.failed || []); } };
        navigator.serviceWorker.addEventListener('message', h);
        // Guard against a never-arriving reply (e.g. SW lost event.source if the user navigated away).
        to = setTimeout(() => { navigator.serviceWorker.removeEventListener('message', h); reject(new Error('timeout')); }, 120000);
      });
      navigator.serviceWorker.controller.postMessage({ type: 'precache-pyodide', urls });
      let failed;
      try { failed = await done; }
      catch { this.offlineBusy = false; this.offlineState = ''; this.showToast(gettext('Caching timed out — please try again'), 'error'); return; }
      this.offlineBusy = false;
      if (failed.length) {
        this.offlineState = '';
        this.showToast(interpolate(
          ngettext('%(n)s file failed to cache', '%(n)s files failed to cache', failed.length),
          { n: failed.length }, true), 'error');
      }
      else { this.offlineState = gettext('Available offline ✓'); this.offlineReady = true; }
    },
  };
}

window.labsApp = labsApp;
