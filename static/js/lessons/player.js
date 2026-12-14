/* ════════════════════════════════════════════════════════════════
   PassMark Online — Lesson Workspace player
   Components: lessonPlayer (shell), videoCtl (media controls),
   notesPanel, discussionPanel, pdfReader, epubReader,
   docReader, slidesReader, quizPlayer, assignmentPlayer.
   The lesson AI chat is the unified global window (window.AlAiTutor / AlAi),
   opened via lessonPlayer.askAI() with window.__lessonCtx as context.
   Cross-component plumbing:
     window.__lesson / window.__cues / window.__lessonCtx — set by lessonPlayer
     window.LessonMedia — registered media element (seek/time)
     window events: 'lesson-time' {detail: seconds}, 'disc-count' {detail: n}
════════════════════════════════════════════════════════════════ */

window.LessonMedia = {
  el: null,
  seek(t) {
    if (!this.el) return;
    this.el.currentTime = Math.max(0, t);
    try { this.el.play(); } catch {}
  },
  time() { return this.el ? (this.el.currentTime || 0) : 0; },
};

/* ── Transcript helpers ─────────────────────────────────────── */

// Lesson text, summaries and assignment instructions are teacher-authored
// markdown, and marked passes raw HTML through: sanitise before innerHTML.
function safeMd(md) {
  const html = marked.parse(md || '');
  if (window.DOMPurify && typeof DOMPurify.sanitize === 'function') {
    return DOMPurify.sanitize(html, { ADD_ATTR: ['target'] });
  }
  const div = document.createElement('div'); div.textContent = md || ''; return div.innerHTML;
}

function tsToSeconds(ts) {
  const p = ts.replace(',', '.').split(':').map(parseFloat);
  if (p.some(isNaN)) return null;
  if (p.length === 3) return p[0] * 3600 + p[1] * 60 + p[2];
  if (p.length === 2) return p[0] * 60 + p[1];
  return null;
}

function parseTranscript(text) {
  if (!text || !text.trim()) return null;
  const cues = [];
  if (/-->/.test(text)) {
    // WebVTT / SRT style blocks
    const blocks = text.replace(/^WEBVTT.*$/m, '').split(/\r?\n\s*\r?\n/);
    for (const b of blocks) {
      const lines = b.trim().split(/\r?\n/);
      const idx = lines.findIndex(l => l.includes('-->'));
      if (idx === -1) continue;
      const [a, z] = lines[idx].split('-->').map(s => s.trim().split(' ')[0]);
      const t = tsToSeconds(a);
      if (t === null) continue;
      const txt = lines.slice(idx + 1).join(' ').trim();
      if (txt) cues.push({ t, end: tsToSeconds(z), text: txt });
    }
  } else {
    // plain "[hh:]mm:ss text" lines
    for (const line of text.split(/\r?\n/)) {
      const m = line.match(/^\s*\[?((?:\d{1,2}:)?\d{1,2}:\d{2})\]?\s+(.+)$/);
      if (m && m[2].trim()) cues.push({ t: tsToSeconds(m[1]), end: null, text: m[2].trim() });
    }
  }
  const ok = cues.filter(c => c.t !== null);
  ok.sort((a, b) => a.t - b.t);
  return ok.length ? ok : null;
}

function buildVtt(cues) {
  const ts = (s) => {
    const h = String(Math.floor(s / 3600)).padStart(2, '0');
    const m = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
    const sec = (s % 60).toFixed(3).padStart(6, '0');
    return `${h}:${m}:${sec}`;
  };
  let out = 'WEBVTT\n\n';
  cues.forEach((c, i) => {
    const end = (c.end != null) ? c.end : (cues[i + 1] ? cues[i + 1].t : c.t + 5);
    out += `${ts(c.t)} --> ${ts(end)}\n${c.text}\n\n`;
  });
  return out;
}

function fmtTime(s) {
  s = Math.max(0, Math.floor(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(sec).padStart(2, '0');
}

function downloadBlob(name, text, mime) {
  const url = URL.createObjectURL(new Blob([text], { type: mime || 'text/plain' }));
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/* Download a latin1 (1 char == 1 byte) string as raw bytes — used for PDF
   where the file's byte offsets must match the string indices exactly. */
function downloadBytes(name, str, mime) {
  const bytes = new Uint8Array(str.length);
  for (let i = 0; i < str.length; i++) bytes[i] = str.charCodeAt(i) & 0xff;
  const url = URL.createObjectURL(new Blob([bytes], { type: mime || 'application/octet-stream' }));
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/* Build a minimal, valid multi-page PDF (Helvetica) from plain text — no
   external library. Everything stays in the latin1 range so xref byte
   offsets equal string indices. */
function buildTranscriptPdf(title, body) {
  const toL1 = (s) => (s || '').replace(/[^\x09\x0A\x0D\x20-\xFF]/g, '?');
  const esc = (s) => s.replace(/\\/g, '\\\\').replace(/\(/g, '\\(').replace(/\)/g, '\\)');
  const wrap = (s, max) => {
    const out = [];
    for (const word of s.split(/\s+/)) {
      let w = word;
      if (!out.length) { out.push(w); continue; }
      const last = out[out.length - 1];
      if (last === '' ) { out[out.length - 1] = w; }
      else if ((last + ' ' + w).length <= max) out[out.length - 1] = last + ' ' + w;
      else out.push(w);
      while (out[out.length - 1].length > max) {
        const cur = out[out.length - 1];
        out[out.length - 1] = cur.slice(0, max);
        out.push(cur.slice(max));
      }
    }
    return out.length ? out : [''];
  };

  const MAX = 92, PER_PAGE = 52, FS = 11, LEAD = 14, TOP = 752, LEFT = 50;
  const lines = [toL1(title || 'Transcript'), ''];
  toL1(body || '').replace(/\r\n/g, '\n').split('\n').forEach((raw) => {
    wrap(raw, MAX).forEach((l) => lines.push(l));
  });

  const pages = [];
  for (let i = 0; i < lines.length; i += PER_PAGE) pages.push(lines.slice(i, i + PER_PAGE));
  if (!pages.length) pages.push(['']);

  const objs = [];                       // objs[n] = body of object n
  objs[1] = '<< /Type /Catalog /Pages 2 0 R >>';
  objs[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>';
  const kids = [];
  pages.forEach((pg, p) => {
    const contentNum = 4 + p * 2, pageNum = 5 + p * 2;
    kids.push(pageNum + ' 0 R');
    let stream = `BT /F1 ${FS} Tf ${LEAD} TL ${LEFT} ${TOP} Td\n`;
    pg.forEach((ln) => { stream += `(${esc(ln)}) Tj T*\n`; });
    stream += 'ET';
    objs[contentNum] = `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`;
    objs[pageNum] = `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] ` +
                    `/Resources << /Font << /F1 3 0 R >> >> /Contents ${contentNum} 0 R >>`;
  });
  objs[2] = `<< /Type /Pages /Kids [${kids.join(' ')}] /Count ${pages.length} >>`;

  const total = 3 + pages.length * 2;
  let pdf = '%PDF-1.4\n';
  const offsets = [];
  for (let n = 1; n <= total; n++) {
    offsets[n] = pdf.length;
    pdf += `${n} 0 obj\n${objs[n]}\nendobj\n`;
  }
  const xref = pdf.length;
  pdf += `xref\n0 ${total + 1}\n0000000000 65535 f \n`;
  for (let n = 1; n <= total; n++) pdf += String(offsets[n]).padStart(10, '0') + ' 00000 n \n';
  pdf += `trailer\n<< /Size ${total + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  return pdf;
}

/* ── Lesson JSON cache (SPA navigation + adjacent prefetch) ──────
   Kept outside Alpine state, like _pdfDoc: plain Map, no reactivity. */
const LESSON_CACHE_MAX = 8;
const LESSON_CACHE_TTL = 5 * 60 * 1000;
const _lessonCache = new Map();

function cacheLesson(id, data) {
  _lessonCache.delete(id);
  _lessonCache.set(id, { data, at: Date.now() });
  if (_lessonCache.size > LESSON_CACHE_MAX)
    _lessonCache.delete(_lessonCache.keys().next().value);
}

const LESSON_LOCK_TYPES = ['EnrollmentRequired', 'PaymentRequired', 'EnrollmentPending',
  'IdentityRequired', 'AdmissionInfoRequired', 'AdmissionRejected'];

async function fetchLessonData(id) {
  const hit = _lessonCache.get(id);
  if (hit && Date.now() - hit.at < LESSON_CACHE_TTL) return hit.data;
  let data;
  try {
    const r = await Auth.apiFetch('/api/v1/lessons/' + id + '/');
    // Paid course, not enrolled / not yet paid (apps/finance/access.py): a
    // definite answer from the server, so never fall back to an offline copy
    // and never cache it.
    if (r && r.status === 403) {
      const d = await r.json().catch(() => ({}));
      if (LESSON_LOCK_TYPES.indexOf(d.error_type) !== -1) return { __locked: d };
    }
    if (!r || !r.ok) throw new Error('network');
    data = await r.json();
  } catch (e) {
    // Offline / server error → fall back to a downloaded copy in IndexedDB.
    const rec = window.AlOffline ? await window.AlOffline.getLesson(id) : null;
    if (rec && rec.lesson) {
      data = rec.lesson;
      if (rec.progress) data.my_progress = Object.assign({}, data.my_progress, rec.progress);
      data.__offline = true;
    } else {
      return null;   // caller renders the "Not available offline" stage
    }
  }
  cacheLesson(id, data);
  return data;
}

/* ── Offline download manager (per lesson) ────────────────────────── */
async function resolveDownloadVideoUrl(lessonId, lessonData) {
  if (!lessonData.video_file && !lessonData.video_url) return { url: null, tier: null, size: null };
  let variants = [];
  try {
    const r = await Auth.apiFetch('/api/v1/lessons/' + lessonId + '/variants/');
    variants = (r && r.ok) ? await r.json() : [];
  } catch { variants = []; }

  const available = variants.filter((v) => v.status === 'ready').map((v) => v.tier);
  const hasTranscript = !!((lessonData.transcript || '').trim());
  const requested = window.AlNetwork ? window.AlNetwork.effectiveTier() : 'sd';
  const tier = window.AlDeliveryPolicy
    ? window.AlDeliveryPolicy.selectTier(available, requested, hasTranscript)
    : null;

  if (tier !== 'text' && tier !== null) {
    const match = variants.find((v) => v.tier === tier && v.status === 'ready');
    if (match) return { url: match.file, tier, size: match.file_size };
  }
  // No ready ContentVariant row for the resolved tier (including the
  // 'text'/null case) — we already confirmed a real video exists at the
  // top of this function, so fall back to caching the original source
  // rather than caching no video at all.
  return { url: lessonData.video_url || lessonData.video_file, tier: 'source', size: null };
}

function lessonMediaUrls(data) {
  // Non-video media (unaffected by the bandwidth ladder in Slice 1).
  const keys = ['audio_file', 'pdf_file', 'epub_file', 'doc_file', 'slides_file', 'attachment'];
  const urls = [];
  for (const k of keys) if (data[k]) urls.push(data[k]);
  return urls;
}

async function downloadLessonOffline(id, onProgress) {
  const AlOffline = window.AlOffline;
  const r = await Auth.apiFetch('/api/v1/lessons/' + id + '/');
  if (!r || !r.ok) throw new Error('lesson fetch failed');
  const data = await r.json();
  const nonVideo = lessonMediaUrls(data);
  const videoInfo = (data.content_type === 'video')
    ? await resolveDownloadVideoUrl(id, data)
    : { url: null, tier: null, size: null };
  const pageUrl = '/lessons/' + id + '/';

  await AlOffline.putLesson({
    id, lesson: data, progress: (data.my_progress || {}),
    manifest: {
      media_urls: nonVideo, video_url: videoInfo.url, tier: videoInfo.tier,
      total_bytes: 0, downloaded_at: new Date().toISOString(),
      course_slug: data.course_slug, title: data.title,
      content_type: data.content_type, status: 'partial',
    },
  });

  const all = nonVideo.concat(videoInfo.url ? [videoInfo.url] : []).concat([pageUrl]);
  let done = 0;
  for (const url of all) {
    try { await AlOffline.cacheMedia([url]); }
    catch (e) {
      try { await AlOffline.cacheMedia([url]); }          // one retry
      catch (e2) { if (onProgress) onProgress(done, all.length, 'partial'); throw e2; }
    }
    done += 1;
    if (onProgress) onProgress(done, all.length, 'downloading');
  }

  const est = await AlOffline.estimate();
  const rec = await AlOffline.getLesson(id);
  rec.manifest.status = 'complete';
  rec.manifest.total_bytes = est.usage || 0;
  await AlOffline.putLesson(rec);
  await AlOffline.requestPersist();
  if (onProgress) onProgress(all.length, all.length, 'complete');
}

async function deleteLessonOffline(id) {
  const rec = await window.AlOffline.getLesson(id);
  if (rec && rec.manifest) {
    const urls = (rec.manifest.media_urls || []).concat(
      rec.manifest.video_url ? [rec.manifest.video_url] : []
    ).concat(['/lessons/' + id + '/']);
    await window.AlOffline.deleteMedia(urls);
  }
  await window.AlOffline.deleteLesson(id);
}

/* ════════════════════════════════════════════════════════════════
   Main shell
════════════════════════════════════════════════════════════════ */
function lessonPlayer() {
  return {
    lessonId: null, lesson: {}, modules: [],
    courseProgress: 0, loading: true,
    completing: false, copied: false, rawCode: '',
    navOpen: window.innerWidth > 900,
    navSlim: localStorage.getItem('lesson_nav_slim') === '1',
    theaterMode: false,

    /* reader layout & typography controls */
    textFrameSize: localStorage.getItem('al_lesson_frame_size') || 'standard',
    textFontSize: parseInt(localStorage.getItem('al_lesson_font_size') || '100', 10),
    codeWrap: localStorage.getItem('al_lesson_code_wrap') === '1',
    /* text card page colour: 'auto' follows the app theme, or 'light' / 'dark' */
    textPageTheme: (() => {
      try {
        const v = localStorage.getItem(Auth.userKey('al-lesson-page-theme'));
        return (v === 'light' || v === 'dark') ? v : 'auto';
      } catch { return 'auto'; }
    })(),
    textFocusMode: false,
    textWordCount: 0,

    /* workspace state */
    activeTab: 'overview',
    cues: null,            // parsed transcript [{t, end, text}] or null
    showTranscript: true,  // side-by-side transcript panel visible (user toggle)
    showDownloads: false,  // downloads tray hidden until clicked open
    tSearch: '',
    activeCueIdx: -1,
    autoScrollCues: true,
    mediaTime: 0,
    discussionCount: 0,
    summaryOpen: true,

    /* SPA navigation state */
    wsKey: 1,              // keys the workspace subtree; bump = full remount
    swapping: false,       // fade transition in progress
    swapSlow: false,       // fetch exceeded 250ms — show load bar
    navError: '',
    _navSeq: 0,
    _seekSeq: 0,

    /* course search (sidebar panel) */
    searchOpen: false, sQuery: '', sResults: null, sLoading: false,
    _sDebounce: null, _sAbort: null,

    /* offline download state */
    dl: { state: 'idle', done: 0, total: 0 },   // idle|downloading|complete|partial
    downloadedIds: {},
    offlineUnavailable: false,
    outlineTitle: '',
    locked: null,          // {error_type, detail, course_slug} when a paid lesson is locked

    async init() {
      // Set course-review flag early (before fetchLesson) so flashcardsPanel.init()
      // can read it when Alpine mounts child components during renderContent().
      const _sp0 = new URLSearchParams(window.location.search);
      if (_sp0.get('review') === 'course') window.__fcCourseReview = true;

      const parts = window.location.pathname.split('/').filter(Boolean);
      this.lessonId = parts[parts.length - 1] || parts[parts.length - 2];
      await this.fetchLesson();
      if (this.lesson.course_slug || (this.locked && this.locked.course_slug)) await this.fetchOutline();
      // Inject the text/code body into the (still display:none) workspace BEFORE
      // revealing it, so the media stage paints at its final height instead of
      // growing from empty and shoving the tabs down (eliminates the ~0.145 CLS).
      // The x-for workspace subtree is already in the DOM while loading=true, so
      // getElementById targets resolve even though the panel is hidden.
      this.$nextTick(() => {
        this.renderContent();
        this.loading = false;
      });

      window.addEventListener('lesson-time', (e) => this.onMediaTime(e.detail));
      window.addEventListener('disc-count', (e) => { this.discussionCount = e.detail; });
      window.addEventListener('open-transcript-tab', () => { this.activeTab = 'transcript'; });
      this._onTheaterToggle = (e) => {
        const isTheater = e.detail && e.detail.theater;
        if (isTheater) {
          this._savedNavOpen = this.navOpen;
          this.navOpen = false;
        } else if (this._savedNavOpen !== undefined) {
          this.navOpen = this._savedNavOpen;
        }
      };
      window.addEventListener('al:theater-toggle', this._onTheaterToggle);

      // SPA navigation: history, keyboard, adjacent prefetch
      history.replaceState({ lessonId: this.lessonId }, '', window.location.pathname);
      if (this.lesson.title) document.title = this.lesson.title + ' — PassMark Online';
      window.addEventListener('popstate', (e) => {
        const id = (e.state && e.state.lessonId) ||
          window.location.pathname.split('/').filter(Boolean).pop();
        if (id && id !== this.lessonId) this.navigateTo(id, { push: false });
      });
      document.addEventListener('keydown', (e) => this.onNavKey(e));
      this.prefetchAdjacent();
      // Deep-link seek (?t=SECONDS) from course-page search results
      const t0 = parseInt(new URLSearchParams(window.location.search).get('t') || '', 10);
      if (!isNaN(t0) && t0 >= 0 && ['video', 'audio'].includes(this.lesson.content_type))
        this._applySeek(t0);
      // Deep links from course/dashboard: open a specific tab, optionally course-wide review.
      const _sp = new URLSearchParams(window.location.search);
      const _tab = _sp.get('tab');
      if (_tab && this.tabs().some(t => t.id === _tab)) this.activeTab = _tab;
      if (_sp.get('review') === 'course')
        window.__fcCourseReview = this.lesson.course_slug || true;
      // Ctrl+K palette action opens the sidebar search panel
      window.addEventListener('open-course-search', () => this.openSearch());

      // Offline download state
      if (window.AlOffline) {
        this.initDownloadState();
        this.refreshDownloadedSet();
      }
    },

    /* ── offline download controls ── */
    async initDownloadState() {
      try { this.dl.state = (await window.AlOffline.isDownloaded(this.lessonId)) ? 'complete' : 'idle'; }
      catch { this.dl.state = 'idle'; }
    },
    async refreshDownloadedSet() {
      try {
        const all = await window.AlOffline.allLessons();
        const map = {};
        all.forEach((r) => { if (r.manifest && r.manifest.status === 'complete') map[r.id] = true; });
        this.downloadedIds = map;
      } catch { this.downloadedIds = {}; }
    },
    isOffline() { return !navigator.onLine; },
    async downloadThisLesson() {
      if ((window.__lesson || {}).is_downloadable === false) {
        this.$dispatch('al:toast', { message: 'This lesson is not downloadable.' }); return;
      }
      if ((window.__lesson || {}).content_type === 'video') {
        const info = await resolveDownloadVideoUrl(this.lessonId, window.__lesson);
        if (info.tier && info.tier !== 'text') {
          const label = info.tier === 'source' ? 'original quality' : info.tier.toUpperCase();
          const sizeMb = info.size ? Math.round(info.size / (1024 * 1024)) : null;
          this.$dispatch('al:toast', {
            msg: sizeMb ? `Downloading video (${label}, ~${sizeMb}MB)...` : `Downloading video (${label})...`,
          });
        }
      }
      this.dl.state = 'downloading';
      try {
        await downloadLessonOffline(this.lessonId, (d, t, st) => {
          this.dl.done = d; this.dl.total = t;
          this.dl.state = st === 'complete' ? 'complete' : 'downloading';
        });
        await this.refreshDownloadedSet();
        this.$dispatch('al:toast', { message: 'Downloaded for offline use.' });
      } catch (e) {
        this.dl.state = 'partial';
        this.$dispatch('al:toast', { message: 'Download incomplete — tap Retry.', type: 'error' });
      }
    },
    async removeThisDownload() {
      await deleteLessonOffline(this.lessonId);
      this.dl.state = 'idle';
      await this.refreshDownloadedSet();
      this.$dispatch('al:toast', { message: 'Download removed.' });
    },

    async fetchLesson() {
      try {
        const data = await fetchLessonData(this.lessonId);
        if (data && data.__locked) this.locked = data.__locked;
        else if (data) this._setLessonGlobals(data);
      } catch {}
    },

    // Globals must exist before Alpine instantiates child components,
    // so set them in the same synchronous block as the lesson assignment.
    _setLessonGlobals(data) {
      this.cues = parseTranscript(data.transcript || '');
      window.__lesson = data;
      window.__cues = this.cues;
      window.__lessonCtx = {
        course: data.course_title || '',
        module: data.module_title || '',
        title: data.title || '',
        excerpt: ((data.transcript || data.content || '')).slice(0, 1500),
      };
      this.lesson = data;
    },

    /* ── SPA navigation ── */
    goPrev() { if (this.lesson.prev_lesson) this.navigateTo(this.lesson.prev_lesson.id); },
    goNext() { if (this.lesson.next_lesson) this.navigateTo(this.lesson.next_lesson.id); },

    async navigateTo(id, opts = {}) {
      if (!id || id === this.lessonId) return;
      if (this.textFocusMode) this.exitTextFocus();
      const seq = ++this._navSeq;
      this._seekSeq++;               // cancel any outstanding seek retries

      // Persist playback position client-side so an immediate return resumes,
      // then let the media player save to the server and tear down.
      this._snapshotProgress();
      window.dispatchEvent(new CustomEvent('lesson-swap'));

      this.swapping = true;
      this.navError = '';
      const slowTimer = setTimeout(() => { if (seq === this._navSeq) this.swapSlow = true; }, 250);
      const minFade = new Promise((res) => setTimeout(res, 160));
      let data = null;
      try { data = await fetchLessonData(id); } catch {}
      await minFade;
      clearTimeout(slowTimer);
      if (seq !== this._navSeq) return;   // superseded by a newer navigation

      if (data && data.__locked) {
        this.swapping = false; this.swapSlow = false;
        this.lessonId = id;
        this.locked = data.__locked;
        if (opts.push !== false)
          history.pushState({ lessonId: id }, '', '/lessons/' + id + '/');
        return;
      }
      if (!data) {
        this.swapping = false; this.swapSlow = false;
        if (!navigator.onLine) {
          this.lessonId = id;
          this.offlineUnavailable = true;
          this.wsKey++;
          if (opts.push !== false)
            history.pushState({ lessonId: id }, '', '/lessons/' + id + '/');
          return;
        }
        this.navError = 'Could not load lesson — check your connection.';
        setTimeout(() => { if (seq === this._navSeq) this.navError = ''; }, 4000);
        return;
      }

      this.offlineUnavailable = false;
      this.locked = null;
      this.lessonId = id;
      this._setLessonGlobals(data);

      // Reset per-lesson workspace state and remount the subtree
      this.activeTab = 'overview';
      this.tSearch = ''; this.activeCueIdx = -1; this.mediaTime = 0;
      this.discussionCount = 0; this.rawCode = ''; this.copied = false;
      this.summaryOpen = true; this.completing = false;
      this.wsKey++;

      for (const m of this.modules)
        if ((m.lessons || []).some((l) => l.id === id)) m._open = true;
      if (window.innerWidth <= 900) this.navOpen = false;

      if (opts.push !== false)
        history.pushState({ lessonId: id }, '', '/lessons/' + id + '/');
      document.title = (data.title || 'Lesson') + ' — PassMark Online';

      const main = document.querySelector('.lp-main');
      if (main) main.scrollTop = 0;

      this.$nextTick(() => {
        this.renderContent();
        this.swapping = false; this.swapSlow = false;
      });
      window.dispatchEvent(new CustomEvent('lesson-changed'));
      if (opts.seekTo != null) this._applySeek(opts.seekTo);
      this.prefetchAdjacent();
      if (window.AlOffline) { this.initDownloadState(); this.refreshDownloadedSet(); }
    },

    _snapshotProgress() {
      const el = window.LessonMedia.el;
      const hit = _lessonCache.get(this.lessonId);
      if (!el || !hit || !document.body.contains(el)) return;
      hit.data.my_progress = hit.data.my_progress || {};
      hit.data.my_progress.video_current_time = Math.floor(el.currentTime || 0);
      hit.at = Date.now();   // keep the snapshot alive past the TTL
    },

    prefetchAdjacent() {
      setTimeout(() => {
        for (const adj of [this.lesson.next_lesson, this.lesson.prev_lesson]) {
          if (adj && adj.id && !_lessonCache.has(adj.id))
            fetchLessonData(adj.id).catch(() => {});
        }
      }, 600);
    },

    onNavKey(e) {
      if (e.key === 'Escape' && this.textFocusMode) {
        this.exitTextFocus();
        return;
      }
      if (window.__flashcardReview) return;
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || e.target.isContentEditable) return;
      if (e.ctrlKey || e.metaKey) return;
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      // Plain arrows keep their seek behavior while a media player is mounted
      // (and page the book while an EPUB reader is mounted);
      // Alt+Arrow always navigates between lessons.
      const mediaActive = window.LessonMedia.el && document.body.contains(window.LessonMedia.el);
      if (!e.altKey && (mediaActive || window.__epubActive || window.__slidesActive)) return;
      e.preventDefault();
      if (e.key === 'ArrowLeft') this.goPrev(); else this.goNext();
    },

    /* ── Course search ── */
    openSearch() {
      this.searchOpen = true;
      this.navOpen = true;
      this.$nextTick(() => {
        const el = document.getElementById('lpn-search-input');
        if (el) el.focus();
      });
    },
    closeSearch() {
      this.searchOpen = false; this.sQuery = ''; this.sResults = null;
      this.sLoading = false;
      if (this._sAbort) this._sAbort.abort();
    },
    onSearchInput() {
      clearTimeout(this._sDebounce);
      const q = this.sQuery.trim();
      if (q.length < 2) { this.sResults = null; this.sLoading = false; return; }
      this._sDebounce = setTimeout(() => this.runSearch(q), 300);
    },
    async runSearch(q) {
      if (!this.lesson.course_slug) return;
      if (!navigator.onLine) { this.sResults = { offline: true, results: [] }; return; }
      if (this._sAbort) this._sAbort.abort();
      this._sAbort = new AbortController();
      this.sLoading = true;
      try {
        const r = await Auth.apiFetch(
          '/api/v1/courses/' + this.lesson.course_slug + '/search/?q=' + encodeURIComponent(q),
          { signal: this._sAbort.signal });
        this.sResults = (r && r.ok) ? await r.json() : { results: [], error: true };
      } catch (e) {
        if (e.name === 'AbortError') return; // superseded by debounce or closeSearch (which already reset sLoading)
        this.sResults = { results: [], error: true };
      }
      this.sLoading = false;
    },
    gotoResult(res) {
      const seekTo = res.timestamp_seconds != null ? res.timestamp_seconds : null;
      if (res.lesson_id === this.lessonId) {
        if (seekTo != null) this._applySeek(seekTo);
      } else {
        this.navigateTo(res.lesson_id, seekTo != null ? { seekTo } : {});
      }
      if (window.innerWidth <= 900) this.navOpen = false;
    },
    // Media mounts async after a lesson swap — retry until the player exists.
    // _seekSeq cancels outstanding retries when a newer navigation/seek starts.
    _applySeek(t) {
      const seq = ++this._seekSeq;
      const attempt = (tries) => {
        if (seq !== this._seekSeq) return;   // superseded
        const el = window.LessonMedia.el;
        if (el && document.body.contains(el)) { window.LessonMedia.seek(t); return; }
        if (tries < 25) setTimeout(() => attempt(tries + 1), 200);
      };
      attempt(0);
    },

    async fetchOutline() {
      try {
        // A locked lesson has no payload, but the outline (titles only) still
        // shows the learner what the course contains.
        const slug = this.lesson.course_slug || (this.locked && this.locked.course_slug);
        const r = await Auth.apiFetch('/api/v1/courses/' + slug + '/');
        if (r && r.ok) {
          const d = await r.json();
          this.outlineTitle = d.title || '';
          this.modules = (d.modules || []).map(m => ({
            ...m,
            _open: m.lessons && m.lessons.some(l => l.id === this.lessonId),
          }));
          if (d.my_progress) this.courseProgress = Math.round(d.my_progress.percentage || 0);
        }
      } catch {}
    },

    /* ── Tabs ── */
    tabs() {
      const t = [{ id: 'overview', label: 'Overview' }];
      // For video lessons the transcript is shown side-by-side with the player,
      // so it no longer needs its own tab. Audio/other types keep the tab.
      if ((this.cues || (this.lesson.transcript || '').trim()) && !this.transcriptSideBySide())
        t.push({ id: 'transcript', label: 'Transcript' });
      t.push({ id: 'notes', label: 'Notes' });
      t.push({ id: 'flashcards', label: 'Flashcards' });
      t.push({ id: 'discussion', label: 'Discussion' });
      t.push({ id: 'resources', label: 'Resources' });
      return t;
    },

    /* ── Transcript ── */
    // Video AND audio lessons render the transcript beside the player
    // (Coursera-style) rather than in a separate tab. Any transcript counts:
    // timestamped transcripts get clickable, auto-scrolling cue rows; plain
    // transcripts get a read-only scrolling panel in the same position.
    transcriptSideBySide() {
      return ['video', 'audio'].includes(this.lesson.content_type)
        && !!(this.cues || (this.lesson.transcript || '').trim());
    },

    // Escaped + search-highlighted transcript for the plain (no-timestamp)
    // side panel. `white-space:pre-wrap` on `.trs-raw` preserves line breaks.
    transcriptRawHtml() {
      const raw = (this.lesson.transcript || '').trim();
      return raw ? this.cueHtml(raw) : '';
    },

    filteredCues() {
      if (!this.cues) return [];
      const q = this.tSearch.trim().toLowerCase();
      if (!q) return this.cues.map((c, i) => ({ ...c, i }));
      return this.cues.map((c, i) => ({ ...c, i })).filter(c => c.text.toLowerCase().includes(q));
    },

    cueHtml(text) {
      const q = this.tSearch.trim();
      const esc = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
      if (!q) return esc;
      try {
        const re = new RegExp('(' + q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'ig');
        return esc.replace(re, '<mark class="tr-mark">$1</mark>');
      } catch { return esc; }
    },

    onMediaTime(t) {
      this.mediaTime = t;
      if (!this.cues) return;
      let idx = -1;
      for (let i = 0; i < this.cues.length; i++) {
        if (this.cues[i].t <= t) idx = i; else break;
      }
      if (idx !== this.activeCueIdx) {
        this.activeCueIdx = idx;
        if (!this.autoScrollCues || this.tSearch) return;
        this.$nextTick(() => {
          // Side-by-side panel (video) uses 'scue-' ids; the tab list uses 'cue-'.
          let el = null;
          if (this.transcriptSideBySide()) el = document.getElementById('scue-' + idx);
          else if (this.activeTab === 'transcript') el = document.getElementById('cue-' + idx);
          if (el) this._scrollCueIntoView(el);
        });
      }
    },

    // Center the active cue within its own scroll container without scrolling the page.
    _scrollCueIntoView(el) {
      const box = el.closest('.vstage-tr-body, .tr-list');
      if (!box) { el.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); return; }
      const top = el.offsetTop - box.offsetTop - box.clientHeight / 2 + el.clientHeight / 2;
      box.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
    },

    seekTo(t) { window.LessonMedia.seek(t); },
    fmt(t) { return fmtTime(t); },

    downloadTranscriptTxt() {
      downloadBlob((this.lesson.slug || 'transcript') + '.txt', this.lesson.transcript || '');
    },
    downloadTranscriptVtt() {
      if (!this.cues) return;
      downloadBlob((this.lesson.slug || 'transcript') + '.vtt', buildVtt(this.cues), 'text/vtt');
    },
    downloadTranscriptPdf() {
      const body = (this.lesson.transcript || '').trim();
      if (!body) return;
      const pdf = buildTranscriptPdf(this.lesson.title || 'Transcript', body);
      downloadBytes((this.lesson.slug || 'transcript') + '.pdf', pdf, 'application/pdf');
    },
    toggleTranscript() { this.showTranscript = !this.showTranscript; },

    /* ── Overview ── */
    summaryHtml() { try { return safeMd(this.lesson.summary || ''); } catch { const d = document.createElement('div'); d.textContent = this.lesson.summary || ''; return d.innerHTML; } },
    hasSummary() {
      return (this.lesson.summary || '').trim() ||
             (this.lesson.key_takeaways || []).length ||
             (this.lesson.learning_objectives || []).length;
    },

    aiChips() {
      return ['Summarize this lecture', 'Explain this again simply',
              'Give me a practical example', 'Quiz me on this topic'];
    },
    // Open the unified global AI Tutor window and ask, carrying this lesson as
    // context (the shared engine injects the lesson prefix on the first turn).
    askAI(q) {
      if (window.AlAiTutor) AlAiTutor.open();
      if (window.AlAi) AlAi.send(q, { withLesson: true });
    },

    /* ── Resources ── */
    resourceList() {
      const L = this.lesson, out = [];
      if (L.video_file) out.push({ icon: '🎬', label: 'Video lecture', url: L.video_file, dl: true });
      else if (L.video_url) out.push({ icon: '🎬', label: 'Video (external link)', url: L.video_url, dl: false });
      if (L.audio_file) out.push({ icon: '🎧', label: 'Audio version', url: L.audio_file, dl: true });
      if (L.pdf_file) out.push({ icon: '📄', label: 'PDF notes', url: L.pdf_file, dl: true, prev: true });
      if (L.epub_file) out.push({ icon: '📖', label: 'E-book (EPUB)', url: L.epub_file, dl: true, eprev: true });
      if (L.doc_file) out.push({ icon: '📝', label: 'Word document', url: L.doc_file, dl: true, dprev: true });
      if (L.slides_file) out.push({ icon: '📊', label: 'PowerPoint slides', url: L.slides_file, dl: true, sprev: true });
      if (L.attachment) out.push({ icon: '📎', label: 'Attachment', url: L.attachment, dl: true,
                                   prev: /\.pdf(\?|$)/i.test(L.attachment),
                                   eprev: /\.epub(\?|$)/i.test(L.attachment),
                                   dprev: /\.docx?(\?|$)/i.test(L.attachment),
                                   sprev: /\.pptx?(\?|$)/i.test(L.attachment) });
      return out;
    },

    previewResource(res) {
      if (res.eprev) this.openEpubPreview(res.url, res.label);
      else if (res.dprev) this.openDocPreview(res.url, res.label);
      else if (res.sprev) this.openSlidesPreview(res.url, res.label);
      else this.openPdfPreview(res.url, res.label);
    },

    /* ── Draggable document preview popup (docs/pdf_preview.md §3) ──
       kind 'pdf' = PDF.js canvases (native viewer plugins are unreliable —
       blank iframes on mobile/headless/locked-down browsers); kind 'epub' =
       epub.js rendition. Lives outside the keyed workspace remount, so an
       open document keeps reading position across lesson navigation. */
    pdfPrev: { open: false, url: '', title: '', zoom: 100, kind: 'pdf' },
    popPdfLoading: false, popPdfFailed: false, popDocLoading: false,

    openPdfPreview(url, title) {
      this._destroyPopEpub(); this._destroyPopPdf();
      this.pdfPrev = { open: true, url, title: title || 'PDF document', zoom: 100, kind: 'pdf' };
      this.$nextTick(() => { this._renderPopPdf(); this._initPopRo(); });
    },

    // Re-fit popup content when its window is drag-resized (CSS resize:both).
    // Attached once — the popup element lives outside the keyed remount.
    _initPopRo() {
      if (this._popRo || !window.ResizeObserver) return;
      const win = this.$refs.pdfPrevWin;
      if (!win) return;
      this._popW = win.clientWidth;
      this._popRo = new ResizeObserver(() => {
        if (!this.pdfPrev.open) return;
        const w = win.clientWidth;
        if (Math.abs(w - this._popW) < 8) return;
        this._popW = w;
        clearTimeout(this._popRoT);
        this._popRoT = setTimeout(() => {
          if (this.pdfPrev.kind === 'pdf') this._renderPopPdf();
          else if (this.pdfPrev.kind === 'slides') this._renderPopSlides();
          else if (this.pdfPrev.kind === 'epub' && _popEpubRendition) {
            const v = document.getElementById('epub-pop-view');
            try { v && _popEpubRendition.resize(v.clientWidth, v.clientHeight); } catch {}
          }
        }, 180);
      });
      this._popRo.observe(win);
    },

    async _renderPopPdf() {
      const token = ++_popPdfToken;
      const view = document.getElementById('pdf-pop-view');
      if (!view || !this.pdfPrev.open || this.pdfPrev.kind !== 'pdf') return;
      this.popPdfLoading = true; this.popPdfFailed = false;
      try {
        await loadPdfJs();
        if (!_popPdfDoc || this._popPdfUrl !== this.pdfPrev.url) {
          // Inline cleanup — _destroyPopPdf() bumps the cancel token, which
          // would abort THIS render at the guard below.
          try { _popPdfDoc && _popPdfDoc.destroy(); } catch {}
          _popPdfDoc = null;
          _popPdfDoc = await pdfjsLib.getDocument(this.pdfPrev.url).promise;
          this._popPdfUrl = this.pdfPrev.url;
        }
        if (token !== _popPdfToken) return;
        view.innerHTML = '';
        const first = await _popPdfDoc.getPage(1);
        const baseVp = first.getViewport({ scale: 1 });
        const scale = Math.max(0.3, (view.clientWidth - 24) / baseVp.width) * (this.pdfPrev.zoom / 100);
        const dpr = window.devicePixelRatio || 1;
        for (let p = 1; p <= _popPdfDoc.numPages; p++) {
          if (token !== _popPdfToken) return;   // superseded (zoom/close/new doc)
          const pg = await _popPdfDoc.getPage(p);
          const vp = pg.getViewport({ scale });
          const c = document.createElement('canvas');
          c.width = vp.width * dpr; c.height = vp.height * dpr;
          c.style.width = vp.width + 'px'; c.style.height = vp.height + 'px';
          c.className = 'pdf-canvas';
          view.appendChild(c);
          const ctx = c.getContext('2d');
          ctx.scale(dpr, dpr);
          await pg.render({ canvasContext: ctx, viewport: vp }).promise;
        }
        this.popPdfLoading = false;
      } catch (e) {
        if (token !== _popPdfToken) return;
        console.warn('popup PDF.js failed, falling back to iframe:', e);
        this.popPdfFailed = true; this.popPdfLoading = false;
      }
    },

    _destroyPopPdf() {
      try { _popPdfDoc && _popPdfDoc.destroy(); } catch {}
      _popPdfDoc = null; this._popPdfUrl = '';
      _popPdfToken++;
    },

    // Word (.docx) pop-out — same draggable window, rendered with docx-preview.
    openDocPreview(url, title) {
      this._destroyPopEpub(); this._destroyPopPdf();
      _popSlidesToken++; _popPptx = null;
      this.pdfPrev = { open: true, url, title: title || 'Document', zoom: 100, kind: 'doc' };
      this.popDocLoading = true;
      this.$nextTick(() => { this._renderPopDoc(); this._initPopRo(); });
    },

    async _renderPopDoc() {
      const token = ++_popDocToken;
      const view = document.getElementById('doc-pop-view');
      if (!view || !this.pdfPrev.open || this.pdfPrev.kind !== 'doc') return;
      this.popDocLoading = true;
      try {
        await loadDocxPreview();
        if (token !== _popDocToken) return;
        const blob = await (await fetch(this.pdfPrev.url)).blob();
        if (token !== _popDocToken) return;
        view.innerHTML = '';
        await window.docx.renderAsync(blob, view, null, {
          className: 'docx', inWrapper: true, ignoreWidth: false,
          breakPages: true, experimental: true,
        });
        if (token !== _popDocToken) return;
        view.style.zoom = (this.pdfPrev.zoom / 100).toString();
        this.popDocLoading = false;
      } catch (e) {
        if (token !== _popDocToken) return;
        console.warn('pop-out docx render failed:', e);
        this.popDocLoading = false;
        this.navError = 'Could not load the document.';
        setTimeout(() => { this.navError = ''; }, 4000);
      }
    },

    // PowerPoint (.pptx) pop-out — stacked slides via pptx-preview.
    openSlidesPreview(url, title) {
      this._destroyPopEpub(); this._destroyPopPdf();
      _popDocToken++;
      this.pdfPrev = { open: true, url, title: title || 'Slides', zoom: 100, kind: 'slides' };
      this.popDocLoading = true;
      this.$nextTick(() => { this._renderPopSlides(); this._initPopRo(); });
    },

    async _renderPopSlides() {
      const token = ++_popSlidesToken;
      const view = document.getElementById('slides-pop-view');
      if (!view || !this.pdfPrev.open || this.pdfPrev.kind !== 'slides') return;
      this.popDocLoading = true;

      // 1. Try server-rendered slides manifest first (crisp high-res images)
      const lessonId = (window.__lesson && window.__lesson.id) || (this.lesson && this.lesson.id);
      if (!this._popSlidesManifest && lessonId) {
        try {
          const r = await Auth.apiFetch('/api/v1/lessons/' + lessonId + '/slides/');
          if (r && r.ok) {
            const d = await r.json();
            if (d.slides && d.slides.length) {
              this._popSlidesManifest = d.slides;
            }
          }
        } catch (e) {
          console.warn('pop-out fetch slides manifest failed:', e);
        }
      }

      if (token !== _popSlidesToken) return;

      if (this._popSlidesManifest && this._popSlidesManifest.length > 0) {
        const w = Math.max(320, Math.round(((view.clientWidth || 700) - 32) * (this.pdfPrev.zoom / 100)));
        const total = this._popSlidesManifest.length;
        view.innerHTML = this._popSlidesManifest.map(s => {
          const imgUrl = (s.images && (s.images.hd || s.images.sd || s.images.low)) || s.image || s.thumb || '';
          return `<div class="slides-pop-card" style="margin:0 auto 20px;width:${w}px;max-width:100%;text-align:center;">
            <div style="position:relative;background:#000;box-shadow:0 4px 18px rgba(0,0,0,.45);border-radius:6px;overflow:hidden;display:inline-block;width:100%;">
              <img src="${imgUrl}" alt="Slide ${s.index}" style="width:100%;height:auto;display:block;" loading="lazy">
              <span style="position:absolute;bottom:6px;right:8px;font-size:11px;background:rgba(0,0,0,.7);color:#fff;padding:2px 6px;border-radius:4px;font-family:Consolas,monospace;">${s.index} / ${total}</span>
            </div>
            ${s.notes ? `<div style="font-size:12px;color:#cbd5e1;padding:8px 10px;text-align:left;background:rgba(255,255,255,.06);border-radius:0 0 6px 6px;margin-top:-2px;">${s.notes}</div>` : ''}
          </div>`;
        }).join('');
        this.popDocLoading = false;
        return;
      }

      // 2. Fallback to client-side pptx-preview if no server manifest
      try {
        await loadPptxPreview();
        if (token !== _popSlidesToken) return;
        const w = Math.max(320, ((view.clientWidth || 640) - 24) * (this.pdfPrev.zoom / 100));
        view.innerHTML = '';
        _popPptx = window.pptxPreview.init(view, { width: Math.round(w), height: Math.round(w * 0.5625) });
        const buf = await (await fetch(this.pdfPrev.url)).arrayBuffer();
        if (token !== _popSlidesToken) return;
        await _popPptx.preview(buf);
        if (token !== _popSlidesToken) return;
        this.popDocLoading = false;
      } catch (e) {
        if (token !== _popSlidesToken) return;
        console.warn('pop-out pptx render failed:', e);
        this.popDocLoading = false;
        this.navError = 'Could not load the slides.';
        setTimeout(() => { this.navError = ''; }, 4000);
      }
    },

    async openEpubPreview(url, title) {
      this._destroyPopEpub();
      this.pdfPrev = { open: true, url, title: title || 'E-book', zoom: 100, kind: 'epub' };
      try {
        await loadEpubJs();
        this.$nextTick(() => {
          const view = document.getElementById('epub-pop-view');
          if (!view || !this.pdfPrev.open || this.pdfPrev.kind !== 'epub') return;
          view.innerHTML = '';
          _popEpubBook = ePub(url);
          _popEpubRendition = _popEpubBook.renderTo(view, {
            width: '100%', height: '100%', flow: 'paginated', spread: 'none',
          });
          _popEpubRendition.themes.default({
            'html': { 'margin': '0 !important', 'padding': '0 !important', 'height': '100% !important' },
            'body': { 'margin': '0 auto !important', 'padding': '0 8px !important', 'max-width': '100% !important', 'box-sizing': 'border-box !important' },
          });
          const posKey = 'al_epub_pos_u_' + url;
          _popEpubRendition.on('relocated', (loc) => {
            try { localStorage.setItem(posKey, loc.start.cfi); } catch {}
          });
          _popEpubRendition.display(localStorage.getItem(posKey) || undefined);
          this._initPopRo();
        });
      } catch {
        this.navError = 'Could not load the e-book reader.';
        setTimeout(() => { this.navError = ''; }, 4000);
        this.closePdfPreview();
      }
    },

    _destroyPopEpub() {
      try { _popEpubRendition && _popEpubRendition.destroy(); } catch {}
      try { _popEpubBook && _popEpubBook.destroy(); } catch {}
      _popEpubRendition = _popEpubBook = null;
    },

    closePdfPreview() {
      this._destroyPopEpub(); this._destroyPopPdf();
      _popDocToken++; _popSlidesToken++; _popPptx = null;
      this._popSlidesManifest = null;
      this.pdfPrev.open = false; this.pdfPrev.url = '';
      this.popPdfLoading = false; this.popPdfFailed = false; this.popDocLoading = false;
    },
    pdfPrevZoom(d) {
      this.pdfPrev.zoom = Math.min(300, Math.max(50, this.pdfPrev.zoom + d));
      // EPUB zoom maps to text size (reflowable); PDF/slides re-render crisp at scale
      if (this.pdfPrev.kind === 'epub' && _popEpubRendition)
        _popEpubRendition.themes.fontSize(this.pdfPrev.zoom + '%');
      else if (this.pdfPrev.kind === 'pdf')
        this._renderPopPdf();
      else if (this.pdfPrev.kind === 'slides')
        this._renderPopSlides();
      else if (this.pdfPrev.kind === 'doc') {
        const v = document.getElementById('doc-pop-view');
        if (v) v.style.zoom = (this.pdfPrev.zoom / 100).toString();
      }
    },
    popPrevPage() { if (_popEpubRendition) _popEpubRendition.prev(); },
    popNextPage() { if (_popEpubRendition) _popEpubRendition.next(); },
    printPdfPrev() {
      // Canvases can't print directly — open the PDF itself for printing
      window.open(this.pdfPrev.url, '_blank');
    },
    startPdfDrag(e) {
      if (e.target.closest('.pdf-tool')) return;
      const win = this.$refs.pdfPrevWin;
      const rect = win.getBoundingClientRect();
      win.style.left = rect.left + 'px'; win.style.top = rect.top + 'px';
      win.style.transform = 'none';
      const ox = e.clientX - rect.left, oy = e.clientY - rect.top;
      const move = (ev) => {
        win.style.left = Math.max(0, Math.min(window.innerWidth - 80, ev.clientX - ox)) + 'px';
        win.style.top = Math.max(0, Math.min(window.innerHeight - 40, ev.clientY - oy)) + 'px';
      };
      const up = () => { document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up); };
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
    },

    /* ── Outline nav (unchanged behavior) ── */
    toggleNavSlim() {
      this.navSlim = !this.navSlim;
      try { localStorage.setItem('lesson_nav_slim', this.navSlim ? '1' : '0'); } catch {}
    },
    flatLessons() { return this.modules.flatMap(m => m.lessons || []); },
    lessonNumber(les) { return this.flatLessons().findIndex(l => l.id === les.id) + 1; },

    completionCircle(les) {
      if (les.is_completed)
        return `<div class="cc-done"><svg style="width:11px;height:11px" fill="none" viewBox="0 0 24 24" stroke="white" stroke-width="3"><path d="M5 13l4 4L19 7"/></svg></div>`;
      if (les.id === this.lessonId)
        return `<div class="cc-spin"></div>`;
      return `<div class="cc-empty"></div>`;
    },

    lessonEffort(les) {
      if (!les) return '';
      const type = (les.content_type || '').toLowerCase();
      let typeLabel = '';
      if (type === 'video') typeLabel = 'Video';
      else if (type === 'quiz') typeLabel = 'Graded quiz';
      else if (type === 'assignment') typeLabel = 'Assignment';
      else if (type === 'audio') typeLabel = 'Audio';
      else if (type === 'text') typeLabel = 'Reading';
      else if (type === 'code') typeLabel = 'Code';
      else if (type === 'interactive') typeLabel = 'Interactive';
      else if (type === 'pdf') typeLabel = 'PDF';
      else if (type === 'ebook') typeLabel = 'E-Book';
      else if (type === 'slides') typeLabel = 'Slides';
      else if (type === 'doc') typeLabel = 'Document';
      else if (type) typeLabel = type.charAt(0).toUpperCase() + type.slice(1);

      const parts = [];
      if (typeLabel) parts.push(typeLabel);
      if (les.duration_minutes) {
        parts.push(`${les.duration_minutes} min`);
      } else if (type === 'quiz' && les.quiz_question_count) {
        parts.push(`${les.quiz_question_count} qs`);
      }
      return parts.join(' \u00b7 ');
    },

    /* ── Content rendering (text / code / markdown bodies) ── */
    renderContent() {
      const md = this.lesson.content || '';
      const type = this.lesson.content_type;
      if (type === 'text') {
        const el = document.getElementById('lesson-text-content');
        if (el) {
          el.innerHTML = safeMd(md);
          this._hl(el);
          const rawText = el.textContent || '';
          this.textWordCount = rawText.trim().split(/\s+/).filter(Boolean).length;
        }
      }
      if (type === 'video' || type === 'audio' || type === 'ebook' || type === 'interactive') {
        const el = document.getElementById('lesson-body-content');
        if (el && md) { el.innerHTML = safeMd(md); this._hl(el); }
      }
      if (type === 'code') {
        const proseEl = document.getElementById('lesson-code-prose');
        const card = document.getElementById('lesson-code-card');
        const codeEl = document.getElementById('lesson-code-block');
        if (!proseEl || !codeEl) return;

        const re = /```(\w*)\n?([\s\S]*?)```/g;
        const codeBlocks = [];
        let m;
        while ((m = re.exec(md)) !== null) codeBlocks.push({ lang: m[1] || 'python', code: m[2] });
        this.rawCode = (codeBlocks.length ? codeBlocks.map(b => b.code).join('\n\n') : md);

        // Is there any prose OTHER than a leading intro? (i.e. text between or
        // after code blocks). If so, the 2-slot intro+card layout would silently
        // drop it — fall back to rendering the full markdown instead.
        const firstFence = md.indexOf('```');
        const afterFirst = firstFence >= 0 ? md.slice(firstFence) : '';
        const proseAfterCode = afterFirst.replace(re, '').trim().length > 0;

        if (codeBlocks.length && !proseAfterCode) {
          // Common case: optional intro prose + one or more code blocks → keep
          // the polished dark "Code" card.
          if (card) card.style.display = '';
          const wrap = document.getElementById('lesson-code-prose-wrap');
          const intro = firstFence > 0 ? md.slice(0, firstFence).trim() : '';
          if (wrap) wrap.style.display = intro ? '' : 'none';
          proseEl.innerHTML = intro ? safeMd(intro) : '';
          this._hl(proseEl);
          codeEl.innerHTML = codeBlocks.map(b => {
            let hl;
            try { hl = hljs.highlight(b.code, { language: b.lang }).value; }
            catch { hl = hljs.highlightAuto(b.code).value; }
            return `<pre class="hljs" style="margin:0;padding:20px 22px;font-size:13.5px;line-height:1.68;"><code class="hljs">${hl}</code></pre>`;
          }).join('');
        } else if (!codeBlocks.length) {
          // No fences at all → treat the whole body as a single code snippet.
          if (card) card.style.display = '';
          const wrap = document.getElementById('lesson-code-prose-wrap');
          if (wrap) wrap.style.display = 'none';
          proseEl.innerHTML = '';
          codeEl.innerHTML = `<pre class="hljs" style="margin:0;padding:20px 22px;font-size:13.5px;line-height:1.68;"><code class="hljs language-python">${hljs.highlight(md, { language: 'python' }).value}</code></pre>`;
        } else {
          // Prose interleaved with code → render the full markdown so nothing is
          // dropped; the standalone card is redundant here.
          if (card) card.style.display = 'none';
          const wrap = document.getElementById('lesson-code-prose-wrap');
          if (wrap) wrap.style.display = '';
          proseEl.innerHTML = safeMd(md);
          this._hl(proseEl);
        }
      }
    },

    _hl(el) {
      if (!el) return;
      el.querySelectorAll('pre code').forEach(b => {
        try { hljs.highlightElement(b); } catch {}
        const pre = b.closest('pre');
        if (pre && !pre.querySelector('.code-head-bar')) {
          const langMatch = Array.from(b.classList).find(c => c.startsWith('language-'));
          const lang = langMatch ? langMatch.replace('language-', '') : '';
          const bar = document.createElement('div');
          bar.className = 'code-head-bar';
          bar.innerHTML = `
            <div class="code-head-dots" aria-hidden="true">
              <span class="code-dot dot-r"></span>
              <span class="code-dot dot-y"></span>
              <span class="code-dot dot-g"></span>
            </div>
            <span class="code-head-lang">${lang ? lang.toUpperCase() : ''}</span>
            <button type="button" class="code-copy-btn" title="Copy code">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
              <span>Copy</span>
            </button>
          `;
          const btn = bar.querySelector('.code-copy-btn');
          btn.addEventListener('click', async () => {
            try {
              await navigator.clipboard.writeText(b.textContent || '');
              btn.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="color:#34d399;"><polyline points="20 6 9 17 4 12"></polyline></svg><span style="color:#34d399;">Copied!</span>`;
              setTimeout(() => {
                btn.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg><span>Copy</span>`;
              }, 2000);
            } catch {}
          });
          pre.insertBefore(bar, b);
        }
      });
    },

    async copyCode() {
      try { await navigator.clipboard.writeText(this.rawCode); this.copied = true; setTimeout(() => this.copied = false, 2000); } catch {}
    },

    setFrameSize(size) {
      this.textFrameSize = size;
      try { localStorage.setItem('al_lesson_frame_size', size); } catch {}
    },
    increaseFontSize() {
      this.textFontSize = Math.min(145, this.textFontSize + 10);
      try { localStorage.setItem('al_lesson_font_size', String(this.textFontSize)); } catch {}
    },
    decreaseFontSize() {
      this.textFontSize = Math.max(85, this.textFontSize - 10);
      try { localStorage.setItem('al_lesson_font_size', String(this.textFontSize)); } catch {}
    },
    resetFontSize() {
      this.textFontSize = 100;
      try { localStorage.setItem('al_lesson_font_size', '100'); } catch {}
    },
    setPageTheme(theme) {
      this.textPageTheme = (theme === 'light' || theme === 'dark') ? theme : 'auto';
      try {
        const k = Auth.userKey('al-lesson-page-theme');
        if (this.textPageTheme === 'auto') localStorage.removeItem(k);
        else localStorage.setItem(k, this.textPageTheme);
      } catch {}
    },
    toggleCodeWrap() {
      this.codeWrap = !this.codeWrap;
      try { localStorage.setItem('al_lesson_code_wrap', this.codeWrap ? '1' : '0'); } catch {}
    },
    /* Focus mode = the reader stage as a full-window overlay (CSS .is-focus)
       plus real browser fullscreen where the platform allows it (not iPhone
       Safari, which only fullscreens <video>: the overlay still covers the
       window there). Leaving fullscreen (Esc / system gesture) leaves focus. */
    _readerStage() {
      return document.querySelector(this.lesson.content_type === 'code'
        ? '.lesson-code-stage' : '.lesson-text-stage');
    },
    toggleTextFocus() {
      if (this.textFocusMode) { this.exitTextFocus(); return; }
      this.textFocusMode = true;
      document.documentElement.classList.add('lesson-text-focus');
      if (!this._focusFsBound) {
        this._focusFsBound = true;
        document.addEventListener('fullscreenchange', () => {
          const fs = alFsEl();
          if (fs && fs.matches('.lesson-text-stage, .lesson-code-stage')) { this._focusFs = true; return; }
          if (this._focusFs) { this._focusFs = false; if (this.textFocusMode) this.exitTextFocus(); }
        });
      }
      const stage = this._readerStage();
      if (stage && stage.requestFullscreen && !alFsEl()) {
        stage.requestFullscreen({ navigationUI: 'hide' }).catch(() => {});
      }
      if (stage) stage.scrollTop = 0;
    },
    exitTextFocus() {
      this.textFocusMode = false;
      document.documentElement.classList.remove('lesson-text-focus');
      if (this._focusFs && alFsEl()) {
        this._focusFs = false;
        document.exitFullscreen().catch(() => {});
      }
    },

    /* Print only the lesson content (the rendered .md / .txt), never the app
       shell: a standalone document in a hidden iframe, printed from there.
       It opens with the PassMark logo and the course's institution logo
       (docs/pdf_branding.md). */
    printTextLesson() {
      const isCode = this.lesson.content_type === 'code';
      const take = (el) => {
        if (!el || !el.innerHTML.trim()) return '';
        const c = el.cloneNode(true);
        c.querySelectorAll('button, .code-head-bar, .code-head-dots, [aria-hidden="true"]').forEach(n => n.remove());
        return c.innerHTML;
      };
      let body = '';
      if (isCode) {
        const wrap = document.getElementById('lesson-code-prose-wrap');
        if (wrap && wrap.style.display !== 'none') body += take(document.getElementById('lesson-code-prose'));
        const code = document.getElementById('lesson-code-card');
        if (code && code.style.display !== 'none') body += take(document.getElementById('lesson-code-block'));
      } else {
        body = take(document.getElementById('lesson-text-content'));
      }
      if (!body) return;

      const h = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
        .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
      const root = document.documentElement;
      const title = this.lesson.title || '';
      const course = (window.__lessonCtx && window.__lessonCtx.course) || '';
      // Logos: PassMark from the page's {% print_brand %} template (else the
      // built-in mark); the institution is the course's, from the lesson data.
      const brandTpl = document.getElementById('al-print-brand');
      const aflImg = brandTpl && brandTpl.content ? brandTpl.content.querySelector('img') : null;
      const aflLogo = aflImg ? aflImg.getAttribute('src') : '/static/icons/icon-512.png';
      const instLogo = this.lesson.institution_logo_url || this.lesson.org_logo_url || '';
      const instName = this.lesson.institution_name || '';
      const brand = `<div class="brand"><img src="${h(aflLogo)}" alt="PassMark Online">` +
        `<span>${h(instName)}</span>` +
        (instLogo ? `<img src="${h(instLogo)}" alt="${h(instName)}">` : '<i></i>') + '</div>';
      const doc = `<!doctype html><html lang="${h(root.lang || 'en')}" dir="${h(root.dir || 'ltr')}"><head><meta charset="utf-8">
<base href="${h(location.origin)}/"><title>${h(title)}</title><style>
  @page { size: A4; margin: 18mm 16mm; }
  html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  body { font: 11pt/1.6 "Source Sans 3", "Segoe UI", Arial, sans-serif; color: #111; margin: 0; }
  header { border-bottom: 1px solid #999; padding-bottom: 6pt; margin-bottom: 14pt; }
  header .brand { display: flex; align-items: center; justify-content: space-between; gap: 10pt; margin-bottom: 8pt; }
  header .brand img, header .brand i { height: 14mm; width: 40mm; object-fit: contain; }
  header .brand img:last-child { object-position: right center; } header .brand img:first-child { object-position: left center; }
  header .brand span { flex: 1; text-align: center; font-weight: 700; font-size: 10.5pt; }
  header .course { font-size: 9pt; color: #444; text-transform: uppercase; letter-spacing: .05em; }
  header h1 { font-size: 18pt; margin: 2pt 0 0; }
  h1, h2, h3, h4 { color: #000; line-height: 1.3; break-after: avoid; page-break-after: avoid; }
  main h1 { font-size: 16pt; } h2 { font-size: 13.5pt; margin: 16pt 0 6pt; } h3 { font-size: 12pt; margin: 12pt 0 4pt; }
  p, li { orphans: 3; widows: 3; } a { color: #000; }
  img, svg, video { max-width: 100%; height: auto; break-inside: avoid; }
  blockquote { margin: 10pt 0; padding: 4pt 12pt; border-inline-start: 3px solid #999; color: #333; }
  table { border-collapse: collapse; width: 100%; margin: 10pt 0; break-inside: avoid; font-size: 10pt; }
  th, td { border: 1px solid #999; padding: 4pt 6pt; text-align: start; vertical-align: top; } th { background: #eee; }
  code { font: 9.5pt/1.5 Consolas, "Courier New", monospace; background: #f2f2f2; padding: 0 3pt; border-radius: 2pt; }
  pre { background: #f6f6f6 !important; color: #111 !important; border: 1px solid #ccc; border-radius: 4pt;
        padding: 8pt 10pt !important; margin: 10pt 0 !important; white-space: pre-wrap; word-break: break-word; break-inside: avoid; }
  pre code, pre code * { background: none !important; padding: 0; color: #111 !important; font-size: 9.5pt !important; }
  hr { border: 0; border-top: 1px solid #999; margin: 14pt 0; }
</style></head><body><header>${brand}${course ? `<div class="course">${h(course)}</div>` : ''}<h1>${h(title)}</h1></header><main>${body}</main></body></html>`;

      const frame = document.createElement('iframe');
      frame.setAttribute('aria-hidden', 'true');
      frame.setAttribute('tabindex', '-1');
      frame.style.cssText = 'position:fixed;inset-inline-end:0;bottom:0;width:0;height:0;border:0;visibility:hidden;';
      document.body.appendChild(frame);
      const w = frame.contentWindow;
      w.document.open(); w.document.write(doc); w.document.close();
      const cleanup = () => setTimeout(() => frame.remove(), 500);
      w.addEventListener('afterprint', cleanup);
      // Wait (briefly) for lesson images so they are on the page, then print.
      const imgs = Array.from(w.document.images).filter(i => !i.complete);
      const ready = Promise.race([
        Promise.all(imgs.map(i => new Promise(r => { i.onload = i.onerror = r; }))),
        new Promise(r => setTimeout(r, 3000)),
      ]);
      ready.then(() => { w.focus(); w.print(); setTimeout(cleanup, 60000); });
    },

    async markComplete() {
      if (this.completing || this.lesson.is_completed) return;
      this.completing = true;
      try {
        const r = await Auth.apiFetchQueued('/api/v1/lessons/' + this.lessonId + '/complete/',
          { method: 'POST' }, { kind: 'progress' });
        if (r && (r.ok || r.queued)) {
          this.lesson.is_completed = true;
          for (const mod of this.modules)
            for (const les of (mod.lessons || []))
              if (les.id === this.lessonId) les.is_completed = true;
          this.courseProgress = Math.min(100, this.courseProgress + Math.round(100 / Math.max(1,
            this.modules.reduce((a, m) => a + (m.lessons || []).length, 0))));
          if (window.AlOffline) window.AlOffline.mergeLessonProgress(this.lessonId, { is_completed: true });
        }
      } catch {}
      this.completing = false;
    },
  };
}

/* ════════════════════════════════════════════════════════════════
   Custom media controls — video + audio lessons
════════════════════════════════════════════════════════════════ */
function videoCtl() {
  return {
    playing: false, t: 0, dur: 0, buffered: 0,
    vol: 1, muted: false, rate: parseFloat(localStorage.getItem('al-rate') || '1') || 1,
    ccOn: false, ccAvailable: false, pipOn: false, isFull: false,
    showSpeed: false, showVol: false, theaterMode: false, controlsVisible: true, _hideTimer: null, _scrubbing: false,
    resumeAt: 0, audioOnly: false,
    variants: [], currentTier: 'auto', playingTier: 'source', qualityMenuOpen: false,
    _saveTimer: null, _lastSaved: 0, _skipNetworkSync: false,
    rates: [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2],

    setup() {
      const el = this.$refs.media;
      if (!el) return;
      window.LessonMedia.el = el;
      const L = window.__lesson || {};
      if (window.AlNetwork && window.AlNetwork.manualOverride !== 'auto') {
        this.currentTier = window.AlNetwork.manualOverride;
      }

      // Online with a bandwidth ladder to consult: don't preload the original
      // upload's metadata — _applyInitialTier() picks the file to load
      // (usually much smaller) as soon as the variant list arrives.
      this._tierPending = navigator.onLine && ['video', 'audio'].includes(L.content_type) && !!L.id;
      if (this._tierPending) el.preload = 'none';
      el.src = this.mediaSrc();
      el.playbackRate = this.rate;

      // Offline-aware source resolution: if we're offline and this lesson
      // was downloaded, the SW's cache-first match only works for the exact
      // URL that was cached — which may be a specific tier's variant URL,
      // not the live video_url/video_file. Swap to the cached URL if found.
      if (!navigator.onLine && L.content_type === 'video' && L.id && window.AlOffline) {
        window.AlOffline.getLesson(L.id)
          .then((rec) => rec || window.AlOffline.getLesson(String(L.id)))
          .then((rec) => {
            const cachedUrl = rec && rec.manifest && rec.manifest.video_url;
            if (cachedUrl && el.src !== cachedUrl) el.src = cachedUrl;
          }).catch(() => {});
      }

      // A variant that can't be played (file missing on disk, codec the
      // device lacks) must never leave the learner with a dead player:
      // drop back to the original upload, keeping the position.
      el.addEventListener('error', () => {
        if (this.playingTier === 'source' || !el.error) return;
        const t = el.currentTime || this.resumeAt || 0;
        const failed = this.playingTier;
        this.variants = this.variants.filter((v) => v.tier !== failed);   // don't pick it again
        this.playingTier = 'source';
        this.audioOnly = false;
        el.src = this.mediaSrc();
        el.addEventListener('loadedmetadata', () => { try { el.currentTime = t; } catch {} }, { once: true });
      });

      el.addEventListener('loadedmetadata', () => {
        this.dur = el.duration || 0;
        // Auto-resume: once the media is seekable, jump straight to the saved
        // position. The pill (resumeAt > 0) stays as a manual fallback in case
        // this never fires (e.g. metadata blocked on a flaky connection).
        if (this.resumeAt > 0 && this.resumeAt < this.dur - 1) {
          const at = this.resumeAt;
          try { el.currentTime = at; this.resumeAt = 0; this.t = at; } catch {}
          window.dispatchEvent(new CustomEvent('al:toast', { detail: { msg: 'Resumed from ' + this.fmt(at) } }));
        }
      });
      el.addEventListener('timeupdate', () => {
        this.t = el.currentTime;
        window.dispatchEvent(new CustomEvent('lesson-time', { detail: this.t }));
      });
      el.addEventListener('progress', () => {
        try { if (el.buffered.length) this.buffered = el.buffered.end(el.buffered.length - 1); } catch {}
      });
      el.addEventListener('play', () => {
        this.playing = true;
        this.scheduleHide();
        // Landscape phone: the header sits above the player, so bring the
        // whole video + its control bar on-screen when playback starts.
        if (!alFsEl() && window.matchMedia('(orientation: landscape) and (max-height: 540px)').matches) {
          const shell = document.getElementById('vc-shell');
          const r = shell && shell.getBoundingClientRect();
          if (r && (r.top < 0 || r.bottom > window.innerHeight)) shell.scrollIntoView({ block: 'start' });
        }
      });
      el.addEventListener('pause', () => { this.playing = false; this.controlsVisible = true; clearTimeout(this._hideTimer); this.saveProgress(); });
      el.addEventListener('ended', () => { this.playing = false; this.controlsVisible = true; clearTimeout(this._hideTimer); this.saveProgress(); });
      el.addEventListener('volumechange', () => { this.vol = el.volume; this.muted = el.muted; });
      el.addEventListener('enterpictureinpicture', () => { this.pipOn = true; });
      el.addEventListener('leavepictureinpicture', () => { this.pipOn = false; });
      this._onFs = () => {
        this.isFull = !!alFsEl();
        if (!this.isFull) { try { screen.orientation.unlock(); } catch {} }
        this.showControls();
      };
      document.addEventListener('fullscreenchange', this._onFs);

      // Captions from transcript cues
      if (window.__cues && el.tagName === 'VIDEO') {
        try {
          const track = document.createElement('track');
          track.kind = 'captions'; track.label = 'Transcript'; track.srclang = 'en';
          track.src = URL.createObjectURL(new Blob([buildVtt(window.__cues)], { type: 'text/vtt' }));
          el.appendChild(track);
          this.ccAvailable = true;
          this.$nextTick(() => { if (el.textTracks[0]) el.textTracks[0].mode = 'hidden'; });
        } catch {}
      }

      // Resume position
      const prog = (L.my_progress || {});
      if (prog.video_current_time > 10 && !L.is_completed) this.resumeAt = prog.video_current_time;

      // Autosave every 10s while playing + when tab hidden
      this._saveTimer = setInterval(() => { if (this.playing) this.saveProgress(); }, 10000);
      this._onVis = () => { if (document.hidden) this.saveProgress(); };
      document.addEventListener('visibilitychange', this._onVis);

      // Keyboard shortcuts
      this._onKeydown = (e) => this.onKey(e);
      document.addEventListener('keydown', this._onKeydown);

      // SPA lesson swap: save progress and tear down document-level
      // listeners/timers before this subtree is destroyed.
      this._onSwap = () => {
        document.documentElement.classList.remove('lesson-theater');
        this._lastSaved = -999;   // bypass the 3s dedupe — this is the last chance to save
        this.saveProgress();
        clearInterval(this._saveTimer);
        clearTimeout(this._hideTimer);
        document.removeEventListener('fullscreenchange', this._onFs);
        document.removeEventListener('visibilitychange', this._onVis);
        document.removeEventListener('keydown', this._onKeydown);
        document.removeEventListener('tier:changed', this._onTierChanged);
        window.removeEventListener('lesson-swap', this._onSwap);
        if (window.LessonMedia.el === el) window.LessonMedia.el = null;
      };
      window.addEventListener('lesson-swap', this._onSwap);

      // Bandwidth ladder: fetch known variants, start on the tier the
      // network/preferences call for (el.src above is the original upload),
      // then react to network downgrades only — never auto-upgrade
      // (conservative policy).
      if (['video', 'audio'].includes(L.content_type) && L.id) {
        this.loadVariants().then(() => this._applyInitialTier());
      }
      this._onTierChanged = (e) => {
        if (this.currentTier !== 'auto') return;  // manual override wins
        const next = e.detail && e.detail.tier;
        const manual = e.detail && e.detail.manual;
        if (!next) return;
        // Already playing what this change resolves to (e.g. that tier has
        // no ready variant) — don't reload the same file mid-lesson.
        if (this._resolvedTier() === this.playingTier) return;
        // A manual pill change is always honored (up or down) — the "never
        // auto-upgrade" guard below exists only for organic network-quality
        // improvements, which shouldn't surprise-upgrade a stream in progress.
        // Compare against what's actually playing, not _resolvedTier():
        // that already reflects the new network state, so it can never be
        // "better" than `next` and a downgrade would never fire.
        if (manual || this._tierRank(next) > this._tierRank(this.playingTier)) {
          // This re-resolve call must NOT echo 'auto' back into AlNetwork —
          // that would stomp whatever concrete override the pill (or a
          // network-quality change) just set, and since setManualOverride()
          // dispatches tier:changed synchronously, echoing back here would
          // re-enter this same handler and recurse without terminating.
          this._skipNetworkSync = true;
          this.switchTier('auto');  // re-resolve; effectiveTier() already folds in the new override
        }
      };
      document.addEventListener('tier:changed', this._onTierChanged);
    },

    mediaSrc() {
      const L = window.__lesson || {};
      if (this.audioOnly && L.audio_file) return L.audio_file;
      if (L.content_type === 'audio') return L.audio_file || '';
      return L.video_url || L.video_file || '';
    },

    hasAudioToggle() {
      const L = window.__lesson || {};
      return L.content_type === 'video' && !!L.audio_file;
    },

    toggleAudioOnly() {
      const el = this.$refs.media;
      const t = el.currentTime, was = !el.paused;
      this.audioOnly = !this.audioOnly;
      el.src = this.mediaSrc();
      el.currentTime = t;
      el.playbackRate = this.rate;
      if (was) el.play();
    },

    async loadVariants() {
      const L = window.__lesson || {};
      try {
        const r = await Auth.apiFetch('/api/v1/lessons/' + L.id + '/variants/');
        this.variants = (r && r.ok) ? await r.json() : [];
      } catch { this.variants = []; }
    },

    // First-load tier: until now el.src is the original upload, which on a
    // 2G link can be ~10x the Low variant. Offline is left alone — setup()
    // already swapped in the downloaded copy, and deliver/ can't be reached.
    async _applyInitialTier() {
      const el = this.$refs.media;
      try {
        if (!navigator.onLine) return;
        const resolved = this._resolvedTier();
        if (resolved === 'source' || resolved === this.playingTier) return;
        this._skipNetworkSync = true;   // not a user choice — don't persist it
        await this.switchTier(this.currentTier);
      } finally {
        if (this._tierPending && el) { this._tierPending = false; el.preload = 'metadata'; }
      }
    },

    availableTierSet() {
      return this.variants.filter((v) => v.status === 'ready').map((v) => v.tier);
    },

    // What the quality badge should actually show. currentTier itself must
    // stay 'auto' while in auto mode (that's what the "never auto-upgrade"
    // guard in _onTierChanged and the dropdown's active-item highlight both
    // key off of) — but when a *pill-driven manual override* is active, the
    // badge needs to reflect it, or the two quality selectors this task
    // exists to sync would visibly disagree. Plain auto (no override, just
    // organic network-driven resolution) still shows literal 'auto' — that
    // behavior predates this task and is unchanged.
    displayTier() {
      if (this.currentTier !== 'auto') return this.currentTier;
      if (window.AlNetwork && window.AlNetwork.manualOverride !== 'auto') {
        return window.AlNetwork.manualOverride;
      }
      return 'auto';
    },

    _tierRank(tier) {
      if (tier === 'source') return -1;   // the original upload: assume best
      const order = (window.AlDeliveryPolicy && window.AlDeliveryPolicy.TIER_ORDER) || ['hd', 'sd', 'low', 'audio'];
      const i = order.indexOf(tier);
      return i === -1 ? order.length : i;
    },

    _resolvedTier() {
      const L = window.__lesson || {};
      const hasTranscript = !!((L.transcript || '').trim());
      const requested = this.currentTier === 'auto'
        ? (window.AlNetwork ? window.AlNetwork.effectiveTier() : 'sd')
        : this.currentTier;
      if (!window.AlDeliveryPolicy) return requested;
      return window.AlDeliveryPolicy.selectTier(this.availableTierSet(), requested, hasTranscript) || 'source';
    },

    async switchTier(tier) {
      this.currentTier = tier;
      this.qualityMenuOpen = false;
      // Only propagate to the global preference when this call represents
      // an actual user choice (from this player's own menu, or bubbling up
      // via _onTierChanged for a genuine external change) — not the
      // internal 'auto' re-resolve _onTierChanged triggers on itself,
      // which must not echo 'auto' back and re-dispatch (see _onTierChanged).
      if (window.AlNetwork && !this._skipNetworkSync) window.AlNetwork.setManualOverride(tier);
      this._skipNetworkSync = false;
      const resolved = this._resolvedTier();

      if (resolved === 'text') {
        this.$dispatch('al:toast', { msg: 'Video unavailable — reading transcript.' });
        this.$dispatch('open-transcript-tab');
        return;
      }

      const el = this.$refs.media;
      const wasPlaying = el && !el.paused;
      // resumeAt is still set when the swap lands before the first
      // loadedmetadata resumed playback — carry it over, or the restore
      // below would rewind the saved position to 0.
      const t = el ? (el.currentTime || this.resumeAt || 0) : 0;
      const L = window.__lesson || {};

      // audioOnly must be set before mediaSrc() runs — mediaSrc()'s first
      // branch reads this.audioOnly, so resolving it after would leave
      // mediaSrc() acting on the stale value from the previous tier switch.
      this.audioOnly = (resolved === 'audio');
      let src = this.mediaSrc();
      let playing = 'source';
      if (resolved !== 'source') {
        try {
          const r = await Auth.apiFetch(
            '/api/v1/lessons/' + L.id + '/deliver/?tier=' + encodeURIComponent(resolved),
            { headers: { Accept: 'application/json' } });
          const body = r && r.ok ? await r.json() : null;
          if (body && body.url) { src = body.url; playing = resolved; }
        } catch { /* keep the original src as a safe fallback */ }
      }
      this.playingTier = playing;

      if (!el) return;
      el.src = src;
      el.addEventListener('loadedmetadata', () => {
        try { el.currentTime = t; } catch {}
        if (wasPlaying) el.play();
      }, { once: true });
    },

    toggle() { const el = this.$refs.media; if (el.paused) el.play(); else el.pause(); },
    skip(s) { const el = this.$refs.media; el.currentTime = Math.min(Math.max(0, el.currentTime + s), el.duration || 1e9); },
    seekPct(e, bar) {
      const el = this.$refs.media;
      const r = (bar || e.currentTarget).getBoundingClientRect();
      const pct = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
      if (el.duration) el.currentTime = pct * el.duration;
    },
    // Tap or drag along the seek bar (mouse, pen, touch). Pointer capture keeps
    // the scrub going when a thumb drifts off the thin bar.
    scrubStart(e) {
      this._scrubbing = true;
      this.controlsVisible = true;
      clearTimeout(this._hideTimer);
      const bar = e.currentTarget;
      this.seekPct(e, bar);
      try { bar.setPointerCapture(e.pointerId); } catch {}
      const move = (ev) => { this.seekPct(ev, bar); this.controlsVisible = true; };
      const end = () => {
        this._scrubbing = false;
        this.scheduleHide();
        bar.removeEventListener('pointermove', move);
        bar.removeEventListener('pointerup', end);
        bar.removeEventListener('pointercancel', end);
      };
      bar.addEventListener('pointermove', move);
      bar.addEventListener('pointerup', end);
      bar.addEventListener('pointercancel', end);
    },
    toggleTheater() {
      this.theaterMode = !this.theaterMode;
      document.documentElement.classList.toggle('lesson-theater', this.theaterMode);
      window.dispatchEvent(new CustomEvent('al:theater-toggle', { detail: { theater: this.theaterMode } }));
      try {
        const vstage = document.getElementById('vc-stage') || document.querySelector('.vstage');
        if (vstage) vstage.classList.toggle('vstage-theater', this.theaterMode);
        // Phones: theater hides the lesson header, so bring the video to the
        // top of the screen instead of leaving it where the old scroll was.
        if (vstage && this.theaterMode && window.matchMedia('(max-width:767px), (orientation:landscape) and (max-height:540px)').matches) {
          requestAnimationFrame(() => vstage.scrollIntoView({ block: 'start' }));
        }
      } catch {}
      this.showControls();
    },
    showControls() {
      this.controlsVisible = true;
      this.scheduleHide();
    },
    scheduleHide() {
      clearTimeout(this._hideTimer);
      if (!this.playing || this.qualityMenuOpen || this.showSpeed || this._scrubbing) {
        this.controlsVisible = true;
        return;
      }
      this._hideTimer = setTimeout(() => {
        if (this.playing && !this.qualityMenuOpen && !this.showSpeed && !this._scrubbing) {
          this.controlsVisible = false;
        }
      }, 2500);
    },
    onPointerMove() {
      this.showControls();
    },
    onPointerLeave(e) {
      // A finger lifting off the screen fires pointerleave right after the
      // tap that revealed the controls; only a real mouse leaving hides them.
      if (e && e.pointerType === 'touch') return;
      if (this.playing && !this.qualityMenuOpen && !this.showSpeed && !this._scrubbing) {
        clearTimeout(this._hideTimer);
        this.controlsVisible = false;
      }
    },
    onVideoClick() {
      if (window.matchMedia('(pointer: coarse)').matches && !this.controlsVisible) {
        this.showControls();
        return;
      }
      this.toggle();
      this.showControls();
    },
    onFocusOut(e) {
      const shell = document.getElementById('vc-shell');
      if (shell && (!e.relatedTarget || !shell.contains(e.relatedTarget))) {
        if (this.playing && !this.qualityMenuOpen && !this.showSpeed && !this._scrubbing) {
          clearTimeout(this._hideTimer);
          this.controlsVisible = false;
        }
      }
    },
    setRate(r) {
      this.rate = r; this.$refs.media.playbackRate = r; this.showSpeed = false;
      try { localStorage.setItem('al-rate', String(r)); } catch {}
    },
    setVol(e) { this.$refs.media.volume = parseFloat(e.target.value); this.$refs.media.muted = false; },
    toggleMute() { this.$refs.media.muted = !this.$refs.media.muted; },
    toggleCC() {
      const el = this.$refs.media;
      if (!el.textTracks || !el.textTracks.length) return;
      this.ccOn = !this.ccOn;
      el.textTracks[0].mode = this.ccOn ? 'showing' : 'hidden';
    },
    async togglePip() {
      const el = this.$refs.media;
      try {
        if (document.pictureInPictureElement) await document.exitPictureInPicture();
        else await el.requestPictureInPicture();
      } catch {}
    },
    toggleFull() {
      const shell = document.getElementById('vc-shell');
      const el = this.$refs.media;
      if (alFsEl()) { document.exitFullscreen(); return; }
      if (shell && shell.requestFullscreen) {
        shell.requestFullscreen().then(() => {
          // Phones: a landscape video should fill the screen sideways. Android
          // Chrome allows the lock only while fullscreen; elsewhere it rejects.
          const v = el && el.videoWidth > el.videoHeight;
          const so = screen.orientation;
          if (v && so && so.lock && window.matchMedia('(pointer: coarse)').matches) {
            so.lock('landscape').catch(() => {});
          }
        }).catch(() => {});
      } else if (el && el.webkitEnterFullscreen) {
        el.webkitEnterFullscreen();   // iOS Safari: only <video> can go fullscreen
      }
    },
    doResume() { window.LessonMedia.seek(this.resumeAt); this.resumeAt = 0; },

    pct() { return this.dur ? (this.t / this.dur * 100) : 0; },
    bufPct() { return this.dur ? (this.buffered / this.dur * 100) : 0; },
    fmt(t) { return fmtTime(t); },

    async saveProgress() {
      const L = window.__lesson || {};
      const el = this.$refs.media;
      if (!el || !L.id || L.content_type === 'audio') {
        // audio lessons still track via the same endpoint
      }
      if (!el || !L.id) return;
      const now = Math.floor(el.currentTime || 0);
      if (Math.abs(now - this._lastSaved) < 3) return;
      this._lastSaved = now;
      try {
        await Auth.apiFetchQueued('/api/v1/lessons/' + L.id + '/track/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ current_time: now, duration: Math.floor(el.duration || L.video_duration_seconds || 0) }),
        }, { kind: 'progress' });
        if (window.AlOffline) window.AlOffline.mergeLessonProgress(L.id, { video_current_time: now });
      } catch {}
    },

    onKey(e) {
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || e.target.isContentEditable) return;
      if (window.__flashcardReview) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const el = this.$refs.media;
      if (!el || !document.body.contains(el)) return;
      const k = e.key;
      const handled = () => e.preventDefault();
      if (k === ' ' || k === 'k') { this.toggle(); handled(); }
      else if (k === 'j') { this.skip(-10); handled(); }
      else if (k === 'l') { this.skip(10); handled(); }
      else if (k === 'ArrowLeft') { this.skip(-5); handled(); }
      else if (k === 'ArrowRight') { this.skip(5); handled(); }
      else if (k === 'ArrowUp') { el.volume = Math.min(1, el.volume + 0.1); handled(); }
      else if (k === 'ArrowDown') { el.volume = Math.max(0, el.volume - 0.1); handled(); }
      else if (k === 'f') { this.toggleFull(); handled(); }
      else if (k === 't' || k === 'T') { this.toggleTheater(); handled(); }
      else if (k === 'Escape' && this.theaterMode) { this.toggleTheater(); handled(); }
      else if (k === 'm') { this.toggleMute(); handled(); }
      else if (k === 'p') { this.togglePip(); handled(); }
      else if (k === 'c') { this.toggleCC(); handled(); }
      else if (k >= '0' && k <= '9') { if (el.duration) el.currentTime = el.duration * (parseInt(k) / 10); handled(); }
      else if (k === '<') { const i = this.rates.indexOf(this.rate); if (i > 0) this.setRate(this.rates[i - 1]); handled(); }
      else if (k === '>') { const i = this.rates.indexOf(this.rate); if (i < this.rates.length - 1) this.setRate(this.rates[i + 1]); handled(); }
    },
  };
}

/* ════════════════════════════════════════════════════════════════
   Notes panel
════════════════════════════════════════════════════════════════ */
function notesPanel() {
  return {
    notes: [], loadingNotes: true, composer: '', attachTime: null,
    editingId: null, editText: '', noteError: '', savingNote: false,

    init() {
      this.loadNotes();
      // Reload from the server after the outbox drains so queued notes appear as real rows.
      this._onSynced = () => this.loadNotes();
      document.addEventListener('al:synced', this._onSynced);
      this._onSwap = () => document.removeEventListener('al:synced', this._onSynced);
      window.addEventListener('lesson-swap', this._onSwap);
    },

    async loadNotes() {
      const L = window.__lesson || {};
      if (!L.id) { this.loadingNotes = false; return; }
      try {
        const r = await Auth.apiFetch('/api/v1/lesson-notes/?lesson=' + L.id);
        if (r && r.ok) {
          const d = await r.json();
          this.notes = d.results || d;
        }
      } catch {}
      this.loadingNotes = false;
    },

    grabTime() {
      const t = window.LessonMedia.time();
      this.attachTime = t > 0 ? Math.floor(t) : null;
    },

    async addNote() {
      const text = this.composer.trim();
      if (!text || this.savingNote) return;
      this.savingNote = true; this.noteError = '';
      try {
        const r = await Auth.apiFetchQueued('/api/v1/lesson-notes/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            lesson: window.__lesson.id, content: text,
            video_timestamp_seconds: this.attachTime,
          }),
        }, { kind: 'note_create' });
        if (r && r.queued) {
          this.notes.unshift({ id: 'tmp-' + r.client_id, content: text,
                               video_timestamp_seconds: this.attachTime,
                               created_at: new Date().toISOString(), __pending: true });
          this.composer = ''; this.attachTime = null;
          this.savingNote = false;
          return;
        }
        if (r && r.ok) {
          this.notes.unshift(await r.json());
          this.composer = ''; this.attachTime = null;
        } else this.noteError = 'Could not save note.';
      } catch { this.noteError = 'Network error.'; }
      this.savingNote = false;
    },

    startEdit(n) { this.editingId = n.id; this.editText = n.content; },
    async saveEdit(n) {
      const text = this.editText.trim();
      if (!text) return;
      // A still-pending (unsynced) note has no server id yet — update locally only.
      if (String(n.id).startsWith('tmp-')) { n.content = text; this.editingId = null; return; }
      try {
        const r = await Auth.apiFetchQueued('/api/v1/lesson-notes/' + n.id + '/', {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ content: text }),
        }, { kind: 'note_update' });
        if (r && r.queued) { n.content = text; n.__pending = true; }
        else if (r && r.ok) { const u = await r.json(); Object.assign(n, u); }
      } catch {}
      this.editingId = null;
    },

    async deleteNote(n) {
      const idx = this.notes.indexOf(n);
      this.notes.splice(idx, 1);
      // A still-pending note isn't on the server — dropping it locally is enough.
      if (String(n.id).startsWith('tmp-')) return;
      try {
        const r = await Auth.apiFetchQueued('/api/v1/lesson-notes/' + n.id + '/',
          { method: 'DELETE' }, { kind: 'note_delete' });
        if (!r || (!r.ok && !r.queued)) this.notes.splice(idx, 0, n);
      } catch { this.notes.splice(idx, 0, n); }
    },

    exportNotes() {
      const L = window.__lesson || {};
      let md = `# Notes — ${L.title || 'Lesson'}\n\n`;
      for (const n of [...this.notes].reverse()) {
        md += '## ' + new Date(n.created_at).toLocaleString();
        if (n.video_timestamp_seconds != null) md += ` (@ ${fmtTime(n.video_timestamp_seconds)})`;
        md += '\n\n' + n.content + '\n\n';
      }
      downloadBlob((L.slug || 'notes') + '-notes.md', md, 'text/markdown');
    },

    fmt(t) { return fmtTime(t); },
    relDate(d) {
      try {
        const diff = (Date.now() - new Date(d).getTime()) / 1000;
        if (diff < 90) return 'just now';
        if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
        if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
        return new Date(d).toLocaleDateString(document.documentElement.lang || undefined, { day: 'numeric', month: 'short' });
      } catch { return ''; }
    },
  };
}

/* ════════════════════════════════════════════════════════════════
   Flashcards panel (per lesson; review grading flows through the
   WS4 offline outbox so it works offline — review mode added in Task 5)
════════════════════════════════════════════════════════════════ */
function flashcardsPanel() {
  return {
    cards: [], loading: true, adding: false, generating: false,
    newFront: '', newBack: '', fcError: '',
    review: { active: false, queue: [], idx: 0, flipped: false, done: false },

    init() {
      this.load();
      if (window.__fcCourseReview) {
        const slug = window.__fcCourseReview; window.__fcCourseReview = false;
        this.startCourseReview(slug);
      }
      this._onSynced = () => this.load();
      document.addEventListener('al:synced', this._onSynced);
      this._onSwap = () => {
        document.removeEventListener('al:synced', this._onSynced);
        if (this._onKey) document.removeEventListener('keydown', this._onKey);
        window.__flashcardReview = false;
      };
      // once: panel is per-lesson; a fresh instance mounts after each swap.
      window.addEventListener('lesson-swap', this._onSwap, { once: true });
    },

    async load() {
      // This pane is x-show (always in the DOM), so init() can fire before lessonPlayer
      // sets window.__lesson. Fall back to the lesson id in the URL (/lessons/<id>/),
      // which is current on both initial load and after a pushState SPA navigation.
      const id = (window.__lesson || {}).id ||
        window.location.pathname.split('/').filter(Boolean).pop();
      if (!id) { this.loading = false; return; }
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/?lesson=' + id);
        if (r && r.ok) { const d = await r.json(); this.cards = d.results || d; }
      } catch {}
      this.loading = false;
    },

    async startCourseReview(slug) {
      try {
        // The pane can init before lessonPlayer finishes loading the lesson, so the
        // flag may still be `true` rather than the real slug. Wait briefly for the
        // course slug so the queue is correctly course-scoped (not all-courses).
        let courseSlug = (slug === true) ? '' : slug;
        for (let i = 0; i < 40 && !courseSlug; i++) {
          courseSlug = (window.__lesson || {}).course_slug || '';
          if (!courseSlug) await new Promise((r) => setTimeout(r, 50));
        }
        if (!courseSlug) return;   // can't scope → skip rather than show a misleading queue
        const r = await Auth.apiFetch('/api/v1/flashcards/?course=' + courseSlug + '&due=1');
        if (r && r.ok) { const d = await r.json(); this.startReview(d.results || d); }
      } catch {}
    },

    dueCards() {
      const now = Date.now();
      return this.cards.filter((c) => new Date(c.due_at).getTime() <= now);
    },
    dueLabel(c) {
      const due = new Date(c.due_at).getTime();
      if (due <= Date.now()) return 'Due now';
      const days = Math.ceil((due - Date.now()) / 86400000);
      return 'Due in ' + days + ' day' + (days === 1 ? '' : 's');
    },

    async addCard() {
      const front = this.newFront.trim(), back = this.newBack.trim();
      if (!front || !back) return;
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lesson: window.__lesson.id, front, back }),
        });
        if (r && r.ok) { this.cards.push(await r.json()); this.newFront = ''; this.newBack = ''; this.adding = false; }
        else this.fcError = 'Could not save card.';
      } catch { this.fcError = 'Network error.'; }
    },

    async deleteCard(c) {
      const idx = this.cards.indexOf(c);
      this.cards.splice(idx, 1);
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/' + c.id + '/', { method: 'DELETE' });
        if (!r || !r.ok) this.cards.splice(idx, 0, c);
      } catch { this.cards.splice(idx, 0, c); }
    },

    async generate() {
      if (this.generating) return;
      if (!navigator.onLine) { this.fcError = 'Generation needs a connection.'; return; }
      this.generating = true; this.fcError = '';
      const model = localStorage.getItem('al_ai_model') || undefined;
      try {
        const r = await Auth.apiFetch('/api/v1/lessons/' + window.__lesson.id + '/generate_flashcards/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(model ? { model } : {}),
        });
        if (r && r.ok) {
          const made = await r.json();
          this.cards = this.cards.concat(made);
          this.$dispatch('al:toast', { message: 'Added ' + made.length + ' AI flashcards.' });
        } else {
          const d = r ? await r.json().catch(() => ({})) : {};
          this.fcError = d.detail || 'Could not generate flashcards.';
          this.$dispatch('al:toast', { message: this.fcError, type: 'error' });
        }
      } catch { this.fcError = 'The AI tutor is unavailable right now.'; }
      this.generating = false;
    },

    startReview(queue) {
      const q = queue || this.dueCards();
      if (!q.length) { this.$dispatch('al:toast', { message: 'No cards due — nothing to review.' }); return; }
      // Remove any prior listener before registering a new one (double-call safety).
      if (this._onKey) document.removeEventListener('keydown', this._onKey);
      this.review = { active: true, queue: q.slice(), idx: 0, flipped: false, done: false };
      window.__flashcardReview = true;
      this._onKey = (e) => this.onReviewKey(e);
      document.addEventListener('keydown', this._onKey);
    },
    endReview() {
      this.review.active = false;
      window.__flashcardReview = false;
      if (this._onKey) document.removeEventListener('keydown', this._onKey);
    },
    currentCard() { return this.review.queue[this.review.idx] || null; },
    flip() { this.review.flipped = !this.review.flipped; },

    async grade(g) {
      const card = this.currentCard();
      if (!card) return;
      // Route through the offline outbox; the server applies SM-2 (idempotent via client_id).
      Auth.apiFetchQueued('/api/v1/flashcards/' + card.id + '/review/', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ grade: g }),
      }, { kind: 'flashcard_review' }).catch(() => {});   // fire-and-forget; failures queue to outbox
      // Advance the session WITHOUT recomputing SM-2 in JS (backend is authoritative).
      this.review.idx += 1;
      this.review.flipped = false;
      if (this.review.idx >= this.review.queue.length) {
        this.review.done = true;
        window.__flashcardReview = false;
        if (this._onKey) document.removeEventListener('keydown', this._onKey);
      }
    },

    onReviewKey(e) {
      if (!this.review.active || this.review.done) return;
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || e.target.isContentEditable) return;
      // Space/Enter reveals the answer; it never flips back (grade keys take over).
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); if (!this.review.flipped) this.flip(); return; }
      if (!this.review.flipped) return;
      const map = { '1': 'again', '2': 'hard', '3': 'good', '4': 'easy' };
      if (map[e.key]) { e.preventDefault(); this.grade(map[e.key]); }
    },
  };
}

/* ════════════════════════════════════════════════════════════════
   Discussion panel
════════════════════════════════════════════════════════════════ */
function discussionPanel() {
  return {
    posts: [], loadingDisc: true, question: '', posting: false, discError: '',
    replyFor: null, replyText: '',

    isMod() {
      const u = (typeof Auth !== 'undefined' && Auth.getUser()) || {};
      return ['teacher', 'admin', 'superadmin'].includes(u.role) || u.is_staff;
    },
    myEmail() {
      const u = (typeof Auth !== 'undefined' && Auth.getUser()) || {};
      return u.email || '';
    },

    async loadDiscussion() {
      const L = window.__lesson || {};
      if (!L.id) { this.loadingDisc = false; return; }
      try {
        const r = await Auth.apiFetch('/api/v1/lesson-discussions/?lesson=' + L.id);
        if (r && r.ok) {
          const d = await r.json();
          this.posts = this.sortPosts(d.results || d);
          this.emitCount();
        }
      } catch {}
      this.loadingDisc = false;
    },

    sortPosts(list) {
      return list.sort((a, b) => {
        const aAcc = (a.replies || []).some(r => r.is_accepted) || a.is_accepted;
        const bAcc = (b.replies || []).some(r => r.is_accepted) || b.is_accepted;
        if (aAcc !== bAcc) return aAcc ? -1 : 1;
        if (b.upvotes !== a.upvotes) return b.upvotes - a.upvotes;
        return new Date(b.created_at) - new Date(a.created_at);
      });
    },

    emitCount() {
      const n = this.posts.reduce((a, p) => a + 1 + (p.replies || []).length, 0);
      window.dispatchEvent(new CustomEvent('disc-count', { detail: n }));
    },

    async postQuestion() {
      const text = this.question.trim();
      if (!text || this.posting) return;
      this.posting = true; this.discError = '';
      try {
        const r = await Auth.apiFetch('/api/v1/lesson-discussions/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lesson: window.__lesson.id, body: text }),
        });
        if (r && r.ok) {
          const p = await r.json();
          p.replies = p.replies || [];
          this.posts.unshift(p);
          this.question = '';
          this.emitCount();
        } else this.discError = 'Could not post.';
      } catch { this.discError = 'Network error.'; }
      this.posting = false;
    },

    async postReply(post) {
      const text = this.replyText.trim();
      if (!text) return;
      try {
        const r = await Auth.apiFetch('/api/v1/lesson-discussions/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lesson: window.__lesson.id, body: text, parent: post.id }),
        });
        if (r && r.ok) {
          post.replies = post.replies || [];
          post.replies.push(await r.json());
          this.replyFor = null; this.replyText = '';
          this.emitCount();
        }
      } catch {}
    },

    async upvote(p) {
      // optimistic
      p.my_vote = !p.my_vote;
      p.upvotes += p.my_vote ? 1 : -1;
      try {
        const r = await Auth.apiFetch('/api/v1/lesson-discussions/' + p.id + '/upvote/', { method: 'POST' });
        if (r && r.ok) { const d = await r.json(); p.upvotes = d.upvotes; p.my_vote = d.my_vote; }
        else { p.my_vote = !p.my_vote; p.upvotes += p.my_vote ? 1 : -1; }
      } catch { p.my_vote = !p.my_vote; p.upvotes += p.my_vote ? 1 : -1; }
    },

    async accept(p) {
      try {
        const r = await Auth.apiFetch('/api/v1/lesson-discussions/' + p.id + '/accept/', { method: 'POST' });
        if (r && r.ok) { const d = await r.json(); p.is_accepted = d.is_accepted; this.posts = this.sortPosts(this.posts); }
      } catch {}
    },

    async deletePost(p, parent) {
      try {
        const r = await Auth.apiFetch('/api/v1/lesson-discussions/' + p.id + '/', { method: 'DELETE' });
        if (r && (r.ok || r.status === 204)) {
          if (parent) parent.replies = parent.replies.filter(x => x.id !== p.id);
          else this.posts = this.posts.filter(x => x.id !== p.id);
          this.emitCount();
        }
      } catch {}
    },

    canDelete(p) {
      const u = (typeof Auth !== 'undefined' && Auth.getUser()) || {};
      return this.isMod() || p.author_name === ((u.first_name || '') + ' ' + (u.last_name || '')).trim() || p.author_name === u.email;
    },

    relDate(d) {
      try {
        const diff = (Date.now() - new Date(d).getTime()) / 1000;
        if (diff < 90) return 'just now';
        if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
        if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
        return new Date(d).toLocaleDateString(document.documentElement.lang || undefined, { day: 'numeric', month: 'short' });
      } catch { return ''; }
    },
  };
}

/* ════════════════════════════════════════════════════════════════
   PDF.js reader
════════════════════════════════════════════════════════════════ */
const PDFJS_VER = '3.11.174';

// Kept outside Alpine state: reactive proxies break PDF.js private class fields.
let _pdfDoc = null;       // inline media-stage reader
let _popPdfDoc = null;    // pop-out preview reader
let _popPdfToken = 0;     // cancels superseded popup renders
let _popDocToken = 0;     // Word pop-out: cancels superseded renders
let _popSlidesToken = 0;  // PowerPoint pop-out: cancels superseded renders
let _popPptx = null;      // pptx-preview instance for the pop-out

async function loadPdfJs() {
  if (!window.pdfjsLib) {
    await _injectScript(`/static/vendor/pdfjs-${PDFJS_VER}/pdf.min.js`);
  }
  // Cross-origin worker URLs can't be constructed directly; load via same-origin blob.
  if (!pdfjsLib.GlobalWorkerOptions.workerSrc) {
    const wsrc = `/static/vendor/pdfjs-${PDFJS_VER}/pdf.worker.min.js`;
    try {
      const code = await (await fetch(wsrc)).text();
      pdfjsLib.GlobalWorkerOptions.workerSrc =
        URL.createObjectURL(new Blob([code], { type: 'text/javascript' }));
    } catch { pdfjsLib.GlobalWorkerOptions.workerSrc = wsrc; }
  }
}

function pdfReader() {
  return {
    numPages: 0, curPage: 1, zoom: 1, fitWidth: true,
    failed: false, loadingPdf: true, reading: false,
    pdfSearch: '', hits: [], hitIdx: -1, searching: false, textIndex: null,
    _renderToken: 0,
    _imageTier: 'hd', prerendered: false, searchDisabled: false, pages: [],
    _pollTimer: null, _pollDelay: 1200, _pollTries: 0,

    async setupPdf() {
      const L = window.__lesson || {};
      this.url = L.pdf_file;
      this.lessonId = L.id || (document.querySelector('[data-lesson-id]') || {}).dataset?.lessonId;
      if (!this.url) { this.loadingPdf = false; return; }

      // Resolved once at setup, not reactive to later network changes — a
      // PDF a student is reading is static paginated content, not a stream
      // they're mid-buffering. Mirrors slidesReader()::setupSlides().
      const netTier = window.AlNetwork ? window.AlNetwork.effectiveTier() : 'sd';
      this._imageTier = (netTier === 'audio' || netTier === 'text') ? 'low' : netTier;

      // Runs once for BOTH modes — owns the Escape-exits-reading listener and
      // the lesson-swap teardown (poll timer, ResizeObserver, keydown).
      this._bindPdfLifecycle();

      if (this._imageTier === 'hd') {
        await this._setupLivePdfJs();
      } else {
        await this._setupPrerendered();
      }
    },

    _bindPdfLifecycle() {
      this._onEsc = (e) => {
        if (e.key === 'Escape' && this.reading) this.reading = false;
      };
      document.addEventListener('keydown', this._onEsc);
      this._onSwap = () => {
        document.removeEventListener('keydown', this._onEsc);
        clearTimeout(this._pollTimer);
        try { this._ro && this._ro.disconnect(); } catch {}
        clearTimeout(this._roT);
        window.removeEventListener('lesson-swap', this._onSwap);
      };
      window.addEventListener('lesson-swap', this._onSwap);
    },

    async _setupLivePdfJs() {
      try {
        await loadPdfJs();
        _pdfDoc = await pdfjsLib.getDocument(this.url).promise;
        this.numPages = _pdfDoc.numPages;
        this.loadingPdf = false;
        await this.renderAll();
        this.watchScroll();
        this.watchResize();
      } catch (e) {
        console.warn('PDF.js failed, falling back to iframe:', e);
        this.failed = true; this.loadingPdf = false;
      }
    },

    async _setupPrerendered() {
      this.prerendered = true;
      this.searchDisabled = true;
      // A previous hd lesson's live doc must not survive into this reader —
      // renderAll()/toggleReading() key off the module-level _pdfDoc.
      _pdfDoc = null;
      if (!this.lessonId) { this.failed = true; this.loadingPdf = false; return; }
      try {
        const r = await Auth.apiFetch('/api/v1/lessons/' + this.lessonId + '/slides/');
        if (!r) throw new Error('no response');
        const d = await r.json();

        if (d.status === 'ready' || (d.slides && d.count)) {
          this.pages = d.slides || [];
          this.numPages = d.count || this.pages.length;
          this.loadingPdf = false;
          this._renderPrerendered();
          this.watchScroll();
          this._watchPrerenderedResize();   // sets this._ro — the shared _onSwap disconnects it
          return;
        }

        if (d.status === 'failed') {
          if (d.error === 'pdf_too_large') {
            // No image deck exists (server ceiling) — the honest degrade is
            // the live reader with range-request lazy page loading. Search
            // comes back with it.
            this.prerendered = false;
            this.searchDisabled = false;
            this._imageTier = 'hd';
            await this._setupLivePdfJs();
          } else {
            this.failed = true;          // -> existing <iframe x-show="failed">
            this.loadingPdf = false;
          }
          return;
        }

        // processing — poll with backoff (same shape as slidesReader::_poll)
        this._pollTries++;
        if (this._pollTries > 40) { this.failed = true; this.loadingPdf = false; return; }
        this._pollDelay = Math.min(3000, this._pollDelay + 200);
        this._pollTimer = setTimeout(() => this._setupPrerendered(), this._pollDelay);
      } catch (e) {
        // Poll failed (typically offline) — degrade to the live PDF.js reader
        // against the service-worker-cached file, not the bare iframe.
        // _setupLivePdfJs()'s own catch keeps this.failed = true as the final rung.
        console.warn('PDF prerendered poll failed', e);
        this.prerendered = false; this.searchDisabled = false; this._imageTier = 'hd';
        await this._setupLivePdfJs();
      }
    },

    _renderPrerendered() {
      const cont = this.container();          // #pdf-pages
      if (!cont) return;
      cont.innerHTML = '';
      this.pages.forEach((s) => {
        const src = (s.images && (s.images[this._imageTier] || s.images.sd || s.images.hd)) || '';
        const img = document.createElement('img');
        img.id = 'pdf-page-' + s.index;
        img.className = 'pdf-canvas';        // reuse: watchScroll()/goPage() query .pdf-canvas
        img.loading = 'lazy';
        img.alt = 'Page ' + s.index;
        img.src = src;
        img.dataset.w = (s.dims && s.dims[this._imageTier] && s.dims[this._imageTier].w) || 0;
        img.dataset.h = (s.dims && s.dims[this._imageTier] && s.dims[this._imageTier].h) || 0;
        // Reserve height before the lazy image loads so #pdf-scroll doesn't
        // collapse and watchScroll()'s curPage tracking stays honest on slow links.
        const d = s.dims && (s.dims[this._imageTier] || s.dims.sd || s.dims.hd);
        if (d && d.w && d.h) img.style.aspectRatio = d.w + ' / ' + d.h;
        cont.appendChild(img);
      });
      this._sizePrerendered();
    },

    // Same fit-width / manual-zoom math renderAll() uses for canvases, applied
    // as CSS on the fixed-resolution <img> (no re-render — one resolution per
    // tier; zooming past native res will look soft, an accepted tradeoff).
    // Fit-width target: a 32px margin around the page on desktop; phones use
    // the whole width (the scroller's 8px padding is already the edge).
    _fitAvail(cont) {
      const phone = window.matchMedia('(max-width:767px), (orientation:landscape) and (max-height:540px)').matches;
      return cont.clientWidth - (phone ? 0 : 32);
    },
    _sizePrerendered() {
      const cont = this.container();
      if (!cont) return;
      const avail = this._fitAvail(cont);
      cont.querySelectorAll('.pdf-canvas').forEach((img) => {
        const nativeW = parseFloat(img.dataset.w) || avail;
        const w = this.fitWidth ? avail : nativeW * this.zoom;
        img.style.width = Math.max(120, w) + 'px';
        img.style.height = 'auto';
      });
    },

    _watchPrerenderedResize() {
      const frame = document.getElementById('pdf-frame');
      if (!frame || !window.ResizeObserver) return;
      this._lastW = frame.clientWidth;
      this._ro = new ResizeObserver(() => {
        const w = frame.clientWidth;
        if (Math.abs(w - this._lastW) < 6) return;
        this._lastW = w;
        clearTimeout(this._roT);
        this._roT = setTimeout(() => { if (this.fitWidth) this._sizePrerendered(); }, 160);
      });
      this._ro.observe(frame);
    },

    container() { return document.getElementById('pdf-pages'); },

    async renderAll() {
      const token = ++this._renderToken;
      const cont = this.container();
      if (!cont || !_pdfDoc) return;
      cont.innerHTML = '';
      const first = await _pdfDoc.getPage(1);
      const baseVp = first.getViewport({ scale: 1 });
      const scale = this.fitWidth
        ? Math.max(0.4, this._fitAvail(cont) / baseVp.width)
        : this.zoom;
      this.zoom = scale;
      for (let p = 1; p <= this.numPages; p++) {
        if (token !== this._renderToken) return;   // superseded by newer render
        const page = await _pdfDoc.getPage(p);
        const vp = page.getViewport({ scale });
        const canvas = document.createElement('canvas');
        canvas.id = 'pdf-page-' + p;
        canvas.width = vp.width * (window.devicePixelRatio || 1);
        canvas.height = vp.height * (window.devicePixelRatio || 1);
        canvas.style.width = vp.width + 'px';
        canvas.style.height = vp.height + 'px';
        canvas.className = 'pdf-canvas';
        cont.appendChild(canvas);
        const ctx = canvas.getContext('2d');
        ctx.scale(window.devicePixelRatio || 1, window.devicePixelRatio || 1);
        await page.render({ canvasContext: ctx, viewport: vp }).promise;
      }
    },

    // Re-fit pages whenever the frame's width changes — sidebar collapse,
    // drag-resize, maximize, split screen, window resize. Debounced; the
    // render token cancels superseded passes mid-flight.
    watchResize() {
      const frame = document.getElementById('pdf-frame');
      if (!frame || !window.ResizeObserver) return;
      this._lastW = frame.clientWidth;
      this._ro = new ResizeObserver(() => {
        const w = frame.clientWidth;
        if (Math.abs(w - this._lastW) < 6) return;   // scrollbar jitter guard
        this._lastW = w;
        clearTimeout(this._roT);
        this._roT = setTimeout(() => { if (this.fitWidth) this.renderAll(); }, 160);
      });
      this._ro.observe(frame);
    },

    startRz(e, mode) { _dragResize(e, e.target.closest('.pdf-frame'), mode); },

    watchScroll() {
      const cont = document.getElementById('pdf-scroll');
      if (!cont) return;
      cont.addEventListener('scroll', () => {
        const canvases = cont.querySelectorAll('.pdf-canvas');
        let best = 1, bestDist = Infinity;
        canvases.forEach((c, i) => {
          const d = Math.abs(c.getBoundingClientRect().top - cont.getBoundingClientRect().top);
          if (d < bestDist) { bestDist = d; best = i + 1; }
        });
        this.curPage = best;
      }, { passive: true });
    },

    goPage(p) {
      p = Math.min(this.numPages, Math.max(1, parseInt(p) || 1));
      this.curPage = p;
      const c = document.getElementById('pdf-page-' + p);
      if (c) c.scrollIntoView({ block: 'start', behavior: 'smooth' });
    },

    async zoomBy(f) {
      this.fitWidth = false;
      this.zoom = Math.min(3, Math.max(0.4, this.zoom * f));
      if (this.prerendered) { this._sizePrerendered(); return; }
      await this.renderAll();
    },
    async fitToWidth() {
      this.fitWidth = true;
      if (this.prerendered) { this._sizePrerendered(); return; }
      await this.renderAll();
    },

    async buildTextIndex() {
      if (this.textIndex) return;
      const idx = [];
      for (let p = 1; p <= this.numPages; p++) {
        const page = await _pdfDoc.getPage(p);
        const tc = await page.getTextContent();
        idx.push({ page: p, text: tc.items.map(i => i.str).join(' ') });
      }
      this.textIndex = idx;
    },

    async runSearch() {
      if (this.searchDisabled) return;
      const q = this.pdfSearch.trim().toLowerCase();
      this.hits = []; this.hitIdx = -1;
      if (!q) return;
      this.searching = true;
      try {
        await this.buildTextIndex();
        for (const pg of this.textIndex) {
          let pos = pg.text.toLowerCase().indexOf(q);
          while (pos !== -1) {
            this.hits.push({
              page: pg.page,
              snippet: '…' + pg.text.slice(Math.max(0, pos - 30), pos + q.length + 30).trim() + '…',
            });
            pos = pg.text.toLowerCase().indexOf(q, pos + q.length);
          }
        }
        if (this.hits.length) this.jumpHit(0);
      } catch {}
      this.searching = false;
    },

    jumpHit(i) {
      if (!this.hits.length) return;
      this.hitIdx = ((i % this.hits.length) + this.hits.length) % this.hits.length;
      this.goPage(this.hits[this.hitIdx].page);
    },

    toggleReading() {
      this.reading = !this.reading;
      if (this.prerendered) { this.$nextTick(() => this._sizePrerendered()); return; }
      this.$nextTick(() => this.renderAll());
    },
    pdfFullscreen() {
      const el = document.getElementById('pdf-frame');
      if (alFsEl()) document.exitFullscreen();
      else if (el) el.requestFullscreen().catch(() => {});
    },
  };
}

/* ════════════════════════════════════════════════════════════════
   epub.js reader — 'ebook' lessons + pop-out preview
════════════════════════════════════════════════════════════════ */
const EPUBJS_VER = '0.3.93';

// Kept outside Alpine state: reactive proxies break epub.js internals
// (same class of bug as PDF.js private fields).
let _epubBook = null, _epubRendition = null;       // inline media-stage reader
let _popEpubBook = null, _popEpubRendition = null; // pop-out preview reader

function _injectScript(src) {
  return new Promise((res, rej) => {
    const s = document.createElement('script');
    s.src = src; s.onload = res; s.onerror = rej;
    document.head.appendChild(s);
  });
}

/* Drag-resize a .pdf-frame by its edge/corner handles. mode: 'w', 'h', or 'wh'.
   Only sets inline width/height — the frame's ResizeObserver re-fits content. */
function _dragResize(e, frame, mode) {
  if (!frame) return;
  e.preventDefault();
  const handle = e.target;
  handle.classList.add('rz-active');
  const r = frame.getBoundingClientRect();
  const sw = r.width, sh = r.height, sx = e.clientX, sy = e.clientY;
  const maxW = (frame.parentElement && frame.parentElement.clientWidth) || window.innerWidth;
  const move = (ev) => {
    if (mode.indexOf('w') !== -1)
      frame.style.width = Math.round(Math.max(320, Math.min(maxW, sw + ev.clientX - sx))) + 'px';
    if (mode.indexOf('h') !== -1)
      frame.style.height = Math.round(Math.max(260, Math.min(window.innerHeight - 70, sh + ev.clientY - sy))) + 'px';
  };
  const up = () => {
    handle.classList.remove('rz-active');
    document.removeEventListener('pointermove', move);
    document.removeEventListener('pointerup', up);
    document.removeEventListener('pointercancel', up);
  };
  document.addEventListener('pointermove', move);
  document.addEventListener('pointerup', up);
  document.addEventListener('pointercancel', up);
}

/* The lesson dock (prev / lessons / next) can be dragged by its grip where it
   floats — the desktop pill and the landscape-phone rail. The spot is kept per
   layout, per user, on this device (fractions of the viewport, re-clamped on
   resize); double-click the grip or press Home to put it back. The portrait
   phone bar is pinned to the bottom edge and never moves. */
const LP_DOCK_LAND = '(orientation:landscape) and (max-height:540px)';
const LP_DOCK_BAR = '(max-width:900px)';
function lpDock() {
  return {
    init() {
      this._reapply = () => this.applyDockPos();
      window.addEventListener('resize', this._reapply);
      // Covers x-show (lesson loaded) and orientation/layout switches.
      this._ro = new ResizeObserver(this._reapply);
      this._ro.observe(this.$root);
    },
    destroy() {
      window.removeEventListener('resize', this._reapply);
      if (this._ro) this._ro.disconnect();
    },
    _dockMode() {
      if (window.matchMedia(LP_DOCK_LAND).matches) return 'land';
      return window.matchMedia(LP_DOCK_BAR).matches ? null : 'desk';
    },
    _dockSaved() {
      try { return JSON.parse(localStorage.getItem(Auth.userKey('al-lp-dock')) || '{}') || {}; }
      catch (e) { return {}; }
    },
    _dockStore(all) {
      try {
        const k = Auth.userKey('al-lp-dock');
        if (k) localStorage.setItem(k, JSON.stringify(all));
      } catch (e) { /* private mode: position just isn't remembered */ }
    },
    _clearDockStyle() {
      ['left', 'top', 'right', 'bottom', 'transform'].forEach((p) => { this.$root.style[p] = ''; });
    },
    _placeDock(x, y) {
      const el = this.$root, r = el.getBoundingClientRect(), m = 4;
      x = Math.min(Math.max(m, x), window.innerWidth - r.width - m);
      y = Math.min(Math.max(m, y), window.innerHeight - r.height - m);
      Object.assign(el.style, { left: x + 'px', top: y + 'px', right: 'auto', bottom: 'auto', transform: 'none' });
    },
    applyDockPos() {
      const mode = this._dockMode();
      const pos = mode && this._dockSaved()[mode];
      if (!pos) { this._clearDockStyle(); return; }
      this._placeDock(pos.x * window.innerWidth, pos.y * window.innerHeight);
    },
    _rememberDock() {
      const mode = this._dockMode();
      if (!mode) return;
      const r = this.$root.getBoundingClientRect(), all = this._dockSaved();
      all[mode] = { x: r.left / window.innerWidth, y: r.top / window.innerHeight };
      this._dockStore(all);
    },
    startDockDrag(e) {
      if (!this._dockMode() || e.button > 0) return;
      e.preventDefault();
      const el = this.$root, grip = e.currentTarget, r = el.getBoundingClientRect();
      const dx = e.clientX - r.left, dy = e.clientY - r.top;
      grip.setPointerCapture(e.pointerId);
      el.classList.add('lp-dock-dragging');
      const move = (ev) => this._placeDock(ev.clientX - dx, ev.clientY - dy);
      const up = () => {
        grip.removeEventListener('pointermove', move);
        grip.removeEventListener('pointerup', up);
        grip.removeEventListener('pointercancel', up);
        el.classList.remove('lp-dock-dragging');
        this._rememberDock();
      };
      grip.addEventListener('pointermove', move);
      grip.addEventListener('pointerup', up);
      grip.addEventListener('pointercancel', up);
    },
    nudgeDock(e) {
      const step = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }[e.key];
      if (e.key === 'Home') { e.preventDefault(); this.resetDock(); return; }
      if (!step || !this._dockMode()) return;
      e.preventDefault();
      const r = this.$root.getBoundingClientRect();
      this._placeDock(r.left + step[0], r.top + step[1]);
      this._rememberDock();
    },
    resetDock() {
      const mode = this._dockMode(), all = this._dockSaved();
      if (mode) { delete all[mode]; this._dockStore(all); }
      this._clearDockStyle();
    },
  };
}

async function loadEpubJs() {
  if (window.ePub) return;
  if (!window.JSZip)
    await _injectScript('/static/vendor/jszip-3.10.1.min.js');
  await _injectScript(`/static/vendor/epubjs-${EPUBJS_VER}.min.js`);
}

function epubReader() {
  return {
    loadingEpub: true, epubFailed: false, reading: false,
    chapters: [], spinePos: 0, spineTotal: 0,
    fontPct: parseInt(localStorage.getItem('al_epub_font') || '100', 10) || 100,

    async setupEpub() {
      const L = window.__lesson || {};
      if (!L.epub_file) { this.loadingEpub = false; return; }
      try {
        await loadEpubJs();
        const view = document.getElementById('epub-view');
        if (!view) { this.loadingEpub = false; return; }
        _epubBook = ePub(L.epub_file);
        _epubRendition = _epubBook.renderTo(view, {
          width: '100%', height: '100%', flow: 'paginated', spread: 'none',
        });
        _epubRendition.themes.fontSize(this.fontPct + '%');
        _epubRendition.themes.default({
          'html': { 'margin': '0 !important', 'padding': '0 !important', 'height': '100% !important' },
          'body': { 'margin': '0 auto !important', 'padding': '0 8px !important', 'max-width': '100% !important', 'box-sizing': 'border-box !important' },
        });
        const posKey = 'al_epub_pos_' + L.id;
        _epubRendition.on('relocated', (loc) => {
          this.spinePos = (loc.start && loc.start.index + 1) || 0;
          try { localStorage.setItem(posKey, loc.start.cfi); } catch {}
        });
        await _epubRendition.display(localStorage.getItem(posKey) || undefined);
        const nav = await _epubBook.loaded.navigation;
        this.chapters = (nav.toc || []).map((t) => ({ href: t.href, label: (t.label || '').trim() }));
        this.spineTotal = (_epubBook.spine && _epubBook.spine.length) || 0;
        this.loadingEpub = false;

        // Arrow keys page the book (plain arrows; Alt+arrows still switch lessons).
        // epub.js re-emits keydown from inside its iframe, so register on both.
        window.__epubActive = true;
        this._onKey = (e) => {
          if (e.key === 'Escape' && this.reading) { this.reading = false; return; }
          const tag = (e.target && e.target.tagName || '').toLowerCase();
          if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
          if (e.ctrlKey || e.metaKey || e.altKey) return;
          if (e.key === 'ArrowLeft') this.prevPage();
          else if (e.key === 'ArrowRight') this.nextPage();
        };
        document.addEventListener('keydown', this._onKey);
        _epubRendition.on('keydown', this._onKey);

        // Resize the rendition with its container (sidebar collapse,
        // drag-resize, maximize, window resize). Debounced.
        const frame = view.closest('.pdf-frame');
        if (frame && window.ResizeObserver) {
          this._lastW = frame.clientWidth; this._lastH = frame.clientHeight;
          this._ro = new ResizeObserver(() => {
            const w = frame.clientWidth, h = frame.clientHeight;
            if (Math.abs(w - this._lastW) < 4 && Math.abs(h - this._lastH) < 4) return;
            this._lastW = w; this._lastH = h;
            clearTimeout(this._roT);
            this._roT = setTimeout(() => {
              try { _epubRendition && _epubRendition.resize(view.clientWidth, view.clientHeight); } catch {}
            }, 160);
          });
          this._ro.observe(frame);
        }

        this._onSwap = () => {
          try { _epubRendition && _epubRendition.destroy(); } catch {}
          try { _epubBook && _epubBook.destroy(); } catch {}
          _epubRendition = _epubBook = null;
          window.__epubActive = false;
          document.removeEventListener('keydown', this._onKey);
          try { this._ro && this._ro.disconnect(); } catch {}
          clearTimeout(this._roT);
          window.removeEventListener('lesson-swap', this._onSwap);
        };
        window.addEventListener('lesson-swap', this._onSwap);
      } catch (e) {
        console.warn('epub.js failed:', e);
        this.epubFailed = true; this.loadingEpub = false;
      }
    },

    prevPage() { if (_epubRendition) _epubRendition.prev(); },
    nextPage() { if (_epubRendition) _epubRendition.next(); },
    goChapter(href) { if (href && _epubRendition) _epubRendition.display(href); },
    toggleReading() { this.reading = !this.reading; },   // RO handles the re-fit
    startRz(e, mode) { _dragResize(e, e.target.closest('.pdf-frame'), mode); },
    setFont(d) {
      this.fontPct = Math.min(200, Math.max(60, this.fontPct + d));
      try { localStorage.setItem('al_epub_font', String(this.fontPct)); } catch {}
      if (_epubRendition) _epubRendition.themes.fontSize(this.fontPct + '%');
    },
  };
}

/* ════════════════════════════════════════════════════════════════
   Word (.docx) reader — docx-preview, client-side (offline-first)
════════════════════════════════════════════════════════════════ */
const DOCX_PREVIEW_VER = '0.3.2';

async function loadDocxPreview() {
  if (window.docx && window.docx.renderAsync) return;
  if (!window.JSZip)
    await _injectScript('/static/vendor/jszip-3.10.1.min.js');
  await _injectScript(`/static/vendor/docx-preview-${DOCX_PREVIEW_VER}.min.js`);
}

function docReader() {
  return {
    loadingDoc: true, docFailed: false, reading: false, zoom: 100,

    async setupDoc() {
      const L = window.__lesson || {};
      if (!L.doc_file) { this.loadingDoc = false; return; }
      try {
        await loadDocxPreview();
        const view = document.getElementById('doc-view');
        if (!view) { this.loadingDoc = false; return; }
        const blob = await (await fetch(L.doc_file)).blob();
        await window.docx.renderAsync(blob, view, null, {
          className: 'docx', inWrapper: true, ignoreWidth: false,
          breakPages: true, experimental: true,
        });
        this.applyZoom();
        this.loadingDoc = false;

        this._onEsc = (e) => { if (e.key === 'Escape' && this.reading) this.reading = false; };
        document.addEventListener('keydown', this._onEsc);
        this._onSwap = () => {
          document.removeEventListener('keydown', this._onEsc);
          window.removeEventListener('lesson-swap', this._onSwap);
        };
        window.addEventListener('lesson-swap', this._onSwap);
      } catch (e) {
        console.warn('docx-preview failed:', e);
        this.docFailed = true; this.loadingDoc = false;
      }
    },

    applyZoom() {
      const view = document.getElementById('doc-view');
      if (view) view.style.zoom = (this.zoom / 100).toString();
    },
    zoomBy(d) {
      this.zoom = Math.min(200, Math.max(60, this.zoom + d));
      this.applyZoom();
    },
    toggleReading() { this.reading = !this.reading; },
    startRz(e, mode) { _dragResize(e, e.target.closest('.pdf-frame'), mode); },
  };
}

/* ════════════════════════════════════════════════════════════════
   PowerPoint (.pptx) reader — pptx-preview, client-side (offline-first)
════════════════════════════════════════════════════════════════ */
const PPTX_PREVIEW_VER = '1.0.2';

// Kept outside Alpine state: the previewer holds non-serializable internals.
let _pptxPreviewer = null;

async function loadPptxPreview() {
  if (window.pptxPreview && window.pptxPreview.init) return;
  await _injectScript(`/static/vendor/pptx-preview-${PPTX_PREVIEW_VER}.umd.js`);
}

function slidesReader() {
  return {
    // status: 'loading' | 'processing' | 'ready' | 'failed' | 'fallback'
    status: 'loading',
    slides: [], aspect: 1.7778,
    cur: 1,                          // 1-based current slide
    zoomMode: 'fit',                 // 'fit' | 'custom'
    zoom: 1,                         // multiplier when zoomMode==='custom'
    // Phones start with the thumbnail strip hidden: the slide gets the space.
    showThumbs: !window.matchMedia('(max-width:767px), (orientation:landscape) and (max-height:540px)').matches,
    showNotes: false, showSearch: false,
    searchQ: '', searchHits: [],
    presenting: false,
    _pollTimer: null, _pollDelay: 1200, _pollTries: 0,
    _imageTier: 'sd',

    get total() { return this.slides.length; },
    get curSlide() {
      const s = this.slides[this.cur - 1] || {};
      if (!s.images) return s;  // pre-Slice-2-Slides manifest shape, or empty
      if (this.presenting) return { ...s, image: s.images.hd || s.images.sd || '' };
      return { ...s, image: s.images[this._imageTier] || s.images.sd || s.images.hd || '' };
    },

    async setupSlides() {
      const L = window.__lesson || {};
      this.lessonId = L.id || (document.querySelector('[data-lesson-id]') || {}).dataset?.lessonId;
      if (!this.lessonId) { this.status = 'failed'; return; }
      window.__slidesActive = true;   // arrows page slides, not lessons
      // Resolved once at setup, not reactive to later network changes —
      // slides are static paginated content, not a stream a user is
      // mid-buffering, so there's no "network degraded, drop tier now"
      // UX need the way there is for video/audio playback.
      const netTier = window.AlNetwork ? window.AlNetwork.effectiveTier() : 'sd';
      this._imageTier = (netTier === 'audio' || netTier === 'text') ? 'low' : netTier;  // neither has an image-tier equivalent; floor both to 'low'
      this._bindKeys();
      this._bindSwap();
      await this._poll();
    },

    async _poll() {
      try {
        const r = await Auth.apiFetch('/api/v1/lessons/' + this.lessonId + '/slides/');
        if (!r) throw new Error('no response');
        const d = await r.json();
        if (d.status === 'ready' || (d.slides && d.count)) {
          this.slides = d.slides || [];
          this.aspect = d.aspect || 1.7778;
          this.status = 'ready';
          this.cur = 1;
          this._cacheNear();
          return;
        }
        if (d.status === 'failed') { this._toFallback(); return; }
        this.status = 'processing';
        this._pollTries++;
        if (this._pollTries > 40) { this._toFallback(); return; }
        this._pollDelay = Math.min(3000, this._pollDelay + 200);
        this._pollTimer = setTimeout(() => this._poll(), this._pollDelay);
      } catch (e) {
        console.warn('slides poll failed', e);
        this._toFallback();
      }
    },

    _toFallback() {
      this.status = 'fallback';
      this.$nextTick(() => this.setupSlidesFallback());
    },

    async setupSlidesFallback() {
      const L = window.__lesson || {};
      if (!L.slides_file) { this.status = 'failed'; return; }
      try {
        await loadPptxPreview();
        const view = document.getElementById('slides-fallback-view');
        const scroll = document.getElementById('slides-fallback-scroll');
        if (!view || !scroll) return;
        const w = Math.max(480, (scroll.clientWidth || 720) - 24);
        _pptxPreviewer = window.pptxPreview.init(view, { width: w, height: Math.round(w * 0.5625) });
        const buf = await (await fetch(L.slides_file)).arrayBuffer();
        await _pptxPreviewer.preview(buf);
      } catch (e) {
        console.warn('pptx-preview fallback failed', e);
        this.status = 'failed';
      }
    },

    go(i) {
      if (!this.total) return;
      this.cur = Math.min(this.total, Math.max(1, i));
      this._cacheNear();
      this._announce();
    },
    prev() { this.go(this.cur - 1); },
    next() { this.go(this.cur + 1); },
    first() { this.go(1); },
    last() { this.go(this.total); },

    _cacheNear() {
      [this.cur - 1, this.cur, this.cur + 1].forEach(n => {
        const s = this.slides[n - 1];
        const url = s && s.images ? (s.images[this._imageTier] || s.images.sd || s.images.hd) : (s && s.image);
        if (url) { const im = new Image(); im.src = url; }
      });
    },
    _announce() {
      const live = document.getElementById('slides-live');
      if (live) live.textContent = 'Slide ' + this.cur + ' of ' + this.total;
    },

    fit() { this.zoomMode = 'fit'; this.zoom = 1; },
    zoom100() { this.zoomMode = 'custom'; this.zoom = 1; },
    zoomIn() {
      this.zoomMode = 'custom';
      this.zoom = Math.min(4, Math.round((this.zoom + 0.25) * 100) / 100);
    },
    zoomOut() {
      this.zoomMode = 'custom';
      this.zoom = Math.max(0.25, Math.round((this.zoom - 0.25) * 100) / 100);
    },
    get stageStyle() {
      if (this.presenting) {
        return 'width:100vw;height:100vh;max-width:100vw;max-height:100vh;object-fit:contain;';
      }
      if (this.zoomMode === 'fit') {
        return 'width:100%;height:100%;max-width:100%;max-height:100%;object-fit:contain;';
      }
      const stage = document.querySelector('.slides-stage');
      const img = document.querySelector('.slides-img');
      let asp = this.aspect || 1.7778;
      if (img && img.naturalWidth && img.naturalHeight) {
        asp = img.naturalWidth / img.naturalHeight;
      }
      const stageW = stage ? stage.clientWidth : 800;
      const stageH = stage ? stage.clientHeight : 500;
      let baseW = stageW, baseH = stageH;
      if (stageW && stageH) {
        if (stageW / stageH > asp) {
          baseH = stageH;
          baseW = stageH * asp;
        } else {
          baseW = stageW;
          baseH = stageW / asp;
        }
      }
      const w = Math.round(baseW * this.zoom);
      const h = Math.round(baseH * this.zoom);
      return 'width:' + w + 'px;height:' + h + 'px;max-width:none;max-height:none;object-fit:contain;flex-shrink:0;';
    },

    runSearch() {
      const q = (this.searchQ || '').trim().toLowerCase();
      if (!q) { this.searchHits = []; return; }
      this.searchHits = this.slides
        .filter(s => (s.text || '').toLowerCase().includes(q))
        .map(s => s.index);
      if (this.searchHits.length) this.go(this.searchHits[0]);
    },
    nextHit() {
      if (!this.searchHits.length) return;
      const after = this.searchHits.find(i => i > this.cur);
      this.go(after || this.searchHits[0]);
    },

    togglePresent() {
      const el = document.getElementById('slides-present');
      if (alFsEl()) { document.exitFullscreen(); return; }
      if (!el) return;
      el.requestFullscreen().then(() => {
        this.presenting = true;
        el.focus && el.focus();
      }).catch(() => {
        this.presenting = !this.presenting;
      });
    },
    stageClick(e) {
      const r = e.currentTarget.getBoundingClientRect();
      if ((e.clientX - r.left) / r.width > 0.4) this.next(); else this.prev();
    },

    _bindKeys() {
      this._onKey = (e) => {
        const tag = (e.target && e.target.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select') {
          if (e.key === 'Escape') { this.showSearch = false; e.target.blur(); }
          return;
        }
        if (e.ctrlKey || e.metaKey) return;
        switch (e.key) {
          case 'ArrowRight': case 'PageDown': case ' ': e.preventDefault(); this.next(); break;
          case 'ArrowLeft': case 'PageUp': case 'Backspace': e.preventDefault(); this.prev(); break;
          case 'Home': this.first(); break;
          case 'End': this.last(); break;
          case '+': case '=': e.preventDefault(); this.zoomIn(); break;
          case '-': case '_': e.preventDefault(); this.zoomOut(); break;
          case '0': e.preventDefault(); this.fit(); break;
          case 'f': case 'F': this.togglePresent(); break;
          case '/': e.preventDefault(); this.showSearch = true;
                    this.$nextTick(() => { const i = document.getElementById('slides-search-input'); i && i.focus(); }); break;
          case 'Escape': if (this.showSearch) this.showSearch = false; break;
        }
      };
      document.addEventListener('keydown', this._onKey);
      this._onFs = () => { this.presenting = !!alFsEl(); };
      document.addEventListener('fullscreenchange', this._onFs);
    },
    _bindSwap() {
      this._onSwap = () => {
        document.removeEventListener('keydown', this._onKey);
        document.removeEventListener('fullscreenchange', this._onFs);
        if (this._pollTimer) clearTimeout(this._pollTimer);
        _pptxPreviewer = null;
        window.__slidesActive = false;
        window.removeEventListener('lesson-swap', this._onSwap);
      };
      window.addEventListener('lesson-swap', this._onSwap);
    },
    startRz(e, mode) { _dragResize(e, e.target.closest('.pdf-frame'), mode); },
  };
}

/* ════════════════════════════════════════════════════════════════
   Quiz player (unchanged behavior)
════════════════════════════════════════════════════════════════ */
function quizPlayer() {
 return {
  quiz: {}, questions: [], phase: 'start', currentQ: 0,
  answers: {}, answered: false, timeLeft: 0, _timer: null,
  quizResult: null, submittingQuiz: false, loadingQuiz: false, quizError: '',
  submittedOffline: false, reviewing: false, canReview: false,

  initQuizSync() {
    // When the outbox drains, pull the graded result for a quiz taken offline.
    this._onSyncedQuiz = async () => {
      if (!this.submittedOffline || !this.quiz.id) return;
      const r = await Auth.apiFetch('/api/v1/quizzes/' + this.quiz.id + '/results/');
      if (r && r.ok) {
        const all = await r.json();
        if (all && all.length) { this.quizResult = all[0]; this._applyReview(this.quizResult); this.submittedOffline = false; this.phase = 'results'; }
      }
    };
    document.addEventListener('al:synced', this._onSyncedQuiz);
    window.addEventListener('lesson-swap',
      () => document.removeEventListener('al:synced', this._onSyncedQuiz), { once: true });
  },

  async loadQuiz(lessonId) {
    this.initQuizSync();
    if (!lessonId) return; this.loadingQuiz = true;
    try {
      const r = await Auth.apiFetch('/api/v1/quizzes/?lesson=' + lessonId + '&is_published=true');
      if (r && r.ok) {
        const d = await r.json(); const list = d.results || d;
        if (list.length) {
          const qr = await Auth.apiFetch('/api/v1/quizzes/' + list[0].id + '/');
          if (qr && qr.ok) { this.quiz = await qr.json(); this.questions = this.quiz.questions || []; }
        }
      }
    } catch {} this.loadingQuiz = false;
  },

  async startQuiz() {
    if (!this.quiz.id) { this.quizError = 'No quiz linked to this lesson.'; return; }
    try {
      const r = await Auth.apiFetch('/api/v1/quizzes/' + this.quiz.id + '/start/', { method: 'POST' });
      if (r && r.ok) {
        this.answers = {}; this.currentQ = 0; this.answered = false; this.phase = 'question';
        if (this.quiz.time_limit_minutes > 0) this._startTimer(this.quiz.time_limit_minutes * 60);
      } else { const d = await r.json(); this.quizError = d.detail || 'Could not start quiz.'; }
    } catch { this.quizError = 'Network error.'; }
  },

  selectAnswer(text) {
    if (this.answered) return;
    this.answers[this.questions[this.currentQ].id] = text; this.answered = true;
  },
  nextQuestion() { if (this.currentQ < this.questions.length - 1) { this.currentQ++; this.answered = this.reviewing || !!this.answers[this.questions[this.currentQ].id]; } },
  prevQuestion() { if (this.currentQ > 0) { this.currentQ--; this.answered = this.reviewing || !!this.answers[this.questions[this.currentQ].id]; } },

  async submitQuiz() {
    if (this.submittingQuiz) return; this.submittingQuiz = true; clearInterval(this._timer);
    const payload = {
      answers: Object.fromEntries(Object.entries(this.answers).map(([k, v]) => [k, { answer: v }])),
      time_spent_seconds: this.quiz.time_limit_minutes > 0 ? (this.quiz.time_limit_minutes * 60 - this.timeLeft) : 0,
    };
    // Offline: capture ONE composite attempt; AlSync replays start+submit (idempotent via client_id).
    if (!navigator.onLine && window.AlOffline) {
      const cid = crypto.randomUUID ? crypto.randomUUID() : String(Date.now() + Math.random());
      await window.AlOffline.enqueue({
        kind: 'quiz_attempt', method: 'POST',
        url: '/api/v1/quizzes/' + this.quiz.id + '/submit/',
        client_id: cid,
        body: JSON.stringify({ quiz_id: this.quiz.id, answers: payload.answers,
                               time_spent_seconds: payload.time_spent_seconds }),
      });
      this.submittedOffline = true;
      this.phase = 'offline';          // hides the question/start panes
      this.submittingQuiz = false;
      return;
    }
    try {
      const r = await Auth.apiFetch('/api/v1/quizzes/' + this.quiz.id + '/submit/', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      if (r && r.ok) {
        this.quizResult = await r.json(); this._applyReview(this.quizResult); this.phase = 'results';
        if (this.quizResult.is_passed) {
          try { await Auth.apiFetch('/api/v1/lessons/' + (window.location.pathname.split('/').filter(Boolean).pop()) + '/complete/', { method: 'POST' }); } catch {}
        }
      } else this.quizError = 'Submission failed.';
    } catch { this.quizError = 'Network error.'; }
    this.submittingQuiz = false;
  },

  retryQuiz() { this.phase = 'start'; this.reviewing = false; this.answers = {}; this.currentQ = 0; this.answered = false; this.quizResult = null; this.quizError = ''; clearInterval(this._timer); this.timeLeft = 0; },
  _startTimer(s) {
    this.timeLeft = s;
    this._timer = setInterval(() => { this.timeLeft--; if (this.timeLeft <= 0) { clearInterval(this._timer); this.submitQuiz(); } }, 1000);
    // SPA lesson swap destroys this subtree — stop the countdown with it
    window.addEventListener('lesson-swap', () => clearInterval(this._timer), { once: true });
  },
  // Merge the server's post-submit answer key (QuizAttemptSerializer.review)
  // into the questions so the existing correct/wrong styling can show it.
  _applyReview(result) {
    const key = {};
    ((result && result.review) || []).forEach(r => { key[r.question] = r; });
    this.questions.forEach(q => {
      const r = key[q.id]; if (!r) return;
      q.explanation = r.explanation;
      (q.options || []).forEach(o => { o.is_correct = (r.correct_options || []).includes(o.text); });
    });
    this.canReview = Object.keys(key).length > 0;
  },
  reviewQuiz() { this.reviewing = true; this.currentQ = 0; this.answered = true; this.phase = 'question'; },
  formatTime(s) { return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); },
  getOptClass(opt) {
    const cur = this.questions[this.currentQ]; if (!cur) return '';
    const sel = this.answers[cur.id] === opt.text;
    // Correct/wrong only in review: students get no answer key until they submit.
    if (!this.reviewing) return sel ? 'selected' : '';
    if (opt.is_correct) return 'correct';
    if (sel && !opt.is_correct) return 'wrong';
    return '';
  },
 };
}

/* ════════════════════════════════════════════════════════════════
   Assignment player (unchanged behavior)
════════════════════════════════════════════════════════════════ */
function assignmentPlayer() {
 return {
  assignment: {}, textSubmission: '', selectedFile: null,
  submitting: false, submitted: false, submitError: '', submittedQueued: false,
  async loadAssignment(lessonId) {
    if (!lessonId) return;
    try {
      const r = await Auth.apiFetch('/api/v1/assignments/?lesson=' + lessonId);
      if (r && r.ok) { const d = await r.json(); const list = d.results || d; if (list.length) { this.assignment = list[0]; const mine = this.assignment.my_submission; if (mine && mine.status !== 'returned') this.submitted = true; this.$nextTick(() => { const el = document.getElementById('assignment-instructions-html'); if (el && this.assignment.instructions) el.innerHTML = safeMd(this.assignment.instructions); }); } }
    } catch {}
  },
  // A text answer works offline (outbox, replayed when back online; the
  // server answers a replay with the existing submission). A file needs a
  // connection: the outbox only stores JSON bodies.
  async submitAssignment() {
    if (this.submitting) return; this.submitError = ''; this.submitting = true;
    const url = '/api/v1/assignment-submissions/';
    const done = () => { this.submitted = true; try { Auth.apiFetch('/api/v1/lessons/' + (window.location.pathname.split('/').filter(Boolean).pop()) + '/complete/', { method: 'POST' }); } catch {} };
    try {
      let r;
      if (this.selectedFile) {
        const form = new FormData();
        if (this.textSubmission.trim()) form.append('text_submission', this.textSubmission);
        form.append('file', this.selectedFile);
        if (this.assignment.id) form.append('assignment', this.assignment.id);
        r = navigator.onLine ? await Auth.apiFetch(url, { method: 'POST', body: form }) : null;
        if (!r) { this.submitError = gettext('Uploading a file needs a connection. Try again when you are back online.'); this.submitting = false; return; }
      } else {
        r = await Auth.apiFetchQueued(url, { method: 'POST',
          body: JSON.stringify({ assignment: this.assignment.id, text_submission: this.textSubmission }) },
          { kind: 'assignment' });
        if (r && r.queued) { this.submittedQueued = true; this.submitted = true; this.submitting = false; return; }
      }
      if (r && r.ok) done();
      else if (r) { let d = {}; try { d = await r.json(); } catch {} this.submitError = d.detail || gettext('Could not submit your assignment.'); }
      else this.submitError = gettext('Could not submit your assignment.');
    } catch { this.submitError = gettext('Could not submit your assignment.'); }
    this.submitting = false;
  },
 };
}

/* The lesson-specific AI chat panel (aiChatPanel) has been removed: the lesson
   now uses the unified global AI Tutor window (window.AlAiTutor / window.AlAi),
   which is lesson-context-aware via window.__lessonCtx. See lessonPlayer.askAI()
   and the global float-AI button in base.html. */

/* Expose offline download helpers for pages that load player.js but not the
   lesson Alpine shell (course detail "Download all", dashboard "My Downloads"). */
window.downloadLessonOffline = downloadLessonOffline;
window.deleteLessonOffline = deleteLessonOffline;
