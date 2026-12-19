# accounts/admin.py
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import PermissionDenied
from .models import User, Profile, UserChat, UserMessage, InstructorPayout
import logging

logger = logging.getLogger(__name__)


class BaseModelAdmin(admin.ModelAdmin):
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.is_superuser:
            return qs
        try:
            if request.user.role == 'instructor':
                raise PermissionDenied("Instructors are not allowed to access this model.")
            raise PermissionDenied("Only superusers can access this model.")
        except AttributeError:
            return qs.none()

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_module_permission(self, request):
        return self.has_view_permission(request)


@admin.register(User)
class UserAdmin(BaseUserAdmin, BaseModelAdmin):
    list_display = ('username', 'email', 'role', 'is_staff', 'is_superuser')
    list_filter = ('role', 'is_staff', 'is_superuser')
    search_fields = ('username', 'email')
    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        ('Personal info', {'fields': ('first_name', 'last_name', 'email', 'role')}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Important dates', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'email', 'password1', 'password2', 'role', 'is_staff', 'is_active'),
        }),
    )


@admin.register(Profile)
class ProfileAdmin(BaseModelAdmin):
    list_display = ('user', 'full_name', 'xp', 'coins')
    list_filter = ('user__role',)
    search_fields = ('user__username', 'full_name')
    fieldsets = (
        (None, {'fields': ('user', 'full_name')}),
        ('Details', {'fields': ('profile_picture', 'date_of_birth', 'xp', 'coins')}),
    )


@admin.register(UserChat)
class UserChatAdmin(BaseModelAdmin):
    list_display = ('user1', 'user2', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('user1__username', 'user2__username')


@admin.register(UserMessage)
class UserMessageAdmin(BaseModelAdmin):
    list_display = ('chat', 'sender', 'content', 'sent_at')
    list_filter = ('sent_at',)
    search_fields = ('sender__username', 'content')
    readonly_fields = ('sent_at',)


@admin.register(InstructorPayout)
class InstructorPayoutAdmin(BaseModelAdmin):
    list_display = ('instructor', 'amount', 'payout_date', 'course_views', 'total_platform_views', 'payout_percentage')
    list_filter = ('payout_date',)
    search_fields = ('instructor__username',)
    fieldsets = (
        (None, {'fields': ('instructor', 'amount')}),
        ('Payout Details', {'fields': ('payout_date', 'course_views', 'total_platform_views', 'payout_percentage')}),
    )
    readonly_fields = ('payout_date',)


# ─────────────────────────────────────────────
# E50: instructor applications
# ─────────────────────────────────────────────
from django.contrib import admin, messages  # noqa: E402
from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from .models import InstructorApplication, User  # noqa: E402

APPROVE_NOTE = 'تمت الموافقة على طلبك.'
REJECT_NOTE = 'تم رفض طلبك.'


@admin.register(InstructorApplication)
class InstructorApplicationAdmin(admin.ModelAdmin):
    list_display = ('user', 'status', 'submitted_at', 'reviewed_at')
    list_filter = ('status',)
    search_fields = ('user__username', 'full_name')
    list_select_related = ('user',)
    readonly_fields = ('user', 'status', 'submitted_at', 'reviewed_at', 'reviewed_by',
                       'full_name', 'phone_number', 'headline', 'bio',
                       'experience_years', 'portfolio_url')
    actions = ['approve', 'reject']

    def has_add_permission(self, request):
        return False

    def has_review_permission(self, request):
        return request.user.is_superuser

    def _decide(self, request, queryset, status, default_note):
        done = 0

        for application in queryset.filter(status='pending').select_related('user'):
            with transaction.atomic():
                # conditional update: an application can be decided only once
                won = InstructorApplication.objects.filter(
                    pk=application.pk, status='pending',
                ).update(
                    status=status, reviewed_at=timezone.now(), reviewed_by=request.user,
                    decision_note=application.decision_note or default_note)
                if won != 1:
                    continue
                if status == 'approved':
                    # .update(): no save(), so no signal can touch is_staff or is_active
                    User.objects.filter(pk=application.user_id).update(role='instructor')
                    self._sync_legacy_profile(application.user_id)
                done += 1
        return done

    @staticmethod
    def _sync_legacy_profile(user_id):
        # accounts.User.role is the source of truth. courses.UserProfile.role is
        # kept in sync only because find_mentor still reads it.
        from courses.models import UserProfile
        if not UserProfile.objects.filter(user_id=user_id).update(role='instructor'):
            UserProfile.objects.get_or_create(user_id=user_id, defaults={'role': 'instructor'})

    @admin.action(description='الموافقة على الطلبات المحددة', permissions=['review'])
    def approve(self, request, queryset):
        total = queryset.count()
        done = self._decide(request, queryset, 'approved', APPROVE_NOTE)
        self.message_user(request, 'تمت الموافقة على %d طلب، وتجاهل %d طلب غير معلّق.'
                          % (done, total - done), messages.SUCCESS)


    @admin.action(description='رفض الطلبات المحددة', permissions=['review'])
    def reject(self, request, queryset):
        total = queryset.count()
        done = self._decide(request, queryset, 'rejected', REJECT_NOTE)
        self.message_user(request, 'تم رفض %d طلب، وتجاهل %d طلب غير معلّق.'
                          % (done, total - done), messages.SUCCESS)


from django.contrib import admin
from django.utils import timezone

from accounts.models import PayoutPolicy, PayoutRequest


@admin.register(PayoutPolicy)
class PayoutPolicyAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'commission_percent', 'updated_at')

    def has_add_permission(self, request):
        return not PayoutPolicy.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PayoutRequest)
class PayoutRequestAdmin(admin.ModelAdmin):
    list_display = ('instructor', 'amount', 'period_start', 'period_end',
                    'status', 'requested_at', 'decided_by')
    list_filter = ('status',)
    search_fields = ('instructor__username',)
    readonly_fields = ('requested_at', 'decided_at', 'decided_by')

    def save_model(self, request, obj, form, change):
        if change and 'status' in form.changed_data and obj.status != PayoutRequest.Status.PENDING:
            obj.decided_at = timezone.now()
            obj.decided_by = request.user
        super().save_model(request, obj, form, change)
