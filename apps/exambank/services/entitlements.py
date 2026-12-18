"""Who may start an exam sitting -- the ONLY place that decides it.

Interface (stable):

    decide(actor_user, visitor, spec, mode) -> Decision
        actor_user  a signed-in User, or None
        visitor     a verified ExamVisitor, or None (ignored when a user is signed in)
        spec        sessions.SessionSpec (exam_type, subject, kind, year, mock_id, ...);
                    blank exam_type/subject act as wildcards (access/status)
        mode        'practice' | 'exam'
    consume(decision, session) -> None
        called by sessions.start inside the transaction that creates the
        session, after it is saved. Re-checks under row locks (visitor /
        user / grant / institution policy) and records the use; raises
        sessions.SessionError when the allowance ran out meanwhile, which
        rolls the new session back.

Order (spec §3):
  signed in, practice mode   -> 'practice' (free, as before)
  staff (teacher+, platform) -> 'staff'
  institution policy         -> 'institution' (valid membership: active
                                user, role student/guest, active organisation
                                that is not an independent workspace unless
                                it has a policy row; no row -> config
                                `institution_default`)
  active grant (code/payment/staff) matching exam type + subject -> grant.source
  free allowance             -> 'free' (org-less users: `registered_free_exams`,
                                only once a contact is verified -- else
                                'verify_contact'; visitors: `visitor_free_exams`;
                                one count shared by a user and the visitor
                                records with the same email / verified phone)
Visitors never get practice sessions ('practice_needs_sign_in').

Reason codes when refused: visitor_not_verified, practice_needs_sign_in,
free_used, verify_contact, policy_none, policy_expired, not_in_policy_scope,
policy_exhausted.
"""
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, List, Optional

from django.db.models import F, Q, Sum
from django.utils import timezone

SOURCE_PRACTICE = 'practice'
SOURCE_STAFF = 'staff'
SOURCE_FREE = 'free'
SOURCE_INSTITUTION = 'institution'
SOURCE_CODE = 'code'
SOURCE_PAYMENT = 'payment'

MEMBER_ROLES = ('student', 'guest')


@dataclass
class Decision:
    allowed: bool
    source: str = ''
    grant: Optional[Any] = None
    reason_code: str = ''
    unlock_options: List[str] = field(default_factory=list)
    # Filled by decide() for consume(); not part of the public answer.
    user: Optional[Any] = None
    visitor: Optional[Any] = None
    policy_id: Optional[Any] = None


@dataclass
class Target:
    exam_type: str = ''
    subject: str = ''
    year: Optional[int] = None


def _now():
    return timezone.now()


def _cfg():
    from apps.core import runtime_config
    return runtime_config.exams()


def _price_on(cfg) -> bool:
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(str(cfg['exam_price'])) > 0
    except (InvalidOperation, TypeError, ValueError):
        return False


def is_staff(user) -> bool:
    from apps.accounts.permissions import is_platform_staff
    if is_platform_staff(user):
        return True
    return getattr(user, 'role', '') != 'auditor' and user.has_role_or_above('teacher')


# ── Scope matching ─────────────────────────────────────────────────────

def _in_list(values, wanted, upper=False) -> bool:
    values = [str(v).strip() for v in (values or []) if str(v).strip()]
    if not values or not wanted:
        return True
    norm = (lambda s: s.upper()) if upper else (lambda s: s.lower())
    return norm(str(wanted).strip()) in {norm(v) for v in values}


def scope_matches(exam_types, subjects, target: Target) -> bool:
    return _in_list(exam_types, target.exam_type, upper=True) and _in_list(subjects, target.subject)


def target_of(spec) -> Target:
    """The exam type / subject / year a spec stands for (a mock's own)."""
    if spec is None:
        return Target()
    if getattr(spec, 'kind', '') == 'mock' and getattr(spec, 'mock_id', None):
        from ..models import ExamMock
        mock = ExamMock.objects.filter(pk=spec.mock_id).select_related('paper').first()
        if mock is not None:
            # A mock of a fixed past paper is that paper's year (policy years).
            year = mock.paper.year if mock.paper_id and mock.paper.year else mock.year
            return Target(mock.exam_type, mock.subject, year)
    return Target(str(getattr(spec, 'exam_type', '') or '').upper(), str(getattr(spec, 'subject', '') or ''),
                  getattr(spec, 'year', None))


# ── Institution policy ─────────────────────────────────────────────────

def membership(user):
    """(organization, policy_or_None) when `user` is a valid institution
    member for exam purposes, else (None, None)."""
    from ..models import InstitutionExamPolicy
    org = getattr(user, 'organization', None) if getattr(user, 'organization_id', None) else None
    if org is None or not org.is_active:
        return None, None
    if not user.is_active or getattr(user, 'status', 'active') != 'active':
        return None, None
    if getattr(user, 'role', '') not in MEMBER_ROLES:
        return None, None
    policy = InstitutionExamPolicy.objects.filter(organization=org).first()
    if org.institution_type == 'independent' and policy is None:
        return None, None    # a teacher's personal workspace is not a school
    return org, policy


def period_start(policy, now=None):
    """Start of the policy's counting period, as an aware datetime (None = all time)."""
    now = now or _now()
    today = timezone.localdate(now)
    tz = timezone.get_current_timezone()
    start = None
    if policy.period == policy.PERIOD_WEEK:
        start = today - timedelta(days=today.weekday())
    elif policy.period == policy.PERIOD_MONTH:
        start = today.replace(day=1)
    elif policy.period == policy.PERIOD_TERM:
        # 90-day rolling academic term window (decoupled from legacy K-12 curriculum ERP)
        start = policy.valid_from or (today - timedelta(days=90))
    else:
        start = policy.valid_from
    if start is None:
        return None
    return timezone.make_aware(datetime.combine(start, time.min), tz)


def institution_used(user, policy, now=None) -> int:
    from ..models import ExamSession
    # Later papers of a full exam (position > 1) ride on paper 1's use.
    qs = ExamSession.objects.filter(user=user, mode=ExamSession.MODE_EXAM, entitlement_source=SOURCE_INSTITUTION,
                                    organization_id=policy.organization_id).exclude(position__gt=1)
    start = period_start(policy, now)
    if start is not None:
        qs = qs.filter(started_at__gte=start)
    return qs.count()


def institution_check(user, target: Target, now=None):
    """None when `user` is not a valid institution member; otherwise
    (allowed: bool, reason_code, policy_or_None)."""
    org, policy = membership(user)
    if org is None:
        return None
    if policy is None or not policy.is_active:
        if _cfg()['institution_default'] == 'unlimited':
            return True, '', None
        return False, 'policy_none', None
    if policy.mode == policy.MODE_NONE:
        return False, 'policy_none', policy
    today = timezone.localdate(now or _now())
    if (policy.valid_from and today < policy.valid_from) or (policy.valid_until and today > policy.valid_until):
        return False, 'policy_expired', policy
    if not scope_matches(policy.exam_types, policy.subjects, target):
        return False, 'not_in_policy_scope', policy
    years = {int(y) for y in (policy.years or []) if str(y).strip().isdigit()}
    if years and (target.year is None or int(target.year) not in years):
        return False, 'not_in_policy_scope', policy
    if policy.mode == policy.MODE_LIMITED and institution_used(user, policy, now) >= policy.attempts_per_period:
        return False, 'policy_exhausted', policy
    return True, '', policy


# ── Grants ─────────────────────────────────────────────────────────────

def active_grants(*, user=None, visitor=None, now=None):
    from ..models import ExamAccessGrant
    now = now or _now()
    if user is None and visitor is None:
        return ExamAccessGrant.objects.none()
    qs = ExamAccessGrant.objects.filter(revoked_at__isnull=True, starts_at__lte=now)
    qs = qs.filter(user=user) if user is not None else qs.filter(visitor=visitor)
    return (qs.filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
            .filter(Q(attempts_allowed__isnull=True) | Q(attempts_used__lt=F('attempts_allowed')))
            .order_by(F('expires_at').asc(nulls_last=True), 'created_at'))


def grant_usable(grant, now=None) -> bool:
    now = now or _now()
    return bool(grant.revoked_at is None and grant.starts_at <= now
                and (grant.expires_at is None or grant.expires_at > now)
                and (grant.attempts_allowed is None or grant.attempts_used < grant.attempts_allowed))


def first_grant(target: Target, *, user=None, visitor=None, now=None):
    """The grant that should cover `target`.

    An unlimited grant (subscription) is preferred over a counted pack, so a
    candidate holding both never burns pack attempts while the subscription
    already covers the sitting. Within each group the soonest-expiring grant
    wins (active_grants ordering).
    """
    pack = None
    for g in active_grants(user=user, visitor=visitor, now=now):
        if not scope_matches(g.exam_types, g.subjects, target):
            continue
        if g.attempts_allowed is None:
            return g
        if pack is None:
            pack = g
    return pack


# ── Free allowance (shared by a user and visitors with the same contact) ──

def user_contact_hashes(user) -> List[str]:
    from apps.accounts.phone import normalize_phone
    from ..models import ExamVisitor
    from .visitors import canonical_email, contact_hash
    out = []
    email = (getattr(user, 'email', '') or '').strip().lower()
    if email and not email.endswith('@pin.invalid'):
        out.append(contact_hash(ExamVisitor.KIND_EMAIL, canonical_email(email)))
    if getattr(user, 'phone', '') and getattr(user, 'phone_verified_at', None):
        try:
            phone = normalize_phone(user.phone)
        except Exception:
            phone = ''
        if phone:
            out.append(contact_hash(ExamVisitor.KIND_PHONE, phone))
    return out


def visitors_of_user(user):
    from ..models import ExamVisitor
    return ExamVisitor.objects.filter(Q(linked_user=user) | Q(contact_hash__in=user_contact_hashes(user)))


def link_visitors_of_user(user) -> None:
    from ..models import ExamVisitor
    ExamVisitor.objects.filter(linked_user__isnull=True,
                               contact_hash__in=user_contact_hashes(user)).update(linked_user=user)


def _users_with_phone(value) -> list:
    """Users whose verified phone is `value` (E.164). Stored phones are not
    reliably E.164 ('+232 30 555 043'), so the DB narrows on the last digits
    with separators stripped and normalize_phone() decides."""
    from django.contrib.auth import get_user_model
    from django.db.models import Value
    from django.db.models.functions import Replace
    from apps.accounts.phone import normalize_phone
    digits = ''.join(c for c in str(value or '') if c.isdigit())
    if len(digits) < 6:
        return []
    stripped = F('phone')
    for sep in (' ', '-', '.', '(', ')', '/'):
        stripped = Replace(stripped, Value(sep), Value(''))
    out = []
    for u in (get_user_model().objects.filter(phone_verified_at__isnull=False).exclude(phone='')
              .annotate(_digits=stripped).filter(_digits__endswith=digits[-6:])[:50]):
        try:
            if normalize_phone(u.phone) == value:
                out.append(u)
        except Exception:
            continue
    return out


def link_visitor_to_user(visitor, kind, value, raw_email=None) -> None:
    """After a visitor confirms a contact: link the one account using it
    (same email -- compared in canonical form --, or the same verified phone)."""
    if visitor.linked_user_id:
        return
    from django.contrib.auth import get_user_model
    from ..models import ExamVisitor
    from .visitors import canonical_email
    User = get_user_model()
    if kind == ExamVisitor.KIND_EMAIL:
        cands = User.objects.filter(Q(email__iexact=value) | Q(email__iexact=raw_email or value))[:5]
        users = [u for u in cands if canonical_email(u.email) == value][:2]
    else:
        users = _users_with_phone(value)
    if len(users) == 1:
        ExamVisitor.objects.filter(pk=visitor.pk, linked_user__isnull=True).update(linked_user=users[0])
        visitor.linked_user = users[0]


def contact_verified(user) -> bool:
    """True when the account has a confirmed contact: an SMS-verified phone
    (User.phone_verified_at -- there is no email-verified flag), or a visitor
    record (confirmed by code) linked to it."""
    from ..models import ExamVisitor
    if getattr(user, 'phone', '') and getattr(user, 'phone_verified_at', None):
        return True
    return ExamVisitor.objects.filter(linked_user=user, verified_at__isnull=False).exists()


def _user_free_sessions(user_id) -> int:
    from ..models import ExamSession
    if not user_id:
        return 0
    return ExamSession.objects.filter(user_id=user_id, mode=ExamSession.MODE_EXAM,
                                      entitlement_source=SOURCE_FREE).count()


def user_free_used(user) -> int:
    used_by_visitors = visitors_of_user(user).aggregate(t=Sum('free_exams_used'))['t'] or 0
    return _user_free_sessions(user.pk) + int(used_by_visitors)


def visitor_free_used(visitor) -> int:
    return int(visitor.free_exams_used or 0) + _user_free_sessions(visitor.linked_user_id)


def user_free_left(user) -> int:
    return max(0, int(_cfg()['registered_free_exams']) - user_free_used(user))


def visitor_free_left(visitor) -> int:
    return max(0, int(_cfg()['visitor_free_exams']) - visitor_free_used(visitor))


# ── decide / consume ───────────────────────────────────────────────────

def _unlock_user(member: bool, cfg) -> List[str]:
    opts = ['code']
    if _price_on(cfg):
        opts.append('purchase')
    if not member:
        opts.append('institution')
    return opts


def unlock_options(user) -> List[str]:
    """How a signed-in user could get exam access (code, purchase, school)."""
    return _unlock_user(membership(user)[0] is not None, _cfg())


def decide(actor_user, visitor=None, spec=None, mode='exam') -> Decision:
    if spec is None and isinstance(visitor, dict):
        spec, visitor = visitor, None
    cfg = _cfg()
    now = _now()
    if actor_user is not None and getattr(actor_user, 'is_authenticated', False):
        if mode == 'practice':
            return Decision(True, SOURCE_PRACTICE, user=actor_user)
        if is_staff(actor_user):
            return Decision(True, SOURCE_STAFF, user=actor_user)
        target = target_of(spec)
        inst = institution_check(actor_user, target, now)
        if inst is not None and inst[0]:
            return Decision(True, SOURCE_INSTITUTION, user=actor_user,
                            policy_id=inst[2].pk if inst[2] is not None else None)
        grant = first_grant(target, user=actor_user, now=now)
        if grant is not None:
            return Decision(True, grant.source, grant=grant, user=actor_user)
        if inst is None:
            if user_free_left(actor_user) > 0:
                if not contact_verified(actor_user):
                    # An unverified email costs nothing to make: the free exam
                    # counts only once a contact is confirmed (shared by contact).
                    return Decision(False, reason_code='verify_contact',
                                    unlock_options=['verify_contact'] + _unlock_user(False, cfg))
                return Decision(True, SOURCE_FREE, user=actor_user)
            return Decision(False, reason_code='free_used', unlock_options=_unlock_user(False, cfg))
        return Decision(False, reason_code=inst[1], unlock_options=_unlock_user(True, cfg))

    if visitor is None or visitor.verified_at is None:
        opts = (['free'] if int(cfg['visitor_free_exams']) > 0 else []) + ['code', 'sign_in']
        return Decision(False, reason_code='visitor_not_verified', unlock_options=opts)
    if mode == 'practice':
        return Decision(False, reason_code='practice_needs_sign_in', unlock_options=['sign_in'])
    target = target_of(spec)
    grant = first_grant(target, visitor=visitor, now=now)
    if grant is not None:
        return Decision(True, grant.source, grant=grant, visitor=visitor)
    if visitor_free_left(visitor) > 0:
        return Decision(True, SOURCE_FREE, visitor=visitor)
    opts = ['code', 'sign_in'] + (['purchase'] if _price_on(cfg) else [])
    return Decision(False, reason_code='free_used', unlock_options=opts)


def consume(decision: Decision, session) -> None:
    """Record the use under row locks; raise SessionError if it ran out."""
    from django.contrib.auth import get_user_model
    from ..models import ExamAccessGrant, ExamVisitor, InstitutionExamPolicy
    from .sessions import SessionError
    if not decision.allowed:
        raise SessionError(decision.reason_code or 'forbidden', 403)
    src = decision.source
    if src in (SOURCE_PRACTICE, SOURCE_STAFF) and decision.grant is None:
        return
    now = _now()
    cfg = _cfg()
    if src == SOURCE_INSTITUTION:
        if decision.policy_id is None:
            return   # default 'unlimited' for an organisation without a row
        policy = InstitutionExamPolicy.objects.select_for_update().get(pk=decision.policy_id)
        if policy.mode == policy.MODE_NONE or not policy.is_active:
            raise SessionError('policy_none', 403)
        if policy.mode == policy.MODE_LIMITED and \
                institution_used(session.user, policy, now) > policy.attempts_per_period:
            raise SessionError('policy_exhausted', 403)   # this sitting is already counted
        return
    if decision.grant is not None:
        grant = ExamAccessGrant.objects.select_for_update().get(pk=decision.grant.pk)
        if not grant_usable(grant, now):
            raise SessionError('grant_used', 403)
        # Conditional UPDATE: the count can never pass attempts_allowed, even
        # where select_for_update is a no-op (SQLite).
        used = (ExamAccessGrant.objects.filter(pk=grant.pk, revoked_at__isnull=True)
                .filter(Q(attempts_allowed__isnull=True) | Q(attempts_used__lt=F('attempts_allowed')))
                .update(attempts_used=F('attempts_used') + 1, updated_at=now))
        if used != 1:
            raise SessionError('grant_used', 403)
        grant.refresh_from_db(fields=['attempts_used'])
        session.grant = grant
        session.save(update_fields=['grant', 'updated_at'])
        return
    if src == SOURCE_FREE:
        if decision.visitor is not None:
            v = ExamVisitor.objects.select_for_update().get(pk=decision.visitor.pk)
            if visitor_free_used(v) >= int(cfg['visitor_free_exams']):
                raise SessionError('free_used', 403)
            v.free_exams_used += 1
            v.free_used_at = now
            v.save(update_fields=['free_exams_used', 'free_used_at', 'updated_at'])
            return
        user = decision.user
        get_user_model().objects.select_for_update().filter(pk=user.pk).first()
        link_visitors_of_user(user)
        # The new sitting is saved already, so it is part of the count.
        if user_free_used(user) > int(cfg['registered_free_exams']):
            raise SessionError('free_used', 403)
        return
