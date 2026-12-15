const CACHE_NAME = 'inscrona-shell-v1';
const SHELL_ASSETS = ['/', '/manifest.json', '/icon.svg'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  // Never cache student exam API responses or images in SW cache (Lane A privacy)
  if (url.pathname.startsWith('/results') || url.pathname.startsWith('/grade') || url.pathname.startsWith('/api')) {
    return;
  }
  event.respondWith(
    fetch(req).catch(() => caches.match(req))
  );
});
