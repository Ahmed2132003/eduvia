from celery import shared_task
from decouple import config
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from .models import Notification, NotificationPreference

EMAIL_PREFERENCE_FIELDS = {
    Notification.Kind.LIVE: 'email_live',
    Notification.Kind.ASSIGNMENT: 'email_assignment',
    Notification.Kind.PAYMENT: 'email_payment',
    Notification.Kind.SUBSCRIPTION: 'email_subscription',
}


@shared_task
def send_notification_email(notification_id):
    notification = (
        Notification.objects.select_related('user')
        .filter(pk=notification_id)
        .first()
    )
    if notification is None:
        return False

    field = EMAIL_PREFERENCE_FIELDS.get(notification.kind)
    user = notification.user
    if not field or not user.email:
        return False

    # عدم وجود سجل تفضيلات معناه إن كل الإيميلات متفعلة
    preference = NotificationPreference.objects.filter(user=user).first()

    if preference and not getattr(preference, field):
        return False

    link = notification.url
    if link.startswith('/'):
        site_url = config('SITE_URL', default='https://eduvia-learn.online')
        link = site_url.rstrip('/') + link

    text = '\n\n'.join(part for part in (notification.title, notification.body, link) if part)
    html = render_to_string(
        'notifications/emails/notification.html',
        {'notification': notification, 'link': link},
    )

    message = EmailMultiAlternatives(
        subject=' '.join(notification.title.split()),
        body=text,
        to=[user.email],
    )
    message.attach_alternative(html, 'text/html')
    message.send()
    return True
