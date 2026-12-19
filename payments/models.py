import uuid

from django.conf import settings
from django.db import models


# كود خصم بيتطبّق وقت شراء الكورس (نسبة مئوية أو مبلغ ثابت)
class Coupon(models.Model):
    class Kind(models.TextChoices):
        PERCENT = 'PERCENT', 'Percent'
        AMOUNT = 'AMOUNT', 'Amount'

    code = models.CharField(max_length=32, unique=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PERCENT)
    value = models.DecimalField(max_digits=8, decimal_places=2)
    currency = models.CharField(max_length=8, default='EGP')  # only meaningful for AMOUNT
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    max_uses = models.PositiveIntegerField(null=True, blank=True, help_text='Empty means unlimited')
    uses_count = models.PositiveIntegerField(default=0)
    min_amount = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.code

    @property
    def is_in_window(self):
        from django.utils import timezone
        now = timezone.now()
        if self.valid_from and now < self.valid_from:
            return False
        if self.valid_until and now > self.valid_until:
            return False
        return True


    @property
    def is_used_up(self):
        return self.max_uses is not None and self.uses_count >= self.max_uses

    @property
    def is_valid_now(self):
        return self.is_active and self.is_in_window and not self.is_used_up

    def discount_for(self, amount):
        """Money off for this amount: never above the amount, zero when under min_amount or not valid."""
        from decimal import Decimal, ROUND_HALF_UP
        amount = Decimal(amount)
        if not self.is_valid_now or amount <= 0 or amount < self.min_amount:
            return Decimal('0.00')
        if self.kind == self.Kind.PERCENT:
            off = (amount * self.value / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            off = Decimal(self.value)
        return max(min(off, amount), Decimal('0.00'))


# سجل استخدام الكود؛ الدفعة ممكن تكون فاضية مؤقتًا لحد ما الدفعة نفسها تتعمل
class CouponRedemption(models.Model):
    coupon = models.ForeignKey(Coupon, on_delete=models.CASCADE, related_name='redemptions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='coupon_redemptions')
    payment = models.ForeignKey('Payment', null=True, blank=True, on_delete=models.SET_NULL, related_name='coupon_redemptions')
    amount_before = models.DecimalField(max_digits=10, decimal_places=2)
    amount_after = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['coupon', 'user'])]


    def __str__(self):
        return f'{self.coupon} - {self.user}'


class Payment(models.Model):
    class Purpose(models.TextChoices):
        COURSE = 'course', 'Course'
        GROUP_SUBSCRIPTION = 'group_subscription', 'Group subscription'
        COMPETITION = 'competition', 'Competition'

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
    provider_order_id = models.CharField(max_length=64, blank=True)
    provider_txn_id = models.CharField(max_length=64, blank=True)
    raw_response = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'status'], name='payment_user_status_idx'),
            models.Index(fields=['paymob_order_id'], name='payment_paymob_order_idx'),
            models.Index(fields=['provider_order_id'], name='payment_provider_order_idx'),
        ]

    @property
    def provider_transaction_id(self):
        """Provider-neutral transaction id: the generic column first,
        then the legacy Paymob column for rows that predate it."""
        return self.provider_txn_id or self.paymob_transaction_id

    def __str__(self):
        return f'{self.id} - {self.amount} {self.currency} ({self.status})'


class PaymentEvent(models.Model):
    # سجل لكل ويبهوك وصل من Paymob بعد التحقق من الـ HMAC
    payment = models.ForeignKey(
        Payment,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='events',
    )
    event_type = models.CharField(max_length=50)
    payload = models.JSONField(default=dict, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed = models.BooleanField(default=False)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ['-received_at']

    def __str__(self):
        return f'{self.event_type} @ {self.received_at:%Y-%m-%d %H:%M:%S}'


class Invoice(models.Model):
    id = models.BigAutoField(primary_key=True)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name='invoice')
    number = models.CharField(max_length=32, unique=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    tax = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    def __str__(self):
        return self.number
