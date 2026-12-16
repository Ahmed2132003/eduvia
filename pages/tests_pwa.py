"""E40 — PWA: manifest، service worker من الجذر، وتسجيل في الإنتاج بس.

الاختبارات دي بتقيس الحاجات اللي بتتكسر بصمت: نوع محتوى /sw.js (لو رجع HTML
المتصفح بيرفض التسجيل حتى لو الـ status 200)، الهيدر اللي بيوسّع النطاق،
وإن الأيقونات اللي الـ manifest بيشاور عليها موجودة فعلًا على الديسك.
"""
import json
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

STATIC_DIR = Path(settings.BASE_DIR) / 'static'


class ManifestTests(TestCase):
    def test_home_page_links_the_manifest_and_the_theme_colour(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('rel="manifest"', html)
        self.assertIn(reverse('web_manifest'), html)
        self.assertIn('name="theme-color"', html)
        self.assertIn('apple-touch-icon', html)

    def test_manifest_is_served_with_its_own_content_type(self):
        response = self.client.get('/manifest.webmanifest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/manifest+json')

    def test_manifest_parses_and_has_the_install_fields(self):
        response = self.client.get('/manifest.webmanifest')
        data = json.loads(response.content)
        for field in ('name', 'short_name', 'start_url', 'scope', 'display',
                      'theme_color', 'background_color', 'icons'):
            self.assertIn(field, data)
        self.assertEqual(data['display'], 'standalone')
        self.assertEqual(data['start_url'], '/')
        self.assertEqual(data['scope'], '/')

    def test_every_icon_the_manifest_names_exists_on_disk(self):
        data = json.loads(self.client.get('/manifest.webmanifest').content)
        self.assertGreaterEqual(len(data['icons']), 2)
        sizes = {icon['sizes'] for icon in data['icons']}
        self.assertIn('192x192', sizes)
        self.assertIn('512x512', sizes)
        for icon in data['icons']:
            path = STATIC_DIR / icon['src'].replace(settings.STATIC_URL, '', 1)
            self.assertTrue(path.exists(), f'{icon["src"]} is not on disk')


class ServiceWorkerTests(TestCase):
    def test_sw_is_served_as_javascript_not_html(self):
        response = self.client.get('/sw.js')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('application/javascript'))
        body = response.content.decode()
        self.assertNotIn('<html', body.lower())

    def test_sw_allows_the_root_scope_and_is_not_cached(self):
        response = self.client.get('/sw.js')
        self.assertEqual(response['Service-Worker-Allowed'], '/')
        self.assertEqual(response['Cache-Control'], 'no-cache')

    def test_sw_carries_the_release_id_and_never_caches_pages(self):
        with override_settings(PWA_RELEASE_ID='test-release-42'):
            body = self.client.get('/sw.js').content.decode()
        self.assertIn("const RELEASE = 'test-release-42';", body)
        self.assertNotIn('__PWA_RELEASE__', body)
        # اسم الكاش مبني على نفس الإصدار، وإلا النشر الجديد مابيكسرش الكاش
        self.assertIn("'eduvia-shell-' + RELEASE", body)
        # الصفحات بتتخدم network-first وبترجع صفحة offline، مش نسخة متخزنة
        self.assertIn("request.mode === 'navigate'", body)
        self.assertIn("const STATIC_BASE = '/static/';", body)
        self.assertIn("cache: 'reload'", body)
        # الرد المعاد توجيهه (صفحة login مثلًا) مابيتخزنش كأنه ملف static
        self.assertIn('!response.redirected', body)


class RegistrationTests(TestCase):
    def test_the_registration_script_is_loaded_in_production(self):
        with override_settings(DEBUG=False):
            html = self.client.get(reverse('home')).content.decode()
        self.assertIn('js/pwa.js', html)

    def test_the_registration_script_is_not_loaded_in_debug(self):
        with override_settings(DEBUG=True):
            html = self.client.get(reverse('home')).content.decode()
        self.assertNotIn('js/pwa.js', html)


class OfflinePageTests(TestCase):
    def test_offline_page_exists_and_is_self_contained(self):
        page = STATIC_DIR / 'offline.html'
        self.assertTrue(page.exists())
        html = page.read_text(encoding='utf-8')
        self.assertIn('dir="rtl"', html)
        # صفحة offline مش ممكن تعتمد على نطاق تاني: مفيش أي رابط خارجي
        self.assertNotIn('http://', html)
        self.assertNotIn('https://', html)
        self.assertNotIn('<script src=', html)
