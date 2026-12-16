"""DRF serializers for PassMark Online billing plans and orders."""
from rest_framework import serializers

from .models import BillingReceipt, ExamOrder, ExamPlan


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
    receipt = BillingReceiptSerializer(read_only=True)
    user_email = serializers.EmailField(source='user.email', read_only=True)
    user_name = serializers.SerializerMethodField()
    beneficiary_name = serializers.SerializerMethodField()
    has_evidence = serializers.SerializerMethodField()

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

    def get_has_evidence(self, obj):
        return bool(obj.evidence_file)
