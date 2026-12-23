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
    # Set when a parent/guardian pays for a linked child: `user` is the payer
    # (receipt, gateway customer, proof uploads), `beneficiary` gets the grant.
    # Checked against an APPROVED GuardianLink at checkout (services.start_checkout).
    beneficiary = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='exam_orders_received',
    )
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
    # Promo / referral discount (apps/billing/promos.py). amount = list_price - discount_amount;
    # list_price is null on orders placed before promos existed (then amount was the list price).
    list_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    promo_code = models.ForeignKey('billing.PromoCode', on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='orders')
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
        indexes = [
            models.Index(fields=['status', '-created_at'], name='billing_order_status_when'),
            models.Index(fields=['status', 'paid_at'], name='billing_order_status_paid'),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name='billing_order_amount_positive'),
        ]

    def __str__(self):
        return f'{self.reference} — {self.currency} {self.amount} ({self.status})'

    @property
    def recipient(self):
        """The account the paid grant belongs to: the child for a gift, else the payer."""
        return self.beneficiary if self.beneficiary_id else self.user

    @property
    def recipient_id(self):
        return self.beneficiary_id or self.user_id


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


class CodeVendor(models.Model):
    """A shop, agent or school office that sells PassMark Online voucher cards.

    Active vendors marked ``show_publicly`` are listed on /vendors/ so
    candidates can find somewhere to buy a code. Contact person, notes and
    commission are for staff only and never leave the admin API.
    """
    TYPE_SHOP = 'shop'
    TYPE_AGENT = 'agent'
    TYPE_SCHOOL = 'school'
    TYPE_BOOKSHOP = 'bookshop'
    TYPE_MOBILE_MONEY = 'mobile_money'
    TYPE_OTHER = 'other'
    TYPE_CHOICES = [
        (TYPE_SHOP, _('Shop / Retail outlet')),
        (TYPE_AGENT, _('Individual sales agent')),
        (TYPE_SCHOOL, _('School / Coaching centre')),
        (TYPE_BOOKSHOP, _('Bookshop / Stationery')),
        (TYPE_MOBILE_MONEY, _('Mobile money agent')),
        (TYPE_OTHER, _('Other')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150)
    vendor_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_SHOP)
    contact_person = models.CharField(max_length=150)
    phone = models.CharField(max_length=32)
    alt_phone = models.CharField(max_length=32, blank=True, default='')
    whatsapp = models.CharField(max_length=32, blank=True, default='')
    email = models.EmailField(blank=True, default='')
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100, blank=True, default='')
    region = models.CharField(max_length=100, blank=True, default='',
                              help_text=_('District, province or state'))
    country = models.CharField(max_length=8, default='SL')
    landmark = models.CharField(max_length=200, blank=True, default='',
                                help_text=_('Directions, e.g. "opposite the main market"'))
    opening_hours = models.CharField(max_length=150, blank=True, default='')
    payment_methods = models.JSONField(default=list, blank=True,
                                       help_text=_('How buyers can pay this vendor'))
    business_reg_number = models.CharField(max_length=80, blank=True, default='')
    id_document_number = models.CharField(max_length=80, blank=True, default='',
                                          help_text=_('National ID / passport of the contact person'))
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    notes = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)
    show_publicly = models.BooleanField(default=True,
                                        help_text=_('List on the public "Where to buy" page'))
    # 256 px WebP re-encoded from the upload (apps.billing.vendors.save_logo).
    logo = models.ImageField(upload_to='vendors/logos/', blank=True, default='')
    users = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='code_vendors',
                                   help_text=_('Sales-role accounts that sell for this vendor'))
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_code_vendors'
        ordering = ['name']

    def __str__(self):
        return self.name


class VendorRemittance(models.Model):
    """Money a vendor hands over to PassMark Online for cards it sold.

    A vendor collects the card price from buyers, keeps its commission and
    owes the rest: balance = (sold value - commission) - remitted, per
    currency (``apps.billing.vendors.statement``). Rows are never edited or
    deleted; a mistake is voided with a reason, and both are audited.
    """
    METHOD_CHOICES = [
        ('cash', _('Cash')),
        ('orange_money', _('Orange Money')),
        ('afrimoney', _('Afrimoney')),
        ('bank_transfer', _('Bank transfer')),
        ('pos', _('POS / Card')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vendor = models.ForeignKey(CodeVendor, on_delete=models.PROTECT, related_name='remittances')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default='SLE')
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default='cash')
    reference = models.CharField(max_length=80, blank=True, default='')
    note = models.CharField(max_length=300, blank=True, default='')
    received_at = models.DateTimeField(default=timezone.now)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+')
    void_reason = models.CharField(max_length=300, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'billing_vendor_remittances'
        ordering = ['-received_at']

    def __str__(self):
        return f'{self.vendor} {self.currency} {self.amount}'


class PromoCode(models.Model):
    """A checkout discount code (apps/billing/promos.py).

    Staff codes are created at /admin-tools/billing/. A referral code is a
    PromoCode with `referral_owner` set: one per user, created on first view
    of /billing/refer/. A discount never makes an order free (at most
    MAX_PERCENT %, and a fixed discount always leaves MIN_PAYABLE_FRACTION of
    the price), so every grant still comes from a verified payment."""
    KIND_PERCENT = 'percent'
    KIND_FIXED = 'fixed'
    KIND_CHOICES = [(KIND_PERCENT, _('Percent off')), (KIND_FIXED, _('Fixed amount off'))]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=24, unique=True)
    description = models.CharField(max_length=200, blank=True)
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default=KIND_PERCENT)
    value = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, blank=True, help_text=_('Fixed codes only: the plan currency it applies to'))
    plans = models.ManyToManyField(ExamPlan, blank=True, related_name='promo_codes',
                                   help_text=_('Empty = every plan'))
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    max_redemptions = models.PositiveIntegerField(null=True, blank=True, help_text=_('Empty = unlimited'))
    max_per_user = models.PositiveSmallIntegerField(default=1)
    first_purchase_only = models.BooleanField(default=False)
    referral_owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                                          related_name='referral_code')
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_promo_codes'
        ordering = ['-created_at']
        constraints = [models.CheckConstraint(condition=Q(value__gt=0), name='billing_promo_value_positive')]

    def __str__(self):
        return self.code


class ReferralReward(models.Model):
    """The referrer's reward for one referred friend's first paid order. One
    per referee, ever. Revoked (with its grant) if that order is refunded."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    referrer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='referral_rewards')
    referee = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='referred_by_reward')
    order = models.OneToOneField(ExamOrder, on_delete=models.CASCADE, related_name='referral_reward')
    grant = models.OneToOneField('exambank.ExamAccessGrant', on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='referral_reward')
    reward_days = models.PositiveSmallIntegerField(default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'billing_referral_rewards'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.referrer_id} <- {self.referee_id}'


class SeatLicense(models.Model):
    """A school's bulk purchase of N seats on one plan (apps/billing/seats.py).

    An institution admin requests it (status 'invoiced', with a numbered
    pro-forma invoice PDF); the school pays by bank transfer and platform
    finance staff mark it paid. Only then can seats be assigned: each
    SeatAssignment mints one student's ExamAccessGrant (source='seat'),
    valid until `expires_at` (paid_at + plan.valid_days)."""
    STATUS_INVOICED = 'invoiced'
    STATUS_PAID = 'paid'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [(STATUS_INVOICED, _('Invoiced, awaiting payment')), (STATUS_PAID, _('Paid')),
                      (STATUS_CANCELLED, _('Cancelled'))]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice_number = models.CharField(max_length=24, unique=True)
    organization = models.ForeignKey('accounts.Organization', on_delete=models.PROTECT, related_name='seat_licenses')
    plan = models.ForeignKey(ExamPlan, on_delete=models.PROTECT, related_name='seat_licenses')
    seats = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_INVOICED, db_index=True)
    billing_contact = models.CharField(max_length=200, blank=True)
    purchase_order = models.CharField(max_length=80, blank=True)
    due_date = models.DateField(null=True, blank=True)
    payment_reference = models.CharField(max_length=120, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     related_name='+')
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    cancel_reason = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'billing_seat_licenses'
        ordering = ['-created_at']
        constraints = [models.CheckConstraint(condition=Q(seats__gt=0) & Q(amount__gt=0),
                                              name='billing_seat_license_positive')]

    def __str__(self):
        return f'{self.invoice_number} {self.organization_id} x{self.seats}'


class SeatAssignment(models.Model):
    """One seat of a SeatLicense given to one student. Unassigning revokes the
    grant and frees the seat (revoked_at set; a new row is made on reassign)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    license = models.ForeignKey(SeatLicense, on_delete=models.CASCADE, related_name='assignments')
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='seat_assignments')
    grant = models.OneToOneField('exambank.ExamAccessGrant', on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='seat_assignment')
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    assigned_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'billing_seat_assignments'
        ordering = ['-assigned_at']
        constraints = [models.UniqueConstraint(fields=['license', 'student'], condition=Q(revoked_at__isnull=True),
                                               name='uniq_active_seat_per_student_license')]

    def __str__(self):
        return f'{self.license_id} -> {self.student_id}'


class RefundRequest(models.Model):
    """A payer's request to get an order's money back (rules: apps/billing/refunds.py)."""
    STATUS_OPEN = 'open'
    STATUS_COMPLETED = 'completed'
    STATUS_DECLINED = 'declined'
    STATUS_CHOICES = [
        (STATUS_OPEN, _('Being checked')),
        (STATUS_COMPLETED, _('Refunded')),
        (STATUS_DECLINED, _('Declined')),
    ]
    REASON_CHANGED_MIND = 'changed_mind'
    REASON_DUPLICATE = 'duplicate'
    REASON_FAILED_CHARGE = 'failed_charge'
    REASON_CHOICES = [
        (REASON_CHANGED_MIND, _('I changed my mind')),
        (REASON_DUPLICATE, _('I was charged twice')),
        (REASON_FAILED_CHARGE, _('I was charged but did not get access')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(ExamOrder, on_delete=models.PROTECT, related_name='refund_requests')
    reason = models.CharField(max_length=16, choices=REASON_CHOICES)
    note = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_OPEN)
    # The provider's or bank's reference of the money sent back.
    payout_reference = models.CharField(max_length=160, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'billing_refund_requests'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', 'created_at'], name='billing_refund_status_when')]
        constraints = [models.UniqueConstraint(fields=['order'], condition=Q(status='open'),
                                               name='uniq_open_refund_per_order')]

    def __str__(self):
        return f'{self.order_id} ({self.status})'
