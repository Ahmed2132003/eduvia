from django.contrib import admin

from .models import LessonAIContent


@admin.register(LessonAIContent)
class LessonAIContentAdmin(admin.ModelAdmin):
    list_display = ('lesson_id', 'kind', 'model_name', 'generated_at')
    list_filter = ('kind', 'model_name')
    fields = ('lesson', 'kind', 'payload', 'model_name', 'created_at', 'generated_at')
    readonly_fields = fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
