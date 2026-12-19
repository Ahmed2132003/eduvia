from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.text import slugify

from competitions.forms import CompetitionForm
from competitions.models import Competition, Participant
from courses.models import Course, CourseEnrollment
from payments.models import Payment

User = get_user_model()

PAID_UNCONFIGURED_CREATE = 'المسابقات المدفوعة مش متاحة دلوقتي: الدفع أونلاين لسه مش متفعل. اعملها مجانية أو جرّب بعدين.'
PAID_UNCONFIGURED_JOIN = 'المسابقة دي بمدخل مدفوع والدفع أونلاين لسه مش متفعل، فمش هينفع تنضم دلوقتي.'
COURSE_ONLY = 'المسابقة دي لطلبة الكورس بس.'


def make_user(name, role):
    return User.objects.create(username=name, email=f'{name}@example.com', role=role)


def make_course(owner, title='Course'):
    return Course.objects.create(
        title=title, instructor=owner.username, instructor_user=owner)


def make_competition(owner, **kw):
    now = timezone.now()
    defaults = dict(
        title='Open quiz', description='d', instructor=owner,
        start_time=now - timedelta(hours=1), end_time=now + timedelta(days=1),
        question_time_limit=30,
    )
    defaults.update(kw)
    return Competition.objects.create(**defaults)


def comp_url(name, competition):
    try:
        return reverse(f'competitions:{name}', kwargs={'competition_id': competition.id})
    except NoReverseMatch:
        return reverse(f'competitions:{name}', kwargs={
            'competition_id': competition.id,
            'competition_title': slugify(competition.title, allow_unicode=True),
        })


def grant_access(user, owner):
    """Enrol the user in a throwaway course so the competitions gate lets them in."""
    gateway = Course.objects.create(
        title=f'gateway-{user.username}', instructor=owner.username, instructor_user=owner)
    CourseEnrollment.objects.create(user=user, course=gateway)
    return gateway


def form_data(course=None, **extra):
    now = timezone.now()
    data = {
        'title': 'Course quiz',
        'description': 'd',
        'course': course.id if course else '',
        'entry_fee': '0',
        'prize_description': '',
        'start_time': (now + timedelta(days=1)).strftime('%Y-%m-%d %H:%M'),
        'end_time': (now + timedelta(days=2)).strftime('%Y-%m-%d %H:%M'),
        'question_time_limit': '30',
    }
    data.update(extra)
    return data


def messages_of(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


class CompetitionFormTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.other_teacher = make_user('other', 'instructor')

    def test_instructor_can_attach_own_course(self):
        course = make_course(self.teacher)
        form = CompetitionForm(form_data(course), user=self.teacher)
        self.assertTrue(form.is_valid(), form.errors)
        competition = form.save(commit=False)
        competition.instructor = self.teacher
        competition.save()
        self.assertEqual(Competition.objects.get().course, course)

    def test_other_instructors_course_is_rejected(self):
        foreign = make_course(self.other_teacher, 'Foreign')
        form = CompetitionForm(form_data(foreign), user=self.teacher)
        self.assertFalse(form.is_valid())
        self.assertIn('course', form.errors)

    def test_course_is_optional(self):
        form = CompetitionForm(form_data(None), user=self.teacher)
        self.assertTrue(form.is_valid(), form.errors)


class CreatePaidCompetitionTests(TestCase):
    def test_paid_competition_refused_when_xpay_unconfigured(self):
        teacher = make_user('teacher', 'instructor')
        self.client.force_login(teacher)
        with mock.patch('payments.xpay.is_configured', return_value=False):
            response = self.client.post(
                reverse('competitions:create_competition'), form_data(entry_fee='50'))
        self.assertEqual(response.status_code, 200)
        self.assertIn(PAID_UNCONFIGURED_CREATE, messages_of(response))
        self.assertFalse(Competition.objects.exists())

    def test_free_competition_created_when_xpay_unconfigured(self):
        teacher = make_user('teacher', 'instructor')
        self.client.force_login(teacher)
        with mock.patch('payments.xpay.is_configured', return_value=False):
            response = self.client.post(
                reverse('competitions:create_competition'), form_data(entry_fee='0'))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Competition.objects.exists())


class CompetitionListVisibilityTests(TestCase):
    def test_course_competition_visible_only_to_enrolled_students(self):
        teacher = make_user('teacher', 'instructor')
        course = make_course(teacher)
        make_competition(teacher, title='Course only quiz', course=course)
        enrolled = make_user('enrolled', 'student')
        outsider = make_user('outsider', 'student')
        grant_access(enrolled, teacher)
        grant_access(outsider, teacher)
        CourseEnrollment.objects.create(user=enrolled, course=course)
        url = reverse('competitions:competition_list')

        self.client.force_login(enrolled)
        self.assertContains(self.client.get(url), 'Course only quiz')

        self.client.force_login(outsider)
        self.assertNotContains(self.client.get(url), 'Course only quiz')

    def test_open_competition_stays_visible_to_everyone(self):
        teacher = make_user('teacher', 'instructor')
        make_competition(teacher, title='Everyone quiz')
        outsider = make_user('outsider', 'student')
        grant_access(outsider, teacher)
        self.client.force_login(outsider)
        self.assertContains(
            self.client.get(reverse('competitions:competition_list')), 'Everyone quiz')


class JoinCompetitionTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.student = make_user('student', 'student')
        grant_access(self.student, self.teacher)
        self.client.force_login(self.student)

    def join(self, competition):
        return self.client.post(comp_url('join_competition', competition))

    def test_paid_join_refused_when_xpay_unconfigured(self):
        competition = make_competition(self.teacher, entry_fee=Decimal('50.00'))
        with mock.patch('payments.xpay.is_configured', return_value=False):
            response = self.join(competition)
        self.assertFalse(Participant.objects.exists())
        self.assertFalse(Payment.objects.exists())
        self.assertIn(PAID_UNCONFIGURED_JOIN, messages_of(response))

    def test_paid_join_creates_payment_but_no_participant(self):
        competition = make_competition(self.teacher, entry_fee=Decimal('50.00'))
        payload = {
            'provider_order_id': 'ord-1',
            'payment_link': 'https://pay.example/checkout/1',
            'raw_response': {'id': 'ord-1'},
        }
        with mock.patch('payments.xpay.is_configured', return_value=True), \
                mock.patch('payments.xpay.create_payment', return_value=payload) as create:
            response = self.join(competition)
        payment = Payment.objects.get()
        self.assertEqual(payment.purpose, 'competition')
        self.assertEqual(payment.amount, Decimal('50.00'))
        self.assertEqual(payment.provider, 'xpay')
        self.assertEqual(payment.user, self.student)
        self.assertEqual(payment.object_id, str(competition.id))
        self.assertEqual(payment.provider_order_id, 'ord-1')
        self.assertFalse(Participant.objects.exists())
        self.assertRedirects(
            response, payload['payment_link'], fetch_redirect_response=False)
        create.assert_called_once()

    def test_paid_join_failed_payment_redirects_back(self):
        competition = make_competition(self.teacher, entry_fee=Decimal('50.00'))
        from payments.xpay import XPayError
        with mock.patch('payments.xpay.is_configured', return_value=True), \
                mock.patch('payments.xpay.create_payment', side_effect=XPayError('x', 'y')):
            response = self.join(competition)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Payment.objects.get().status, 'failed')
        self.assertFalse(Participant.objects.exists())

    def test_course_competition_refuses_unenrolled_student(self):
        course = make_course(self.teacher)
        competition = make_competition(self.teacher, course=course)
        response = self.join(competition)
        self.assertFalse(Participant.objects.exists())
        self.assertIn(COURSE_ONLY, messages_of(response))

    def test_course_competition_accepts_enrolled_student(self):
        course = make_course(self.teacher)
        competition = make_competition(self.teacher, course=course)
        CourseEnrollment.objects.create(user=self.student, course=course)
        self.join(competition)
        self.assertTrue(
            Participant.objects.filter(user=self.student, competition=competition).exists())

    def test_free_join_still_creates_participant(self):
        competition = make_competition(self.teacher)
        self.join(competition)
        self.assertTrue(
            Participant.objects.filter(user=self.student, competition=competition).exists())


class PaidCompetitionFulfilmentTests(TestCase):
    def test_successful_payment_creates_participant(self):
        from payments.views import fulfill_payment
        teacher = make_user('teacher', 'instructor')
        student = make_user('student', 'student')
        competition = make_competition(teacher, entry_fee=Decimal('50.00'))
        payment = Payment.objects.create(
            user=student, amount=Decimal('50.00'),
            purpose=Payment.Purpose.COMPETITION,
            object_id=str(competition.id), provider='xpay',
        )
        self.assertTrue(fulfill_payment(payment))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertTrue(
            Participant.objects.filter(user=student, competition=competition).exists())
