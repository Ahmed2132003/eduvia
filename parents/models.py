import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

# 32 characters, no 0/O/1/I: unambiguous when read aloud or copied by hand.
CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
CODE_LENGTH = 8
INVITE_DAYS = 7


def generate_code():
    """Random, never derived from a user id or the time."""
    return ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def invite_cutoff():
    return timezone.now() - timedelta(days=INVITE_DAYS)


class ParentLink(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'معلّق'
        ACTIVE = 'active', 'نشط'
        REVOKED = 'revoked', 'ملغي'

    # NULL until a parent redeems the student's invite code.
    parent = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.CASCADE, related_name='parent_links')
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='guardian_links')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    code = models.CharField(max_length=12, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    linked_at = models.DateTimeField(null=True, blank=True)
    # The parent's own choice about the weekly report. Email is on by default
    # because it is the channel that works with the current settings; WhatsApp
    # stays off until the parent asks for it.
    weekly_email_enabled = models.BooleanField(default=True)
    weekly_whatsapp_enabled = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['parent', 'student'], name='uniq_parent_student'),
        ]

    @property
    def is_expired(self):
        return self.created_at < invite_cutoff()

    def __str__(self):
        return 'ParentLink(%s)' % self.pk
