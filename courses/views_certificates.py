"""E45: public certificate verification (page + JSON-LD).

No login. Shows only facts that exist on Certificate/Course: the student name
(same source as the PDF), the course title, the issue date and the number.
The model has no revocation or expiry field, and the page says so.
"""
import json

from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_safe

from .models import Certificate
from .utils import clean_text

ARABIC_MONTHS = (
    'يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو',
    'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر',
)


def certificate_verify_url(request, certificate):
    """Absolute URL of the public verification page for this certificate."""
    return request.build_absolute_uri(
        reverse('courses:verify_certificate', args=[certificate.certificate_number]))


def certificate_student_name(user):
    """The name printed on the certificate: accounts.Profile full name, else the username.

    courses.UserProfile has no full_name field, so the old PDF lookup through
    courses_profile always fell back to the username. Both the page and the PDF
    now read the same field.
    """
    try:
        profile = user.profile
    except ObjectDoesNotExist:
        profile = None
    full_name = (getattr(profile, 'full_name', '') or '').strip() if profile is not None else ''
    if not full_name:
        full_name = '%s %s' % (user.first_name, user.last_name)
    return clean_text(full_name.strip() or user.username)


def arabic_date(moment):
    local = timezone.localtime(moment)          # Africa/Cairo, as the site's TIME_ZONE
    return '%d %s %d' % (local.day, ARABIC_MONTHS[local.month - 1], local.year)


def _lookup(certificate_number):
    return get_object_or_404(
        Certificate.objects.select_related('user', 'course'),
        certificate_number=str(certificate_number))


@require_safe
def verify_certificate(request, certificate_number):
    certificate = _lookup(certificate_number)
    response = render(request, 'courses/verify_certificate.html', {
        'student_name': certificate_student_name(certificate.user),
        'course_title': certificate.course.title,
        'issued_date': arabic_date(certificate.issued_at),
        'number': certificate.certificate_number,
        'finished': bool(certificate.course.is_finished),
        'json_url': request.build_absolute_uri(
            reverse('courses:verify_certificate_json', args=[certificate.certificate_number])),
    })
    response['X-Robots-Tag'] = 'noindex'      # a public, shareable link, not a search listing
    return response


@require_safe
def verify_certificate_json(request, certificate_number):
    certificate = _lookup(certificate_number)
    document = {
        '@context': 'https://schema.org',
        '@type': 'EducationalOccupationalCredential',
        'name': 'شهادة إتمام كورس: %s' % certificate.course.title,
        'identifier': certificate.certificate_number,
        'dateCreated': timezone.localtime(certificate.issued_at).isoformat(),
        'url': certificate_verify_url(request, certificate),
        'credentialSubject': {
            '@type': 'Person',
            'name': certificate_student_name(certificate.user),
        },
        'about': {'@type': 'Course', 'name': certificate.course.title},
        'recognizedBy': {'@type': 'Organization', 'name': 'Eduvia'},
    }
    response = HttpResponse(
        json.dumps(document, ensure_ascii=False),
        content_type='application/ld+json; charset=utf-8')
    response['X-Robots-Tag'] = 'noindex'
    return response
