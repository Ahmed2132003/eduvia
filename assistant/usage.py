"""E43: usage metadata only. No prompt, text or response is ever stored here.

Retention: every write deletes events older than ASSISTANT_EVENT_RETENTION_DAYS,
so the table stays bounded without a separate job.
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import AssistantUsageEvent


def approx_tokens(*texts):
    return sum(len(t) for t in texts if isinstance(t, str)) // 4


def record_event(user, kind, tokens=0):
    AssistantUsageEvent.objects.create(user=user, kind=kind, approx_tokens=max(0, int(tokens)))
    days = max(1, int(settings.ASSISTANT_EVENT_RETENTION_DAYS))
    AssistantUsageEvent.objects.filter(
        created_at__lt=timezone.now() - timedelta(days=days)).delete()
