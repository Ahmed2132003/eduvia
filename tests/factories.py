"""E39 — مصنع بيانات مشترك للاختبارات: بينشئ صفوف حقيقية، ومبينفّذش قواعد عمل.

القاعدة: المصنع بيعمل حالة ابتدائية بس. التسجيل والتفعيل بيتم في الاختبار نفسه
عبر العملية الحقيقية، عشان الاختبار يختبر العملية مش المصنع.
"""
import itertools

_counter = itertools.count(1)


def _n():
    return next(_counter)


def make_user(username=None, role='student', **kwargs):
    from django.contrib.auth import get_user_model
    User = get_user_model()
    username = username or 'user-%d' % _n()
    user = User.objects.create_user(username=username, password='Testpass!23', **kwargs)
    if role and getattr(user, 'role', None) != role:
        User.objects.filter(pk=user.pk).update(role=role)
        user.refresh_from_db()
    return user


def make_instructor(**kwargs):
    return make_user(role='instructor', **kwargs)


def make_student(**kwargs):
    return make_user(role='student', **kwargs)


def make_course(instructor=None, price='0.00', **kwargs):
    from courses.models import Course
    n = _n()
    instructor = instructor or make_instructor()
    defaults = {
        'title': 'Course %d' % n,
        'description': 'd',
        'instructor': instructor.username,
    }
    if 'price' in [f.name for f in Course._meta.get_fields()]:
        defaults['price'] = price
    defaults.update(kwargs)
    return Course.objects.create(**defaults)


def make_lesson(course, video_url='https://youtu.be/abc123', **kwargs):
    from courses.models import Lesson, Section
    section = Section.objects.create(course=course, title='Section %d' % _n())
    return Lesson.objects.create(section=section, title='Lesson %d' % _n(),
                                 video_url=video_url, **kwargs)


def make_category():
    from groups.models import CurriculumCategory
    n = _n()
    return CurriculumCategory.objects.create(country='EG', stage='stage-%d' % n, grade='grade-%d' % n)


def make_group(teacher=None, category=None, **kwargs):
    from groups.models import TeacherGroup
    teacher = teacher or make_instructor()
    category = category or make_category()
    return TeacherGroup.objects.create(
        teacher=teacher, name='Group %d' % _n(), is_active=True, category=category, **kwargs,
    )


def make_membership(student, group):
    from groups.models import GroupMembership
    return GroupMembership.objects.create(student=student, group=group)


def make_plan(max_students=30, monthly_price='100.00'):
    from groups.models import GroupCapacityPlan
    return GroupCapacityPlan.objects.create(max_students=max_students, monthly_price=monthly_price)


def make_subscription(group, status='active', end_date='future', plan=None):
    from datetime import timedelta

    from django.utils import timezone
    from groups.models import GroupSubscription
    plan = plan or make_plan()
    if end_date == 'future':
        end_date = timezone.now() + timedelta(days=30)
    elif end_date == 'past':
        end_date = timezone.now() - timedelta(days=1)
    elif end_date == 'none':
        end_date = None
    return GroupSubscription.objects.create(
        group=group, plan=plan, status=status, end_date=end_date,
    )


def make_marketplace_enrollment(student, course, is_active=True, source='admin'):
    from marketplace.models import Enrollment
    return Enrollment.objects.create(
        student=student, course=course, is_active=is_active, source=source,
    )
