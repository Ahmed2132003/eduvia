from django.urls import path

from . import views

app_name = 'parents'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('link/', views.link, name='link'),
    path('invite/', views.invite, name='invite'),
    path('preferences/<int:student_id>/', views.preferences, name='preferences'),
    path('revoke/<int:link_id>/', views.revoke, name='revoke'),
]
