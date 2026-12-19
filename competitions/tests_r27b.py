import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitions import views as comp_views
from competitions.models import Certificate, Competition, Participant
from competitions.prizes import award_competition_prize
from competitions.tasks import close_finished_competitions
from courses.models import Course
from courses.views_certificates import certificate_student_name
from payments.models import Coupon, CouponRedemption, Payment
from payments.views import _resolve_coupon

User = get_user_model()


def make_user(name, role='student'):
    return User.objects.create(username=name, email=f'{name}@example.com', role=role)


def make_finished_competition(teacher, title='Quiz R27b'):
    # Competition.save() deactivates a row created with a past end_time, so create it
    # live and then move its end into the past, the way a round actually finishes.
    now = timezone.now()
    competition = Competition.objects.create(
        title=title, description='d', instructor=teacher,
        start_time=now - timedelta(days=1), end_time=now + timedelta(days=1),
        question_time_limit=60,
    )
    Competition.objects.filter(pk=competition.pk).update(
        start_time=now - timedelta(days=3), end_time=now - timedelta(days=1), is_active=True,
    )
    competition.refresh_from_db()
    return competition


def add_participants(competition, count=4):
    users = [make_user(f'p{i}') for i in range(count)]
    for user, xp in zip(users, (400, 300, 200, 100, 50)):
        Participant.objects.create(user=user, competition=competition, total_xp=xp)
    return users


def make_coupon(**kw):
    defaults = dict(code=f'T-{uuid.uuid4().hex[:6].upper()}', kind=Coupon.Kind.PERCENT, value=Decimal('20'))
    defaults.update(kw)
    return Coupon.objects.create(**defaults)


class CertificateVerificationTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.competition = make_finished_competition(self.teacher)
        self.users = add_participants(self.competition)

    def download_url(self):
        return reverse('competitions:download_certificate', kwargs={
            'competition_id': self.competition.id,
            'competition_title': comp_views.clean_text(self.competition.title),
        })

    def test_top_three_gets_certificate_and_verification_page(self):
        winner = self.users[1]  # rank 2
        self.client.force_login(winner)

        response = self.client.get(self.download_url())
        self.assertEqual(response.status_code, 200)
        certificate = Certificate.objects.get(user=winner, competition=self.competition)
        self.assertIsNotNone(certificate.verify_token)

        self.client.logout()  # the page is public
        page = self.client.get(reverse(
            'competitions:verify_competition_certificate', kwargs={'token': certificate.verify_token}))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, certificate_student_name(winner))
        self.assertContains(page, self.competition.title)
        self.assertContains(page, '<bdi dir="ltr">2</bdi>')
        self.assertContains(page, certificate.certificate_number)
        self.assertEqual(page['X-Robots-Tag'], 'noindex')

    def test_unknown_token_is_404(self):
        response = self.client.get(reverse(
            'competitions:verify_competition_certificate', kwargs={'token': uuid.uuid4()}))
        self.assertEqual(response.status_code, 404)

    def test_fourth_place_cannot_download(self):
        self.client.force_login(self.users[3])
        response = self.client.get(self.download_url())
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Certificate.objects.filter(competition=self.competition).exists())

    def test_leaderboard_shows_verification_link_for_top_three(self):
        viewer = self.users[0]
        certificate = Certificate.objects.create(
            user=viewer, competition=self.competition, certificate_number=str(uuid.uuid4()))
        self.client.force_login(viewer)
        url = reverse('competitions:leaderboard', kwargs={

            'competition_id': self.competition.id,
            'competition_title': comp_views.clean_text(self.competition.title),
        })
        response = self.client.get(url, follow=True)
        self.assertEqual(response.status_code, 200)
        verify_path = reverse(
            'competitions:verify_competition_certificate', kwargs={'token': certificate.verify_token})
        self.assertContains(response, verify_path)


class CouponModelTests(TestCase):
    def test_percent_discount(self):
        self.assertEqual(make_coupon(value=Decimal('20')).discount_for(Decimal('100')), Decimal('20.00'))

    def test_percent_never_below_zero(self):
        self.assertEqual(make_coupon(value=Decimal('150')).discount_for(Decimal('100')), Decimal('100.00'))

    def test_amount_discount_and_cap(self):
        coupon = make_coupon(kind=Coupon.Kind.AMOUNT, value=Decimal('30'))
        self.assertEqual(coupon.discount_for(Decimal('100')), Decimal('30.00'))
        big = make_coupon(kind=Coupon.Kind.AMOUNT, value=Decimal('500'))
        self.assertEqual(big.discount_for(Decimal('100')), Decimal('100.00'))

    def test_min_amount_gives_nothing(self):
        coupon = make_coupon(min_amount=Decimal('200'))
        self.assertEqual(coupon.discount_for(Decimal('100')), Decimal('0.00'))
        _c, discount, error = _resolve_coupon(coupon.code, Decimal('100'), None)
        self.assertEqual(discount, 0)
        self.assertIn('جنيه', error)

    def test_error_messages(self):
        user = None

        _c, _d, error = _resolve_coupon('NOPE', Decimal('100'), user)
        self.assertEqual(error, 'كود الخصم مش صحيح.')
        expired = make_coupon(valid_until=timezone.now() - timedelta(days=1))
        self.assertEqual(_resolve_coupon(expired.code, Decimal('100'), user)[2], 'كود الخصم منتهي أو غير مفعّل.')
        inactive = make_coupon(is_active=False)
        self.assertEqual(_resolve_coupon(inactive.code, Decimal('100'), user)[2], 'كود الخصم منتهي أو غير مفعّل.')
        used = make_coupon(max_uses=1, uses_count=1)
        self.assertEqual(_resolve_coupon(used.code, Decimal('100'), user)[2], 'كود الخصم استُخدم بالكامل.')

    def test_valid_code_resolves_case_insensitively(self):
        coupon = make_coupon(code='SAVE20')
        found, discount, error = _resolve_coupon(' save20 ', Decimal('100'), None)
        self.assertEqual(found, coupon)
        self.assertEqual(discount, Decimal('20.00'))
        self.assertIsNone(error)


class CouponCheckoutTests(TestCase):
    def setUp(self):
        patcher = mock.patch('payments.views.paymob')
        self.paymob = patcher.start()
        self.addCleanup(patcher.stop)
        self.paymob.amount_to_cents.side_effect = lambda a: int(Decimal(a) * 100)
        # The view may choke on the mocked gateway replies; the DB state is what we assert
        self.client.raise_request_exception = False
        self.student = make_user('buyer')
        self.course = Course.objects.create(title='Paid course', instructor='teacher', price=Decimal('200.00'))
        self.client.force_login(self.student)
        self.url = reverse('payments:start_course_payment', kwargs={'course_id': self.course.id})

    def payment(self):
        return Payment.objects.get(user=self.student, object_id=str(self.course.id))


    def test_valid_coupon_charges_discounted_amount(self):
        coupon = make_coupon(code='SAVE20', value=Decimal('20'))
        self.client.get(self.url, {'coupon': 'SAVE20'})
        payment = self.payment()
        self.assertEqual(payment.amount, Decimal('160.00'))
        redemption = CouponRedemption.objects.get()
        self.assertEqual(redemption.payment, payment)
        self.assertEqual(redemption.amount_before, Decimal('200.00'))
        self.assertEqual(redemption.amount_after, Decimal('160.00'))
        coupon.refresh_from_db()
        self.assertEqual(coupon.uses_count, 1)

    def test_bad_code_charges_full_price_with_error(self):
        response = self.client.get(self.url, {'coupon': 'BOGUS'})
        self.assertEqual(self.payment().amount, Decimal('200.00'))
        self.assertFalse(CouponRedemption.objects.exists())
        self.assertIn('كود الخصم مش صحيح.', [m.message for m in get_messages(response.wsgi_request)])

    def test_exhausted_code_is_not_applied(self):
        make_coupon(code='ONCE', max_uses=1, uses_count=1)
        self.client.get(self.url, {'coupon': 'ONCE'})
        self.assertEqual(self.payment().amount, Decimal('200.00'))
        self.assertFalse(CouponRedemption.objects.exists())


class CompetitionPrizeTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.competition = make_finished_competition(self.teacher)
        self.users = add_participants(self.competition)
        for target in ('competitions.tasks.notify_many', 'competitions.prizes.safe_notify'):

            patcher = mock.patch(target)
            mocked = patcher.start()
            self.addCleanup(patcher.stop)
            if target.endswith('safe_notify'):
                self.safe_notify = mocked

    def coupons_for(self, user):
        return Coupon.objects.filter(note__contains=f'[prize c{self.competition.pk} u{user.pk}]')

    def test_close_gives_top_three_their_codes(self):
        self.assertEqual(close_finished_competitions(), 1)
        for user, percent in zip(self.users[:3], (20, 15, 10)):
            coupon = self.coupons_for(user).get()
            self.assertEqual(coupon.kind, Coupon.Kind.PERCENT)
            self.assertEqual(coupon.value, Decimal(percent))
            self.assertEqual(coupon.max_uses, 1)
            self.assertTrue(coupon.code.startswith('WIN-'))
            self.assertEqual(len(coupon.code), 12)
            self.assertTrue(coupon.is_valid_now)
            self.assertGreater(coupon.valid_until, timezone.now() + timedelta(days=29))
        self.assertFalse(self.coupons_for(self.users[3]).exists())
        self.assertEqual(Coupon.objects.count(), 3)

    def test_each_code_is_usable_once(self):
        award_competition_prize(self.competition)
        coupon = self.coupons_for(self.users[0]).get()
        coupon.uses_count = 1
        coupon.save()
        self.assertFalse(coupon.is_valid_now)

    def test_winners_are_notified_with_code(self):
        close_finished_competitions()

        self.assertEqual(self.safe_notify.call_count, 3)
        notified = [call.args[0] for call in self.safe_notify.call_args_list]
        self.assertEqual(notified, self.users[:3])
        first_call = self.safe_notify.call_args_list[0]
        code = self.coupons_for(self.users[0]).get().code
        self.assertIn(code, first_call.args[3])
        self.assertIn('20%', first_call.args[2])

    def test_second_award_creates_no_duplicates(self):
        close_finished_competitions()
        self.assertEqual(award_competition_prize(self.competition), [])
        self.assertEqual(close_finished_competitions(), 0)
        self.assertEqual(Coupon.objects.count(), 3)
        self.assertEqual(self.safe_notify.call_count, 3)