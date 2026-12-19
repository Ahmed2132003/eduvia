from django.db import models
from django.conf import settings
import uuid
from django.urls import reverse
from django.urls import reverse
from django.utils.text import slugify
import re

def clean_text(text):
    """تنظيف النص من الأحرف غير المدعومة مع دعم الأحرف العربية"""
    if not text or not text.strip():
        return 'default-title'
    text = re.sub(r'[^\w\s\-\u0600-\u06FF]', '', text).strip()
    cleaned = text if text else 'default-title'
    slugified = slugify(cleaned, allow_unicode=True)
    return slugified if slugified else 'default-title'

class Project(models.Model):
    STATUS_CHOICES = [
        ('open', 'Open'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('closed', 'Closed'),
    ]
    title = models.CharField(max_length=200)
    description = models.TextField()
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_projects',
        limit_choices_to={'courses_profile__role': 'instructor'}
    )
    repository_url = models.URLField(blank=True, null=True)  
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    category = models.CharField(max_length=50, choices=[
        ('web_dev', 'Web Development'),
        ('mobile_dev', 'Mobile Development'),
        ('ai_ml', 'AI/ML'),
        ('other', 'Other'),
    ], default='other')
    image_url = models.URLField(blank=True, null=True) 

    def __str__(self):
        return self.title
    def get_absolute_url(self):
        return reverse('projects:project_details', kwargs={
            'project_id': self.id,
            'project_title': slugify(clean_text(self.title), allow_unicode=True) or 'default-title'
        })

class Task(models.Model):
    PRIORITY_CHOICES = [
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
    ]
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='tasks')
    title = models.CharField(max_length=200)
    description = models.TextField()
    issue_url = models.URLField(blank=True, null=True)  # Link to GitHub issue
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='medium')
    difficulty = models.CharField(
        max_length=10,
        choices=[('easy', 'Easy'), ('medium', 'Medium'), ('hard', 'Hard')],
        default='medium',
    )
    assigned_to = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name='assigned_tasks',
        blank=True,
        limit_choices_to={'courses_profile__role': 'student'}
    )
    xp_reward = models.PositiveIntegerField(default=100)  # XP for task completion
    coins_reward = models.PositiveIntegerField(default=50)  # Coins for task completion
    created_at = models.DateTimeField(auto_now_add=True)
    due_date = models.DateTimeField(blank=True, null=True)
    completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(blank=True, null=True)

    @property
    def difficulty_xp_multiplier(self):
        return {'easy': 1, 'medium': 2, 'hard': 3}.get(self.difficulty, 2)

    def __str__(self):
        return f"{self.title} ({self.project.title})"
    def get_absolute_url(self):
        return reverse('projects:task_submissions', kwargs={
            'task_id': self.id,
            'task_title': slugify(clean_text(self.title), allow_unicode=True) or 'default-title'
        })

from django.db import models
from django.conf import settings
from django.db.models import Avg

class TaskSubmission(models.Model):
    task = models.ForeignKey('Task', on_delete=models.CASCADE, related_name='submissions')
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='task_submissions',
        limit_choices_to={'courses_profile__role': 'student'}
    )
    submission_url = models.URLField(blank=True, null=True)
    file_url = models.URLField(blank=True, null=True)
    description = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    approved = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=[
            ('submitted', 'Submitted'),
            ('accepted', 'Accepted'),
            ('changes_requested', 'Changes requested'),
        ],
        default='submitted',
    )
    feedback = models.TextField(blank=True, null=True)
    approved_at = models.DateTimeField(blank=True, null=True)
    is_distinguished = models.BooleanField(default=False)  # حقل التميز

    @property
    def is_open(self):
        return self.status == 'submitted'

    def __str__(self):
        return f"Submission by {self.student.username} for {self.task.title}"

    def average_rating(self):
        """حساب متوسط التقييم"""
        avg = self.ratings.aggregate(Avg('rating'))['rating__avg']
        return round(avg, 1) if avg else 0.0


class ProjectComment(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='project_comments')
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Comment by {self.user.username} on {self.project.title}"
    

class SubmissionComment(models.Model):
    submission = models.ForeignKey(TaskSubmission, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='submission_comments')
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Comment by {self.user.username} on {self.submission.task.title}"

class SubmissionRating(models.Model):
    submission = models.ForeignKey(TaskSubmission, on_delete=models.CASCADE, related_name='ratings')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='submission_ratings')
    rating = models.PositiveIntegerField(choices=[(i, str(i)) for i in range(1, 6)])  # تقييم من 1 إلى 5
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('submission', 'user')  # منع التقييم المتكرر من نفس المستخدم

    def __str__(self):
        return f"Rating {self.rating} by {self.user.username} for {self.submission.task.title}"
    
    
from django.db import models
from django.conf import settings  # استيراد settings لاستخدام AUTH_USER_MODEL


class CollaborationRoom(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='rooms')
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name='rooms', null=True, blank=True)
    title = models.CharField(max_length=200)
    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='created_rooms'
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL, 
        related_name='collaboration_rooms'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    
    def __str__(self):
        return self.title
    def get_absolute_url(self):
        return reverse('projects:room_detail', kwargs={
            'room_id': self.id,
            'room_title': slugify(clean_text(self.title), allow_unicode=True) or 'default-title'
        })

class RoomMessage(models.Model):
    room = models.ForeignKey(CollaborationRoom, on_delete=models.CASCADE, related_name='messages')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE
    )
    content = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Message by {self.user.username} in {self.room.title}"

class RoomFile(models.Model):
    room = models.ForeignKey(CollaborationRoom, on_delete=models.CASCADE, related_name='files')
    file_url = models.URLField(blank=True, null=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"File {self.file.name} in {self.room.title}"

class RoomTask(models.Model):
    room = models.ForeignKey(CollaborationRoom, on_delete=models.CASCADE, related_name='tasks')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True
    )
    status = models.CharField(
        max_length=20, 
        choices=[('todo', 'To Do'), ('in_progress', 'In Progress'), ('done', 'Done')],
        default='todo'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Task {self.title} in {self.room.title}"

class JoinRequest(models.Model):
    room = models.ForeignKey(CollaborationRoom, on_delete=models.CASCADE, related_name='join_requests')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    status = models.CharField(
        max_length=20,
        choices=[('pending', 'Pending'), ('accepted', 'Accepted'), ('rejected', 'Rejected')],
        default='pending'
    )
    is_invitation = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    
    def __str__(self):
        return f"{'Invitation' if self.is_invitation else 'Join request'} by {self.user.username} for {self.room.title}"


class ContributorCertificate(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='contributor_certificate')
    certificate_number = models.CharField(max_length=36, unique=True)
    verify_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    accepted_count = models.PositiveIntegerField(default=0)
    xp_total = models.PositiveIntegerField(default=0)
    issued_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Contributor certificate for {self.user.username}"


CONTRIBUTOR_THRESHOLD = 3


def maybe_issue_contributor_certificate(user):
    """Issues the contributor certificate once, when accepted submissions reach the threshold."""
    accepted = TaskSubmission.objects.filter(student=user, status='accepted')
    count = accepted.count()
    if count < CONTRIBUTOR_THRESHOLD:
        return None
    existing = ContributorCertificate.objects.filter(user=user).first()
    if existing is not None:
        return existing
    xp_total = sum(t.xp_reward for t in Task.objects.filter(submissions__in=accepted).distinct())
    number = 'CONTRIB-%s' % uuid.uuid4().hex[:8].upper()
    return ContributorCertificate.objects.create(
        user=user, certificate_number=number, accepted_count=count, xp_total=xp_total)


class GraduationProject(models.Model):
    STATUS_CHOICES = [
        ('forming', 'Forming'),
        ('active', 'Active'),
        ('submitted', 'Submitted'),
        ('completed', 'Completed'),
    ]
    MIN_MEMBERS = 3
    MAX_MEMBERS = 5

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    mentor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='mentored_graduation_projects')
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name='graduation_teams', blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='created_graduation_projects')
    deadline = models.DateTimeField()
    presentation_at = models.DateTimeField(null=True, blank=True)
    presentation_url = models.URLField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='forming')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title

    @property
    def team_size(self):
        return self.members.count()


    @property
    def is_full(self):
        return self.team_size >= self.MAX_MEMBERS

    @property
    def has_enough_members(self):
        return self.team_size >= self.MIN_MEMBERS

    @property
    def presentation_recorded(self):
        return self.presentation_at is not None
