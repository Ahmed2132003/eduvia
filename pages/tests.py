from django.test import TestCase


class PublicPagesTests(TestCase):
    """الصفحات العامة تفتح لزائر غير مسجل"""

    def test_home_page_returns_200(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'pages/home.html')
        self.assertContains(response, '</html>')

    def test_about_page_returns_200(self):
        response = self.client.get('/about/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'data-i18n="nav_about"')
        self.assertContains(response, 'data-i18n="mission_title"')
        self.assertContains(response, '</html>')
        # الصفحة بترث base.html: مفيش <html> أو <footer> تاني جوه المحتوى
        self.assertNotContains(response, 'id="html-root"')
        self.assertEqual(response.content.count(b'<footer'), 1)

    def test_contact_us_page_returns_200(self):
        response = self.client.get('/contact_us/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'data-i18n="nav_contact"')
        self.assertContains(response, 'data-i18n="support_title"')
        self.assertContains(response, 'wa.me/201029102507')
        self.assertEqual(response.content.count(b'<footer'), 1)
