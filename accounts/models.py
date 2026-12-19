from django.contrib.auth.models import AbstractUser
from django.db import models
from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver


class User(AbstractUser):
    ROLE_CHOICES = [
        ('student', 'Student'),
        ('instructor', 'Instructor'),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='student')

    # E49: optional TOTP two-factor. totp_last_step blocks replay of a used code.
    totp_secret = models.CharField(max_length=255, blank=True)
    totp_enabled = models.BooleanField(default=False)
    totp_pending_secret = models.CharField(max_length=255, blank=True)
    totp_last_step = models.BigIntegerField(null=True, blank=True)

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"


class Profile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    full_name = models.CharField(max_length=200, blank=True)
    profile_picture = models.URLField(blank=True, null=True)
    phone_number = models.CharField(max_length=20, blank=True, null=True)
    date_of_birth = models.DateField(blank=True, null=True)
    xp = models.PositiveIntegerField(default=0)
    coins = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"Profile of {self.user.username}"


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.get_or_create(user=instance)


# E52: saving a User used to re-save the cached Profile, which wrote stale xp,
# coins and full_name back over newer values (a lost update whenever a request
# read the profile and then saved the user). Profile rows are created above and
# saved by whoever changes them.


class InstructorPayout(models.Model):
    """تتبع مدفوعات المحاضرين بناءً على مشاهدات الكورسات."""

    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='payouts',
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payout_date = models.DateTimeField(auto_now_add=True)
    course_views = models.PositiveIntegerField(default=0)
    total_platform_views = models.PositiveIntegerField(default=0)
    payout_percentage = models.FloatField()

    def __str__(self):
        return f"Payout of ${self.amount} to {self.instructor.username} on {self.payout_date}"


class UserChat(models.Model):
    user1 = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='chats_as_user1',
    )
    user2 = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='chats_as_user2',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user1', 'user2')
        indexes = [
            models.Index(fields=['user1', 'user2']),
        ]

    def __str__(self):
        return f"Chat between {self.user1.username} and {self.user2.username}"


class UserMessage(models.Model):
    chat = models.ForeignKey(UserChat, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.TextField()
    file = models.FileField(upload_to='user_messages/', blank=True, null=True)
    sent_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Message from {self.sender.username} in Chat {self.chat.id}"


class RecoveryCode(models.Model):
    """E51: one-time recovery code for the TOTP two-factor. Only an HMAC-SHA256
    hash is stored; the plaintext exists only in the response that shows it."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='recovery_codes')
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'RecoveryCode(user={self.user_id}, used={self.used_at is not None})'


class InstructorApplication(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'قيد المراجعة'
        APPROVED = 'approved', 'مقبول'
        REJECTED = 'rejected', 'مرفوض'

    user = models.ForeignKey(
        'accounts.User', on_delete=models.CASCADE, related_name='instructor_applications')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    full_name = models.CharField(max_length=150)
    phone_number = models.CharField(max_length=30)
    headline = models.CharField(max_length=200)
    bio = models.TextField()
    experience_years = models.PositiveIntegerField(default=0)
    portfolio_url = models.URLField(max_length=300, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        'accounts.User', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='instructor_applications_reviewed')
    decision_note = models.TextField(blank=True)

    class Meta:
        ordering = ['-submitted_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['user'], condition=models.Q(status='pending'),
                name='uniq_pending_instructor_application'),
        ]

    def __str__(self):
        return 'InstructorApplication(%s, %s)' % (self.user_id, self.status)
