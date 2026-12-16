"""
courses/decorators.py
=====================
Role-Based Access Control decorators for the courses app.
"""

from functools import wraps
from django.shortcuts import redirect
from django.contrib import messages
from django.http import JsonResponse


def _is_ajax(request):
    """
    Detect AJAX / JSON requests.
    curriculum_builder.js uses fetch() with Content-Type: application/json,
    so we check that header in addition to the classic XMLHttpRequest one.
    """
    return (
        'application/json' in request.headers.get('Content-Type', '')
        or 'application/json' in request.headers.get('Accept', '')
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    )


def instructor_required(view_func):
    """
    Decorator that restricts access to instructor-only views.

    Rules:
    - Unauthenticated users → redirect to login  (or JSON 403 for AJAX).
    - Authenticated students (role != 'instructor') → redirect to
      the dedicated 'access_denied' page  (or JSON 403 for AJAX).
    - Superusers are always allowed through.
    - Instructors pass through normally.

    AJAX / JSON requests ALWAYS receive a JsonResponse so that fetch()
    calls in the curriculum builder never receive an HTML redirect page.
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        # 1. Must be logged in
        if not request.user.is_authenticated:
            if _is_ajax(request):
                return JsonResponse(
                    {'ok': False, 'error': 'Authentication required.'},
                    status=403,
                )
            messages.error(request, 'You need to be logged in.')
            return redirect('accounts:login')

        # 2. الدور الرسمي بس (E37) — السوبر يوزر جوه الهيلبر، ومفيش رجوع للبروفايل
        from accounts.access import is_instructor
        if is_instructor(request.user):
            return view_func(request, *args, **kwargs)

        # 5. Student (or any non-instructor) → access denied
        if _is_ajax(request):
            return JsonResponse(
                {'ok': False, 'error': 'Instructor access required.'},
                status=403,
            )
        return redirect('courses:access_denied')

    return wrapper