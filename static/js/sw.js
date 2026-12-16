/* Eduvia service worker.
 * The /sw.js view injects the release id; see core/pwa.py.
 * Pages are network-first and never cached. A separate account partition
 * stores explicitly downloaded lesson data and attachments, never page HTML.
 */
const RELEASE = '__PWA_RELEASE__';
const SHELL_CACHE = 'eduvia-shell-' + RELEASE;
const STATIC_BASE = '__PWA_STATIC_URL__';
const OFFLINE_URL = STATIC_BASE + 'offline.html';
/* E41: static shell for the offline lesson library. Same file for everyone;
 * no account data in it. */
const OFFLINE_LIBRARY_URL = STATIC_BASE + 'offline-library.html';
const SHELL_ASSETS = [
  OFFLINE_URL,
  STATIC_BASE + 'css/app.css',
  STATIC_BASE + 'css/rtl.css',
  STATIC_BASE + 'images/logo_eduvia1.png',
  STATIC_BASE + 'images/pwa-icon-192.png',
  OFFLINE_LIBRARY_URL,
  STATIC_BASE + 'js/offline-library.js',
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

/* ── E41: explicit offline lessons ───────────────────────────────────────────
 * Nothing in this block runs from the fetch handler. A page asks for one
 * lesson with a message; the worker downloads it into a staging cache and
 * moves it into the account's own cache only when every resource arrived and
 * verified. The meta record is written last, and it is the only thing the
 * library lists, so a half-finished download is never visible.
 * Lesson data lives under /__offline__/ keys that no page ever requests. */
const LESSON_CACHE_PREFIX = 'eduvia-lessons-';
const LESSON_STAGE_PREFIX = 'eduvia-lstage-';
const PARTITION_RE = /^[0-9a-f]{32}$/;
const REVISION_RE = /^[0-9a-f]{64}$/;
const OFFLINE_API = '/courses/offline/lesson/';
const OFFLINE_KEYS = '/__offline__/lesson/';
const activeDownloads = new Map();   // AbortController -> partition
const stagesInFlight = new Set();
const lessonsInFlight = new Set();
let downloadQueue = Promise.resolve();

class OfflineError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

function normalizeError(error) {
  if (error instanceof OfflineError) { return error; }
  if (error && error.name === 'AbortError') { return new OfflineError('cancelled'); }
  if (error && error.name === 'QuotaExceededError') { return new OfflineError('quota'); }
  if (error instanceof TypeError) { return new OfflineError('network'); }
  return new OfflineError('failed');
}

function isOfflineLibraryNavigation(url) {
  return url.origin === self.location.origin && url.pathname === '/courses/offline/';
}

function offlineMetaKey(id) { return OFFLINE_KEYS + id + '/meta'; }
function offlinePackageKey(id, revision) { return OFFLINE_KEYS + id + '/r/' + revision + '/package'; }
function offlineAttachmentKey(id, revision, attId) {
  return OFFLINE_KEYS + id + '/r/' + revision + '/att/' + attId;
}
function jsonResponse(text) {
  return new Response(text, { headers: { 'Content-Type': 'application/json' } });
}
function toHex(buffer) {
  return Array.from(new Uint8Array(buffer)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function readLibraryMetas(cache) {
  const metas = [];
  for (const request of await cache.keys()) {
    if (!/^\/__offline__\/lesson\/\d+\/meta$/.test(new URL(request.url).pathname)) { continue; }
    const response = await cache.match(request);
    if (!response) { continue; }
    try { metas.push(await response.json()); } catch (e) { /* unreadable record: ignored */ }
  }
  return metas;
}

async function errorCodeFrom(response) {
  if (response.type === 'opaqueredirect' || response.status === 401) { return 'auth_required'; }
  try {
    const data = await response.json();
    if (data && typeof data.error === 'string' && /^[a-z_]{1,40}$/.test(data.error)) { return data.error; }
  } catch (e) { /* not JSON */ }
  return 'failed';
}

function validatePackage(pkg, lessonId, partition, rawBytes) {
  if (!pkg || pkg.ok !== true || pkg.format !== 1) { throw new OfflineError('bad_package'); }
  /* The partition comes from the server; a page cannot pick another account's. */
  if (pkg.partition !== partition) { throw new OfflineError('partition_mismatch'); }
  if (typeof pkg.revision !== 'string' || !REVISION_RE.test(pkg.revision)) { throw new OfflineError('bad_package'); }
  const lesson = pkg.lesson;
  if (!lesson || lesson.id !== lessonId || typeof lesson.text !== 'string'
      || (lesson.type !== 'text' && lesson.type !== 'article')
      || typeof lesson.title !== 'string' || typeof lesson.lesson_url !== 'string'
      || lesson.lesson_url.indexOf('/courses/lesson/') !== 0) {
    throw new OfflineError('bad_package');
  }
  const limits = pkg.limits;
  if (!limits || !Number.isInteger(limits.max_lessons) || !Number.isInteger(limits.max_package_bytes)
      || !Number.isInteger(limits.max_library_bytes) || !Number.isInteger(pkg.lease_expires_at)) {
    throw new OfflineError('bad_package');
  }
  if (!Array.isArray(pkg.attachments)) { throw new OfflineError('bad_package'); }
  let total = rawBytes;
  pkg.attachments.forEach((att) => {
    const expectedUrl = OFFLINE_API + lessonId + '/attachment/' + att.id + '/';
    if (!Number.isInteger(att.id) || att.id < 1 || att.url !== expectedUrl
        || !Number.isInteger(att.size) || att.size < 0
        || typeof att.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(att.sha256)) {
      throw new OfflineError('bad_package');
    }
    total += att.size;
  });
  if (total > limits.max_package_bytes) { throw new OfflineError('package_too_large'); }
  return total;
}

async function fetchAttachment(att, signal) {
  const response = await fetch(att.url, {
    credentials: 'same-origin', cache: 'no-store', redirect: 'manual', signal: signal,
  });
  if (!response.ok || !response.body) { throw new OfflineError('attachment_failed'); }
  const reader = response.body.getReader();
  const chunks = [];
  let received = 0;
  for (;;) {
    const step = await reader.read();
    if (step.done) { break; }
    received += step.value.byteLength;
    if (received > att.size) {   // streamed byte counting, not just the header
      await reader.cancel();
      throw new OfflineError('attachment_failed');
    }
    chunks.push(step.value);
  }
  if (received !== att.size) { throw new OfflineError('attachment_failed'); }
  const blob = new Blob(chunks, { type: 'application/octet-stream' });
  const digest = toHex(await crypto.subtle.digest('SHA-256', await blob.arrayBuffer()));
  if (digest !== att.sha256) { throw new OfflineError('attachment_failed'); }
  return blob;
}

async function isComplete(live, lessonId, revision, attachments) {
  if (!(await live.match(offlinePackageKey(lessonId, revision)))) { return false; }
  for (const att of attachments) {
    if (!(await live.match(offlineAttachmentKey(lessonId, revision, att.id)))) { return false; }
  }
  return true;
}

async function pruneOtherRevisions(cache, lessonId, keepRevision) {
  const base = OFFLINE_KEYS + lessonId + '/r/';
  const keep = base + keepRevision + '/';
  for (const request of await cache.keys()) {
    const path = new URL(request.url).pathname;
    if (path.indexOf(base) === 0 && path.indexOf(keep) !== 0) { await cache.delete(request); }
  }
}

async function sweepStaleStages() {
  for (const name of await caches.keys()) {
    if (name.startsWith(LESSON_STAGE_PREFIX) && !stagesInFlight.has(name)) { await caches.delete(name); }
  }
}

async function downloadLesson(lessonId, partition, controller) {
  const liveName = LESSON_CACHE_PREFIX + partition;
  const library = (await caches.has(liveName)) ? await readLibraryMetas(await caches.open(liveName)) : [];
  const others = library.filter((m) => m.lessonId !== lessonId);
  const existing = library.find((m) => m.lessonId === lessonId) || null;
  const otherBytes = others.reduce((sum, m) => sum + (Number(m.sizeBytes) || 0), 0);

  const response = await fetch(
    OFFLINE_API + lessonId + '/package/?library_count=' + others.length + '&library_bytes=' + otherBytes,
    {
      credentials: 'same-origin', cache: 'no-store', redirect: 'manual',
      signal: controller.signal, headers: { Accept: 'application/json' },
    }
  );
  if (!response.ok) { throw new OfflineError(await errorCodeFrom(response)); }
  const raw = await response.text();
  let pkg;
  try { pkg = JSON.parse(raw); } catch (e) { throw new OfflineError('bad_package'); }
  const rawBytes = new TextEncoder().encode(raw).length;
  const totalBytes = validatePackage(pkg, lessonId, partition, rawBytes);
  if (others.length >= pkg.limits.max_lessons) { throw new OfflineError('library_full'); }
  if (otherBytes + totalBytes > pkg.limits.max_library_bytes) { throw new OfflineError('library_too_large'); }

  if (controller.signal.aborted) { throw new OfflineError('cancelled'); }
  const live = await caches.open(liveName);

  /* Same revision, already complete: only renew the lease. No re-download, and
   * nothing that could damage a working copy. */
  if (existing && existing.revision === pkg.revision
      && await isComplete(live, lessonId, pkg.revision, pkg.attachments)) {
    const renewed = Object.assign({}, existing, {
      lastSync: Date.now(), expiresAt: pkg.lease_expires_at * 1000,
    });
    await live.put(offlineMetaKey(lessonId), jsonResponse(JSON.stringify(renewed)));
    return renewed;
  }

  await sweepStaleStages();
  const stageName = LESSON_STAGE_PREFIX + partition + '-' + lessonId + '-' + pkg.revision.slice(0, 16);
  stagesInFlight.add(stageName);
  try {
    await caches.delete(stageName);
    const stage = await caches.open(stageName);
    await stage.put(offlinePackageKey(lessonId, pkg.revision), jsonResponse(raw));
    for (const att of pkg.attachments) {
      const blob = await fetchAttachment(att, controller.signal);
      await stage.put(
        offlineAttachmentKey(lessonId, pkg.revision, att.id),
        new Response(blob, { headers: { 'Content-Type': 'application/octet-stream' } })
      );
    }
    if (controller.signal.aborted) { throw new OfflineError('cancelled'); }

    /* Commit: copy in, meta last. Until the meta record exists the old copy,
     * if any, is the only visible one. */
    const written = [];
    let meta;
    try {
      for (const request of await stage.keys()) {
        const staged = await stage.match(request);
        await live.put(request, staged);
        written.push(request);
      }
      if (controller.signal.aborted) { throw new OfflineError('cancelled'); }
      const now = Date.now();
      meta = {
        lessonId: lessonId,
        revision: pkg.revision,
        title: pkg.lesson.title,
        type: pkg.lesson.type,
        courseId: pkg.lesson.course_id,
        courseTitle: pkg.lesson.course_title,
        lessonUrl: pkg.lesson.lesson_url,
        sizeBytes: totalBytes,
        savedAt: now,
        lastSync: now,
        expiresAt: pkg.lease_expires_at * 1000,
        partition: partition,
      };
      await live.put(offlineMetaKey(lessonId), jsonResponse(JSON.stringify(meta)));
    } catch (error) {
      await Promise.all(written.map((request) => live.delete(request)));
      throw error;
    }
    await pruneOtherRevisions(live, lessonId, pkg.revision);
    return meta;
  } finally {
    stagesInFlight.delete(stageName);
    await caches.delete(stageName);
  }
}

async function purgeLessonCaches(keepPartition) {
  activeDownloads.forEach((partition, controller) => {
    if (!keepPartition || partition !== keepPartition) { controller.abort(); }
  });
  const keepLive = keepPartition ? LESSON_CACHE_PREFIX + keepPartition : null;
  const keepStage = keepPartition ? LESSON_STAGE_PREFIX + keepPartition + '-' : null;
  for (const name of await caches.keys()) {
    if (!name.startsWith(LESSON_CACHE_PREFIX) && !name.startsWith(LESSON_STAGE_PREFIX)) { continue; }
    if (name === keepLive || (keepStage && name.startsWith(keepStage))) { continue; }
    await caches.delete(name);
  }
}

self.addEventListener('activate', (event) => {
  event.waitUntil(sweepStaleStages());
});

self.addEventListener('message', (event) => {
  const source = event.source;
  if (!source || !source.url || new URL(source.url).origin !== self.location.origin) { return; }
  const data = event.data || {};
  const port = event.ports && event.ports[0];
  const reply = (payload) => {
    if (port) { try { port.postMessage(payload); } catch (e) { /* page is gone */ } }
  };

  if (data.type === 'EDUVIA_OFFLINE_DOWNLOAD') {
    const lessonId = data.lessonId;
    const partition = data.partition;
    if (!Number.isInteger(lessonId) || lessonId < 1
        || typeof partition !== 'string' || !PARTITION_RE.test(partition)) {
      reply({ ok: false, code: 'bad_request' });
      return;
    }
    const flightKey = partition + ':' + lessonId;
    if (lessonsInFlight.has(flightKey)) {
      reply({ ok: false, code: 'busy' });
      return;
    }
    lessonsInFlight.add(flightKey);
    const controller = new AbortController();
    activeDownloads.set(controller, partition);
    const job = downloadQueue.then(() => {
      if (controller.signal.aborted) { throw new OfflineError('cancelled'); }
      return downloadLesson(lessonId, partition, controller);
    });
    downloadQueue = job.catch(() => {});
    event.waitUntil(
      job
        .then(
          (meta) => reply({ ok: true, meta: meta }),
          (error) => reply({ ok: false, code: normalizeError(error).code })
        )
        .then(() => {
          activeDownloads.delete(controller);
          lessonsInFlight.delete(flightKey);
        })
    );
  } else if (data.type === 'EDUVIA_OFFLINE_PURGE') {
    const keep = typeof data.keepPartition === 'string' && PARTITION_RE.test(data.keepPartition)
      ? data.keepPartition : null;
    event.waitUntil(
      purgeLessonCaches(keep).then(() => reply({ ok: true }), () => reply({ ok: false }))
    );
  }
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
        caches.open(SHELL_CACHE).then(async (shell) => {
          const fallback = isOfflineLibraryNavigation(url) ? OFFLINE_LIBRARY_URL : OFFLINE_URL;
          return (await shell.match(fallback)) || (await shell.match(OFFLINE_URL)) || Response.error();
        })
      )
    );
    return;
  }

  /* Same-origin static assets: cache first, refresh from the network. */
  if (isOwnStatic(url)) {
    event.respondWith(
      caches.open(SHELL_CACHE).then((shell) => shell.match(request)).then((cached) => {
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
