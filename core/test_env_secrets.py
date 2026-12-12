import os
import runpy
from unittest.mock import patch

from decouple import Config, RepositoryEmpty, UndefinedValueError
from django.conf import settings
from django.test import TestCase


REQUIRED_SECRETS = [
    'SECRET_KEY',
    'PAYMOB_API_KEY',
    'PAYMOB_MERCHANT_ID',
    'PAYMOB_INTEGRATION_ID',
    'PAYMOB_IFRAME_ID',
    'PAYMOB_HMAC_SECRET',
]


def example_env():
    env = {}
    with open(settings.BASE_DIR / '.env.example', encoding='utf-8') as example:
        for line in example:
            line = line.strip()
            if line and not line.startswith('#'):
                key, value = line.split('=', 1)
                env[key] = value
    return env


def load_settings(env):
    # RepositoryEmpty: الاختبار ميقراش ملف .env الحقيقي
    with patch.dict(os.environ, env, clear=True):
        with patch('decouple.config', Config(RepositoryEmpty())):
            return runpy.run_path(str(settings.BASE_DIR / 'Eduvia' / 'settings.py'))


class EnvSecretsTests(TestCase):
    def test_secrets_are_read_from_environment(self):
        env = example_env()
        loaded = load_settings(env)

        for name in REQUIRED_SECRETS:
            with self.subTest(name=name):
                self.assertEqual(loaded[name], env[name])

    def test_missing_secret_stops_startup(self):
        for name in REQUIRED_SECRETS:
            with self.subTest(name=name):
                env = example_env()
                del env[name]

                with self.assertRaisesMessage(UndefinedValueError, name):
                    load_settings(env)

    def test_debug_is_false_by_default(self):
        env = example_env()
        del env['DEBUG']

        self.assertIs(load_settings(env)['DEBUG'], False)

    def test_debug_can_be_enabled(self):
        env = example_env()
        env['DEBUG'] = 'True'

        self.assertIs(load_settings(env)['DEBUG'], True)
