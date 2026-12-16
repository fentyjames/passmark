// PassMark Online service worker.
// Online-first: there is NO fetch handler and nothing is ever cached; legacy
// offline caches from older builds are evicted on activate (caches.keys).
// The worker stays registered only to receive Web Push (apps/notifications/webpush.py).
self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('push', (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data ? event.data.text() : '' }; }
  const url = (typeof data.url === 'string' && data.url.startsWith('/')) ? data.url : '/notifications/';
  event.waitUntil(self.registration.showNotification(data.title || 'PassMark Online', {
    body: data.body || '',
    tag: data.tag || 'passmark',
    icon: '/static/icons/icon-192.png',
    badge: '/static/icons/icon-192.png',
    data: { url: url },
  }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || '/', self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((wins) => {
    for (const w of wins) {
      if (w.url === url && 'focus' in w) return w.focus();
    }
    return self.clients.openWindow ? self.clients.openWindow(url) : undefined;
  }));
});
