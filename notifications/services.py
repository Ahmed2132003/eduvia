from .models import Notification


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
    return notification


def notify_many(users, kind, title, body='', url=''):
    """نفس الإشعار لمجموعة مستخدمين (بدون تكرار)."""
    unique_users = {user.pk: user for user in users}
    return Notification.objects.bulk_create(
        [_build(user, kind, title, body, url) for user in unique_users.values()],
        batch_size=500,
    )
