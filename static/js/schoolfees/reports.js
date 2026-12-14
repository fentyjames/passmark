/**
 * Reports component for school fee reporting and exports.
 */
function schoolFeesReports() {
  const ROW_KEYS = {
    'collection-summary': ['class_name', 'students', 'currency', 'billed', 'discounts', 'scholarships', 'collected', 'outstanding'],
    'outstanding': ['student_name', 'class_name', 'oldest_unpaid_term', 'currency', 'amount', 'last_payment_date', 'guardian_phone'],
    'daybook': ['receipt_number', 'date', 'student_name', 'class_name', 'method', 'reference', 'currency', 'amount'],
    'item-breakdown': ['fee_item_name', 'category', 'currency', 'amount'],
    'reductions': ['type', 'name', 'student_name', 'term', 'currency', 'amount']
  };

  return {
    loading: false,
    selectedKind: 'collection-summary',
    filters: {
      date_from: '',
      date_to: '',
      term: '',
      academic_year: '',
      class_arm: ''
    },
    canExport: false,
    reportData: {
      columns: [],
      rows: [],
      totals: {}
    },

    async init() {
      await this.checkCapabilities();
      await this.loadReport();
    },

    async checkCapabilities() {
      try {
        const res = await Auth.apiFetch('/api/v1/school-fees/me/');
        if (res.ok) {
          const data = await res.json();
          this.canExport = !!(data.capabilities && data.capabilities.can_export);
        }
      } catch (err) {
        console.error('Failed to load user capabilities', err);
      }
    },

    buildQueryString(extraParams = {}) {
      const params = new URLSearchParams();
      if (this.filters.term) params.set('term', this.filters.term);
      if (this.filters.academic_year) params.set('academic_year', this.filters.academic_year);
      if (this.filters.class_arm) params.set('class_arm', this.filters.class_arm);
      if (this.selectedKind === 'daybook') {
        if (this.filters.date_from) params.set('date_from', this.filters.date_from);
        if (this.filters.date_to) params.set('date_to', this.filters.date_to);
      }
      for (const [k, v] of Object.entries(extraParams)) {
        if (v) params.set(k, v);
      }
      const qs = params.toString();
      return qs ? `?${qs}` : '';
    },

    async loadReport() {
      this.loading = true;
      try {
        const url = `/api/v1/school-fees/reports/${this.selectedKind}/${this.buildQueryString()}`;
        const res = await Auth.apiFetch(url);
        if (res.ok) {
          this.reportData = await res.json();
        } else {
          this.reportData = { columns: [], rows: [], totals: {} };
        }
      } catch (err) {
        console.error('Failed to load report', err);
        this.reportData = { columns: [], rows: [], totals: {} };
      } finally {
        this.loading = false;
      }
    },

    getRowCells(row) {
      const keys = ROW_KEYS[this.selectedKind] || Object.keys(row);
      return keys.map((k) => (row[k] !== undefined && row[k] !== null ? row[k] : '—'));
    },

    exportReport(fmt) {
      let url = `/api/v1/school-fees/reports/${this.selectedKind}/${this.buildQueryString({ fmt })}`;
      // Platform staff choose the school in the page header (schoolfees/_base.html);
      // a plain navigation does not go through Auth.apiFetch, so name it here.
      let org = '';
      try { org = sessionStorage.getItem(Auth.userKey('al-sf-org')) || ''; } catch (e) {}
      if (org && url.indexOf('organization=') === -1) {
        url += (url.indexOf('?') === -1 ? '?' : '&') + 'organization=' + encodeURIComponent(org);
      }
      window.location.href = url;
    },

    formatCurrency(amount, cur) {
      if (!amount) return `0.00 ${cur || ''}`;
      return `${amount} ${cur || ''}`;
    }
  };
}
