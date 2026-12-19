from django.urls import path

from . import views

app_name = 'payments'

urlpatterns = [
    path('xpay/webhook/', views.xpay_webhook, name='xpay_webhook'),
    path('course/<int:course_id>/start/', views.start_course_payment, name='start_course_payment'),
    path('group/<int:subscription_id>/start/', views.start_group_payment, name='start_group_payment'),
    path('course/callback/', views.course_payment_callback, name='course_payment_callback'),
    path('webhook/paymob/', views.paymob_webhook, name='paymob_webhook'),
    path('mine/', views.my_payments, name='my_payments'),
    path('invoice/<uuid:payment_id>/', views.invoice_download, name='invoice_download'),
]
