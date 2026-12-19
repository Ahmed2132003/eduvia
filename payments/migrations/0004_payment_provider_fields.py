from django.db import migrations, models
from django.db.models import F


def backfill_provider_fields(apps, schema_editor):
    """Copy the Paymob columns into the generic ones with one UPDATE."""
    Payment = apps.get_model('payments', 'Payment')
    Payment.objects.update(
        provider_order_id=F('paymob_order_id'),
        provider_txn_id=F('paymob_transaction_id'),
    )


class Migration(migrations.Migration):

    dependencies = [
        ('payments', '0003_invoice'),
    ]

    operations = [
        migrations.AddField(
            model_name='payment',
            name='provider_order_id',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='payment',
            name='provider_txn_id',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(
                fields=['provider_order_id'],
                name='payment_provider_order_idx',
            ),
        ),
        # Reverse is a no-op: reversing the AddField operations above drops
        # the columns, so there is nothing to undo for the backfill itself.
        migrations.RunPython(backfill_provider_fields, migrations.RunPython.noop),
    ]
