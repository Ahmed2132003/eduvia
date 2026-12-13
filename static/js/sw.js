/* Eduvia service worker.
 * The /sw.js view injects the release id; see core/pwa.py.
 * Pages are network-first and never cached; only the shell and same-origin
 * static assets are stored. Nothing that belongs to an account goes into
 * Cache Storage.
 */
const RELEASE = '__PWA_RELEASE__';
const SHELL_CACHE = 'eduvia-shell-' + RELEASE;
const STATIC_BASE = '__PWA_STATIC_URL__';
const OFFLINE_URL = STATIC_BASE + 'offline.html';
const SHELL_ASSETS = [
  OFFLINE_URL,
  STATIC_BASE + 'css/app.css',
  STATIC_BASE + 'css/rtl.css',
  STATIC_BASE + 'images/logo_eduvia1.png',
  STATIC_BASE + 'images/pwa-icon-192.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) =>
      /* cache: 'reload' so a shell file already in the HTTP cache cannot make
       * the new worker install with an old copy of itself. */
      cache.addAll(SHELL_ASSETS.map((url) => new Request(url, { cache: 'reload' })))
    )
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
  return url.origin === self.location.origin && url.pathname.startsWith(STATIC_BASE);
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
          /* redirected means the request landed somewhere else, most likely a
           * login page: that response must never be stored as a static asset. */
          if (response && response.ok && response.type === 'basic' && !response.redirected) {
            const copy = response.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        });
      })
    );
  }
});
