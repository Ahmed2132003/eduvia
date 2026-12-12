from django.conf import settings
from django.db import models


class Notification(models.Model):
    class Kind(models.TextChoices):
        SYSTEM = 'system', 'System'
        COURSE = 'course', 'Course'
        LIVE = 'live', 'Live'
        ASSIGNMENT = 'assignment', 'Assignment'
        PAYMENT = 'payment', 'Payment'
        SUBSCRIPTION = 'subscription', 'Subscription'
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.SYSTEM)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    url = models.CharField(max_length=500, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['user', 'is_read'], name='notif_user_read_idx'),
        ]
    def __str__(self):
        return f'{self.user} - {self.title}'


class NotificationPreference(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notification_preference',
    )
    email_live = models.BooleanField(default=True)
    email_assignment = models.BooleanField(default=True)
    email_payment = models.BooleanField(default=True)
    email_subscription = models.BooleanField(default=True)

    def __str__(self):
        return f'{self.user} - preferences'
