from django.db import models
from django.conf import settings
from django.utils.crypto import get_random_string

class LiveSession(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='live_sessions',
        limit_choices_to={'courses_profile__role': 'instructor'}
    )
    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name='live_sessions_participated',
        blank=True
    )
    meet_link = models.URLField(max_length=500, blank=True, help_text="Google Meet link for the live session")
    session_image = models.URLField(max_length=500, blank=True, null=True, help_text="Enter the image url (example: PostImage)")
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    is_active = models.BooleanField(default=False)
    # أقصى عدد مقاعد للجلسة (فاضي = بلا حد)
    capacity = models.PositiveIntegerField(null=True, blank=True, help_text='Max seats; empty means unlimited')
    # سعر الجلسة (صفر = مجانية)
    price = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    # عملة السعر
    currency = models.CharField(max_length=8, default='EGP')
    # الجلسة اتلغت من المدرّس
    is_canceled = models.BooleanField(default=False)
    # يمنع تذكير الـ 30 دقيقة إنه يتبعت مرتين
    reminder_sent = models.BooleanField(default=False)    # Part 13 — نظام جروبات المناهج: لو الجلسة دي تابعة لجروب مدرس معين
    # (groups.TeacherGroup)، بتبقى خاصة بأعضاء الجروب ده بس (مش عامة في
    # القايمة العادية). null=True/blank=True عشان الجلسات العادية (مش
    # تابعة لأي جروب) تفضل شغالة بالظبط زي ما هي من غير أي تأثير.
    # on_delete=SET_NULL عشان لو الجروب اتمسح، الجلسة نفسها والتسجيل
    # المرتبط بيها يفضلوا موجودين (يرجعوا جلسة عادية مش تابعة لحد).
    # ملحوظة: related_name='live_sessions' هنا مش بيتعارض مع
    # related_name='live_sessions' بتاع instructor فوق، لإنهم بيرجعوا
    # على موديلين مختلفين تمامًا (User من ناحية، TeacherGroup من ناحية
    # تانية) — كل واحد بيضيف accessor على الموديل التاني بتاعه لوحده.
    group = models.ForeignKey(
        'groups.TeacherGroup',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='live_sessions',
    )

    def __str__(self):
        return f"{self.title} - {self.start_time}"

    @property
    def duration_minutes(self):
        if not self.start_time or not self.end_time:
            return 0
        return int((self.end_time - self.start_time).total_seconds() // 60)

    @property
    def is_free(self):
        return self.price is None or self.price <= 0

    @property
    def seats_taken(self):
        return self.seats.filter(status__in=LiveSeat.ACTIVE_STATUSES).count()

    @property
    def seats_left(self):
        if self.capacity is None:
            return None
        return max(self.capacity - self.seats_taken, 0)

    @property
    def is_full(self):
        left = self.seats_left
        return left is not None and left <= 0

    @property
    def state(self):
        from django.utils import timezone
        if self.is_canceled:
            return 'canceled'
        if self.is_active:
            return 'live'

        if self.end_time and timezone.now() > self.end_time:
            return 'ended'
        return 'scheduled'


# المقعد اللي الطالب بيحجزه في جلسة ورشة عامة؛ مقاعد جلسة الجروب هي عضويات الجروب نفسها، فالجدول ده للجلسات العامة بس
class LiveSeat(models.Model):
    STATUS_CHOICES = [
        ('booked', 'booked'),
        ('pending_payment', 'pending_payment'),
        ('canceled', 'canceled'),
    ]
    ACTIVE_STATUSES = ('booked', 'pending_payment')

    session = models.ForeignKey(LiveSession, on_delete=models.CASCADE, related_name='seats')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='live_seats')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='booked')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('session', 'user')
        ordering = ['created_at']

    def __str__(self):
        return f'{self.user} - {self.session} ({self.status})'


# سجل الحضور الحقيقي: فتح الصفحة بيفتح السجل بس، والبقاء في الجلسة هو اللي بيحسب الحضور
class SessionAttendance(models.Model):
    session = models.ForeignKey(LiveSession, on_delete=models.CASCADE, related_name='attendances')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='live_attendances')
    joined_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    minutes_attended = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('session', 'user')
        ordering = ['-joined_at']

    def __str__(self):
        return f'{self.user} - {self.session}'

    def touch(self, now=None):
        """Refresh last_seen_at and recompute whole minutes attended (capped at the session length)."""
        from django.utils import timezone
        now = now or timezone.now()
        self.last_seen_at = now
        minutes = max(int((self.last_seen_at - self.joined_at).total_seconds() // 60), 0)
        duration = self.session.duration_minutes
        if duration > 0:
            minutes = min(minutes, duration)
        self.minutes_attended = minutes

    @property
    def is_attended(self):
        duration = self.session.duration_minutes
        if 0 < duration < 10:
            # Short session: half of it is enough

            return self.minutes_attended >= duration / 2
        return self.minutes_attended >= 5


class LiveRecording(models.Model):
    live_session = models.ForeignKey(LiveSession, on_delete=models.CASCADE, related_name='recordings')
    video_file = models.URLField(max_length=500, help_text="enter the recorded url video after the live session")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    # Part 18 — معاينة مجانية تسويقية: لو التسجيل ده اتعلّم كـ "معاينة
    # مجانية" (is_free_preview=True)، بيظهر في صفحة عامة (من غير تسجيل
    # دخول) بهدف تسويقي: تعريف الزوار بمستوى محتوى المدرس قبل ما ينضموا
    # فعليًا لجروبه. default=False عشان كل التسجيلات القديمة تفضل خاصة
    # زي ما هي، والمدرس/الأدمن هو اللي بيقرر يدويًا أنهي تسجيل يتحط
    # كمعاينة مجانية (عن طريق لوحة الأدمن، تفاصيل القرار في PROGRESS.md
    # Part 18 — مفيش view/فورم مخصص للمدرس لتعليم المحتوى في الجزء ده).
    is_free_preview = models.BooleanField(default=False)

    def __str__(self):
        return f"Recording for {self.live_session.title} - {self.uploaded_at}"