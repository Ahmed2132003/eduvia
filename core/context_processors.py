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


def site_url(request):
    """Public origin, so templates never hardcode the host."""
    from django.conf import settings
    return {'SITE_URL': settings.SITE_URL}


def pwa_enabled(request):
    """E40: الـ service worker بيتسجل في الإنتاج بس.

    في التطوير بيعلق نسخة قديمة في المتصفح وبتلخبط كل تعديل بعده.
    """
    from django.conf import settings
    return {'PWA_ENABLED': not settings.DEBUG}
