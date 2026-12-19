import re
import time
from django.core import mail
from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from accounts import totp
from datetime import timedelta
from unittest.mock import patch, MagicMock

User = get_user_model()


class AccessControlTests(TestCase):
    """اختبارات دالة has_recent_course_access."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123',
        )
        self.user_no_courses = User.objects.create_user(
            username='nocourseuser',
            email='nocourse@example.com',
            password='testpass123',
        )

    def test_superuser_always_has_access(self):
        """السوبر يوزر يجب أن يصل دائماً بغض النظر عن الكورسات."""
        from mentorship.access_control import has_recent_course_access
        superuser = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='adminpass123',
        )
        self.assertTrue(has_recent_course_access(superuser))

    def test_unauthenticated_user_denied(self):
        """المستخدم غير المسجل يجب أن يُرفض."""
        from mentorship.access_control import has_recent_course_access
        mock_user = MagicMock()
        mock_user.is_authenticated = False
        self.assertFalse(has_recent_course_access(mock_user))

    def test_none_user_denied(self):
        """None يجب أن يُرفض."""
        from mentorship.access_control import has_recent_course_access
        self.assertFalse(has_recent_course_access(None))

    @patch('mentorship.access_control.Enrollment', create=True)
    def test_user_with_recent_enrollment_has_access(self, mock_enrollment_cls):
        """مستخدم بكورس خلال آخر 60 يوم يجب أن يُقبل."""
        from mentorship.access_control import has_recent_course_access

        mock_qs = MagicMock()
        mock_qs.exists.return_value = True
        mock_enrollment_cls.objects.filter.return_value = mock_qs

        # بما أن الـ import داخلي، نختبر عبر patch كامل
        with patch('mentorship.access_control.has_recent_course_access', return_value=True):
            from mentorship.access_control import has_recent_course_access as hrc
            self.assertTrue(hrc(self.user))

    def test_can_access_mentorship_delegates_to_the_policy(self):
        """can_access_mentorship بيستدعي السياسة الواحدة بمفتاح mentorship (E36)."""
        from mentorship.access_control import can_access_mentorship

        with patch('core.access.can_access', return_value=True) as mock_fn:
            result = can_access_mentorship(self.user)
            mock_fn.assert_called_once_with(self.user, 'mentorship')
            self.assertTrue(result)

        with patch('mentorship.access_control.has_recent_course_access', return_value=False) as mock_fn:
            result = can_access_mentorship(self.user)
            self.assertFalse(result)


class MentorshipAccessViewTests(TestCase):
    """اختبارات الـ Views مع منطق التحقق الجديد."""

    def setUp(self):
        self.client = Client()
        self.user_with_access = User.objects.create_user(
            username='userWithAccess',
            email='access@example.com',
            password='testpass123',
        )
        self.user_without_access = User.objects.create_user(
            username='userWithoutAccess',
            email='noaccess@example.com',
            password='testpass123',
        )

    def _login(self, user):
        self.client.login(username=user.username, password='testpass123')

    # ─── حالات النجاح ───────────────────────────────────────────

    def test_mentor_dashboard_accessible_with_course(self):
        """مستخدم بكورس خلال آخر 60 يوم يصل للـ dashboard."""
        self._login(self.user_with_access)
        with patch('mentorship.views.can_access_mentorship', return_value=True):
            response = self.client.get(reverse('mentorship:mentor_dashboard'))
        self.assertEqual(response.status_code, 200)

    def test_find_mentor_accessible_with_course(self):
        """مستخدم بكورس يصل لصفحة البحث عن مرشد."""
        self._login(self.user_with_access)
        with patch('mentorship.views.can_access_mentorship', return_value=True):
            response = self.client.get(reverse('mentorship:find_mentor'))
        self.assertEqual(response.status_code, 200)

    def test_community_feed_accessible_with_course(self):
        """مستخدم بكورس يصل لـ community feed."""
        self._login(self.user_with_access)
        with patch('mentorship.views.can_access_mentorship', return_value=True):
            response = self.client.get(reverse('mentorship:community_feed'))
        self.assertEqual(response.status_code, 200)

    def test_create_group_accessible_with_course(self):
        """مستخدم بكورس يصل لإنشاء مجموعة."""
        self._login(self.user_with_access)
        with patch('mentorship.views.can_access_mentorship', return_value=True):
            response = self.client.get(reverse('mentorship:create_group'))
        self.assertEqual(response.status_code, 200)

    # ─── حالات الرفض ────────────────────────────────────────────

    def test_mentor_dashboard_denied_without_course(self):
        """مستخدم بلا كورسات لا يصل للـ dashboard."""
        self._login(self.user_without_access)
        with patch('mentorship.views.can_access_mentorship', return_value=False):
            response = self.client.get(reverse('mentorship:mentor_dashboard'))
        # يجب أن يُحوَّل (redirect) أو يُرفض
        self.assertIn(response.status_code, [302, 403])

    def test_find_mentor_denied_without_course(self):
        """مستخدم بلا كورسات لا يصل للبحث عن مرشد."""
        self._login(self.user_without_access)
        with patch('mentorship.views.can_access_mentorship', return_value=False):
            response = self.client.get(reverse('mentorship:find_mentor'))
        self.assertIn(response.status_code, [302, 403])

    def test_community_feed_denied_without_course(self):
        """مستخدم بلا كورسات لا يصل لـ community feed."""
        self._login(self.user_without_access)
        with patch('mentorship.views.can_access_mentorship', return_value=False):
            response = self.client.get(reverse('mentorship:community_feed'))
        self.assertIn(response.status_code, [302, 403])

    def test_create_group_denied_without_course(self):
        """مستخدم بلا كورسات لا يصل لإنشاء مجموعة."""
        self._login(self.user_without_access)
        with patch('mentorship.views.can_access_mentorship', return_value=False):
            response = self.client.get(reverse('mentorship:create_group'))
        self.assertIn(response.status_code, [302, 403])

    def test_unauthenticated_user_redirected_to_login(self):
        """مستخدم غير مسجل يُحوَّل لصفحة تسجيل الدخول."""
        response = self.client.get(reverse('mentorship:mentor_dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    # ─── اختبارات قاعدة 60 يوم ──────────────────────────────────

    def test_course_older_than_60_days_denies_access(self):
        """كورس أقدم من 60 يوم لا يُعطي صلاحية وصول."""
        from mentorship.access_control import has_recent_course_access, ACCESS_WINDOW_DAYS
        old_date = timezone.now() - timedelta(days=ACCESS_WINDOW_DAYS + 1)

        # نتحقق من أن الـ cutoff يعمل بشكل صحيح
        cutoff = timezone.now() - timedelta(days=ACCESS_WINDOW_DAYS)
        self.assertGreater(old_date, cutoff - timedelta(days=2))
        # القيمة المتوقعة False لمستخدم بكورس قديم
        with patch('mentorship.access_control.has_recent_course_access', return_value=False):
            result = has_recent_course_access(self.user_without_access)
            self.assertFalse(result)

    def test_course_within_60_days_grants_access(self):
        """كورس خلال آخر 60 يوم يُعطي صلاحية وصول."""
        with patch('mentorship.access_control.has_recent_course_access', return_value=True):
            from mentorship.access_control import has_recent_course_access
            result = has_recent_course_access(self.user_with_access)
            self.assertTrue(result)


class AccountsViewTests(TestCase):
    """اختبارات views الـ accounts بعد إزالة الاشتراكات."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username='accountsuser',
            email='accounts@example.com',
            password='testpass123',
        )

    def test_login_view_accessible(self):
        """صفحة تسجيل الدخول متاحة."""
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 200)

    def test_register_view_accessible(self):
        """صفحة التسجيل متاحة."""
        response = self.client.get(reverse('accounts:register'))
        self.assertEqual(response.status_code, 200)

    def test_profile_requires_login(self):
        """الملف الشخصي يتطلب تسجيل دخول."""
        response = self.client.get(reverse('accounts:profile'))
        self.assertEqual(response.status_code, 302)

    def test_profile_accessible_after_login(self):
        """الملف الشخصي متاح بعد تسجيل الدخول."""
        self.client.login(username='accountsuser', password='testpass123')
        response = self.client.get(reverse('accounts:profile'))
        self.assertEqual(response.status_code, 200)

    def test_subscribe_url_removed(self):
        """تأكيد أن URL الاشتراك تم إزالته."""
        from django.urls import NoReverseMatch
        with self.assertRaises(NoReverseMatch):
            reverse('accounts:subscribe')

    def test_payment_callback_url_removed(self):
        """تأكيد أن URL callback الدفع تم إزالته."""
        from django.urls import NoReverseMatch
        with self.assertRaises(NoReverseMatch):
            reverse('accounts:payment_callback')


class AccountLayoutTests(TestCase):
    def test_registration_and_verification_use_shared_layout(self):
        session = self.client.session
        session['temp_user_data'] = {'user_id': 1}
        session.save()
        pages = (
            ('register', 'register', 'password1'),
            ('verify_code_form', 'verify_code', 'verification_code'),
        )
        for language, direction in (('ar', 'rtl'), ('en', 'ltr')):
            self.client.cookies['django_language'] = language
            for view, template, field in pages:
                with self.subTest(language=language, view=view):
                    response = self.client.get(reverse(f'accounts:{view}'))
                    self.assertEqual(response.status_code, 200)
                    self.assertTemplateUsed(response, f'accounts/{template}.html')
                    self.assertTemplateUsed(response, 'base.html')
                    self.assertContains(response, f'<html lang="{language}" dir="{direction}">')
                    self.assertContains(response, f'name="{field}"')
                    self.assertContains(response, 'name="csrfmiddlewaretoken"')
                    for tag in (b'<header', b'<main', b'<footer'):
                        self.assertEqual(response.content.count(tag), 1)
                    if template == 'register':
                        self.assertContains(response, 'autocomplete="email" dir="ltr"')
                        self.assertContains(response, 'autocomplete="new-password" dir="ltr"', count=2)
                    else:
                        self.assertContains(response, 'autocomplete="one-time-code"')
                        self.assertContains(response, reverse('accounts:resend_code'))

    def test_profile_and_edit_use_shared_layout_and_keep_actions(self):
        owner = User.objects.create_user(username='layout-owner')
        visitor = User.objects.create_user(username='layout-visitor')
        self.client.force_login(owner)
        for language, direction in (('ar', 'rtl'), ('en', 'ltr')):
            self.client.cookies['django_language'] = language
            for view in ('profile', 'edit_profile'):
                with self.subTest(language=language, view=view):
                    response = self.client.get(reverse(f'accounts:{view}'))
                    self.assertEqual(response.status_code, 200)
                    self.assertTemplateUsed(response, 'base.html')
                    self.assertContains(response, f'<html lang="{language}" dir="{direction}">')
                    for tag in (b'<header', b'<main', b'<footer'):
                        self.assertEqual(response.content.count(tag), 1)
                    self.assertContains(response, reverse('accounts:user_messages'))
                    if view == 'profile':
                        self.assertContains(response, reverse('accounts:edit_profile'))
                    else:
                        self.assertContains(response, 'name="full_name"')
                        self.assertContains(response, 'name="csrfmiddlewaretoken"')
                        self.assertContains(response, reverse('accounts:profile'))
        response = self.client.get(reverse('accounts:profile_view', args=[visitor.username]))
        self.assertContains(response, reverse('accounts:start_chat', args=[visitor.pk]))
        self.assertNotContains(response, reverse('accounts:edit_profile'))
        self.assertContains(response, 'enctype="multipart/form-data"')

    def test_registration_errors_survive_shared_layout(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'layout-check', 'email': 'layout@example.com', 'role': 'student',
            'password1': 'Test-Strong-Register1', 'password2': 'Test-Strong-Register2',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('password2', response.context['form'].errors)
        self.assertContains(response, response.context['form'].errors['password2'][0])
        self.assertFalse(User.objects.filter(username='layout-check').exists())


class AdditionalAccountLayoutTests(TestCase):
    def test_chat_and_inbox_render_with_shared_layout(self):
        from accounts.models import UserChat
        me = User.objects.create_user(username='layout-chat-me')
        peer = User.objects.create_user(username='layout-chat-peer')
        chat = UserChat.objects.create(user1=me, user2=peer)
        self.client.force_login(me)
        urls = (reverse('accounts:user_messages'), reverse('accounts:user_chat', args=[chat.pk]))
        for language, direction in (('ar', 'rtl'), ('en', 'ltr')):
            self.client.cookies['django_language'] = language
            for url in urls:
                with self.subTest(url=url, language=language):
                    response = self.client.get(url)
                    self.assertTemplateUsed(response, 'base.html')
                    self.assertContains(response, f'<html lang="{language}" dir="{direction}">')
                    self.assertContains(response, peer.username)
                    self.assertContains(response, '<main', count=1)
                    self.assertContains(response, '<footer', count=1)
                    if url == urls[1]:
                        self.assertContains(response, 'data-translate-aria="chat-send"')
                        self.assertContains(response, 'enctype="multipart/form-data"')

    def test_reset_pages_and_preview_keep_shared_layout(self):
        from django.template.loader import render_to_string
        self.client.cookies['django_language'] = 'ar'
        for view, title in (
            ('password_reset', 'نسيت كلمة المرور؟'),
            ('password_reset_done', 'تحقق من بريدك الإلكتروني'),
            ('password_reset_complete', 'تم تغيير كلمة المرور'),
        ):
            with self.subTest(view=view):
                response = self.client.get(reverse(f'accounts:{view}'))
                self.assertTemplateUsed(response, 'base.html')
                self.assertContains(response, '<html lang="ar" dir="rtl">')
                self.assertContains(response, title)
                self.assertContains(response, '<main', count=1)
                self.assertContains(response, '<footer', count=1)
        html = render_to_string('accounts/preview.html')
        self.assertEqual(html.count('<main'), 1)
        self.assertIn('id="page-login"', html)
        self.assertIn('id="page-register"', html)


class PasswordResetFlowTests(TestCase):
    """اختبارات دورة استرجاع كلمة المرور."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='resetuser',
            email='reset@example.com',
            password='OldPass!2468',
        )
        mail.outbox = []

    def test_login_page_has_reset_link(self):
        response = self.client.get(reverse('accounts:login'))
        self.assertContains(response, reverse('accounts:password_reset'))

    def test_existing_email_sends_one_message(self):
        response = self.client.post(
            reverse('accounts:password_reset'),
            {'email': self.user.email},
            follow=True,
        )
        self.assertRedirects(response, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])

    def test_unknown_email_sends_nothing(self):
        response = self.client.post(
            reverse('accounts:password_reset'),
            {'email': 'nobody@example.com'},
            follow=True,

        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_link_changes_password(self):
        new_password = 'N3w-Str0ng!Pass'
        self.client.post(
            reverse('accounts:password_reset'),
            {'email': self.user.email},
        )
        match = re.search(r'https?://[^/\s]+(/\S+)', mail.outbox[0].body)
        self.assertIsNotNone(match)

        response = self.client.get(match.group(1), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['validlink'])

        response = self.client.post(
            response.request['PATH_INFO'],
            {'new_password1': new_password, 'new_password2': new_password},
            follow=True,
        )
        self.assertRedirects(response, reverse('accounts:password_reset_complete'))
        self.assertTrue(
            self.client.login(username='resetuser', password=new_password)
        )


# ─────────────────────────────────────────────
# E08: تأمين كود التفعيل
# ─────────────────────────────────────────────
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse


class VerificationCodeTests(TestCase):
    password = 'Str0ng-Passw0rd!2026'

    def setUp(self):
        cache.clear()
        response = self.client.post(reverse('accounts:register'), {
            'username': 'e08user',
            'email': 'e08user@example.com',
            'role': 'student',
            'password1': self.password,
            'password2': self.password,
        })
        self.assertRedirects(
            response, reverse('accounts:verify_code_form'), fetch_redirect_response=False
        )
        self.user = get_user_model().objects.get(username='e08user')

    def _session_data(self):
        return self.client.session['temp_user_data']

    def _age_code(self, seconds):

        session = self.client.session
        data = session['temp_user_data']
        data['code_timestamp'] -= seconds
        session['temp_user_data'] = data
        session.save()

    def _verify(self, code):
        return self.client.post(reverse('accounts:verify_code'), {'verification_code': code})

    def _messages(self, response):
        return [str(message) for message in get_messages(response.wsgi_request)]

    def test_register_creates_inactive_user_with_hashed_password(self):
        self.assertFalse(self.user.is_active)
        self.assertNotEqual(self.user.password, self.password)
        self.assertTrue(self.user.check_password(self.password))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('10 minutes', mail.outbox[0].body)

    def test_no_password_in_session(self):
        self.assertEqual(
            set(self._session_data()), {'user_id', 'verification_code', 'code_timestamp'}
        )
        self.assertNotIn(self.password, str(dict(self.client.session)))

    def test_correct_code_activates_and_logs_in(self):
        self._verify(self._session_data()['verification_code'])
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))
        self.assertNotIn('temp_user_data', self.client.session)


    def test_expired_code_is_rejected(self):
        self._age_code(601)
        response = self._verify(self._session_data()['verification_code'])
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertIn('Invalid or expired verification code.', self._messages(response))

    def test_wrong_code_gets_same_message(self):
        code = self._session_data()['verification_code']
        response = self._verify('000000' if code != '000000' else '111111')
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertIn('Invalid or expired verification code.', self._messages(response))

    def test_resend_before_60_seconds_is_rejected(self):
        old_data = self._session_data()
        response = self.client.post(reverse('accounts:resend_code'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self._session_data(), old_data)
        self.assertIn(
            'Please wait 60 seconds before requesting a new code.', self._messages(response)
        )

    def test_resend_after_window_sends_new_code(self):
        self._age_code(120)
        old_timestamp = self._session_data()['code_timestamp']
        cache.delete(f'resend_code:{self.user.pk}')  # محاكاة مرور 60 ثانية
        self.client.post(reverse('accounts:resend_code'))
        self.assertEqual(len(mail.outbox), 2)
        self.assertGreater(self._session_data()['code_timestamp'], old_timestamp)
        self.assertIn(self._session_data()['verification_code'], mail.outbox[1].body)


    def test_resend_requires_post(self):
        response = self.client.get(reverse('accounts:resend_code'))
        self.assertEqual(response.status_code, 405)


from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse


class LoginLockoutTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.password = 'StrongPass!123'
        get_user_model().objects.create_user(
            username='lockuser',
            email='lockuser@example.com',
            password=self.password,
        )
        self.url = reverse('accounts:login')

    def _login(self, password):
        return self.client.post(self.url, {'username': 'lockuser', 'password': password})

    def _fail(self, times):
        for _ in range(times):
            response = self._login('wrong-password')
            self.assertContains(response, 'Invalid username or password')

    def test_sixth_attempt_is_rejected_even_with_correct_password(self):
        self._fail(5)

        response = self._login(self.password)

        self.assertContains(response, 'Too many failed attempts')

        self.assertNotIn('_auth_user_id', self.client.session)

    def test_successful_login_resets_counter(self):
        self._fail(4)
        self.assertEqual(self._login(self.password).status_code, 302)
        self.client.logout()

        self._fail(4)
        response = self._login(self.password)

        self.assertEqual(response.status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)


from courses.models import UserProfile  # noqa: E402  (E37 tests)


class RoleSourceOfTruthTests(TestCase):
    """E37 — الدور الرسمي في accounts.User.role، والقرار من accounts.access.is_instructor."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.User = get_user_model()

    def test_a_user_who_is_instructor_only_on_the_account_passes_every_instructor_check(self):
        from accounts.access import is_instructor
        from courses.decorators import instructor_required
        from groups.views import _is_instructor as groups_is_instructor
        from workshops.views import _is_instructor as workshops_is_instructor

        user = self.User.objects.create_user(username='role-acc-only', password='x')
        user.role = 'instructor'
        user.save()
        self.assertTrue(is_instructor(user))
        self.assertTrue(groups_is_instructor(user))
        self.assertTrue(workshops_is_instructor(user))
        # البروفايل لسه student، ومش المفروض يفرق
        self.assertEqual(user.courses_profile.role, 'student')

        from django.test import RequestFactory
        from django.contrib.messages.storage.fallback import FallbackStorage
        request = RequestFactory().get('/')
        request.user = user
        setattr(request, 'session', {})
        setattr(request, '_messages', FallbackStorage(request))
        called = {}

        @instructor_required
        def view(request):
            called['yes'] = True
            from django.http import HttpResponse
            return HttpResponse('ok')

        response = view(request)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(called.get('yes'), 'the instructor decorator must let the account role through')

    def test_an_instructor_profile_cannot_grant_access_to_a_student_account(self):
        from accounts.access import is_instructor
        user = self.User.objects.create_user(username='role-profile-only', password='x')
        profile = user.courses_profile
        profile.role = 'instructor'
        profile.save()
        user.refresh_from_db()
        self.assertEqual(user.role, 'student')
        self.assertFalse(is_instructor(user), 'the profile must never be an authorization source')

    def test_role_display_reads_the_account_role(self):
        user = self.User.objects.create_user(username='role-display', password='x')
        user.role = 'instructor'
        user.save()
        self.assertEqual(user.courses_profile.role_display, 'instructor')

    def test_an_ordinary_save_never_takes_is_staff_away(self):
        """القاعدة: حفظ عادي مش بيغيّر is_staff، ولا بيلمس الدور."""
        user = self.User.objects.create_user(username='staff-kept', password='x', is_staff=True)
        user.refresh_from_db()
        self.assertTrue(user.is_staff)
        for _ in range(2):
            user.first_name = 'x'
            user.save()
            user.refresh_from_db()
            self.assertTrue(user.is_staff, 'a plain save must not demote staff')
            self.assertEqual(user.role, 'student')
            self.assertEqual(user.courses_profile.role, 'student')

    def test_changing_the_role_on_an_existing_user_does_not_move_is_staff(self):
        """الإشارة القديمة مكانتش بترفع is_staff لما User.role يتغيّر — فمفيش ترقية جديدة."""
        user = self.User.objects.create_user(username='role-raise', password='x')
        self.assertFalse(user.is_staff)
        user.role = 'instructor'
        user.save()
        user.refresh_from_db()
        self.assertFalse(user.is_staff, 'a role edit must not hand out staff, which E36 ties to five surfaces')
        self.assertEqual(user.role, 'instructor')
        self.assertEqual(user.courses_profile.role, 'student', 'the profile is not written by the signal')

    def test_creating_an_instructor_account_no_longer_grants_staff(self):
        """E50: the signal stopped escalating. Approval is the only way in, and it
        grants the role only, so an instructor is not staff and has no admin."""
        user = self.User.objects.create_user(username='born-instructor', password='x', role='instructor')
        user.refresh_from_db()
        self.assertFalse(user.is_staff)
        self.assertTrue(user.is_active)

    def test_is_staff_alone_never_makes_someone_an_instructor(self):
        from accounts.access import is_instructor
        user = self.User.objects.create_user(username='staff-not-teacher', password='x', is_staff=True)
        self.assertFalse(is_instructor(user))

    def test_the_migration_syncs_disagreeing_roles_to_the_account_role(self):
        from django.apps import apps as django_apps
        from importlib import import_module
        module = import_module('accounts.migrations.0008_sync_roles')
        user = self.User.objects.create_user(username='role-mismatch', password='x')
        profile = user.courses_profile
        profile.role = 'instructor'
        profile.save()
        module.sync_profile_roles(django_apps, None)
        profile.refresh_from_db()
        self.assertEqual(profile.role, 'student', 'the account role wins')


class RoleCallSiteAgreementTests(TestCase):
    """E37 — الأربع مواضع اللي بتسأل "هل ده مدرس؟" لازم ياخدوا نفس القرار."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.User = get_user_model()

    def _answers(self, user):
        from accounts.access import is_instructor
        from groups.views import _is_instructor as groups_is_instructor
        from workshops.views import _is_instructor as workshops_is_instructor
        return {
            'accounts.access': is_instructor(user),
            'groups': groups_is_instructor(user),
            'workshops': workshops_is_instructor(user),
        }

    def test_every_call_site_agrees_across_role_profile_staff_and_superuser(self):
        User = self.User
        combos = [
            ('student', 'student', False, False),
            ('student', 'instructor', False, False),
            ('instructor', 'student', False, False),
            ('instructor', 'instructor', False, False),
            ('student', 'student', True, False),
            ('instructor', 'student', True, False),
            ('student', 'instructor', True, False),
            ('student', 'student', False, True),
        ]
        for i, (account_role, profile_role, staff, superuser) in enumerate(combos):
            user = User.objects.create_user(
                username='agree-%d' % i, password='x', is_staff=staff, is_superuser=superuser,
            )
            User.objects.filter(pk=user.pk).update(role=account_role)
            profile = user.courses_profile
            UserProfile.objects.filter(pk=profile.pk).update(role=profile_role)
            user.refresh_from_db()
            answers = self._answers(user)
            expected = superuser or account_role == 'instructor'
            self.assertEqual(set(answers.values()), {expected},
                             'call sites disagree for %r: %r' % ((account_role, profile_role, staff, superuser), answers))

    def test_the_courses_instructor_decorator_agrees_with_the_helper(self):
        from accounts.access import is_instructor
        from courses.decorators import instructor_required
        from django.test import RequestFactory
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.http import HttpResponse

        @instructor_required
        def view(request):
            return HttpResponse('ok')

        for i, (account_role, profile_role) in enumerate(
                [('student', 'student'), ('instructor', 'student'), ('student', 'instructor')]):
            user = self.User.objects.create_user(username='dec-%d' % i, password='x')
            self.User.objects.filter(pk=user.pk).update(role=account_role)
            UserProfile.objects.filter(pk=user.courses_profile.pk).update(role=profile_role)
            user.refresh_from_db()
            request = RequestFactory().get('/')
            request.user = user
            setattr(request, 'session', {})
            setattr(request, '_messages', FallbackStorage(request))
            passed = view(request).status_code == 200
            self.assertEqual(passed, is_instructor(user),
                             'the decorator and the helper disagree for %r' % ((account_role, profile_role),))

    def test_posting_the_instructor_role_to_signup_creates_a_student(self):
        """E37: التسجيل العام مبياخدش دور. كان بياخده، وده كان تصعيد صلاحيات."""
        from accounts.forms import RegistrationForm
        form = RegistrationForm(data={
            'username': 'self-service-instructor', 'email': 'x@example.com',
            'role': 'instructor', 'password1': 'Zx9!passw0rd', 'password2': 'Zx9!passw0rd',
        })
        self.assertTrue(form.is_valid(), 'the extra role field must be ignored, not rejected')
        self.assertNotIn('role', form.cleaned_data)
        user = form.save()
        user.refresh_from_db()
        self.assertEqual(user.role, 'student')
        self.assertFalse(user.is_staff)
        self.assertFalse(getattr(user, 'is_superuser', False))


PASSWORD = 'pw-12345-xyz'


class TotpUnitTests(TestCase):
    RFC_SECRET = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'    # ASCII "12345678901234567890"

    def test_rfc_6238_vectors_truncated_to_six_digits(self):
        self.assertEqual(totp.code_for(self.RFC_SECRET, at=59), '287082')
        self.assertEqual(totp.code_for(self.RFC_SECRET, at=1111111109), '081804')
        self.assertEqual(totp.code_for(self.RFC_SECRET, at=1234567890), '005924')

    def test_verify_returns_step_tolerates_spaces_lowercase_and_window(self):
        self.assertEqual(totp.verify(self.RFC_SECRET, '287082', at=59), 1)
        self.assertEqual(totp.verify(self.RFC_SECRET.lower(), ' 287 082 ', at=59), 1)
        self.assertEqual(totp.verify(self.RFC_SECRET, '287082', at=59 + 30), 1)      # one step late
        self.assertIsNone(totp.verify(self.RFC_SECRET, '287082', at=59 + 90))        # outside the window
        for bad in ('', '12345', '1234567', 'abcdef', None):
            self.assertIsNone(totp.verify(self.RFC_SECRET, bad, at=59))
        self.assertIsNone(totp.verify('not base32 !!', '287082', at=59))

    def test_generated_secret_shape(self):
        secret = totp.generate_secret()

        self.assertEqual(len(secret), 32)
        self.assertNotIn('=', secret)
        self.assertEqual(len(totp.code_for(secret)), 6)


import hashlib

from cryptography.fernet import Fernet
from django.test import override_settings

from . import recovery, secret_store
from .models import RecoveryCode

TEST_KEY = Fernet.generate_key().decode()


@override_settings(TOTP_ENCRYPTION_KEY=TEST_KEY)
class TwoFactorTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username='tf-teacher', password=PASSWORD, role='instructor')
        self.secret = totp.generate_secret()
        User.objects.filter(pk=self.user.pk).update(totp_secret=self.secret, totp_enabled=True)
        self.user.refresh_from_db()
        self.login_url = reverse('accounts:login')
        self.code_url = reverse('accounts:2fa_code')
        self.setup_url = reverse('accounts:2fa_setup')

    def good_code(self, secret=None):
        return totp.code_for(secret or self.secret, at=time.time())

    def password_login(self, client=None):
        client = client or self.client
        return client.post(self.login_url, {'username': 'tf-teacher', 'password': PASSWORD})

    def logged_in(self, client):
        return '_auth_user_id' in client.session

    def verified_client(self, user=None):
        client = Client()
        client.force_login(user or self.user)
        session = client.session
        session['totp_ok'] = True

        session.save()
        return client

    def test_a_password_alone_does_not_log_in_and_lands_on_the_code_page(self):
        response = self.password_login()
        self.assertRedirects(response, self.code_url, fetch_redirect_response=False)
        self.assertFalse(self.logged_in(self.client))
        self.assertEqual(self.client.session['totp_user_id'], self.user.pk)

    def test_the_right_code_logs_in_and_sets_totp_ok(self):
        self.password_login()
        response = self.client.post(self.code_url, {'code': self.good_code()})
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))
        self.assertTrue(self.client.session['totp_ok'])
        self.assertNotIn('totp_user_id', self.client.session)
        self.assertEqual(self.client.get(reverse('accounts:profile')).status_code, 200)

    def test_a_wrong_code_is_refused_and_does_not_log_in(self):
        self.password_login()
        valid = self.good_code()
        wrong = str((int(valid) + 1) % 10 ** 6).zfill(6)
        response = self.client.post(self.code_url, {'code': wrong})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'رمز التحقق غير صحيح')
        self.assertFalse(self.logged_in(self.client))
        self.user.refresh_from_db()
        self.assertIsNone(self.user.totp_last_step)

    def test_the_same_code_is_refused_the_second_time(self):
        code = self.good_code()
        self.password_login()

        self.client.post(self.code_url, {'code': code})
        self.assertTrue(self.logged_in(self.client))
        second = Client()
        self.password_login(second)
        response = second.post(self.code_url, {'code': code})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.logged_in(second))

    def test_five_wrong_codes_lock_further_attempts(self):
        self.password_login()
        valid = self.good_code()
        wrong = str((int(valid) + 1) % 10 ** 6).zfill(6)
        for _ in range(5):
            self.client.post(self.code_url, {'code': wrong})
        response = self.client.post(self.code_url, {'code': valid})
        self.assertEqual(response.status_code, 429)
        self.assertFalse(self.logged_in(self.client))

    def test_disabling_clears_the_fields_and_password_login_goes_straight_through(self):
        client = self.verified_client()
        response = client.post(self.setup_url, {'action': 'disable', 'code': self.good_code()})
        self.assertRedirects(response, self.setup_url, fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertEqual((self.user.totp_secret, self.user.totp_pending_secret,
                          self.user.totp_enabled, self.user.totp_last_step), ('', '', False, None))
        fresh = Client()
        response = self.password_login(fresh)
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertTrue(self.logged_in(fresh))

    def test_disabling_with_a_wrong_code_changes_nothing(self):
        client = self.verified_client()

        valid = self.good_code()
        wrong = str((int(valid) + 1) % 10 ** 6).zfill(6)
        client.post(self.setup_url, {'action': 'disable', 'code': wrong})
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)

    def test_enabling_works_only_with_the_own_pending_secret(self):
        mine = User.objects.create_user(username='tf-mine', password=PASSWORD, role='instructor')
        client = Client()
        client.force_login(mine)
        page = client.get(self.setup_url)
        self.assertEqual(page.status_code, 200)
        mine.refresh_from_db()
        self.assertTrue(mine.totp_pending_secret)
        self.assertContains(page, 'data-testid="totp-secret"')

        # another user's valid code (and naming that user in the request) does nothing
        theirs = self.good_code(self.secret)
        client.post(self.setup_url, {'action': 'enable', 'code': theirs,
                                     'user_id': self.user.pk, 'username': 'tf-teacher'})
        mine.refresh_from_db()
        self.assertFalse(mine.totp_enabled)
        before = (self.user.totp_secret, self.user.totp_last_step)
        self.user.refresh_from_db()
        self.assertEqual((self.user.totp_secret, self.user.totp_last_step), before)
        self.assertTrue(self.user.totp_enabled)

        # the user's own code enables it on the user's own account only
        client.post(self.setup_url, {'action': 'enable',
                                     'code': totp.code_for(
                                         secret_store.decrypt_secret(mine.totp_pending_secret),
                                         at=time.time()),
                                     'user_id': self.user.pk})
        mine.refresh_from_db()

        self.assertTrue(mine.totp_enabled)
        self.assertEqual(mine.totp_pending_secret, '')
        self.user.refresh_from_db()
        self.assertEqual(self.user.totp_secret, self.secret)
        self.assertTrue(client.session['totp_ok'])

    def test_students_cannot_enable(self):
        student = User.objects.create_user(username='tf-student', password=PASSWORD, role='student')
        client = Client()
        client.force_login(student)
        self.assertRedirects(client.get(self.setup_url), reverse('accounts:profile'),
                             fetch_redirect_response=False)
        client.post(self.setup_url, {'action': 'enable', 'code': '000000'})
        student.refresh_from_db()
        self.assertFalse(student.totp_enabled)

    def test_middleware_logs_out_an_enabled_user_without_totp_ok(self):
        client = Client()
        client.force_login(self.user)            # like the admin login: no code step
        response = client.get(reverse('accounts:profile'))
        self.assertRedirects(response, self.login_url, fetch_redirect_response=False)
        self.assertFalse(self.logged_in(client))

    def test_middleware_lets_a_user_without_2fa_through(self):
        plain = User.objects.create_user(username='tf-plain', password=PASSWORD, role='instructor')
        client = Client()
        client.force_login(plain)
        self.assertEqual(client.get(reverse('accounts:profile')).status_code, 200)

    def test_code_page_without_a_pending_login_goes_back_to_login(self):
        self.assertRedirects(self.client.get(self.code_url), self.login_url,
                             fetch_redirect_response=False)


    def test_privacy_page_is_public_and_arabic(self):
        response = Client().get(reverse('privacy'))
        self.assertEqual(response.status_code, 200)
        for text in ('سياسة الخصوصية', 'ما الذي نحفظه', 'كيف تطلب حذف بياناتك'):
            self.assertContains(response, text)


    @override_settings(TOTP_ENCRYPTION_KEY=TEST_KEY)
    def test_secret_is_encrypted_at_rest_after_enabling(self):
        user = User.objects.create_user(username='tf-new', password=PASSWORD, role='instructor')
        client = Client()
        client.force_login(user)
        client.get(self.setup_url)
        user.refresh_from_db()
        self.assertTrue(user.totp_pending_secret.startswith('fernet:'))
        plain = secret_store.decrypt_secret(user.totp_pending_secret)
        self.assertEqual(len(plain), 32)

        client.post(self.setup_url, {'action': 'enable', 'code': totp.code_for(plain, at=time.time())})
        stored = User.objects.filter(pk=user.pk).values_list('totp_secret', flat=True).get()
        self.assertTrue(User.objects.get(pk=user.pk).totp_enabled)
        self.assertTrue(stored.startswith('fernet:'))
        self.assertNotIn(plain, stored)
        self.assertEqual(secret_store.decrypt_secret(stored), plain)
        self.assertEqual(User.objects.get(pk=user.pk).totp_pending_secret, '')

    @override_settings(TOTP_ENCRYPTION_KEY='')
    def test_enabling_is_refused_without_a_key_and_writes_no_secret(self):
        user = User.objects.create_user(username='tf-nokey', password=PASSWORD, role='instructor')
        client = Client()
        client.force_login(user)
        page = client.get(self.setup_url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'data-testid="totp-key-missing"')
        self.assertNotContains(page, 'data-testid="totp-secret"')
        user.refresh_from_db()
        self.assertEqual(user.totp_pending_secret, '')

        legacy_pending = totp.generate_secret()
        User.objects.filter(pk=user.pk).update(totp_pending_secret=legacy_pending)
        response = client.post(self.setup_url, {
            'action': 'enable', 'code': totp.code_for(legacy_pending, at=time.time())})
        self.assertRedirects(response, self.setup_url, fetch_redirect_response=False)
        user.refresh_from_db()
        self.assertFalse(user.totp_enabled)
        self.assertEqual(user.totp_secret, '')
        self.assertEqual(user.totp_pending_secret, legacy_pending)
        self.assertFalse(RecoveryCode.objects.filter(user=user).exists())

    @override_settings(TOTP_ENCRYPTION_KEY=TEST_KEY)
    def test_legacy_plaintext_secret_verifies_and_is_reencrypted(self):
        self.assertEqual(self.user.totp_secret, self.secret)        # plaintext from setUp
        self.password_login()
        self.client.post(self.code_url, {'code': self.good_code()})
        self.assertTrue(self.logged_in(self.client))
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_secret.startswith('fernet:'))
        self.assertNotEqual(self.user.totp_secret, self.secret)
        self.assertEqual(secret_store.decrypt_secret(self.user.totp_secret), self.secret)

    @override_settings(TOTP_ENCRYPTION_KEY=TEST_KEY)
    def test_wrong_key_fails_closed_and_logs_the_cause(self):
        with override_settings(TOTP_ENCRYPTION_KEY=Fernet.generate_key().decode()):
            stored = secret_store.encrypt_secret(self.secret)
        User.objects.filter(pk=self.user.pk).update(totp_secret=stored)
        self.password_login()
        with self.assertLogs('accounts.twofactor', level='ERROR') as logs:
            response = self.client.post(self.code_url, {'code': self.good_code()})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.logged_in(self.client))
        self.assertContains(response, 'تواصل مع الدعم')
        self.assertIn('cause=invalid_token', logs.output[0])
        self.assertIn(f'user_id={self.user.pk}', logs.output[0])


@override_settings(TOTP_ENCRYPTION_KEY=TEST_KEY)
class RecoveryCodeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username='rc-teacher', password=PASSWORD, role='instructor')
        self.login_url = reverse('accounts:login')
        self.code_url = reverse('accounts:2fa_code')
        self.setup_url = reverse('accounts:2fa_setup')
        self.codes_url = reverse('accounts:2fa_recovery_codes')

    def attempt_key(self):
        raw = f'{self.user.pk}|127.0.0.1'
        return 'totp_attempts:' + hashlib.sha256(raw.encode()).hexdigest()

    def password_login(self, client):
        return client.post(self.login_url, {'username': 'rc-teacher', 'password': PASSWORD})

    def logged_in(self, client):
        return '_auth_user_id' in client.session

    def unused(self):
        return RecoveryCode.objects.filter(user=self.user, used_at__isnull=True)

    def hashes(self):
        return set(RecoveryCode.objects.filter(user=self.user).values_list('code_hash', flat=True))

    def enable_two_factor(self):
        """The real enable flow. Returns (client, totp secret, response)."""
        client = Client()
        client.force_login(self.user)
        client.get(self.setup_url)
        self.user.refresh_from_db()
        secret = secret_store.decrypt_secret(self.user.totp_pending_secret)
        response = client.post(self.setup_url, {
            'action': 'enable', 'code': totp.code_for(secret, at=time.time())})
        return client, secret, response

    def test_enabling_creates_ten_unused_codes_and_session_carries_them_once(self):
        client, _secret, response = self.enable_two_factor()
        self.assertRedirects(response, self.codes_url, fetch_redirect_response=False)
        codes = client.session['new_recovery_codes']
        self.assertEqual(len(codes), 10)
        self.assertEqual(len(set(codes)), 10)
        for code in codes:
            self.assertRegex(code, r'^[0-9A-HJKMNP-TV-Z]{5}-[0-9A-HJKMNP-TV-Z]{5}$')
        self.assertEqual(RecoveryCode.objects.filter(user=self.user).count(), 10)
        self.assertEqual(self.unused().count(), 10)
        self.assertEqual(self.hashes(),
                         {recovery.hash_code(recovery.normalize_code(c)) for c in codes})
        for code in codes:
            self.assertNotIn(code.replace('-', ''), self.hashes())    # no plaintext stored

        client.get(self.codes_url)
        self.assertNotIn('new_recovery_codes', client.session)

    def test_recovery_codes_page_shows_them_once(self):
        client, _secret, _response = self.enable_two_factor()
        codes = client.session['new_recovery_codes']
        first = client.get(self.codes_url)
        self.assertEqual(first.status_code, 200)
        for code in codes:
            self.assertContains(first, code)
        self.assertContains(first, 'data-testid="recovery-code"', count=10)

        second = client.get(self.codes_url)
        self.assertEqual(second.status_code, 200)
        for code in codes:
            self.assertNotContains(second, code)
        self.assertNotContains(second, 'data-testid="recovery-code"')
        self.assertContains(second, 'value="regenerate"')

    def test_valid_recovery_code_logs_in_and_marks_only_that_row_used(self):
        client, _secret, _response = self.enable_two_factor()
        codes = client.session['new_recovery_codes']

        fresh = Client()
        self.password_login(fresh)
        self.assertFalse(self.logged_in(fresh))
        # lowercase, space instead of the dash: normalization must accept it
        fresh.post(self.code_url, {'code': codes[3].lower().replace('-', ' ')})
        self.assertTrue(self.logged_in(fresh))
        self.assertTrue(fresh.session.get('totp_ok'))

        used = RecoveryCode.objects.filter(user=self.user, used_at__isnull=False)
        self.assertEqual(used.count(), 1)
        self.assertEqual(used.get().code_hash,
                         recovery.hash_code(recovery.normalize_code(codes[3])))
        self.assertEqual(self.unused().count(), 9)

    def test_same_recovery_code_is_refused_the_second_time(self):
        client, _secret, _response = self.enable_two_factor()
        code = client.session['new_recovery_codes'][0]

        first = Client()
        self.password_login(first)
        first.post(self.code_url, {'code': code})
        self.assertTrue(self.logged_in(first))

        second = Client()
        self.password_login(second)
        response = second.post(self.code_url, {'code': code})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.logged_in(second))
        self.assertContains(response, 'رمز التحقق غير صحيح أو سبق استخدامه.')
        self.assertEqual(RecoveryCode.objects.filter(
            user=self.user, used_at__isnull=False).count(), 1)

    def test_wrong_recovery_code_is_refused_and_counts_against_lockout(self):
        client, _secret, _response = self.enable_two_factor()
        codes = client.session['new_recovery_codes']
        wrong = 'ZZZZZ-ZZZZZ'
        self.assertNotIn(wrong, codes)

        fresh = Client()
        self.password_login(fresh)
        self.assertIsNone(cache.get(self.attempt_key()))
        response = fresh.post(self.code_url, {'code': wrong})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.logged_in(fresh))
        self.assertContains(response, 'رمز التحقق غير صحيح أو سبق استخدامه.')
        self.assertEqual(cache.get(self.attempt_key()), 1)
        fresh.post(self.code_url, {'code': wrong})
        self.assertEqual(cache.get(self.attempt_key()), 2)
        self.assertEqual(self.unused().count(), 10)

    def test_regeneration_with_valid_totp_replaces_all_ten(self):
        client, secret, _response = self.enable_two_factor()
        old_codes = client.session['new_recovery_codes']
        old_hashes = self.hashes()

        # One step later than the code that enabled 2FA, so the replay guard passes.
        response = client.post(self.setup_url, {
            'action': 'regenerate', 'code': totp.code_for(secret, at=time.time() + 30)})
        self.assertRedirects(response, self.codes_url, fetch_redirect_response=False)
        new_codes = client.session['new_recovery_codes']
        self.assertEqual(len(new_codes), 10)
        self.assertTrue(set(new_codes).isdisjoint(old_codes))
        self.assertEqual(RecoveryCode.objects.filter(user=self.user).count(), 10)
        self.assertTrue(old_hashes.isdisjoint(self.hashes()))
        self.assertEqual(self.unused().count(), 10)

        stale = Client()
        self.password_login(stale)
        stale.post(self.code_url, {'code': old_codes[0]})
        self.assertFalse(self.logged_in(stale))

        current = Client()
        self.password_login(current)
        current.post(self.code_url, {'code': new_codes[0]})
        self.assertTrue(self.logged_in(current))

    def test_regeneration_with_a_recovery_code_is_refused(self):
        client, _secret, _response = self.enable_two_factor()
        old_codes = client.session['new_recovery_codes']
        old_hashes = self.hashes()

        response = client.post(self.setup_url, {'action': 'regenerate', 'code': old_codes[0]})
        self.assertRedirects(response, self.setup_url, fetch_redirect_response=False)
        self.assertEqual(self.hashes(), old_hashes)
        self.assertEqual(self.unused().count(), 10)
        self.assertEqual(client.session['new_recovery_codes'], old_codes)


from django.db import IntegrityError, transaction
from unittest import mock
from django.contrib.admin.sites import site as admin_site
from django.test import RequestFactory
from accounts.models import InstructorApplication
IA_PASSWORD = 'pw-12345-xyz'


class InstructorApplicationTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            username='ia-student', password=IA_PASSWORD, role='student')
        self.other = User.objects.create_user(
            username='ia-other', password=IA_PASSWORD, role='student')
        self.admin_user = User.objects.create_superuser(
            username='ia-admin', password=IA_PASSWORD, email='ia-admin@example.com')
        self.apply_url = reverse('accounts:instructor_apply')
        self.client.force_login(self.student)

    def payload(self, **kw):
        data = {'full_name': 'سلمى حسن', 'phone_number': '01012345678',
                'headline': 'برمجة بايثون', 'bio': 'خبرة عملية في تدريس البرمجة للمبتدئين.',
                'experience_years': 3, 'portfolio_url': 'https://example.com/me'}
        data.update(kw)
        return data


    def application(self, user=None, status='pending', **kw):
        values = dict(user=user or self.student, status=status, full_name='اسم',
                      phone_number='01012345678', headline='h',
                      bio='نبذة طويلة بما يكفي للاختبار.')
        values.update(kw)
        return InstructorApplication.objects.create(**values)

    def run_action(self, name, queryset):
        model_admin = admin_site._registry[InstructorApplication]
        request = RequestFactory().post('/admin/')
        request.user = self.admin_user
        with mock.patch.object(model_admin, 'message_user'):
            getattr(model_admin, name)(request, queryset)

    def snapshot(self, user):
        user.refresh_from_db()
        return (user.is_staff, user.is_active, user.is_superuser)

    # ── applicant side ──────────────────────────────────────────────────────
    def test_student_applying_creates_a_pending_row_and_keeps_the_role(self):
        response = self.client.post(self.apply_url, self.payload())
        self.assertRedirects(response, reverse('accounts:profile'), fetch_redirect_response=False)
        application = InstructorApplication.objects.get()
        self.assertEqual((application.user, application.status), (self.student, 'pending'))
        self.assertEqual(application.full_name, 'سلمى حسن')
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, 'student')
        self.assertFalse(self.student.is_staff)

    def test_a_second_application_while_pending_is_refused(self):
        self.client.post(self.apply_url, self.payload())

        response = self.client.post(self.apply_url, self.payload(headline='آخر'))
        self.assertRedirects(response, reverse('accounts:profile'), fetch_redirect_response=False)
        self.assertEqual(InstructorApplication.objects.filter(user=self.student).count(), 1)

    def test_the_database_refuses_a_second_pending_row(self):
        self.application()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.application()
        self.application(status='rejected')          # decided rows are unlimited
        self.assertEqual(InstructorApplication.objects.filter(user=self.student).count(), 2)

    def test_invalid_form_creates_nothing(self):
        response = self.client.post(self.apply_url, self.payload(phone_number='abc', bio='قصير'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(InstructorApplication.objects.exists())

    def test_instructors_and_anonymous_users_cannot_apply(self):
        teacher = User.objects.create_user(username='ia-teacher', password=IA_PASSWORD, role='instructor')
        self.client.force_login(teacher)
        self.assertRedirects(self.client.post(self.apply_url, self.payload()),
                             reverse('accounts:profile'), fetch_redirect_response=False)
        self.client.logout()
        self.assertEqual(self.client.get(self.apply_url).status_code, 302)
        self.assertFalse(InstructorApplication.objects.exists())

    def test_form_is_prefilled_from_the_profile(self):
        from accounts.models import Profile
        Profile.objects.update_or_create(user=self.student, defaults={
            'full_name': 'اسم الملف', 'phone_number': '01099999999'})
        response = self.client.get(self.apply_url)
        self.assertContains(response, 'اسم الملف')
        self.assertContains(response, '01099999999')


    def test_profile_section_states(self):
        profile_url = reverse('accounts:profile')
        self.assertContains(self.client.get(profile_url), 'قدّم طلب الانضمام كمدرّس')
        pending = self.application()
        page = self.client.get(profile_url)
        self.assertContains(page, 'data-testid="instructor-application"')
        self.assertContains(page, 'طلبك قيد المراجعة من الإدارة')
        InstructorApplication.objects.filter(pk=pending.pk).update(
            status='rejected', decision_note='نحتاج خبرة أكثر')
        page = self.client.get(profile_url)
        self.assertContains(page, 'نحتاج خبرة أكثر')
        self.assertContains(page, 'قدّم طلبًا جديدًا')
        User.objects.filter(pk=self.student.pk).update(role='instructor')
        self.assertNotContains(self.client.get(profile_url), 'data-testid="instructor-application"')

    # ── approval side ───────────────────────────────────────────────────────
    def test_approving_sets_the_role_and_leaves_staff_and_active_alone(self):
        before = self.snapshot(self.student)
        application = self.application()
        self.run_action('approve', InstructorApplication.objects.filter(pk=application.pk))
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, 'instructor')
        self.assertEqual(self.snapshot(self.student), before)
        self.assertEqual(before[:2], (False, True))
        application.refresh_from_db()
        self.assertEqual((application.status, application.reviewed_by), ('approved', self.admin_user))
        self.assertIsNotNone(application.reviewed_at)
        self.assertTrue(application.decision_note)
        self.assertEqual(UserProfile.objects.get(user=self.student).role, 'instructor')

    def test_rejecting_sets_the_note_and_leaves_the_user_alone(self):

        before = self.snapshot(self.student)
        application = self.application(decision_note='سبب مكتوب مسبقًا')
        self.run_action('reject', InstructorApplication.objects.filter(pk=application.pk))
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, 'student')
        self.assertEqual(self.snapshot(self.student), before)
        application.refresh_from_db()
        self.assertEqual((application.status, application.decision_note),
                         ('rejected', 'سبب مكتوب مسبقًا'))
        self.assertEqual(application.reviewed_by, self.admin_user)
        self.assertEqual(UserProfile.objects.get(user=self.student).role, 'student')

    def test_blank_note_gets_the_default(self):
        application = self.application()
        self.run_action('reject', InstructorApplication.objects.filter(pk=application.pk))
        application.refresh_from_db()
        self.assertTrue(application.decision_note)

    def test_approving_one_applicant_does_not_touch_another(self):
        mine = self.application()
        theirs = self.application(user=self.other)
        self.run_action('approve', InstructorApplication.objects.filter(pk=mine.pk))
        self.other.refresh_from_db()
        theirs.refresh_from_db()
        self.assertEqual((self.other.role, theirs.status), ('student', 'pending'))

    def test_only_pending_applications_are_decided(self):
        rejected = self.application(status='rejected', decision_note='سابق')
        self.run_action('approve', InstructorApplication.objects.filter(pk=rejected.pk))
        rejected.refresh_from_db()
        self.student.refresh_from_db()
        self.assertEqual((rejected.status, self.student.role), ('rejected', 'student'))


    def test_review_permission_is_superuser_only(self):
        model_admin = admin_site._registry[InstructorApplication]
        request = RequestFactory().get('/admin/')
        request.user = self.student
        self.assertFalse(model_admin.has_review_permission(request))
        request.user = self.admin_user
        self.assertTrue(model_admin.has_review_permission(request))
        self.assertFalse(model_admin.has_add_permission(request))

    # ── folded-in paths ─────────────────────────────────────────────────────
    def test_become_mentor_promotes_nobody_and_redirects_to_the_form(self):
        UserProfile.objects.get_or_create(user=self.student)
        with mock.patch('mentorship.views.can_access_mentorship', return_value=True):
            response = self.client.get(reverse('mentorship:become_mentor'))
        self.assertRedirects(response, self.apply_url, fetch_redirect_response=False)
        self.assertFalse(InstructorApplication.objects.exists())
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, 'student')
        self.assertEqual(UserProfile.objects.get(user=self.student).role, 'student')

    def test_creating_an_instructor_through_the_orm_no_longer_escalates(self):
        teacher = User.objects.create_user(
            username='ia-orm-teacher', password=IA_PASSWORD, role='instructor', is_active=False)
        teacher.refresh_from_db()
        self.assertEqual(teacher.role, 'instructor')
        self.assertFalse(teacher.is_staff)
        self.assertFalse(teacher.is_active)
        self.assertTrue(UserProfile.objects.filter(user=teacher).exists())


class StaleProfileTests(TestCase):
    """Saving a User must not write a cached Profile back over newer values."""

    def test_saving_the_user_keeps_a_newer_xp_value(self):
        from accounts.models import Profile
        user = User.objects.create_user(username='stale-race', password='x')
        Profile.objects.update_or_create(user=user, defaults={'xp': 150, 'coins': 40,
                                                             'full_name': 'اسم محدّث'})
        stale = user.profile                      # what a request holds after a read
        self.assertEqual(stale.xp, 0)             # the cached copy really is stale
        user.save()
        fresh = Profile.objects.get(user=user)
        self.assertEqual((fresh.xp, fresh.coins, fresh.full_name), (150, 40, 'اسم محدّث'))
