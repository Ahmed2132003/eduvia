"""E40 — الملفين اللي لازم يتقدموا من جذر الموقع، مش من /static/.

السبب: نطاق الـ service worker بيبدأ من مسار الملف، فملف في /static/sw.js
بيتحكم في /static/ بس ومش بيمسك صفحات الموقع. عشان كده /sw.js بيتقدم من
view بيقرا الملف الأصلي من static/js/sw.js ويحقن رقم الإصدار.
"""
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse

STATIC_DIR = Path(settings.BASE_DIR) / 'static'
SW_PATH = STATIC_DIR / 'js' / 'sw.js'
MANIFEST_PATH = STATIC_DIR / 'manifest.webmanifest'

RELEASE_PLACEHOLDER = '__PWA_RELEASE__'


def service_worker(request):
    """يقدّم /sw.js بنوع JavaScript ونطاق كامل وبدون كاش."""
    try:
        source = SW_PATH.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise Http404('sw.js is missing')

    body = source.replace(RELEASE_PLACEHOLDER, settings.PWA_RELEASE_ID)
    response = HttpResponse(body, content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response


def manifest(request):
    """يقدّم /manifest.webmanifest بالنوع الرسمي."""
    try:
        body = MANIFEST_PATH.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise Http404('manifest.webmanifest is missing')

    response = HttpResponse(body, content_type='application/manifest+json')
    response['Cache-Control'] = 'no-cache'
    return response
