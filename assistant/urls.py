from django.urls import path

from . import views, views_extra

app_name = 'assistant'

urlpatterns = [
    path('lesson/<int:lesson_id>/summary/', views.generate,
         {'kind': 'summary'}, name='lesson_summary'),
    path('lesson/<int:lesson_id>/questions/', views.generate,
         {'kind': 'questions'}, name='lesson_questions'),

    # E43
    path('study-plan/', views_extra.study_plan, name='study_plan'),
    path('groups/assignment/<int:assignment_id>/submission/<int:submission_id>/essay-draft/',
         views_extra.essay_draft, name='essay_draft'),
]
