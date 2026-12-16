/* Registers the service worker. Loaded only outside DEBUG, see the
 * PWA_ENABLED context flag and templates/base.html. If anything here fails
 * the site keeps working; nothing else depends on it. */
(function () {
  if (!('serviceWorker' in navigator)) {
    return;
  }
  if (!window.isSecureContext) {
    return;
  }
  window.addEventListener('load', function () {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {
      /* No retry loop: a failure here is not worth interrupting the page. */
    });
  });

  /* E41: private offline lesson caches must not outlive the account that
   * saved them. Two independent guards, because a click handler alone is not
   * reliable (crash, forced termination, logout through some other route):
   *   1. logout links purge before navigating;
   *   2. every page load, if lesson caches exist, asks the server who is
   *      signed in and purges anything that is not that account's. */
  if ('caches' in window) {
    var LIVE_PREFIX = 'eduvia-lessons-';
    var STAGE_PREFIX = 'eduvia-lstage-';
    var PARTITION_RE = /^[0-9a-f]{32}$/;

    var lessonCacheNames = function () {
      return caches.keys().then(function (names) {
        return names.filter(function (name) {
          return name.indexOf(LIVE_PREFIX) === 0 || name.indexOf(STAGE_PREFIX) === 0;
        });
      });
    };
    var isKept = function (name, partition) {
      return !!partition && (name === LIVE_PREFIX + partition ||
        name.indexOf(STAGE_PREFIX + partition + '-') === 0);
    };
    var askWorkerToPurge = function (partition) {
      return new Promise(function (resolve) {
        navigator.serviceWorker.getRegistration('/').then(function (registration) {
          var worker = registration && registration.active;
          if (!worker) { resolve(); return; }
          var channel = new MessageChannel();
          var timer = setTimeout(resolve, 2000);
          channel.port1.onmessage = function () { clearTimeout(timer); resolve(); };
          worker.postMessage(
            { type: 'EDUVIA_OFFLINE_PURGE', keepPartition: partition || null },
            [channel.port2]
          );
        }).catch(resolve);
      });
    };
    var purgeLessonCaches = function (partition) {
      return askWorkerToPurge(partition).then(lessonCacheNames).then(function (names) {
        return Promise.all(names.filter(function (name) {
          return !isKept(name, partition);
        }).map(function (name) { return caches.delete(name); }));
      });
    };

    document.addEventListener('click', function (event) {
      if (event.defaultPrevented || event.button !== 0 ||
          event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) { return; }
      var link = event.target.closest ? event.target.closest('a[href]') : null;
      if (!link || link.origin !== window.location.origin ||
          link.pathname !== '/accounts/logout/') { return; }
      event.preventDefault();
      var gone = false;
      var go = function () {
        if (gone) { return; }
        gone = true;
        window.location.href = link.href;
      };
      var timer = setTimeout(go, 4000);   /* never trap the user on this page */
      purgeLessonCaches(null).then(function () { clearTimeout(timer); go(); },
                                   function () { clearTimeout(timer); go(); });
    });

    window.addEventListener('load', function () {
      lessonCacheNames().then(function (names) {
        if (!names.length) { return; }
        return fetch('/courses/offline/session/', {
          credentials: 'same-origin', cache: 'no-store',
          headers: { Accept: 'application/json' }
        }).then(function (response) {
          return response.ok ? response.json() : null;
        }).then(function (session) {
          if (!session || session.ok !== true) { return; }   /* offline: cannot tell */
          var keep = session.authenticated && PARTITION_RE.test(session.partition)
            ? session.partition : null;
          var stale = names.filter(function (name) { return !isKept(name, keep); });
          if (stale.length) { return purgeLessonCaches(keep); }
        });
      }).catch(function () { /* the next page load tries again */ });
    });
  }
})();
