from django import template

from parents.models import ParentLink, invite_cutoff

register = template.Library()


@register.simple_tag
def parent_invite_info(user):
    """Only ever the requesting user's own links and invite."""
    if not getattr(user, 'is_authenticated', False):
        return {'parents': [], 'code': None}
    parents = list(
        ParentLink.objects.filter(student=user, status='active')
        .order_by('linked_at', 'id').values_list('parent__username', flat=True)[:20])
    invite = (ParentLink.objects
              .filter(student=user, status='pending', parent__isnull=True,
                      created_at__gte=invite_cutoff())
              .order_by('-created_at', '-id').first())
    return {'parents': parents, 'code': invite.code if invite else None}
