/* Eduvia service worker.
 * The /sw.js view injects the release id; see core/pwa.py.
 * Pages are network-first and never cached; only the shell and same-origin
 * static assets are stored. Nothing that belongs to an account goes into
 * Cache Storage.
 */
const RELEASE = '__PWA_RELEASE__';
const SHELL_CACHE = 'eduvia-shell-' + RELEASE;
const OFFLINE_URL = '/static/offline.html';
const SHELL_ASSETS = [
  OFFLINE_URL,
  '/static/css/app.css',
  '/static/css/rtl.css',
  '/static/images/logo_eduvia1.png',
  '/static/images/pwa-icon-192.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS))
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((names) =>
      Promise.all(
        names
          .filter((name) => name.startsWith('eduvia-shell-') && name !== SHELL_CACHE)
          .map((name) => caches.delete(name))
      )
    ).then(() => self.clients.claim())
  );
});

function isOwnStatic(url) {
  return url.origin === self.location.origin && url.pathname.startsWith('/static/');
}

function isNeverCached(url) {
  return url.pathname === '/sw.js' || url.pathname === '/manifest.webmanifest';
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') {
    return;
  }

  const url = new URL(request.url);
  if (isNeverCached(url)) {
    return;
  }

  /* A page behind a login must never be served from the cache: network first,
   * and the only answer when the network is gone is the offline page. The HTML
   * response itself is not stored. */
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request).catch(() =>
        caches.match(OFFLINE_URL).then((cached) => cached || Response.error())
      )
    );
    return;
  }

  /* Same-origin static assets: cache first, refresh from the network. */
  if (isOwnStatic(url)) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) {
          return cached;
        }
        return fetch(request).then((response) => {
          if (response && response.ok && response.type === 'basic') {
            const copy = response.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        });
      })
    );
  }
});
