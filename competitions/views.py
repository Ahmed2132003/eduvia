# competitions/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse, HttpResponsePermanentRedirect
from django.utils import timezone
from django.utils.text import slugify
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from io import BytesIO
import os
from django.conf import settings
import logging
import uuid
import re
from .models import Competition, Participant, Question, Answer, Certificate
from .forms import CompetitionForm
from django.urls import reverse

from access_control import can_access_competitions, ACCESS_DENIED_MESSAGE
from django.contrib.auth import get_user_model
from django.db.models import Q, Sum
from accounts.models import Profile
from gamification.models import XPEvent
from gamification.services import level_for_xp, level_title
from courses.views_certificates import arabic_date, certificate_student_name
from courses.models import CourseEnrollment
from payments import xpay
from payments.models import Payment

from .models import Certificate
from .prizes import competition_rank
from courses.models import Course, Lesson

logger = logging.getLogger(__name__)


def clean_text(text):
    """تنظيف النص من الأحرف غير المدعومة مع دعم الأحرف العربية"""
    if not text or not text.strip():
        return 'default-title'
    text = re.sub(r'[^\w\s\-\u0600-\u06FF]', '', str(text)).strip()
    cleaned = text if text else 'default-title'
    slugified = slugify(cleaned, allow_unicode=True)
    return slugified if slugified else 'default-title'


def check_instructor(user):
    return user.is_authenticated and getattr(user, 'role', None) == 'instructor'


def check_student(user):
    return user.is_authenticated and getattr(user, 'role', None) == 'student'


def redirect_old_competition_url(request, competition_id):
    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)
    return HttpResponsePermanentRedirect(
        reverse('competitions:competition_detail', kwargs={
            'competition_id': competition.id,
            'competition_title': cleaned_title
        })
    )


# ---- helper: تحقق من أهلية المستخدم للمسابقات أو ارجع رسالة خطأ ----
def _deny_competitions_access(request):
    """
    يُرجع HttpResponse برسالة 403 إذا كان الطلب AJAX/POST،
    أو redirect مع رسالة flash إذا كان GET.
    """
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.method == 'POST':
        return JsonResponse({"detail": ACCESS_DENIED_MESSAGE}, status=403)
    messages.error(request, ACCESS_DENIED_MESSAGE)
    return redirect('competitions:competition_list')


def _is_enrolled_or_owner(user, course):
    if course is None:
        return True
    if not user.is_authenticated:
        return False
    if course.instructor_user_id == user.id:
        return True
    return CourseEnrollment.objects.filter(user=user, course=course).exists()


@login_required
def competition_list(request):
    competitions = Competition.objects.all()
    if request.user.is_authenticated:
        visible = (
            Q(course__isnull=True)
            | Q(course__in=CourseEnrollment.objects.filter(
                user=request.user).values('course_id'))
            | Q(course__instructor_user=request.user)
        )
    else:
        visible = Q(course__isnull=True)
    competitions = competitions.filter(visible)
    now = timezone.now()
    logger.info(
        f"Rendering competition_list: now={now}, user={request.user.username}, "
        f"competitions_count={competitions.count()}"
    )
    return render(request, 'competitions/competition_list.html', {
        'competitions': competitions,
        'now': now,
        'user_can_access': can_access_competitions(request.user),
    })


@login_required
def create_competition(request):
    if not check_instructor(request.user):
        raise PermissionDenied("Only instructors can create competitions.")

    if request.method == 'POST':
        form = CompetitionForm(request.POST, user=request.user)
        if form.is_valid():
            competition = form.save(commit=False)
            competition.instructor = request.user
            cleaned_title = clean_text(competition.title)
            if not cleaned_title or cleaned_title == 'default-title':
                messages.error(request, "العنوان غير صالح.")
                return render(request, 'competitions/create_competition.html', {'form': form})
            if competition.entry_fee and competition.entry_fee > 0 and not xpay.is_configured():
                messages.error(request, 'المسابقات المدفوعة مش متاحة دلوقتي: الدفع أونلاين لسه مش متفعل. اعملها مجانية أو جرّب بعدين.')
                return render(request, 'competitions/create_competition.html', {'form': form})
            competition.save()
            messages.success(request, "Competition created successfully!")
            return redirect(
                'competitions:competition_detail',
                competition_id=competition.id,
                competition_title=cleaned_title
            )
        else:
            messages.error(request, form.errors)
    else:
        form = CompetitionForm(user=request.user)

    return render(request, 'competitions/create_competition.html', {'form': form})


@login_required
def competition_detail(request, competition_id, competition_title):
    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)

    if cleaned_title != competition_title:
        return HttpResponsePermanentRedirect(
            reverse('competitions:competition_detail', kwargs={
                'competition_id': competition_id,
                'competition_title': cleaned_title
            })
        )

    is_participant = False
    participant = None
    questions_with_status = []

    if check_student(request.user):
        is_participant = Participant.objects.filter(
            user=request.user, competition=competition
        ).exists()
        participant = Participant.objects.filter(
            user=request.user, competition=competition
        ).first()

        if participant:
            for question in competition.questions.all():
                answered = participant.answers.filter(question=question).exists()
                questions_with_status.append({
                    'question': question,
                    'answered': answered
                })

    return render(request, 'competitions/competition_detail.html', {
        'competition': competition,
        'is_participant': is_participant,
        'participant': participant,
        'is_instructor': check_instructor(request.user),
        'questions_with_status': questions_with_status,
        'slugified_competition_title': cleaned_title,
        'viewer_enrolled': _is_enrolled_or_owner(request.user, competition.course),
        'xpay_ready': xpay.is_configured(),
    })


@login_required
def edit_competition(request, competition_id, competition_title):
    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)

    if cleaned_title != competition_title:
        return redirect(
            'competitions:edit_competition',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    if not check_instructor(request.user):
        messages.error(request, "Only instructors can edit competitions.")
        return redirect(
            'competitions:competition_detail',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    if competition.instructor != request.user:
        messages.error(request, "You can only edit competitions that you created.")
        return redirect(
            'competitions:competition_detail',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    if request.method == 'POST':
        form = CompetitionForm(request.POST, instance=competition)
        if form.is_valid():
            form.save()
            messages.success(request, "Competition updated successfully!")
            return redirect(
                'competitions:competition_detail',
                competition_id=competition_id,
                competition_title=cleaned_title
            )
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = CompetitionForm(instance=competition)

    return render(request, 'competitions/edit_competition.html', {
        'form': form,
        'competition': competition,
    })


@login_required
def join_competition(request, competition_id, competition_title):
    # ---- التحقق من أهلية الوصول ----
    if not can_access_competitions(request.user):
        response = _deny_competitions_access(request)
        return response

    if not check_student(request.user):
        raise PermissionDenied("Only students can join competitions.")

    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)

    if cleaned_title != competition_title:
        return HttpResponsePermanentRedirect(
            reverse('competitions:join_competition', kwargs={
                'competition_id': competition_id,
                'competition_title': cleaned_title
            })
        )

    now = timezone.now()
    if not competition.is_active or competition.end_time < now:
        messages.error(request, "This competition is not available for joining.")
        return redirect(
            'competitions:competition_detail',
            competition_id=competition.id,
            competition_title=cleaned_title
        )

    if not _is_enrolled_or_owner(request.user, competition.course):
        messages.error(request, 'المسابقة دي لطلبة الكورس بس.')
        return redirect('competitions:competition_list')

    if competition.is_paid:
        if not xpay.is_configured():
            messages.error(request, 'المسابقة دي بمدخل مدفوع والدفع أونلاين لسه مش متفعل، فمش هينفع تنضم دلوقتي.')
            return redirect(
                'competitions:competition_detail',
                competition_id=competition.id,
                competition_title=cleaned_title,
            )
        payment = Payment.objects.create(
            user=request.user,
            amount=competition.entry_fee,
            purpose=Payment.Purpose.COMPETITION,
            object_id=str(competition.id),
            provider='xpay',
        )
        try:
            payload = xpay.create_payment(
                competition.entry_fee, 'EGP', str(payment.id), description=competition.title)
            payment_link = payload['payment_link']
        except (xpay.XPayError, KeyError):
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=['status'])
            messages.error(request, 'حصلت مشكلة في بدء الدفع. جرّب تاني بعد شوية.')
            return redirect(
                'competitions:competition_detail',
                competition_id=competition.id,
                competition_title=cleaned_title,
            )
        payment.provider_order_id = str(payload.get('provider_order_id', ''))[:64]
        payment.raw_response = payload.get('raw_response') or {}
        payment.save(update_fields=['provider_order_id', 'raw_response'])
        return redirect(payment_link)

    Participant.objects.get_or_create(user=request.user, competition=competition)
    messages.success(request, "You have joined the competition!")
    return redirect(
        'competitions:competition_detail',
        competition_id=competition.id,
        competition_title=cleaned_title
    )


@login_required
def add_question(request, competition_id, competition_title):
    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)

    if cleaned_title != competition_title:
        return redirect(
            'competitions:add_question',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    if not check_instructor(request.user):
        messages.error(request, "Only instructors can add questions.")
        return redirect(
            'competitions:competition_detail',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    if request.method == 'POST':
        text = request.POST.get('text', '').strip()
        question_type = request.POST.get('question_type', '').strip()
        choices = request.POST.get('choices', '')
        correct_answer = request.POST.get('correct_answer', '').strip()
        points = request.POST.get('points', '10')
        coins = request.POST.get('coins', '10')

        if text and question_type and correct_answer:
            try:
                points = int(points)
                coins = int(coins)
                if points < 0 or coins < 0:
                    messages.error(request, "Points and coins must be non-negative.")
                else:
                    Question.objects.create(
                        competition=competition,
                        text=text,
                        question_type=question_type,
                        choices=choices,
                        correct_answer=correct_answer,
                        points=points,
                        coins=coins
                    )
                    messages.success(request, "Question added successfully!")
                    return redirect(
                        'competitions:competition_detail',
                        competition_id=competition_id,
                        competition_title=cleaned_title
                    )
            except ValueError:
                messages.error(request, "Invalid points or coins value.")
        else:
            messages.error(request, "All required fields must be filled.")

    return render(request, 'competitions/add_question.html', {
        'competition': competition,
    })


@login_required
def answer_question(request, competition_id, competition_title, question_id):
    # ---- التحقق من أهلية الوصول ----
    if not can_access_competitions(request.user):
        response = _deny_competitions_access(request)
        return response

    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)

    if cleaned_title != competition_title:
        return redirect(
            'competitions:answer_question',
            competition_id=competition_id,
            competition_title=cleaned_title,
            question_id=question_id
        )

    if not check_student(request.user):
        messages.error(request, "Only students can answer questions.")
        return redirect(
            'competitions:competition_detail',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    participant = get_object_or_404(Participant, user=request.user, competition=competition)

    if not competition.is_ongoing:
        messages.error(request, "This competition is not active.")
        return redirect(
            'competitions:competition_detail',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    question = get_object_or_404(Question, id=question_id, competition=competition)

    import time as _time
    served_key = 'competition_{}_question_{}_served_at'.format(competition_id, question.id)

    if request.method != 'POST':
        # The serving time is recorded when the question is rendered to this user.
        request.session[served_key] = _time.time()

    if request.method == 'POST':
        answer_text = request.POST.get('answer', '').strip()

        served_at = request.session.get(served_key)
        if served_at is None or (_time.time() - served_at) > competition.question_time_limit:
            messages.error(request, "Time is up for this question.")
            return redirect(
                'competitions:competition_detail',
                competition_id=competition_id,
                competition_title=cleaned_title
            )

        try:
            saved_answer = Answer.objects.create(
                participant=participant,
                question=question,
                answer_text=answer_text
            )
            is_correct = saved_answer.is_correct

            # E47: XP is awarded once, inside Answer.save, through the gamification
            # service with a per-question key. Awarding here too doubled it.

            messages.success(
                request,
                "Answer submitted! {}".format("Correct!" if is_correct else "Incorrect.")
            )
        except Exception:
            messages.error(request, "You have already answered this question.")

        return redirect(
            'competitions:competition_detail',
            competition_id=competition_id,
            competition_title=cleaned_title
        )

    choices = (
        question.choices.split(',')
        if question.question_type == 'MCQ' and question.choices
        else []
    )

    return render(request, 'competitions/answer_question.html', {
        'competition': competition,
        'question': question,
        'choices': [c.strip() for c in choices],
    })


@login_required
def download_certificate(request, competition_id, competition_title):
    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)

    if cleaned_title != competition_title:
        return HttpResponsePermanentRedirect(
            reverse('competitions:download_certificate', kwargs={
                'competition_id': competition_id,
                'competition_title': cleaned_title
            })
        )

    participant = get_object_or_404(Participant, user=request.user, competition=competition)

    participants = Participant.objects.filter(competition=competition).order_by('-total_xp')
    rank = list(participants).index(participant) + 1 if participant in participants else 999

    if rank > 3:
        messages.error(request, "الشهادة متاحة للمراكز الثلاثة الأولى فقط.")
        return redirect(
            'competitions:leaderboard',
            competition_id=competition.id,
            competition_title=cleaned_title
        )

    certificate, _ = Certificate.objects.get_or_create(
        user=request.user,
        competition=competition,
        defaults={'certificate_number': str(uuid.uuid4())}
    )

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        topMargin=0.5 * inch, bottomMargin=1 * inch,
        leftMargin=0.5 * inch, rightMargin=0.5 * inch
    )
    elements = []
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        name='Title', fontName='Times-Roman', fontSize=32,
        textColor=colors.navy, alignment=1, spaceAfter=20, leading=36
    )
    subtitle_style = ParagraphStyle(
        name='Subtitle', fontName='Times-Roman', fontSize=20,
        textColor=colors.white, alignment=1, spaceAfter=15, leading=24
    )
    body_style = ParagraphStyle(
        name='Body', fontName='Times-Roman', fontSize=16,
        textColor=colors.white, alignment=1, spaceAfter=12, leading=20
    )
    stamp_style = ParagraphStyle(
        name='Stamp', fontName='Times-Roman', fontSize=14,
        textColor=colors.navy, alignment=1, spaceAfter=8, leading=16
    )
    signature_style = ParagraphStyle(
        name='Signature', fontName='Times-Italic', fontSize=12,
        textColor=colors.navy, alignment=1, spaceAfter=12, leading=14
    )

    competition_title_cleaned = clean_text(competition.title)
    from courses.views_certificates import certificate_student_name
    full_name = certificate_student_name(request.user)
    instructor = clean_text(competition.instructor.username)

    logo_path = os.path.join(settings.STATIC_ROOT, 'images', 'logo_eduvia1.png')
    company_logo_path = os.path.join(settings.STATIC_ROOT, 'images', 'creativity_code.png')

    logo_left = (
        Image(logo_path, width=1.5 * inch, height=1.5 * inch)
        if os.path.exists(logo_path)
        else Paragraph("Eduvia Logo", body_style)
    )
    logo_right = (
        Image(company_logo_path, width=1.5 * inch, height=1.5 * inch)
        if os.path.exists(company_logo_path)
        else Paragraph("Creativity Code Logo", body_style)
    )

    logo_table = Table([[logo_left, '', logo_right]], colWidths=[2 * inch, 4 * inch, 2 * inch])
    logo_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (0, 0), (0, 0), 'LEFT'),
        ('ALIGN', (-1, -1), (-1, -1), 'RIGHT'),
    ]))
    elements.append(logo_table)
    elements.append(Spacer(1, 0.3 * inch))

    elements.append(Paragraph("Certificate of Completion", title_style))
    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph("Eduvia", subtitle_style))
    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph(
        f"This certificate is proudly presented to <b>{full_name}</b> "
        f"for successfully completing the competition",
        body_style
    ))
    elements.append(Spacer(1, 0.1 * inch))
    elements.append(Paragraph(f"<b>{competition_title_cleaned}</b>", subtitle_style))
    elements.append(Spacer(1, 0.1 * inch))
    elements.append(Paragraph(f"Instructed by: {instructor}", body_style))
    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph("Congratulations on your dedication and achievement!", body_style))
    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph(f"Certificate Number: {certificate.certificate_number}", body_style))
    elements.append(Paragraph(f"Issued on: {certificate.issued_at.strftime('%B %d, %Y')}", body_style))
    elements.append(Spacer(1, 0.5 * inch))
    elements.append(Paragraph("Certified by: Eduvia", stamp_style))
    elements.append(Paragraph("Eng. Ahmed Ibrahim", signature_style))

    def draw_border(canvas, doc):
        canvas.saveState()
        canvas.linearGradient(0, 0, A4[0], A4[1], [colors.cyan, colors.lightcyan])
        canvas.setStrokeColor(colors.navy)
        canvas.setLineWidth(6)
        canvas.rect(0.25 * inch, 0.25 * inch, A4[0] - 0.5 * inch, A4[1] - 0.5 * inch, fill=0, stroke=1)
        canvas.setStrokeColor(colors.white)
        canvas.setLineWidth(2)
        canvas.rect(0.35 * inch, 0.35 * inch, A4[0] - 0.7 * inch, A4[1] - 0.7 * inch, fill=0, stroke=1)
        canvas.restoreState()

    doc.build(elements, onFirstPage=draw_border, onLaterPages=draw_border)
    buffer.seek(0)

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="certificate_{competition_title_cleaned}_{request.user.username}.pdf"'
    )
    response.write(buffer.getvalue())
    buffer.close()
    return response


LEADERBOARD_SIZE = 50
MAX_COURSE_LESSON_KEYS = 5000


def _level_fields(xp):
    level = level_for_xp(xp)
    return level, level_title(level)


def _entry(rank, user, xp, coins, viewer):
    """One leaderboard row with its level on the shared scale."""
    level, title = _level_fields(getattr(getattr(user, 'profile', None), 'xp', xp))
    return {
        'rank': rank, 'user': user, 'xp': xp, 'coins': coins,
        'level': level, 'level_title': title, 'is_me': user.pk == viewer.pk,
    }


def _podium(entries):
    """Top three in visual order: second, first, third."""
    top = entries[:3]
    return [top[i] for i in (1, 0, 2) if i < len(top)]


@login_required
def public_leaderboard(request):
    students = Profile.objects.filter(user__role='student', user__is_active=True)
    ranked = students.select_related('user').order_by('-xp', '-coins', 'user_id')
    entries = [
        _entry(rank, p.user, p.xp, p.coins, request.user)
        for rank, p in enumerate(ranked[:LEADERBOARD_SIZE], start=1)
    ]

    me = next((e for e in entries if e['is_me']), None)
    me_outside = False
    if me is None and getattr(request.user, 'role', None) == 'student':
        mine = Profile.objects.filter(user=request.user).first()
        if mine is not None:
            # Same ordering as above: more XP, then more coins, then lower user id
            ahead = students.filter(
                Q(xp__gt=mine.xp)
                | Q(xp=mine.xp, coins__gt=mine.coins)
                | Q(xp=mine.xp, coins=mine.coins, user_id__lt=mine.user_id)
            ).count()
            me = _entry(ahead + 1, request.user, mine.xp, mine.coins, request.user)
            me_outside = True
    return render(request, 'competitions/public_leaderboard.html', {
        'entries': entries,
        'podium': _podium(entries),
        'rows': entries[3:],
        'me': me,
        'me_outside': me_outside,
    })


@login_required
def course_leaderboard(request, course_id):
    course = get_object_or_404(Course, pk=course_id)
    lesson_ids = list(
        Lesson.objects.filter(section__course=course)
        .order_by('id').values_list('id', flat=True)[:MAX_COURSE_LESSON_KEYS]
    )
    entries = []
    if lesson_ids:  # no lessons means no query at all
        keys = [f'lesson:{lesson_id}' for lesson_id in lesson_ids]

        totals = list(
            XPEvent.objects.filter(
                reason='lesson', source_key__in=keys,
                user__role='student', user__is_active=True,
            )
            .values('user_id').annotate(xp=Sum('amount')).filter(xp__gt=0)
            .order_by('-xp', 'user_id')[:LEADERBOARD_SIZE]
        )
        User = get_user_model()
        users = {
            u.pk: u for u in User.objects.filter(
                pk__in=[t['user_id'] for t in totals]).select_related('profile')
        }
        for rank, row in enumerate(totals, start=1):
            user = users[row['user_id']]
            entry = _entry(rank, user, row['xp'], 0, request.user)
            entries.append(entry)
    return render(request, 'competitions/course_leaderboard.html', {
        'course': course,
        'has_lessons': bool(lesson_ids),
        'entries': entries,
        'podium': _podium(entries),
        'rows': entries[3:],
    })


def verify_competition_certificate(request, token):
    """Public page that proves a competition certificate is genuine."""
    certificate = get_object_or_404(
        Certificate.objects.select_related('user', 'competition'), verify_token=token,
    )
    competition = certificate.competition
    response = render(request, 'competitions/verify_competition_certificate.html', {
        'student_name': certificate_student_name(certificate.user),
        'competition': competition,
        'rank': competition_rank(competition, certificate.user),
        'issued_date': arabic_date(certificate.issued_at),
        'number': certificate.certificate_number,
        'leaderboard_url': reverse('competitions:leaderboard', kwargs={
            'competition_id': competition.pk,
            'competition_title': clean_text(competition.title),
        }),
    })
    response['X-Robots-Tag'] = 'noindex'
    return response


def leaderboard(request, competition_id, competition_title):
    competition = get_object_or_404(Competition, id=competition_id)
    cleaned_title = clean_text(competition.title)

    if cleaned_title != competition_title:
        return HttpResponsePermanentRedirect(
            reverse('competitions:leaderboard', kwargs={
                'competition_id': competition_id,
                'competition_title': cleaned_title
            })
        )

    participants = list(
        Participant.objects.filter(competition=competition)
        .select_related('user__profile').order_by('-total_xp')
    )
    # Overall level on the shared scale, readable as p.level / p.level_title in the template
    for p in participants:
        profile = getattr(p.user, 'profile', None)
        p.level, p.level_title = _level_fields(profile.xp if profile else 0)
    # Verification token of the viewer's certificate, once it has been issued
    certificate_token = None
    if request.user.is_authenticated:
        own_certificate = Certificate.objects.filter(
            user=request.user, competition=competition).first()
        certificate_token = own_certificate.verify_token if own_certificate else None

    return render(request, 'competitions/leaderboard.html', {
        'competition': competition,
        'participants': participants,
        'certificate_token': certificate_token,
        'slugified_competition_title': cleaned_title,
    })