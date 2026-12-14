/* PassMark — Library management page (Alpine + DRF, Bearer auth). */
window.libraryManage = function () {
  const LANGS = [
    ['en','English'],['fr','French'],['ar','Arabic'],['pt','Portuguese'],['sw','Swahili'],
    ['ha','Hausa'],['yo','Yoruba'],['ig','Igbo'],['am','Amharic'],['zu','Zulu'],['mul','Multilingual'],
  ];
  const blankForm = () => ({
    id: null, title: '', description: '', author: '', publisher: '', isbn: '',
    category: '', subject: '', publication_year: null, language: 'en',
    access_level: 'public', organization: '', courses: [],
    is_offline_available: false, _file: null, _tags: '',
  });
  const auth = () => (typeof Auth !== 'undefined' && Auth.getToken && Auth.getToken()) || '';
  const hdrs = () => auth() ? { Authorization: 'Bearer ' + auth() } : {};
  const _ = (s) => (window.gettext ? gettext(s) : s);
  // A refused request (or none at all) as an AlDialog.
  const failed = async (r) => AlDialog.apiError(r ? await r.json().catch(() => ({})) : null);

  return {
    rows: [], total: 0, loading: true, forbidden: false, drawer: false, error: '',
    q: '', status: '',
    languages: LANGS, courses: [], organizations: [], isSuperadmin: false,
    form: blankForm(),

    async init() {
      if (!auth()) { location.href = '/login/'; return; }
      // Insert/edit/update is teacher-or-above (mirrors CanManageLibraryResource
      // server-side — this is UX messaging, not the security boundary: the
      // API already returns an empty scope=manage list to anyone below
      // teacher). Check role first so a student landing here directly sees
      // "no permission" instead of a confusing empty table.
      let me;
      try { me = (await Auth.me()) || {}; } catch (e) { me = {}; }
      if (!['teacher', 'admin', 'superadmin'].includes(me.role)) {
        this.forbidden = true; this.loading = false; return;
      }
      await Promise.all([this.reload(), this.loadAux()]);
    },

    async reload() {
      this.loading = true;
      // StandardPagination (utils/pagination.py) defaults to 20 rows and caps
      // page_size at 100. Ask for the cap: the client-side status filter only
      // sees the rows it was handed, so a truncated page can hide every
      // archived resource. The "Showing X of N" indicator in the toolbar is
      // the safety net for libraries past the cap (no full pager here yet).
      const p = new URLSearchParams({ scope: 'manage', page_size: '100' });
      if (this.q) p.set('search', this.q);
      const r = await fetch('/api/v1/library/?' + p.toString(), { headers: hdrs() });
      if (r.status === 401) { location.href = '/login/'; return; }
      if (r.status === 403) { this.forbidden = true; this.loading = false; return; }
      const data = await r.json();
      let rows = data.results || data;
      this.total = typeof data.count === 'number' ? data.count : rows.length;
      if (this.status) rows = rows.filter(x => x.status === this.status);
      // The detail serializer's `can_delete` already mirrors
      // CanManageLibraryResource for DELETE (superadmin, or admin in the
      // same org) — nothing to derive client-side.
      this.rows = rows;
      this.loading = false;
    },

    async loadAux() {
      try {
        const me = (await Auth.me()) || {};
        this.isSuperadmin = me.role === 'superadmin';
        const c = await (await fetch('/api/v1/courses/?page_size=200', { headers: hdrs() })).json();
        this.courses = (c.results || c).map(x => ({ id: x.id, title: x.title }));
        if (this.isSuperadmin) {
          const o = await (await fetch('/api/v1/organizations/?page_size=200', { headers: hdrs() })).json();
          this.organizations = (o.results || o).map(x => ({ id: x.id, name: x.name }));
        }
      } catch (e) { console.warn('aux load failed', e); }
    },

    openCreate() { this.form = blankForm(); this.error = ''; this.drawer = true; },
    openEdit(row) {
      this.form = Object.assign(blankForm(), row, {
        _file: null, _tags: (row.tags || []).join(', '),
        organization: row.organization || '',
        courses: (row.course_ids || []).map(String),
      });
      this.error = ''; this.drawer = true;
    },

    _body() {
      const f = this.form;
      const fd = new FormData();
      ['title','description','author','publisher','isbn','category','subject',
       'language','access_level'].forEach(k => fd.append(k, f[k] ?? ''));
      if (f.publication_year) fd.append('publication_year', f.publication_year);
      fd.append('is_offline_available', f.is_offline_available ? 'true' : 'false');
      if (this.isSuperadmin) fd.append('organization', f.organization || '');
      (f.courses || []).forEach(c => fd.append('courses', c));
      const tags = f._tags.split(',').map(s => s.trim()).filter(Boolean);
      // `tags` is a JSONField: over multipart DRF hands the raw field value to
      // json.loads, and QueryDict collapses repeated keys to the last one — so
      // one JSON-encoded string is the only shape that parses. Always sent, so
      // clearing every tag on an edit posts '[]' rather than omitting the field
      // (which would leave the old tags in place).
      fd.append('tags', JSON.stringify(tags));
      if (f._file) fd.append('file', f._file);
      return fd;
    },

    async submit() {
      this.error = '';
      const editing = !!this.form.id;
      const url = editing ? `/api/v1/library/${this.form.id}/` : '/api/v1/library/';
      let r;
      // Auth.apiFetch: a file in the body goes through AlUpload (progress tray).
      try { r = await Auth.apiFetch(url, { method: editing ? 'PATCH' : 'POST', body: this._body() }); }
      catch (_e) { failed(null); return; }
      if (!r) return;  // signed out: apiFetch is redirecting to /login/
      if (r.ok) { this.drawer = false; await this.reload(); return; }
      await failed(r);
    },

    async _act(row, action) {
      let r;
      try { r = await fetch(`/api/v1/library/${row.id}/${action}/`, { method: 'POST', headers: hdrs() }); }
      catch (_e) { failed(null); return; }
      if (r.ok) await this.reload();
      else failed(r);
    },
    togglePublish(row) { this._act(row, row.status === 'published' ? 'unpublish' : 'publish'); },
    toggleArchive(row) { this._act(row, row.status === 'archived' ? 'restore' : 'archive'); },

    async destroy(row) {
      const ok = await AlDialog.confirm({ icon: 'warning', danger: true,
        title: _('Delete this resource permanently?'), confirmText: _('Delete'), cancelText: _('Cancel') });
      if (!ok.isConfirmed) return;
      let r;
      try { r = await fetch(`/api/v1/library/${row.id}/`, { method: 'DELETE', headers: hdrs() }); }
      catch (_e) { failed(null); return; }
      if (r.status === 204) await this.reload();
      else failed(r);
    },

    async preview(row) {
      const r = await fetch(`/api/v1/library/${row.id}/access/`, { headers: hdrs() });
      if (!r.ok) { failed(r); return; }
      const d = await r.json();
      const el = document.createElement('span');
      el.setAttribute('data-url', d.view_url);
      el.setAttribute('data-download', d.download_url);
      el.setAttribute('data-kind', row.file_type);
      el.setAttribute('data-title', row.title);
      window.LibraryReader.openResource(el);
    },
  };
};
