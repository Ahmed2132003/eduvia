"""E40 — الملفين اللي لازم يتقدموا من جذر الموقع، مش من /static/.

السبب: نطاق الـ service worker بيبدأ من مسار الملف، فملف في /static/sw.js
بيتحكم في /static/ بس ومش بيمسك صفحات الموقع. عشان كده /sw.js بيتقدم من
view بيقرا الملف الأصلي من static/js/sw.js ويحقن رقم الإصدار.
"""
import json
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.templatetags.static import static

STATIC_DIR = Path(settings.BASE_DIR) / 'static'
SW_PATH = STATIC_DIR / 'js' / 'sw.js'
MANIFEST_PATH = STATIC_DIR / 'manifest.webmanifest'

RELEASE_PLACEHOLDER = '__PWA_RELEASE__'
STATIC_BASE_PLACEHOLDER = '__PWA_STATIC_URL__'


def service_worker(request):
    """يقدّم /sw.js بنوع JavaScript ونطاق كامل وبدون كاش."""
    try:
        source = SW_PATH.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise Http404('sw.js is missing')

    body = (
        source.replace(RELEASE_PLACEHOLDER, settings.PWA_RELEASE_ID)
        .replace(STATIC_BASE_PLACEHOLDER, settings.STATIC_URL)
    )
    response = HttpResponse(body, content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache'
    return response


def manifest(request):
    """يقدّم /manifest.webmanifest بالنوع الرسمي."""
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise Http404('manifest.webmanifest is missing')

    # مسارات الأيقونات بتتحسب بـ static() عشان لو الـ storage بقى بيحط hash
    # في اسم الملف، الـ manifest يتبع الاسم الجديد بدل ما يكسر.
    for icon in data.get('icons', []):
        if not icon['src'].startswith(('http://', 'https://')):
            icon['src'] = static(icon['src'])

    response = HttpResponse(
        json.dumps(data, ensure_ascii=False, indent=2),
        content_type='application/manifest+json',
    )
    response['Cache-Control'] = 'no-cache'
    return response
