"""E37 — become_mentor مابيكتبش الدور، ومابيسرقش صلاحية من الطالب.

الخلفية: become_mentor كان بيكتب courses.UserProfile.role = 'instructor'
لمجرد إن حد فتح اللينك. الحقل ده deprecated بعد E37، والكتابة فيه مابتديش
أي وصول (الوصول بيقرا User.role و is_staff)، لكنها بتغيّر بوابة
projects/views.py:202 اللي بتشرط role == 'student' للانضمام لمهمة.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from courses.models import Course, CourseEnrollment, UserProfile
from projects.models import Project, Task

User = get_user_model()


class BecomeMentorWritesNothingTests(TestCase):
    def setUp(self):
        self.instructor = User.objects.create_user(
            username='mentor-instructor', password='pass12345', role='instructor'
        )
        self.student = User.objects.create_user(
            username='mentor-student', password='pass12345'
        )
        self.course = Course.objects.create(
            title='Course', description='d', instructor='mentor-instructor',
            instructor_user=self.instructor, price=0,
        )
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        self.project = Project.objects.create(
            title='Project', description='d', instructor=self.instructor
        )
        self.task = Task.objects.create(
            project=self.project, title='Task', description='d'
        )

    def _roles(self, user):
        """القراءة من الداتابيز مباشرة: العلاقة المتخزنة على الأوبجكت بتفضل قديمة."""
        return (
            User.objects.get(pk=user.pk).role,
            UserProfile.objects.get(user_id=user.pk).role,
        )

    def test_a_student_cannot_reach_become_mentor_and_keeps_their_role(self):
        """الطالب العادي مالوش وصول للمنتور شيب، والـ URL مابيغيّرش دوره."""
        self.client.force_login(self.student)
        response = self.client.get(reverse('mentorship:become_mentor'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('home'))
        self.assertEqual(self._roles(self.student), ('student', 'student'))

    def test_a_staff_user_reaching_become_mentor_does_not_write_the_role(self):
        """حتى اللي بيعدّي فحص الوصول: الـ view مابتكتبش الدور خلاص."""
        staff = User.objects.create_user(
            username='mentor-staff', password='pass12345', is_staff=True
        )
        self.client.force_login(staff)
        response = self.client.get(reverse('mentorship:become_mentor'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('mentorship:mentor_dashboard'))
        self.assertEqual(self._roles(staff), ('student', 'student'))

    def test_a_student_can_still_join_a_project_task_after_visiting_it(self):
        """لو الدور اتغيّر، join_task بيرفض الطالب. لازم يفضل قادر ينضم."""
        self.client.force_login(self.student)
        self.client.get(reverse('mentorship:become_mentor'))

        response = self.client.post(
            reverse('projects:join_task', args=[self.task.id, 'task'])
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn(self.student, self.task.assigned_to.all())
        self.assertFalse(self.student.is_staff)
        self.assertFalse(self.student.is_superuser)
