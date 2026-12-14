/* PassMark Online — offline storage primitives.
   Owns ALL IndexedDB + Cache Storage access. No DOM, no app logic. */
(function () {
  const DB_NAME = 'al_offline';
  const DB_VERSION = 1;
  const MEDIA_CACHE = 'al-lessons-v1';
  let _dbPromise = null;

  function openDB() {
    if (_dbPromise) return _dbPromise;
    _dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = (e) => {
        const db = e.target.result;
        if (!db.objectStoreNames.contains('lessons'))
          db.createObjectStore('lessons', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('outbox'))
          db.createObjectStore('outbox', { keyPath: 'seq', autoIncrement: true });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    return _dbPromise;
  }

  function tx(store, mode, fn) {
    return openDB().then((db) => new Promise((resolve, reject) => {
      const t = db.transaction(store, mode);
      const s = t.objectStore(store);
      let out;
      Promise.resolve(fn(s)).then((v) => { out = v; });
      t.oncomplete = () => resolve(out);
      t.onerror = () => reject(t.error);
      t.onabort = () => reject(t.error);
    }));
  }

  // Who is signed in on this device, from the access token's user_id claim
  // (not verified here — only used to keep one user's offline actions from
  // replaying under another user's session on a shared device).
  function currentUserId() {
    try {
      const t = localStorage.getItem('access_token');
      const part = t.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
      return JSON.parse(atob(part)).user_id || null;
    } catch { return null; }
  }

  function reqP(request) {
    return new Promise((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  const AlOffline = {
    MEDIA_CACHE,
    currentUserId,

    // ── lessons store ──
    putLesson(record) { return tx('lessons', 'readwrite', (s) => reqP(s.put(record))); },
    getLesson(id)     { return tx('lessons', 'readonly',  (s) => reqP(s.get(id))); },
    deleteLesson(id)  { return tx('lessons', 'readwrite', (s) => reqP(s.delete(id))); },
    allLessons()      { return tx('lessons', 'readonly',  (s) => reqP(s.getAll())); },

    async isDownloaded(id) {
      const rec = await this.getLesson(id);
      return !!(rec && rec.manifest && rec.manifest.status === 'complete');
    },

    async mergeLessonProgress(id, patch) {
      const rec = await this.getLesson(id);
      if (!rec) return null;
      rec.progress = Object.assign({}, rec.progress || {}, patch);
      await this.putLesson(rec);
      return rec.progress;
    },

    // ── outbox store ──
    enqueue(entry) {
      const row = Object.assign({ queued_at: new Date().toISOString(), user_id: currentUserId() }, entry);
      return tx('outbox', 'readwrite', (s) => reqP(s.add(row)));
    },
    peekAll() {
      return tx('outbox', 'readonly', (s) => reqP(s.getAll()));
    },
    dequeue(seq) { return tx('outbox', 'readwrite', (s) => reqP(s.delete(seq))); },
    // With a user id, count only that user's rows (plus untagged pre-user_id rows),
    // matching what AlSync.drain will actually replay for them.
    async outboxCount(userId) {
      const rows = await this.peekAll();
      return userId ? rows.filter((r) => !r.user_id || r.user_id === userId).length : rows.length;
    },

    // ── cache storage (media bucket) ──
    async cacheMedia(urls) {
      const cache = await caches.open(MEDIA_CACHE);
      for (const url of urls) {
        if (await cache.match(url)) continue;           // file-granular resume
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error('fetch failed: ' + url);
        await cache.put(url, res.clone());
      }
    },
    // Logout on a shared device: drop the service worker's copies of pages and
    // API responses (names, grades, messages…) so the next person can't read
    // them offline. App-shell statics, the JS translation catalog and
    // downloaded lessons (MEDIA_CACHE) are not personal and stay.
    async clearPrivateCache() {
      for (const name of await caches.keys()) {
        if (!name.startsWith('passmark-')) continue;
        const cache = await caches.open(name);
        for (const req of await cache.keys()) {
          const path = new URL(req.url).pathname;
          if (path.startsWith('/static/') || path === '/offline/' || path === '/jsi18n/') continue;
          await cache.delete(req);
        }
      }
    },
    async deleteMedia(urls) {
      const cache = await caches.open(MEDIA_CACHE);
      for (const url of urls) await cache.delete(url);
    },
    async estimate() {
      if (navigator.storage && navigator.storage.estimate)
        return navigator.storage.estimate();
      return { usage: 0, quota: 0 };
    },
    requestPersist() {
      if (navigator.storage && navigator.storage.persist)
        return navigator.storage.persist();
      return Promise.resolve(false);
    },
  };

  window.AlOffline = AlOffline;
})();
