"# eduvia" 

## تشغيل الاختبارات

الاختبارات بتشتغل على SQLite في الذاكرة، ومش محتاجة Postgres ولا Redis.
من فولدر المشروع (اللي فيه `manage.py`) وبعد تفعيل البيئة الافتراضية:

```bash
python manage.py test --settings=Eduvia.settings_test
```

## متغيرات البيئة

> ⚠️ **تحذير:** لازم السيرفر يتظبط بكل المتغيرات دي **قبل** دمج الفرع ده، وإلا التطبيق مش هيقوم.

المتغيرات بتتقرأ من بيئة النظام أو من ملف `.env`. انسخ `.env.example` باسم `.env` وحط القيم الحقيقية. التشغيل المحلي والاختبارات محتاجينها كمان.

| المتغير | الوصف |
|---|---|
| `SECRET_KEY` | مفتاح Django، إجباري |
| `DEBUG` | اختياري، القيمة الافتراضية `False`. خليه `True` للتطوير المحلي بس |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | اتصال Postgres |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | إرسال الإيميلات |
| `REDIS_URL` | Redis الخاص بـ Celery و Channels |
| `PAYMOB_API_KEY`, `PAYMOB_MERCHANT_ID`, `PAYMOB_INTEGRATION_ID`, `PAYMOB_IFRAME_ID`, `PAYMOB_HMAC_SECRET` | بيانات Paymob، كلها إجبارية |
| `GEMINI_API_KEY` | الشات بوت |

لتوليد `SECRET_KEY` جديد:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

قبل النشر:
- استخدم `SECRET_KEY` جديد، مش القيمة القديمة اللي كانت في الكود.
- اتأكد إن ملفات `static` و `media` بيخدمها الـ web server، لأن Django مش بيخدمها عادةً مع `DEBUG=False`.
- اتأكد إن خدمات الويب و Celery كلها شايفة نفس المتغيرات.
