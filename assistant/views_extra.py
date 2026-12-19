from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.transaction import non_atomic_requests
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from groups.models import GroupAssignmentSubmission

from . import essay, plan, services
from .usage import record_event
from .views import _json


def _no(status, code):
    return _json({'ok': False, 'error': code}, status)


@require_POST
@non_atomic_requests    # no transaction may stay open during the provider call
def essay_draft(request, assignment_id, submission_id):
    if not request.user.is_authenticated:
        return _no(401, 'auth_required')
    if not essay.essay_drafts_enabled():          # refuse before anything else
        return _no(404, 'not_found')

    from accounts.access import is_instructor     # current role, not a stale flag

    submission = (GroupAssignmentSubmission.objects
                  .select_related('assignment__group')
                  .filter(pk=submission_id, assignment_id=assignment_id).first())
    if (submission is None or not is_instructor(request.user)
            or submission.assignment.group.teacher_id != request.user.id):
        return _no(404, 'not_found')               # missing and forbidden look the same
    if submission.graded_at is not None:
        return _no(409, 'not_pending')
    if not (submission.content or '').strip():
        return _no(422, 'no_text')
    if request.POST.get('confirm') != '1':
        return _no(400, 'confirmation_required')

    assignment = submission.assignment
    try:
        draft = essay.draft_essay(
            request.user, max_grade=assignment.max_grade,
            excerpt_raw=request.POST.get('excerpt', '')[:20000],
            rubric_raw=request.POST.get('rubric', '')[:10000])
    except services.AssistantError as exc:
        return _no(exc.status, exc.code)
    return _json({'ok': True, 'draft': draft})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def study_plan(request):
    from accounts.access import is_student

    if not is_student(request.user):
        raise PermissionDenied
    context = {'plan': None, 'error': ''}
    status = 200
    if request.method == 'POST':
        with transaction.atomic():
            allowed = services._take(
                timezone.now().date(), 'plan:%s' % request.user.pk,
                settings.ASSISTANT_PLAN_DAILY_LIMIT)
        if not allowed:
            context['error'] = 'quota'
            status = 429
        else:
            context['plan'] = plan.build_plan(request.user)
            record_event(request.user, 'study_plan', 0)
            if request.POST.get('with_ai') == '1':
                run_ai = True
                # Only spend budget when there is a key to call with.
                if settings.GEMINI_API_KEY:
                    try:
                        services.reserve_budget(request.user)
                    except services.AssistantError:
                        context['ai_error'] = 'quota'
                        run_ai = False
                if run_ai:
                    context['plan']['ai'] = plan.ai_summary(request.user, context['plan'])
                    if context['plan']['ai']['state'] == 'ok':
                        from .usage import approx_tokens

                        payload_text = plan.ai_payload_text(context['plan'])
                        record_event(
                            request.user, 'study_plan_ai',
                            approx_tokens(payload_text, context['plan']['ai']['text']))
    return render(request, 'assistant/study_plan.html', context, status=status)
