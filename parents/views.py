import re

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.access import is_student

from . import summary
from .models import CODE_ALPHABET, CODE_LENGTH, ParentLink, generate_code, invite_cutoff

CODE_RE = re.compile('[%s]{%d}' % (CODE_ALPHABET, CODE_LENGTH))

# One message for unknown, used, expired and malformed codes: a wrong code must
# not reveal whether it exists.
MSG_INVALID = 'الرمز غير صحيح، أو منتهي الصلاحية، أو سبق استخدامه.'
MSG_SELF = 'لا يمكنك ربط حسابك بنفسك.'
MSG_ALREADY = 'حسابك مرتبط بهذا الطالب بالفعل.'


def redeem_code(user, raw):
    """Returns None on success, otherwise an Arabic message."""
    code = (raw or '').strip().upper()
    if not CODE_RE.fullmatch(code):
        return MSG_INVALID
    link = ParentLink.objects.select_related('student').filter(code=code).first()
    if link is None:
        return MSG_INVALID
    if link.student_id == user.pk:
        return MSG_SELF
    if link.status != ParentLink.Status.PENDING or link.parent_id is not None or link.is_expired:
        return MSG_INVALID
    student = link.student
    if student.role != 'student' or not student.is_active:
        return MSG_INVALID
    if ParentLink.objects.filter(parent=user, student=student).exists():
        return MSG_ALREADY
    try:
        with transaction.atomic():
            # Conditional update: of two simultaneous redemptions only one wins.
            won = ParentLink.objects.filter(
                pk=link.pk, status=ParentLink.Status.PENDING, parent__isnull=True,
                created_at__gte=invite_cutoff(),
            ).update(parent=user, status=ParentLink.Status.ACTIVE, linked_at=timezone.now())
    except IntegrityError:
        return MSG_ALREADY
    return None if won == 1 else MSG_INVALID


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def link(request):
    if request.method == 'POST':
        error = redeem_code(request.user, request.POST.get('code', ''))
        if error is None:
            return redirect('parents:dashboard')
        return render(request, 'parents/link.html', {'error': error}, status=400)
    return render(request, 'parents/link.html', {'error': ''})


@login_required
@require_POST
def invite(request):
    if not is_student(request.user):
        return HttpResponseForbidden()
    exists = ParentLink.objects.filter(
        student=request.user, status=ParentLink.Status.PENDING,
        parent__isnull=True, created_at__gte=invite_cutoff()).exists()
    if not exists:
        for _attempt in range(5):
            try:
                with transaction.atomic():
                    ParentLink.objects.create(student=request.user, code=generate_code())
                break
            except IntegrityError:
                continue
    return redirect('accounts:profile')


@login_required
@require_POST
def preferences(request, student_id):
    """The parent's own weekly-report choices for one linked student."""
    link = ParentLink.objects.filter(
        parent=request.user, student_id=student_id,
        status=ParentLink.Status.ACTIVE).first()
    if link is None:
        raise Http404
    link.weekly_email_enabled = request.POST.get('weekly_email') == '1'
    link.weekly_whatsapp_enabled = request.POST.get('weekly_whatsapp') == '1'
    link.save(update_fields=['weekly_email_enabled', 'weekly_whatsapp_enabled'])
    return redirect('%s?student=%s' % (reverse('parents:dashboard'), link.student_id))


@login_required
@require_POST
def revoke(request, link_id):
    """Either side of a link can withdraw it; nobody else can touch it."""
    link = ParentLink.objects.filter(pk=link_id).first()
    if link is None or request.user.pk not in (link.student_id, link.parent_id):
        raise Http404
    link.status = ParentLink.Status.REVOKED
    link.save(update_fields=['status'])
    if request.user.pk == link.student_id:
        return redirect('accounts:profile')
    return redirect('parents:dashboard')


@login_required
@never_cache
def dashboard(request):
    links = list(ParentLink.objects.filter(parent=request.user, status=ParentLink.Status.ACTIVE)
                 .select_related('student').order_by('linked_at', 'id')[:20])
    if not links:
        return redirect('parents:link')
    selected = links[0]
    raw = request.GET.get('student', '')
    if raw.isdigit():
        # only ids the parent is actively linked to; anything else is ignored
        selected = next((l for l in links if l.student_id == int(raw)), selected)
    return render(request, 'parents/dashboard.html', {
        'data': summary.build_dashboard(selected.student),
        'selected_id': selected.student_id,
        'prefs': {'link_id': selected.pk,
                  'weekly_email_enabled': selected.weekly_email_enabled,
                  'weekly_whatsapp_enabled': selected.weekly_whatsapp_enabled},
        'students': [{'id': l.student_id, 'name': summary.certificate_student_name(l.student)}
                     for l in links],
    })
