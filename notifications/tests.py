from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Notification
from .services import notify, notify_many

User = get_user_model()


class NotificationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='notif_user', email='notif_user@example.com', password='pass12345'
        )
        self.other = User.objects.create_user(
            username='notif_other', email='notif_other@example.com', password='pass12345'
        )
        self.client.force_login(self.user)

    def _notify(self, user=None, title='Hello', url=''):
        return notify(user or self.user, Notification.Kind.SYSTEM, title, 'Body', url)

    def test_notify_creates_unread_notification(self):
        notification = self._notify()
        self.assertEqual(notification.user, self.user)
        self.assertEqual(notification.kind, 'system')
        self.assertFalse(notification.is_read)

    def test_notify_many_skips_duplicate_users(self):
        notify_many([self.user, self.other, self.user], Notification.Kind.COURSE, 'New lesson')
        self.assertEqual(Notification.objects.count(), 2)


    def test_unread_count_is_correct(self):
        self._notify()
        self._notify()
        read = self._notify()
        read.is_read = True
        read.save()
        self._notify(user=self.other)

        response = self.client.get(reverse('notifications:inbox'))
        self.assertEqual(response.context['unread_notifications_count'], 2)

        response = self.client.get(reverse('notifications:unread_count'))
        self.assertContains(response, '>2</span>')

    def test_bell_hides_badge_when_nothing_unread(self):
        response = self.client.get(reverse('notifications:unread_count'))
        self.assertNotContains(response, 'class="notif-bell__count"')

    def test_open_marks_read_and_redirects(self):
        notification = self._notify(url='/healthcheck/')
        response = self.client.get(reverse('notifications:open', args=[notification.pk]))
        self.assertRedirects(response, '/healthcheck/', fetch_redirect_response=False)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_open_does_not_redirect_to_external_host(self):
        notification = self._notify(url='https://evil.example.com/')
        response = self.client.get(reverse('notifications:open', args=[notification.pk]))
        self.assertRedirects(response, reverse('notifications:inbox'), fetch_redirect_response=False)

    def test_mark_read_requires_post(self):

        notification = self._notify()
        url = reverse('notifications:mark_read', args=[notification.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_mark_all_read_only_affects_own(self):
        self._notify()
        self._notify()
        other = self._notify(user=self.other)
        self.client.post(reverse('notifications:mark_all_read'))
        self.assertFalse(Notification.objects.filter(user=self.user, is_read=False).exists())
        other.refresh_from_db()
        self.assertFalse(other.is_read)

    def test_other_user_cannot_see_or_open(self):
        notification = self._notify(title='Private title')
        self.client.force_login(self.other)

        response = self.client.get(reverse('notifications:inbox'))
        self.assertNotContains(response, 'Private title')

        response = self.client.get(reverse('notifications:open', args=[notification.pk]))
        self.assertEqual(response.status_code, 404)
        response = self.client.post(reverse('notifications:mark_read', args=[notification.pk]))
        self.assertEqual(response.status_code, 404)

        notification.refresh_from_db()
        self.assertFalse(notification.is_read)

    def test_anonymous_is_redirected(self):

        self.client.logout()
        response = self.client.get(reverse('notifications:inbox'))
        self.assertEqual(response.status_code, 302)


from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import RequestFactory, TestCase

from .models import Notification, NotificationPreference
from .services import notify, notify_many, update_preferences
from .views import notification_preferences


class NotificationEmailTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='mail_user', email='mail_user@example.com', password='pass12345',
        )
        self.kinds = {
            Notification.Kind.LIVE: 'email_live',
            Notification.Kind.ASSIGNMENT: 'email_assignment',
            Notification.Kind.PAYMENT: 'email_payment',
            Notification.Kind.SUBSCRIPTION: 'email_subscription',
        }

    def _notify(self, kind, user=None):
        with self.captureOnCommitCallbacks(execute=True):
            return notify(user or self.user, kind, 'Test title', body='Test body', url='/x/')

    def test_tasks_are_eager_in_tests(self):
        self.assertTrue(settings.CELERY_TASK_ALWAYS_EAGER)

    def test_enabled_kinds_send_html_and_text(self):

        for kind in self.kinds:
            with self.subTest(kind=kind):
                mail.outbox.clear()
                self._notify(kind)
                self.assertEqual(len(mail.outbox), 1)
                message = mail.outbox[0]
                self.assertEqual(message.to, [self.user.email])
                self.assertEqual(message.subject, 'Test title')
                self.assertIn('/x/', message.body)
                self.assertEqual(message.alternatives[0][1], 'text/html')
                self.assertIn('Test body', message.alternatives[0][0])

    def test_disabled_preference_blocks_email_only(self):
        preference = NotificationPreference.objects.create(user=self.user)
        for kind, field in self.kinds.items():
            with self.subTest(kind=kind):
                setattr(preference, field, False)
                preference.save()
                self._notify(kind)
                self.assertEqual(len(mail.outbox), 0)
                self.assertTrue(Notification.objects.filter(user=self.user, kind=kind).exists())

    def test_system_kind_sends_no_email(self):
        self._notify(Notification.Kind.SYSTEM)
        self.assertEqual(len(mail.outbox), 0)

    def test_user_without_email_is_skipped(self):
        other = get_user_model().objects.create_user(
            username='no_mail', email='', password='pass12345',
        )
        self._notify(Notification.Kind.LIVE, user=other)
        self.assertEqual(len(mail.outbox), 0)


    def test_notify_many_respects_each_preference(self):
        other = get_user_model().objects.create_user(
            username='muted', email='muted@example.com', password='pass12345',
        )
        NotificationPreference.objects.create(user=other, email_live=False)
        with self.captureOnCommitCallbacks(execute=True):
            notify_many([self.user, other, self.user], Notification.Kind.LIVE, 'Live now')
        self.assertEqual([m.to for m in mail.outbox], [[self.user.email]])

    def test_update_preferences(self):
        preference = update_preferences(self.user, {'email_live': 'on'})
        self.assertTrue(preference.email_live)
        self.assertFalse(preference.email_assignment)
        self.assertFalse(preference.email_payment)
        self.assertFalse(preference.email_subscription)

    def test_preferences_view_saves_post(self):
        request = RequestFactory().post('/preferences/', {'email_payment': 'on'})
        request.user = self.user
        request._messages = mock.Mock()
        response = notification_preferences(request)
        self.assertEqual(response.status_code, 302)
        preference = NotificationPreference.objects.get(user=self.user)
        self.assertTrue(preference.email_payment)
        self.assertFalse(preference.email_live)


# ===========================================================================
# E16B: ربط الأحداث بالإشعارات
# ===========================================================================
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from groups.models import (
    CurriculumCategory,
    GroupAssignment,
    GroupLiveSession,
    GroupMembership,
    TeacherGroup,
)
from notifications.models import Notification
from notifications.services import notify_subscription_expiry
from payments.views import fulfill_payment


def _e16b_make_group(instructor):
    category = CurriculumCategory.objects.create(
        country='EG', stage='secondary', grade='grade-3'
    )
    return TeacherGroup.objects.create(teacher=instructor, category=category)


class E16BEventNotificationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.instructor = user_model.objects.create_user(
            username='e16b_instructor', password='pass12345', email='e16b_i@example.com',
            role='instructor',
        )
        self.student = user_model.objects.create_user(
            username='e16b_student', password='pass12345', email='e16b_s@example.com'
        )
        self.group = _e16b_make_group(self.instructor)

        GroupMembership.objects.create(group=self.group, student=self.student)
        self.client.force_login(self.instructor)

    def _post_scheduled_live(self):
        when = (timezone.now() + timezone.timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        return self.client.post(
            reverse('groups:create_live_session', kwargs={'group_id': self.group.id}),
            {
                'title': 'E16B live',
                'description': 'd',
                'mode': GroupLiveSession.MODE_CHOICES[0][0],
                'start_choice': 'schedule',
                'scheduled_at': when,
            },
        )

    def _post_now_live(self):
        with mock.patch('groups.views.create_room', return_value='room-e16b'):
            return self.client.post(
                reverse('groups:create_live_session', kwargs={'group_id': self.group.id}),
                {
                    'title': 'E16B live now',
                    'description': 'd',
                    'mode': GroupLiveSession.MODE_CHOICES[0][0],
                    'start_choice': 'now',
                },
            )

    def _post_assignment(self):
        due = (timezone.now() + timezone.timedelta(days=3)).strftime('%Y-%m-%dT%H:%M')
        return self.client.post(
            reverse('groups:create_group_assignment', kwargs={'group_id': self.group.id}),

            {'title': 'E16B hw', 'description': 'd', 'due_date': due, 'max_grade': '10'},
        )

    def test_scheduled_live_notifies_members_with_live_kind(self):
        response = self._post_scheduled_live()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Notification.objects.filter(user=self.student, kind=Notification.Kind.LIVE).count(), 1
        )
        self.assertFalse(Notification.objects.filter(user=self.instructor).exists())

    def test_instant_live_notifies_members_with_live_kind(self):
        response = self._post_now_live()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Notification.objects.filter(user=self.student, kind=Notification.Kind.LIVE).count(), 1
        )

    def test_assignment_notifies_members_with_assignment_kind(self):
        response = self._post_assignment()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Notification.objects.filter(
                user=self.student, kind=Notification.Kind.ASSIGNMENT
            ).count(),
            1,
        )

    def test_subscription_reminder_notifies_instructor_with_subscription_kind(self):
        subscription = SimpleNamespace(
            pk=1, group=SimpleNamespace(instructor=self.instructor), student=self.student
        )
        notify_subscription_expiry(subscription, urgent=False)
        notify_subscription_expiry(subscription, urgent=True)
        self.assertEqual(
            Notification.objects.filter(
                user=self.instructor, kind=Notification.Kind.SUBSCRIPTION
            ).count(),
            2,
        )

    def test_subscription_notify_failure_is_swallowed(self):
        subscription = SimpleNamespace(
            pk=1, group=SimpleNamespace(instructor=self.instructor), student=self.student
        )
        with mock.patch('notifications.services.notify', side_effect=RuntimeError('boom')):
            result = notify_subscription_expiry(subscription, urgent=False)
        self.assertIsNone(result)
        self.assertFalse(Notification.objects.exists())


    def _fulfill_group_payment(self, status='pending'):
        payment = mock.Mock()
        payment.status = status
        payment.purpose = 'group_subscription'
        payment.user = self.student
        with mock.patch('payments.views.PaymentEvent') as events, mock.patch(
            'payments.views._fulfill_group_subscription', return_value=True
        ), mock.patch('payments.views.ensure_invoice'):
            events.objects.filter.return_value.exists.return_value = False
            return fulfill_payment(payment)

    def test_payment_success_notifies_owner_with_payment_kind(self):
        self.assertTrue(self._fulfill_group_payment())
        self.assertEqual(
            Notification.objects.filter(user=self.student, kind=Notification.Kind.PAYMENT).count(),
            1,
        )

    def test_payment_already_paid_does_not_notify_twice(self):
        from payments.models import Payment

        self.assertTrue(self._fulfill_group_payment(status=Payment.Status.PAID))
        self.assertFalse(Notification.objects.filter(kind=Notification.Kind.PAYMENT).exists())

    def test_payment_notify_failure_does_not_break_fulfillment(self):
        with mock.patch('notifications.services.notify', side_effect=RuntimeError('boom')):
            self.assertTrue(self._fulfill_group_payment())
        self.assertFalse(Notification.objects.exists())


import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings

from notifications import whatsapp
from notifications.models import Notification, NotificationDelivery, NotificationPreference
from notifications.tasks import send_notification_email

WHATSAPP_SETTINGS = {
    'WHATSAPP_ENABLED': True,
    'WHATSAPP_TOKEN': 'test-token',
    'WHATSAPP_PHONE_NUMBER_ID': '123456',
    'WHATSAPP_API_VERSION': 'v20.0',
}


@override_settings(**WHATSAPP_SETTINGS)
class WhatsAppSendTemplateTests(TestCase):
    def _ok_response(self):
        context = MagicMock()
        context.__enter__.return_value.status = 200
        return context

    @patch('notifications.whatsapp.urllib.request.urlopen')
    def test_success_normalizes_phone_and_builds_payload(self, mock_urlopen):
        mock_urlopen.return_value = self._ok_response()
        ok, error = whatsapp.send_template('0101-234-5678', 'eduvia_live_reminder', ['Title', 'https://x.test'])

        self.assertTrue(ok)
        self.assertEqual(error, '')
        request = mock_urlopen.call_args[0][0]
        self.assertIn('graph.facebook.com/v20.0/123456/messages', request.full_url)
        payload = json.loads(request.data.decode('utf-8'))
        self.assertEqual(payload['to'], '201012345678')
        self.assertEqual(payload['template']['name'], 'eduvia_live_reminder')
        self.assertEqual(payload['template']['components'][0]['parameters'][0]['text'], 'Title')

    @patch('notifications.whatsapp.urllib.request.urlopen')
    def test_invalid_phone_rejected_before_call(self, mock_urlopen):
        for bad in ('', '123', '0123', 'abcdef', '01312345678'):
            ok, error = whatsapp.send_template(bad, 't', [])
            self.assertFalse(ok)
            self.assertEqual(error, 'invalid phone number')
        mock_urlopen.assert_not_called()

    @patch('notifications.whatsapp.urllib.request.urlopen')
    def test_http_error_returns_failure(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            'http://x.test', 400, 'Bad Request', {}, io.BytesIO(b'{"error": "bad template"}')
        )
        ok, error = whatsapp.send_template('01012345678', 't', [])
        self.assertFalse(ok)
        self.assertIn('HTTP 400', error)

    @patch('notifications.whatsapp.urllib.request.urlopen')
    def test_network_error_returns_failure(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError('timeout')
        ok, error = whatsapp.send_template('01012345678', 't', [])
        self.assertFalse(ok)
        self.assertIn('timeout', error)


    @override_settings(WHATSAPP_TOKEN='')
    @patch('notifications.whatsapp.urllib.request.urlopen')
    def test_missing_credentials(self, mock_urlopen):
        ok, error = whatsapp.send_template('01012345678', 't', [])
        self.assertFalse(ok)
        mock_urlopen.assert_not_called()


@override_settings(**WHATSAPP_SETTINGS)
class WhatsAppNotificationTaskTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='wa_student',
            email='wa_student@example.com',
            password='pass12345',
        )
        self.notification = Notification.objects.create(
            user=self.user,
            kind=Notification.Kind.LIVE,
            title='Live session starts soon',
            body='Join in 15 minutes',
            url='/live/1/',
        )

    def _enable_whatsapp(self):
        NotificationPreference.objects.update_or_create(
            user=self.user, defaults={'whatsapp_live': True}
        )

    @patch('notifications.tasks._get_phone', return_value='01012345678')
    @patch('notifications.whatsapp.send_template', return_value=(True, ''))

    def test_whatsapp_success_skips_email(self, mock_send, _mock_phone):
        self._enable_whatsapp()
        self.assertTrue(send_notification_email(self.notification.pk))
        mock_send.assert_called_once()
        self.assertEqual(len(mail.outbox), 0)
        delivery = NotificationDelivery.objects.get(notification=self.notification)
        self.assertEqual(delivery.channel, NotificationDelivery.Channel.WHATSAPP)
        self.assertTrue(delivery.ok)

    @patch('notifications.tasks._get_phone', return_value='01012345678')
    @patch('notifications.whatsapp.send_template', return_value=(False, 'HTTP 400: bad'))
    def test_whatsapp_failure_falls_back_to_email(self, mock_send, _mock_phone):
        self._enable_whatsapp()
        self.assertTrue(send_notification_email(self.notification.pk))
        mock_send.assert_called_once()
        self.assertEqual(len(mail.outbox), 1)
        whatsapp_delivery = NotificationDelivery.objects.get(
            notification=self.notification, channel=NotificationDelivery.Channel.WHATSAPP
        )
        self.assertFalse(whatsapp_delivery.ok)
        self.assertEqual(whatsapp_delivery.error, 'HTTP 400: bad')
        self.assertTrue(
            NotificationDelivery.objects.filter(
                notification=self.notification, channel=NotificationDelivery.Channel.EMAIL, ok=True
            ).exists()
        )

    @patch('notifications.tasks._get_phone', return_value='01012345678')
    @patch('notifications.whatsapp.send_template', return_value=(True, ''))
    def test_channel_closed_uses_email(self, mock_send, _mock_phone):
        NotificationPreference.objects.create(user=self.user, whatsapp_live=False)
        self.assertTrue(send_notification_email(self.notification.pk))

        mock_send.assert_not_called()
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(WHATSAPP_ENABLED=False)
    @patch('notifications.tasks._get_phone', return_value='01012345678')
    @patch('notifications.whatsapp.send_template', return_value=(True, ''))
    def test_disabled_globally_uses_email(self, mock_send, _mock_phone):
        self._enable_whatsapp()
        self.assertTrue(send_notification_email(self.notification.pk))
        mock_send.assert_not_called()
        self.assertEqual(len(mail.outbox), 1)

    @patch('notifications.tasks._get_phone', return_value='')
    @patch('notifications.whatsapp.send_template', return_value=(True, ''))
    def test_no_phone_uses_email(self, mock_send, _mock_phone):
        self._enable_whatsapp()
        self.assertTrue(send_notification_email(self.notification.pk))
        mock_send.assert_not_called()
        self.assertEqual(len(mail.outbox), 1)


class WhatsAppPhoneTests(TestCase):
    """accounts.User has no phone field; the number lives on the profile."""

    def test_the_phone_comes_from_the_profile(self):
        from accounts.models import Profile
        from notifications.tasks import _get_phone
        user = User.objects.create_user(username='wa-phone', password='x')
        self.assertEqual(_get_phone(user), '')
        Profile.objects.update_or_create(user=user, defaults={'phone_number': '01012345678'})
        self.assertEqual(_get_phone(user), '01012345678')
