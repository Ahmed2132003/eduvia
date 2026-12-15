from django.utils.functional import SimpleLazyObject


def unread_notifications(request):
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {'unread_notifications_count': 0}
    # Lazy: الـ query بتتنفذ بس لو التمبلت استخدم العدّاد
    return {
        'unread_notifications_count': SimpleLazyObject(
            lambda: user.notifications.filter(is_read=False).count()
        )
    }


from django.utils.translation import get_language

RTL_LANGUAGES = {'ar', 'he', 'fa', 'ur'}


def language_context(request):
    # اللغة الحالية (كود من حرفين) ومعرفة لو الاتجاه RTL
    code = (get_language() or 'ar').split('-')[0]
    return {
        'current_language': code,
        'is_rtl': code in RTL_LANGUAGES,
    }
