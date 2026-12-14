

from datetime import timedelta
from django.utils.timezone import now

# ── استيراد على مستوى الـ module حتى يعمل patch في الاختبارات ──
try:
    from courses.models import CourseEnrollment
except ImportError:
    CourseEnrollment = None

try:
    from courses.models import VideoProgress
except ImportError:
    VideoProgress = None

# ── ثوابت ──
COURSE_ACCESS_DAYS = 60

ACCESS_DENIED_MESSAGE = (
    "يجب الاشتراك في كورس واحد على الأقل خلال آخر 60 يومًا لاستخدام هذه الخدمة."
)


# ─────────────────────────────────────────────────────────────────────────────
# E36 — سياسة وصول واحدة صريحة بدل الشرط المخفي في تلات موديولات
#
# القاعدة اللي بيطبّقها كل سطح مكتوبة هنا صراحة في ACCESS_POLICY.
# السياسة الحالية بتوصف اللي الكود بيعمله النهاردة بالحرف — بما في ذلك الفروق
# اللي مش مقصودة (منتور شيب مش بيشوف CourseEnrollment، والشات بوت مش بيشوف staff)
# عشان السلوك ميتغيّرش في نفس البارت اللي بيفكّ التكرار. تغيير القاعدة قرار منتج.
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_ACCESS_POLICY = {
    'window_days': COURSE_ACCESS_DAYS,
    'message': ACCESS_DENIED_MESSAGE,
    'features': {
        # core/access.py اليوم: سوبر/ستاف/صاحب كورس/تسجيل/ماركتبليس/مشاهدة
        'performance_analysis': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        'projects': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        'skills_market': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        'workshops': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        # access_control.py اليوم: مفيش staff ومفيش VideoProgress
        'chatbot': [
            'superuser', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment',
        ],
        'competitions': [
            'superuser', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment',
        ],
        # mentorship: same requirements as the other four surfaces. The old
        # profile_enrollment requirement read UserProfile.enrolled_courses,
        # which does not exist, so it locked out every paying student.
        'mentorship': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
    },
}


def get_access_policy():
    """السياسة الفعّالة: الافتراضي + اللي في settings. أي إعداد غلط بيرجع للافتراضي، مش بيمنع."""
    from django.conf import settings

    policy = {
        'window_days': DEFAULT_ACCESS_POLICY['window_days'],
        'message': DEFAULT_ACCESS_POLICY['message'],
        'features': dict(DEFAULT_ACCESS_POLICY['features']),
    }
    configured = getattr(settings, 'ACCESS_POLICY', None)
    if isinstance(configured, dict):
        if configured.get('message'):
            policy['message'] = configured['message']
        policy['window_days'] = configured.get('window_days', policy['window_days'])
        features = configured.get('features')
        if isinstance(features, dict):
            policy['features'].update(features)
    window = policy['window_days']
    # bool هو int في بايثون: True كانت هتبقى نافذة يوم واحد
    if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
        policy['window_days'] = DEFAULT_ACCESS_POLICY['window_days']
    return policy


def access_denied_message():
    """رسالة الرفض من نفس مصدر السياسة."""
    return get_access_policy()['message']


def _cutoff(days):
    return now() - timedelta(days=days)


def _req_superuser(user, days, course=None):
    return bool(getattr(user, 'is_superuser', False))


def _req_staff(user, days, course=None):
    return bool(getattr(user, 'is_staff', False))


def _req_instructor_owner(user, days, course=None):
    return _is_instructor_owner(user)


def _req_recent_course_enrollment(user, days, course=None):
    if CourseEnrollment is None:
        return False
    cutoff = _cutoff(days)
    try:
        return CourseEnrollment.objects.filter(user=user, enrolled_at__gte=cutoff).exists()
    except Exception:
        try:
            return CourseEnrollment.objects.filter(user=user).exists()
        except Exception:
            return False


def _req_recent_marketplace_enrollment(user, days, course=None):
    try:
        from marketplace.models import Enrollment as MarketplaceEnrollment
        return MarketplaceEnrollment.objects.filter(
            student=user, is_active=True, enrolled_at__gte=_cutoff(days),
        ).exists()
    except Exception:
        return False


def _req_recent_video_progress(user, days, course=None):
    """
    ملاحظة مهمة: الفلتر بيقرأ last_watched، والحقل ده مش موجود في VideoProgress،
    فالاستعلام بيرمي FieldError وبيتاكل في except. يعني الشرط ده عمره ما بيدّي وصول
    في الكود الحالي. سايبينه زي ما هو بالحرف لحد ما حد يقرر القاعدة الصح.
    """
    if VideoProgress is None:
        return False
    try:
        return VideoProgress.objects.filter(user=user, last_watched__gte=_cutoff(days)).exists()
    except Exception:
        return False


def _req_profile_enrollment(user, days, course=None):
    """نفس مسار mentorship الحالي: بروفايل الطالب فيه كورسات مسجّلة."""
    try:
        from courses.models import UserProfile
        profile = UserProfile.objects.filter(user=user).first()
        if not profile or not hasattr(profile, 'enrolled_courses'):
            return False
        return profile.enrolled_courses.filter(enrollment__enrolled_at__gte=_cutoff(days)).exists()
    except Exception:
        return False


_REQUIREMENTS = {
    'superuser': _req_superuser,
    'staff': _req_staff,
    'instructor_owner': _req_instructor_owner,
    'recent_course_enrollment': _req_recent_course_enrollment,
    'recent_marketplace_enrollment': _req_recent_marketplace_enrollment,
    'recent_video_progress': _req_recent_video_progress,
    'profile_enrollment': _req_profile_enrollment,
}


def can_access(user, feature, course=None):
    """
    القرار الوحيد: هل المستخدم يقدر يوصل للميزة دي؟
    ميزة مش معروفة = رفض (مش موافقة)، وأي شرط غلط في السياسة بيتجاهل نفسه.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    policy = get_access_policy()
    requirements = policy['features'].get(feature)
    if not requirements:
        # ميزة مش معروفة = رفض، حتى للسوبر يوزر: مفيش سطح يعني مفيش قرار
        return False
    # السوبر يوزر بيعدّي على كل سطح النهاردة، فده جزء من السلوك المحفوظ مش استثناء جديد
    if getattr(user, 'is_superuser', False):
        return True
    days = policy['window_days']
    for name in requirements:
        check = _REQUIREMENTS.get(name)
        if check is not None and check(user, days, course):
            return True
    return False


def _is_instructor_owner(user) -> bool:
    """
    يُرجع True إذا كان المستخدم instructor ويملك كورساً واحداً على الأقل.
    يُمنح وصولاً فورياً دون الحاجة لفحص التاريخ.
    """
    try:
        from courses.models import Course
        if Course.objects.filter(instructor=user.username).exists():
            return True
        if Course.objects.filter(instructor_user=user).exists():
            return True
    except Exception:
        pass
    return False


def has_recent_course_access(user) -> bool:
    """
    يرجع True إذا كان المستخدم لديه كورس صالح خلال آخر 60 يومًا.
    يفحص (بالترتيب):
      1. superuser / staff → True دائماً
      2. Instructor صاحب كورس → True دائماً
      3. CourseEnrollment في آخر 60 يوم
      4. Marketplace Enrollment نشط
      5. VideoProgress في آخر 60 يوم
    """
    if not user or not user.is_authenticated:
        return False

    # ── 1. superuser / staff دائمًا مسموح لهم ──
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True

    # ── 2. Instructor owner — وصول فوري ──
    if _is_instructor_owner(user):
        return True

    cutoff = now() - timedelta(days=COURSE_ACCESS_DAYS)

    # ── 3. فحص CourseEnrollment ──
    if CourseEnrollment is not None:
        try:
            if CourseEnrollment.objects.filter(
                user=user,
                enrolled_at__gte=cutoff,
            ).exists():
                return True
        except Exception:
            try:
                if CourseEnrollment.objects.filter(user=user).exists():
                    return True
            except Exception:
                pass

    # ── 4. فحص Marketplace Enrollment ──
    try:
        from marketplace.models import Enrollment as MarketplaceEnrollment
        if MarketplaceEnrollment.objects.filter(
            student=user,
            is_active=True,
            enrolled_at__gte=cutoff,
        ).exists():
            return True
    except Exception:
        pass

    # ── 5. فحص VideoProgress ──
    if VideoProgress is not None:
        try:
            if VideoProgress.objects.filter(
                user=user,
                last_watched__gte=cutoff,
            ).exists():
                return True
        except Exception:
            pass

    return False


def can_access_performance_analysis(user) -> bool:
    return can_access(user, 'performance_analysis')


def can_access_projects(user) -> bool:
    return can_access(user, 'projects')


def can_access_skills_market(user) -> bool:
    return can_access(user, 'skills_market')


def can_access_workshops(user) -> bool:
    return can_access(user, 'workshops')



# ── E36: فحص إعدادات السياسة وقت الـ deploy ────────────────────────────────
KNOWN_REQUIREMENTS = frozenset(_REQUIREMENTS)


def check_access_policy(app_configs=None, **kwargs):
    """سياسة غلط لازم تفشل الـ deploy بدل ما تقفل الوصول على الكل في صمت."""
    from django.conf import settings
    from django.core.checks import Error, Warning

    problems = []
    configured = getattr(settings, 'ACCESS_POLICY', None)
    if configured is None:
        return problems
    if not isinstance(configured, dict):
        return [Error('ACCESS_POLICY must be a dict.', id='access.E001')]

    window = configured.get('window_days', DEFAULT_ACCESS_POLICY['window_days'])
    if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
        problems.append(Error(
            'ACCESS_POLICY["window_days"] must be a positive int (got %r).' % (window,),
            id='access.E002',
        ))

    features = configured.get('features', {})
    if not isinstance(features, dict):
        problems.append(Error('ACCESS_POLICY["features"] must be a dict.', id='access.E003'))
        return problems
    for name, requirements in features.items():
        if not isinstance(requirements, (list, tuple)):
            problems.append(Error(
                'ACCESS_POLICY feature %r must be a list of requirement names.' % name,
                id='access.E004',
            ))
            continue
        for requirement in requirements:
            if requirement not in KNOWN_REQUIREMENTS:
                problems.append(Error(
                    'ACCESS_POLICY feature %r names an unknown requirement %r.'
                    % (name, requirement),
                    id='access.E005',
                ))
        if not requirements:
            problems.append(Warning(
                'ACCESS_POLICY feature %r has no requirements, so it denies everyone.' % name,
                id='access.W001',
            ))
    return problems
