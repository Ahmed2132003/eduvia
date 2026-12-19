from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import translation

from core.context_processors import language_context


class I18nSettingsTests(TestCase):
    def test_language_defaults(self):
        self.assertEqual(settings.LANGUAGE_CODE, 'en-us')
        self.assertEqual([code for code, _ in settings.LANGUAGES], ['ar', 'en'])
        self.assertTrue(settings.USE_I18N)

    def test_locale_paths_contains_project_locale(self):
        self.assertIn(
            str(settings.BASE_DIR / 'locale'),
            [str(path) for path in settings.LOCALE_PATHS],
        )

    def test_locale_middleware_right_after_session(self):
        middleware = list(settings.MIDDLEWARE)
        session = 'django.contrib.sessions.middleware.SessionMiddleware'
        locale = 'django.middleware.locale.LocaleMiddleware'
        self.assertIn(locale, middleware)
        self.assertEqual(middleware.index(locale), middleware.index(session) + 1)


class SetLanguageTests(TestCase):
    def test_set_language_to_english_sets_cookie(self):

        response = self.client.post(
            reverse('set_language'), {'language': 'en', 'next': '/'}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME].value, 'en')

    def test_set_language_ignores_unsupported_language(self):
        response = self.client.post(
            reverse('set_language'), {'language': 'fr', 'next': '/'}
        )
        # Django writes the cookie but ignores an unsupported code, so the active language stays put
        self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME].value, 'fr')
        self.assertEqual(translation.get_language(), 'en')


class LanguageContextProcessorTests(TestCase):
    def setUp(self):
        self.request = RequestFactory().get('/')

    def test_arabic_is_rtl(self):
        with translation.override('ar'):
            context = language_context(self.request)
        self.assertEqual(context['current_language'], 'ar')
        self.assertTrue(context['is_rtl'])

    def test_english_is_not_rtl(self):
        with translation.override('en'):
            context = language_context(self.request)
        self.assertEqual(context['current_language'], 'en')
        self.assertFalse(context['is_rtl'])


class BaseTemplateTests(TestCase):
    def _render(self, language):

        request = RequestFactory().get('/')
        request.user = AnonymousUser()
        with translation.override(language):
            return render_to_string('base.html', request=request)

    def test_arabic_renders_rtl(self):
        html = self._render('ar')
        self.assertIn('lang="ar"', html)
        self.assertIn('dir="rtl"', html)

    def test_english_renders_ltr(self):
        html = self._render('en')
        self.assertIn('lang="en"', html)
        self.assertIn('dir="ltr"', html)

    def test_language_switch_form_posts_to_set_language(self):
        html = self._render('ar')
        self.assertIn(reverse('set_language'), html)
        self.assertIn('name="language"', html)
        self.assertIn('csrfmiddlewaretoken', html)

    def test_switch_offers_only_the_other_language(self):
        html = self._render('ar')
        self.assertIn('value="en"', html)
        self.assertNotIn('value="ar"', html)
