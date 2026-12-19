import re

from django.contrib.auth import authenticate, get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class RegistrationConfirmationFlowTest(TestCase):
    def test_register_then_verify_code_activates_and_logs_in(self):
        response = self.client.post(reverse('accounts:register'), {
            'username': 'newstudent',
            'email': 'newstudent@example.com',
            'password1': 'Str0ng-Pass!word99',

            'password2': 'Str0ng-Pass!word99',
        })
        self.assertNotEqual(response.status_code, 500)

        user = User.objects.get(username='newstudent')
        self.assertFalse(user.is_active)

        self.assertEqual(len(mail.outbox), 1)
        match = re.search(r'\b(\d{6})\b', mail.outbox[0].body)
        self.assertIsNotNone(match, 'six-digit code not found in mail body')
        code = match.group(1)

        # self.client keeps the same session across both POSTs
        self.assertIn('temp_user_data', self.client.session)

        response = self.client.post(reverse('accounts:verify_code'), {'verification_code': code})

        self.assertNotEqual(response.status_code, 500)

        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertIn('_auth_user_id', self.client.session)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)


class ForgotPasswordFlowTest(TestCase):
    def test_password_reset_email_link_sets_new_password(self):
        user = User.objects.create_user(
            username='olduser',
            email='olduser@example.com',
            password='Old-Pass!word123',
        )


        response = self.client.post(
            reverse('accounts:password_reset'),
            {'email': 'olduser@example.com'},
        )
        self.assertEqual(response.status_code, 302)

        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn('/accounts/reset/', body)

        match = re.search(r'/accounts/reset/[^\s"<>]+', body)
        self.assertIsNotNone(match, 'reset link not found in mail body')
        link = match.group(0)

        # The token URL redirects to the 'set-password' intermediate URL
        response = self.client.get(link, follow=True)

        self.assertTrue(response.redirect_chain)
        self.assertEqual(response.status_code, 200)
        final_url = response.redirect_chain[-1][0]

        response = self.client.post(final_url, {
            'new_password1': 'Brand-New!pass456',
            'new_password2': 'Brand-New!pass456',
        })
        self.assertEqual(response.status_code, 302)

        user.refresh_from_db()
        self.assertIsNotNone(
            authenticate(username='olduser', password='Brand-New!pass456')
        )
        self.assertIsNone(
            authenticate(username='olduser', password='Old-Pass!word123')

        )
