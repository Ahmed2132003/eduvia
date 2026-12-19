"""Fills a LOCAL database with the data the round-2 manual pass needs.

Refuses to run unless DEBUG is on, so it can never touch the live site.
Idempotent: every row is looked up before it is created.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

DEFAULT_PASSWORD = 'EduviaDemo!2026'


def ensure(model, defaults=None, **lookup):
    """get-or-create that never uses force_insert.

    Course.save() re-saves when the row has a slug, and a force_insert save
    would insert the same pk twice, so get_or_create() cannot be used there.
    """
    try:
        return model.objects.get(**lookup), False
    except model.DoesNotExist:
        obj = model(**{**lookup, **(defaults or {})})
        obj.save()
        return obj, True


class Command(BaseCommand):
    help = 'ينشئ بيانات تجريبية لاختبار round 2 على قاعدة بيانات محلية فقط.'

    def add_arguments(self, parser):
        parser.add_argument('--password', default=DEFAULT_PASSWORD,
                            help='The password for every demo account.')
        parser.add_argument('--reset', action='store_true',
                            help='Delete the demo rows from an earlier run first.')

    @staticmethod
    def _reset(User):
        """Remove what an earlier run created, newest first."""
        from competitions.models import Certificate, Competition, Participant
        from courses.models import Course
        from groups.models import GroupLiveSession, TeacherGroup
        from payments.models import Invoice, Payment
        from projects.models import GraduationProject, Project
        from workshops.models import LiveSession

        demo_users = User.objects.filter(username__startswith='demo_')
        demo_payments = Payment.objects.filter(user__in=demo_users)
        Invoice.objects.filter(payment__in=demo_payments).delete()  # PROTECT on Invoice.payment
        demo_payments.delete()
        Certificate.objects.filter(user__in=demo_users).delete()
        Participant.objects.filter(user__in=demo_users).delete()
        Competition.objects.filter(title__startswith='Demo ').delete()
        GroupLiveSession.objects.filter(title__startswith='Demo ').delete()
        TeacherGroup.objects.filter(name='Demo Group').delete()
        LiveSession.objects.filter(title__startswith='Demo ').delete()
        GraduationProject.objects.filter(title__startswith='Demo ').delete()
        Project.objects.filter(title__startswith='Demo ').delete()
        Course.objects.filter(slug='demo-round2-course').delete()
        demo_users.delete()

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                'الأمر ده بيشتغل على قاعدة بيانات محلية بس، وDEBUG مقفول دلوقتي، '
                'فمش هينفذ أي حاجة.')

        from accounts.models import PayoutPolicy, Profile
        from competitions.models import Certificate, Competition, Participant
        from courses.models import Course, CourseEnrollment, UserProfile
        from groups.models import (
            CurriculumCategory, GroupCapacityPlan, GroupLiveSession,
            GroupMembership, GroupSubscription, TeacherGroup,
        )
        from payments.invoices import ensure_invoice
        from payments.models import Coupon, Payment, PaymentEvent
        from projects.models import (
            GraduationProject, Project, Task, TaskSubmission,
            maybe_issue_contributor_certificate,
        )
        from workshops.models import LiveSession

        User = get_user_model()
        password = options['password']
        now = timezone.now()

        if options['reset']:
            self._reset(User)

        def demo_user(username, role, full_name):
            account, created = ensure(
                User, {'email': '%s@example.com' % username, 'role': role},
                username=username)
            if created:
                account.set_password(password)
                account.save(update_fields=['password'])
            UserProfile.objects.update_or_create(
                user=account, defaults={'role': role})
            profile, _ = ensure(Profile, {}, user=account)
            if not profile.full_name:
                profile.full_name = full_name
                profile.save(update_fields=['full_name'])
            return account

        student = demo_user('demo_student', 'student', 'طالب تجريبي')
        student2 = demo_user('demo_student2', 'student', 'طالب تاني')
        instructor = demo_user('demo_teacher', 'instructor', 'مدرس تجريبي')

        # XP and coins so the profile, the navbar and the leaderboards are not empty
        Profile.objects.filter(user=student).update(xp=480, coins=300)
        Profile.objects.filter(user=student2).update(xp=120, coins=60)

        # a paid course owned by the instructor, with one enrollment
        course, _ = ensure(
            Course,
            {'title': 'Demo Round 2 Course',
             'description': 'كورس تجريبي لاختبار round 2.',
             'instructor': instructor.username,
             'instructor_user': instructor,
             'price': Decimal('500.00'),
             'category': 'programming'},
            slug='demo-round2-course')
        ensure(CourseEnrollment, {}, user=student, course=course)

        # paid invoices plus one refund inside this month, so payouts are non-zero
        def paid_payment(amount):
            payment, _ = ensure(
                Payment,
                {'status': Payment.Status.PAID},
                user=student2, amount=amount, purpose=Payment.Purpose.COURSE,
                object_id=str(course.id), provider='paymob')
            # Invoice.number is not set by the model: payments.invoices.ensure_invoice
            # is the only place that numbers an invoice (INV-000123), so it is reused here.
            ensure_invoice(payment)
            return payment

        first_payment = paid_payment(Decimal('500.00'))
        paid_payment(Decimal('250.00'))
        ensure(PaymentEvent,
               {'processed': True, 'payload': {'amount': '50.00'},
                'received_at': now - timedelta(days=1)},
               event_type='admin_refund', payment=first_payment)
        # a live 20% coupon, so the coupon box on a course page can be applied
        ensure(Coupon,
               {'kind': Coupon.Kind.PERCENT, 'value': Decimal('20.00'),
                'valid_from': now - timedelta(days=1),
                'valid_until': now + timedelta(days=30),
                'is_active': True, 'note': 'Round 2 demo coupon'},
               code='EDU20')
        PayoutPolicy.objects.update_or_create(
            pk=1, defaults={'commission_percent': Decimal('20')})

        # three open contribution tasks across the three difficulties
        project, _ = ensure(Project,
                            {'description': 'مشروع تجريبي.', 'instructor': instructor},
                            title='Demo Open Source Repo')
        for title, difficulty, xp, coins in (
                ('Demo task easy', 'easy', 60, 20),
                ('Demo task medium', 'medium', 120, 50),
                ('Demo task hard', 'hard', 300, 120)):
            ensure(Task,
                   {'description': 'مهمة تجريبية مفتوحة.', 'difficulty': difficulty,
                    'xp_reward': xp, 'coins_reward': coins},
                   project=project, title=title)

        # three accepted contributions, so the contributor certificate is issued
        for index, title in enumerate(
                ('Demo accepted one', 'Demo accepted two', 'Demo accepted three'),
                start=1):
            task, _ = ensure(Task,
                             {'description': 'مهمة مقبولة.',
                              'xp_reward': 100 * index, 'coins_reward': 40},
                             project=project, title=title)
            ensure(
                TaskSubmission,
                {'description': 'تم الحل.', 'status': 'accepted', 'approved': True,
                 'approved_at': now - timedelta(days=index)},
                task=task, student=student)
        maybe_issue_contributor_certificate(student)

        # graduation team with three members
        team, _ = ensure(GraduationProject,
                         {'description': 'فريق تجريبي.', 'mentor': instructor,
                          'created_by': student,
                          'deadline': now + timedelta(days=45)},
                         title='Demo Graduation Team')
        team.members.set([student, student2, instructor])

        # a workshop with a price and a seat count
        ensure(LiveSession,
               {'description': 'ورشة تجريبية بسعر ومقاعد.',
                'instructor': instructor,
                'start_time': now + timedelta(days=3),
                'end_time': now + timedelta(days=3, hours=2),
                'capacity': 12, 'price': Decimal('150.00'), 'is_active': True},
               title='Demo Workshop (paid seats)')

        # a live session scheduled inside a group
        category, _ = ensure(CurriculumCategory, {},
                             country='مصر', stage='ثانوي', grade='الصف الثالث')
        group, _ = ensure(TeacherGroup,
                          {'teacher': instructor, 'category': category,
                           'monthly_price': Decimal('300.00'),
                           'max_students': 20, 'is_active': True},
                          name='Demo Group')
        plan, _ = ensure(GroupCapacityPlan,
                         {'monthly_price': Decimal('300.00'), 'is_active': True},
                         max_students=20)
        if group.current_plan_id != plan.id:
            group.current_plan = plan
            group.save(update_fields=['current_plan'])
        ensure(GroupMembership, {}, group=group, student=student)
        # an active group subscription, so the group is not frozen
        ensure(GroupSubscription,
               {'start_date': now - timedelta(days=5),
                'end_date': now + timedelta(days=25),
                'status': 'active', 'amount_paid': Decimal('300.00')},
               group=group, plan=plan)
        ensure(GroupLiveSession,
               {'description': 'حصة لايف داخل جروب.',
                'host': instructor, 'status': 'scheduled',
                'scheduled_at': now + timedelta(days=2),
                'duration_minutes': 60, 'capacity': 20,
                'price': Decimal('0.00')},
               group=group, title='Demo Group Live')

        # a finished competition with ranked participants and certificates
        finished, _ = ensure(
            Competition,
            {'description': 'مسابقة خلصت.', 'instructor': instructor,
             'start_time': now - timedelta(days=7),
             'end_time': now + timedelta(days=1),
             'question_time_limit': 30},
            title='Demo Finished Competition')
        if finished.end_time > now:
            # Competition.save() deactivates a row whose end_time is already
            # past, so it is created running and then moved into the past.
            finished.end_time = now - timedelta(days=1)
            finished.is_active = True
            finished.save()
        for position, (account, xp) in enumerate(
                ((student, 300), (student2, 200)), start=1):
            ensure(Participant, {'total_xp': xp},
                                    user=account, competition=finished)
            ensure(Certificate,
                   {'certificate_number': 'DEMO-CERT-%d' % position},
                   user=account, competition=finished)

        # a competition that is still running
        ensure(Competition,
               {'description': 'مسابقة شغالة.', 'instructor': instructor,
                'start_time': now - timedelta(hours=2),
                'end_time': now + timedelta(days=5),
                'question_time_limit': 30},
               title='Demo Running Competition')

        self.stdout.write('')
        self.stdout.write('تم تجهيز البيانات التجريبية. الحسابات:')
        self.stdout.write('  طالب:            demo_student')
        self.stdout.write('  طالب تاني:       demo_student2')
        self.stdout.write('  مدرس:            demo_teacher')
        self.stdout.write('  كلمة السر للثلاثة: %s' % password)
        self.stdout.write('  الكورس المدفوع:   %s' % course.title)
        self.stdout.write('  المسابقة الخلصت:  %s' % finished.title)
        self.stdout.write('  كوبون الخصم:      EDU20 (-20%)')
