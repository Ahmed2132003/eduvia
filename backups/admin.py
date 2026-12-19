from django.contrib import admin

from backups.models import BackupRun


@admin.register(BackupRun)
class BackupRunAdmin(admin.ModelAdmin):
    list_display = ('started_at', 'finished_at', 'status', 'database_bytes', 'media_bytes')
    list_filter = ('status',)
    readonly_fields = (
        'started_at', 'finished_at', 'status', 'database_path', 'media_path',
        'database_bytes', 'media_bytes', 'error',
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
