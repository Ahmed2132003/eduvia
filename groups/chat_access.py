"""E38 — قاعدة واحدة لصلاحية شات الجروب، يستخدمها الـ view والـ consumer.

الـ view بيتكلم sync والـ consumer async، فالقاعدة هنا دالة sync واحدة،
والـ consumer بيناديها عبر database_sync_to_async. كده مستحيل يختلفوا.
"""
from dataclasses import dataclass

from groups.access import is_group_content_accessible


@dataclass(frozen=True)
class ChatAccess:
    allowed: bool
    can_post: bool
    reason: str = ''


def can_use_group_chat(user, group) -> ChatAccess:
    """نفس شرط group_detail بالحرف.

    - مش مسجل دخول => رفض
    - صاحب الجروب => دخول وإرسال دايمًا
    - عضو + الجروب نشط => دخول، والإرسال حسب chat_mode
    - عضو + الجروب متجمد => رفض
    - غير كده => رفض
    """
    from groups.models import GroupMembership

    if user is None or not getattr(user, 'is_authenticated', False):
        return ChatAccess(False, False, 'authentication_required')

    is_owner = getattr(group, 'teacher_id', None) == getattr(user, 'pk', None)
    if is_owner:
        return ChatAccess(True, True)

    is_member = GroupMembership.objects.filter(student=user, group=group).exists()
    if not is_member:
        return ChatAccess(False, False, 'not_a_member')

    if not is_group_content_accessible(group):
        return ChatAccess(False, False, 'group_frozen')

    if getattr(group, 'chat_mode', '') == 'broadcast_only':
        return ChatAccess(True, False, 'broadcast_only')
    return ChatAccess(True, True)
