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
