from django.db.transaction import non_atomic_requests
from django.http import JsonResponse
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_POST

from courses.models import Lesson

from . import services


def _json(data, status=200):
    response = JsonResponse(data, status=status, json_dumps_params={'ensure_ascii': False})
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    patch_vary_headers(response, ('Cookie',))
    return response


@require_POST
@non_atomic_requests    # no outer transaction may stay open during the provider call
def generate(request, lesson_id, kind):
    if kind not in services.KINDS:
        return _json({'ok': False, 'error': 'not_found'}, 404)
    if not request.user.is_authenticated:
        return _json({'ok': False, 'error': 'auth_required'}, 401)

    from courses.views_curriculum import _is_enrolled   # lazy, as E41 does

    lesson = Lesson.objects.select_related('section__course').filter(pk=lesson_id).first()
    # Checked on every hit, cached or not. Unknown and forbidden look identical.
    if lesson is None or not _is_enrolled(request.user, lesson.section.course):
        return _json({'ok': False, 'error': 'not_found'}, 404)

    try:
        payload, cached = services.get_or_generate(request.user, lesson, kind)
    except services.AssistantError as exc:
        return _json({'ok': False, 'error': exc.code}, exc.status)
    return _json({'ok': True, 'kind': kind, 'cached': cached, 'data': payload})
