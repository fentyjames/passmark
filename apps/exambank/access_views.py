"""Exam access API (/api/v1/exam-bank/, docs/exam_bank.md "Exam access").

Visitors   POST visitors/start/  visitors/verify/  visitors/sign-out/   GET visitors/me/
Access     GET access/status/   POST access/redeem/   POST access/purchase/
           POST access/verify-contact/{start,confirm}/  (signed-in, reason 'verify_contact')
Public     GET mocks/public/  (public platform mocks, exam mode only)
Admin      durations/ (+approve)  policies/  codes/ (+revoke, redemptions)  mocks/
           GET exam-reports/summary/

Entitlements are decided only in services/entitlements.py; tenant rules for
the admin endpoints only in services/exam_admin.py.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Avg, Count, F, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import (action, api_view, authentication_classes, permission_classes,
                                       throttle_classes)
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle, UserRateThrottle

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.authentication import (CookieJWTAuthentication, CsrfExemptMFASessionAuthentication,
                                         SessionJWTAuthentication)
from apps.accounts.models import Organization
from apps.accounts.permissions import IsAdminOrAbove
from utils.pagination import StandardPagination

from .models import (EXAM_TYPES, ExamAccessCode, ExamDuration, ExamMock, ExamSession, ExamVisitor,
                     InstitutionExamPolicy)
from .services import access_codes, entitlements, exam_admin, purchases, visitors
from .services.sessions import SessionSpec
from .views import ERROR_MESSAGES, _err


# ── Throttles (tolerant: no configured rate -> no throttling, as in dev) ──

class _TolerantScopeThrottle:
    def get_rate(self):
        try:
            return self.THROTTLE_RATES[self.scope]
        except KeyError:
            return None


class ExamVisitorThrottle(_TolerantScopeThrottle, AnonRateThrottle):
    scope = 'exam_visitor'


class ExamPreviewThrottle(_TolerantScopeThrottle, SimpleRateThrottle):
    """Per signed-in user, else per IP: the preview builds a question set, so
    signed-in callers are throttled too (AnonRateThrottle skips them)."""
    scope = 'exam_preview'

    def get_cache_key(self, request, view):
        user = getattr(request, 'user', None)
        ident = f'u{user.pk}' if getattr(user, 'is_authenticated', False) else self.get_ident(request)
        return self.cache_format % {'scope': self.scope, 'ident': ident}


class ExamCodeThrottle(_TolerantScopeThrottle, UserRateThrottle):
    scope = 'exam_code'


def _actor(request):
    """(user, visitor): a signed-in user always wins over a visitor cookie."""
    user = request.user if getattr(request.user, 'is_authenticated', False) else None
    return user, (None if user is not None else visitors.visitor_from_request(request))


# ── Visitors ───────────────────────────────────────────────────────────

@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([ExamVisitorThrottle])
def visitor_start(request):
    """Body {full_name, contact, consent: true}. Always 202 for a valid
    request -- the same answer whether the contact is new or known."""
    d = request.data
    try:
        out = visitors.begin(d.get('full_name'), d.get('contact'), d.get('consent'), request=request)
    except visitors.VisitorError as exc:
        return _err(exc.code, exc.http)
    out['detail'] = _('If this contact can receive messages, a 6-digit code is on its way.')
    return Response(out, status=status.HTTP_202_ACCEPTED)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([ExamVisitorThrottle])
def visitor_verify(request):
    """Body {contact, code, remember_me: false}. Sets the HttpOnly `al_xv` cookie:
    for this browser session, or for 30 days with remember_me."""
    from apps.accounts.sessions import wants_remember
    try:
        visitor, token = visitors.confirm(request.data.get('contact'), request.data.get('code'), request=request,
                                          remember=wants_remember(request.data, default=False))
    except visitors.VisitorError as exc:
        return _err(exc.code, exc.http)
    resp = Response({'visitor': visitors.describe(visitor)})
    visitors.set_cookie(resp, token, request)
    resp['Cache-Control'] = 'no-store'
    return resp


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def visitor_sign_out(request):
    visitors.sign_out(visitors.visitor_from_request(request))
    return visitors.clear_cookie(Response({'signed_out': True}))


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def visitor_me(request):
    v = visitors.visitor_from_request(request)
    resp = Response({'visitor': visitors.describe(v) if v else None})
    resp['Cache-Control'] = 'no-store'
    return resp


# ── Access status / redeem / purchase ──────────────────────────────────

REASON_MESSAGES = {
    'visitor_not_verified': _l('Sign in, or confirm your phone number or email, to start an exam.'),
    'practice_needs_sign_in': _l('Sign in to save practice sessions. You can still practise on this page without signing in.'),
    'free_used': _l('You have used your free exam. Use an access code, buy exam access or ask your school.'),
    'policy_none': _l('Your institution does not offer standard exams here. Use an access code or buy exam access.'),
    'policy_expired': _l("Your institution's exam access is not active at the moment."),
    'not_in_policy_scope': _l("This exam is not part of your institution's exam access."),
    'policy_exhausted': _l('You have sat all the exams your institution allows for this period.'),
    'grant_used': _l('That exam access has been used up.'),
    'verify_contact': _l('Confirm your phone number or email with a one-time code to use your free exam.'),
}
SOURCE_MESSAGES = {
    'practice': _l('Practice is free.'),
    'staff': _l('Staff can start any exam.'),
    'free': _l('You can sit a free exam.'),
    'institution': _l('Your institution gives you access to this exam.'),
    'code': _l('Your access code covers this exam.'),
    'payment': _l('Your purchased exam access covers this exam.'),
}


def _grant_row(g) -> dict:
    return {'id': str(g.id), 'source': g.source, 'exam_types': g.exam_types, 'subjects': g.subjects,
            'attempts_allowed': g.attempts_allowed, 'attempts_used': g.attempts_used,
            'attempts_left': g.attempts_left, 'starts_at': g.starts_at, 'expires_at': g.expires_at}


def _status_spec(params) -> SessionSpec:
    exam_type = str(params.get('exam_type') or '').upper()
    exam_type = exam_type if exam_type in EXAM_TYPES else ''
    try:
        year = int(params.get('year')) if params.get('year') else None
    except (TypeError, ValueError):
        year = None
    mock_id = str(params.get('mock_id') or '') or None
    if mock_id:
        import uuid
        try:
            mock_id = str(uuid.UUID(mock_id))
        except ValueError:
            mock_id = None
    return SessionSpec(exam_type=exam_type, subject=str(params.get('subject') or '').strip()[:100],
                       kind=ExamSession.KIND_MOCK if mock_id else ExamSession.KIND_SET, year=year, mock_id=mock_id)


@api_view(['GET'])
@permission_classes([AllowAny])
def access_status(request):
    """?exam_type=&subject=&year=&mode=exam|practice&mock_id= -> what the caller may do."""
    user, visitor = _actor(request)
    mode = 'practice' if request.query_params.get('mode') == 'practice' else 'exam'
    if user is not None:
        try:
            purchases.repair_for_user(user)
        except Exception:   # pragma: no cover - fail-soft, logged inside
            pass
    d = entitlements.decide(user, visitor, _status_spec(request.query_params), mode)
    amount, currency = purchases.price()
    from apps.core import runtime_config
    cfg = runtime_config.exams()
    grants = entitlements.active_grants(user=user, visitor=visitor) if (user or visitor) else []
    free_left = None
    if user is not None and not entitlements.is_staff(user):
        free_left = entitlements.user_free_left(user) if entitlements.membership(user)[0] is None else 0
    elif visitor is not None:
        free_left = entitlements.visitor_free_left(visitor)
    pending = purchases.open_account(user) if user is not None else None
    message = (SOURCE_MESSAGES.get(d.source) if d.allowed else REASON_MESSAGES.get(d.reason_code)) or ''
    resp = Response({
        'allowed': d.allowed, 'source': d.source, 'reason_code': d.reason_code, 'message': str(message),
        'unlock_options': d.unlock_options, 'mode': mode, 'signed_in': user is not None,
        'visitor': visitors.describe(visitor) if visitor is not None else None,
        'free_left': free_left,
        'price': str(amount) if amount > 0 else None, 'currency': currency,
        'exams_per_purchase': int(cfg['exams_per_purchase']),
        'purchase_valid_days': int(cfg['purchase_valid_days']),
        'grants': [_grant_row(g) for g in grants],
        'pending_purchase': purchases.describe(pending) if pending is not None else None,
    })
    resp['Cache-Control'] = 'no-store'
    return resp


@api_view(['POST'])
@authentication_classes([SessionJWTAuthentication, CookieJWTAuthentication, CsrfExemptMFASessionAuthentication])
@permission_classes([AllowAny])
@throttle_classes([ExamCodeThrottle])
def access_redeem(request):
    """Body {code[, beneficiary_id]}. Signed-in user or verified visitor. 201 {grant}.

    With beneficiary_id an approved guardian redeems the code for that child:
    the grant goes to the child's account and the child is notified."""
    user, visitor = _actor(request)
    beneficiary_id = str(request.data.get('beneficiary_id') or '').strip()
    child = None
    if beneficiary_id:
        from apps.accounts import guardians
        if user is None:
            return _err('visitor_not_verified', 403)
        child = next((c for c in guardians.children_of(user) if str(c.pk) == beneficiary_id), None)
        if child is None:
            return Response({'detail': _('That child is not linked to your account. Link them on the Family page first.'),
                             'error_type': 'not_your_child', 'status_code': 403, 'errors': {}}, status=403)
    try:
        if child is not None:
            grant = access_codes.redeem(child, None, request.data.get('code'), request=request, redeemed_by=user)
        else:
            grant = access_codes.redeem(user, visitor, request.data.get('code'), request=request)
    except access_codes.CodeError as exc:
        return _err(exc.code, exc.http)
    body = {'grant': _grant_row(grant)}
    if child is not None:
        body['for'] = {'id': str(child.pk), 'name': child.get_full_name() or child.display_identifier}
        _notify_child_of_code(child, user, grant)
    return Response(body, status=status.HTTP_201_CREATED)


def _notify_child_of_code(child, guardian, grant):
    from django.db import transaction

    def _send():
        from apps.notifications.models import Notification
        from apps.notifications.services import dispatch_alert
        who = guardian.get_full_name() or _('Your parent')
        dispatch_alert(child, notification_type=Notification.TYPE_ASSESSMENT_ALERT,
                       title=_('Exam access unlocked for you'),
                       message=_('%(who)s redeemed an access code for your account. Your timed exams are ready.')
                       % {'who': who},
                       action_url='/exams/practice/', action_text=_('Start practising'),
                       related_object_type='exam_access_grant', related_object_id=str(grant.pk),
                       idempotency_key=f'code-for-child:{grant.pk}')
    transaction.on_commit(_send)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def access_purchase(request):
    """Open (or reuse) the caller's exam-access fee account. Pay it on
    how_to_pay_url (the finance self-service page)."""
    try:
        account, created = purchases.start_purchase(request.user, request=request)
    except purchases.PurchaseError as exc:
        return _err(exc.code, exc.http)
    return Response(purchases.describe(account), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


def _account_name(user) -> str:
    name = ' '.join(str(user.get_full_name() if hasattr(user, 'get_full_name') else '').split())
    return name if len(name) >= 2 else 'Account holder'


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([ExamVisitorThrottle])
def access_verify_contact_start(request):
    """Signed-in account without a verified contact (reason 'verify_contact'):
    body {contact, consent: true} sends a 6-digit code exactly like the
    visitor flow (same limits, same enumeration-safe 202)."""
    try:
        out = visitors.begin(_account_name(request.user), request.data.get('contact'),
                             request.data.get('consent'), request=request)
    except visitors.VisitorError as exc:
        return _err(exc.code, exc.http)
    out['detail'] = _('If this contact can receive messages, a 6-digit code is on its way.')
    return Response(out, status=status.HTTP_202_ACCEPTED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([ExamVisitorThrottle])
def access_verify_contact_confirm(request):
    """Body {contact, code}. Links the contact's visitor record to the account,
    so the free allowance is shared by contact. No cookie is set."""
    try:
        visitor = visitors.confirm_for_user(request.user, request.data.get('contact'), request.data.get('code'),
                                            request=request)
    except visitors.VisitorError as exc:
        return _err(exc.code, exc.http)
    return Response({'verified': True, 'contact_masked': visitor.contact_masked,
                     'contact_kind': visitor.contact_kind})


@api_view(['GET'])
@permission_classes([AllowAny])
def public_mocks(request):
    """Mock exams offered to everyone (the free page): active, `public`,
    platform-level (no organisation or class) and open now. Exam mode only."""
    now = timezone.now()
    rows = (ExamMock.objects.filter(is_active=True, public=True, organization__isnull=True, target_group__isnull=True)
            .filter(Q(opens_at__isnull=True) | Q(opens_at__lte=now))
            .filter(Q(closes_at__isnull=True) | Q(closes_at__gte=now))
            .order_by('exam_type', 'subject', 'title')[:100])
    resp = Response({'results': [{'id': str(m.pk), 'title': m.title, 'exam_type': m.exam_type,
                                  'subject': m.subject, 'year': m.year, 'question_count': m.question_count,
                                  'closes_at': m.closes_at} for m in rows]})
    resp['Cache-Control'] = 'public, max-age=60'
    return resp


# ── Admin: shared bits ─────────────────────────────────────────────────

class IsSuperadminOnly(BasePermission):
    """Allows access only to Superadmin users."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and
                    (request.user.is_superuser or getattr(request.user, 'role', '') == 'superadmin'))


class CanManageAccessCodes(BasePermission):
    """Allows sales accounts, admins, and superadmins to generate/sell/print codes within scope."""
    def has_permission(self, request, view):
        return exam_admin.can_manage_access_codes(request.user)


def _mask_email(email):
    """'aminata.k@example.com' -> 'a•••@example.com'."""
    local, sep, domain = (email or '').partition('@')
    return f'{local[:1]}•••{sep}{domain}' if sep else ''


ADMIN_PERMS = [IsAuthenticated, IsAdminOrAbove]
CODE_PERMS = [IsAuthenticated, CanManageAccessCodes]


def _clean_exam_types(values):
    out = []
    for t in values or []:
        t = str(t).strip().upper()
        if t not in EXAM_TYPES:
            raise serializers.ValidationError(_('Unknown exam.'))
        if t not in out:
            out.append(t)
    return out


def _clean_subjects(values):
    if not isinstance(values, list):
        raise serializers.ValidationError(_('Send a list.'))
    out = []
    for s in values:
        s = ' '.join(str(s).split())[:100]
        if s and s.lower() not in {x.lower() for x in out}:
            out.append(s)
    return out[:50]


def _audit(request, action_name, row, before=None, after=None, reason=''):
    record_admin_action(request.user, action_name, row._meta.db_table, str(row.pk), before=before, after=after,
                        reason=reason, request=request)


PREVIEW_CACHE_SECONDS = 60


@api_view(['GET'])
@permission_classes([AllowAny])
@throttle_classes([ExamPreviewThrottle])
def duration_preview(request):
    """?exam_type&subject&paper_label&count&kind&paper_id&mock_id[&year&topic] -> the
    time the sitting would get (same resolver as session start) before it is begun."""
    import hashlib
    from dataclasses import asdict
    from django.core.cache import cache
    from .services import sessions as exam_sessions
    user, _visitor = _actor(request)
    try:
        spec = exam_sessions.parse_spec(request.query_params)
    except exam_sessions.SessionError as exc:
        return _err(exc.code, exc.http)
    # Building the set is the expensive part: one answer per (spec, viewer)
    # for PREVIEW_CACHE_SECONDS. The seed does not change the time.
    fields = dict(asdict(spec), seed=None)
    key = 'exam-preview:' + hashlib.sha256(
        repr((sorted(fields.items()), str(user.pk) if user is not None else 'anon')).encode()).hexdigest()
    out = cache.get(key)
    if out is None:
        try:
            out = exam_sessions.preview(user, spec)
        except exam_sessions.SessionError as exc:
            return _err(exc.code, exc.http)
        cache.set(key, out, PREVIEW_CACHE_SECONDS)
    resp = Response(out)
    resp['Cache-Control'] = 'private, max-age=30'
    return resp


# ── Durations (platform staff write; any admin reads) ──────────────────

class DurationSerializer(serializers.ModelSerializer):
    is_approved = serializers.BooleanField(read_only=True)

    class Meta:
        model = ExamDuration
        fields = ['id', 'exam_type', 'subject', 'paper_label', 'minutes', 'question_count', 'basis', 'source',
                  'approved_by', 'approved_at', 'is_active', 'is_approved', 'created_at', 'updated_at']
        read_only_fields = ['approved_by', 'approved_at', 'created_at', 'updated_at']

    def validate_minutes(self, v):
        if not 1 <= v <= 600:
            raise serializers.ValidationError(_('Enter between 1 and 600 minutes.'))
        return v

    def validate(self, data):
        merged = {f: data.get(f, getattr(self.instance, f, None)) for f in
                  ('exam_type', 'subject', 'paper_label', 'basis', 'source', 'is_active')}
        if merged['basis'] == ExamDuration.BASIS_OFFICIAL and not str(merged['source'] or '').strip():
            raise serializers.ValidationError({'source': _('An official time needs its source.')})
        if merged['is_active'] is not False:
            clash = ExamDuration.objects.filter(is_active=True, exam_type=merged['exam_type'],
                                                subject__iexact=merged['subject'] or '',
                                                paper_label__iexact=merged['paper_label'] or '')
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError({'paper_label': _('There is already an active time for this paper.')})
        return data


class DurationViewSet(viewsets.ModelViewSet):
    serializer_class = DurationSerializer
    permission_classes = ADMIN_PERMS
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = ExamDuration.objects.all()
        p = self.request.query_params
        if p.get('exam_type'):
            qs = qs.filter(exam_type=p['exam_type'].upper())
        if p.get('subject'):
            qs = qs.filter(subject__iexact=p['subject'])
        return qs

    def perform_create(self, serializer):
        exam_admin.require_platform(self.request.user)
        row = serializer.save(created_by=self.request.user)
        _audit(self.request, 'EXAM_DURATION_CREATE', row, after=DurationSerializer(row).data)

    def perform_update(self, serializer):
        exam_admin.require_platform(self.request.user)
        before = DurationSerializer(serializer.instance).data
        # Any change needs a fresh approval before it takes effect.
        row = serializer.save(approved_by=None, approved_at=None)
        _audit(self.request, 'EXAM_DURATION_UPDATE', row, before=before, after=DurationSerializer(row).data)

    def perform_destroy(self, instance):
        exam_admin.require_platform(self.request.user)
        _audit(self.request, 'EXAM_DURATION_DELETE', instance, before=DurationSerializer(instance).data)
        instance.delete()

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        exam_admin.require_platform(request.user)
        row = self.get_object()
        if row.basis == ExamDuration.BASIS_OFFICIAL and not (row.source or '').strip():
            return _err('source_required')
        row.approved_by = request.user
        row.approved_at = timezone.now()
        row.save(update_fields=['approved_by', 'approved_at', 'updated_at'])
        _audit(request, 'EXAM_DURATION_APPROVE', row, after={'minutes': row.minutes, 'basis': row.basis})
        return Response(DurationSerializer(row).data)


# ── Institution policies ───────────────────────────────────────────────

class PolicySerializer(serializers.ModelSerializer):
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all(), required=False)
    organization_name = serializers.CharField(source='organization.name', read_only=True)

    class Meta:
        model = InstitutionExamPolicy
        fields = ['id', 'organization', 'organization_name', 'mode', 'attempts_per_period', 'period', 'exam_types',
                  'subjects', 'years', 'valid_from', 'valid_until', 'sponsored', 'is_active', 'updated_by',
                  'created_at', 'updated_at']
        read_only_fields = ['updated_by', 'created_at', 'updated_at']

    def validate_exam_types(self, v):
        return _clean_exam_types(v)

    def validate_subjects(self, v):
        return _clean_subjects(v)

    def validate_years(self, v):
        out = []
        for y in v or []:
            try:
                y = int(y)
            except (TypeError, ValueError):
                raise serializers.ValidationError(_('Enter years such as 2019.'))
            if not 1950 <= y <= 2100:
                raise serializers.ValidationError(_('Enter years such as 2019.'))
            out.append(y)
        return sorted(set(out))

    def validate(self, data):
        mode = data.get('mode', getattr(self.instance, 'mode', None))
        n = data.get('attempts_per_period', getattr(self.instance, 'attempts_per_period', 0))
        if mode == InstitutionExamPolicy.MODE_LIMITED and not n:
            raise serializers.ValidationError({'attempts_per_period': _('Say how many exams are allowed.')})
        start = data.get('valid_from', getattr(self.instance, 'valid_from', None))
        end = data.get('valid_until', getattr(self.instance, 'valid_until', None))
        if start and end and end < start:
            raise serializers.ValidationError({'valid_until': _('The end date is before the start date.')})
        return data


def _policy_snapshot(p):
    return {k: getattr(p, k) for k in ('mode', 'attempts_per_period', 'period', 'exam_types', 'subjects', 'years',
                                       'valid_from', 'valid_until', 'sponsored', 'is_active')}


class PolicyViewSet(viewsets.ModelViewSet):
    serializer_class = PolicySerializer
    permission_classes = ADMIN_PERMS
    pagination_class = StandardPagination

    def get_queryset(self):
        return exam_admin.scope(InstitutionExamPolicy.objects.select_related('organization'), self.request.user)

    def perform_create(self, serializer):
        org = exam_admin.organization_for_write(self.request.user, serializer.validated_data.get('organization'))
        if org is None:
            raise ValidationError({'organization': _('Choose the institution.')})
        if InstitutionExamPolicy.objects.filter(organization=org).exists():
            raise ValidationError({'organization': _('This institution already has an exam policy. Edit it instead.')})
        row = serializer.save(organization=org, updated_by=self.request.user)
        _audit(self.request, 'EXAM_POLICY_CHANGE', row, after=dict(_policy_snapshot(row),
                                                                    organization=str(org.pk)))

    def perform_update(self, serializer):
        serializer.validated_data.pop('organization', None)   # a policy never moves to another institution
        before = _policy_snapshot(serializer.instance)
        row = serializer.save(updated_by=self.request.user)
        _audit(self.request, 'EXAM_POLICY_CHANGE', row, before=before, after=_policy_snapshot(row))

    def perform_destroy(self, instance):
        _audit(self.request, 'EXAM_POLICY_DELETE', instance, before=_policy_snapshot(instance))
        instance.delete()


# ── Access codes ───────────────────────────────────────────────────────

def _public_base_for_request(request) -> str:
    from django.conf import settings as dj_settings
    configured = (getattr(dj_settings, 'PASSMARK_PUBLIC_BASE_URL', '') or '').strip().rstrip('/')
    try:
        host = request.get_host()
        req_base = f'{request.scheme}://{host}'.rstrip('/')
    except Exception:
        req_base = ''
    if req_base and ('localhost' in req_base or '127.0.0.1' in req_base):
        return req_base
    return configured or req_base or 'https://passmark.online'


def _extract_code_payload_lists(d):
    exam_types = d.get('exam_types')
    if hasattr(d, 'getlist') and not exam_types:
        exam_types = d.getlist('exam_types')
    if isinstance(exam_types, str):
        exam_types = [t.strip() for t in exam_types.split(',') if t.strip()]
    exam_types = exam_types or []

    subjects = d.get('subjects')
    if hasattr(d, 'getlist') and not subjects:
        subjects = d.getlist('subjects')
    if isinstance(subjects, str):
        subjects = [s.strip() for s in subjects.split(',') if s.strip()]
    subjects = subjects or []
    return exam_types, subjects


class CodeSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source='organization.name', read_only=True, default=None)
    plan_name = serializers.CharField(source='plan.name', read_only=True, default=None)
    sold_by_name = serializers.SerializerMethodField()
    created_by_name = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    vendor_name = serializers.CharField(source='vendor.name', read_only=True, default=None)
    last_printed_by_name = serializers.SerializerMethodField()
    print_state = serializers.SerializerMethodField()
    reprintable = serializers.SerializerMethodField()
    can_send = serializers.SerializerMethodField()

    class Meta:
        model = ExamAccessCode
        fields = [
            'id', 'code_hint', 'code_category', 'code_type', 'label', 'plan', 'plan_name',
            'organization', 'organization_name', 'exam_types', 'subjects',
            'max_redemptions', 'redemptions', 'attempts_per_redemption', 'valid_days',
            'starts_at', 'expires_at', 'is_active', 'deactivated_at', 'deactivate_reason',
            'revoked_at', 'revoke_reason', 'sale_status', 'sale_price', 'sale_currency',
            'payment_method', 'buyer_name', 'buyer_phone', 'sale_reference',
            'sold_by', 'sold_by_name', 'sold_at', 'created_by', 'created_by_name',
            'status', 'created_at',
            'vendor', 'vendor_name', 'vendor_assigned_at',
            'print_count', 'first_printed_at', 'last_printed_at', 'last_printed_by_name',
            'print_state', 'reprintable', 'commission_percent', 'commission_amount',
            'buyer_email', 'sale_receipt_number', 'code_send_count', 'code_last_sent_at',
            'code_last_sent_to', 'can_send',
        ]
        read_only_fields = fields

    def get_status(self, obj):
        return access_codes.status_of(obj)

    def get_print_state(self, obj):
        return 'printed' if obj.print_count else 'not_printed'

    def get_reprintable(self, obj):
        return bool(obj.code_ciphertext)

    def get_can_send(self, obj):
        from .services.code_delivery import MAX_SENDS
        return bool(obj.sale_status == ExamAccessCode.SALE_SOLD and obj.code_ciphertext and not obj.revoked_at
                    and obj.code_send_count < MAX_SENDS)

    def get_last_printed_by_name(self, obj):
        u = getattr(obj, 'last_printed_by', None)
        if not u:
            return None
        return u.get_full_name() or getattr(u, 'display_identifier', u.email)

    def get_sold_by_name(self, obj):
        u = getattr(obj, 'sold_by', None)
        if not u:
            return None
        return u.get_full_name() or getattr(u, 'display_identifier', u.email)

    def get_created_by_name(self, obj):
        u = getattr(obj, 'created_by', None)
        if not u:
            return None
        return u.get_full_name() or getattr(u, 'display_identifier', u.email)


class CodeViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Searchable, filterable, paginated access code & voucher sales management.
    Full codes are never stored or listed: a new code is returned once, by
    ``create`` / ``bulk_create``, and the page offers copy, complimentary-card
    PDF vouchers, sharing, and downloads from that answer (``print_new``)."""
    serializer_class = CodeSerializer
    permission_classes = CODE_PERMS
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = exam_admin.code_scope(
            ExamAccessCode.objects.select_related('organization', 'plan', 'sold_by', 'created_by',
                                                  'vendor', 'last_printed_by'),
            self.request.user,
        )
        qs = _stock_finance_filters(qs, self.request.query_params)
        q = self.request.query_params.get('q', '').strip()
        if q:
            match = (
                Q(label__icontains=q)
                | Q(code_hint__icontains=q)
                | Q(organization__name__icontains=q)
                | Q(buyer_name__icontains=q)
                | Q(buyer_phone__icontains=q)
                | Q(sale_reference__icontains=q)
                | Q(buyer_email__icontains=q)
                | Q(sale_receipt_number__iexact=q)
            )
            exact = access_codes.find_by_plain(q)
            if exact is not None:
                match |= Q(pk=exact.pk)
            qs = qs.filter(match)
        category = self.request.query_params.get('category', '').strip()
        if category:
            qs = qs.filter(code_category=category)
        code_type = self.request.query_params.get('type', '').strip()
        if code_type:
            qs = qs.filter(code_type=code_type)
        sale_st = self.request.query_params.get('sale_status', '').strip()
        if sale_st:
            qs = qs.filter(sale_status=sale_st)
        pm = self.request.query_params.get('payment_method', '').strip()
        if pm:
            qs = qs.filter(payment_method=pm)

        st = self.request.query_params.get('status', '').strip()
        now = timezone.now()
        if st == 'active':
            qs = (
                qs.filter(is_active=True, revoked_at__isnull=True)
                .exclude(sale_status=ExamAccessCode.SALE_UNSOLD)
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
                .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
                .filter(Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions')))
            )
        elif st == 'unsold':
            qs = (
                qs.filter(is_active=True, revoked_at__isnull=True, sale_status=ExamAccessCode.SALE_UNSOLD)
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
                .filter(Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions')))
            )
        elif st == 'deactivated':
            qs = qs.filter(is_active=False, revoked_at__isnull=True).filter(
                Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions'))
            )
        elif st == 'revoked':
            qs = qs.filter(revoked_at__isnull=False)
        elif st == 'expired':
            qs = qs.filter(revoked_at__isnull=True, expires_at__lte=now).filter(
                Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions'))
            )
        elif st == 'pending_activation':
            qs = qs.filter(is_active=True, revoked_at__isnull=True, starts_at__gt=now)
        elif st == 'used_up':
            qs = qs.filter(revoked_at__isnull=True, max_redemptions__isnull=False, redemptions__gte=F('max_redemptions'))

        order_by = self.request.query_params.get('ordering', '-created_at')
        if order_by in ('created_at', '-created_at', 'redemptions', '-redemptions', 'expires_at', '-expires_at',
                        '-sold_at', 'sold_at', 'last_printed_at', '-last_printed_at'):
            qs = qs.order_by(order_by)

        return qs

    def _resolve_write_org(self, request, d):
        requested = None
        if d.get('organization'):
            requested = (
                Organization.objects.filter(pk=str(d.get('organization'))).first()
                if _is_uuid(d.get('organization'))
                else None
            )
            if requested is None:
                return None, _err('invalid_organization')
        org = exam_admin.code_organization_for_write(request.user, requested)
        return org, None

    def create(self, request, *args, **kwargs):
        from .services import code_exports

        d = request.data
        org, org_err = self._resolve_write_org(request, d)
        if org_err is not None:
            return org_err

        expires_at = None
        if d.get('expires_at'):
            expires_at = _parse_when(d.get('expires_at'))
            if expires_at is None:
                return _err('invalid_date')

        starts_at = None
        if d.get('starts_at'):
            starts_at = _parse_when(d.get('starts_at'))
            if starts_at is None:
                return _err('invalid_date')

        exam_types, subjects = _extract_code_payload_lists(d)

        try:
            row, plain = access_codes.create(
                request.user,
                organization=org,
                label=d.get('label', ''),
                request=request,
                plan=d.get('plan') or d.get('plan_id'),
                code_category=d.get('code_category'),
                code_type=d.get('code_type', 'limited'),
                exam_types=exam_types,
                subjects=subjects,
                max_redemptions=d.get('max_redemptions', 1),
                attempts_per_redemption=d.get('attempts_per_redemption', 1) if 'attempts_per_redemption' in d else 1,
                valid_days=d.get('valid_days'),
                starts_at=starts_at,
                expires_at=expires_at,
                sale_status=d.get('sale_status'),
                sale_price=d.get('sale_price'),
                sale_currency=d.get('sale_currency'),
                payment_method=d.get('payment_method'),
                buyer_name=d.get('buyer_name', ''),
                buyer_phone=d.get('buyer_phone', ''),
                sale_reference=d.get('sale_reference', ''),
                buyer_email=d.get('buyer_email', ''),
            )
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)

        base_url = _public_base_for_request(request)
        redeem_url = code_exports.build_redeem_url(plain, base_url=base_url)
        delivery = _send_if_asked(request, row, plain, base_url)
        body = CodeSerializer(ExamAccessCode.objects.get(pk=row.pk), context={'request': request}).data
        body['code'] = plain
        body['redeem_url'] = redeem_url
        body['qr_data_uri'] = code_exports.qr_data_uri(redeem_url)
        if delivery is not None:
            body['delivery'] = delivery
        resp = Response(body, status=status.HTTP_201_CREATED)
        resp['Cache-Control'] = 'no-store'
        return resp

    @action(detail=False, methods=['post'], url_path='bulk-create', permission_classes=CODE_PERMS)
    def bulk_create(self, request):
        """Bulk generate between 1 and 500 codes in one atomic batch (sales, admin, superadmin)."""
        from .services import code_exports

        d = request.data
        count = d.get('count', 1)
        org, org_err = self._resolve_write_org(request, d)
        if org_err is not None:
            return org_err

        expires_at = None
        if d.get('expires_at'):
            expires_at = _parse_when(d.get('expires_at'))
            if expires_at is None:
                return _err('invalid_date')

        starts_at = None
        if d.get('starts_at'):
            starts_at = _parse_when(d.get('starts_at'))
            if starts_at is None:
                return _err('invalid_date')

        exam_types, subjects = _extract_code_payload_lists(d)
        if _wants_send(d):
            try:
                if int(count) > SEND_BATCH_MAX:
                    return _err('too_many_to_send', 400, field='count')
            except (TypeError, ValueError):
                pass

        try:
            results = access_codes.bulk_create(
                request.user,
                count=count,
                organization=org,
                label=d.get('label', ''),
                request=request,
                plan=d.get('plan') or d.get('plan_id'),
                code_category=d.get('code_category'),
                code_type=d.get('code_type', 'limited'),
                exam_types=exam_types,
                subjects=subjects,
                max_redemptions=d.get('max_redemptions', 1),
                attempts_per_redemption=d.get('attempts_per_redemption', 1) if 'attempts_per_redemption' in d else 1,
                valid_days=d.get('valid_days'),
                starts_at=starts_at,
                expires_at=expires_at,
                sale_status=d.get('sale_status'),
                sale_price=d.get('sale_price'),
                sale_currency=d.get('sale_currency'),
                payment_method=d.get('payment_method'),
                buyer_name=d.get('buyer_name', ''),
                buyer_phone=d.get('buyer_phone', ''),
                sale_reference=d.get('sale_reference', ''),
                buyer_email=d.get('buyer_email', ''),
            )
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)

        base_url = _public_base_for_request(request)
        include_qr = len(results) <= 25
        out = []
        for row, plain in results:
            redeem_url = code_exports.build_redeem_url(plain, base_url=base_url)
            delivery = _send_if_asked(request, row, plain, base_url)
            data = CodeSerializer(ExamAccessCode.objects.get(pk=row.pk), context={'request': request}).data
            data['code'] = plain
            data['redeem_url'] = redeem_url
            if delivery is not None:
                data['delivery'] = delivery
            if include_qr:
                data['qr_data_uri'] = code_exports.qr_data_uri(redeem_url)
            out.append(data)
        resp = Response({'codes': out, 'count': len(out)}, status=status.HTTP_201_CREATED)
        resp['Cache-Control'] = 'no-store'
        return resp

    @action(detail=True, methods=['post'], url_path='record-sale', permission_classes=CODE_PERMS)
    def record_sale(self, request, pk=None):
        """Record payment (>= 2.00 SLE) for an unsold pre-printed voucher card."""
        row = self.get_object()
        d = request.data
        vendor, vendor_err = _vendor_from(d.get('vendor'))
        if vendor_err is not None:
            return vendor_err
        try:
            row = access_codes.record_sale(
                request.user,
                row,
                sale_price=d.get('sale_price'),
                sale_currency=d.get('sale_currency'),
                payment_method=d.get('payment_method', ''),
                buyer_name=d.get('buyer_name', ''),
                buyer_phone=d.get('buyer_phone', ''),
                sale_reference=d.get('sale_reference', ''),
                request=request,
                vendor=vendor,
                buyer_email=d.get('buyer_email', ''),
            )
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        delivery = _send_if_asked(request, row, None, _public_base_for_request(request))
        body = CodeSerializer(ExamAccessCode.objects.get(pk=row.pk), context={'request': request}).data
        if delivery is not None:
            body['delivery'] = delivery
        return Response(body)

    @action(detail=False, methods=['post'], url_path='bulk-action', permission_classes=CODE_PERMS)
    def bulk_action(self, request):
        """Perform batch operations: record_sale (sales/admin/superadmin), or activate/deactivate/extend/revoke (admin+)."""
        action_name = request.data.get('action')
        code_ids = request.data.get('code_ids') or []
        reason = request.data.get('reason', '')
        if not action_name or not code_ids:
            return _err('action_and_code_ids_required', 400)

        if action_name != 'record_sale' and not IsAdminOrAbove().has_permission(request, self):
            return _err('permission_denied', 403)

        from django.db import transaction

        codes = list(self.get_queryset().filter(pk__in=code_ids))
        updated = 0
        now = timezone.now()

        try:
            with transaction.atomic():
                if action_name == 'record_sale':
                    d = request.data
                    vendor, vendor_err = _vendor_from(d.get('vendor'))
                    if vendor_err is not None:
                        return vendor_err
                    for c in codes:
                        if c.sale_status == ExamAccessCode.SALE_UNSOLD and not c.revoked_at and c.is_active:
                            access_codes.record_sale(
                                request.user,
                                c,
                                sale_price=d.get('sale_price'),
                                sale_currency=d.get('sale_currency'),
                                payment_method=d.get('payment_method', ''),
                                buyer_name=d.get('buyer_name', ''),
                                buyer_phone=d.get('buyer_phone', ''),
                                sale_reference=d.get('sale_reference', ''),
                                request=request,
                                vendor=vendor,
                                buyer_email=d.get('buyer_email', ''),
                            )
                            updated += 1
                    if updated == 0:
                        raise access_codes.CodeError('no_unsold_codes_selected', 400)
                elif action_name == 'deactivate':
                    for c in codes:
                        if c.is_active and not c.revoked_at:
                            access_codes.deactivate(request.user, c, reason=reason, request=request)
                            updated += 1
                elif action_name == 'activate':
                    for c in codes:
                        if (
                            not c.is_active
                            and not c.revoked_at
                            and (c.max_redemptions is None or c.redemptions < c.max_redemptions)
                            and (c.expires_at is None or c.expires_at > now)
                        ):
                            access_codes.reactivate(request.user, c, request=request)
                            updated += 1
                elif action_name == 'extend':
                    new_exp = _parse_when(request.data.get('expires_at'))
                    if not new_exp:
                        return _err('invalid_expires_at', 400)
                    for c in codes:
                        access_codes.extend_expiration(request.user, c, new_exp, request=request)
                        updated += 1
                elif action_name == 'revoke':
                    for c in codes:
                        if not c.revoked_at:
                            access_codes.revoke(request.user, c, reason=reason or 'Bulk revocation', request=request)
                            updated += 1
                else:
                    return _err('invalid_action', 400)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)

        return Response({'success': True, 'updated_count': updated})

    @action(detail=False, methods=['get'], url_path='analytics', permission_classes=CODE_PERMS)
    def analytics(self, request):
        """Scoped KPI analytics, sales revenue by currency, velocity, and status metrics."""
        now = timezone.now()
        qs = exam_admin.code_scope(ExamAccessCode.objects.all(), request.user)

        total = qs.count()
        total_redemptions = qs.aggregate(Sum('redemptions'))['redemptions__sum'] or 0

        active_count = (
            qs.filter(is_active=True, revoked_at__isnull=True)
            .exclude(sale_status=ExamAccessCode.SALE_UNSOLD)
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
            .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
            .filter(Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions')))
            .count()
        )
        unsold_count = (
            qs.filter(is_active=True, revoked_at__isnull=True, sale_status=ExamAccessCode.SALE_UNSOLD)
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
            .filter(Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions')))
            .count()
        )
        used_up_count = qs.filter(
            revoked_at__isnull=True, max_redemptions__isnull=False, redemptions__gte=F('max_redemptions')
        ).count()
        expired_count = (
            qs.filter(revoked_at__isnull=True, expires_at__lte=now)
            .filter(Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions')))
            .count()
        )
        deactivated_count = (
            qs.filter(is_active=False, revoked_at__isnull=True)
            .filter(Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions')))
            .count()
        )
        revoked_count = qs.filter(revoked_at__isnull=False).count()

        expiring_soon = qs.filter(
            is_active=True, revoked_at__isnull=True,
            expires_at__gt=now, expires_at__lte=now + timedelta(days=7)
        ).count()

        exam_count = qs.filter(code_category='exam').count()
        subscription_count = qs.filter(code_category='subscription').count()

        sold_qs = qs.filter(sale_status=ExamAccessCode.SALE_SOLD, revoked_at__isnull=True)
        sold_count = sold_qs.count()
        revenue_rows = list(
            sold_qs.exclude(sale_price__isnull=True)
            .order_by()
            .values('sale_currency')
            .annotate(revenue=Sum('sale_price'), count=Count('id'))
            .order_by('sale_currency')
        )
        revenue_by_currency = [
            {
                'currency': r['sale_currency'] or 'SLE',
                'revenue': f"{r['revenue']:.2f}" if r['revenue'] is not None else '0.00',
                'count': r['count'],
            }
            for r in revenue_rows
        ]

        frequent = []
        for c in qs.order_by('-redemptions')[:5]:
            if c.redemptions > 0:
                frequent.append({
                    'id': str(c.id),
                    'label': c.label or f"...{c.code_hint}",
                    'category': c.code_category,
                    'redemptions': c.redemptions,
                    'max_redemptions': c.max_redemptions,
                })

        return Response({
            'total_codes': total,
            'active_codes': active_count,
            'unsold_codes': unsold_count,
            'sold_codes': sold_count,
            'used_up_codes': used_up_count,
            'expired_codes': expired_count,
            'deactivated_codes': deactivated_count,
            'revoked_codes': revoked_count,
            'total_redemptions': total_redemptions,
            'expiring_soon': expiring_soon,
            'exam_codes_count': exam_count,
            'subscription_codes_count': subscription_count,
            'revenue_by_currency': revenue_by_currency,
            'frequently_used': frequent,
        })

    @action(detail=False, methods=['get'], url_path='export', permission_classes=CODE_PERMS)
    def export(self, request):
        """Export scoped codes to Excel (.xlsx), CSV, or ReportLab PDF report with PassMark branding."""
        from django.http import HttpResponse
        from .services import code_exports

        qs = self.filter_queryset(self.get_queryset())
        code_ids_param = request.query_params.get('code_ids')
        if code_ids_param:
            ids = [i.strip() for i in code_ids_param.split(',') if i.strip()]
            qs = qs.filter(pk__in=ids)

        fmt = str(request.query_params.get('fmt', 'csv')).lower()
        view_mode = str(request.query_params.get('view', 'report')).lower()
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M')
        if fmt == 'pdf' and view_mode == 'vouchers':
            return _err('vouchers_need_new_codes', 400)

        if fmt == 'xlsx':
            content = code_exports.codes_to_xlsx(qs)
            resp = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            resp['Content-Disposition'] = f'attachment; filename="passmark-codes-{stamp}.xlsx"'
            resp['Cache-Control'] = 'no-store'
            return resp

        if fmt == 'pdf':
            content = code_exports.codes_to_pdf(
                qs, actor=request.user, mode=view_mode, base_url=_public_base_for_request(request)
            )
            resp = HttpResponse(content, content_type='application/pdf')
            disp = 'attachment' if request.query_params.get('download') == '1' else 'inline'
            prefix = 'vouchers' if view_mode == 'vouchers' else 'access-codes'
            resp['Content-Disposition'] = f'{disp}; filename="passmark-{prefix}-{stamp}.pdf"'
            resp['X-Frame-Options'] = 'SAMEORIGIN'
            resp['Cache-Control'] = 'no-store'
            return resp

        content = code_exports.codes_to_csv(qs)
        resp = HttpResponse(content, content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = f'attachment; filename="passmark-codes-{stamp}.csv"'
        resp['Cache-Control'] = 'no-store'
        return resp

    @action(detail=False, methods=['post'], url_path='print-new', permission_classes=CODE_PERMS)
    def print_new(self, request):
        """Complimentary-card PDFs (single 85x55mm card or A4 sheet) / CSV / Excel for newly generated codes.

        Body: ``{codes: ['XXXXX-XXXXX', ...], format: 'pdf'|'csv'|'xlsx', card_layout: 'single'|'sheet', inline: bool}``.
        Each code is matched by hash inside the caller's own scope, so this
        never reveals anything the caller does not already hold. Up to 500.
        """
        from django.http import HttpResponse
        from .services import code_exports

        raw = request.data.get('codes') or []
        if not isinstance(raw, list) or not raw:
            return _err('codes_required', 400)
        allowed_qs = exam_admin.code_scope(
            ExamAccessCode.objects.select_related('organization', 'plan'), request.user
        )
        if exam_admin.is_sales(request.user):
            allowed_qs = allowed_qs.filter(Q(created_by=request.user) | Q(sold_by=request.user))
        pairs = access_codes.rows_for_plain_codes(raw, queryset=allowed_qs)
        if not pairs:
            return _err('codes_not_found', 404)
        plains = {row.pk: plain for row, plain in pairs}
        qs = ExamAccessCode.objects.filter(pk__in=list(plains))
        fmt = str(request.data.get('format', 'pdf')).lower()
        card_layout = 'single' if str(request.data.get('card_layout', '')).lower() == 'single' else 'sheet'
        inline = str(request.data.get('inline', '')).lower() in ('1', 'true', 'yes') or request.data.get('inline') is True
        record_admin_action(request.user, 'EXAM_CODE_PRINT', 'exam_access_code', '', request=request,
                            extra={'count': len(plains), 'format': fmt, 'card_layout': card_layout,
                                   'hints': sorted(r.code_hint for r, _p in pairs)[:50]})
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M')
        if fmt == 'csv':
            resp = HttpResponse(code_exports.codes_to_csv(qs, plains), content_type='text/csv; charset=utf-8')
            resp['Content-Disposition'] = f'attachment; filename="passmark-new-codes-{stamp}.csv"'
        elif fmt == 'xlsx':
            resp = HttpResponse(code_exports.codes_to_xlsx(qs, plains), content_type=(
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))
            resp['Content-Disposition'] = f'attachment; filename="passmark-new-codes-{stamp}.xlsx"'
        else:
            pdf_bytes = code_exports.codes_to_pdf(
                qs,
                actor=request.user,
                mode='vouchers',
                plains=plains,
                card_layout=card_layout,
                base_url=_public_base_for_request(request),
            )
            access_codes.mark_printed(request.user, [r for r, _p in pairs], request=request)
            resp = HttpResponse(pdf_bytes, content_type='application/pdf')
            disp = 'inline' if inline else 'attachment'
            suffix = 'card' if card_layout == 'single' else 'cards-sheet'
            resp['Content-Disposition'] = f'{disp}; filename="passmark-voucher-{suffix}-{stamp}.pdf"'
            resp['X-Frame-Options'] = 'SAMEORIGIN'
        resp['Cache-Control'] = 'no-store'
        return resp

    @action(detail=True, methods=['get'], permission_classes=CODE_PERMS)
    def receipt(self, request, pk=None):
        """GET codes/<id>/receipt/ (?inline=1): the PDF receipt of a sold code."""
        from django.http import HttpResponse
        from .services import code_delivery

        row = self.get_object()
        if row.sale_status != ExamAccessCode.SALE_SOLD:
            return _err('code_not_sold', 400)
        resp = HttpResponse(code_delivery.receipt_pdf(row, _public_base_for_request(request)),
                            content_type='application/pdf')
        disp = 'inline' if request.query_params.get('inline') == '1' else 'attachment'
        resp['Content-Disposition'] = f'{disp}; filename="{code_delivery.receipt_filename(row)}"'
        resp['X-Frame-Options'] = 'SAMEORIGIN'
        resp['Cache-Control'] = 'private, no-store'
        return resp

    @action(detail=True, methods=['post'], permission_classes=CODE_PERMS)
    def send(self, request, pk=None):
        """POST codes/<id>/send/ {phone?, email?}: send a sold code to its buyer (SMS / email)."""
        from .services import code_delivery

        row = self.get_object()
        try:
            out = code_delivery.send_code(request.user, row, phone=request.data.get('phone', ''),
                                          email=request.data.get('email', ''), request=request,
                                          base_url=_public_base_for_request(request))
        except access_codes.CodeError as exc:
            channels = getattr(exc, 'channels', None)
            if channels is None:
                return _err(exc.code, exc.http, field=exc.field)
            resp = _err(exc.code, exc.http, field=exc.field, channels=channels)
            resp.data['detail'] = code_delivery.delivery_failure_detail(channels)
            return resp
        body = CodeSerializer(ExamAccessCode.objects.get(pk=row.pk), context={'request': request}).data
        body['delivery'] = out
        return Response(body)

    @action(detail=False, methods=['post'], url_path='print-stock', permission_classes=ADMIN_PERMS)
    def print_stock(self, request):
        """Print (or reprint) voucher cards from stock, by id.

        Body: ``{code_ids: [...], card_layout: 'sheet'|'single', inline: bool}``.
        Only unsold, unrevoked stock codes in the caller's scope that still
        hold an encrypted copy can be printed (services/code_vault.py). Each
        printed code's print count and times are updated and the batch is
        audited by hint. Up to 500 per call.
        """
        from django.http import HttpResponse
        from .services import code_exports, code_vault

        ids = [str(i) for i in (request.data.get('code_ids') or []) if _is_uuid(i)][:500]
        if not ids:
            return _err('code_ids_required', 400)
        rows = list(self.get_queryset().filter(
            pk__in=ids, sale_status=ExamAccessCode.SALE_UNSOLD, revoked_at__isnull=True,
        ).exclude(code_ciphertext=''))
        plains, _skipped = code_vault.reveal_for_print(rows)
        if not plains:
            return _err('codes_not_reprintable', 404)
        printable = [r for r in rows if r.pk in plains]
        reprint = any(r.print_count for r in printable)
        card_layout = 'single' if str(request.data.get('card_layout', '')).lower() == 'single' else 'sheet'
        inline = str(request.data.get('inline', '')).lower() in ('1', 'true', 'yes') or request.data.get('inline') is True
        pdf_bytes = code_exports.codes_to_pdf(
            ExamAccessCode.objects.filter(pk__in=list(plains)).select_related('organization', 'plan'),
            actor=request.user, mode='vouchers', plains=plains, card_layout=card_layout,
            base_url=_public_base_for_request(request),
        )
        access_codes.mark_printed(request.user, printable, request=request, reprint=reprint)
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M')
        resp = HttpResponse(pdf_bytes, content_type='application/pdf')
        disp = 'inline' if inline else 'attachment'
        resp['Content-Disposition'] = f'{disp}; filename="passmark-stock-vouchers-{stamp}.pdf"'
        resp['X-Frame-Options'] = 'SAMEORIGIN'
        resp['Cache-Control'] = 'no-store'
        resp['X-Printed-Count'] = str(len(printable))
        resp['X-Skipped-Count'] = str(len(ids) - len(printable))
        return resp

    @action(detail=False, methods=['post'], url_path='assign-vendor', permission_classes=ADMIN_PERMS)
    def assign_vendor(self, request):
        """Hand unsold stock cards to a vendor: ``{code_ids: [...], vendor: <uuid>|null}``."""
        ids = [str(i) for i in (request.data.get('code_ids') or []) if _is_uuid(i)][:500]
        if not ids:
            return _err('code_ids_required', 400)
        vendor = None
        if request.data.get('vendor'):
            vendor, vendor_err = _vendor_from(request.data.get('vendor'))
            if vendor_err is not None:
                return vendor_err
        rows = list(self.get_queryset().filter(pk__in=ids))
        try:
            n = access_codes.assign_vendor(request.user, rows, vendor, request=request)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        return Response({'success': True, 'updated_count': n})

    @action(detail=False, methods=['get'], url_path='stock-summary', permission_classes=CODE_PERMS)
    def stock_summary(self, request):
        """Counts for the stock page: unsold stock, printed vs not, by vendor."""
        stock = _in_stock(exam_admin.code_scope(ExamAccessCode.objects.all(), request.user))
        by_vendor = list(
            stock.order_by().values('vendor', 'vendor__name')
            .annotate(count=Count('id'), printed=Count('id', filter=Q(print_count__gt=0)))
            .order_by('vendor__name')
        )
        return Response({
            'in_stock': stock.count(),
            'printed': stock.filter(print_count__gt=0).count(),
            'not_printed': stock.filter(print_count=0).count(),
            'reprintable': stock.exclude(code_ciphertext='').count(),
            'not_reprintable': stock.filter(code_ciphertext='').count(),
            'with_vendor': stock.filter(vendor__isnull=False).count(),
            'by_vendor': [{'vendor': str(r['vendor']) if r['vendor'] else None,
                           'vendor_name': r['vendor__name'] or None,
                           'count': r['count'], 'printed': r['printed']} for r in by_vendor],
        })

    @action(detail=False, methods=['get'], url_path='finance', permission_classes=ADMIN_PERMS)
    def finance(self, request):
        """Voucher finance overview: what has been sold, used, and is still in stock.

        Query: ``from`` / ``to`` (YYYY-MM-DD, on ``sold_at``), ``vendor``.
        Scoped like the list (a superadmin sees the whole platform).
        """
        from datetime import datetime as _dt
        from django.db.models.functions import TruncMonth

        base = exam_admin.code_scope(ExamAccessCode.objects.all(), request.user)
        vendor_param = request.query_params.get('vendor', '').strip()
        if vendor_param == 'none':
            base = base.filter(vendor__isnull=True)
        elif _is_uuid(vendor_param):
            base = base.filter(vendor_id=vendor_param)
        sold = base.filter(sale_status=ExamAccessCode.SALE_SOLD)
        for key, lookup in (('from', 'sold_at__date__gte'), ('to', 'sold_at__date__lte')):
            raw = request.query_params.get(key, '').strip()
            if raw:
                try:
                    sold = sold.filter(**{lookup: _dt.strptime(raw, '%Y-%m-%d').date()})
                except ValueError:
                    return _err('invalid_date', 400, field=key)
        paid = sold.filter(revoked_at__isnull=True)
        used = Q(redemptions__gt=0)

        def money(qs):
            rows = (qs.exclude(sale_price__isnull=True).order_by().values('sale_currency')
                    .annotate(revenue=Sum('sale_price'), count=Count('id')).order_by('sale_currency'))
            return [{'currency': r['sale_currency'] or 'SLE', 'revenue': f"{r['revenue']:.2f}",
                     'count': r['count']} for r in rows]

        def grouped(field, label_field):
            out = {}
            rows = (paid.order_by().values(field, label_field, 'sale_currency')
                    .annotate(count=Count('id'), used=Count('id', filter=used),
                              revenue=Sum('sale_price'), commission=Sum('commission_amount'))
                    .order_by(label_field))
            for r in rows:
                key = str(r[field]) if r[field] else ''
                g = out.setdefault(key, {'id': key or None, 'name': r[label_field] or None,
                                         'sold': 0, 'used': 0, 'revenue': [], 'commission_due': []})
                g['sold'] += r['count']
                g['used'] += r['used']
                g['revenue'].append({'currency': r['sale_currency'] or 'SLE',
                                     'amount': f"{(r['revenue'] or 0):.2f}"})
                if r['commission']:
                    g['commission_due'].append({'currency': r['sale_currency'] or 'SLE',
                                                'amount': f"{r['commission']:.2f}"})
            return list(out.values())

        vendors = grouped('vendor', 'vendor__name')
        stock_by_vendor = dict(
            (str(r['vendor']) if r['vendor'] else '', r['n'])
            for r in _in_stock(base).order_by().values('vendor').annotate(n=Count('id'))
        )
        from apps.billing.models import CodeVendor
        from apps.billing.vendors import statement as vendor_statement
        vendor_rows = {str(v.pk): v for v in CodeVendor.objects.filter(pk__in=[g['id'] for g in vendors if g['id']])}
        commissions = dict((pk, v.commission_percent) for pk, v in vendor_rows.items())
        for g in vendors:
            v = vendor_rows.get(g['id'] or '')
            g['balance'] = [{'currency': r['currency'], 'remitted': r['remitted'], 'amount': r['balance']}
                            for r in vendor_statement(v)['all_time']] if v else []
            g['in_stock'] = stock_by_vendor.get(g['id'] or '', 0)
            pct = commissions.get(g['id'] or '')
            # Current rate, for display; commission_due sums each sale's saved amount.
            g['commission_percent'] = f'{pct:.2f}' if pct is not None else None

        sellers = grouped('sold_by', 'sold_by__email')
        methods = [
            {'method': r['payment_method'] or '', 'count': r['count']}
            for r in paid.order_by().values('payment_method').annotate(count=Count('id')).order_by('-count')
        ]
        monthly = [
            {'month': r['m'].strftime('%Y-%m') if r['m'] else '', 'sold': r['n']}
            for r in paid.annotate(m=TruncMonth('sold_at')).order_by().values('m')
            .annotate(n=Count('id')).order_by('m')
        ][-12:]

        return Response({
            'generated': base.count(),
            'in_stock': _in_stock(base).count(),
            'stock_printed': _in_stock(base).filter(print_count__gt=0).count(),
            'stock_not_printed': _in_stock(base).filter(print_count=0).count(),
            'complimentary': base.filter(sale_status=ExamAccessCode.SALE_COMPLIMENTARY).count(),
            'sold': paid.count(),
            'sold_used': paid.filter(used).count(),
            'sold_unused': paid.exclude(used).count(),
            'sold_revoked': sold.filter(revoked_at__isnull=False).count(),
            'used_total': base.filter(used).count(),
            'revenue_by_currency': money(paid),
            'by_vendor': vendors,
            'by_seller': sellers,
            'by_payment_method': methods,
            'monthly': monthly,
        })

    @action(detail=True, methods=['post'], permission_classes=ADMIN_PERMS)
    def deactivate(self, request, pk=None):
        row = self.get_object()
        try:
            row = access_codes.deactivate(request.user, row, request.data.get('reason', ''), request=request)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        return Response(CodeSerializer(row, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=ADMIN_PERMS)
    def reactivate(self, request, pk=None):
        row = self.get_object()
        try:
            row = access_codes.reactivate(request.user, row, request=request)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        return Response(CodeSerializer(row, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=ADMIN_PERMS)
    def extend(self, request, pk=None):
        row = self.get_object()
        new_exp = _parse_when(request.data.get('expires_at'))
        if not new_exp:
            return _err('invalid_expires_at', 400)
        try:
            row = access_codes.extend_expiration(request.user, row, new_exp, request=request)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        return Response(CodeSerializer(row, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=ADMIN_PERMS)
    def revoke(self, request, pk=None):
        row = self.get_object()
        try:
            row = access_codes.revoke(request.user, row, request.data.get('reason'), request=request,
                                      revoke_grants=str(request.data.get('revoke_grants')).lower() in ('true', '1'))
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        return Response(CodeSerializer(row, context={'request': request}).data)

    @action(detail=True, methods=['get'])
    def redemptions(self, request, pk=None):
        row = self.get_object()
        platform = exam_admin.is_platform(request.user)
        # Sales staff confirm a card was used; they don't get customers' emails.
        sales_only = exam_admin.is_sales(request.user)
        out = []
        for g in row.grants.select_related('user', 'visitor').order_by('-created_at')[:500]:
            if g.user_id:
                who = g.user.get_full_name() or getattr(g.user, 'display_identifier', '')
                email = getattr(g.user, 'email', '')
                if sales_only:
                    email = _mask_email(email)
            else:
                who = g.visitor.contact_masked if platform else _('Visitor')
                email = ''
            out.append({
                'holder': 'user' if g.user_id else 'visitor',
                'holder_label': who,
                'email': email,
                'redeemed_at': g.created_at,
                'attempts_used': g.attempts_used,
                'attempts_allowed': g.attempts_allowed,
                'revoked_at': g.revoked_at,
                'exam_types': g.exam_types,
                'subjects': g.subjects
            })
        return Response({'results': out})


SEND_BATCH_MAX = 20


def _wants_send(d):
    return str(d.get('send_to_buyer', '')).lower() in ('1', 'true', 'yes')


def _send_if_asked(request, row, plain, base_url):
    """Send a just-sold code to its buyer when the form asked to. The sale
    stands even when sending fails; the answer says what happened."""
    if not _wants_send(request.data) or row.sale_status != ExamAccessCode.SALE_SOLD:
        return None
    from .services import code_delivery
    try:
        return code_delivery.send_code(request.user, row, plain=plain, request=request, base_url=base_url)
    except access_codes.CodeError as exc:
        channels = getattr(exc, 'channels', None)
        if channels is not None:
            return {'error': exc.code, 'channels': channels,
                    'detail': code_delivery.delivery_failure_detail(channels)}
        return {'error': exc.code, 'detail': str(ERROR_MESSAGES.get(exc.code, exc.code))}


def _in_stock(qs):
    """Unsold cards that can still be sold: not revoked, used up or expired."""
    now = timezone.now()
    return (qs.filter(sale_status=ExamAccessCode.SALE_UNSOLD, revoked_at__isnull=True)
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
            .filter(Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions'))))


def _stock_finance_filters(qs, params):
    """Extra list filters for the stock and finance pages."""
    from datetime import datetime as _dt
    if params.get('stock') in ('1', 'true', 'yes'):
        qs = _in_stock(qs)
    printed = params.get('printed', '').strip()
    if printed == 'yes':
        qs = qs.filter(print_count__gt=0)
    elif printed == 'no':
        qs = qs.filter(print_count=0)
    if params.get('reprintable') in ('1', 'true', 'yes'):
        qs = qs.exclude(code_ciphertext='')
    vendor = params.get('vendor', '').strip()
    if vendor == 'none':
        qs = qs.filter(vendor__isnull=True)
    elif _is_uuid(vendor):
        qs = qs.filter(vendor_id=vendor)
    used = params.get('used', '').strip()
    if used == 'yes':
        qs = qs.filter(redemptions__gt=0)
    elif used == 'no':
        qs = qs.filter(redemptions=0)
    for key, lookup in (('sold_from', 'sold_at__date__gte'), ('sold_to', 'sold_at__date__lte')):
        raw = params.get(key, '').strip()
        if raw:
            try:
                qs = qs.filter(**{lookup: _dt.strptime(raw, '%Y-%m-%d').date()})
            except ValueError:
                pass
    return qs


def _vendor_from(raw):
    """-> (CodeVendor | None, error Response | None) for an optional vendor id."""
    from apps.billing.models import CodeVendor
    if raw in (None, ''):
        return None, None
    if not _is_uuid(raw):
        return None, _err('invalid_vendor', 400, field='vendor')
    vendor = CodeVendor.objects.filter(pk=str(raw), is_active=True).first()
    if vendor is None:
        return None, _err('invalid_vendor', 400, field='vendor')
    return vendor, None


def _is_uuid(v) -> bool:
    import uuid
    try:
        uuid.UUID(str(v))
        return True
    except (TypeError, ValueError, AttributeError):
        return False


def _parse_when(v):
    if not isinstance(v, str):
        return None
    dt = parse_datetime(v)
    if dt is None:
        d = parse_date(v)
        if d is None:
            return None
        dt = datetime.combine(d, time(23, 59, 59))
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


# ── Mocks ──────────────────────────────────────────────────────────────

class MockSerializer(serializers.ModelSerializer):
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all(), required=False,
                                                      allow_null=True)

    class Meta:
        model = ExamMock
        fields = ['id', 'title', 'exam_type', 'country', 'subject', 'year', 'paper', 'paper_label', 'question_count', 'duration',
                  'organization', 'target_group', 'opens_at', 'closes_at', 'public', 'is_active', 'created_at',
                  'updated_at']
        read_only_fields = ['created_at', 'updated_at']

    def validate_question_count(self, v):
        if not 1 <= v <= 150:
            raise serializers.ValidationError(_('Choose between 1 and 150 questions.'))
        return v

    def validate(self, data):
        opens = data.get('opens_at', getattr(self.instance, 'opens_at', None))
        closes = data.get('closes_at', getattr(self.instance, 'closes_at', None))
        if opens and closes and closes <= opens:
            raise serializers.ValidationError({'closes_at': _('The closing time is before the opening time.')})
        return data


class MockViewSet(viewsets.ModelViewSet):
    serializer_class = MockSerializer
    permission_classes = ADMIN_PERMS
    pagination_class = StandardPagination

    def get_queryset(self):
        return exam_admin.scope(ExamMock.objects.select_related('organization', 'duration'), self.request.user)

    def _check(self, serializer, org):
        d = serializer.validated_data
        platform = exam_admin.is_platform(self.request.user)
        org_id = org.pk if org is not None else None
        public = d.get('public', getattr(serializer.instance, 'public', False))
        if public and (not platform or org_id is not None):
            raise ValidationError({'public': _('Only platform administrators can offer a platform mock to visitors.')})
        grp = d.get('target_group', getattr(serializer.instance, 'target_group', None))
        if grp is not None and grp.organization_id != org_id:
            raise ValidationError({'target_group': _('Choose a group of the same institution.')})
        paper = d.get('paper', getattr(serializer.instance, 'paper', None))
        if paper is not None and paper.organization_id not in (None, org_id):
            raise ValidationError({'paper': _('Choose a national paper or one of this institution.')})

    def _schedule_mock_alert(self, mock_id: str):
        from django.conf import settings
        from django.db import transaction

        def _fire():
            if getattr(settings, 'TESTING', False) or getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
                from apps.notifications.services import notify_assessment_published
                notify_assessment_published('mock', mock_id)
                return
            try:
                from apps.notifications.tasks import notify_published_assessment_task
                from utils.task_queue import enqueue
                enqueue(notify_published_assessment_task, 'mock', mock_id)
            except Exception:
                from apps.notifications.services import notify_assessment_published
                notify_assessment_published('mock', mock_id)

        transaction.on_commit(_fire)

    def perform_create(self, serializer):
        org = exam_admin.organization_for_write(self.request.user, serializer.validated_data.get('organization'))
        self._check(serializer, org)
        row = serializer.save(organization=org, created_by=self.request.user)
        _audit(self.request, 'EXAM_MOCK_CREATE', row, after=MockSerializer(row).data)
        if row.is_active:
            self._schedule_mock_alert(str(row.pk))

    def perform_update(self, serializer):
        org = serializer.instance.organization
        if exam_admin.is_platform(self.request.user) and 'organization' in serializer.validated_data:
            org = serializer.validated_data['organization']
        else:
            serializer.validated_data.pop('organization', None)
        self._check(serializer, org)
        was_active = bool(serializer.instance.is_active)
        before = MockSerializer(serializer.instance).data
        row = serializer.save(organization=org)
        _audit(self.request, 'EXAM_MOCK_UPDATE', row, before=before, after=MockSerializer(row).data)
        if row.is_active and not was_active:
            self._schedule_mock_alert(str(row.pk))

    def perform_destroy(self, instance):
        _audit(self.request, 'EXAM_MOCK_DELETE', instance, before=MockSerializer(instance).data)
        instance.delete()


# ── Reports ────────────────────────────────────────────────────────────

REPORT_ROW_CAP = 50000


@api_view(['GET'])
@permission_classes(ADMIN_PERMS)
def exam_reports_summary(request):
    """Counts of sittings by source / status / exam / subject, average score
    and time spent. Institution admins: their organisation's signed-in
    candidates only. Platform staff: everything, ?organization=, plus visitors.
    Filters: exam_type, subject, mode (default exam), from, to (YYYY-MM-DD)."""
    p = request.query_params
    platform = exam_admin.is_platform(request.user)
    qs = ExamSession.objects.all()
    if platform:
        if p.get('organization') and _is_uuid(p['organization']):
            qs = qs.filter(organization_id=p['organization'])
        elif p.get('owner') == 'visitor':
            qs = qs.filter(visitor__isnull=False)
    else:
        qs = exam_admin.scope(qs, request.user).filter(visitor__isnull=True)
    mode = p.get('mode') or ExamSession.MODE_EXAM
    if mode in (ExamSession.MODE_EXAM, ExamSession.MODE_PRACTICE):
        qs = qs.filter(mode=mode)
    if p.get('exam_type'):
        qs = qs.filter(exam_type=p['exam_type'].upper())
    if p.get('subject'):
        qs = qs.filter(subject__iexact=p['subject'])
    tz = timezone.get_current_timezone()
    if p.get('from') and parse_date(p['from']):
        qs = qs.filter(started_at__gte=timezone.make_aware(datetime.combine(parse_date(p['from']), time.min), tz))
    if p.get('to') and parse_date(p['to']):
        qs = qs.filter(started_at__lte=timezone.make_aware(datetime.combine(parse_date(p['to']), time.max), tz))

    def by(field, limit=None):
        rows = qs.values(field).annotate(n=Count('id')).order_by('-n', field)
        rows = rows[:limit] if limit else rows
        return [{'key': r[field] or '', 'count': r['n']} for r in rows]

    done = qs.filter(status=ExamSession.STATUS_SUBMITTED)
    avg = done.aggregate(a=Avg('percentage'))['a']
    spent = [max(0, int((min(e, d) if d else e) .timestamp() - s.timestamp()))
             for s, e, d in done.values_list('started_at', 'submitted_at', 'deadline_at')[:REPORT_ROW_CAP] if e]
    body = {
        'total': qs.count(), 'submitted': done.count(),
        'by_source': by('entitlement_source'), 'by_status': by('status'), 'by_exam_type': by('exam_type'),
        'by_subject': by('subject', 50),
        'average_percentage': round(float(avg), 1) if avg is not None else None,
        'average_time_seconds': int(sum(spent) / len(spent)) if spent else None,
        'scope': 'platform' if platform else 'institution',
    }
    if platform:
        body['visitors'] = {
            'total': ExamVisitor.objects.count(),
            'verified': ExamVisitor.objects.filter(verified_at__isnull=False).count(),
            'used_free_exam': ExamVisitor.objects.filter(free_exams_used__gt=0).count(),
            'sessions': qs.filter(visitor__isnull=False).count(),
        }
    return Response(body)
