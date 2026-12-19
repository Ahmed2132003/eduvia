from django.urls import path, re_path
from . import views
from . import views_curriculum
from . import views_offline
from . import views_analytics
from . import views_certificates
from . import views_catalog

app_name = 'courses'

urlpatterns = [
    path('', views_catalog.courses_view, name='courses'),
    path('search/', views_catalog.search_courses, name='search_courses'),
    path('access-denied/', views.access_denied, name='access_denied'),
    path('enroll/<int:course_id>/<path:course_slug>/', views.enroll_course, name='enroll_course'),
    path('details/<int:course_id>/<path:course_slug>/', views.course_details_view, name='course_details'),
    path('details/<int:course_id>/', views.redirect_old_course_url, name='redirect_old_course_url'),
    path('media/lesson/<str:token>/', views.lesson_media, name='lesson_media'),

    # ── E41: explicit offline lessons (text / article only) ──────────────────
    path('offline/', views_offline.offline_library, name='offline_library'),
    path('offline/session/', views_offline.offline_session, name='offline_session'),
    path('offline/lesson/<int:lesson_id>/package/',
         views_offline.offline_package, name='offline_package'),
    path('offline/lesson/<int:lesson_id>/attachment/<int:attachment_id>/',
         views_offline.offline_attachment, name='offline_attachment'),

    # ── Legacy video paths ───────────────────────────────────────────────────
    path('instructor/dashboard/', views.instructor_dashboard, name='instructor_dashboard'),
    path('instructor/analytics/', views_analytics.instructor_analytics, name='instructor_analytics'),
    path('instructor/analytics.csv', views_analytics.instructor_analytics_csv, name='instructor_analytics_csv'),
    path('instructor/add_course/', views.add_course, name='add_course'),
    path('instructor/edit_course/<int:course_id>/<path:course_slug>/', views.edit_course, name='edit_course'),
    path('instructor/delete_course/<int:course_id>/<path:course_slug>/', views.delete_course, name='delete_course'),
    path('instructor/add_video/<int:course_id>/<path:course_slug>/', views.add_video, name='add_video'),
    path('instructor/course_videos/<int:course_id>/<path:course_slug>/add_task/<int:video_id>/<path:video_slug>/', views.add_task, name='add_task'),
    path('instructor/course_videos/<int:course_id>/<path:course_slug>/', views.course_videos, name='course_videos'),
    path('instructor/edit_video/<int:course_id>/<path:course_slug>/<int:video_id>/<path:video_slug>/', views.edit_video, name='edit_video'),
    path('instructor/delete_video/<int:course_id>/<path:course_slug>/<int:video_id>/<path:video_slug>/', views.delete_video, name='delete_video'),
    path('check_enrollment/<int:course_id>/<path:course_slug>/', views.check_enrollment, name='check_enrollment'),
    path('watch/<int:course_id>/<path:course_slug>/<int:video_id>/<path:video_slug>/', views.watch_video, name='watch_video'),
    path('watch/<int:course_id>/<int:video_id>/', views.redirect_old_video_url, name='redirect_old_video_url'),
    path('rate_video/<int:video_id>/<path:video_slug>/', views.rate_video, name='rate_video'),
    path('add_comment/<int:video_id>/<path:video_slug>/', views.add_comment, name='add_comment'),
    path('update_progress/<int:video_id>/<path:video_slug>/', views.update_progress, name='update_progress'),
    path('certificate/<int:course_id>/<path:course_slug>/', views.download_certificate, name='download_certificate'),
    path('certificates/<uuid:certificate_number>/', views_certificates.verify_certificate, name='verify_certificate'),
    path('certificates/<uuid:certificate_number>/json/', views_certificates.verify_certificate_json, name='verify_certificate_json'),
    path('get_rating/<int:video_id>/<path:video_slug>/', views.get_rating, name='get_rating'),
    path('instructor/add_alternative_quiz/<int:course_id>/<path:course_slug>/<int:video_id>/<path:video_slug>/', views.add_alternative_quiz, name='add_alternative_quiz'),

    # ════════════════════════════════════════════════════════════════════════
    # NEW CURRICULUM SYSTEM
    # NOTE: All fixed-segment AJAX URLs MUST come BEFORE greedy <path:course_slug>
    # ════════════════════════════════════════════════════════════════════════

    # ── Videos JSON (AJAX) ──────────────────────────────────────────────────
    path('instructor/curriculum/<int:course_id>/videos/json/',
         views.videos_json, name='videos_json'),

    # ── R22: إعادة محاولة معالجة فيديو فاشل ─────────────────────────────────
    path('instructor/video/<int:course_id>/<int:video_id>/retry/',
         views.video_retry, name='video_retry'),

    # ── Section AJAX ────────────────────────────────────────────────────────
    path('instructor/curriculum/<int:course_id>/section/create/',
         views_curriculum.section_create, name='section_create'),
    path('instructor/curriculum/<int:course_id>/section/reorder/',
         views_curriculum.section_reorder, name='section_reorder'),
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/update/',
         views_curriculum.section_update, name='section_update'),
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/delete/',
         views_curriculum.section_delete, name='section_delete'),

    # ── Lesson AJAX ─────────────────────────────────────────────────────────
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/create/',
         views_curriculum.lesson_create, name='lesson_create'),
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/reorder/',
         views_curriculum.lesson_reorder, name='lesson_reorder'),
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/<int:lesson_id>/update/',
         views_curriculum.lesson_update, name='lesson_update'),

    # ── R23: رابط تسجيل الدرس اللايف ────────────────────────────────────────
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/<int:lesson_id>/recording/',
         views_curriculum.lesson_live_recording, name='lesson_live_recording'),
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/<int:lesson_id>/delete/',
         views_curriculum.lesson_delete, name='lesson_delete'),

    # ── Lesson Task AJAX (Instructor) ────────────────────────────────────────
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/<int:lesson_id>/task/create/',
         views_curriculum.lesson_task_create, name='lesson_task_create'),
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/<int:lesson_id>/task/update/',
         views_curriculum.lesson_task_update, name='lesson_task_update'),
    path('instructor/curriculum/<int:course_id>/section/<int:section_id>/lesson/<int:lesson_id>/task/delete/',
         views_curriculum.lesson_task_delete, name='lesson_task_delete'),

    # ── Curriculum builder page (MUST be last among /curriculum/ URLs) ───────
    path('instructor/curriculum/<int:course_id>/<path:course_slug>/',
         views_curriculum.curriculum_builder, name='curriculum_builder'),

    # ── Student — Curriculum overview ────────────────────────────────────────
    path('curriculum/<int:course_id>/<path:course_slug>/',
         views_curriculum.course_curriculum_view, name='course_curriculum'),

    # ── Student — Lesson view ────────────────────────────────────────────────
    path('lesson/<int:course_id>/<path:course_slug>/<int:lesson_id>/',
         views_curriculum.lesson_view, name='lesson_view'),

    # ── Student — Lesson progress AJAX ───────────────────────────────────────
    path('lesson/progress/<int:lesson_id>/',
         views_curriculum.lesson_progress_update, name='lesson_progress_update'),

    # ── Student — Task Submit ────────────────────────────────────────────────
    path('lesson/<int:lesson_id>/task/submit/',
         views_curriculum.lesson_task_submit, name='lesson_task_submit'),

    # ── Comments ─────────────────────────────────────────────────────────────
    path('lesson/<int:lesson_id>/comment/',
         views_curriculum.lesson_comment_add, name='lesson_comment_add'),
    path('lesson/<int:lesson_id>/comment/<int:comment_id>/delete/',
         views_curriculum.lesson_comment_delete, name='lesson_comment_delete'),

    # ── Ratings ──────────────────────────────────────────────────────────────
    path('lesson/<int:lesson_id>/rate/',
         views_curriculum.lesson_rate, name='lesson_rate'),
    path('lesson/<int:lesson_id>/rating-status/',
         views_curriculum.lesson_rating_status, name='lesson_rating_status'),

    # ── Attachments ──────────────────────────────────────────────────────────
    path('lesson/<int:lesson_id>/attachment/upload/',
         views_curriculum.lesson_attachment_upload, name='lesson_attachment_upload'),
    path('lesson/<int:lesson_id>/attachment/<int:attachment_id>/delete/',
         views_curriculum.lesson_attachment_delete, name='lesson_attachment_delete'),
]