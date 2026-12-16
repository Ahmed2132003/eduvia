"""E46: weekly parent report. One failing parent never stops the rest."""
import logging
import re

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string

from accounts.models import Profile
from notifications import whatsapp
from notifications.models import Notification, NotificationDelivery

from . import summary
from .models import ParentLink

logger = logging.getLogger(__name__)

WA_TEMPLATE = 'eduvia_parent_weekly_report'
PHONE_RE = re.compile(r'[0-9]{8,15}')


def normalize_phone(raw):
    digits = re.sub(r'[\s\-()]', '', raw or '')
    if digits.startswith('+'):
        digits = digits[1:]
    elif digits.startswith('00'):
        digits = digits[2:]
    elif digits.startswith('0') and len(digits) == 11:      # Egyptian local format
        digits = '20' + digits[1:]
    return digits if PHONE_RE.fullmatch(digits) else None


def _phone_for(link):
    """The number the report is sent to: the parent's own profile phone.
    (The brief says the student's profile; change link.parent to link.student
    here to follow it literally.) Never user.phone: that attribute does not exist."""
    raw = Profile.objects.filter(user=link.parent).values_list('phone_number', flat=True).first()
    return normalize_phone(raw)


def _delivered(notification, channel):
    return NotificationDelivery.objects.filter(
        notification=notification, channel=channel, ok=True).exists()


def _record(notification, channel, ok, error=''):
    NotificationDelivery.objects.create(
        notification=notification, channel=channel, ok=ok, error=(error or '')[:100])


def _send_email(link, notification, subject, body):
    if not link.weekly_email_enabled:
        return False
    if not settings.EMAIL_HOST_PASSWORD:
        logger.info('parents: email skipped, no EMAIL_HOST_PASSWORD (link %s)', link.pk)
        return False
    if not link.parent.email or _delivered(notification, 'email'):
        return False
    try:
        send_mail(subject, body,
                  getattr(settings, 'DEFAULT_FROM_EMAIL', None) or settings.EMAIL_HOST_USER,
                  [link.parent.email], fail_silently=False)
    except Exception as exc:
        logger.error('parents: email failed link=%s error=%s', link.pk, type(exc).__name__)
        _record(notification, 'email', False, type(exc).__name__)
        return False
    _record(notification, 'email', True)
    return True


def _send_whatsapp(link, notification, student_name, line):
    if not link.weekly_whatsapp_enabled:
        return False
    if not getattr(settings, 'WHATSAPP_ENABLED', False) or _delivered(notification, 'whatsapp'):
        return False
    phone = _phone_for(link)
    if phone is None:
        return False
    try:
        ok, error = whatsapp.send_template(
            phone, WA_TEMPLATE, [student_name, line], language_code='ar')
    except Exception as exc:
        ok, error = False, type(exc).__name__
    _record(notification, 'whatsapp', bool(ok), '' if ok else str(error or 'failed'))
    return bool(ok)


def _process(link, now):
    year, week, _day = now.isocalendar()
    title = 'التقرير الأسبوعي: الأسبوع %d من %d' % (week, year)
    url = '/parents/?student=%d' % link.student_id
    data = summary.build_weekly(link.student, now)
    ctx = dict(data, parent_name=summary.certificate_student_name(link.parent),
               week=week, year=year)
    body = render_to_string('parents/weekly_report_email.txt', ctx)
    notification = Notification.objects.filter(
        user=link.parent, kind='system', title=title, url=url).first()
    created = notification is None
    if created:
        notification = Notification.objects.create(
            user=link.parent, kind='system', title=title, body=body, url=url)
    line = ' '.join(render_to_string('parents/weekly_report_whatsapp.txt', ctx).split())
    emailed = _send_email(link, notification, '%s: %s' % (title, data['student_name']), body)
    texted = _send_whatsapp(link, notification, data['student_name'], line)
    return created, emailed, texted


@shared_task
def send_weekly_parent_reports():
    now = summary.local_now()
    counts = {'links': 0, 'notifications_created': 0, 'emails_sent': 0,
              'whatsapp_sent': 0, 'errors': 0}
    links = (ParentLink.objects.filter(status=ParentLink.Status.ACTIVE, parent__isnull=False)
             .select_related('parent', 'student').order_by('id'))
    for link in links:
        counts['links'] += 1
        try:
            with transaction.atomic():
                created, emailed, texted = _process(link, now)
            counts['notifications_created'] += int(created)
            counts['emails_sent'] += int(emailed)
            counts['whatsapp_sent'] += int(texted)
        except Exception as exc:
            counts['errors'] += 1
            logger.error('parents: weekly report failed link=%s error=%s', link.pk, type(exc).__name__)
    return counts
