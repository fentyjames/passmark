from django.contrib import admin

from .models import BillingReceipt, CodeVendor, ExamOrder, ExamPlan, PaymentGatewayConfig, PaymentWebhookEvent, RefundRequest


@admin.register(ExamPlan)
class ExamPlanAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'plan_kind', 'billing_interval', 'price', 'currency', 'country_focus', 'is_active')
    list_filter = ('plan_kind', 'currency', 'country_focus', 'is_active')
    search_fields = ('name', 'code')


@admin.register(RefundRequest)
class RefundRequestAdmin(admin.ModelAdmin):
    """Read-only: decisions go through /admin-tools/billing/ (audited, ends the access)."""
    list_display = ('order', 'reason', 'status', 'payout_reference', 'created_at', 'decided_at')
    list_filter = ('status', 'reason')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ExamOrder)
class ExamOrderAdmin(admin.ModelAdmin):
    list_display = ('reference', 'user', 'plan', 'amount', 'currency', 'gateway', 'status', 'created_at')
    list_filter = ('status', 'gateway', 'currency', 'is_test')
    search_fields = ('reference', 'user__email', 'provider_transaction_id', 'payer_reference')
    readonly_fields = ('reference', 'created_at', 'updated_at', 'paid_at')


admin.site.register(BillingReceipt)
admin.site.register(PaymentGatewayConfig)
admin.site.register(PaymentWebhookEvent)


@admin.register(CodeVendor)
class CodeVendorAdmin(admin.ModelAdmin):
    list_display = ('name', 'vendor_type', 'contact_person', 'phone', 'city', 'country', 'is_active', 'show_publicly')
    list_filter = ('vendor_type', 'country', 'is_active', 'show_publicly')
    search_fields = ('name', 'contact_person', 'phone', 'email', 'city')
