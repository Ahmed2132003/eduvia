from django.apps import AppConfig

class CoursesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'courses'

    def ready(self):
        import courses.signals  # استيراد الـ signals
        # E36: سياسة وصول غلط تفشل الـ deploy بدل ما تقفل الوصول في صمت
        from django.core.checks import register
        from core.access import check_access_policy
        register(check_access_policy)
        
        