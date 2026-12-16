"""E46: read-only summaries shared by the dashboard and the weekly task.

Every number comes from rows that exist. There is no attendance model and
LessonProgress has no timestamp, so sessions are "page opens" and course
progress is all-time. Nothing here is a rate or a percentage.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count
from django.utils import timezone

from courses.models import Course, CourseEnrollment, Lesson, LessonProgress
from courses.views_certificates import ARABIC_MONTHS, certificate_student_name
from groups.models import GroupAssignmentSubmission
from marketplace.models import Enrollment as MarketEnrollment
from notifications.models import Notification
from workshops.models import LiveSession

KIND_AR = {
    'system': 'النظام',
    'course': 'الكورسات',
    'live': 'الجلسات المباشرة',
    'assignment': 'الواجبات',
    'payment': 'المدفوعات',
    'subscription': 'الاشتراكات',
}
MAX_GRADED = 20
MAX_COURSES = 30
MAX_NOTIFICATIONS = 10


def _now():
    return timezone.now()


def tz():
    return ZoneInfo(settings.TIME_ZONE)


def local_now():
    return _now().astimezone(tz())


def date_ar(day):
    return '%d %s %d' % (day.day, ARABIC_MONTHS[day.month - 1], day.year)


def session_weeks(student, now, weeks=4):
    """Newest first. Each week runs Monday to Sunday in Cairo time, by the
    session's start_time (there is no join time to use)."""
    zone = now.tzinfo
    monday = now.date() - timedelta(days=now.weekday())
    first = monday - timedelta(weeks=weeks - 1)
    start = datetime.combine(first, time.min, tzinfo=zone)
    end = datetime.combine(monday + timedelta(days=7), time.min, tzinfo=zone)
    rows = list(LiveSession.objects.filter(
        participants=student, start_time__gte=start, start_time__lt=end,
    ).values_list('id', 'start_time'))
    buckets = [[] for _ in range(weeks)]
    for session_id, started in rows:
        index = (started.astimezone(zone).date() - first).days // 7
        if 0 <= index < weeks:
            buckets[index].append(session_id)
    result = []
    for index in reversed(range(weeks)):
        day = first + timedelta(weeks=index)
        result.append({'start': day, 'label': date_ar(day),
                       'opens': len(buckets[index]), 'distinct': len(set(buckets[index]))})
    return result


def opens_between(student, since, until):
    ids = list(LiveSession.objects.filter(
        participants=student, start_time__gte=since, start_time__lte=until
    ).values_list('id', flat=True))
    return {'opens': len(ids), 'distinct': len(set(ids))}


def graded_assignments(student, since=None):
    queryset = GroupAssignmentSubmission.objects.filter(
        student=student, graded_at__isnull=False)
    if since is not None:
        queryset = queryset.filter(graded_at__gte=since)
    zone = tz()
    rows = []
    for sub in queryset.select_related('assignment__group').order_by('-graded_at', '-id')[:MAX_GRADED]:
        rows.append({
            'group': getattr(sub.assignment.group, 'name', '') or '',
            'title': sub.assignment.title,
            'grade': sub.grade,
            'max': sub.assignment.max_grade,
            'date': date_ar(sub.graded_at.astimezone(zone).date()),
        })
    return rows


def course_progress(student):
    ids = set(CourseEnrollment.objects.filter(user=student).values_list('course_id', flat=True))
    ids |= set(MarketEnrollment.objects.filter(
        student=student, is_active=True).values_list('course_id', flat=True))
    if not ids:
        return []
    courses = list(Course.objects.filter(id__in=ids).order_by('title', 'id')[:MAX_COURSES])
    ids = [c.pk for c in courses]
    totals = {r['section__course_id']: r['n'] for r in
              Lesson.objects.filter(section__course_id__in=ids)
              .values('section__course_id').annotate(n=Count('id')).order_by()}
    done = {r['lesson__section__course_id']: r['n'] for r in
            LessonProgress.objects.filter(
                user=student, completed=True, lesson__section__course_id__in=ids)
            .values('lesson__section__course_id').annotate(n=Count('id')).order_by()}
    return [{'title': c.title, 'done': done.get(c.pk, 0), 'total': totals.get(c.pk, 0)}
            for c in courses]


def recent_notifications(student):
    zone = tz()
    rows = Notification.objects.filter(user=student).order_by('-created_at', '-id')[:MAX_NOTIFICATIONS]
    return [{'kind': KIND_AR.get(n.kind, 'أخرى'), 'title': n.title,
             'date': date_ar(n.created_at.astimezone(zone).date())} for n in rows]


def build_dashboard(student):
    now = local_now()
    weeks = session_weeks(student, now)
    return {
        'student_name': certificate_student_name(student),
        'weeks': weeks,
        'total_opens': sum(w['opens'] for w in weeks),
        'graded': graded_assignments(student),
        'courses': course_progress(student),
        'notifications': recent_notifications(student),
    }


def build_weekly(student, now=None):
    now = now or local_now()
    since = now - timedelta(days=7)
    stats = opens_between(student, since, now)
    return {
        'student_name': certificate_student_name(student),
        'opens': stats['opens'],
        'distinct': stats['distinct'],
        'graded': graded_assignments(student, since=since),
        'courses': course_progress(student),
    }
