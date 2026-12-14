/* PassMark Online — Offline PWA Service Worker
   Guarantees:
   1. Minimal local application shell cached for offline navigation.
   2. Strict security: NEVER caches API responses, auth tokens, session cookies,
      CSRF tokens, or administrative/financial data.
   3. Transparent handoff to AlOffline / MEDIA_CACHE for downloaded offline lessons.
   4. Local offline fallback page for navigation when server is unreachable.
*/

const CACHE = 'passmark-v22';
const MEDIA_CACHE = 'al-lessons-v1';
const PYODIDE_CACHE = 'al-pyodide-v1';

const APP_SHELL = [
  '/offline/',
  '/static/manifest.webmanifest',
  '/static/icons/icon.svg',
  '/static/css/tailwind.css',
  '/static/vendor/alpinejs-3.17.5.min.js',
  '/static/vendor/htmx-1.9.12.min.js',
  '/static/vendor/marked-15.0.12.min.js',
  '/static/vendor/sweetalert2.all.min.js',
  '/static/js/avatar.js',
  '/static/js/offline.js',
  '/static/js/offline-sync.js',
  '/static/vendor/labs/prism-core.min.js',
  '/static/vendor/labs/prism-python.min.js',
  '/static/vendor/labs/codejar.js',
  '/static/js/labs/ipynb.js',
  '/static/js/labs/grader.js',
];

// Sensitive endpoints that MUST NEVER be stored in Cache Storage
const SENSITIVE_PATH_PATTERNS = [
  /^\/api\//,               // All API endpoints (auth, sync, quizzes, finance, user_admin, etc.)
  /^\/admin(\/|$)/,         // Django admin
  /^\/admin-tools\//,       // Admin tools
  /^\/audit\//,             // Security & audit log view
  /^\/session-admin\//,     // Device and session management
  /^\/finance\//,           // Financial ledger and payment approval
  /^\/my\/finance\//,       // Personal finance statements
  /^\/login\//,             // Sign-in
  /^\/register\//,          // Registration
  /^\/registration\//,      // Registration status (applications, verification)
  /^\/institution\//,       // Institution profile (admins)
  /^\/guardian\//,          // Parent portal (child records)
  /^\/parent\//,
  /^\/settings\//,          // User security and session settings
  /^\/profile\//,           // Personal identity info
  /^\/ws\//,                // WebSocket endpoints
];

function isSensitivePath(pathname) {
  return SENSITIVE_PATH_PATTERNS.some((pattern) => pattern.test(pathname));
}

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    try {
      const cache = await caches.open(CACHE);
      await cache.addAll(APP_SHELL);
    } catch (e) {
      // Partial precache warning logged, installation continues
      console.warn('[SW] App shell precaching notice:', e);
    }
    // Activate worker immediately
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(
      keys
        .filter((k) => k !== CACHE && k !== MEDIA_CACHE && k !== PYODIDE_CACHE)
        .map((k) => caches.delete(k))
    );
    await self.clients.claim();
  })());
});

self.addEventListener('message', (event) => {
  const data = event.data || {};
  if (data.type === 'precache-pyodide' && Array.isArray(data.urls)) {
    event.waitUntil((async () => {
      const cache = await caches.open(PYODIDE_CACHE);
      const failed = [];
      for (const u of data.urls) {
        try {
          const r = await fetch(u);
          if (r.ok) await cache.put(u, r.clone());
          else failed.push(u);
        } catch {
          failed.push(u);
        }
      }
      if (event.source) event.source.postMessage({ type: 'precache-pyodide-done', failed });
    })());
  }
});

self.addEventListener('fetch', (event) => {
  const req = event.request;

  // Only GET requests are eligible for caching/interception
  if (req.method !== 'GET') return;

  const url = new URL(req.url);

  // Skip cross-origin requests
  if (url.origin !== self.location.origin) return;

  // 1. SENSITIVE PATHS & ALL /api/ CALLS: Strict Network-Only
  // Never store in CacheStorage. Stale API data must NEVER be presented
  // as authoritative grades, payments, tokens, or permissions.
  if (isSensitivePath(url.pathname)) {
    if (req.mode === 'navigate') {
      event.respondWith(
        fetch(req).catch(async () => {
          return (await caches.match('/offline/')) || Response.error();
        })
      );
    } else {
      // For sensitive XHR / fetch API calls, fail with network error on disconnect
      // so client outbox (AlOffline / AlSync) or caller handles offline state cleanly.
      event.respondWith(fetch(req));
    }
    return;
  }

  event.respondWith((async () => {
    // 2. Pyodide core & wheels: cache-first
    if (url.pathname.startsWith('/static/pyodide/')) {
      const hit = await caches.match(req, { cacheName: PYODIDE_CACHE });
      if (hit) return hit;
      try {
        const res = await fetch(req);
        if (res && res.ok) (await caches.open(PYODIDE_CACHE)).put(req, res.clone());
        return res;
      } catch (e) {
        return Response.error();
      }
    }

    // 3. Navigation requests (HTML pages): network-first when online
    if (req.mode === 'navigate') {
      try {
        const netRes = await fetch(req);
        if (netRes && netRes.ok) {
          const existingShell = await caches.match(req, { cacheName: MEDIA_CACHE });
          if (existingShell) {
            const mediaCache = await caches.open(MEDIA_CACHE);
            await mediaCache.put(req, netRes.clone());
          }
        }
        return netRes;
      } catch (e) {
        // Offline: check if downloaded lesson shell is in MEDIA_CACHE
        const downloadedShell = await caches.match(req, { cacheName: MEDIA_CACHE });
        if (downloadedShell) return downloadedShell;

        // Fall back to the cached offline page
        const offlinePage = await caches.match('/offline/');
        return offlinePage || Response.error();
      }
    }

    // 4. Downloaded offline lesson media (managed by AlOffline)
    const mediaHit = await caches.match(req, { cacheName: MEDIA_CACHE });
    if (mediaHit) return mediaHit;

    // 5. Static assets: Stale-while-revalidate for local UI assets
    const cachedAsset = await caches.match(req, { cacheName: CACHE });
    const netPromise = fetch(req)
      .then(async (res) => {
        if (res && res.ok && res.status === 200 && url.pathname.startsWith('/static/')) {
          const cache = await caches.open(CACHE);
          cache.put(req, res.clone());
        }
        return res;
      })
      .catch(() => cachedAsset);

    return cachedAsset || netPromise;
  })());
});
