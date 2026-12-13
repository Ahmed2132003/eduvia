/* Eduvia offline lessons (E41).
 * One script, two jobs: the save button on a text/article lesson page, and the
 * offline library (the online page and the static offline shell).
 * Lesson text is written with textContent only. This file reads and writes the
 * signed-in account's own lesson cache and nothing else.
 * All user-facing copy is in STR below; it is draft copy awaiting approval. */
(function () {
  'use strict';

  var LIVE = 'eduvia-lessons-';
  var PARTITION_RE = /^[0-9a-f]{32}$/;
  var META_RE = /^\/__offline__\/lesson\/(\d+)\/meta$/;
  var API = '/courses/offline/';
  var DOWNLOAD_TIMEOUT_MS = 10 * 60 * 1000;

  var STR = {
    en: {
      save: 'Save for offline', update: 'Update saved copy', remove: 'Remove saved copy',
      saving: 'Downloading…', saved_at: 'Saved', library_link: 'Saved lessons',
      removed: 'Removed from this device',
      err_auth_required: 'Please sign in again, then retry.',
      err_not_found: 'This lesson is not available for offline use.',
      err_unsupported_lesson_type: 'Only text and article lessons can be saved.',
      err_package_too_large: 'This lesson is too large to save.',
      err_library_full: 'The offline library is full. Remove a lesson first.',
      err_library_too_large: 'Not enough room in the offline library.',
      err_quota: 'Your browser has no storage space left for this lesson.',
      err_network: 'Connection problem. Try again.',
      err_cancelled: 'The download was cancelled.',
      err_busy: 'This lesson is already downloading.',
      err_failed: 'Could not save this lesson.',
      lib_title: 'Saved lessons', lib_empty: 'No lessons are saved on this device.',
      lib_offline_note: 'You are offline. Saved lessons can still be opened.',
      private_note: 'Save lessons only on a private device. Signing out hides them here. If access is revoked while offline, the copy can stay readable until its access expires.',
      lib_ambiguous: 'Saved lessons cannot be shown here. Connect and sign in.',
      lib_unsupported: 'This browser cannot store lessons offline.',
      lib_last_sync: 'Last successful sync',
      open: 'Open', delete: 'Delete', update_available: 'Update available',
      expired: 'Expired', unverified: 'Not verified',
      saved_label: 'Saved', synced_label: 'Synced', expires_label: 'Valid until',
      size_label: 'Size', type_text: 'Text', type_article: 'Article',
      storage_library: 'Used by saved lessons',
      storage_browser: 'Browser storage for this site (all content)',
      back: 'Back to saved lessons', reload: 'Reload',
      lesson_expired: 'This saved copy has expired. Connect to the internet to renew it.',
      lesson_missing: 'This saved lesson could not be found.',
      attachments: 'Attachments', download: 'Download',
      removed_notice: 'Removed because access ended:'
    },
    ar: {
      save: 'احفظ للقراءة بدون إنترنت', update: 'حدّث النسخة المحفوظة', remove: 'احذف النسخة المحفوظة',
      saving: 'جارٍ التنزيل…', saved_at: 'تم الحفظ', library_link: 'الدروس المحفوظة',
      removed: 'تم الحذف من هذا الجهاز',
      err_auth_required: 'سجّل الدخول مرة أخرى ثم أعد المحاولة.',
      err_not_found: 'هذا الدرس غير متاح للحفظ.',
      err_unsupported_lesson_type: 'يمكن حفظ الدروس النصية والمقالات فقط.',
      err_package_too_large: 'حجم هذا الدرس أكبر من الحد المسموح.',
      err_library_full: 'المكتبة المحفوظة ممتلئة. احذف درسًا أولًا.',
      err_library_too_large: 'لا توجد مساحة كافية في المكتبة المحفوظة.',
      err_quota: 'لا توجد مساحة تخزين كافية في المتصفح.',
      err_network: 'مشكلة في الاتصال. حاول مرة أخرى.',
      err_cancelled: 'تم إلغاء التنزيل.',
      err_busy: 'هذا الدرس قيد التنزيل بالفعل.',
      err_failed: 'تعذّر حفظ هذا الدرس.',
      lib_title: 'الدروس المحفوظة', lib_empty: 'لا توجد دروس محفوظة على هذا الجهاز.',
      lib_offline_note: 'أنت غير متصل. ما زال بإمكانك فتح الدروس المحفوظة.',
      private_note: 'احفظ الدروس على جهازك الخاص فقط. تسجيل الخروج يخفيها هنا. إذا انتهى حق الوصول وأنت غير متصل، قد تظل النسخة متاحة حتى انتهاء صلاحيتها.',
      lib_ambiguous: 'تعذّر عرض الدروس المحفوظة. اتصل بالإنترنت وسجّل الدخول.',
      lib_unsupported: 'هذا المتصفح لا يدعم الحفظ للقراءة بدون إنترنت.',
      lib_last_sync: 'آخر مزامنة ناجحة',
      open: 'افتح', delete: 'احذف', update_available: 'يوجد تحديث',
      expired: 'انتهت الصلاحية', unverified: 'لم يتم التحقق',
      saved_label: 'تاريخ الحفظ', synced_label: 'آخر مزامنة', expires_label: 'صالحة حتى',
      size_label: 'الحجم', type_text: 'نص', type_article: 'مقال',
      storage_library: 'المساحة التي تستخدمها الدروس المحفوظة',
      storage_browser: 'مساحة المتصفح لهذا الموقع (كل المحتوى)',
      back: 'العودة إلى الدروس المحفوظة', reload: 'إعادة التحميل',
      lesson_expired: 'انتهت صلاحية هذه النسخة. اتصل بالإنترنت لتجديدها.',
      lesson_missing: 'تعذّر العثور على هذا الدرس المحفوظ.',
      attachments: 'المرفقات', download: 'تنزيل',
      removed_notice: 'حُذف الدرس لأن صلاحية الوصول انتهت:'
    }
  };
  var lang = String(document.documentElement.lang || 'ar').slice(0, 2) === 'en' ? 'en' : 'ar';
  function t(key) { return (STR[lang] && STR[lang][key]) || STR.en[key] || key; }
  function errorText(code) {
    var key = 'err_' + code;
    return STR[lang][key] ? STR[lang][key] : t('err_failed');
  }

  /* ── small helpers ───────────────────────────────────────────────────────── */
  function h(tag, attrs, kids) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) { return; }
      if (k === 'text') { node.textContent = v; }
      else if (k === 'class') { node.className = v; }
      else if (k.slice(0, 2) === 'on') { node.addEventListener(k.slice(2), v); }
      else { node.setAttribute(k, v); }
    });
    (kids || []).forEach(function (kid) { if (kid) { node.appendChild(kid); } });
    return node;
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }
  function formatBytes(n) {
    n = Number(n) || 0;
    if (n < 1024) { return n + ' B'; }
    if (n < 1048576) { return (n / 1024).toFixed(1) + ' KB'; }
    return (n / 1048576).toFixed(1) + ' MB';
  }
  function formatTime(ms) {
    if (!ms) { return '—'; }
    try { return new Date(ms).toLocaleString(lang === 'ar' ? 'ar-EG' : undefined); }
    catch (e) { return String(new Date(ms)); }
  }
  function supported() {
    return 'serviceWorker' in navigator && 'caches' in window && window.isSecureContext;
  }
  function injectStyles() {
    if (document.getElementById('ol-styles')) { return; }
    var css = [
      '.ol-panel{display:flex;flex-wrap:wrap;align-items:center;gap:.6rem;margin-block:1rem;padding:.75rem 1rem;border:1px solid var(--border,#e2e8f0);border-radius:var(--radius,.75rem);background:var(--surface,#fff);color:var(--text,#1e293b)}',
      '.ol-panel[hidden],.ol-btn[hidden]{display:none!important}',
      '.ol-btn{font:inherit;cursor:pointer;border:1px solid transparent;border-radius:.6rem;padding:.5rem 1rem;background:var(--violet-600,#7c3aed);color:#fff;text-decoration:none;display:inline-block}',
      '.ol-btn[disabled],.ol-btn[aria-disabled=true]{opacity:.5;cursor:not-allowed}',
      '.ol-btn--ghost{background:transparent;color:var(--text,#1e293b);border-color:var(--border,#cbd5e1)}',
      '.ol-link{color:var(--violet-600,#7c3aed)}',
      '.ol-status{color:var(--text-muted,#64748b);font-size:.9rem}',
      '.ol-wrap{max-inline-size:52rem;margin-inline:auto;padding:1.5rem 1rem;color:var(--text,#1e293b)}',
      '.ol-title{font-size:1.5rem;margin:0 0 1rem}',
      '.ol-reader{box-sizing:border-box;inline-size:min(100% - 2rem,42rem);max-inline-size:42rem;margin:clamp(1rem,6vh,4rem) auto;padding:clamp(1rem,4.5vw,2.5rem);border:1px solid #e2e8f0;border-radius:1rem;background:#fff;box-shadow:0 12px 40px #0f172a0c}',
      '.ol-reader .ol-title{font-size:clamp(1.65rem,3vw,2.2rem);line-height:1.4;margin-block:.6rem .5rem}',
      '.ol-reader .ol-text{color:#334155;margin-block:1.5rem;line-height:1.85}',
      '.ol-reader .ol-attachments{margin-block-start:1.5rem;padding-block-start:1.25rem;border-block-start:1px solid #e2e8f0}',
      '.ol-reader .ol-att{justify-content:space-between;padding:.75rem;border:1px solid #e2e8f0;border-radius:.65rem;background:#f8fafc}',
      '.ol-reader .ol-att span{flex:1 1 11rem;min-inline-size:0}',
      '.ol-note,.ol-meta,.ol-info{color:var(--text-muted,#64748b);font-size:.9rem}',
      '.ol-info{padding-inline-start:1.2rem}',
      '.ol-warn{color:#b45309}',
      '.ol-card{border:1px solid var(--border,#e2e8f0);border-radius:var(--radius,.75rem);background:var(--surface,#fff);padding:1rem;margin-block:.75rem}',
      '.ol-card-title{font-size:1.1rem;margin:0 0 .25rem;overflow-wrap:anywhere}',
      '.ol-actions{display:flex;flex-wrap:wrap;gap:.5rem;margin-block-start:.75rem}',
      '.ol-badge{display:inline-block;margin-inline-end:.4rem;padding:.1rem .5rem;border-radius:999px;font-size:.8rem;background:#ede9fe;color:#5b21b6}',
      '.ol-badge--warn{background:#fef3c7;color:#92400e}',
      '.ol-badge--muted{background:#f1f5f9;color:#475569}',
      '.ol-text p{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.9;margin:0 0 1rem}',
      '.ol-att{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin-block:.4rem;overflow-wrap:anywhere}'
    ].join('\n');
    var style = document.createElement('style');
    style.id = 'ol-styles';
    style.textContent = css;
    document.head.appendChild(style);
  }

  /* ── cache access (the account's own lesson cache only) ──────────────────── */
  function metaKey(id) { return '/__offline__/lesson/' + id + '/meta'; }
  function pkgKey(id, rev) { return '/__offline__/lesson/' + id + '/r/' + rev + '/package'; }
  function attKey(id, rev, attId) { return '/__offline__/lesson/' + id + '/r/' + rev + '/att/' + attId; }

  function readMetas(cache) {
    return cache.keys().then(function (keys) {
      var wanted = keys.filter(function (r) { return META_RE.test(new URL(r.url).pathname); });
      return Promise.all(wanted.map(function (r) {
        return cache.match(r).then(function (res) {
          return res ? res.json().catch(function () { return null; }) : null;
        });
      }));
    }).then(function (list) {
      return list.filter(function (m) { return m && Number.isInteger(m.lessonId); });
    });
  }
  function findMeta(partition, id) {
    return caches.has(LIVE + partition).then(function (has) {
      if (!has) { return null; }
      return caches.open(LIVE + partition).then(function (cache) {
        return cache.match(metaKey(id));
      }).then(function (res) { return res ? res.json() : null; });
    }).catch(function () { return null; });
  }
  function persistable(m) {
    return {
      lessonId: m.lessonId, revision: m.revision, title: m.title, type: m.type,
      courseId: m.courseId, courseTitle: m.courseTitle, lessonUrl: m.lessonUrl,
      sizeBytes: m.sizeBytes, savedAt: m.savedAt, lastSync: m.lastSync,
      expiresAt: m.expiresAt, partition: m.partition
    };
  }
  function writeMeta(cache, meta) {
    return cache.put(metaKey(meta.lessonId), new Response(JSON.stringify(persistable(meta)), {
      headers: { 'Content-Type': 'application/json' }
    }));
  }
  function deleteLesson(cache, id) {
    var prefix = '/__offline__/lesson/' + id + '/';
    return cache.delete(metaKey(id)).then(function () { return cache.keys(); }).then(function (keys) {
      return Promise.all(keys.filter(function (r) {
        return new URL(r.url).pathname.indexOf(prefix) === 0;
      }).map(function (r) { return cache.delete(r); }));
    });
  }
  function estimate() {
    if (navigator.storage && navigator.storage.estimate) {
      return navigator.storage.estimate().catch(function () { return null; });
    }
    return Promise.resolve(null);
  }

  /* ── talking to the service worker and the server ────────────────────────── */
  function localPartition() {
    var match = /(?:^|;\s*)eduvia_offline_partition=([0-9a-f]{32})(?:;|$)/.exec(document.cookie);
    return match ? match[1] : null;
  }
  function stillCurrent(ctx) { return !!ctx.partition && localPartition() === ctx.partition; }
  function fetchSession() {
    return fetch(API + 'session/', {
      credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' }
    }).then(function (r) { return r.ok ? r.json() : null; }).then(function (s) {
      var good = s && s.ok === true && (!s.authenticated || PARTITION_RE.test(s.partition));
      return good ? s : null;
    }).catch(function () { return null; });
  }
  function sendDownload(lessonId, partition) {
    return navigator.serviceWorker.ready.then(function (reg) {
      var worker = reg.active;
      if (!worker) { return { ok: false, code: 'failed' }; }
      return new Promise(function (resolve) {
        var channel = new MessageChannel();
        var timer = setTimeout(function () { resolve({ ok: false, code: 'failed' }); }, DOWNLOAD_TIMEOUT_MS);
        channel.port1.onmessage = function (e) {
          clearTimeout(timer);
          resolve(e.data || { ok: false, code: 'failed' });
        };
        worker.postMessage(
          { type: 'EDUVIA_OFFLINE_DOWNLOAD', lessonId: lessonId, partition: partition },
          [channel.port2]
        );
      });
    }).catch(function () { return { ok: false, code: 'failed' }; });
  }

  /* ── lesson page: save / update / remove ─────────────────────────────────── */
  function initPanel(panel) {
    if (!supported()) { return; }
    var lessonId = parseInt(panel.getAttribute('data-lesson-id'), 10);
    var saveBtn = panel.querySelector('[data-offline-save]');
    var removeBtn = panel.querySelector('[data-offline-remove]');
    var statusEl = panel.querySelector('[data-offline-status]');
    var libLink = panel.querySelector('[data-offline-library]');
    var partition = null;
    if (!lessonId || !saveBtn || !removeBtn || !statusEl) { return; }
    libLink.textContent = t('library_link');

    function setStatus(text) { statusEl.textContent = text || ''; }
    function refresh() {
      return findMeta(partition, lessonId).then(function (meta) {
        saveBtn.textContent = meta ? t('update') : t('save');
        removeBtn.textContent = t('remove');
        removeBtn.hidden = !meta;
        setStatus(meta ? t('saved_at') + ' ' + formatTime(meta.savedAt) : '');
      });
    }

    navigator.serviceWorker.getRegistration('/').then(function (reg) {
      if (reg && reg.active) { return fetchSession(); }
      return new Promise(function (resolve) {
        navigator.serviceWorker.addEventListener('controllerchange', function () {
          fetchSession().then(resolve);
        }, { once: true });
        if (navigator.serviceWorker.controller) { fetchSession().then(resolve); }
      });
    }).then(function (session) {
      if (!session || !session.authenticated) { return; }
      partition = session.partition;
      injectStyles();
      panel.hidden = false;
      return refresh();
    }).catch(function () { /* the panel simply stays hidden */ });

    saveBtn.addEventListener('click', function () {
      if (!partition || localPartition() !== partition) { return; }
      saveBtn.disabled = true;
      removeBtn.disabled = true;
      setStatus(t('saving'));
      sendDownload(lessonId, partition).then(function (result) {
        saveBtn.disabled = false;
        removeBtn.disabled = false;
        if (result && result.ok) { return refresh(); }
        setStatus(errorText(result && result.code));
      });
    });
    removeBtn.addEventListener('click', function () {
      if (!partition || localPartition() !== partition) { return; }
      caches.open(LIVE + partition).then(function (cache) {
        return deleteLesson(cache, lessonId);
      }).then(refresh).then(function () { setStatus(t('removed')); });
    });
  }

  /* ── library ─────────────────────────────────────────────────────────────── */
  function checkOne(ctx, cache, meta) {
    return fetch(API + 'lesson/' + meta.lessonId + '/package/?meta=1', {
      credentials: 'same-origin', cache: 'no-store', redirect: 'manual',
      headers: { Accept: 'application/json' }
    }).then(function (res) {
      if (res.type === 'opaqueredirect' || res.status === 401) { meta.unverified = true; return; }
      if (res.status === 404 || res.status === 400) {
        /* access ended or the lesson changed type: the package must go */
        return deleteLesson(cache, meta.lessonId).then(function () {
          meta.removed = true;
          ctx.notices.push(t('removed_notice') + ' ' + meta.title);
        });
      }
      if (!res.ok) { meta.unverified = true; return; }
      return res.json().then(function (data) {
        if (!data || data.ok !== true || data.partition !== ctx.partition) {
          meta.unverified = true;
          return;
        }
        meta.updateAvailable = data.revision !== meta.revision;
        meta.unverified = false;
        meta.lastSync = Date.now();
        meta.expiresAt = Number(data.lease_expires_at) * 1000;
        return writeMeta(cache, meta);
      });
    }).catch(function () { meta.unverified = true; });
  }

  function renderList(ctx) {
    if (!stillCurrent(ctx)) { ctx.metas = []; }
    var root = ctx.root;
    clear(root);
    root.classList.remove('ol-reader');
    root.classList.add('ol-wrap');
    root.appendChild(h('h1', { class: 'ol-title', text: t('lib_title') }));
    if (ctx.staticMode || !ctx.online) {
      root.appendChild(h('p', { class: 'ol-note', text: t('lib_offline_note') }));
    }
    if (ctx.staticMode) {
      root.appendChild(h('p', {}, [h('a', { class: 'ol-link', href: '/courses/offline/', text: t('reload') })]));
    }
    root.appendChild(h('p', { class: 'ol-note', text: t('private_note') }));
    ctx.notices.forEach(function (text) { root.appendChild(h('p', { class: 'ol-warn', text: text })); });
    if (ctx.ambiguous) {
      root.appendChild(h('p', { class: 'ol-warn', text: t('lib_ambiguous') }));
      return;
    }
    var used = ctx.metas.reduce(function (s, m) { return s + (Number(m.sizeBytes) || 0); }, 0);
    var last = ctx.metas.reduce(function (s, m) { return Math.max(s, Number(m.lastSync) || 0); }, 0);
    var est = ctx.estimate;
    root.appendChild(h('ul', { class: 'ol-info' }, [
      h('li', { text: t('storage_library') + ': ' + formatBytes(used) }),
      est && est.usage !== undefined
        ? h('li', { text: t('storage_browser') + ': ' + formatBytes(est.usage) + ' / ' + formatBytes(est.quota) })
        : null,
      h('li', { text: t('lib_last_sync') + ': ' + formatTime(last) })
    ]));
    if (!ctx.metas.length) {
      root.appendChild(h('p', { text: t('lib_empty') }));
      return;
    }
    ctx.metas.forEach(function (meta) {
      var expired = !(meta.expiresAt > Date.now());
      var busy = !!ctx.busy[meta.lessonId];
      var badges = [];
      if (expired) { badges.push(h('span', { class: 'ol-badge ol-badge--warn', text: t('expired') })); }
      if (meta.updateAvailable) { badges.push(h('span', { class: 'ol-badge', text: t('update_available') })); }
      if (meta.unverified) { badges.push(h('span', { class: 'ol-badge ol-badge--muted', text: t('unverified') })); }
      var actions = [
        expired
          ? h('span', { class: 'ol-btn', 'aria-disabled': 'true', text: t('open') })
          : h('a', { class: 'ol-btn', href: '#lesson=' + meta.lessonId, text: t('open') })
      ];
      if (meta.updateAvailable && ctx.online && !ctx.staticMode) {
        actions.push(h('button', {
          class: 'ol-btn ol-btn--ghost', type: 'button', disabled: busy ? '' : null,
          text: busy ? t('saving') : t('update'),
          onclick: function () { onUpdate(ctx, meta); }
        }));
      }
      actions.push(h('button', {
        class: 'ol-btn ol-btn--ghost', type: 'button', disabled: busy ? '' : null,
        text: t('delete'), onclick: function () { onDelete(ctx, meta); }
      }));
      var typeLabel = meta.type === 'article' ? t('type_article') : t('type_text');
      root.appendChild(h('article', { class: 'ol-card' }, [
        h('h2', { class: 'ol-card-title', dir: 'auto', text: meta.title }),
        h('div', {}, badges),
        h('p', { class: 'ol-meta', dir: 'auto', text: [meta.courseTitle, typeLabel].filter(Boolean).join(' · ') }),
        h('p', { class: 'ol-meta', text:
          t('size_label') + ': ' + formatBytes(meta.sizeBytes) + ' · ' +
          t('saved_label') + ': ' + formatTime(meta.savedAt) + ' · ' +
          t('synced_label') + ': ' + formatTime(meta.lastSync) + ' · ' +
          t('expires_label') + ': ' + formatTime(meta.expiresAt) }),
        h('div', { class: 'ol-actions' }, actions)
      ]));
    });
  }

  function onDelete(ctx, meta) {
    if (!stillCurrent(ctx)) { return; }
    caches.open(LIVE + ctx.partition).then(function (cache) {
      return deleteLesson(cache, meta.lessonId);
    }).then(function () {
      ctx.metas = ctx.metas.filter(function (m) { return m.lessonId !== meta.lessonId; });
      renderList(ctx);
    });
  }

  function onUpdate(ctx, meta) {
    ctx.busy[meta.lessonId] = true;
    renderList(ctx);
    sendDownload(meta.lessonId, ctx.partition).then(function (result) {
      delete ctx.busy[meta.lessonId];
      if (result && result.ok && result.meta) {
        ctx.metas = ctx.metas.map(function (m) { return m.lessonId === meta.lessonId ? result.meta : m; });
      } else {
        ctx.notices.push(meta.title + ': ' + errorText(result && result.code));
      }
      renderList(ctx);
    });
  }

  function downloadAttachment(ctx, meta, att) {
    if (!stillCurrent(ctx) || !(meta.expiresAt > Date.now())) { return Promise.reject(new Error('expired')); }
    return caches.open(LIVE + ctx.partition).then(function (cache) {
      return cache.match(attKey(meta.lessonId, meta.revision, att.id));
    }).then(function (res) {
      if (!res) { throw new Error('missing'); }
      return res.blob();
    }).then(function (blob) {
      /* Always a download, never rendered: the type is forced to octet-stream. */
      var url = URL.createObjectURL(new Blob([blob], { type: 'application/octet-stream' }));
      var a = document.createElement('a');
      a.href = url;
      a.download = att.name || 'attachment';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 30000);
    });
  }

  function renderReader(ctx, id) {
    var root = ctx.root;
    clear(root);
    root.classList.remove('ol-wrap');
    root.classList.add('ol-reader');
    root.appendChild(h('a', { class: 'ol-link', href: '#', text: t('back') }));
    function say(key, cls) { root.appendChild(h('p', { class: cls || '', text: t(key) })); }
    if (!stillCurrent(ctx)) { say('lesson_missing'); return Promise.resolve(); }
    return caches.open(LIVE + ctx.partition).then(function (cache) {
      return cache.match(metaKey(id)).then(function (res) { return res ? res.json() : null; }).then(function (meta) {
        if (!meta) { say('lesson_missing'); return; }
        /* An expired lease is never opened. */
        if (!(meta.expiresAt > Date.now())) { say('lesson_expired', 'ol-warn'); return; }
        return cache.match(pkgKey(id, meta.revision)).then(function (res) { return res ? res.json() : null; }).then(function (pkg) {
          var lesson = pkg && pkg.lesson;
          if (!stillCurrent(ctx) || !pkg || pkg.revision !== meta.revision || !lesson || lesson.id !== id || typeof lesson.text !== 'string') {
            say('lesson_missing');
            return;
          }
          root.appendChild(h('h1', { class: 'ol-title', dir: 'auto', text: lesson.title }));
          if (lesson.description) { root.appendChild(h('p', { class: 'ol-note', dir: 'auto', text: lesson.description })); }
          var body = h('div', { class: 'ol-text' });
          lesson.text.split(/\n{2,}/).forEach(function (para) {
            if (para.trim()) { body.appendChild(h('p', { dir: 'auto', text: para })); }
          });
          root.appendChild(body);
          if (pkg.attachments && pkg.attachments.length) {
            var attachments = h('section', { class: 'ol-attachments' }, [
              h('h2', { class: 'ol-card-title', text: t('attachments') })
            ]);
            root.appendChild(attachments);
            pkg.attachments.forEach(function (att) {
              attachments.appendChild(h('div', { class: 'ol-att' }, [
                h('span', { dir: 'auto', text: att.name + ' (' + formatBytes(att.size) + ')' }),
                h('button', {
                  class: 'ol-btn ol-btn--ghost', type: 'button', text: t('download'),
                  onclick: function () { downloadAttachment(ctx, meta, att).catch(function () { say('lesson_missing'); }); }
                })
              ]));
            });
          }
        });
      });
    }).catch(function () { say('lesson_missing'); });
  }

  function initLibrary(root) {
    injectStyles();
    if (!('caches' in window)) {
      root.appendChild(h('p', { text: t('lib_unsupported') }));
      return;
    }
    var ctx = {
      root: root, staticMode: root.getAttribute('data-mode') === 'static',
      partition: null, ambiguous: false, metas: [], notices: [], estimate: null,
      online: navigator.onLine !== false, busy: {}
    };

    function loadPartition() {
      if (ctx.staticMode) {
        // A browser restart is fine, but a lone private cache is not identity.
        ctx.partition = localPartition();
        ctx.ambiguous = !ctx.partition;
        return Promise.resolve();
      }
      var p = root.getAttribute('data-partition') || '';
      return fetchSession().then(function (session) {
        ctx.partition = session && session.authenticated && session.partition === p ? p : null;
        ctx.ambiguous = !ctx.partition;
      });
    }
    function loadMetas() {
      if (!stillCurrent(ctx)) { ctx.metas = []; return Promise.resolve(); }
      return caches.has(LIVE + ctx.partition).then(function (has) {
        if (!has) { ctx.metas = []; return; }
        return caches.open(LIVE + ctx.partition).then(readMetas).then(function (metas) {
          ctx.metas = metas.sort(function (a, b) { return (b.savedAt || 0) - (a.savedAt || 0); });
        });
      });
    }
    function sync() {
      if (ctx.staticMode || !ctx.online || !ctx.partition || !ctx.metas.length) { return Promise.resolve(); }
      ctx.notices = [];
      return caches.open(LIVE + ctx.partition).then(function (cache) {
        return ctx.metas.reduce(function (chain, meta) {
          return chain.then(function () { return checkOne(ctx, cache, meta); });
        }, Promise.resolve());
      }).then(function () {
        ctx.metas = ctx.metas.filter(function (m) { return !m.removed; });
      });
    }
    function route() {
      var match = /^#lesson=(\d+)$/.exec(location.hash);
      if (match) { return renderReader(ctx, parseInt(match[1], 10)); }
      renderList(ctx);
      return Promise.resolve();
    }

    loadPartition().then(loadMetas).then(function () { return estimate(); }).then(function (est) {
      ctx.estimate = est;
      renderList(ctx);
      return sync();
    }).then(function () {
      if (!/^#lesson=/.test(location.hash)) { renderList(ctx); }
    }).then(function () {
      if (/^#lesson=/.test(location.hash)) { return route(); }
    }).catch(function () { renderList(ctx); });

    document.addEventListener('visibilitychange', function () {
      if (!document.hidden && !stillCurrent(ctx)) { loadMetas().then(route); }
    });
    window.addEventListener('pageshow', function (event) {
      if (event.persisted && !stillCurrent(ctx)) { loadMetas().then(route); }
    });
    window.addEventListener('offline', function () {
      if (!stillCurrent(ctx)) { loadMetas().then(route); }
    });
    window.addEventListener('hashchange', function () {
      loadMetas().then(route);
    });
  }

  function boot() {
    var panel = document.getElementById('offline-panel');
    if (panel) { initPanel(panel); }
    var root = document.getElementById('offline-root');
    if (root) { initLibrary(root); }
  }
  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', boot); }
  else { boot(); }
})();
