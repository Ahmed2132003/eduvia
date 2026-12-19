# accounts/urls.py
from django.urls import path, reverse_lazy
from django.contrib.auth import views as auth_views
from . import views
from django.conf import settings
from django.conf.urls.static import static

app_name = 'accounts'

urlpatterns = [
    path('payouts/', views.instructor_payouts, name='instructor_payouts'),
    path('payouts/request/', views.request_payout, name='request_payout'),
    path('payouts/requests/', views.staff_payout_requests, name='staff_payout_requests'),
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('login/code/', views.two_factor_code_view, name='2fa_code'),
    path('become-instructor/', views.instructor_apply_view, name='instructor_apply'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/', views.profile_view, name='profile'),
    path('profile/edit/', views.edit_profile_view, name='edit_profile'),
    path('profile/2fa/', views.two_factor_setup_view, name='2fa_setup'),
    path('profile/2fa/recovery-codes/', views.two_factor_recovery_codes_view, name='2fa_recovery_codes'),
    path('profile/<str:username>/', views.profile_view, name='profile_view'),
    path('chat/start/<int:user_id>/', views.start_chat, name='start_chat'),
    path('chat/<int:chat_id>/', views.user_chat, name='user_chat'),
    path('messages/', views.user_messages, name='user_messages'),
    path('verify/', views.verify_code_view, name='verify_code'),
    path('verify-form/', views.verify_code_form_view, name='verify_code_form'),
    path('resend-code/', views.resend_code, name='resend_code'),
    path(
        'password-reset/',
        auth_views.PasswordResetView.as_view(
            template_name='accounts/password_reset_form.html',
            email_template_name='accounts/password_reset_email.html',
            success_url=reverse_lazy('accounts:password_reset_done'),
        ),
        name='password_reset',
    ),
    path(
        'password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='accounts/password_reset_done.html',
        ),
        name='password_reset_done',
    ),
    path(
        'reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='accounts/password_reset_confirm.html',
            success_url=reverse_lazy('accounts:password_reset_complete'),
        ),
        name='password_reset_confirm',
    ),
    path(
        'password-reset/complete/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='accounts/password_reset_complete.html',
        ),

        name='password_reset_complete',
    ),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
