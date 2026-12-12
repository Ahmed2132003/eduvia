"# eduvia" 

## تشغيل الاختبارات

الاختبارات بتشتغل على SQLite في الذاكرة، ومش محتاجة Postgres ولا Redis.
من فولدر المشروع (اللي فيه `manage.py`) وبعد تفعيل البيئة الافتراضية:

```bash
python manage.py test --settings=Eduvia.settings_test
```
