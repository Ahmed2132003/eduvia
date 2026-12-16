from django import template

from courses.views_certificates import certificate_student_name
from parents.models import ParentLink, invite_cutoff

register = template.Library()


@register.simple_tag
def parent_invite_info(user):
    """Only ever the requesting user's own links and invite."""
    if not getattr(user, 'is_authenticated', False):
        return {'parents': [], 'code': None}
    links = list(
        ParentLink.objects.filter(student=user, status='active')
        .select_related('parent').order_by('linked_at', 'id')[:20])
    # the same name chain the certificate and the reports use, never the login
    parents = [{'id': link.pk, 'name': certificate_student_name(link.parent)} for link in links]
    invite = (ParentLink.objects
              .filter(student=user, status='pending', parent__isnull=True,
                      created_at__gte=invite_cutoff())
              .order_by('-created_at', '-id').first())
    return {'parents': parents, 'code': invite.code if invite else None}
