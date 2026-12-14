from django.contrib import admin

from .models import BillingReceipt, ExamOrder, ExamPlan, PaymentGatewayConfig, PaymentWebhookEvent


@admin.register(ExamPlan)
class ExamPlanAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'plan_kind', 'billing_interval', 'price', 'currency', 'country_focus', 'is_active')
    list_filter = ('plan_kind', 'currency', 'country_focus', 'is_active')
    search_fields = ('name', 'code')


@admin.register(ExamOrder)
class ExamOrderAdmin(admin.ModelAdmin):
    list_display = ('reference', 'user', 'plan', 'amount', 'currency', 'gateway', 'status', 'created_at')
    list_filter = ('status', 'gateway', 'currency', 'is_test')
    search_fields = ('reference', 'user__email', 'provider_transaction_id', 'payer_reference')
    readonly_fields = ('reference', 'created_at', 'updated_at', 'paid_at')


admin.site.register(BillingReceipt)
admin.site.register(PaymentGatewayConfig)
admin.site.register(PaymentWebhookEvent)
