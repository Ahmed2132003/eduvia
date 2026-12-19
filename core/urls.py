# core/urls.py
from django.urls import path

from . import views_admin

app_name = 'admin_panel'

urlpatterns = [
    path('groups/', views_admin.admin_group_list, name='group_list'),
    path('groups/<int:group_id>/edit/', views_admin.admin_group_edit, name='group_edit'),
    path('subscriptions/', views_admin.admin_subscription_list, name='subscription_list'),
]
