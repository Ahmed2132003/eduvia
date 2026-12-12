from django.db import transaction

from .models import Notification, NotificationPreference
from .tasks import EMAIL_PREFERENCE_FIELDS, send_notification_email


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
