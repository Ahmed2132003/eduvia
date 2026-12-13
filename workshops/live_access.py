"""E38B — قاعدة واحدة لصلاحية جلسة اللايف، للـ view وللـ consumer.

قبل كده ws/live/<id>/ كان بيقبل أي حد (حتى من غير تسجيل دخول) وبيبث أي JSON
بيوصل له لكل المشاهدين. الدالة دي بتنسخ شرط watch_live بالحرف.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class LiveAccess:
    allowed: bool
    is_host: bool
    reason: str = ''


def can_join_live_session(user, session) -> LiveAccess:
    """نفس شروط watch_live:

    - مش مسجل دخول => رفض
    - الجلسة تابعة لجروب: صاحب الجروب أو عضو فيه (والجروب لازم يكون نشط،
      إلا لصاحب الجروب)
    - جلسة عادية: نفس شرط can_access_workshops
    - غير كده => رفض
    """
    if user is None or not getattr(user, 'is_authenticated', False):
        return LiveAccess(False, False, 'authentication_required')

    is_host = getattr(session, 'instructor_id', None) == getattr(user, 'pk', None)

    if session.group_id:
        from groups.access import is_group_content_accessible
        from groups.models import GroupMembership

        group = session.group
        is_owner = group.teacher_id == getattr(user, 'pk', None)
        is_member = GroupMembership.objects.filter(student=user, group=group).exists()
        if not (is_owner or is_member):
            return LiveAccess(False, False, 'not_a_member')
        if not is_owner and not is_group_content_accessible(group):
            return LiveAccess(False, is_host, 'group_frozen')
        return LiveAccess(True, is_host or is_owner)

    from core.access import can_access
    if not can_access(user, 'workshops'):
        return LiveAccess(False, is_host, 'workshops_access_required')
    return LiveAccess(True, is_host)
