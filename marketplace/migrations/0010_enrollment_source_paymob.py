from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("marketplace", "0009_remove_paymob"),
    ]

    operations = [
        migrations.AlterField(
            model_name="enrollment",
            name="source",
            field=models.CharField(
                choices=[
                    ("enrollment_code", "Enrollment Code"),
                    ("admin", "Admin"),
                    ("paymob", "Paymob"),
                ],
                max_length=24,
            ),
        ),
    ]
