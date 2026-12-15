from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='notification',
            name='kind',
            field=models.CharField(
                choices=[
                    ('system', 'System'),
                    ('course', 'Course'),
                    ('live', 'Live'),
                    ('assignment', 'Assignment'),
                    ('payment', 'Payment'),
                    ('subscription', 'Subscription'),
                ],
                default='system',
                max_length=20,
            ),
        ),
        migrations.CreateModel(
            name='NotificationPreference',
            fields=[

                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email_live', models.BooleanField(default=True)),
                ('email_assignment', models.BooleanField(default=True)),
                ('email_payment', models.BooleanField(default=True)),
                ('email_subscription', models.BooleanField(default=True)),
                ('user', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='notification_preference',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
        ),
    ]
