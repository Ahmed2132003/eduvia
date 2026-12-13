from django.urls import path

from . import views

app_name = 'assistant'

urlpatterns = [
    path('lesson/<int:lesson_id>/summary/', views.generate,
         {'kind': 'summary'}, name='lesson_summary'),
    path('lesson/<int:lesson_id>/questions/', views.generate,
         {'kind': 'questions'}, name='lesson_questions'),
]
