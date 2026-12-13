"""E41 — authenticated endpoints for explicit offline lessons.

Every endpoint fails closed. A lesson that does not exist and a lesson the
student may not use answer identically (404), and enrollment is rechecked on
every package and attachment request.
"""
import os
import time

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, JsonResponse
from django.shortcuts import render
from django.utils.cache import patch_vary_headers
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from . import offline
from .models import Lesson
from .views_curriculum import _is_enrolled


def _json(data, status=200):
    response = JsonResponse(data, status=status, json_dumps_params={'ensure_ascii': False})
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    patch_vary_headers(response, ('Cookie',))
    return response


def _refuse(status, code):
    return _json({'ok': False, 'error': code}, status=status)


def _authorized_lesson(request, lesson_id):
    user = request.user
    if not user.is_authenticated:
        return None, _refuse(401, 'auth_required')
    lesson = (
        Lesson.objects.select_related('section__course').filter(pk=lesson_id).first()
    )
    if lesson is None or not _is_enrolled(user, lesson.section.course):
        return None, _refuse(404, 'not_found')
    if lesson.lesson_type not in offline.OFFLINE_LESSON_TYPES:
        return None, _refuse(400, 'unsupported_lesson_type')
    return lesson, None


def _library_param(request, name):
    raw = request.GET.get(name, '0')
    if not raw.isdigit() or len(raw) > 13:
        raise ValueError(name)
    return int(raw)


@require_GET
def offline_session(request):
    """Who is signed in, as an opaque partition. Safe for anonymous callers."""
    if not request.user.is_authenticated:
        response = _json({'ok': True, 'authenticated': False})
        response.delete_cookie('eduvia_offline_partition', samesite='Strict')
        return response
    partition = offline.offline_partition(request.user)
    response = _json({
        'ok': True,
        'authenticated': True,
        'partition': partition,
        'lease_expires_at': int(time.time()) + offline.LEASE_SECONDS,
        'limits': offline.limits(),
    })
    # Reading saved content must not guess the viewer from cache names. This
    # cookie names an account's local partition, but grants no server access.
    response.set_cookie('eduvia_offline_partition', partition,
                        max_age=offline.LEASE_SECONDS, secure=request.is_secure(),
                        samesite='Strict')
    return response


@require_GET
def offline_package(request, lesson_id):
    lesson, refusal = _authorized_lesson(request, lesson_id)
    if refusal:
        return refusal

    meta_only = request.GET.get('meta') == '1'
    prepared = offline.prepare_package(lesson)
    if prepared.size_bytes > offline.MAX_PACKAGE_BYTES:
        return _refuse(413, 'package_too_large')

    if not meta_only:
        # Advisory only: the library lives on the device, so the service worker
        # is the real gate. These checks stop an honest client early.
        try:
            library_count = _library_param(request, 'library_count')
            library_bytes = _library_param(request, 'library_bytes')
        except ValueError:
            return _refuse(400, 'bad_library_state')
        if library_count >= offline.MAX_SAVED_LESSONS:
            return _refuse(409, 'library_full')
        if library_bytes + prepared.size_bytes > offline.MAX_LIBRARY_BYTES:
            return _refuse(413, 'library_too_large')

    payload = offline.build_payload(prepared, lesson, request.user,
                                    include_body=not meta_only)
    return _json(payload)


@require_GET
def offline_attachment(request, lesson_id, attachment_id):
    lesson, refusal = _authorized_lesson(request, lesson_id)
    if refusal:
        return refusal
    rows = offline.eligible_attachments(lesson, attachment_id=attachment_id)
    if not rows:
        return _refuse(404, 'not_found')
    att = rows[0]
    size = offline.attachment_size(att)
    if size is None:
        return _refuse(404, 'not_found')
    if size > offline.MAX_PACKAGE_BYTES:
        return _refuse(413, 'package_too_large')

    response = FileResponse(
        att.file.open('rb'),
        as_attachment=True,
        filename=os.path.basename(att.file.name),
        content_type='application/octet-stream',
    )
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Security-Policy'] = "default-src 'none'; sandbox"
    patch_vary_headers(response, ('Cookie',))
    return response


@login_required
@never_cache
def offline_library(request):
    return render(request, 'courses/offline_library.html', {
        'offline_partition': offline.offline_partition(request.user),
    })
