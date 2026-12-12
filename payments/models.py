import uuid

from django.conf import settings
from django.db import models


class Payment(models.Model):
    class Purpose(models.TextChoices):
        COURSE = 'course', 'Course'
        GROUP_SUBSCRIPTION = 'group_subscription', 'Group subscription'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PAID = 'paid', 'Paid'
        FAILED = 'failed', 'Failed'
        REFUNDED = 'refunded', 'Refunded'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='payments',
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='EGP')
    purpose = models.CharField(max_length=30, choices=Purpose.choices)
    object_id = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    provider = models.CharField(max_length=30, default='paymob')
    paymob_order_id = models.CharField(max_length=64, blank=True)
    paymob_transaction_id = models.CharField(max_length=64, blank=True)
    raw_response = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'status'], name='payment_user_status_idx'),
            models.Index(fields=['paymob_order_id'], name='payment_paymob_order_idx'),
        ]

    def __str__(self):
        return f'{self.id} - {self.amount} {self.currency} ({self.status})'
