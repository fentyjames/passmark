"""Exam access codes (docs/exam_bank.md "Exam access").

create(actor, ...) -> (code_row, plain)   plain shown once, stored as HMAC
redeem(user, visitor, plain, request)    -> ExamAccessGrant
revoke(actor, code, reason, request)     -> code_row

Codes use the class-join alphabet (no O/0/I/1/L), 10 characters shown as
XXXXX-XXXXX. Redemption counts only *failed* lookups per IP (cache counter,
own key prefix, same budget as class join codes) and answers one generic
'code_invalid' for unknown / expired / revoked / used-up / wrong-school
codes; the audit row of a refused real code records the specific reason.
One redemption per holder (unique grant per code + holder); the code row is
locked while it is redeemed. Plain codes are never logged or audited.
"""
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.core.keys import data_key
from .code_alphabet import JOIN_ALPHABET, normalise_code

from ..models import EXAM_TYPES, ExamAccessCode, ExamAccessGrant

CODE_LENGTH = 10
ATTEMPTS_PER_WINDOW = 10
ATTEMPT_WINDOW_SECONDS = 600
MAX_REDEMPTIONS = 100000
MIN_SLE_SALE_PRICE = Decimal('2.00')
# A sales-staff card sold without a linked plan is the SLE starter pass
# (mirrors the seeded 'sl-single-exam-2sle' plan): 1 attempt, <= 30 days.
SALES_PLANLESS_ATTEMPTS = 1
SALES_PLANLESS_VALID_DAYS = 30


def _is_sales_actor(actor) -> bool:
    return bool(
        actor is not None
        and getattr(actor, 'role', '') == 'sales'
        and not getattr(actor, 'is_superuser', False)
    )

ALLOWED_SALE_CURRENCIES = ('SLE', 'NGN', 'GHS', 'USD', 'GBP', 'EUR')
ALLOWED_PAYMENT_METHODS = {
    ExamAccessCode.PAYMENT_CASH,
    ExamAccessCode.PAYMENT_ORANGE_MONEY,
    ExamAccessCode.PAYMENT_AFRIMONEY,
    ExamAccessCode.PAYMENT_BANK_TRANSFER,
    ExamAccessCode.PAYMENT_POS,
}


class CodeError(Exception):
    def __init__(self, code, http=400, field=None):
        super().__init__(code)
        self.code = code
        self.http = http
        self.field = field


def _now():
    return timezone.now()


def code_hash(normalised) -> str:
    return salted_hmac('passmark.exambank.access_code', normalised, secret=data_key(), algorithm='sha256').hexdigest()


def normalise(raw) -> str:
    # Codes are letters and digits only, so anything else a copy-paste picks up
    # (dashes, spaces, a trailing full stop, quotes, a line break) is dropped.
    return ''.join(c for c in normalise_code(raw) if c.isascii() and c.isalnum())


def display(plain) -> str:
    return f'{plain[:5]}-{plain[5:]}'


# ── IP throttle for failed lookups (parameterised copy of curriculum.join) ──

def _attempt_key(ip):
    return f'exam-code-failures:{ip or "unknown"}'


def attempt_allowed(ip) -> bool:
    return (cache.get(_attempt_key(ip)) or 0) < ATTEMPTS_PER_WINDOW


def record_failed_lookup(ip):
    key = _attempt_key(ip)
    if cache.add(key, 1, ATTEMPT_WINDOW_SECONDS):
        return
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, ATTEMPT_WINDOW_SECONDS)


# ── Rules & Sales Ledger ───────────────────────────────────────────────

def _parse_price(raw, currency: str) -> Decimal:
    if raw in (None, '') or isinstance(raw, bool):
        raise CodeError('invalid_sale_price', field='sale_price')
    try:
        val = Decimal(str(raw).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise CodeError('invalid_sale_price', field='sale_price')
    if not val.is_finite() or val.as_tuple().exponent < -2:
        raise CodeError('invalid_sale_price', field='sale_price')
    val = val.quantize(Decimal('0.01'))
    if currency == 'SLE' and val < MIN_SLE_SALE_PRICE:
        raise CodeError('price_below_minimum_sle', field='sale_price')
    if currency != 'SLE' and val <= Decimal('0.00'):
        raise CodeError('invalid_sale_price', field='sale_price')
    return val


def clean_sale_fields(
    actor=None,
    *,
    sale_status=None,
    sale_price=None,
    sale_currency=None,
    payment_method=None,
    buyer_name='',
    buyer_phone='',
    sale_reference='',
    plan=None,
    code_type=ExamAccessCode.TYPE_LIMITED,
    buyer_email='',
) -> dict:
    actor_is_sales = bool(
        actor is not None
        and getattr(actor, 'role', '') == 'sales'
        and not getattr(actor, 'is_superuser', False)
    )
    if sale_status in (None, ''):
        st = ExamAccessCode.SALE_SOLD if actor_is_sales else ExamAccessCode.SALE_COMPLIMENTARY
    else:
        st = str(sale_status).strip().lower()

    if actor_is_sales and st != ExamAccessCode.SALE_SOLD:
        raise CodeError('sales_requires_paid_code', http=403, field='sale_status')

    if st not in (
        ExamAccessCode.SALE_COMPLIMENTARY,
        ExamAccessCode.SALE_UNSOLD,
        ExamAccessCode.SALE_SOLD,
    ):
        raise CodeError('invalid_sale_status', field='sale_status')

    if st == ExamAccessCode.SALE_COMPLIMENTARY:
        return {
            'sale_status': ExamAccessCode.SALE_COMPLIMENTARY,
            'sale_price': None,
            'sale_currency': 'SLE',
            'payment_method': '',
            'buyer_name': '',
            'buyer_phone': '',
            'buyer_email': '',
            'sale_reference': '',
            'sold_by': None,
            'sold_at': None,
        }

    if code_type == ExamAccessCode.TYPE_UNLIMITED_SHARED:
        raise CodeError('paid_code_single_buyer_only', field='code_type')

    curr = str(sale_currency or (plan.currency if plan else 'SLE')).strip().upper()
    if curr not in ALLOWED_SALE_CURRENCIES:
        raise CodeError('invalid_sale_currency', field='sale_currency')

    raw_price = sale_price if sale_price not in (None, '') else (plan.price if plan else None)
    price = _parse_price(raw_price, curr)

    if actor_is_sales:
        # Sales staff must not discount entitlements: a plan-linked card sells
        # at or above the plan price in the plan's own currency; a plan-less
        # card is the SLE starter pass only (see clean_rules for its limits).
        if plan is not None:
            if curr != plan.currency.upper() or price < plan.price:
                raise CodeError('price_below_plan', field='sale_price')
        elif curr != 'SLE':
            raise CodeError('sales_plan_required', http=403, field='plan')

    if st == ExamAccessCode.SALE_SOLD:
        pm = str(payment_method or '').strip().lower()
        if pm not in ALLOWED_PAYMENT_METHODS:
            raise CodeError('payment_method_required', field='payment_method')
        return {
            'sale_status': ExamAccessCode.SALE_SOLD,
            'sale_price': price,
            'sale_currency': curr,
            'payment_method': pm,
            'buyer_name': ' '.join(str(buyer_name or '').split())[:150],
            'buyer_phone': str(buyer_phone or '').strip()[:32],
            'buyer_email': _clean_email(buyer_email),
            'sale_reference': str(sale_reference or '').strip()[:80],
            'sold_by': actor if getattr(actor, 'pk', None) else None,
            'sold_at': _now(),
            'sale_receipt_number': new_receipt_number(),
        }

    return {
        'sale_status': ExamAccessCode.SALE_UNSOLD,
        'sale_price': price,
        'sale_currency': curr,
        'payment_method': '',
        'buyer_name': '',
        'buyer_phone': '',
        'buyer_email': '',
        'sale_reference': '',
        'sold_by': None,
        'sold_at': None,
    }


def _clean_email(raw):
    from django.core.validators import validate_email
    v = str(raw or '').strip().lower()[:254]
    if not v:
        return ''
    try:
        validate_email(v)
    except DjangoValidationError:
        raise CodeError('invalid_buyer_email', field='buyer_email')
    return v


def new_receipt_number() -> str:
    return f"PMV-{timezone.localtime():%Y%m%d}-{uuid.uuid4().hex[:8].upper()}"


def clean_rules(*, actor=None, exam_types=None, subjects=None, max_redemptions=1, attempts_per_redemption=1,
                valid_days=None, expires_at=None, code_category=None, code_type=None,
                starts_at=None, plan=None, sale_status=None, sale_price=None,
                sale_currency=None, payment_method=None, buyer_name='',
                buyer_phone='', sale_reference='', buyer_email='') -> dict:
    """Validate the rule and sales fields of a new code. If `plan` is linked, inherits its entitlements by default."""
    resolved_plan = None
    if plan not in (None, ''):
        from apps.billing.models import ExamPlan
        if isinstance(plan, ExamPlan):
            resolved_plan = plan
        else:
            try:
                plan_uuid = uuid.UUID(str(plan).strip())
                resolved_plan = ExamPlan.objects.filter(pk=plan_uuid, is_active=True).first()
            except (DjangoValidationError, ValueError, TypeError, AttributeError):
                resolved_plan = None
            if resolved_plan is None:
                raise CodeError('invalid_plan', field='plan')
        if not exam_types and resolved_plan.exam_types:
            exam_types = list(resolved_plan.exam_types)
        if not subjects and resolved_plan.subjects:
            subjects = list(resolved_plan.subjects)
        if valid_days in (None, '') and resolved_plan.valid_days:
            valid_days = resolved_plan.valid_days
        if resolved_plan.plan_kind == ExamPlan.KIND_SUBSCRIPTION:
            attempts_per_redemption = None
            code_category = code_category or ExamAccessCode.CATEGORY_SUBSCRIPTION
        else:
            attempts_per_redemption = resolved_plan.attempts_count or attempts_per_redemption
            code_category = code_category or ExamAccessCode.CATEGORY_EXAM
    types = []
    for t in exam_types or []:
        t = str(t).strip().upper()
        if t not in EXAM_TYPES:
            raise CodeError('invalid_exam_type', field='exam_types')
        if t not in types:
            types.append(t)
    subs = []
    for s in subjects or []:
        s = ' '.join(str(s).split())[:100]
        if s and s.lower() not in {x.lower() for x in subs}:
            subs.append(s)
    if len(subs) > 50:
        raise CodeError('too_many_subjects', field='subjects')

    def _int(v, lo, hi, field, allow_none=False):
        if v in (None, '') and allow_none:
            return None
        try:
            v = int(v)
        except (TypeError, ValueError):
            raise CodeError('invalid_number', field=field)
        if not lo <= v <= hi:
            raise CodeError('invalid_number', field=field)
        return v

    cat = str(code_category or ExamAccessCode.CATEGORY_EXAM).strip().lower()
    if cat not in (ExamAccessCode.CATEGORY_EXAM, ExamAccessCode.CATEGORY_SUBSCRIPTION):
        cat = ExamAccessCode.CATEGORY_EXAM

    typ = str(code_type or ExamAccessCode.TYPE_LIMITED).strip().lower()
    if typ not in (ExamAccessCode.TYPE_UNLIMITED_SHARED, ExamAccessCode.TYPE_UNLIMITED_SINGLE, ExamAccessCode.TYPE_LIMITED):
        typ = ExamAccessCode.TYPE_LIMITED

    if _is_sales_actor(actor):
        # Entitlement size is never client-chosen by sales staff.
        if resolved_plan is not None:
            from apps.billing.models import ExamPlan
            types = list(resolved_plan.exam_types or [])
            subs = list(resolved_plan.subjects or [])
            valid_days = resolved_plan.valid_days or valid_days
            if resolved_plan.plan_kind == ExamPlan.KIND_SUBSCRIPTION:
                if typ != ExamAccessCode.TYPE_UNLIMITED_SHARED:
                    typ = ExamAccessCode.TYPE_UNLIMITED_SINGLE
                attempts_per_redemption = None
            else:
                if typ != ExamAccessCode.TYPE_UNLIMITED_SHARED:
                    typ = ExamAccessCode.TYPE_LIMITED
                attempts_per_redemption = resolved_plan.attempts_count or 1
        else:
            if typ == ExamAccessCode.TYPE_UNLIMITED_SINGLE:
                raise CodeError('sales_plan_required', http=403, field='plan')
            attempts_per_redemption = SALES_PLANLESS_ATTEMPTS
            if valid_days in (None, ''):
                valid_days = SALES_PLANLESS_VALID_DAYS
            else:
                try:
                    too_long = int(valid_days) > SALES_PLANLESS_VALID_DAYS
                except (TypeError, ValueError):
                    raise CodeError('invalid_number', field='valid_days')
                if too_long:
                    raise CodeError('sales_limit_exceeded', http=403, field='valid_days')

    sale_fields = clean_sale_fields(
        actor,
        sale_status=sale_status,
        sale_price=sale_price,
        sale_currency=sale_currency,
        payment_method=payment_method,
        buyer_name=buyer_name,
        buyer_phone=buyer_phone,
        sale_reference=sale_reference,
        plan=resolved_plan,
        code_type=typ,
        buyer_email=buyer_email,
    )

    actor_is_sales = bool(
        actor is not None
        and getattr(actor, 'role', '') == 'sales'
        and not getattr(actor, 'is_superuser', False)
    )

    # Configure defaults according to code_type & sale_status
    if typ == ExamAccessCode.TYPE_UNLIMITED_SHARED:
        max_red = None
    elif typ == ExamAccessCode.TYPE_UNLIMITED_SINGLE:
        max_red = 1
        attempts_per_redemption = None
    elif actor_is_sales:
        max_red = 1
    else:
        max_red = _int(max_redemptions if max_redemptions not in (None, '') else 1, 1, MAX_REDEMPTIONS,
                       'max_redemptions', allow_none=True)
        if max_red is None and sale_fields['sale_status'] != ExamAccessCode.SALE_COMPLIMENTARY:
            max_red = 1

    return {
        'plan': resolved_plan,
        'exam_types': types, 'subjects': subs,
        'code_category': cat,
        'code_type': typ,
        'max_redemptions': max_red,
        'attempts_per_redemption': _int(attempts_per_redemption, 1, 1000, 'attempts_per_redemption',
                                        allow_none=True),
        'valid_days': _int(valid_days, 1, 730, 'valid_days', allow_none=True),
        'starts_at': starts_at,
        'expires_at': expires_at,
        **sale_fields,
    }


def status_of(code, now=None) -> str:
    now = now or _now()
    if code.revoked_at:
        return 'revoked'
    if code.max_redemptions is not None and code.redemptions >= code.max_redemptions:
        return 'used_up'
    if not code.is_active:
        return 'deactivated'
    if code.expires_at and code.expires_at <= now:
        return 'expired'
    if code.starts_at and code.starts_at > now:
        return 'pending_activation'
    if getattr(code, 'sale_status', ExamAccessCode.SALE_COMPLIMENTARY) == ExamAccessCode.SALE_UNSOLD:
        return 'unsold'
    return 'active'


def create(actor, *, organization=None, label='', request=None, **rules):
    """-> (ExamAccessCode, plain code 'XXXXX-XXXXX').

    Only a keyed hash and the last three characters are stored. The plain
    code exists only in this return value: the caller shows it once (and may
    print vouchers from it straight away, see ``rows_for_plain_codes``).
    The audit row records the hint, never the code.
    """
    from apps.accounts.audit_chain import record_admin_action
    cleaned = clean_rules(actor=actor, **rules)
    if cleaned['expires_at'] is not None and cleaned['expires_at'] <= _now():
        raise CodeError('expires_in_past', field='expires_at')
    if (cleaned.get('starts_at') is not None and cleaned.get('expires_at') is not None
            and cleaned['expires_at'] <= cleaned['starts_at']):
        raise CodeError('expires_before_start', field='expires_at')

    from . import code_vault
    # Stock and sold cards keep an encrypted copy (print later / send to buyer).
    is_stock = cleaned.get('sale_status') in (ExamAccessCode.SALE_UNSOLD, ExamAccessCode.SALE_SOLD)
    for _i in range(20):
        plain = ''.join(secrets.choice(JOIN_ALPHABET) for _j in range(CODE_LENGTH))
        display_plain = display(plain)
        try:
            with transaction.atomic():
                row = ExamAccessCode.objects.create(
                    code_hash=code_hash(plain), code_hint=plain[-3:],
                    code_ciphertext=code_vault.seal(display_plain) if is_stock else '',
                    label=str(label or '')[:150], organization=organization,
                    created_by=actor if getattr(actor, 'pk', None) else None,
                    **cleaned)
            break
        except IntegrityError:
            continue
    else:   # pragma: no cover - 31^10 codes
        raise CodeError('could_not_create', 500)
    record_admin_action(actor, 'EXAM_CODE_CREATE', 'exam_access_code', str(row.pk), request=request,
                        after={'hint': row.code_hint, 'label': row.label,
                               'category': row.code_category, 'type': row.code_type,
                               'sale_status': row.sale_status,
                               'sale_price': str(row.sale_price) if row.sale_price is not None else None,
                               'sale_currency': row.sale_currency,
                               'payment_method': row.payment_method,
                               'organization': str(row.organization_id) if row.organization_id else None,
                               'exam_types': row.exam_types, 'subjects': row.subjects,
                               'max_redemptions': row.max_redemptions,
                               'attempts_per_redemption': row.attempts_per_redemption,
                               'valid_days': row.valid_days, 'starts_at': row.starts_at,
                               'expires_at': row.expires_at})
    return row, display_plain


def find_by_plain(raw):
    """The code row a typed/pasted code belongs to, or None (by hash only)."""
    norm = normalise(raw)
    if len(norm) != CODE_LENGTH:
        return None
    return ExamAccessCode.objects.filter(code_hash=code_hash(norm)).first()


def rows_for_plain_codes(raw_codes, queryset=None, limit=500):
    """-> [(row, display_code)] for codes the caller already holds.

    Used to print vouchers or download a list right after creation: the
    browser sends back the codes it was just shown; each is matched by hash,
    so nothing can be printed that the caller could not already read.
    Unknown, duplicate or out-of-scope codes are skipped.
    """
    qs = queryset if queryset is not None else ExamAccessCode.objects.all()
    by_hash = {}
    for raw in list(raw_codes or [])[:limit]:
        norm = normalise(str(raw))
        if len(norm) == CODE_LENGTH:
            by_hash.setdefault(code_hash(norm), display(norm))
    rows = {r.code_hash: r for r in qs.filter(code_hash__in=list(by_hash))}
    return [(rows[h], plain) for h, plain in by_hash.items() if h in rows]


def bulk_create(actor, *, count=1, organization=None, label='', request=None, **rules):
    """Bulk create up to 500 codes in one atomic batch."""
    from apps.accounts.audit_chain import record_admin_action
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 1
    count = max(1, min(count, 500))
    results = []
    with transaction.atomic():
        for i in range(count):
            item_label = f"{label} ({i+1})" if label and count > 1 else label
            row, plain = create(actor, organization=organization, label=item_label, request=request, **rules)
            results.append((row, plain))
    if count > 1:
        record_admin_action(actor, 'EXAM_CODE_BULK_CREATE', 'exam_access_code', '',
                            request=request, extra={'count': count, 'label': label})
    return results


def _refuse(request, ip, actor, code_row, reason):
    from apps.accounts.audit_chain import record_admin_action
    record_failed_lookup(ip)
    if code_row is not None:
        record_admin_action(actor, 'EXAM_CODE_REDEEM_REFUSED', 'exam_access_code', str(code_row.pk),
                            reason=reason, request=request, status_code=400,
                            extra={'hint': code_row.code_hint})
    raise CodeError('code_invalid')


def redeem(user, visitor=None, plain=None, request=None, *, raw_code=None, redeemed_by=None) -> ExamAccessGrant:
    """Turn a code into a grant for a signed-in user or a verified visitor.

    `redeemed_by` is set when an approved guardian redeems a code for their
    child: `user` is then the child (who holds the grant, and whose school a
    school-only code must match) and the guardian is the audited actor. The
    caller checks the guardian link (apps.accounts.guardians)."""
    actor = redeemed_by or user
    from apps.accounts.audit_chain import record_admin_action
    from apps.accounts.net import client_ip
    if plain is None and raw_code is not None:
        plain = raw_code
    if user is None and visitor is None:
        raise CodeError('visitor_not_verified', 403)
    ip = client_ip(request) if request is not None else None
    if not attempt_allowed(ip):
        raise CodeError('code_throttled', 429)
    norm = normalise(plain)
    if len(norm) != CODE_LENGTH or any(c not in JOIN_ALPHABET for c in norm):
        _refuse(request, ip, actor, None, 'malformed')
    now = _now()
    refusal = None
    grant = None
    with transaction.atomic():
        code = ExamAccessCode.objects.select_for_update().filter(code_hash=code_hash(norm)).first()
        if code is None:
            refusal = (None, 'unknown')
        else:
            st = status_of(code, now)
            holder = dict(user=user) if user is not None else dict(visitor=visitor)
            if ExamAccessGrant.objects.filter(code=code, **holder).exists():
                raise CodeError('code_already_used', 409)   # your own earlier redemption
            if st != 'active':
                refusal = (code, st)
            elif code.organization_id and (user is None or user.organization_id != code.organization_id):
                refusal = (code, 'wrong_organization')
            elif code.max_redemptions is not None and not ExamAccessCode.objects.filter(
                    pk=code.pk, redemptions__lt=F('max_redemptions')).update(
                    redemptions=F('redemptions') + 1, updated_at=now):
                # Conditional UPDATE: two redemptions racing for the last use
                # can't both pass (select_for_update is a no-op on SQLite).
                refusal = (code, 'used_up')
            elif code.max_redemptions is None and not ExamAccessCode.objects.filter(
                    pk=code.pk, is_active=True).update(
                    redemptions=F('redemptions') + 1, updated_at=now):
                refusal = (code, 'code_invalid')
            else:
                code.refresh_from_db(fields=['redemptions', 'is_active'])
                if code.max_redemptions is not None and code.redemptions >= code.max_redemptions:
                    ExamAccessCode.objects.filter(pk=code.pk).update(
                        is_active=False,
                        deactivated_at=now,
                        deactivate_reason='Automatically deactivated after redemption',
                        updated_at=now,
                    )
                    code.is_active = False
                    code.deactivated_at = now
                    from . import code_vault
                    code_vault.forget(code.pk)
                ends = [d for d in (now + timedelta(days=code.valid_days) if code.valid_days else None,
                                    code.expires_at) if d is not None]
                grant = ExamAccessGrant.objects.create(
                    source=ExamAccessGrant.SOURCE_CODE, code=code, attempts_allowed=code.attempts_per_redemption,
                    exam_types=list(code.exam_types or []), subjects=list(code.subjects or []), starts_at=now,
                    expires_at=min(ends) if ends else None, **holder)
    if refusal is not None:
        _refuse(request, ip, actor, refusal[0], refusal[1])
    holder_info = ({'holder': 'user', 'user_id': str(user.pk)} if user is not None
                   else {'holder': 'visitor', 'visitor_id': str(visitor.pk)})
    if redeemed_by is not None:
        holder_info['redeemed_by'] = str(redeemed_by.pk)
    record_admin_action(actor, 'EXAM_CODE_REDEEM', 'exam_access_code', str(code.pk), request=request,
                        extra=dict(holder_info, hint=code.code_hint, grant=str(grant.pk)))
    audit_grant(actor, grant, request=request)
    return grant


def audit_grant(actor, grant, request=None):
    from apps.accounts.audit_chain import record_admin_action
    record_admin_action(actor, 'EXAM_ACCESS_GRANT', 'exam_access_grant', str(grant.pk), request=request,
                        after={'source': grant.source, 'attempts_allowed': grant.attempts_allowed,
                               'exam_types': grant.exam_types, 'subjects': grant.subjects,
                               'expires_at': grant.expires_at,
                               'holder': 'user' if grant.user_id else 'visitor',
                               'holder_id': str(grant.user_id or grant.visitor_id),
                               'code': str(grant.code_id) if grant.code_id else None})


def revoke(actor, code, reason, request=None, *, revoke_grants=False):
    """Switch a code off. With revoke_grants=True the grants already made from
    it stop too (e.g. a leaked code)."""
    from apps.accounts.audit_chain import record_admin_action
    reason = str(reason or '').strip()
    if not reason:
        raise CodeError('reason_required', field='reason')
    now = _now()
    with transaction.atomic():
        row = ExamAccessCode.objects.select_for_update().get(pk=code.pk)
        if row.revoked_at:
            raise CodeError('already_revoked', 409)
        row.revoked_at = now
        row.revoked_by = actor if getattr(actor, 'pk', None) else None
        row.revoke_reason = reason[:300]
        row.is_active = False
        row.code_ciphertext = ''
        row.save(update_fields=['revoked_at', 'revoked_by', 'revoke_reason', 'is_active',
                                'code_ciphertext', 'updated_at'])
        stopped = 0
        if revoke_grants:
            stopped = ExamAccessGrant.objects.filter(code=row, revoked_at__isnull=True).update(revoked_at=now)
    record_admin_action(actor, 'EXAM_CODE_REVOKE', 'exam_access_code', str(row.pk), reason=reason,
                        request=request, extra={'hint': row.code_hint, 'grants_revoked': stopped})
    return row


def deactivate(actor, code, reason='', request=None):
    """Temporarily pause an active code so it cannot be used for new redemptions."""
    from apps.accounts.audit_chain import record_admin_action
    now = _now()
    with transaction.atomic():
        row = ExamAccessCode.objects.select_for_update().get(pk=code.pk)
        if row.revoked_at:
            raise CodeError('already_revoked', 409)
        if not row.is_active:
            raise CodeError('already_deactivated', 409)
        before = {'is_active': row.is_active, 'deactivated_at': row.deactivated_at}
        row.is_active = False
        row.deactivated_at = now
        row.deactivated_by = actor if getattr(actor, 'pk', None) else None
        row.deactivate_reason = str(reason or '')[:300]
        row.save(update_fields=['is_active', 'deactivated_at', 'deactivated_by', 'deactivate_reason', 'updated_at'])
    record_admin_action(actor, 'EXAM_CODE_DEACTIVATE', 'exam_access_code', str(row.pk),
                        before=before, after={'is_active': False, 'deactivated_at': row.deactivated_at},
                        reason=reason, request=request, extra={'hint': row.code_hint})
    return row


def reactivate(actor, code, request=None):
    """Resume a paused code if it is not revoked, used up, or expired."""
    from apps.accounts.audit_chain import record_admin_action
    now = _now()
    with transaction.atomic():
        row = ExamAccessCode.objects.select_for_update().get(pk=code.pk)
        if row.revoked_at:
            raise CodeError('already_revoked', 409)
        if row.max_redemptions is not None and row.redemptions >= row.max_redemptions:
            raise CodeError('code_used_up', 409)
        if row.is_active:
            raise CodeError('already_active', 409)
        if row.expires_at and row.expires_at <= now:
            raise CodeError('code_expired', 400)
        before = {'is_active': row.is_active, 'deactivated_at': row.deactivated_at}
        row.is_active = True
        row.deactivated_at = None
        row.deactivated_by = None
        row.deactivate_reason = ''
        row.save(update_fields=['is_active', 'deactivated_at', 'deactivated_by', 'deactivate_reason', 'updated_at'])
    record_admin_action(actor, 'EXAM_CODE_REACTIVATE', 'exam_access_code', str(row.pk),
                        before=before, after={'is_active': True}, request=request, extra={'hint': row.code_hint})
    return row


def record_sale(
    actor,
    code,
    *,
    sale_price=None,
    sale_currency=None,
    payment_method='',
    buyer_name='',
    buyer_phone='',
    sale_reference='',
    request=None,
    vendor=None,
    buyer_email='',
):
    """Record the sale of an unsold access code (>= 2.00 SLE for Sierra Leone currency).

    ``vendor`` (a ``billing.CodeVendor``) records which outlet sold the card;
    when omitted the code keeps any vendor it was already assigned to."""
    from apps.accounts.audit_chain import record_admin_action
    now = _now()
    with transaction.atomic():
        row = ExamAccessCode.objects.select_for_update().select_related('plan').get(pk=code.pk)
        if row.revoked_at:
            raise CodeError('already_revoked', 409)
        if row.max_redemptions is not None and row.redemptions >= row.max_redemptions:
            raise CodeError('code_used_up', 409)
        if not row.is_active:
            raise CodeError('code_deactivated', 409)
        if row.expires_at and row.expires_at <= now:
            raise CodeError('code_expired', 400)
        if row.sale_status == ExamAccessCode.SALE_SOLD:
            raise CodeError('already_sold', 409)
        if row.sale_status != ExamAccessCode.SALE_UNSOLD:
            raise CodeError('cannot_sell_complimentary_code', 400, field='sale_status')

        if _is_sales_actor(actor):
            from .exam_admin import vendor_ids_of
            own_vendors = vendor_ids_of(actor)
            if own_vendors:
                # A vendor's account sells only cards handed to its vendor,
                # and the sale is always booked to that vendor.
                if row.vendor_id not in own_vendors:
                    raise CodeError('not_your_vendor_stock', 403)
                vendor = row.vendor
            else:
                vendor = None
            # clean_rules limits what sales staff can *create*; stock cards
            # made by an admin keep the attempt limit when sales *sell* them.
            # (The value is in the attempts: a single attempt is the starter
            # pass however long it stays valid.)
            if row.plan_id is None and (
                row.code_type == ExamAccessCode.TYPE_UNLIMITED_SINGLE
                or row.attempts_per_redemption is None
                or row.attempts_per_redemption > SALES_PLANLESS_ATTEMPTS
            ):
                raise CodeError('sales_limit_exceeded', http=403, field='plan')
            # An admin's list price is a floor for sales staff, in its currency.
            if row.sale_price is not None:
                asked_curr = str(sale_currency or row.sale_currency or 'SLE').strip().upper()
                if asked_curr != (row.sale_currency or 'SLE').upper():
                    raise CodeError('price_below_list', field='sale_currency')
                if sale_price not in (None, ''):
                    if _parse_price(sale_price, asked_curr) < row.sale_price:
                        raise CodeError('price_below_list', field='sale_price')

        eff_currency = sale_currency if sale_currency not in (None, '') else (
            row.sale_currency or (row.plan.currency if row.plan_id else 'SLE')
        )
        eff_price = sale_price if sale_price not in (None, '') else (
            row.sale_price if row.sale_price is not None else (row.plan.price if row.plan_id else None)
        )
        sale_fields = clean_sale_fields(
            actor,
            sale_status=ExamAccessCode.SALE_SOLD,
            sale_price=eff_price,
            sale_currency=eff_currency,
            payment_method=payment_method,
            buyer_name=buyer_name,
            buyer_phone=buyer_phone,
            sale_reference=sale_reference,
            plan=row.plan,
            code_type=row.code_type,
            buyer_email=buyer_email,
        )
        before = {
            'sale_status': row.sale_status,
            'sale_price': str(row.sale_price) if row.sale_price is not None else None,
            'sale_currency': row.sale_currency,
        }
        new_max_red = row.max_redemptions if row.max_redemptions is not None else 1
        vendor_fields = {}
        if vendor is not None:
            vendor_fields = {'vendor': vendor,
                             'vendor_assigned_at': row.vendor_assigned_at or now}
        # Commission is fixed at the vendor's rate on the day of the sale.
        sale_vendor = vendor if vendor is not None else (row.vendor if row.vendor_id else None)
        sold_price = sale_fields.get('sale_price')
        if sale_vendor is not None and sold_price is not None:
            pct = sale_vendor.commission_percent or Decimal('0')
            vendor_fields['commission_percent'] = pct
            vendor_fields['commission_amount'] = (Decimal(sold_price) * pct / 100).quantize(Decimal('0.01'))
        updated = ExamAccessCode.objects.filter(
            pk=row.pk,
            sale_status=ExamAccessCode.SALE_UNSOLD,
        ).update(
            max_redemptions=new_max_red,
            updated_at=now,
            **vendor_fields,
            **sale_fields,
        )
        if not updated:
            raise CodeError('already_sold', 409)
        row.refresh_from_db()
    record_admin_action(
        actor,
        'EXAM_CODE_SALE_RECORDED',
        'exam_access_code',
        str(row.pk),
        before=before,
        after={
            'sale_status': row.sale_status,
            'sale_price': str(row.sale_price),
            'sale_currency': row.sale_currency,
            'payment_method': row.payment_method,
            'buyer_name': row.buyer_name,
            'buyer_phone': row.buyer_phone,
            'sale_reference': row.sale_reference,
            'buyer_email': row.buyer_email,
            'receipt': row.sale_receipt_number,
            'sold_by': str(row.sold_by_id) if row.sold_by_id else None,
            'vendor': str(row.vendor_id) if row.vendor_id else None,
            'commission_percent': str(row.commission_percent) if row.commission_percent is not None else None,
            'commission_amount': str(row.commission_amount) if row.commission_amount is not None else None,
        },
        request=request,
        extra={'hint': row.code_hint},
    )
    return row


def extend_expiration(actor, code, new_expires_at, request=None):
    """Extend or update the expiration datetime of a code."""
    from apps.accounts.audit_chain import record_admin_action
    now = _now()
    if new_expires_at is not None and new_expires_at <= now:
        raise CodeError('expires_in_past', field='expires_at')
    with transaction.atomic():
        row = ExamAccessCode.objects.select_for_update().get(pk=code.pk)
        before = {'expires_at': row.expires_at}
        row.expires_at = new_expires_at
        row.save(update_fields=['expires_at', 'updated_at'])
    record_admin_action(actor, 'EXAM_CODE_EXTEND', 'exam_access_code', str(row.pk),
                        before=before, after={'expires_at': row.expires_at},
                        request=request, extra={'hint': row.code_hint})
    return row


def mark_printed(actor, rows, request=None, *, reprint=False):
    """Count a print of each code: print_count + 1, first/last printed time."""
    from apps.accounts.audit_chain import record_admin_action
    now = _now()
    pks = [r.pk for r in rows]
    if not pks:
        return 0
    with transaction.atomic():
        ExamAccessCode.objects.filter(pk__in=pks, first_printed_at__isnull=True).update(first_printed_at=now)
        n = ExamAccessCode.objects.filter(pk__in=pks).update(
            print_count=F('print_count') + 1, last_printed_at=now,
            last_printed_by=actor if getattr(actor, 'pk', None) else None, updated_at=now)
    record_admin_action(actor, 'EXAM_CODE_STOCK_PRINT', 'exam_access_code', '', request=request,
                        extra={'count': n, 'reprint': bool(reprint),
                               'hints': sorted(r.code_hint for r in rows)[:50]})
    return n


def assign_vendor(actor, rows, vendor, request=None):
    """Hand stock cards to a vendor (or take them back with ``vendor=None``).
    Sold, revoked and used-up codes keep their vendor: it is sales history."""
    from apps.accounts.audit_chain import record_admin_action
    now = _now()
    pks = [r.pk for r in rows if r.sale_status == ExamAccessCode.SALE_UNSOLD and not r.revoked_at]
    if not pks:
        raise CodeError('no_stock_codes_selected', 400)
    n = ExamAccessCode.objects.filter(pk__in=pks).update(
        vendor=vendor, vendor_assigned_at=now if vendor is not None else None, updated_at=now)
    record_admin_action(actor, 'EXAM_CODE_VENDOR_ASSIGN', 'exam_access_code', '', request=request,
                        extra={'count': n, 'vendor': str(vendor.pk) if vendor is not None else None})
    return n
