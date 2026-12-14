/**
 * Exam Bank Question Export Station Controller
 * Comprehensive question exporter supporting PDF, CSV, Excel (XLSX), and JSON
 * with flexible filters, preview selection, live progress telemetry, and download summary.
 * Restricted to superadmin users.
 */
(function () {
  'use strict';

  function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
      const cookies = document.cookie.split(';');
      for (let i = 0; i < cookies.length; i++) {
        const cookie = cookies[i].trim();
        if (cookie.substring(0, name.length + 1) === (name + '=')) {
          cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
          break;
        }
      }
    }
    return cookieValue;
  }

  function examBankExportController() {
    return {
      isOpen: true,
      filters: {
        category: '',
        subject: '',
        year: '',
        topic: '',
        batch_id: '',
        recent: '',
        date_from: '',
        date_to: '',
        all_questions: true,
      },
      format: 'pdf',
      totalMatching: 0,
      loadingPreview: false,
      previewItems: [],
      selectedIds: [],
      selectAll: false,
      showPreviewTable: false,
      exporting: false,
      exportProgress: 0,
      exportStatusText: '',
      lastSummary: null,
      error: null,
      _debounceTimer: null,

      init() {
        this.fetchPreview();
        this.$watch('filters', () => {
          clearTimeout(this._debounceTimer);
          this._debounceTimer = setTimeout(() => {
            this.fetchPreview();
          }, 300);
        }, { deep: true });
      },

      setCategory(cat) {
        this.filters.category = (this.filters.category === cat) ? '' : cat;
      },

      setRecent(preset) {
        this.filters.recent = (this.filters.recent === preset) ? '' : preset;
        if (this.filters.recent) {
          this.filters.date_from = '';
          this.filters.date_to = '';
        }
      },

      clearFilters() {
        this.filters = {
          category: '',
          subject: '',
          year: '',
          topic: '',
          batch_id: '',
          recent: '',
          date_from: '',
          date_to: '',
          all_questions: true,
        };
        this.selectedIds = [];
        this.selectAll = false;
        this.fetchPreview();
      },

      getCleanFilters() {
        const f = {};
        if (this.filters.category) f.category = this.filters.category;
        if (this.filters.subject) f.subject = this.filters.subject;
        if (this.filters.year) f.year = this.filters.year;
        if (this.filters.topic) f.topic = this.filters.topic;
        if (this.filters.batch_id) f.batch_id = this.filters.batch_id;
        if (this.filters.recent) f.recent = this.filters.recent;
        if (this.filters.date_from) f.date_from = this.filters.date_from;
        if (this.filters.date_to) f.date_to = this.filters.date_to;
        return f;
      },

      async fetchPreview() {
        this.loadingPreview = true;
        this.error = null;
        try {
          const params = new URLSearchParams(this.getCleanFilters());
          const resp = await fetch(`/api/v1/exam-bank/questions/export-preview/?${params.toString()}`, {
            headers: { 'Accept': 'application/json' },
            credentials: 'same-origin',
          });
          if (!resp.ok) {
            if (resp.status === 403) {
              this.error = 'Question export is restricted to platform superadmins.';
            } else {
              this.error = 'Failed to load preview for selected filters.';
            }
            this.totalMatching = 0;
            this.previewItems = [];
            return;
          }
          const data = await resp.json();
          this.totalMatching = data.total_matching || 0;
          this.previewItems = data.preview || [];
          // Clean up selectedIds to only those still in preview if any
          if (this.selectAll) {
            this.selectedIds = this.previewItems.map(item => item.id);
          }
        } catch (err) {
          this.error = 'Network error fetching question preview.';
        } finally {
          this.loadingPreview = false;
        }
      },

      toggleSelectAll() {
        this.selectAll = !this.selectAll;
        if (this.selectAll) {
          this.selectedIds = this.previewItems.map(item => item.id);
        } else {
          this.selectedIds = [];
        }
      },

      toggleItem(id) {
        const idx = this.selectedIds.indexOf(id);
        if (idx > -1) {
          this.selectedIds.splice(idx, 1);
          this.selectAll = false;
        } else {
          this.selectedIds.push(id);
          if (this.selectedIds.length === this.previewItems.length) {
            this.selectAll = true;
          }
        }
      },

      async triggerExport(mode) {
        if (this.exporting) return;
        this.exporting = true;
        this.exportProgress = 20;
        this.exportStatusText = 'Filtering published questions...';
        this.error = null;

        const payload = {
          format: this.format,
          filters: this.getCleanFilters(),
        };

        if (mode === 'selected' && this.selectedIds.length > 0) {
          payload.selected_ids = this.selectedIds;
        }

        try {
          this.exportProgress = 50;
          this.exportStatusText = `Compiling ${this.format.toUpperCase()} export package...`;

          const csrfToken = getCookie('csrftoken') || '';
          const resp = await fetch('/api/v1/exam-bank/questions/export/', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': csrfToken,
            },
            credentials: 'same-origin',
            body: JSON.stringify(payload),
          });

          if (!resp.ok) {
            if (resp.status === 403) {
              throw new Error('Permission denied: Only superadmins can download questions.');
            }
            const errJson = await resp.json().catch(() => ({}));
            throw new Error(errJson.detail || 'Export failed on server.');
          }

          this.exportProgress = 85;
          this.exportStatusText = 'Downloading file to browser...';

          const blob = await resp.blob();
          let filename = `passmark_exam_questions.${this.format}`;
          const disposition = resp.headers.get('Content-Disposition');
          if (disposition && disposition.indexOf('filename=') !== -1) {
            const matches = /filename[^;=\n]*=((['"]).*?\2|[^;\n]*)/.exec(disposition);
            if (matches && matches[1]) {
              filename = matches[1].replace(/['"]/g, '');
            }
          }

          const downloadUrl = window.URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = downloadUrl;
          a.download = filename;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          window.URL.revokeObjectURL(downloadUrl);

          this.exportProgress = 100;
          this.exportStatusText = 'Export complete!';

          const exportedCount = (mode === 'selected' && this.selectedIds.length > 0)
            ? this.selectedIds.length
            : this.totalMatching;

          this.lastSummary = {
            count: exportedCount,
            format: this.format.toUpperCase(),
            filename: filename,
            sizeBytes: blob.size,
            timestamp: new Date().toLocaleTimeString(),
          };

          setTimeout(() => {
            this.exporting = false;
            this.exportProgress = 0;
            this.exportStatusText = '';
          }, 1800);

        } catch (err) {
          this.exporting = false;
          this.error = err.message || 'Export error occurred.';
        }
      },

      formatBytes(bytes) {
        if (!bytes) return '0 B';
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB';
        return (bytes / 1048576).toFixed(2) + ' MB';
      }
    };
  }

  window.examBankExportController = examBankExportController;
})();
