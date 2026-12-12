from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'amount', 'currency', 'purpose', 'status', 'created_at')
    list_filter = ('status', 'purpose')
    list_select_related = ('user',)
    raw_id_fields = ('user',)
