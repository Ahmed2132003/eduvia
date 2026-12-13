"""إعدادات الاختبار المحلي (من غير Postgres ولا Redis).

python manage.py test --settings=Eduvia.settings_test
"""
import atexit
import os
import shutil
import tempfile

# Eduvia.settings بيقرا المتغيرات دي من غير default، فلازم قيم وهمية قبل الاستيراد
os.environ.setdefault('DB_NAME', 'test')
os.environ.setdefault('DB_USER', 'test')
os.environ.setdefault('DB_PASSWORD', 'test')
os.environ.setdefault('EMAIL_HOST_PASSWORD', 'test')
os.environ.setdefault('SECRET_KEY', 'eduvia-test-secret-key-not-for-production')
os.environ.setdefault('PAYMOB_API_KEY', 'test')
os.environ.setdefault('PAYMOB_MERCHANT_ID', 'test')
os.environ.setdefault('PAYMOB_INTEGRATION_ID', 'test')
os.environ.setdefault('PAYMOB_IFRAME_ID', 'test')
os.environ.setdefault('PAYMOB_HMAC_SECRET', 'test')

from Eduvia.settings import *  # noqa: E402,F401,F403

DEBUG = False
SECRET_KEY = 'eduvia-test-secret-key-not-for-production'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}

EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

CELERY_TASK_ALWAYS_EAGER = True

PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']


MEDIA_ROOT = tempfile.mkdtemp(prefix='eduvia_test_media_')
atexit.register(shutil.rmtree, MEDIA_ROOT, ignore_errors=True)


# E38: طبقة قنوات في الذاكرة للاختبارات
CHANNEL_LAYERS = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}
