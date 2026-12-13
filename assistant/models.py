from django.conf import settings
from django.db import models


class LessonAIContent(models.Model):
    """One generated study aid per (lesson, kind).

    Stores the validated payload and a hash of the source+model+prompt version,
    never the source text itself. claim_* fields are the generation lock.
    """

    class Kind(models.TextChoices):
        SUMMARY = 'summary', 'Summary'
        QUESTIONS = 'questions', 'Practice questions'

    lesson = models.ForeignKey(
        'courses.Lesson', on_delete=models.CASCADE, related_name='ai_contents')
    kind = models.CharField(max_length=16, choices=Kind.choices)
    payload = models.JSONField(default=dict, blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    source_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    claim_token = models.CharField(max_length=32, blank=True)
    claim_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['lesson', 'kind'], name='uniq_lesson_ai_kind'),
        ]

    def __str__(self):
        return f'{self.kind} for lesson {self.lesson_id}'


class LessonAIUsage(models.Model):
    """Daily generation counter. scope is 'global' or 'user:<id>'."""

    day = models.DateField()
    scope = models.CharField(max_length=40)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['day', 'scope'], name='uniq_ai_usage_day_scope'),
        ]


class AssistantUsageEvent(models.Model):
    """E43: usage metadata only (who, which feature, rough size, when).
    Never stores prompts, essay text, drafts or responses."""

    class Kind(models.TextChoices):
        ESSAY_DRAFT = 'essay_draft', 'Essay draft'
        STUDY_PLAN = 'study_plan', 'Study plan'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    kind = models.CharField(max_length=24, choices=Kind.choices)
    approx_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
