// PassMark Online — Self-Unregistering Service Worker Cleanup Script
// Online-first architecture: evicts legacy offline caches and unregisters stale SW registrations.
self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.map((key) => caches.delete(key))))
      .then(() => self.registration.unregister())
      .then(() => self.clients.matchAll({ type: 'window' }))
      .then((clients) => {
        clients.forEach((client) => {
          if (client && 'navigate' in client) {
            client.postMessage({ type: 'PASSMARK_SW_CLEANED' });
          }
        });
      })
  );
});
