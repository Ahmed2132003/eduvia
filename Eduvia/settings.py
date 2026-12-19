from pathlib import Path
import sys
import os
from decouple import config

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config('SECRET_KEY')
TOTP_ENCRYPTION_KEY = config('TOTP_ENCRYPTION_KEY', default='')

# Public origin of the site, used for canonical links, Open Graph and JSON-LD.
# Override with SITE_URL in the environment; never hardcode the host in templates.
SITE_URL = (config('SITE_URL', default='') or 'https://eduvia-learn.online').rstrip('/')

DEBUG = config('DEBUG', default=False, cast=bool)

ALLOWED_HOSTS = [
    'localhost',
    '127.0.0.1',
    'eduvia-learn.online',
    'www.eduvia-learn.online',
    '168.231.80.180',
]

CSRF_TRUSTED_ORIGINS = [
    'http://127.0.0.1:8000',
    'http://localhost:8000',
    'https://eduvia-learn.online',
    'https://www.eduvia-learn.online',
]

PAYMOB_API_KEY = config('PAYMOB_API_KEY')
PAYMOB_MERCHANT_ID = config('PAYMOB_MERCHANT_ID')
PAYMOB_INTEGRATION_ID = config('PAYMOB_INTEGRATION_ID')
PAYMOB_API_BASE_URL = 'https://accept.paymob.com/api'
PAYMOB_HMAC_SECRET = config('PAYMOB_HMAC_SECRET')

# XPay: the keys are not set yet, so every value defaults to '' and the
# client reports "not configured" instead of crashing.
XPXAY_API_KEY = config('XPXAY_API_KEY', default='')
XPXAY_BASE_URL = config('XPXAY_BASE_URL', default='')
XPXAY_WEBHOOK_SECRET = config('XPXAY_WEBHOOK_SECRET', default='')
XPXAY_MERCHANT_ID = config('XPXAY_MERCHANT_ID', default='')
PAYMOB_IFRAME_ID = config('PAYMOB_IFRAME_ID')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'backups',
    'django.contrib.sitemaps',
    'django_extensions',
    'accounts.apps.AccountsConfig',
    'courses.apps.CoursesConfig',
    'chatbot',
    'assistant',
    'pages',
    'competitions',
    'performance_analysis',
    'django_celery_beat',
    'projects',
    'channels',
    'skills_market',
    'mentorship',
    'workshops',
    'widget_tweaks',
    'rest_framework',                          # ✅ جديد
    'marketplace.apps.MarketplaceConfig',      # ✅ جديد
    'groups',
    'payments',
    'notifications.apps.NotificationsConfig',
    'parents.apps.ParentsConfig',
    'gamification.apps.GamificationConfig',
]

ASGI_APPLICATION = 'Eduvia.asgi.application'

# E38: طبقة القنوات الحقيقية (Redis) كافتراضي. طبقة الذاكرة موجودة في
# settings_test بس — لو استخدمناها في الإنتاج الشات هيشتغل جوه process واحد
# ويفقد الرسائل بين الـ workers في صمت.
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {
            'hosts': [config('REDIS_URL', default='redis://localhost:6379')],
        },
    },
}

CELERY_BROKER_URL = config('REDIS_URL', default='redis://localhost:6379')
CELERY_RESULT_BACKEND = config('REDIS_URL', default='redis://localhost:6379')
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'

LOGIN_URL = '/accounts/login/'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'accounts.middleware.TwoFactorMiddleware',
    'marketplace.middleware.StudentAccessMiddleware',  # ✅ جديد
]

ROOT_URLCONF = 'Eduvia.urls'
AUTH_USER_MODEL = 'accounts.User'

LANGUAGE_CODE = 'en-us'
USE_I18N = True

LANGUAGES = [
    ('ar', 'العربية'),
    ('en', 'English'),
]

LOCALE_PATHS = [BASE_DIR / 'locale']
USE_L10N = True

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates',],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.context_processors.language_context',
                'core.context_processors.unread_notifications',
                'core.context_processors.site_url',
                'core.context_processors.pwa_enabled',
            ],
        },
    },
]

WSGI_APPLICATION = 'Eduvia.wsgi.application'

# ✅ PostgreSQL — زي ما هو على الـ VPS
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME'),
        'USER': config('DB_USER'),
        'PASSWORD': config('DB_PASSWORD'),
        'HOST': config('DB_HOST', default='localhost'),
        'PORT': config('DB_PORT', default='5432'),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

TIME_ZONE = 'Africa/Cairo'
USE_TZ = True

# ── E36: سياسة الوصول صريحة في مكان واحد ────────────────────────────────
# window_days: مدة اعتبار الكورس "حديث" — نفس الرقم اللي كان متكرر في تلات موديولات.
# features: القاعدة الفعلية لكل ميزة. الفروق بين الميزات هنا هي اللي الكود بيعمله
# النهاردة بالحرف، مش قرار منتج جديد.
ACCESS_POLICY = {
    'window_days': 60,
    'features': {
        'performance_analysis': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        'projects': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        'skills_market': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        'workshops': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
        'chatbot': [
            'superuser', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment',
        ],
        'competitions': [
            'superuser', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment',
        ],
        # mentorship: same requirements as the four surfaces above. The old
        # profile_enrollment requirement read UserProfile.enrolled_courses, which
        # does not exist, so it locked out every paying student.
        'mentorship': [
            'superuser', 'staff', 'instructor_owner',
            'recent_course_enrollment', 'recent_marketplace_enrollment', 'recent_video_progress',
        ],
    },
}

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedStaticFilesStorage'

# E40: رقم إصدار الـ PWA. بيتغيّر مع كل نشر عشان كاش الـ service worker
# يتكسر، وبيتحقن في /sw.js عن طريق core/pwa.py. مش Date.now() ولا وقت
# تشغيل gunicorn: كل restart كان هيبقى "نشر جديد".
PWA_RELEASE_ID = config('PWA_RELEASE_ID', default='v1')

DEFAULT_FILE_STORAGE = 'django.core.files.storage.FileSystemStorage'
MEDIA_URL = '/media/'

# Video pipeline. ffmpeg/ffprobe must be on PATH unless these point elsewhere.
# Uploads over VIDEO_MAX_UPLOAD_BYTES or VIDEO_MAX_DURATION seconds are refused,
# output is capped at VIDEO_MAX_WIDTH x VIDEO_MAX_HEIGHT, and the thumbnail is
# taken VIDEO_THUMBNAIL_AT_SECONDS into the clip (earlier for short clips).
FFMPEG_BIN = config('FFMPEG_BIN', default='ffmpeg')
FFPROBE_BIN = config('FFPROBE_BIN', default='ffprobe')
VIDEO_PROCESS_TIMEOUT = config('VIDEO_PROCESS_TIMEOUT', default=3600, cast=int)
VIDEO_MAX_UPLOAD_BYTES = config('VIDEO_MAX_UPLOAD_BYTES', default=524288000, cast=int)
VIDEO_MAX_DURATION = config('VIDEO_MAX_DURATION', default=7200, cast=int)
VIDEO_MAX_WIDTH = config('VIDEO_MAX_WIDTH', default=1280, cast=int)
VIDEO_MAX_HEIGHT = config('VIDEO_MAX_HEIGHT', default=720, cast=int)
VIDEO_THUMBNAIL_AT_SECONDS = config('VIDEO_THUMBNAIL_AT_SECONDS', default=3, cast=int)
VIDEO_THUMBNAIL_HEIGHT = config('VIDEO_THUMBNAIL_HEIGHT', default=360, cast=int)
MEDIA_ROOT = '/data/media'

SESSION_COOKIE_SECURE = config('SESSION_COOKIE_SECURE', default=False, cast=bool)
CSRF_COOKIE_SECURE = config('CSRF_COOKIE_SECURE', default=False, cast=bool)
SESSION_ENGINE = 'django.contrib.sessions.backends.db'

SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=False, cast=bool)
SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=0, cast=int)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

GEMINI_API_KEY = config('GEMINI_API_KEY', default=None)
GEMINI_MODEL = config('GEMINI_MODEL', default='gemini-1.5-flash')
CHATBOT_DAILY_LIMIT = config('CHATBOT_DAILY_LIMIT', default=20, cast=int)
CHATBOT_CONTEXT_MAX_CHARS = config('CHATBOT_CONTEXT_MAX_CHARS', default=8000, cast=int)

# E42: lesson summaries and practice questions. Technical defaults, all overridable.
ASSISTANT_DAILY_GLOBAL_LIMIT = config('ASSISTANT_DAILY_GLOBAL_LIMIT', default=200, cast=int)
ASSISTANT_DAILY_USER_LIMIT = config('ASSISTANT_DAILY_USER_LIMIT', default=10, cast=int)
ASSISTANT_TIMEOUT_SECONDS = config('ASSISTANT_TIMEOUT_SECONDS', default=20, cast=int)
ASSISTANT_SOURCE_MAX_CHARS = config('ASSISTANT_SOURCE_MAX_CHARS', default=12000, cast=int)

# E43. Essay draft suggestions send student work to a third-party model provider.
# Keep this OFF until all of these exist: an approved provider and data-processing
# agreement, a notice to students that teachers may use such a tool, and a written
# school policy. When off, the endpoint answers 404 and the grading page shows
# nothing extra.
ASSISTANT_ESSAY_DRAFTS_ENABLED = config('ASSISTANT_ESSAY_DRAFTS_ENABLED', default=False, cast=bool)
# The local study plan never calls a provider; this is its own per-user daily gate.
ASSISTANT_PLAN_DAILY_LIMIT = config('ASSISTANT_PLAN_DAILY_LIMIT', default=10, cast=int)
ASSISTANT_PLAN_TIMEZONE = 'Africa/Cairo'
# Usage events (metadata only) older than this are deleted on the next write.
ASSISTANT_EVENT_RETENTION_DAYS = config('ASSISTANT_EVENT_RETENTION_DAYS', default=90, cast=int)

EMAIL_BACKEND = config('EMAIL_BACKEND', default='django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='creativitycode78@gmail.com')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='Creativity Code <creativitycode78@gmail.com>')

# ---------------------------------------------------------------------------
# Part 23 (المرحلة الثانية — البث المباشر): إعدادات مزود الـ WebRTC
# (LiveKit). القرار المعماري الكامل لاختيار LiveKit تحديدًا موثق في
# PROGRESS_PART22.md (Part 22).
#
# القيم الافتراضية فاضية عمدًا — مفيش أي مفتاح/سيكرت حقيقي مكتوب هنا في
# الكود. لازم تتظبط فعليًا كمتغيرات بيئة (.env) قبل ما
# groups/live_provider.py يقدر يشتغل فعليًا.
LIVEKIT_URL = config('LIVEKIT_URL', default='')
LIVEKIT_API_KEY = config('LIVEKIT_API_KEY', default='')
LIVEKIT_API_SECRET = config('LIVEKIT_API_SECRET', default='')

# Part 26 (نسخة معدّلة — Manual Recording Upload): حد أقصى لحجم فيديو
# التسجيل اللي المدرس بيرفعه يدويًا بعد ما اللايف يخلص، بالميجابايت.
GROUP_LIVE_RECORDING_MAX_UPLOAD_MB = config(
    'GROUP_LIVE_RECORDING_MAX_UPLOAD_MB', default=1024, cast=int,
)

# ✅ جديد — encoding fix
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'stream': 'ext://sys.stdout',  # ✅ جديد
        },
        'file': {
            'class': 'logging.FileHandler',
            'filename': 'debug.log',
        },
    },
    'loggers': {
        '': {
            'handlers': ['console', 'file'],
            'level': 'INFO',
            'propagate': True,
        },
    },
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'eduvia-default',
    }
}


# WhatsApp Cloud API (إشعارات واتساب)
WHATSAPP_TOKEN = config('WHATSAPP_TOKEN', default='')
WHATSAPP_PHONE_NUMBER_ID = config('WHATSAPP_PHONE_NUMBER_ID', default='')
WHATSAPP_API_VERSION = config('WHATSAPP_API_VERSION', default='v20.0')
WHATSAPP_ENABLED = config('WHATSAPP_ENABLED', default=False, cast=bool)
