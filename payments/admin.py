from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'amount', 'currency', 'purpose', 'status', 'created_at')
    list_filter = ('status', 'purpose')
    list_select_related = ('user',)
    raw_id_fields = ('user',)


from django.contrib import admin, messages
from django.http import HttpResponse
from django.template import engines

from .models import Payment
from .refunds import RefundError, refund_payment, remaining_amount

REFUND_FORM_TEMPLATE = """<!DOCTYPE html>
<html lang="en" dir="ltr">
<head><meta charset="utf-8"><title>Refund payment</title></head>
<body style="font-family:sans-serif;max-width:480px;margin:40px auto">
<h1>Refund payment</h1>
<p>{{ payment.pk }} | {{ payment.user }} | available: {{ remaining }} {{ payment.currency }}</p>
<form method="post">
{% csrf_token %}
<input type="hidden" name="action" value="refund_selected">
<input type="hidden" name="_selected_action" value="{{ payment.pk }}">
<input type="hidden" name="index" value="0">
<p><label>Amount <input type="number" name="amount" step="0.01" min="0.01" max="{{ remaining|stringformat:'s' }}" value="{{ remaining|stringformat:'s' }}" required></label></p>
<p><label>Reason <input type="text" name="reason" maxlength="255" required></label></p>
<button type="submit" name="apply" value="1">Refund</button>
<a href="">Cancel</a>
</form>
</body>
</html>"""

_current_admin = admin.site._registry.get(Payment)
_BaseAdmin = type(_current_admin) if _current_admin else admin.ModelAdmin


class RefundablePaymentAdmin(_BaseAdmin):
    actions = [*(_BaseAdmin.actions or []), 'refund_selected']


    def has_refund_permission(self, request):
        return request.user.is_superuser

    @admin.action(description='Refund via Paymob', permissions=['refund'])
    def refund_selected(self, request, queryset):
        if queryset.count() != 1:
            self.message_user(request, 'اختار دفعة واحدة فقط للاسترداد.', messages.ERROR)
            return None
        payment = queryset.get()
        if 'apply' not in request.POST:
            template = engines['django'].from_string(REFUND_FORM_TEMPLATE)
            context = {'payment': payment, 'remaining': remaining_amount(payment)}
            return HttpResponse(template.render(context, request))
        try:
            event = refund_payment(payment, request.POST.get('amount', ''), request.POST.get('reason', ''))
        except RefundError as exc:
            self.message_user(request, str(exc), messages.ERROR)
            return None
        if event.error:
            self.message_user(request, event.error, messages.WARNING)
        else:
            self.message_user(request, 'تم الاسترداد بنجاح.', messages.SUCCESS)
        return None


if _current_admin:
    admin.site.unregister(Payment)
admin.site.register(Payment, RefundablePaymentAdmin)


# E43B: عرض قراءة فقط لسجل الأحداث (منها instructor_credit_failed). مفيش إصلاح ولا إعادة محاولة.
from .models import PaymentEvent  # noqa: E402


class PaymentEventReadOnlyAdmin(admin.ModelAdmin):
    list_display = ('id', 'error', 'payment', 'received_at')
    list_filter = ('event_type', 'processed')
    list_select_related = ('payment',)
    search_fields = ('payment__id', 'error')
    exclude = ('payload',)          # الـ payload ممكن يحتوي بيانات الدفع
    date_hierarchy = 'received_at'

    def get_queryset(self, request):
        return super().get_queryset(request).filter(event_type='instructor_credit_failed')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


if not admin.site.is_registered(PaymentEvent):
    admin.site.register(PaymentEvent, PaymentEventReadOnlyAdmin)
