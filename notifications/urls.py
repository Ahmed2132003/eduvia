from django.urls import path

from . import views

app_name = 'notifications'

urlpatterns = [
    path('', views.inbox, name='inbox'),
    path('count/', views.unread_count, name='unread_count'),
    path('read-all/', views.mark_all_read, name='mark_all_read'),
    path('<int:pk>/open/', views.open_notification, name='open'),
    path('<int:pk>/read/', views.mark_read, name='mark_read'),
]


from django.urls import path

from . import views

urlpatterns += [
    path('preferences/', views.notification_preferences, name='notification_preferences'),
]
