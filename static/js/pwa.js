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
})();
