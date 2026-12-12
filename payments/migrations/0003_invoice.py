from pathlib import Path

import django.db.models.deletion
from django.db import migrations, models

# اسم migration رقم 0002 بيتقرأ من الفولدر
PREVIOUS = sorted(Path(__file__).parent.glob('0002_*.py'))[0].stem


class Migration(migrations.Migration):

    dependencies = [
        ('payments', '0002_paymentevent'),
    ]

    operations = [
        migrations.CreateModel(
            name='Invoice',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('number', models.CharField(max_length=32, unique=True)),
                ('issued_at', models.DateTimeField(auto_now_add=True)),
                ('total', models.DecimalField(decimal_places=2, max_digits=10)),
                ('tax', models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ('payment', models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='invoice',
                    to='payments.payment',
                )),
            ],
        ),
    ]
