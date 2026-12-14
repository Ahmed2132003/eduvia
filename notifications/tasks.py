from celery import shared_task
from decouple import config
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from django.conf import settings

from . import whatsapp
from .models import Notification, NotificationDelivery, NotificationPreference

EMAIL_PREFERENCE_FIELDS = {
    Notification.Kind.LIVE: 'email_live',
    Notification.Kind.ASSIGNMENT: 'email_assignment',
    Notification.Kind.PAYMENT: 'email_payment',
    Notification.Kind.SUBSCRIPTION: 'email_subscription',
}
WHATSAPP_PREFERENCE_FIELDS = {
    Notification.Kind.LIVE: 'whatsapp_live',
    Notification.Kind.ASSIGNMENT: 'whatsapp_assignment',
    Notification.Kind.SUBSCRIPTION: 'whatsapp_subscription',
}
WHATSAPP_TEMPLATES = {
    Notification.Kind.LIVE: 'eduvia_live_reminder',
    Notification.Kind.ASSIGNMENT: 'eduvia_assignment_reminder',
    Notification.Kind.SUBSCRIPTION: 'eduvia_subscription_reminder',
}
def _get_phone(user):
    """The number on the profile. accounts.User has no phone field."""
    from accounts.models import Profile
    return Profile.objects.filter(user=user).values_list('phone_number', flat=True).first() or ''

def _send_whatsapp(notification):
    if not getattr(settings, 'WHATSAPP_ENABLED', False):
        return False
    field = WHATSAPP_PREFERENCE_FIELDS.get(notification.kind)
    user = notification.user
    phone = _get_phone(user)
    if not field or not phone:
        return False
    # واتساب افتراضيًا مقفول: عدم وجود سجل تفضيلات معناه إن القناة مقفولة
    preference = NotificationPreference.objects.filter(user=user).first()
    if not preference or not getattr(preference, field):
        return False
    link = notification.url
    site_url = config('SITE_URL', default='https://eduvia-learn.online')
    if link.startswith('/'):
        link = site_url.rstrip('/') + link

    if not link:
        link = site_url
    ok, error = whatsapp.send_template(
        phone,
        WHATSAPP_TEMPLATES[notification.kind],
        [' '.join(notification.title.split()), link],
    )
    NotificationDelivery.objects.create(
        notification=notification,
        channel=NotificationDelivery.Channel.WHATSAPP,
        ok=ok,
        error=error or '',
    )
    return ok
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
    if _send_whatsapp(notification):
        return True
    if not field or not user.email:
        return False
    # عدم وجود سجل تفضيلات معناه إن كل الإيميلات متفعلة
    preference = NotificationPreference.objects.filter(user=user).first()

    if preference and not getattr(preference, field):
        return False

    link = notification.url
    if link.startswith('/'):
        from django.conf import settings as django_settings
        link = django_settings.SITE_URL.rstrip('/') + link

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
    NotificationDelivery.objects.create(
        notification=notification,
        channel=NotificationDelivery.Channel.EMAIL,
        ok=True,
    )
    return True
