"""Models for PassMark Online subscriptions, attempt packs, orders, gateways, and receipts."""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .storage import private_billing_storage


def generate_order_reference() -> str:
    today = timezone.now().strftime('%Y%m%d')
    short = uuid.uuid4().hex[:6].upper()
    return f'PMK-{today}-{short}'


def generate_receipt_token() -> str:
    return uuid.uuid4().hex


def evidence_upload_to(instance, filename):
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else 'bin'
    return f'orders/{instance.id}.{ext}'


class ExamPlan(models.Model):
    """Catalog item: either a time-based unlimited subscription or an N-attempt exam pack."""

    KIND_SUBSCRIPTION = 'subscription'
    KIND_PACK = 'pack'
    KIND_CHOICES = [
        (KIND_SUBSCRIPTION, _('Time Subscription (Unlimited Exams & Quizzes)')),
        (KIND_PACK, _('Exam Attempt Pack')),
    ]

    INTERVAL_WEEKLY = 'weekly'
    INTERVAL_MONTHLY = 'monthly'
    INTERVAL_TERMLY = 'termly'
    INTERVAL_ANNUAL = 'annual'
    INTERVAL_ONE_TIME = 'one_time'
    INTERVAL_CHOICES = [
        (INTERVAL_WEEKLY, _('Weekly (7 Days)')),
        (INTERVAL_MONTHLY, _('Monthly (30 Days)')),
        (INTERVAL_TERMLY, _('Termly (90 Days)')),
        (INTERVAL_ANNUAL, _('Annual (365 Days)')),
        (INTERVAL_ONE_TIME, _('One-Time Pack')),
    ]

    COUNTRY_CHOICES = [
        ('WA', _('West Africa (All Countries)')),
        ('SL', _('Sierra Leone')),
        ('NG', _('Nigeria')),
        ('GH', _('Ghana')),
        ('INTL', _('International')),
    ]

    CURRENCY_CHOICES = [
        ('SLE', 'SLE — Sierra Leonean Leone'),
        ('NGN', 'NGN — Nigerian Naira'),
        ('GHS', 'GHS — Ghanaian Cedi'),
        ('USD', 'USD — US Dollar'),
        ('GBP', 'GBP — British Pound'),
        ('EUR', 'EUR — Euro'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    plan_kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=KIND_SUBSCRIPTION)
    billing_interval = models.CharField(max_length=16, choices=INTERVAL_CHOICES, default=INTERVAL_MONTHLY)
    valid_days = models.PositiveIntegerField(default=30)
    attempts_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=_('Null for unlimited time subscriptions; >=1 for attempt packs.'),
    )
    price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    currency = models.CharField(max_length=3, choices=CURRENCY_CHOICES, default='SLE')
    country_focus = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    exam_types = models.JSONField(default=list, blank=True, help_text=_('Empty = all exam types'))
    subjects = models.JSONField(default=list, blank=True, help_text=_('Empty = all subjects'))
    is_featured = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=10)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_exam_plans'
        ordering = ['sort_order', 'currency', 'price']

    def __str__(self):
        return f'{self.name} ({self.currency} {self.price})'


class ExamOrder(models.Model):
    """Checkout order linking a user + ExamPlan to a payment gateway and minted ExamAccessGrant."""

    STATUS_PENDING = 'pending'
    STATUS_AWAITING_VERIFICATION = 'awaiting_verification'
    STATUS_PAID = 'paid'
    STATUS_FAILED = 'failed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_REFUNDED = 'refunded'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending Payment')),
        (STATUS_AWAITING_VERIFICATION, _('Awaiting Admin Verification')),
        (STATUS_PAID, _('Paid & Active')),
        (STATUS_FAILED, _('Failed')),
        (STATUS_CANCELLED, _('Cancelled')),
        (STATUS_REFUNDED, _('Refunded')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference = models.CharField(max_length=40, unique=True, db_index=True, default=generate_order_reference)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='exam_orders')
    organization = models.ForeignKey(
        'accounts.Organization',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exam_orders',
    )
    plan = models.ForeignKey(ExamPlan, on_delete=models.PROTECT, related_name='orders')
    grant = models.OneToOneField(
        'exambank.ExamAccessGrant',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='billing_order',
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3)
    gateway = models.CharField(max_length=32, db_index=True)
    gateway_mode = models.CharField(max_length=12, default='live')
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    is_test = models.BooleanField(default=False)

    provider_checkout_id = models.CharField(max_length=160, blank=True, db_index=True)
    provider_transaction_id = models.CharField(max_length=160, blank=True, db_index=True)
    provider_subscription_id = models.CharField(max_length=160, blank=True)

    payer_phone = models.CharField(max_length=32, blank=True)
    payer_reference = models.CharField(max_length=120, blank=True)
    evidence_file = models.FileField(upload_to=evidence_upload_to, storage=private_billing_storage, blank=True)

    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_exam_orders',
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_exam_orders'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name='billing_order_amount_positive'),
        ]

    def __str__(self):
        return f'{self.reference} — {self.currency} {self.amount} ({self.status})'


class PaymentGatewayConfig(models.Model):
    """Non-secret configuration and readiness test state per payment provider."""

    provider = models.CharField(max_length=32, unique=True)
    enabled = models.BooleanField(default=False)
    mode = models.CharField(max_length=12, default='sandbox')
    options = models.JSONField(default=dict, blank=True)
    last_tests = models.JSONField(default=dict, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_gateway_configs'
        ordering = ['provider']


class PaymentGatewaySecret(models.Model):
    """Fernet-encrypted API secrets for payment providers."""

    provider = models.CharField(max_length=32)
    mode = models.CharField(max_length=12)
    field = models.CharField(max_length=64)
    ciphertext = models.BinaryField()
    hint = models.CharField(max_length=12, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_gateway_secrets'
        constraints = [
            models.UniqueConstraint(fields=['provider', 'mode', 'field'], name='uniq_billing_gateway_secret'),
        ]


class PaymentWebhookEvent(models.Model):
    """Idempotency ledger for signed provider webhook deliveries."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=32)
    mode = models.CharField(max_length=12, default='live')
    event_id = models.CharField(max_length=160)
    event_type = models.CharField(max_length=120, blank=True)
    order = models.ForeignKey(ExamOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name='webhooks')
    outcome = models.CharField(max_length=64, blank=True)
    detail = models.CharField(max_length=300, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'billing_webhook_events'
        ordering = ['-received_at']
        constraints = [
            models.UniqueConstraint(fields=['provider', 'event_id'], name='uniq_billing_webhook_event'),
        ]


class BillingReceipt(models.Model):
    """Official tamper-evident payment receipt for an ExamOrder."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt_number = models.CharField(max_length=40, unique=True, db_index=True)
    order = models.OneToOneField(ExamOrder, on_delete=models.PROTECT, related_name='receipt')
    verification_token = models.CharField(max_length=64, unique=True, default=generate_receipt_token)
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'billing_receipts'
        ordering = ['-issued_at']

    def __str__(self):
        return self.receipt_number
