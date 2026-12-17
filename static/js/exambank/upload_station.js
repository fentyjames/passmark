/**
 * Exam Bank Upload Workstation & Telemetry Controller
 * Supports drag-and-drop, multi-file queue, live telemetry (progress %, bytes, speed, ETA),
 * batch dispatch, extraction staging, history retrieval, and sample template downloads.
 */

(function () {
  'use strict';

  const API_BASE = '/api/v1/exam-bank/';
  const ACCEPT_TYPES = '.pdf,.docx,.doc,.txt,.json,.csv,.xlsx,.xls,.zip,.png,.jpg,.jpeg,.webp';
  const SUPPORTED_EXTS = ['pdf', 'docx', 'doc', 'txt', 'json', 'csv', 'xlsx', 'xls', 'zip', 'png', 'jpg', 'jpeg', 'webp'];
  // Per-file limit comes from the server (EXAMBANK_UPLOAD_MAX_MB), set on the
  // script tag as data-max-mb; 50 MB if it is missing.
  const MAX_FILE_MB = (function () {
    const el = document.currentScript || document.querySelector('script[data-max-mb]');
    const n = parseInt(el && el.dataset ? el.dataset.maxMb : '', 10);
    return n > 0 ? n : 50;
  })();
  const MAX_FILE_SIZE = MAX_FILE_MB * 1024 * 1024;
  const MAX_ZIP_SIZE = 50 * 1024 * 1024;  // 50 MB

  function formatBytes(bytes) {
    if (bytes === null || bytes === undefined || isNaN(bytes)) return '0 B';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / 1048576).toFixed(1) + ' MB';
  }

  function formatSpeed(bps) {
    if (!bps || bps <= 0 || !isFinite(bps)) return '0 KB/s';
    if (bps < 1024) return Math.round(bps) + ' B/s';
    if (bps < 1048576) return (bps / 1024).toFixed(1) + ' KB/s';
    return (bps / 1048576).toFixed(2) + ' MB/s';
  }

  function formatEta(seconds) {
    if (!seconds || seconds <= 0 || !isFinite(seconds)) return '--';
    if (seconds < 60) return Math.round(seconds) + 's';
    const m = Math.floor(seconds / 60);
    const s = Math.round(seconds % 60);
    return m + 'm ' + s + 's';
  }

  function getCsrfToken() {
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  function getAuthToken() {
    if (window.Auth && typeof window.Auth.getToken === 'function') {
      return window.Auth.getToken();
    }
    return localStorage.getItem('access_token') || '';
  }

  /**
   * Recursively extract all files from dropped DataTransfer items,
   * supporting individual files, multiple files, and nested folder hierarchies.
   */
  async function scanFilesAndDirectories(dataTransfer) {
    if (!dataTransfer) return [];

    const items = dataTransfer.items;
    if (items && items.length && typeof items[0].webkitGetAsEntry === 'function') {
      const promises = [];

      function readAllEntries(reader) {
        return new Promise((resolve) => {
          const entries = [];
          function readBatch() {
            reader.readEntries((batch) => {
              if (!batch || !batch.length) {
                resolve(entries);
              } else {
                entries.push(...batch);
                readBatch();
              }
            }, () => resolve(entries));
          }
          readBatch();
        });
      }

      function getFileFromEntry(fileEntry, pathPrefix) {
        return new Promise((resolve) => {
          fileEntry.file((file) => {
            if (pathPrefix) {
              file.directoryPath = pathPrefix;
            }
            resolve(file);
          }, () => resolve(null));
        });
      }

      async function traverseEntry(entry, pathPrefix = '') {
        if (!entry) return [];
        if (entry.isFile) {
          const file = await getFileFromEntry(entry, pathPrefix);
          return file ? [file] : [];
        } else if (entry.isDirectory) {
          const dirReader = entry.createReader();
          const subEntries = await readAllEntries(dirReader);
          const subPath = pathPrefix ? `${pathPrefix}/${entry.name}` : entry.name;
          const files = [];
          for (const sub of subEntries) {
            const subFiles = await traverseEntry(sub, subPath);
            files.push(...subFiles);
          }
          return files;
        }
        return [];
      }

      for (let i = 0; i < items.length; i++) {
        const entry = items[i].webkitGetAsEntry();
        if (entry) {
          promises.push(traverseEntry(entry));
        }
      }

      const results = await Promise.all(promises);
      const flat = [];
      for (const r of results) {
        flat.push(...r);
      }
      if (flat.length > 0) return flat;
    }

    if (dataTransfer.files && dataTransfer.files.length) {
      return Array.from(dataTransfer.files);
    }
    return [];
  }

  function uploadStation() {
    return {
      dragActive: false,
      acceptTypes: ACCEPT_TYPES,
      supportedExts: SUPPORTED_EXTS,
      queue: [],
      uploading: false,
      overallProgress: 0,
      overallSpeed: '0 KB/s',
      overallEta: '--',

      // Common metadata applied to batch uploads
      commonMeta: {
        exam_type: '',
        subject: '',
        year: '',
        paper_label: '',
        source_attribution: '',
        national: false,
        rights_note: '',
      },

      // Recent upload history
      history: [],
      historyLoading: false,

      // Staged extraction preview modal state
      stagedModal: null,
      stagedFilter: 'all',
      stagedLoading: false,
      stagedSaving: false,
      committing: false,
      showTemplateGuide: false,

      init() {
        this.loadHistory();
      },

      onDragOver(e) {
        e.preventDefault();
        e.stopPropagation();
        this.dragActive = true;
      },

      onDragLeave(e) {
        e.preventDefault();
        e.stopPropagation();
        this.dragActive = false;
      },

      async onDrop(e) {
        e.preventDefault();
        e.stopPropagation();
        this.dragActive = false;
        const files = await scanFilesAndDirectories(e.dataTransfer);
        if (files && files.length) {
          this.addFiles(files);
        }
      },

      onFileInputChange(e) {
        if (e.target && e.target.files) {
          this.addFiles(e.target.files);
          e.target.value = '';
        }
      },

      onFolderInputChange(e) {
        if (e.target && e.target.files) {
          this.addFiles(e.target.files);
          e.target.value = '';
        }
      },

      addFiles(fileList) {
        if (!fileList || !fileList.length) return;
        const files = Array.from(fileList);

        for (const file of files) {
          // Ignore hidden OS system files (e.g. .DS_Store, Thumbs.db)
          const lowerName = file.name.toLowerCase();
          if (file.name.startsWith('.') || ['thumbs.db', 'desktop.ini', '.ds_store'].includes(lowerName)) {
            continue;
          }

          const ext = (file.name.includes('.') ? file.name.split('.').pop() : '').toLowerCase();

          // Check for duplicate in current queue
          const isDuplicate = this.queue.some(
            item => item.name === file.name && item.size === file.size
          );
          if (isDuplicate) {
            continue;
          }

          let error = '';
          if (!this.supportedExts.includes(ext)) {
            error = 'Unsupported file type (.' + ext + ')';
          } else if (file.size === 0) {
            error = 'File is empty (0 bytes)';
          } else if (ext === 'zip' && file.size > MAX_ZIP_SIZE) {
            error = 'ZIP archive exceeds 50MB limit (' + formatBytes(file.size) + ')';
          } else if (ext !== 'zip' && file.size > MAX_FILE_SIZE) {
            error = 'File exceeds ' + MAX_FILE_MB + 'MB limit (' + formatBytes(file.size) + ')';
          }

          const relPath = file.directoryPath ? `${file.directoryPath}/${file.name}` : (file.webkitRelativePath || file.name);

          const item = {
            id: 'file_' + Math.random().toString(36).substr(2, 9) + '_' + Date.now(),
            file: file,
            name: file.name,
            relativePath: relPath,
            size: file.size,
            ext: ext,
            status: error ? 'error' : 'pending', // pending, uploading, success, error, staged
            progress: 0,
            speed: '0 KB/s',
            eta: '--',
            loaded: 0,
            total: file.size,
            error: error,
            stagedData: null,
          };

          this.queue.push(item);
        }
      },

      removeFile(id) {
        this.queue = this.queue.filter(item => item.id !== id);
      },

      retryFile(id) {
        const item = this.queue.find(x => x.id === id);
        if (item) {
          item.status = 'pending';
          item.progress = 0;
          item.loaded = 0;
          item.speed = '0 KB/s';
          item.eta = '--';
          item.error = '';
        }
      },

      clearCompleted() {
        this.queue = this.queue.filter(item => item.status !== 'success');
      },

      clearAll() {
        this.queue = [];
      },

      get pendingCount() {
        return this.queue.filter(item => item.status === 'pending').length;
      },

      get uploadableCount() {
        return this.queue.filter(item => item.status === 'pending' || item.status === 'error').length;
      },

      get totalQueueSize() {
        return this.queue.reduce((acc, f) => acc + (f.size || 0), 0);
      },

      getFileIconTheme(ext) {
        switch (ext) {
          case 'pdf':
            return { label: 'PDF', bg: 'bg-red-500/10', text: 'text-red-500', border: 'border-red-500/20' };
          case 'docx':
          case 'doc':
            return { label: 'DOCX', bg: 'bg-blue-500/10', text: 'text-blue-500', border: 'border-blue-500/20' };
          case 'xlsx':
          case 'xls':
            return { label: 'XLSX', bg: 'bg-emerald-500/10', text: 'text-emerald-500', border: 'border-emerald-500/20' };
          case 'csv':
            return { label: 'CSV', bg: 'bg-teal-500/10', text: 'text-teal-500', border: 'border-teal-500/20' };
          case 'json':
            return { label: 'JSON', bg: 'bg-amber-500/10', text: 'text-amber-500', border: 'border-amber-500/20' };
          case 'txt':
            return { label: 'TXT', bg: 'bg-amber-500/10', text: 'text-amber-500', border: 'border-amber-500/20' };
          case 'zip':
            return { label: 'ZIP', bg: 'bg-purple-500/10', text: 'text-purple-500', border: 'border-purple-500/20' };
          case 'png':
          case 'jpg':
          case 'jpeg':
          case 'webp':
            return { label: 'IMG', bg: 'bg-sky-500/10', text: 'text-sky-500', border: 'border-sky-500/20' };
          default:
            return { label: (ext || 'FILE').toUpperCase(), bg: 'bg-surf2', text: 'text-muted', border: 'border-border' };
        }
      },

      /**
       * Upload all pending files using XMLHttpRequest to report live telemetry
       */
      async uploadAll() {
        const pendingItems = this.queue.filter(item => item.status === 'pending');
        if (!pendingItems.length) return;

        this.uploading = true;
        let successfulUploads = 0;

        for (const item of pendingItems) {
          item.status = 'uploading';
          item.progress = 0;
          item.loaded = 0;
          item.speed = '0 KB/s';
          item.eta = '--';
          item.error = '';

          try {
            await this._uploadSingleFile(item);
            item.status = 'success';
            item.progress = 100;
            successfulUploads++;
          } catch (err) {
            item.status = 'error';
            item.error = err && err.message ? err.message : 'Upload failed';
          }
        }

        this.uploading = false;
        if (successfulUploads > 0) {
          await this.loadHistory();
          if (window.AlDialog && typeof window.AlDialog.success === 'function') {
            window.AlDialog.success('Batch upload complete', `${successfulUploads} file(s) processed successfully.`);
          }
        }
      },

      /**
       * Upload single file via AlUpload.send with progress and telemetry calculation
       */
      async _uploadSingleFile(item) {
        const fd = new FormData();

        fd.append('files', item.file, item.name);
        if (this.commonMeta.exam_type) fd.append('exam_type', this.commonMeta.exam_type);
        if (this.commonMeta.subject) fd.append('subject', this.commonMeta.subject);
        if (this.commonMeta.year) fd.append('year', this.commonMeta.year);
        if (this.commonMeta.paper_label) fd.append('paper_label', this.commonMeta.paper_label);
        if (this.commonMeta.source_attribution) fd.append('source_attribution', this.commonMeta.source_attribution);
        if (this.commonMeta.national) fd.append('national', '1');
        if (this.commonMeta.rights_note) fd.append('rights_note', this.commonMeta.rights_note);

        let lastLoaded = 0;
        let lastTime = Date.now();
        const csrfToken = getCsrfToken();
        const headers = csrfToken ? { 'X-CSRFToken': csrfToken } : {};

        const onProgress = (pct, loaded, total) => {
          if (total > 0) {
            const now = Date.now();
            const timeDeltaSec = (now - lastTime) / 1000;

            item.loaded = loaded;
            item.total = total;
            item.progress = Math.min(99, Math.round((loaded / total) * 100));

            if (timeDeltaSec >= 0.25) {
              const bytesDelta = loaded - lastLoaded;
              const instantSpeed = bytesDelta / timeDeltaSec;
              item.speed = formatSpeed(instantSpeed);

              const remainingBytes = total - loaded;
              const remainingSec = instantSpeed > 0 ? remainingBytes / instantSpeed : 0;
              item.eta = formatEta(remainingSec);

              lastLoaded = loaded;
              lastTime = now;
            }
          }
        };

        let resp;
        if (window.AlUpload && typeof window.AlUpload.send === 'function') {
          resp = await window.AlUpload.send(API_BASE + 'papers/upload-batch/', fd, {
            method: 'POST',
            headers: headers,
            tray: false,
            onProgress: onProgress
          });
        } else if (typeof Auth !== 'undefined' && typeof Auth.apiFetch === 'function') {
          resp = await Auth.apiFetch(API_BASE + 'papers/upload-batch/', {
            method: 'POST',
            body: fd,
            headers: headers,
            onProgress: onProgress
          });
        } else {
          throw new Error('Upload engine unavailable');
        }

        if (!resp) {
          throw new Error('Session expired during upload');
        }
        if (resp.status === 499) {
          throw new Error('Upload aborted');
        }

        let respData = null;
        try { respData = await resp.json(); } catch (e) {}

        if (!resp.ok) {
          let errDetail = 'Upload failed (' + resp.status + ')';
          if (respData && respData.detail) errDetail = respData.detail;
          else if (respData && respData.error) errDetail = respData.error;
          throw new Error(errDetail);
        }

        if (respData && respData.errors && respData.errors.length) {
          const fileErr = respData.errors.find(err => err.filename === item.name) || respData.errors[0];
          const msg = fileErr.error === 'duplicate_paper' ? 'Duplicate paper already in exam bank' : (fileErr.error || 'Server rejected file');
          throw new Error(msg);
        }

        item.progress = 100;
        item.speed = 'Done';
        item.eta = '0s';
        return respData;
      },

      /**
       * Preview extraction candidate questions in-memory before committing
       */
      async previewExtraction(item) {
        if (!item || !item.file) return;
        this.stagedLoading = true;
        this.stagedModal = { item: item, questions: [], meta: {} };

        try {
          const fd = new FormData();
          fd.append('file', item.file, item.name);
          if (this.commonMeta.exam_type) fd.append('exam_type', this.commonMeta.exam_type);
          if (this.commonMeta.subject) fd.append('subject', this.commonMeta.subject);
          if (this.commonMeta.year) fd.append('year', this.commonMeta.year);

          const csrfHeaders = getCsrfToken() ? { 'X-CSRFToken': getCsrfToken() } : {};
          let resp;
          if (typeof Auth !== 'undefined' && typeof Auth.apiFetch === 'function') {
            resp = await Auth.apiFetch(API_BASE + 'papers/stage-preview/', {
              method: 'POST',
              body: fd,
              headers: csrfHeaders
            });
          } else if (window.AlUpload && typeof window.AlUpload.send === 'function') {
            resp = await window.AlUpload.send(API_BASE + 'papers/stage-preview/', fd, {
              method: 'POST',
              headers: csrfHeaders
            });
          } else {
            throw new Error('Upload engine unavailable');
          }

          if (!resp || !resp.ok) {
            const err = resp ? await resp.json().catch(() => ({})) : {};
            throw new Error(err.detail || err.error || 'Staging preview failed');
          }

          const data = await resp.json();
          item.stagedData = data;
          item.status = 'staged';

          const normalizedQuestions = (data.questions || []).map((q, idx) => {
            const rawOpts = q.options || [];
            const opts = rawOpts.map((o) => {
              if (typeof o === 'string') {
                return { text: o, is_correct: false };
              }
              return {
                text: o.text || '',
                is_correct: !!o.is_correct
              };
            });

            // If question has a correct_answer letter (e.g. 'A', 'B') but no option has is_correct
            const corr = String(q.correct_answer || '').trim().toUpperCase();
            if (corr.length === 1 && corr >= 'A' && corr <= 'F' && opts.length > 0) {
              const targetIdx = corr.charCodeAt(0) - 65;
              if (targetIdx >= 0 && targetIdx < opts.length && !opts.some(o => o.is_correct)) {
                opts[targetIdx].is_correct = true;
              }
            }

            return {
              temp_id: q.temp_id || ('q_' + (idx + 1) + '_' + Math.random().toString(36).substring(2, 9)),
              question_number: q.question_number || (idx + 1),
              stem: q.stem || '',
              question_type: q.question_type || (opts.length > 0 ? 'mcq' : 'essay'),
              options: opts,
              correct_answer: q.correct_answer || '',
              explanation: q.explanation || '',
              instructions: q.instructions || '',
              topic: q.topic || '',
              subtopic: q.subtopic || '',
              is_verified: true
            };
          });

          this.stagedModal = {
            item: item,
            filename: data.filename || item.name,
            ext: item.ext,
            paper_meta: data.paper_meta || {},
            questions_count: normalizedQuestions.length,
            questions: normalizedQuestions
          };
          this.stagedFilter = 'all';
        } catch (e) {
          if (window.AlDialog && typeof window.AlDialog.error === 'function') {
            window.AlDialog.error('Preview Extraction Error', e.message);
          } else {
            alert('Preview Extraction Error: ' + e.message);
          }
        } finally {
          this.stagedLoading = false;
        }
      },

      get stagedQuestions() {
        return (this.stagedModal && this.stagedModal.questions) ? this.stagedModal.questions : [];
      },

      get stagedMeta() {
        if (!this.stagedModal) return {};
        const meta = Object.assign({}, this.commonMeta, this.stagedModal.paper_meta || {});
        if (this.stagedModal.filename) {
          meta.filename = this.stagedModal.filename;
          meta.original_filename = this.stagedModal.filename;
        } else if (this.stagedModal.item && this.stagedModal.item.name) {
          meta.filename = this.stagedModal.item.name;
          meta.original_filename = this.stagedModal.item.name;
        }
        if (this.stagedModal.ext) {
          meta.file_ext = this.stagedModal.ext;
        } else if (this.stagedModal.item && this.stagedModal.item.ext) {
          meta.file_ext = this.stagedModal.item.ext;
        }
        return meta;
      },

      get totalQuestionsCount() {
        return this.stagedQuestions.length;
      },

      get mcqCount() {
        return this.stagedQuestions.filter(q => q.question_type === 'mcq' || (q.options && q.options.length > 0)).length;
      },

      get theoryCount() {
        return this.stagedQuestions.filter(q => q.question_type !== 'mcq' && (!q.options || q.options.length === 0)).length;
      },

      get optionErrorsCount() {
        return this.stagedQuestions.filter(q => {
          const isMcq = q.question_type === 'mcq' || (q.options && q.options.length > 0);
          if (!isMcq) return false;
          const opts = q.options || [];
          if (opts.length < 2) return true;
          return !opts.some(o => o.is_correct);
        }).length;
      },

      get validationWarnings() {
        const warnings = [];
        if (!this.stagedModal || !this.stagedQuestions.length) {
          warnings.push('No questions staged in document.');
          return warnings;
        }

        this.stagedQuestions.forEach((q, idx) => {
          const num = q.question_number || (idx + 1);
          if (!q.stem || !q.stem.trim()) {
            warnings.push(`Question #${num} has an empty question stem.`);
          }
          const isMcq = q.question_type === 'mcq' || (q.options && q.options.length > 0);
          if (isMcq) {
            const opts = q.options || [];
            if (opts.length < 2) {
              warnings.push(`Question #${num} requires at least 2 options.`);
            } else if (!opts.some(o => o.is_correct)) {
              warnings.push(`Question #${num} needs a correct option selected.`);
            }
          }
        });

        return warnings;
      },

      get canCommit() {
        return this.totalQuestionsCount > 0 && this.validationWarnings.length === 0 && !this.committing && !this.stagedSaving;
      },

      get filteredQuestions() {
        const list = this.stagedQuestions;
        if (this.stagedFilter === 'mcq') {
          return list.filter(q => q.question_type === 'mcq' || (q.options && q.options.length > 0));
        }
        if (this.stagedFilter === 'theory') {
          return list.filter(q => q.question_type !== 'mcq' && (!q.options || q.options.length === 0));
        }
        return list;
      },

      selectCorrectOption(q, optIndex) {
        if (!q || !q.options) return;
        q.options.forEach((opt, idx) => {
          opt.is_correct = (idx === optIndex);
        });
        q.correct_answer = String.fromCharCode(65 + optIndex);
      },

      addOption(q) {
        if (!q) return;
        if (!q.options) q.options = [];
        if (q.options.length >= 6) return;
        q.options.push({ text: '', is_correct: false });
      },

      removeOption(q, optIndex) {
        if (!q || !q.options) return;
        const wasCorrect = q.options[optIndex] && q.options[optIndex].is_correct;
        q.options.splice(optIndex, 1);
        if (wasCorrect && q.options.length > 0) {
          q.correct_answer = '';
        }
      },

      discardQuestion(item) {
        if (!this.stagedModal || !this.stagedModal.questions) return;
        const index = typeof item === 'number' ? item : this.stagedModal.questions.indexOf(item);
        if (index > -1) {
          this.stagedModal.questions.splice(index, 1);
          this.stagedModal.questions.forEach((q, i) => {
            q.question_number = i + 1;
          });
          this.stagedModal.questions_count = this.stagedModal.questions.length;
        }
      },

      discardAllStaged() {
        this.stagedModal = null;
        this.stagedFilter = 'all';
      },

      closeStagedModal() {
        this.stagedModal = null;
        this.stagedFilter = 'all';
      },

      /**
       * Commit staged extraction candidates to database
       */
      async commitStaged() {
        if (!this.stagedModal || !this.stagedModal.item) return;
        if (!this.canCommit) return;
        this.committing = true;
        this.stagedSaving = true;

        try {
          const payload = {
            paper_meta: this.stagedMeta,
            questions: this.stagedQuestions
          };

          const resp = await fetch(API_BASE + 'papers/commit-staged/', {
            method: 'POST',
            headers: Object.assign(
              { 'Content-Type': 'application/json' },
              getCsrfToken() ? { 'X-CSRFToken': getCsrfToken() } : {},
              getAuthToken() ? { 'Authorization': 'Bearer ' + getAuthToken() } : {}
            ),
            body: JSON.stringify(payload)
          });

          if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            throw new Error(err.detail || err.error || 'Failed to commit staged questions');
          }

          const result = await resp.json();
          if (this.stagedModal.item) {
            this.stagedModal.item.status = 'done';
          }
          this.stagedModal = null;
          await this.loadHistory();

          // Dispatch event to refresh overview counts in main app
          window.dispatchEvent(new CustomEvent('exambank:reload-overview'));
          if (window.examBankApp && typeof window.examBankApp.loadOverview === 'function') {
            window.examBankApp.loadOverview();
          }

          if (window.AlDialog && typeof window.AlDialog.success === 'function') {
            window.AlDialog.success('Extraction Saved', `Committed ${result.created_questions || 0} questions to exam bank.`);
          }
        } catch (e) {
          if (window.AlDialog && typeof window.AlDialog.error === 'function') {
            window.AlDialog.error('Save Error', e.message);
          } else {
            alert('Save Error: ' + e.message);
          }
        } finally {
          this.committing = false;
          this.stagedSaving = false;
        }
      },

      /**
       * Fetch recent upload history from API
       */
      async loadHistory() {
        this.historyLoading = true;
        try {
          const resp = await fetch(API_BASE + 'papers/history/', {
            headers: Object.assign(
              getCsrfToken() ? { 'X-CSRFToken': getCsrfToken() } : {},
              getAuthToken() ? { 'Authorization': 'Bearer ' + getAuthToken() } : {}
            )
          });
          if (resp.ok) {
            this.history = await resp.json();
          }
        } catch (e) {
          console.warn('Could not load upload history:', e);
        } finally {
          this.historyLoading = false;
        }
      },

      /**
       * Download updated standard question templates with rich metadata and sample items
       */
      downloadSample(format) {
        const fmt = format === 'excel' ? 'xlsx' : (format || 'csv');
        window.location.href = `${API_BASE}templates/download/?format=${fmt}`;
      },

      _triggerDownload(blob, filename) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
      },

      formatBytes,
      formatSpeed,
      formatEta
    };
  }

  // Register globally for Alpine.js
  window.uploadStation = uploadStation;
  window.UploadStation = {
    formatBytes,
    formatSpeed,
    formatEta
  };
})();
