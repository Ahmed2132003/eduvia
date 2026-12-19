"""
projects/views.py
==================
تم إزالة جميع اعتماديات نظام الاشتراكات والخطط (check_subscription, subscription_plan).
الوصول محمي الآن عبر can_access_projects (كورس نشط آخر 60 يوم).
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import HttpResponsePermanentRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.utils.timezone import now
import os
import re

from core.access import can_access, access_denied_message, ACCESS_DENIED_MESSAGE
from django.db import transaction
from django.db.models import F

from accounts.models import Profile
from gamification.models import XPEvent
from gamification.services import award_xp

from courses.models import UserProfile
from courses.views import instructor_required

from .forms import (
    FileForm,
    InviteUserForm,
    MessageForm,
    ProjectCommentForm,
    ProjectForm,
    RoomForm,
    RoomTaskForm,
    SubmissionCommentForm,
    SubmissionRatingForm,
    TaskForm,
    TaskSubmissionForm,
)
from .models import (
    CollaborationRoom,
    JoinRequest,
    Project,
    ProjectComment,
    RoomFile,
    RoomMessage,
    RoomTask,
    SubmissionComment,
    SubmissionRating,
    Task,
    TaskSubmission,
    ContributorCertificate,
    maybe_issue_contributor_certificate,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def clean_text(text):
    """تنظيف النص من الأحرف غير المدعومة مع دعم الأحرف العربية."""
    if not text or not text.strip():
        return 'default-title'
    text = re.sub(r'[^\w\s\-\u0600-\u06FF]', '', text).strip()
    cleaned = text if text else 'default-title'
    slugified = slugify(cleaned, allow_unicode=True)
    return slugified if slugified else 'default-title'


def _slugify(text: str) -> str:
    return slugify(clean_text(text), allow_unicode=True) or 'default-title'


def _access_denied(request):
    """رد موحَّد عند رفض الوصول لغير المؤهلين."""
    if request.headers.get('Accept') == 'application/json':
        return JsonResponse({"detail": ACCESS_DENIED_MESSAGE}, status=403)
    messages.error(request, ACCESS_DENIED_MESSAGE)
    return redirect('projects:project_list')


# ---------------------------------------------------------------------------
# Project List
# ---------------------------------------------------------------------------

def projects_view(request):
    """عرض قائمة المشاريع - مفتوح للجميع (القراءة فقط)."""
    projects = Project.objects.all()
    for project in projects:
        project.slugified_title = _slugify(project.title)
    return render(request, 'projects/projects.html', {'projects': projects})


# ---------------------------------------------------------------------------
# Project Details
# ---------------------------------------------------------------------------

DIFFICULTY_VALUES = ('easy', 'medium', 'hard')


@login_required
def contribution_centre(request):
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    profile = getattr(request.user, 'courses_profile', None)
    is_student = profile is not None and profile.role == 'student'

    if request.method == 'POST':
        task_id = request.POST.get('task_id', '')
        task = (Task.objects.select_related('project').filter(pk=task_id).first()
                if task_id.isdigit() else None)
        if task is None:
            messages.error(request, 'المهمة دي مش موجودة.')
        elif not is_student:
            messages.error(request, 'الطلبة بس هما اللي يقدروا ياخدوا مهام.')
        elif task.completed or task.project.status not in ('open', 'in_progress'):
            messages.error(request, 'المهمة دي مش متاحة دلوقتي.')
        elif task.assigned_to.filter(pk=request.user.pk).exists():
            messages.info(request, 'إنت واخد المهمة دي خلاص.')
        else:
            task.assigned_to.add(request.user)
            messages.success(request, 'تمام، المهمة بقت بتاعتك. ابدأ شغل وسلّم الحل لما تخلص.')
        return redirect('projects:contribution_centre')

    difficulty = request.GET.get('difficulty', '')
    tasks = (
        Task.objects.filter(project__status__in=['open', 'in_progress'], completed=False)
        .select_related('project').order_by('-created_at')
    )
    if difficulty in DIFFICULTY_VALUES:
        tasks = tasks.filter(difficulty=difficulty)
    else:
        difficulty = ''
    tasks = list(tasks)

    task_ids = [t.id for t in tasks]
    assigned_ids = set(
        Task.assigned_to.through.objects.filter(user_id=request.user.pk, task_id__in=task_ids)
        .values_list('task_id', flat=True)
    )
    open_submission_ids = set(
        TaskSubmission.objects.filter(
            student=request.user, status='submitted', task_id__in=task_ids)
        .values_list('task_id', flat=True)
    )
    for task in tasks:
        task.is_assigned = task.id in assigned_ids
        task.has_open_submission = task.id in open_submission_ids
        task.slug_title = _slugify(task.title)

    return render(request, 'projects/contribution_centre.html', {
        'tasks': tasks,
        'difficulty': difficulty,
        'is_student': is_student,
    })


@login_required
def project_details(request, project_id, project_title):
    """تفاصيل المشروع - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    project = get_object_or_404(Project, id=project_id)
    slugified = _slugify(project.title)

    if slugified != project_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:project_details',
                    kwargs={'project_id': project_id, 'project_title': slugified})
        )

    tasks = project.tasks.all()
    for task in tasks:
        task.slugified_title = _slugify(task.title)
    comments = project.comments.all()
    form = ProjectCommentForm()

    return render(request, 'projects/project_details.html', {
        'project': project,
        'tasks': tasks,
        'comments': comments,
        'form': form,
    })


# ---------------------------------------------------------------------------
# Add Project (Instructor only)
# ---------------------------------------------------------------------------

@login_required
@instructor_required
def add_project(request):
    """إضافة مشروع - للمدرسين الذين لديهم كورس نشط."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    if request.method == 'POST':
        form = ProjectForm(request.POST, request.FILES)
        if form.is_valid():
            project = form.save(commit=False)
            project.instructor = request.user
            project.save()
            messages.success(request, 'تم إنشاء المشروع بنجاح!')
            return redirect(
                'projects:project_details',
                project_id=project.id,
                project_title=_slugify(project.title),
            )
        messages.error(request, 'يرجى تصحيح الأخطاء أدناه.')
    else:
        form = ProjectForm()

    return render(request, 'projects/add_project.html', {'form': form})


# ---------------------------------------------------------------------------
# Add Task (Instructor only)
# ---------------------------------------------------------------------------

@login_required
@instructor_required
def add_task(request, project_id, project_title):
    """إضافة مهمة لمشروع - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    project = get_object_or_404(Project, id=project_id)
    slugified = _slugify(project.title)

    if slugified != project_title:
        return redirect('projects:add_task', project_id=project_id,
                        project_title=slugified)

    if request.method == 'POST':
        form = TaskForm(request.POST)
        if form.is_valid():
            task = form.save(commit=False)
            task.project = project
            task.save()
            form.save_m2m()
            return redirect('projects:project_details',
                            project_id=project.id, project_title=slugified)
    else:
        form = TaskForm()

    return render(request, 'projects/add_task.html', {
        'form': form, 'project': project,
    })


# ---------------------------------------------------------------------------
# Join Task (Student)
# ---------------------------------------------------------------------------

@login_required
def join_task(request, task_id, task_title=None):
    """الانضمام إلى مهمة - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    task = get_object_or_404(Task, id=task_id)
    project_slug = _slugify(task.project.title)

    if hasattr(request.user, 'courses_profile') and \
            request.user.courses_profile.role != 'student':
        messages.error(request, 'فقط الطلاب يمكنهم الانضمام إلى المهام.')
        return redirect('projects:project_details',
                        project_id=task.project.id, project_title=project_slug)

    if request.user in task.assigned_to.all():
        messages.info(request, 'أنت بالفعل منضم لهذه المهمة.')
        return redirect('projects:project_details',
                        project_id=task.project.id, project_title=project_slug)

    if request.method == 'POST':
        task.assigned_to.add(request.user)
        messages.success(request, 'لقد انضممت للمهمة بنجاح!')

    return redirect('projects:project_details',
                    project_id=task.project.id, project_title=project_slug)


# ---------------------------------------------------------------------------
# Submit Task (Student)
# ---------------------------------------------------------------------------

@login_required
def submit_task(request, task_id, task_title):
    """تقديم حل لمهمة - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    task = get_object_or_404(Task, id=task_id)
    slugified = _slugify(task.title)

    if slugified != task_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:submit_task',
                    kwargs={'task_id': task_id, 'task_title': slugified})
        )

    if request.user not in task.assigned_to.all():
        messages.error(request, 'أنت غير معيَّن لهذه المهمة.')
        return redirect('projects:project_details',
                        project_id=task.project.id,
                        project_title=_slugify(task.project.title))

    if request.method == 'POST':
        existing = TaskSubmission.objects.filter(
            task=task, student=request.user, status='changes_requested').first()
        form = TaskSubmissionForm(request.POST, instance=existing)
        if form.is_valid():
            submission = form.save(commit=False)
            submission.task = task
            submission.student = request.user
            submission.status = 'submitted'
            submission.approved = False
            submission.approved_at = None
            submission.save()
            messages.success(request, 'تم تقديم الحل بنجاح!')
            return redirect('projects:project_details',
                            project_id=task.project.id,
                            project_title=_slugify(task.project.title))
        messages.error(request, 'يرجى تصحيح الأخطاء أدناه.')
    else:
        form = TaskSubmissionForm()

    return render(request, 'projects/submit_task.html', {
        'form': form, 'task': task, 'project': task.project,
    })


# ---------------------------------------------------------------------------
# Approve Submission (Instructor)
# ---------------------------------------------------------------------------

@login_required
@instructor_required
def request_changes(request, submission_id):
    submission = get_object_or_404(
        TaskSubmission.objects.select_related('task__project', 'student'), pk=submission_id)
    task = submission.task
    project = task.project
    if not can_access(request.user, 'projects'):
        return _access_denied(request)
    if project.instructor != request.user:
        messages.error(request, 'مش مسموح لك تراجع الحلول دي.')
        return redirect('projects:project_details',
                        project_id=project.id, project_title=_slugify(project.title))

    if request.method == 'POST':
        feedback = (request.POST.get('feedback') or '').strip()
        if not feedback:
            messages.error(request, 'اكتب ملاحظاتك للطالب الأول.')
            return render(request, 'projects/request_changes.html', {'submission': submission})
        submission.status = 'changes_requested'
        submission.approved = False
        submission.feedback = feedback
        submission.save(update_fields=['status', 'approved', 'feedback'])
        messages.success(request, 'اتبعتت ملاحظاتك للطالب وطلبنا منه تعديل الحل.')
        return redirect('projects:task_submissions',
                        task_id=task.id, task_title=_slugify(task.title))

    return render(request, 'projects/request_changes.html', {'submission': submission})


@login_required
@instructor_required
def approve_submission(request, submission_id):
    """الموافقة على تقديم - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    submission = get_object_or_404(TaskSubmission, id=submission_id)
    project = submission.task.project

    if project.instructor != request.user:
        messages.error(request, 'غير مصرح لك بالموافقة على هذا التقديم.')
        return redirect('projects:project_details',
                        project_id=project.id,
                        project_title=_slugify(project.title))

    if request.method == 'POST':
        was_approved = submission.approved
        submission.approved = True
        submission.feedback = request.POST.get('feedback', '')
        submission.approved_at = now()
        submission.status = 'accepted'
        submission.save()
        submission.task.completed = True
        submission.task.completed_at = now()
        submission.task.save()
        if not was_approved:
            with transaction.atomic():
                if submission.task.xp_reward > 0:
                    award_xp(submission.student, submission.task.xp_reward,
                             XPEvent.Reason.ASSIGNMENT,
                             source_key=f'task:{submission.task_id}')
                if submission.task.coins_reward > 0:
                    Profile.objects.filter(user=submission.student).update(
                        coins=F('coins') + submission.task.coins_reward)
                maybe_issue_contributor_certificate(submission.student)
        messages.success(request, 'تمت الموافقة على التقديم!')
        return redirect('projects:project_details',
                        project_id=project.id,
                        project_title=_slugify(project.title))

    return render(request, 'projects/approve_submission.html',
                  {'submission': submission})


# ---------------------------------------------------------------------------
# Project Comment
# ---------------------------------------------------------------------------

@login_required
def add_project_comment(request, project_id, project_title):
    """إضافة تعليق على مشروع - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    project = get_object_or_404(Project, id=project_id)
    slugified = _slugify(project.title)

    if slugified != project_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:add_project_comment',
                    kwargs={'project_id': project_id, 'project_title': slugified})
        )

    if request.method == 'POST':
        form = ProjectCommentForm(request.POST)
        if form.is_valid():
            comment = form.save(commit=False)
            comment.project = project
            comment.user = request.user
            comment.save()
            messages.success(request, 'تم إضافة التعليق!')
            return redirect('projects:project_details',
                            project_id=project.id, project_title=slugified)
    else:
        form = ProjectCommentForm()

    return render(request, 'projects/add_comment.html', {
        'form': form, 'project': project,
    })


# ---------------------------------------------------------------------------
# Task Submissions
# ---------------------------------------------------------------------------

@login_required
def task_submissions(request, task_id, task_title):
    """عرض حلول المهمة - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    task = get_object_or_404(Task, id=task_id)
    slugified = _slugify(task.title)

    if slugified != task_title:
        return redirect('projects:task_submissions',
                        task_id=task_id, task_title=slugified)

    submissions = task.submissions.all().select_related(
        'student'
    ).prefetch_related('comments', 'ratings')

    return render(request, 'projects/task_submissions.html', {
        'task': task,
        'project': task.project,
        'submissions': submissions,
        'comment_form': SubmissionCommentForm(),
        'rating_form': SubmissionRatingForm(),
    })


# ---------------------------------------------------------------------------
# Submission Comment & Rating
# ---------------------------------------------------------------------------

@login_required
def add_submission_comment(request, submission_id):
    """إضافة تعليق على حل - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    submission = get_object_or_404(TaskSubmission, id=submission_id)
    task = submission.task

    if request.method == 'POST':
        form = SubmissionCommentForm(request.POST)
        if form.is_valid():
            comment = form.save(commit=False)
            comment.submission = submission
            comment.user = request.user
            comment.save()
            messages.success(request, 'تم إضافة التعليق بنجاح!')

    return redirect('projects:task_submissions',
                    task_id=task.id, task_title=_slugify(task.title))


@login_required
def rate_submission(request, submission_id):
    """تقييم حل - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    submission = get_object_or_404(TaskSubmission, id=submission_id)
    task = submission.task

    if request.method == 'POST':
        form = SubmissionRatingForm(request.POST)
        if form.is_valid():
            SubmissionRating.objects.update_or_create(
                submission=submission,
                user=request.user,
                defaults={'rating': form.cleaned_data['rating']},
            )
            messages.success(request, 'تم تقييم الحل بنجاح!')

    return redirect('projects:task_submissions',
                    task_id=task.id, task_title=_slugify(task.title))


@login_required
def distinguish_submission(request, submission_id):
    """تمييز حل - للمدرس فقط، يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    submission = get_object_or_404(TaskSubmission, id=submission_id)
    task = submission.task

    if request.user != submission.task.project.instructor:
        messages.error(request, 'فقط منشئ المشروع يمكنه تمييز الحل.')
        return redirect('projects:task_submissions',
                        task_id=task.id, task_title=_slugify(task.title))

    if request.method == 'POST':
        submission.is_distinguished = True
        submission.save()
        messages.success(request, 'تم تمييز الحل بنجاح!')

    return redirect('projects:task_submissions',
                    task_id=task.id, task_title=_slugify(task.title))


# ---------------------------------------------------------------------------
# Collaboration Rooms
# ---------------------------------------------------------------------------

@login_required
def create_room(request):
    """إنشاء غرفة تعاون - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    if request.method == 'POST':
        form = RoomForm(request.POST)
        if form.is_valid():
            room = form.save(commit=False)
            room.creator = request.user
            room.save()
            room.members.add(request.user)
            messages.success(request, 'تم إنشاء الغرفة بنجاح!')
            return redirect('projects:room_detail',
                            room_id=room.id, room_title=_slugify(room.title))
    else:
        form = RoomForm()

    return render(request, 'projects/create_room.html', {'form': form})


@login_required
def join_room(request, room_id, room_title):
    """الانضمام إلى غرفة - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    room = get_object_or_404(CollaborationRoom, id=room_id)
    slugified = _slugify(room.title)

    if slugified != room_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:join_room',
                    kwargs={'room_id': room_id, 'room_title': slugified})
        )

    if request.user not in room.members.all():
        room.members.add(request.user)
        messages.success(request, 'لقد انضممت للغرفة!')

    return redirect('projects:room_detail', room_id=room.id, room_title=slugified)


def room_list(request):
    """قائمة الغرف - مفتوحة للجميع (القراءة فقط)."""
    rooms = CollaborationRoom.objects.all()
    for room in rooms:
        room.slugified_title = _slugify(room.title)
    join_requests = (
        JoinRequest.objects.filter(user=request.user)
        if request.user.is_authenticated else []
    )
    return render(request, 'projects/room_list.html', {
        'rooms': rooms, 'join_requests': join_requests,
    })


@login_required
def room_detail(request, room_id, room_title):
    """تفاصيل غرفة التعاون - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    room = get_object_or_404(CollaborationRoom, id=room_id)
    slugified = _slugify(room.title)

    if slugified != room_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:room_detail',
                    kwargs={'room_id': room_id, 'room_title': slugified})
        )

    is_member = request.user in room.members.all() or request.user == room.creator
    join_request = (
        JoinRequest.objects.filter(room=room, user=request.user).first()
        if request.user.is_authenticated else None
    )

    if is_member:
        message_form = MessageForm()
        file_form = FileForm()
        task_form = RoomTaskForm()
        todo_tasks = room.tasks.filter(status='todo')
        in_progress_tasks = room.tasks.filter(status='in_progress')
        done_tasks = room.tasks.filter(status='done')
    else:
        message_form = file_form = task_form = None
        todo_tasks = in_progress_tasks = done_tasks = None

    if request.method == 'POST' and is_member:
        if 'message_submit' in request.POST:
            mf = MessageForm(request.POST)
            if mf.is_valid():
                msg = mf.save(commit=False)
                msg.room = room
                msg.user = request.user
                msg.save()
                return redirect('projects:room_detail',
                                room_id=room.id, room_title=slugified)
        elif 'file_submit' in request.POST:
            ff = FileForm(request.POST, request.FILES)
            if ff.is_valid():
                f = ff.save(commit=False)
                f.room = room
                f.uploaded_by = request.user
                f.save()
                return redirect('projects:room_detail',
                                room_id=room.id, room_title=slugified)
        elif 'task_submit' in request.POST:
            tf = RoomTaskForm(request.POST)
            if tf.is_valid():
                t = tf.save(commit=False)
                t.room = room
                t.save()
                return redirect('projects:room_detail',
                                room_id=room.id, room_title=slugified)

    return render(request, 'projects/room_detail.html', {
        'room': room,
        'is_member': is_member,
        'join_request': join_request,
        'message_form': message_form,
        'file_form': file_form,
        'task_form': task_form,
        'todo_tasks': todo_tasks,
        'in_progress_tasks': in_progress_tasks,
        'done_tasks': done_tasks,
    })


@login_required
def request_join_room(request, room_id, room_title=None):
    """طلب الانضمام إلى غرفة - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    room = get_object_or_404(CollaborationRoom, id=room_id)
    slugified = _slugify(room.title)

    if room_title and slugified != room_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:request_join_room',
                    kwargs={'room_id': room_id, 'room_title': slugified})
        )

    if request.user == room.creator or request.user in room.members.all():
        messages.info(request, 'أنت بالفعل عضو في هذه الغرفة.')
        return redirect('projects:room_list')

    if JoinRequest.objects.filter(
        user=request.user, room=room, status__in=['pending', 'rejected']
    ).exists():
        messages.info(request, 'لقد قدمت طلب انضمام لهذه الغرفة مسبقًا.')
        return redirect('projects:room_list')

    JoinRequest.objects.create(room=room, user=request.user, status='pending')
    messages.success(request, 'تم إرسال طلب الانضمام بنجاح.')
    return redirect('projects:room_list')


@login_required
def manage_join_requests(request, room_id, room_title):
    """إدارة طلبات الانضمام - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    room = get_object_or_404(CollaborationRoom, id=room_id)
    slugified = _slugify(room.title)

    if slugified != room_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:manage_join_requests',
                    kwargs={'room_id': room_id, 'room_title': slugified})
        )

    if request.user != room.creator:
        messages.error(request, 'فقط منشئ الغرفة يمكنه إدارة طلبات الانضمام.')
        return redirect('projects:room_detail', room_id=room.id, room_title=slugified)

    join_requests = room.join_requests.filter(status='pending')

    if request.method == 'POST':
        request_id = request.POST.get('request_id')
        action = request.POST.get('action')
        join_request = get_object_or_404(JoinRequest, id=request_id, room=room)

        if action == 'accept':
            join_request.status = 'accepted'
            join_request.save()
            room.members.add(join_request.user)
            label = 'دعوة' if join_request.is_invitation else 'طلب انضمام'
            messages.success(request, f'تم قبول {label} {join_request.user.username}.')
        elif action == 'reject':
            join_request.status = 'rejected'
            join_request.save()
            label = 'دعوة' if join_request.is_invitation else 'طلب انضمام'
            messages.success(request, f'تم رفض {label} {join_request.user.username}.')

        return redirect('projects:manage_join_requests',
                        room_id=room.id, room_title=slugified)

    return render(request, 'projects/manage_join_requests.html', {
        'room': room,
        'join_requests': join_requests,
        'invite_form': InviteUserForm(),
    })


@login_required
def invite_user(request, room_id, room_title):
    """دعوة مستخدم إلى غرفة - يتطلب كورسًا نشطًا."""
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    room = get_object_or_404(CollaborationRoom, id=room_id)
    slugified = _slugify(room.title)

    if slugified != room_title:
        return HttpResponsePermanentRedirect(
            reverse('projects:invite_user',
                    kwargs={'room_id': room_id, 'room_title': slugified})
        )

    if request.user != room.creator:
        messages.error(request, 'فقط منشئ الغرفة يمكنه دعوة الأعضاء.')
        return redirect('projects:room_detail', room_id=room.id, room_title=slugified)

    if request.method == 'POST':
        form = InviteUserForm(request.POST)
        if form.is_valid():
            invited_user = form.cleaned_data['user']
            if invited_user in room.members.all():
                messages.info(request, f'{invited_user.username} هو بالفعل عضو.')
            else:
                _, created = JoinRequest.objects.get_or_create(
                    room=room,
                    user=invited_user,
                    defaults={'status': 'pending', 'is_invitation': True},
                )
                if created:
                    messages.success(request, f'تم إرسال دعوة إلى {invited_user.username}.')
                else:
                    messages.info(request, f'تم إرسال دعوة إلى {invited_user.username} مسبقًا.')
            return redirect('projects:manage_join_requests',
                            room_id=room.id, room_title=slugified)
    else:
        form = InviteUserForm()

    return render(request, 'projects/invite_user.html', {
        'form': form, 'room': room,
    })

# ---------------------------------------------------------------------------
# Contributor certificate (PDF)
# ---------------------------------------------------------------------------

CERT_FONT = 'Helvetica'
ARABIC_MONTHS = ('يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو',
                 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر')


def _register_arabic_font():
    """Registers the bundled Arabic font for reportlab, once per process."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    path = os.path.join(
        settings.BASE_DIR, 'projects', 'static', 'projects', 'fonts',
        'NotoSansArabic-Regular.ttf')
    if not os.path.exists(path):
        return 'Helvetica'
    if 'NotoArabic' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('NotoArabic', path))
    return 'NotoArabic'


def _shape(text):
    """Shapes Arabic for reportlab; Latin-only strings are left alone."""
    text = str(text)
    if not any('\u0600' <= ch <= '\u06ff' for ch in text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
    except ImportError:
        return text
    return get_display(arabic_reshaper.reshape(text))


@login_required
def contributor_certificate(request, certificate_number):
    from io import BytesIO
    from xml.sax.saxutils import escape

    from django.http import HttpResponse
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    certificate = get_object_or_404(
        ContributorCertificate.objects.select_related('user'),
        certificate_number=certificate_number)
    if certificate.user != request.user and not request.user.is_staff:
        messages.error(request, 'الشهادة دي مش بتاعتك.')
        return redirect('accounts:profile')

    font = _register_arabic_font()
    name = certificate.user.get_full_name() or certificate.user.username
    name_font = font if any('\u0600' <= ch <= '\u06ff' for ch in name) else 'Helvetica'
    issued = certificate.issued_at
    issue_date = '%d %s %d' % (issued.day, ARABIC_MONTHS[issued.month - 1], issued.year)
    reference = str(certificate.verify_token)[:8].upper()

    base = getSampleStyleSheet()
    site_style = ParagraphStyle('site', parent=base['Title'], fontName=font,
                                fontSize=30, alignment=1, textColor=colors.HexColor('#6d28d9'))
    title_style = ParagraphStyle('title', parent=base['Title'], fontName=font,
                                 fontSize=24, alignment=1, spaceAfter=18)
    name_style = ParagraphStyle('name', parent=base['Normal'], fontName=name_font,
                                fontSize=20, alignment=1, leading=30)
    body_style = ParagraphStyle('body', parent=base['Normal'], fontName=font,
                                fontSize=14, alignment=1, leading=24)

    line = 'أتم %d مساهمة مقبولة وحصل على %d نقطة خبرة' % (
        certificate.accepted_count, certificate.xp_total)

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=1.2 * inch, bottomMargin=1 * inch)
    story = [
        Paragraph('Eduvia', site_style),
        Spacer(1, 0.3 * inch),
        Paragraph(escape(_shape('شهادة مساهم')), title_style),
        Spacer(1, 0.35 * inch),
        Paragraph(escape(_shape(name)), name_style),
        Spacer(1, 0.3 * inch),
        Paragraph(escape(_shape(line)), body_style),
        Spacer(1, 0.8 * inch),
    ]
    details = Table([
        [certificate.certificate_number, escape(_shape('رقم الشهادة'))],
        [escape(_shape(issue_date)), escape(_shape('تاريخ الإصدار'))],
        [reference, escape(_shape('مرجع التحقق'))],
    ], colWidths=[3 * inch, 2 * inch])
    details.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica'),
        ('FONTNAME', (0, 1), (0, 1), font),   # the issue date carries an Arabic month
        ('FONTNAME', (1, 0), (1, -1), font),
        ('FONTSIZE', (0, 0), (-1, -1), 11),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(details)
    doc.build(story)

    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = (
        'attachment; filename="contributor-certificate-%s.pdf"' % certificate.certificate_number)
    return response


# ---------------------------------------------------------------------------
# R31: graduation projects
# ---------------------------------------------------------------------------
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import GraduationProject


def _gp_slug(project):
    # Falls back to 'team' so reverse() never gets an empty path segment
    # (e.g. if _slugify strips an all-Arabic title to an empty string).
    return _slugify(project.title) or 'team'


def _gp_detail_redirect(project):
    return redirect(
        'projects:graduation_team_detail',
        project_id=project.pk,
        project_title=_gp_slug(project),
    )


def _gp_is_instructor(user):
    return getattr(user, 'role', None) == 'instructor'


def _gp_parse_datetime(raw):

    """Parse a datetime-local string; return None when empty or invalid."""
    raw = (raw or '').strip()
    if not raw:
        return None
    try:
        value = parse_datetime(raw)
    except ValueError:
        return None
    if value is None:
        return None
    if settings.USE_TZ and timezone.is_naive(value):
        value = timezone.make_aware(value)
    elif not settings.USE_TZ and timezone.is_aware(value):
        value = timezone.make_naive(value)
    return value


@login_required
def graduation_team_list(request):
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    my_teams = list(
        GraduationProject.objects.filter(members=request.user)
        .select_related('mentor')
        .prefetch_related('members')
        .order_by('deadline')
    )
    is_instructor = _gp_is_instructor(request.user)
    if is_instructor:
        mentored_teams = list(
            GraduationProject.objects.filter(mentor=request.user)

            .select_related('mentor')
            .prefetch_related('members')
            .order_by('deadline')
        )
    else:
        mentored_teams = []

    return render(request, 'projects/graduation_team_list.html', {
        'my_teams': my_teams,
        'mentored_teams': mentored_teams,
        'my_teams_count': len(my_teams),
        'mentored_teams_count': len(mentored_teams),
        'is_instructor': is_instructor,
        'is_student': request.user.role == 'student',
    })


@login_required
def graduation_team_create(request):
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    if request.user.role != 'student':
        messages.error(request, 'إنشاء فرق مشاريع التخرج متاح للطلاب فقط.')
        return redirect('projects:graduation_team_list')

    User = get_user_model()

    def show_form(values):
        return render(request, 'projects/graduation_team_create.html', {
            'values': values,
            'mentors': User.objects.filter(role='instructor').order_by('username'),

            'min_members': GraduationProject.MIN_MEMBERS,
            'max_members': GraduationProject.MAX_MEMBERS,
        })

    if request.method != 'POST':
        return show_form({})

    title = request.POST.get('title', '').strip()
    description = request.POST.get('description', '').strip()
    mentor_raw = request.POST.get('mentor_id', '').strip()
    deadline_raw = request.POST.get('deadline', '').strip()
    members_raw = request.POST.get('members', '')
    values = {
        'title': title,
        'description': description,
        'mentor_id': mentor_raw,
        'deadline': deadline_raw,
        'members': members_raw,
    }

    if not title:
        messages.error(request, 'لازم تكتب عنوان للمشروع.')
        return show_form(values)

    names = {
        n.strip() for n in members_raw.replace('،', ',').split(',') if n.strip()
    }
    member_ids = {u.pk for u in User.objects.filter(username__in=names)}
    member_ids.add(request.user.pk)

    if len(member_ids) < GraduationProject.MIN_MEMBERS:
        messages.error(

            request,
            'الفريق لازم يكون فيه على الأقل %d أعضاء.' % GraduationProject.MIN_MEMBERS,
        )
        return show_form(values)
    if len(member_ids) > GraduationProject.MAX_MEMBERS:
        messages.error(
            request,
            'الفريق مينفعش يزيد عن %d أعضاء.' % GraduationProject.MAX_MEMBERS,
        )
        return show_form(values)

    deadline = _gp_parse_datetime(deadline_raw)
    if deadline is None:
        messages.error(request, 'لازم تحدد موعد التسليم بصيغة صحيحة.')
        return show_form(values)
    if deadline <= timezone.now():
        messages.error(request, 'موعد التسليم لازم يكون في المستقبل.')
        return show_form(values)

    mentor = None
    if mentor_raw:
        try:
            mentor_pk = int(mentor_raw)
        except ValueError:
            mentor_pk = None
        if mentor_pk is not None:
            mentor = User.objects.filter(pk=mentor_pk, role='instructor').first()
        if mentor is None:
            messages.error(request, 'المشرف لازم يكون مدرّس.')
            return show_form(values)

    with transaction.atomic():

        project = GraduationProject.objects.create(
            title=title,
            description=description,
            mentor=mentor,
            created_by=request.user,
            deadline=deadline,
            status='forming',
        )
        project.members.set(member_ids)

    messages.success(request, 'تم تكوين الفريق بنجاح.')
    return _gp_detail_redirect(project)


@login_required
def graduation_team_detail(request, project_id, project_title):
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    project = get_object_or_404(
        GraduationProject.objects.select_related('mentor', 'created_by'),
        pk=project_id,
    )

    is_member = project.members.filter(pk=request.user.pk).exists()
    is_mentor = project.mentor_id == request.user.pk
    is_instructor = _gp_is_instructor(request.user)

    if not (is_member or is_mentor or is_instructor):
        messages.error(request, 'مش مسموحلك تفتح صفحة الفريق ده.')
        return redirect('projects:graduation_team_list')


    if _slugify(project.title) != project_title:
        return _gp_detail_redirect(project)

    User = get_user_model()

    if request.method == 'POST':
        if not is_member:
            messages.error(request, 'بس أعضاء الفريق يقدروا يضيفوا أعضاء جداد.')
            return _gp_detail_redirect(project)

        username = request.POST.get('username', '').strip()
        with transaction.atomic():
            locked = GraduationProject.objects.select_for_update().get(pk=project.pk)
            new_user = User.objects.filter(username=username).first() if username else None
            if new_user is None:
                messages.error(request, 'اسم المستخدم ده مش موجود.')
            elif locked.members.filter(pk=new_user.pk).exists():
                messages.error(request, 'الطالب ده عضو في الفريق بالفعل.')
            elif locked.is_full:
                messages.error(
                    request,
                    'الفريق وصل للحد الأقصى (%d أعضاء).' % GraduationProject.MAX_MEMBERS,
                )
            else:
                locked.members.add(new_user)
                messages.success(request, 'تمت إضافة العضو للفريق.')
        return _gp_detail_redirect(project)

    members = list(project.members.all().order_by('username'))
    profiles = {p.user_id: p for p in Profile.objects.filter(user__in=members)}
    members_data = []
    for m in members:

        prof = profiles.get(m.pk)
        members_data.append({
            'user': m,
            'name': (prof.full_name if prof and prof.full_name else m.username),
            'xp': prof.xp if prof else 0,
        })

    team_size = len(members)
    return render(request, 'projects/graduation_team_detail.html', {
        'project': project,
        'slug': _gp_slug(project),
        'members_data': members_data,
        'team_size': team_size,
        'max_members': GraduationProject.MAX_MEMBERS,
        'can_add_member': is_member and team_size < GraduationProject.MAX_MEMBERS,
        'can_record': is_mentor or is_instructor,
    })


@login_required
def graduation_record_presentation(request, project_id, project_title):
    if not can_access(request.user, 'projects'):
        return _access_denied(request)

    project = get_object_or_404(
        GraduationProject.objects.select_related('mentor'), pk=project_id,
    )

    is_mentor = project.mentor_id == request.user.pk
    if not (is_mentor or _gp_is_instructor(request.user)):
        messages.error(request, 'تسجيل العرض النهائي متاح للمشرف أو المدرّس فقط.')
        if project.members.filter(pk=request.user.pk).exists():

            return _gp_detail_redirect(project)
        return redirect('projects:graduation_team_list')

    if _slugify(project.title) != project_title:
        return redirect(
            'projects:graduation_record_presentation',
            project_id=project.pk,
            project_title=_gp_slug(project),
        )

    def show_form(values):
        return render(request, 'projects/graduation_presentation.html', {
            'project': project,
            'slug': _gp_slug(project),
            'values': values,
        })

    if request.method != 'POST':
        return show_form({})

    raw_at = request.POST.get('presentation_at', '').strip()
    url = request.POST.get('presentation_url', '').strip()
    values = {'presentation_at': raw_at, 'presentation_url': url}

    presentation_at = _gp_parse_datetime(raw_at)
    if presentation_at is None:
        messages.error(request, 'لازم تحدد تاريخ ووقت العرض بصيغة صحيحة.')
        return show_form(values)
    if not url:
        messages.error(request, 'لازم تكتب رابط تسجيل العرض.')
        return show_form(values)
    try:

        URLValidator()(url)
    except ValidationError:
        messages.error(request, 'رابط التسجيل مش صحيح.')
        return show_form(values)

    project.presentation_at = presentation_at
    project.presentation_url = url
    fields = ['presentation_at', 'presentation_url']
    if project.status in ('forming', 'active'):
        project.status = 'submitted'
        fields.append('status')
    project.save(update_fields=fields)

    messages.success(request, 'تم تسجيل العرض النهائي بنجاح.')
    return _gp_detail_redirect(project)
