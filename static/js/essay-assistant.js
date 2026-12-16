/* Eduvia essay draft suggestions (E43). Teacher-only panel, rendered only when
 * the server flag is on. Every string from the server goes in through
 * textContent or .value, never as markup. The copy button only fills the
 * existing grade fields; the teacher still presses the existing Save button.
 * Arabic copy below is draft copy awaiting approval. */
(function () {
  'use strict';
  var E = {
    auth_required: 'سجّل الدخول مرة أخرى.', not_found: 'غير متاح.',
    not_pending: 'تم تصحيح هذا التسليم بالفعل.', no_text: 'النص المراجَع قصير جدًا أو فارغ.',
    confirmation_required: 'أكّد المراجعة أولًا.', unavailable: 'الخدمة غير متاحة حاليًا.',
    quota: 'تم بلوغ الحد اليومي.', provider: 'تعذّر الوصول إلى الخدمة. حاول لاحقًا.',
    invalid_output: 'تعذّر إعداد مسودة صالحة. حاول مرة أخرى.'
  };
  function injectStyles() {
    if (document.getElementById('ea-styles')) { return; }
    var s = document.createElement('style');
    s.id = 'ea-styles';
    s.textContent = [
      '.ea-panel{margin-block:.75rem;padding:.75rem 1rem;border:1px solid var(--border,#e2e8f0);border-radius:.6rem}',
      '.ea-panel summary{cursor:pointer;font-weight:600}',
      '.ea-panel label{display:block;margin-block:.6rem .2rem}',
      '.ea-panel textarea,.ea-panel input[type=number]{inline-size:100%;max-inline-size:100%;box-sizing:border-box;font:inherit;padding:.5rem .7rem;border:1px solid var(--border,#e2e8f0);border-radius:.5rem;background:var(--bg-panel,#fff);color:var(--text-h,#1e293b)}',
      '.ea-panel input[data-ea-score]{inline-size:7rem;display:block}',
      '.ea-panel :is(textarea,input):focus-visible{outline:2px solid var(--violet-500,#8b5cf6);outline-offset:2px}',
      '.ea-warn{color:#fbbf24;font-size:.9rem}',
      '.ea-btn{font:inherit;cursor:pointer;border:1px solid transparent;border-radius:.6rem;padding:.45rem 1rem;background:var(--violet-600,#7c3aed);color:#fff;margin-block-start:.6rem}',
      '.ea-btn[disabled]{opacity:.5;cursor:not-allowed}',
      '.ea-btn--ghost{background:transparent;color:inherit;border-color:var(--border,#cbd5e1)}',
      '.ea-btn:focus-visible,.ea-panel summary:focus-visible{outline:3px solid var(--violet-600,#7c3aed);outline-offset:2px}',
      '.ea-status{font-size:.9rem;margin:.5rem 0 0}'
    ].join('\n');
    document.head.appendChild(s);
  }
  function fillList(ul, items) {
    while (ul.firstChild) { ul.removeChild(ul.firstChild); }
    items.forEach(function (text) {
      var li = document.createElement('li');
      li.textContent = text;
      ul.appendChild(li);
    });
  }
  function validDraft(d) {
    function strings(a) { return Array.isArray(a) && a.every(function (x) { return typeof x === 'string'; }); }
    return d && Number.isInteger(d.score) && typeof d.feedback === 'string'
      && strings(d.strengths) && strings(d.improvements);
  }

  function init(panel) {
    if (panel.getAttribute('data-ea-ready')) { return; }
    panel.setAttribute('data-ea-ready', '1');
    var q = function (sel) { return panel.querySelector(sel); };
    var confirmBox = q('[data-ea-confirm]'), run = q('[data-ea-run]'), status = q('[data-ea-status]');
    var result = q('[data-ea-result]'), score = q('[data-ea-score]'), feedback = q('[data-ea-feedback]');
    var maxGrade = parseInt(panel.getAttribute('data-max-grade'), 10);
    var busy = false;
    function sync() { run.disabled = busy || !confirmBox.checked; }
    confirmBox.addEventListener('change', sync);
    sync();

    run.addEventListener('click', function () {
      if (busy || !confirmBox.checked) { return; }
      busy = true; sync();
      status.textContent = 'جارٍ التحضير…';
      var body = new FormData();
      body.append('excerpt', q('[data-ea-excerpt]').value);
      body.append('rubric', q('[data-ea-rubric]').value);
      body.append('confirm', '1');
      fetch(panel.getAttribute('data-url'), {
        method: 'POST', body: body, credentials: 'same-origin', cache: 'no-store',
        headers: { 'X-CSRFToken': panel.getAttribute('data-csrf') || '', Accept: 'application/json' }
      }).then(function (res) {
        return res.json().catch(function () { return null; }).then(function (b) { return { ok: res.ok, b: b }; });
      }).then(function (r) {
        if (r.ok && r.b && r.b.ok === true && validDraft(r.b.draft)) {
          score.value = String(r.b.draft.score);
          feedback.value = r.b.draft.feedback;
          fillList(q('[data-ea-strengths]'), r.b.draft.strengths);
          fillList(q('[data-ea-improvements]'), r.b.draft.improvements);
          result.hidden = false;
          status.textContent = 'المسودة جاهزة. راجعها وعدّلها قبل نسخها.';
        } else {
          var code = r.b && typeof r.b.error === 'string' ? r.b.error : '';
          status.textContent = E[code] || 'حدث خطأ.';
        }
      }).catch(function () {
        status.textContent = 'مشكلة في الاتصال. حاول مرة أخرى.';
      }).then(function () { busy = false; sync(); });
    });

    q('[data-ea-copy]').addEventListener('click', function () {
      var scope = panel.parentElement;
      var gradeInput = scope && scope.querySelector('input[name="grade"]');
      var feedbackInput = scope && scope.querySelector('textarea[name="feedback"]');
      var n = parseInt(score.value, 10);
      if (!gradeInput || !feedbackInput) { status.textContent = 'تعذّر العثور على خانات الدرجة.'; return; }
      if (!Number.isInteger(n) || n < 0 || n > maxGrade) {
        status.textContent = 'الدرجة يجب أن تكون رقمًا صحيحًا من 0 إلى ' + maxGrade + '.';
        return;
      }
      gradeInput.value = String(n);
      feedbackInput.value = feedback.value;
      gradeInput.focus();
      status.textContent = 'تم النسخ إلى خانات التصحيح. لم يُحفظ شيء بعد: راجع ثم اضغط حفظ.';
    });
  }
  injectStyles();
  Array.prototype.forEach.call(document.querySelectorAll('[data-ea]'), init);
})();
