"""DRF serializers for PassMark Online billing plans and orders."""
from rest_framework import serializers

from .models import BillingReceipt, ExamOrder, ExamPlan, RefundRequest


class ExamPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExamPlan
        fields = [
            'id',
            'code',
            'name',
            'description',
            'plan_kind',
            'billing_interval',
            'valid_days',
            'attempts_count',
            'price',
            'currency',
            'country_focus',
            'exam_types',
            'subjects',
            'is_featured',
            'is_active',
            'sort_order',
        ]


class BillingReceiptSerializer(serializers.ModelSerializer):
    class Meta:
        model = BillingReceipt
        fields = ['id', 'receipt_number', 'verification_token', 'issued_at']


class ExamOrderSerializer(serializers.ModelSerializer):
    plan = ExamPlanSerializer(read_only=True)
    plan_name = serializers.CharField(source='plan.name', read_only=True)
    receipt = BillingReceiptSerializer(read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    user_name = serializers.SerializerMethodField()
    beneficiary_name = serializers.SerializerMethodField()
    has_evidence = serializers.SerializerMethodField()
    refund = serializers.SerializerMethodField()

    class Meta:
        model = ExamOrder
        fields = [
            'id',
            'reference',
            'user',
            'user_email',
            'user_name',
            'beneficiary',
            'beneficiary_name',
            'plan',
            'plan_name',
            'grant',
            'amount',
            'currency',
            'gateway',
            'gateway_mode',
            'status',
            'is_test',
            'provider_transaction_id',
            'payer_phone',
            'payer_reference',
            'has_evidence',
            'refund',
            'rejection_reason',
            'paid_at',
            'created_at',
            'receipt',
        ]
        read_only_fields = fields

    def get_user_name(self, obj):
        return obj.user.get_full_name() or obj.user.email

    def get_beneficiary_name(self, obj):
        b = obj.beneficiary
        return (b.get_full_name() or b.display_identifier) if b else ''

    def get_refund(self, obj):
        """Latest request on this order, and the reasons the payer may still choose."""
        from .refunds import allowed_reasons
        labels = dict(RefundRequest.REASON_CHOICES)
        last = next(iter(obj.refund_requests.all()), None)
        return {
            'status': last.status if last else '',
            'status_label': str(last.get_status_display()) if last else '',
            'decision_note': last.decision_note if last and last.status == RefundRequest.STATUS_DECLINED else '',
            'reasons': [{'value': r, 'label': str(labels[r])} for r in allowed_reasons(obj)],
        }

    def get_has_evidence(self, obj):
        return bool(obj.evidence_file)


class RefundRequestSerializer(serializers.ModelSerializer):
    """Staff queue row."""
    reference = serializers.CharField(source='order.reference')
    user_email = serializers.EmailField(source='order.user.email')
    amount = serializers.DecimalField(source='order.amount', max_digits=12, decimal_places=2)
    currency = serializers.CharField(source='order.currency')
    gateway = serializers.CharField(source='order.gateway')
    order_status = serializers.CharField(source='order.status')
    payer_phone = serializers.CharField(source='order.payer_phone')
    provider_transaction_id = serializers.CharField(source='order.provider_transaction_id')
    reason_label = serializers.CharField(source='get_reason_display')
    status_label = serializers.CharField(source='get_status_display')
    rule_met = serializers.SerializerMethodField()

    class Meta:
        model = RefundRequest
        fields = ['id', 'reference', 'user_email', 'amount', 'currency', 'gateway', 'order_status', 'payer_phone',
                  'provider_transaction_id', 'reason', 'reason_label', 'note', 'status', 'status_label', 'rule_met',
                  'payout_reference', 'decision_note', 'decided_at', 'created_at']
        read_only_fields = fields

    def get_rule_met(self, obj):
        """For "changed my mind": False if an exam was started after the request
        (the 7 days count to the request date). None = staff must check the charge."""
        from .refunds import change_of_mind_open
        if obj.reason != RefundRequest.REASON_CHANGED_MIND or obj.status != RefundRequest.STATUS_OPEN:
            return None
        return change_of_mind_open(obj.order, now=obj.created_at)
