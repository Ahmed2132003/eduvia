from django.contrib import admin

from .models import Badge, Streak, UserBadge, XPEvent


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(XPEvent)
class XPEventAdmin(ReadOnlyAdmin):
    list_display = ('user', 'amount', 'reason', 'created_at')
    list_filter = ('reason',)
    raw_id_fields = ('user',)


@admin.register(UserBadge)
class UserBadgeAdmin(ReadOnlyAdmin):
    list_display = ('user', 'badge', 'awarded_at')
    raw_id_fields = ('user',)


@admin.register(Badge)
class BadgeAdmin(admin.ModelAdmin):
    list_display = ('code', 'name_ar', 'icon', 'sort_order')
    list_editable = ('sort_order',)


@admin.register(Streak)
class StreakAdmin(admin.ModelAdmin):
    list_display = ('user', 'current', 'longest', 'last_activity_date')
    raw_id_fields = ('user',)
