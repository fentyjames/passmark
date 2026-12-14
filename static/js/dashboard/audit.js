/* Auditor view component — shared by the auditor's /dashboard/ (compact
   preview) and the standalone /audit/ monitoring page (full paginated +
   exportable table). Exposes window.auditorDash. */
(function () {
  function fmt(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    const diff = (Date.now() - d) / 1000;
    if (diff < 60) return 'just now';
    if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
    if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
    return d.toLocaleDateString(document.documentElement.lang || undefined, { day: 'numeric', month: 'short' });
  }

  const ACTION_COLOR = { READ: 'bg-sky', CREATE: 'bg-green', UPDATE: 'bg-amber',
                         DELETE: 'bg-rose-500', OTHER: 'bg-border2' };

  window.auditorDash = function (fullLog) {
    return {
      fullLog: !!fullLog,
      // The dashboard widget shows a small, single preview page (matches
      // the default DRF page_size); the full /audit/ page pulls many rows
      // per page since it exists specifically for deep review/export.
      pageSize: fullLog ? 50 : 20,
      events: {}, security: {}, anomalies: {}, platform: {},
      byActionRows: [], spark: '',
      logs: [], filters: { action: '', q: '' },
      pageInfo: { count: 0, page: 1, pages: 1 },
      loadingLogs: false,
      formatDate: fmt,
      async init() {
        await Promise.all([this.loadSummary(), this.loadLogs()]);
      },
      async loadSummary() {
        try {
          const res = await Auth.apiFetch('/api/v1/audit-logs/summary/?days=7');
          if (res && res.ok) {
            const d = await res.json();
            this.events = d.events || {};
            this.security = d.security || {};
            this.anomalies = d.anomalies || {};
            this.platform = d.platform || {};
            this.buildRows(d);
            this.buildSpark(d);
          }
        } catch {}
      },
      buildRows(d) {
        const by = (d.events && d.events.by_action) || {};
        const max = Math.max(1, ...Object.values(by));
        this.byActionRows = Object.entries(by)
          .filter(([, n]) => n > 0)
          .sort((a, b) => b[1] - a[1])
          .map(([action, count]) => ({
            action, count, pct: Math.round((count / max) * 100),
            color: ACTION_COLOR[action] || 'bg-sky',
          }));
      },
      buildSpark(d) {
        const pts = (d.activity_sparkline || []).map(p => p.writes);
        if (!pts.length) { this.spark = ''; return; }
        const max = Math.max(1, ...pts);
        const W = 300, H = 70, step = pts.length > 1 ? W / (pts.length - 1) : W;
        this.spark = pts.map((v, i) =>
          (i * step).toFixed(1) + ',' + (H - (v / max) * (H - 8) - 4).toFixed(1)).join(' ');
      },
      reload() { this.pageInfo.page = 1; this.loadLogs(); },
      buildFilterParams(page) {
        const params = new URLSearchParams();
        params.set('ordering', '-created_at');
        params.set('page', page);
        params.set('page_size', this.pageSize);
        if (this.filters.action) params.set('action', this.filters.action);
        if (this.filters.q) params.set('search', this.filters.q);
        return params;
      },
      async loadLogs() {
        this.loadingLogs = true;
        try {
          const params = this.buildFilterParams(this.pageInfo.page);
          const res = await Auth.apiFetch('/api/v1/audit-logs/?' + params.toString());
          if (res && res.ok) {
            const d = await res.json();
            this.logs = d.results || d;
            this.pageInfo = { count: d.count || this.logs.length, page: d.page || 1, pages: d.pages || 1 };
          }
        } catch {}
        this.loadingLogs = false;
      },
      goPage(page) {
        if (page < 1 || (this.pageInfo.pages && page > this.pageInfo.pages)) return;
        this.pageInfo.page = page;
        this.loadLogs();
      },
      paginationLabel() {
        return ((this.i18n || {}).pageOf || 'Page {page} of {pages}')
          .replace('{page}', this.pageInfo.page).replace('{pages}', this.pageInfo.pages || 1);
      },
      actionClass(a) {
        return ({ READ: 'bg-sky/10 text-sky', CREATE: 'bg-green/10 text-green',
                  UPDATE: 'bg-amber/10 text-amber', DELETE: 'bg-rose-500/10 text-error',
                  OTHER: 'bg-border text-muted2' })[a] || 'bg-border text-muted2';
      },
      async exportCsv() {
        try {
          const params = this.buildFilterParams(1);
          params.delete('page');
          params.delete('page_size');
          const res = await Auth.apiFetch('/api/v1/audit-logs/export/?' + params.toString());
          if (res && res.ok) {
            const blob = await res.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = 'audit_log_' + new Date().toISOString().slice(0, 10) + '.csv';
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
          } else {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: (this.i18n || {}).exportFailed || 'Export failed' }));
          }
        } catch {
          window.dispatchEvent(new CustomEvent('al:toast', { detail: (this.i18n || {}).exportFailed || 'Export failed' }));
        }
      },
      async exportPdf() {
        const params = this.buildFilterParams(1);
        params.delete('page');
        params.delete('page_size');
        params.set('file', 'pdf');
        const url = '/api/v1/audit-logs/export/?' + params.toString();
        if (window.AlPdf && AlPdf.openAuth) {
          await AlPdf.openAuth(url, 'Platform Audit Trail Report');
        } else {
          window.open(url, '_blank', 'noopener');
        }
      },
    };
  };
})();
