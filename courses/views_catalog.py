"""E48: catalogue and search views (filters, resume, recommendations).

Replaces courses.views.courses_view / search_courses in urls.py. Read-only.
"""
from django.db.models import Q
from django.shortcuts import render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_safe

from marketplace.models import Enrollment as MarketEnrollment

from . import catalog
from .models import Course, CourseEnrollment, LessonProgress, VideoProgress
from .utils import clean_text

RECOMMENDED_LIMIT = 4


def _subscription_plan():
    # the old search_courses passed this literal; nothing else computed it
    return 'free'


def _slug(course):
    return slugify(clean_text(course.title), allow_unicode=True) or 'default'


def _course_ids(user):
    if not getattr(user, 'is_authenticated', False):
        return set(), set()
    enrolled = set(CourseEnrollment.objects.filter(user=user).values_list('course_id', flat=True))

    enrolled |= set(MarketEnrollment.objects.filter(
        student=user, is_active=True).values_list('course_id', flat=True))
    owned = set(Course.objects.filter(
        Q(instructor=user.username) | Q(instructor_user=user)).values_list('pk', flat=True))
    return enrolled, owned


def _resume(user, ids):
    """Highest LessonProgress id with completed=False. There is no timestamp."""
    if not ids:
        return None
    row = (LessonProgress.objects
           .filter(user=user, completed=False, lesson__section__course_id__in=ids)
           .select_related('lesson__section__course').order_by('-id').first())
    if row is None:
        return None
    course = row.lesson.section.course
    return {
        'lesson_title': row.lesson.title,
        'course_title': course.title,
        'url': reverse('courses:lesson_view', kwargs={
            'course_id': course.pk, 'course_slug': _slug(course), 'lesson_id': row.lesson_id}),
    }


def _resume_video(user, ids):
    """The same record-order rule for the legacy video table, kept separate."""
    if not ids:
        return None
    row = (VideoProgress.objects
           .filter(user=user, completed=False, video__course_id__in=ids)
           .select_related('video__course').order_by('-id').first())
    if row is None:
        return None
    course = row.video.course
    return {
        'video_title': row.video.title,
        'course_title': course.title,
        'url': reverse('courses:course_details', kwargs={
            'course_id': course.pk, 'course_slug': _slug(course)}),
    }


def _recommended(enrolled, owned):
    if not enrolled:
        return []
    categories = set(Course.objects.filter(pk__in=enrolled).values_list('category', flat=True))
    rows = (Course.objects.filter(category__in=categories)
            .exclude(pk__in=enrolled | owned)
            .order_by('-average_rating', '-created_at', '-id')[:RECOMMENDED_LIMIT])

    return [{'title': c.title, 'url': reverse('courses:course_details', kwargs={
        'course_id': c.pk, 'course_slug': _slug(c)})} for c in rows]


def _context(request, with_blocks, base=None):
    if base is None:
        base = Course.objects.select_related('instructor_user')
    result = catalog.apply_catalog(request.GET, base)
    courses = result.queryset
    enrolled, owned = _course_ids(request.user)
    context = {
        'courses': courses,
        'enrolled_course_ids': sorted(enrolled),
        'instructor_course_ids': sorted(owned),
        'applied': result.applied,
        'catalog_options': catalog.options(Course),
        'catalog_count': len(courses),            # evaluates the queryset once; the template reuses it
        'catalog_action': request.path,
        'resume': None,
        'resume_video': None,
        'recommended': [],
    }
    if with_blocks and request.user.is_authenticated:
        context['resume'] = _resume(request.user, enrolled | owned)
        context['resume_video'] = _resume_video(request.user, enrolled | owned)
        context['recommended'] = _recommended(enrolled, owned)
    return context


@require_safe
def courses_view(request):
    return render(request, 'courses/courses.html', _context(request, with_blocks=True))


@require_safe
def search_courses(request):
    # an empty box with no filter still shows nothing, as it always did
    params = request.GET
    filtered = any(params.get(k) for k in ('difficulty', 'category', 'price', 'min_price',
                                           'max_price', 'instructor', 'sort'))
    base = (Course.objects.select_related('instructor_user')
            if (params.get('q') or filtered) else Course.objects.none())
    context = _context(request, with_blocks=False, base=base)
    context['query'] = context['applied']['q']
    context['subscription_plan'] = _subscription_plan()
    return render(request, 'courses/search_results.html', context)
