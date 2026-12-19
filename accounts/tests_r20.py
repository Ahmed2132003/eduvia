# accounts/tests_r20.py
import base64
import io
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

import segno
from PIL import Image
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts import totp

User = get_user_model()

RAW_SECRET = 'JBSWY3DPEHPK3PXP'
GROUPED_SECRET = 'JBSW Y3DP EHPK 3PXP'


class ProvisioningUriTests(TestCase):
    def test_exact_uri_shape(self):
        uri = totp.provisioning_uri('jbsw y3dp ehpk 3pxp', 'sp-inst')
        self.assertEqual(
            uri,
            'otpauth://totp/Eduvia:sp-inst?secret=JBSWY3DPEHPK3PXP'
            '&issuer=Eduvia&algorithm=SHA1&digits=6&period=30',
        )

    def test_label_is_percent_encoded(self):
        uri = totp.provisioning_uri(RAW_SECRET, 'jo hn@x.test')
        self.assertIn('Eduvia:jo%20hn%40x.test?', uri)
        self.assertNotIn(' ', uri)
        self.assertNotIn('@', uri)


    def test_non_ascii_account_is_percent_encoded(self):
        uri = totp.provisioning_uri(RAW_SECRET, 'أحمد')
        self.assertTrue(uri.isascii())
        self.assertEqual(unquote(urlsplit(uri).path), '/Eduvia:أحمد')


class SetupPageQRTests(TestCase):
    def setUp(self):
        users = User.objects
        self.instructor = users.create_user(username='sp-inst', role='instructor')
        self.student = users.create_user(username='sp-plain')

        patchers = [
            patch('accounts.views.secret_store.key_configured', return_value=True),
            patch('accounts.views.secret_store.encrypt_secret', return_value='enc'),
            patch('accounts.views.totp.generate_secret', return_value=RAW_SECRET),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def _url(self):
        return reverse('accounts:2fa_setup')

    def test_page_has_qr_and_text_key_inside_step_one_card(self):
        self.client.force_login(self.instructor)
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 200)


        qr_png = response.context['qr_png']
        self.assertTrue(qr_png.startswith('data:image/png;base64,'))
        self.assertContains(response, 'class="ts-qr"')
        # A real PNG of the expected size, not an empty data URI.
        raw = base64.b64decode(qr_png.split(',', 1)[1])
        width, height = Image.open(io.BytesIO(raw)).size
        self.assertEqual(width, height)          # a square code
        self.assertGreaterEqual(width, 150)      # big enough to scan
        self.assertLessEqual(width, 320)
        self.assertContains(response, 'data-testid="totp-secret"')
        self.assertContains(response, GROUPED_SECRET)

        content = response.content.decode()
        card = content.index('class="ts-card"')
        qr = content.index('class="ts-qr"')
        key = content.index('data-testid="totp-secret"')
        self.assertTrue(card < qr < key)
        self.assertContains(response, 'role="img"')

    def test_qr_is_built_from_the_provisioning_uri(self):
        self.client.force_login(self.instructor)
        with patch('accounts.views.segno.make', wraps=segno.make) as make:
            self.client.get(self._url())

        make.assert_called_once()
        uri = make.call_args[0][0]
        self.assertTrue(uri.startswith('otpauth://totp/'))

        parts = urlsplit(uri)
        self.assertEqual(unquote(parts.path), '/Eduvia:sp-inst')
        query = parse_qs(parts.query)
        self.assertEqual(query['secret'], [RAW_SECRET])
        self.assertNotIn(' ', query['secret'][0])
        self.assertEqual(query['issuer'], ['Eduvia'])
        self.assertEqual(query['algorithm'], ['SHA1'])
        self.assertEqual(query['digits'], ['6'])
        self.assertEqual(query['period'], ['30'])


    def test_username_with_space_or_at_is_percent_encoded_in_the_label(self):
        odd = User.objects.create_user(username='jo hn@x.test', role='instructor')
        self.client.force_login(odd)
        with patch('accounts.views.segno.make', wraps=segno.make) as make:
            response = self.client.get(self._url())

        self.assertEqual(response.status_code, 200)
        uri = make.call_args[0][0]
        self.assertIn('Eduvia:jo%20hn%40x.test?', uri)
        self.assertNotIn(' ', uri)

    def test_no_qr_and_no_secret_when_the_server_key_is_missing(self):
        self.client.force_login(self.instructor)
        with patch('accounts.views.secret_store.key_configured', return_value=False), \
                patch('accounts.views.segno.make') as make:
            response = self.client.get(self._url())

        self.assertEqual(response.status_code, 200)
        make.assert_not_called()
        self.assertTrue(response.context['key_missing'])
        self.assertEqual(response.context['qr_png'], '')
        self.assertNotContains(response, 'data-testid="totp-secret"')
        self.assertNotContains(response, 'class="ts-qr"')

    def test_no_qr_when_two_step_is_already_enabled(self):
        self.instructor.totp_enabled = True
        self.instructor.save()
        self.client.force_login(self.instructor)
        # The 2FA middleware sends an unproven session to the code page.
        session = self.client.session
        session['totp_ok'] = True
        session.save()
        with patch('accounts.views.segno.make') as make:
            response = self.client.get(self._url())


        self.assertEqual(response.status_code, 200)
        make.assert_not_called()
        self.assertEqual(response.context['qr_png'], '')
        self.assertNotContains(response, 'class="ts-qr"')

    def test_instructor_page_renders_and_plain_student_is_redirected(self):
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.get(self._url()).status_code, 200)

        self.client.force_login(self.student)
        response = self.client.get(self._url())
        self.assertEqual(response.status_code, 302)
        self.assertIn('profile', response.url)
