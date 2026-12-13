from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse


class TwoFactorMiddleware:
    """An authenticated user with 2FA enabled must have passed the code step in
    this session (session['totp_ok']). Anything else, including the admin's own
    login that calls login() directly, is logged out and sent to the login page."""

    def __init__(self, get_response):
        self.get_response = get_response

    def _exempt(self, path):
        static = getattr(settings, 'STATIC_URL', None) or '/static/'
        return path.startswith(static) or path in {
            reverse('accounts:login'),
            reverse('accounts:2fa_code'),
            reverse('accounts:logout'),
        }

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (user is not None and user.is_authenticated
                and getattr(user, 'totp_enabled', False)
                and not request.session.get('totp_ok')
                and not self._exempt(request.path)):
            logout(request)
            messages.info(request, 'سجّل الدخول من جديد لإكمال التحقق بخطوتين.')
            return redirect('accounts:login')

        return self.get_response(request)
