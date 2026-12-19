from django.db import models
from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils.text import slugify
from django.urls import reverse
from .utils import generate_unicode_slug, unique_model_slug
import uuid
import re
from django.utils.timezone import now


def clean_text(text):
    """تنظيف النص من الأحرف غير المدعومة"""
    if not text:
        return 'default'
    text = re.sub(r'[^\w\s-]', '', text).strip()
    return text if text else 'default'


class UserProfile(models.Model):
    ROLE_CHOICES = [
        ('student', 'Student'),
        ('instructor', 'Instructor'),
    ]
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='courses_profile'
    )
    coins = models.PositiveIntegerField(default=300)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='student')

    @property
    def role_display(self):
        """E37: الدور الرسمي بيجي من accounts.User.role — الحقل القديم للتوافق بس."""
        return getattr(self.user, 'role', None)

    def __str__(self):
        return f"{self.user.username}'s profile"

    def add_coins(self, amount):
        self.coins += amount
        self.save()

    def deduct_coins(self, amount):
        if self.coins >= amount:
            self.coins -= amount
            self.save()
            return True
        return False

    def can_enroll_in_course(self): return True
    def can_view_video(self, course, video_order): return True
    def can_upload_file(self): return True
    def can_view_files(self): return True
    def can_download_certificate(self): return True
    def can_add_course(self): return True
    def can_add_video(self, course): return True
    def can_edit_or_delete(self): return True


class Course(models.Model):
    CATEGORY_CHOICES = [
        ('programming', 'programming'),
        ('english', 'english'),
        ('math', 'math'),
    ]
    DIFFICULTY_CHOICES = [
        ('beginner', 'Beginner'),
        ('intermediate', 'Intermediate'),
        ('advanced', 'Advanced'),
    ]
    title = models.CharField(max_length=200)
    description = models.TextField()
    instructor = models.CharField(max_length=100)
    instructor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='instructed_courses'
    )
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default='programming')
    created_at = models.DateTimeField(auto_now_add=True)
    average_rating = models.FloatField(default=0)
    image = models.URLField(max_length=500, null=True, blank=True)
    image_file = models.ImageField(upload_to='course_images/', null=True, blank=True)    
    difficulty = models.CharField(max_length=20, choices=DIFFICULTY_CHOICES, default='beginner')
    total_lessons = models.PositiveIntegerField(default=0)
    slug = models.SlugField(max_length=500, unique=True, allow_unicode=True, blank=True)
    is_finished = models.BooleanField(default=False)
    
    def __str__(self):
        return self.title

    def get_image_url(self):
        if self.image_file:
            return self.image_file.url
        if self.image:
            return self.image
        return ''

    def get_slug(self):
        if self.slug:
            return self.slug
        return generate_unicode_slug(self.title, fallback_prefix='course', fallback_id=self.id)

    def get_enroll_url(self):
        return reverse('courses:enroll_course', kwargs={
            'course_id': self.id, 'course_slug': self.get_slug()
        })

    def save(self, *args, **kwargs):
        super_result = None
        if not self.pk:
            super_result = super().save(*args, **kwargs)
        if not self.slug:
            self.slug = unique_model_slug(
                Course, self.title,
                fallback_prefix='course', fallback_id=self.pk, instance_pk=self.pk
            )
            super_result = super().save(update_fields=['slug'])
            return super_result
        return super_result or super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('courses:course_details', kwargs={
            'course_id': self.id, 'course_slug': self.get_slug()
        })

    # ── Curriculum helpers ───────────────────────────────────────────────────

    def get_curriculum(self):
        """Return sections with prefetched lessons — single optimized query."""
        return self.sections.prefetch_related('lessons').order_by('order')

    def get_total_lessons_count(self):
        from django.db.models import Count
        result = self.sections.aggregate(total=Count('lessons'))
        return result['total'] or 0

    def get_total_duration(self):
        """Total duration in minutes across all video lessons."""
        from django.db.models import Sum
        result = Lesson.objects.filter(
            section__course=self, lesson_type='video'
        ).aggregate(total=Sum('video_duration'))
        return result['total'] or 0


class CourseEnrollment(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='enrollments'
    )
    course = models.ForeignKey('Course', on_delete=models.CASCADE, related_name='enrollments')
    enrolled_at = models.DateTimeField(auto_now_add=True)
    certificate_issued = models.BooleanField(default=False)

    class Meta:
        unique_together = ('user', 'course')

    def __str__(self):
        return f"{self.user.username} enrolled in {self.course.title}"

    def is_course_completed(self):
        lesson_ids = Lesson.objects.filter(section__course=self.course).values_list('id', flat=True)
        total_lessons = lesson_ids.count()
        if total_lessons == 0:
            return False

        completed_lessons = LessonProgress.objects.filter(
            user=self.user,
            lesson_id__in=lesson_ids,
            completed=True,
        ).count()
        return completed_lessons == total_lessons

class Certificate(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='certificates'
    )
    course = models.ForeignKey('Course', on_delete=models.CASCADE, related_name='certificates')
    certificate_number = models.CharField(max_length=36, unique=True, default=uuid.uuid4)
    issued_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Certificate {self.certificate_number} for {self.user.username} - {self.course.title}"


class Video(models.Model):
    course = models.ForeignKey('Course', on_delete=models.CASCADE, related_name='videos')
    title = models.CharField(max_length=200)
    video_url = models.URLField()
    description = models.TextField()
    order = models.IntegerField()
    duration = models.FloatField(
        default=10,
        help_text="Duration of the video in minutes (to be entered manually by the instructor)"
    )

    # ── E35: فيديو مرفوع عندنا + watermark ──────────────────────────────────
    STATUS_PENDING = 'pending'
    STATUS_PROCESSING = 'processing'
    STATUS_READY = 'ready'
    STATUS_FAILED = 'failed'
    PROCESSING_STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_PROCESSING, 'Processing'),
        (STATUS_READY, 'Ready'),
        (STATUS_FAILED, 'Failed'),
    ]

    source_file = models.FileField(
        upload_to='course_videos/source/', null=True, blank=True,
        help_text='الملف الأصلي اللي المدرس رفعه — مش بيتقدّم للطلبة أبدًا.',
    )
    processed_file = models.FileField(
        upload_to='course_videos/processed/', null=True, blank=True,
        help_text='الملف النهائي بعد المعالجة (بـ watermark) — ده اللي بيتقدّم للطلبة.',
    )
    # صورة مصغرة بتتولد من المعالجة
    thumbnail = models.ImageField(
        upload_to='course_videos/thumbs/',
        null=True,
        blank=True,
        help_text='صورة مصغرة بتتولد من المعالجة.',
    )
    processing_status = models.CharField(
        max_length=16, choices=PROCESSING_STATUS_CHOICES, default=STATUS_PENDING, db_index=True,
    )
    watermark_enabled = models.BooleanField(default=True)
    processing_error = models.TextField(blank=True, help_text='ملخص آمن للخطأ، من غير تفاصيل ffmpeg.')
    processing_revision = models.CharField(max_length=40, blank=True, db_index=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    source_duration_seconds = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return self.title

    def clean(self):
        from django.core.exceptions import ValidationError
        has_file = bool(self.source_file)
        if not self.video_url and not has_file:
            raise ValidationError("يجب إدخال رابط الفيديو أو رفع ملف فيديو.")
        if self.video_url and has_file:
            raise ValidationError("اختار مصدر واحد: رابط فيديو أو ملف مرفوع، مش الاتنين.")

    # ── E35 helpers ─────────────────────────────────────────────────────────
    @property
    def has_upload(self):
        return bool(self.source_file)

    @property
    def is_upload_ready(self):
        """الفيديو المرفوع بيتقدّم بس لو المعالجة خلصت والملف النهائي موجود."""
        return bool(self.processed_file) and self.processing_status == self.STATUS_READY

    def start_new_revision(self, ffmpeg_pending=True):
        """كل رفع جديد = نسخة جديدة. أي مهمة قديمة بترجع من غير ما تلمس الصف."""
        import uuid
        self.processing_revision = uuid.uuid4().hex
        self.processing_status = self.STATUS_PENDING
        self.processing_error = ''
        self.processed_file = ''
        self.processed_at = None
        self.save(update_fields=[
            'processing_revision', 'processing_status', 'processing_error',
            'processed_file', 'processed_at',
        ])
        return self.processing_revision

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse('courses:watch_video', kwargs={
            'course_id': self.course.id,
            'course_slug': self.course.get_slug(),
            'video_id': self.id,
            'video_slug': generate_unicode_slug(self.title, fallback_prefix='video', fallback_id=self.id)
        })


class VideoAccessToken(models.Model):
    """
    اعتماد تشغيل مؤقت لفيديو درس.
    الهدف: مفيش لينك دائم للفيديو في صفحة الطالب — الاعتماد له صلاحية وعدد مشاهدات،
    وبيتلغي أول ما الطالب يفتح صفحة الدرس تاني (اعتماد واحد ساري لكل درس).
    بنخزن الهاش بس، مش التوكن نفسه.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='video_access_tokens'
    )
    lesson = models.ForeignKey(
        'Lesson', on_delete=models.CASCADE, null=True, blank=True, related_name='access_tokens'
    )
    video = models.ForeignKey(
        'Video', on_delete=models.CASCADE, null=True, blank=True, related_name='access_tokens'
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    max_views = models.PositiveIntegerField(default=10)
    views_used = models.PositiveIntegerField(default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Video access token'
        verbose_name_plural = 'Video access tokens'
        indexes = [models.Index(fields=['user', 'lesson']), models.Index(fields=['user', 'video'])]

    def __str__(self):
        target = self.lesson_id or self.video_id
        return 'token for %s (%s views)' % (target, self.views_used)

    # ── helpers ──────────────────────────────────────────────────────────────
    @staticmethod
    def hash_token(raw):
        """الهاش اللي بنخزنه — التوكن الخام مش بيتخزن في الداتابيز."""
        import hashlib
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()

    @classmethod
    def lookup(cls, raw):
        if not raw:
            return None
        return (
            cls.objects.select_related('lesson', 'lesson__section', 'video', 'video__course')
            .filter(token_hash=cls.hash_token(raw))
            .first()
        )

    @classmethod
    def issue(cls, user, lesson=None, video=None, ttl_minutes=120, max_views=10):
        """بينشئ اعتماد جديد ويلغي أي اعتماد ساري قبله لنفس المستخدم والهدف."""
        import secrets
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        cls.objects.filter(
            user=user, lesson=lesson, video=video,
            revoked_at__isnull=True, expires_at__gt=now,
        ).update(revoked_at=now)

        raw = secrets.token_urlsafe(32)
        record = cls.objects.create(
            user=user, lesson=lesson, video=video,
            token_hash=cls.hash_token(raw),
            expires_at=now + timedelta(minutes=ttl_minutes),
            max_views=max_views,
        )
        record.raw_token = raw  # للعرض في الصفحة بس، مش في الداتابيز
        return record

    @property
    def is_expired(self):
        from django.utils import timezone
        return self.expires_at <= timezone.now()

    @property
    def is_revoked(self):
        return self.revoked_at is not None

    @property
    def is_exhausted(self):
        return self.views_used >= self.max_views

    def register_view(self):
        """بيتسجل مرة واحدة لكل جلسة تشغيل، مش لكل range request."""
        from django.db.models import F
        VideoAccessToken.objects.filter(pk=self.pk).update(views_used=F('views_used') + 1)
        self.refresh_from_db(fields=['views_used'])


class VideoProgress(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='video_progress'
    )
    video = models.ForeignKey('Video', on_delete=models.CASCADE, related_name='progress')
    completed = models.BooleanField(default=False)
    progress_percentage = models.FloatField(default=0.0)
    current_time = models.FloatField(default=0.0, help_text="Current time in seconds")
    # E52: the field core/access.py has always filtered on. Null on old rows.
    last_watched = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('user', 'video')

    def __str__(self):
        return f"Progress of {self.user.username} in {self.video.title}"

    def get_current_progress(self):
        return self.progress_percentage


class Comment(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='comments'
    )
    video = models.ForeignKey('Video', on_delete=models.CASCADE, related_name='comments')
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Comment by {self.user} on {self.video}"


class VideoRating(models.Model):
    video = models.ForeignKey('Video', on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    rating = models.PositiveIntegerField()

    class Meta:
        unique_together = ('video', 'user')


class CourseRating(models.Model):
    course = models.ForeignKey('Course', on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    rating = models.PositiveIntegerField()

    class Meta:
        unique_together = ('course', 'user')


class VideoFile(models.Model):
    video = models.ForeignKey('Video', on_delete=models.CASCADE, related_name='files')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    file = models.FileField(upload_to='video_files/', null=True, blank=True)
    file_url = models.URLField(max_length=500, null=True, blank=True)
    description = models.TextField(blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    is_instructor_upload = models.BooleanField(default=False)

    def __str__(self):
        return f"File {self.file.name or self.file_url} uploaded by {self.user} for {self.video}"


class Task(models.Model):
    video = models.ForeignKey(Video, related_name='tasks', on_delete=models.CASCADE)
    title = models.CharField(max_length=255, default="Task")
    questions = models.JSONField(
        default=list,
        help_text="List of questions as dictionaries with 'question', 'options', and 'correct_answer'"
    )
    order = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.title


class AlternativeQuiz(models.Model):
    video = models.ForeignKey(Video, related_name='alternative_quizzes', on_delete=models.CASCADE)
    question = models.TextField()
    options = models.JSONField(default=list)
    correct_answer = models.CharField(max_length=255)
    used = models.BooleanField(default=False)

    def __str__(self):
        return self.question


class UserTaskSubmission(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    task = models.ForeignKey(Task, on_delete=models.CASCADE)
    submitted_answers = models.JSONField(default=list)
    is_correct = models.JSONField(default=list)
    attempt_number = models.PositiveIntegerField(default=1)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'task', 'attempt_number')


# ═══════════════════════════════════════════════════════════════════════════════
# NEW CURRICULUM MODELS
# ═══════════════════════════════════════════════════════════════════════════════

class Section(models.Model):
    """
    A Section (Module) inside a Course.
    Example: "Section 1 — Introduction to Python"
    """
    course = models.ForeignKey(
        'Course',
        on_delete=models.CASCADE,
        related_name='sections',
    )
    title = models.CharField(max_length=300)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return f"[{self.course.title}] Section {self.order}: {self.title}"

    def get_lessons_count(self):
        return self.lessons.count()

    def get_duration(self):
        """Total minutes for video lessons in this section."""
        from django.db.models import Sum
        result = self.lessons.filter(lesson_type='video').aggregate(
            total=Sum('video_duration')
        )
        return result['total'] or 0


class Lesson(models.Model):
    """
    A Lesson inside a Section.
    Can be: Video | Text | Article
    """
    LESSON_TYPE_CHOICES = [
        ('video', 'Video Lesson'),
        ('text', 'Text Lesson'),
        ('article', 'Article'),
        ('live', 'Live Session'),
    ]

    section = models.ForeignKey(
        'Section',
        on_delete=models.CASCADE,
        related_name='lessons',
    )
    title = models.CharField(max_length=300)
    lesson_type = models.CharField(
        max_length=20,
        choices=LESSON_TYPE_CHOICES,
        default='video',
    )
    order = models.PositiveIntegerField(default=0)

    # ── Video fields ──────────────────────────────────────────────────────────
    video_url = models.URLField(max_length=500, blank=True, null=True)
    video_duration = models.FloatField(
        default=0,
        help_text='Duration in minutes',
    )
    # ميعاد بدء الجلسة المباشرة
    live_starts_at = models.DateTimeField(null=True, blank=True)
    # مدة الجلسة بالدقايق
    live_duration_minutes = models.PositiveIntegerField(default=60)
    # لينك دخول الجلسة
    live_join_url = models.URLField(max_length=500, blank=True)
    # لينك التسجيل بعد ما الجلسة تخلص
    live_recording_url = models.URLField(max_length=500, blank=True)
    is_preview = models.BooleanField(
        default=False,
        help_text='Free preview — visible before enrollment',
    )

    # ── Text / Article fields ──────────────────────────────────────────────────
    content = models.TextField(blank=True)  # Rich text / HTML content

    # ── Shared ────────────────────────────────────────────────────────────────
    description = models.TextField(blank=True)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return f"[{self.section.title}] Lesson {self.order}: {self.title}"

    @property
    def live_ends_at(self):
        """وقت نهاية الجلسة = البداية + المدة."""
        from datetime import timedelta

        if not self.live_starts_at:
            return None
        return self.live_starts_at + timedelta(minutes=self.live_duration_minutes)

    @property
    def live_state(self):
        """'scheduled' | 'live' | 'ended'، أو 'none' لو الدرس مش لايف."""
        from django.utils import timezone

        if self.lesson_type != 'live' or not self.live_starts_at:
            return 'none'
        now = timezone.now()
        if now < self.live_starts_at:
            return 'scheduled'
        if now < self.live_ends_at:
            return 'live'
        return 'ended'

    @property
    def live_recording_available(self):
        return bool(self.live_recording_url)

    def get_icon(self):
        icons = {
            'video': 'fas fa-play-circle',
            'text': 'fas fa-file-alt',
            'article': 'fas fa-newspaper',
            'live': 'fas fa-video',
        }
        return icons.get(self.lesson_type, 'fas fa-file')

    def get_type_label(self):
        labels = {
            'video': 'Video',
            'text': 'Text',
            'article': 'Article',
            'live': 'Live',
        }
        return labels.get(self.lesson_type, 'Lesson')

    def get_duration_display(self):
        if self.lesson_type == 'live':
            return '%dm' % self.live_duration_minutes
        if self.lesson_type == 'video' and self.video_duration:
            mins = int(self.video_duration)
            secs = int((self.video_duration - mins) * 60)
            if secs:
                return f"{mins}m {secs}s"
            return f"{mins}m"
        return ''


class LessonProgress(models.Model):
    """Tracks a student's progress on a Lesson."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lesson_progress',
    )
    lesson = models.ForeignKey(
        'Lesson',
        on_delete=models.CASCADE,
        related_name='progress',
    )
    completed = models.BooleanField(default=False)
    current_time = models.FloatField(default=0.0)
    progress_percentage = models.FloatField(default=0.0)

    class Meta:
        unique_together = ('user', 'lesson')

    def __str__(self):
        return f"{self.user.username} — {self.lesson.title} ({self.progress_percentage:.0f}%)"


class LessonComment(models.Model):
    """Comments on a Lesson (new curriculum system)."""
    lesson = models.ForeignKey(
        'Lesson',
        on_delete=models.CASCADE,
        related_name='comments',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lesson_comments',
    )
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ['-created_at']
 
    def __str__(self):
        return f"{self.user.username} on {self.lesson.title}"
class LessonRating(models.Model):
    """
    Per-student rating on a Lesson (1-5 stars).
    One rating per (user, lesson) — enforced at DB level.
    The course.average_rating is recalculated on every save via signal.
    """
    lesson = models.ForeignKey(
        'Lesson',
        on_delete=models.CASCADE,
        related_name='ratings',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lesson_ratings',
    )
    rating = models.PositiveSmallIntegerField()   # 1 – 5
 
    class Meta:
        unique_together = ('lesson', 'user')
 
    def __str__(self):
        return f"{self.user.username} → {self.lesson.title}: {self.rating}★"
 
    def clean(self):
        from django.core.exceptions import ValidationError
        if not (1 <= self.rating <= 5):
            raise ValidationError("Rating must be between 1 and 5.")
 
class LessonAttachment(models.Model):
    """
    Files attached to a Lesson.
    Instructor can pre-upload resources; students can upload their own work.
    """
    lesson = models.ForeignKey(
        'Lesson',
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lesson_attachments',
    )
    file_url = models.URLField(max_length=500, blank=True)
    file = models.FileField(upload_to='lesson_attachments/', blank=True, null=True)
    description = models.CharField(max_length=300, blank=True)
    is_instructor_upload = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ['-uploaded_at']
 
    def __str__(self):
        name = self.file.name if self.file else self.file_url
        return f"{name} — {self.lesson.title}"
 
    def get_display_name(self):
        if self.file and self.file.name:
            return self.file.name.split('/')[-1]
        if self.file_url:
            return self.file_url.split('/')[-1] or self.file_url
        return "Attachment"
 
class LessonTask(models.Model):
    """
    A task attached to a single Lesson (OneToOne).
    Supports: MCQ | Essay | File Upload | External Link
    """
    TASK_TYPE_CHOICES = [
        ('mcq',           'Multiple Choice (MCQ)'),
        ('essay',         'Essay / Open Answer'),
        ('file_upload',   'File Upload'),
        ('external_link', 'External Link'),
    ]
 
    lesson = models.OneToOneField(
        'Lesson',
        on_delete=models.CASCADE,
        related_name='task',
    )
    task_type = models.CharField(
        max_length=20,
        choices=TASK_TYPE_CHOICES,
        default='mcq',
    )
    title        = models.CharField(max_length=300)
    description  = models.TextField(blank=True)
    questions    = models.JSONField(
        default=list,
        help_text=(
            'MCQ: [{"question":"...","options":[...],"correct_answer":"..."}]. '
            'Essay: [{"question":"..."}]. '
            'File/Link: leave [].'
        ),
    )
    passing_score = models.PositiveSmallIntegerField(
        default=70,
        help_text='Minimum % (0–100) required to pass.',
    )
    external_url = models.URLField(
        blank=True,
        help_text='For external_link tasks — URL students must visit.',
    )
    order      = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ['order']
 
    def __str__(self):
        return f'[{self.get_task_type_display()}] {self.title}'
 
    def get_icon(self):
        return {
            'mcq':           'fas fa-list-ul',
            'essay':         'fas fa-pen-nib',
            'file_upload':   'fas fa-file-upload',
            'external_link': 'fas fa-external-link-alt',
        }.get(self.task_type, 'fas fa-tasks')
 
 
class LessonTaskSubmission(models.Model):
    """Tracks every student attempt on a LessonTask."""
    task = models.ForeignKey(
        'LessonTask',
        on_delete=models.CASCADE,
        related_name='submissions',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lesson_task_submissions',
    )
    attempt_number       = models.PositiveSmallIntegerField(default=1)
    submitted_answers    = models.JSONField(default=list)
    essay_answer         = models.TextField(blank=True)
    file_url             = models.URLField(blank=True)
    external_url_visited = models.BooleanField(default=False)
    score                = models.FloatField(default=0.0, help_text='Percentage 0–100')
    passed               = models.BooleanField(default=False)
    submitted_at         = models.DateTimeField(auto_now_add=True)
 
    class Meta:
        ordering = ['-submitted_at']
 
    def __str__(self):
        return (
            f'{self.user.username} → {self.task.title} '
            f'(attempt {self.attempt_number}, {self.score:.0f}%)'
        )