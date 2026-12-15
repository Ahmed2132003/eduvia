import logging

from django.db import transaction
from .models import Notification, NotificationPreference
from .tasks import EMAIL_PREFERENCE_FIELDS, send_notification_email

logger = logging.getLogger(__name__)


def _queue_email(notification):
    if notification.kind not in EMAIL_PREFERENCE_FIELDS:
        return
    notification_id = notification.pk

    def enqueue():
        send_notification_email.delay(notification_id)

    # robust: عطل الإيميل أو الـ broker ما يوقعش الطلب الأصلي
    transaction.on_commit(enqueue, robust=True)


def update_preferences(user, data):
    values = {field: field in data for field in EMAIL_PREFERENCE_FIELDS.values()}
    preference, _ = NotificationPreference.objects.update_or_create(user=user, defaults=values)
    return preference


def _build(user, kind, title, body, url):
    return Notification(
        user=user,
        kind=kind,
        title=str(title)[:200],
        body=body,
        url=url,
    )


def notify(user, kind, title, body='', url=''):
    """إشعار لمستخدم واحد."""
    notification = _build(user, kind, title, body, url)
    notification.save()
    _queue_email(notification)
    return notification
def notify_many(users, kind, title, body='', url=''):
    """نفس الإشعار لمجموعة مستخدمين (بدون تكرار)."""
    unique_users = {user.pk: user for user in users}
    notifications = Notification.objects.bulk_create(
        [_build(user, kind, title, body, url) for user in unique_users.values()],
        batch_size=500,
    )
    for notification in notifications:
        _queue_email(notification)
    return notifications


# ---------------------------------------------------------------------------
# E16B: wrappers آمنة. فشل الإشعار ما يوقّعش العملية الأصلية.
# الـ savepoint (transaction.atomic) ضروري: لو الـ INSERT فشل جوه transaction
# خارجي (زي fulfill_payment) من غيره الـ transaction كله بيتعلّم broken.
# الإيميل بيتشحن من notify/notify_many نفسها، فمفيش send_mail هنا.
# ---------------------------------------------------------------------------
_GROUP_INSTRUCTOR_ATTRS = ('instructor', 'owner', 'teacher', 'host', 'created_by')


def safe_notify(user, kind, title, body='', url=''):
    try:
        with transaction.atomic():
            return notify(user, kind, title, body, url)
    except Exception:
        logger.exception('safe_notify failed (kind=%s, user=%s)', kind, getattr(user, 'pk', None))
        return None


def safe_notify_group(group, kind, title, body='', url=''):
    """إشعار لكل الأعضاء النشطين في الجروب."""
    try:
        from groups.models import GroupMembership

        with transaction.atomic():
            students = [
                membership.student
                for membership in GroupMembership.objects.filter(
                    group=group
                ).select_related('student')
            ]
            if not students:
                return []
            return notify_many(students, kind, title, body, url)
    except Exception:
        logger.exception(
            'safe_notify_group failed (kind=%s, group=%s)', kind, getattr(group, 'pk', None)
        )
        return []


def notify_subscription_expiry(subscription, urgent=False):
    """تذكير انتهاء الاشتراك للمدرس بنوع SUBSCRIPTION."""
    try:
        group = getattr(subscription, 'group', None)
        instructor = None
        if group is not None:
            for attr in _GROUP_INSTRUCTOR_ATTRS:
                instructor = getattr(group, attr, None)
                if instructor is not None:
                    break
        if instructor is None:
            return None
        student = getattr(subscription, 'student', None)
        student_label = str(student) if student is not None else 'أحد الطلاب'
        if urgent:
            title = 'اشتراك بينتهي النهارده'
            body = f'اشتراك {student_label} في الجروب {group} بينتهي النهارده.'
        else:
            title = 'اشتراك قرب ينتهي'

            body = f'اشتراك {student_label} في الجروب {group} هينتهي خلال 3 أيام.'
        return safe_notify(instructor, Notification.Kind.SUBSCRIPTION, title, body, '')
    except Exception:
        logger.exception(
            'notify_subscription_expiry failed (subscription=%s)', getattr(subscription, 'pk', None)
        )
        return None
