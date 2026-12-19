from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.exceptions import ValidationError
import logging
import uuid


logger = logging.getLogger(__name__)
from django.utils.text import slugify
import re

def clean_text(text):
    """تنظيف النص من الأحرف غير المدعومة مع دعم الأحرف العربية"""
    if not text or not text.strip():
        return 'default-title'
    text = re.sub(r'[^\w\s\-\u0600-\u06FF]', '', str(text)).strip()
    cleaned = text if text else 'default-title'
    slugified = slugify(cleaned, allow_unicode=True)
    return slugified if slugified else 'default-title'

# بنك أسئلة قابل لإعادة الاستخدام في أكتر من مسابقة (فاضي المدرّس = بنك المنصة نفسها)
class QuestionBank(models.Model):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='question_banks',
        help_text="Empty means the platform's own bank",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


# سؤال داخل البنك؛ بيتنسخ لسؤال حقيقي لما الجولة تتفتح
class BankQuestion(models.Model):
    QUESTION_TYPES = [('MCQ', 'Multiple Choice'), ('TEXT', 'Text Answer')]
    DIFFICULTY_CHOICES = [('easy', 'Easy'), ('medium', 'Medium'), ('hard', 'Hard')]

    bank = models.ForeignKey(QuestionBank, on_delete=models.CASCADE, related_name='questions')
    text = models.TextField()
    question_type = models.CharField(max_length=10, choices=QUESTION_TYPES, default='MCQ')
    choices = models.TextField(blank=True)  # comma-separated, same convention as Question
    correct_answer = models.CharField(max_length=255)
    points = models.PositiveIntegerField(default=10)
    coins = models.PositiveIntegerField(default=10)
    difficulty = models.CharField(max_length=10, choices=DIFFICULTY_CHOICES, default='medium')

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.text[:60]


# سلسلة مسابقات: التحدي الأسبوعي والبطولة الشهرية، والمحرّك بيفتح جولاتها لوحده
class CompetitionSeries(models.Model):
    KIND_CHOICES = [('weekly', 'Weekly challenge'), ('monthly', 'Monthly tournament')]

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default='weekly')
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='competition_series',
        help_text='Empty means it belongs to the platform, not to a teacher',
    )
    question_bank = models.ForeignKey(
        QuestionBank, null=True, blank=True, on_delete=models.SET_NULL, related_name='series',
    )
    questions_per_round = models.PositiveIntegerField(default=10)
    question_time_limit = models.PositiveIntegerField(default=60, help_text='Seconds per question')
    round_length_days = models.PositiveIntegerField(default=7)
    rounds_total = models.PositiveIntegerField(default=1, help_text='A monthly tournament is usually 4')
    first_round_start = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    def round_start(self, round_number):
        from datetime import timedelta
        return self.first_round_start + timedelta(days=self.round_length_days * (round_number - 1))

    def round_end(self, round_number):
        from datetime import timedelta
        return self.first_round_start + timedelta(days=self.round_length_days * round_number)

    def current_round_number(self, now=None):
        """The round whose window contains now, or None before the start or after the last round."""
        from datetime import timedelta
        from django.utils import timezone
        now = now or timezone.now()
        if self.round_length_days < 1 or now < self.first_round_start:
            return None
        number = int((now - self.first_round_start) // timedelta(days=self.round_length_days)) + 1
        return number if number <= self.rounds_total else None

    def is_finished(self, now=None):
        from django.utils import timezone
        now = now or timezone.now()
        return now >= self.round_end(self.rounds_total)


class Competition(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        limit_choices_to={'role': 'instructor'},
        related_name='competitions_created'
    )
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    question_time_limit = models.PositiveIntegerField(
        help_text="Time limit per question in seconds"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)
    # السلسلة اللي الجولة دي تابعة لها ورقم الجولة (فاضيين لو المسابقة اتعملت بإيد)
    series = models.ForeignKey(
        CompetitionSeries, null=True, blank=True, on_delete=models.SET_NULL, related_name='rounds',
    )
    round_number = models.PositiveIntegerField(null=True, blank=True)
    auto_generated = models.BooleanField(
        default=False, help_text='This round was created by the engine, not by hand',
    )
    course = models.ForeignKey(
        'courses.Course', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='competitions',
        help_text='When set, only students enrolled in this course can see and join',
    )
    entry_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=0, help_text='Zero means a free competition',
    )
    prize_description = models.CharField(max_length=200, blank=True)

    @property
    def is_paid(self):
        return self.entry_fee > 0

    class Meta:
        unique_together = ('series', 'round_number')

    def clean(self):
        if self.entry_fee is not None and self.entry_fee < 0:
            raise ValidationError('رسوم الاشتراك لازم تكون صفر أو أكتر.')
        if self.end_time <= self.start_time:
            raise ValidationError("End time must be after start time.")
        if self.question_time_limit <= 0:
            raise ValidationError("Question time limit must be positive.")

    def save(self, *args, **kwargs):
        self.full_clean()
        now = timezone.now()
        logger.info(f"Saving competition '{self.title}': now={now}, start_time={self.start_time}, end_time={self.end_time}")
        if self._state.adding:
            if self.end_time < now:
                self.is_active = False
                logger.info(f"Competition '{self.title}' set to inactive because end_time ({self.end_time}) is before now ({now})")
            else:
                self.is_active = True
                logger.info(f"Competition '{self.title}' set to active because end_time ({self.end_time}) is after now ({now})")
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
    
    def get_absolute_url(self):
        from django.urls import reverse
        return reverse('competition_detail', kwargs={
            'competition_id': self.id,
            'competition_title': clean_text(self.title)
        })

    @property
    def is_ongoing(self):
        now = timezone.now()
        is_ongoing = self.start_time <= now <= self.end_time and self.is_active
        logger.info(f"Checking is_ongoing for '{self.title}': start_time={self.start_time}, end_time={self.end_time}, now={now}, is_active={self.is_active}, result={is_ongoing}")
        return is_ongoing

class Question(models.Model):
    QUESTION_TYPES = [
        ('MCQ', 'Multiple Choice'),
        ('TEXT', 'Text Answer'),
    ]
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='questions'
    )
    text = models.TextField()
    question_type = models.CharField(max_length=10, choices=QUESTION_TYPES, default='MCQ')
    choices = models.TextField(
        blank=True,
        help_text="For MCQ, enter choices as comma-separated values (e.g., 'A,B,C,D')"
    )
    correct_answer = models.CharField(max_length=255)
    points = models.PositiveIntegerField(default=10)
    coins = models.PositiveIntegerField(default=10)

    def __str__(self):
        return f"{self.text} ({self.competition.title})"

class Participant(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        limit_choices_to={'role': 'student'},
        related_name='participations'
    )
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='participants'
    )
    total_xp = models.PositiveIntegerField(default=0)
    total_coins = models.PositiveIntegerField(default=0)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'competition')

    def __str__(self):
        return f"{self.user.username} in {self.competition.title}"

class Answer(models.Model):
    participant = models.ForeignKey(
        Participant,
        on_delete=models.CASCADE,
        related_name='answers'
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name='answers'
    )
    answer_text = models.CharField(max_length=255)
    is_correct = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('participant', 'question')

    def save(self, *args, **kwargs):
        if not self.pk:
            answer_text = self.answer_text.strip() if self.answer_text else ""
            correct_answer = self.question.correct_answer.strip() if self.question.correct_answer else ""
            if self.question.question_type == 'MCQ':
                self.is_correct = answer_text.lower() == correct_answer.lower()
                logger.info(f"MCQ Answer check: answer_text='{answer_text}', correct_answer='{correct_answer}', is_correct={self.is_correct}")
            else:
                self.is_correct = answer_text.lower() == correct_answer.lower()
                logger.info(f"TEXT Answer check: answer_text='{answer_text}', correct_answer='{correct_answer}', is_correct={self.is_correct}")
            if self.is_correct:
                points = (self.question.points if self.question.points is not None else 10)
                coins = (self.question.coins if self.question.coins is not None else 10)
                logger.info(f"Correct answer for question '{self.question.text}': adding {points} XP and {coins} Coins to participant {self.participant.user.username}")
                self.participant.total_xp += points
                self.participant.total_coins += coins
                self.participant.save()
                # E52: one wallet, once per question. The award used to credit
                # accounts.Profile.coins and courses.UserProfile.coins in the same
                # breath, so the same points landed twice in two ledgers, and a
                # deleted and re-submitted answer could pay again.
                try:
                    from django.db.models import F
                    from gamification.models import XPEvent
                    from gamification.services import award_xp
                    from courses.models import UserProfile

                    key = 'competition:%d' % self.question_id
                    already = XPEvent.objects.filter(
                        user=self.participant.user, reason='competition', source_key=key).exists()
                    award_xp(self.participant.user, int(points), 'competition', source_key=key)
                    if not already:
                        UserProfile.objects.filter(user=self.participant.user).update(
                            coins=F('coins') + coins)
                except Exception as e:
                    logger.error(f"Failed to update user profile: {str(e)}")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Answer by {self.participant.user.username} to {self.question.text}"

class Certificate(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='competition_certificates'
    )
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='certificates'
    )
    certificate_number = models.CharField(max_length=36, unique=True)
    # توكن عام للتحقق من الشهادة من غير ما يكشف رقم الشهادة نفسه
    verify_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'competition')

    def __str__(self):
        return f"Certificate for {self.user.username} in {self.competition.title}"