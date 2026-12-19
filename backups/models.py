from django.db import models


class BackupRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        SUCCESS = 'success', 'Success'
        FAILED = 'failed', 'Failed'

    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RUNNING)
    database_path = models.CharField(max_length=500, blank=True)
    media_path = models.CharField(max_length=500, blank=True)
    database_bytes = models.BigIntegerField(default=0)
    media_bytes = models.BigIntegerField(default=0)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return '%s %s' % (self.started_at, self.status)

    @property
    def is_recent_success(self):
        """True when a successful run finished within the last 36 hours."""
        from django.utils import timezone
        from datetime import timedelta
        if self.status != self.Status.SUCCESS or self.finished_at is None:
            return False
        return self.finished_at >= timezone.now() - timedelta(hours=36)
