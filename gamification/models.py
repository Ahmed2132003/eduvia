from django.conf import settings
from django.db import models


class Streak(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='streak')
    current = models.PositiveIntegerField(default=0)
    longest = models.PositiveIntegerField(default=0)
    last_activity_date = models.DateField(null=True, blank=True)

    def __str__(self):
        return 'Streak(%s)' % self.user_id


class Badge(models.Model):
    code = models.CharField(max_length=40, unique=True)
    name_ar = models.CharField(max_length=80)
    description = models.CharField(max_length=200, blank=True)
    icon = models.CharField(max_length=60, blank=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.code


class UserBadge(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='user_badges')
    badge = models.ForeignKey(Badge, on_delete=models.CASCADE, related_name='awards')
    awarded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'badge'], name='uniq_user_badge'),
        ]


class XPEvent(models.Model):
    class Reason(models.TextChoices):
        LESSON = 'lesson', 'درس'
        LIVE = 'live', 'جلسة مباشرة'
        ASSIGNMENT = 'assignment', 'واجب'
        COMPETITION = 'competition', 'مسابقة'
        OTHER = 'other', 'أخرى'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='xp_events')
    amount = models.PositiveIntegerField()
    reason = models.CharField(max_length=16, choices=Reason.choices)
    # Identifies the single event this award belongs to, such as "lesson:12".
    # Null means the caller gave no key and dedupe is up to the caller.
    source_key = models.CharField(max_length=120, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['user', 'created_at'], name='xpevent_user_created_idx'),
        ]
        constraints = [
            # NULLs are distinct in Postgres and SQLite, so only keyed events dedupe.
            models.UniqueConstraint(fields=['user', 'reason', 'source_key'],
                                    name='xp_event_source_uniq'),
        ]
