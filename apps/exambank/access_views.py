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
from apps.accounts.authentication import CsrfExemptMFASessionAuthentication, SessionJWTAuthentication
from apps.accounts.models import Organization
from apps.accounts.permissions import IsAdminOrAbove
from utils.pagination import StandardPagination

from .models import (EXAM_TYPES, ExamAccessCode, ExamDuration, ExamMock, ExamSession, ExamVisitor,
                     InstitutionExamPolicy)
from .services import access_codes, entitlements, exam_admin, purchases, visitors
from .services.sessions import SessionSpec
from .views import _err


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
    """Body {contact, code}. Sets the HttpOnly `al_xv` cookie."""
    try:
        visitor, token = visitors.confirm(request.data.get('contact'), request.data.get('code'), request=request)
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
@authentication_classes([SessionJWTAuthentication, CsrfExemptMFASessionAuthentication])
@permission_classes([AllowAny])
@throttle_classes([ExamCodeThrottle])
def access_redeem(request):
    """Body {code}. Signed-in user or verified visitor. 201 {grant}."""
    user, visitor = _actor(request)
    try:
        grant = access_codes.redeem(user, visitor, request.data.get('code'), request=request)
    except access_codes.CodeError as exc:
        return _err(exc.code, exc.http)
    return Response({'grant': _grant_row(grant)}, status=status.HTTP_201_CREATED)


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


ADMIN_PERMS = [IsAuthenticated, IsAdminOrAbove]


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

class CodeSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source='organization.name', read_only=True, default=None)
    plan_name = serializers.CharField(source='plan.name', read_only=True, default=None)
    status = serializers.SerializerMethodField()

    class Meta:
        model = ExamAccessCode
        fields = ['id', 'code_hint', 'code_category', 'code_type', 'label', 'plan', 'plan_name', 'organization',
                  'organization_name', 'exam_types', 'subjects', 'max_redemptions', 'redemptions',
                  'attempts_per_redemption', 'valid_days', 'starts_at', 'expires_at', 'is_active',
                  'deactivated_at', 'deactivate_reason', 'revoked_at', 'revoke_reason',
                  'status', 'created_at']
        read_only_fields = fields

    def get_status(self, obj):
        return access_codes.status_of(obj)


class CodeViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Searchable, filterable, paginated access code management.
    Full codes are never stored or listed: a new code is returned once, by
    ``create`` / ``bulk_create``, and the page offers copy, vouchers and
    downloads from that answer (``print_new``). Superadmin can generate bulk
    codes, deactivate, and analyze metrics."""
    serializer_class = CodeSerializer
    permission_classes = ADMIN_PERMS
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = exam_admin.scope(ExamAccessCode.objects.select_related('organization'), self.request.user)
        q = self.request.query_params.get('q', '').strip()
        if q:
            match = Q(label__icontains=q) | Q(code_hint__icontains=q) | Q(organization__name__icontains=q)
            # A whole code typed or pasted in is matched by its hash.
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

        st = self.request.query_params.get('status', '').strip()
        now = timezone.now()
        if st == 'active':
            qs = qs.filter(is_active=True, revoked_at__isnull=True).filter(
                Q(expires_at__isnull=True) | Q(expires_at__gt=now)).filter(
                Q(starts_at__isnull=True) | Q(starts_at__lte=now)).filter(
                Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions')))
        elif st == 'deactivated':
            qs = qs.filter(is_active=False, revoked_at__isnull=True)
        elif st == 'revoked':
            qs = qs.filter(revoked_at__isnull=False)
        elif st == 'expired':
            qs = qs.filter(expires_at__lte=now)
        elif st == 'pending_activation':
            qs = qs.filter(starts_at__gt=now)
        elif st == 'used_up':
            qs = qs.filter(max_redemptions__isnull=False, redemptions__gte=F('max_redemptions'))

        order_by = self.request.query_params.get('ordering', '-created_at')
        if order_by in ('created_at', '-created_at', 'redemptions', '-redemptions', 'expires_at', '-expires_at'):
            qs = qs.order_by(order_by)

        return qs

    def create(self, request, *args, **kwargs):
        d = request.data
        requested = None
        if d.get('organization'):
            requested = Organization.objects.filter(pk=str(d.get('organization'))).first() \
                if _is_uuid(d.get('organization')) else None
            if requested is None and exam_admin.is_platform(request.user):
                return _err('invalid_organization')
        org = exam_admin.organization_for_write(request.user, requested)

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

        try:
            row, plain = access_codes.create(
                request.user, organization=org, label=d.get('label', ''), request=request,
                plan=d.get('plan') or d.get('plan_id'),
                code_category=d.get('code_category', 'exam'),
                code_type=d.get('code_type', 'limited'),
                exam_types=exam_types, subjects=subjects,
                max_redemptions=d.get('max_redemptions', 1),
                attempts_per_redemption=d.get('attempts_per_redemption', 1) if 'attempts_per_redemption' in d else 1,
                valid_days=d.get('valid_days'), starts_at=starts_at, expires_at=expires_at)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        body = CodeSerializer(row, context={'request': request}).data
        body['code'] = plain
        resp = Response(body, status=status.HTTP_201_CREATED)
        resp['Cache-Control'] = 'no-store'
        return resp

    @action(detail=False, methods=['post'], url_path='bulk-create', permission_classes=[IsSuperadminOnly])
    def bulk_create(self, request):
        """Bulk generate between 1 and 500 codes in one atomic batch (Superadmin only)."""
        d = request.data
        count = d.get('count', 1)
        requested = None
        if d.get('organization'):
            requested = Organization.objects.filter(pk=str(d.get('organization'))).first() \
                if _is_uuid(d.get('organization')) else None
            if requested is None and exam_admin.is_platform(request.user):
                return _err('invalid_organization')
        org = exam_admin.organization_for_write(request.user, requested)

        expires_at = _parse_when(d.get('expires_at')) if d.get('expires_at') else None
        starts_at = _parse_when(d.get('starts_at')) if d.get('starts_at') else None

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

        try:
            results = access_codes.bulk_create(
                request.user, count=count, organization=org, label=d.get('label', ''), request=request,
                plan=d.get('plan') or d.get('plan_id'),
                code_category=d.get('code_category', 'exam'),
                code_type=d.get('code_type', 'limited'),
                exam_types=exam_types, subjects=subjects,
                max_redemptions=d.get('max_redemptions', 1),
                attempts_per_redemption=d.get('attempts_per_redemption', 1) if 'attempts_per_redemption' in d else 1,
                valid_days=d.get('valid_days'), starts_at=starts_at, expires_at=expires_at)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)

        out = []
        for row, plain in results:
            data = CodeSerializer(row, context={'request': request}).data
            data['code'] = plain
            out.append(data)
        return Response({'codes': out, 'count': len(out)}, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='bulk-action', permission_classes=[IsSuperadminOnly])
    def bulk_action(self, request):
        """Perform batch operations: activate, deactivate, extend, or revoke."""
        action_name = request.data.get('action')
        code_ids = request.data.get('code_ids') or []
        reason = request.data.get('reason', '')
        if not action_name or not code_ids:
            return _err('action_and_code_ids_required', 400)

        codes = ExamAccessCode.objects.filter(pk__in=code_ids)
        updated = 0
        now = timezone.now()

        if action_name == 'deactivate':
            for c in codes:
                if c.is_active and not c.revoked_at:
                    access_codes.deactivate(request.user, c, reason=reason, request=request)
                    updated += 1
        elif action_name == 'activate':
            for c in codes:
                if not c.is_active and not c.revoked_at and (c.expires_at is None or c.expires_at > now):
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

        return Response({'success': True, 'updated_count': updated})

    @action(detail=False, methods=['get'], url_path='analytics', permission_classes=[IsSuperadminOnly])
    def analytics(self, request):
        """Superadmin KPI analytics, velocity, upcoming expirations, and anomaly metrics."""
        now = timezone.now()
        qs = ExamAccessCode.objects.all()

        total = qs.count()
        total_redemptions = qs.aggregate(Sum('redemptions'))['redemptions__sum'] or 0

        active_count = qs.filter(
            is_active=True, revoked_at__isnull=True
        ).filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=now)
        ).filter(
            Q(starts_at__isnull=True) | Q(starts_at__lte=now)
        ).filter(
            Q(max_redemptions__isnull=True) | Q(redemptions__lt=F('max_redemptions'))
        ).count()

        expired_count = qs.filter(expires_at__lte=now).count()
        deactivated_count = qs.filter(is_active=False, revoked_at__isnull=True).count()
        revoked_count = qs.filter(revoked_at__isnull=False).count()

        expiring_soon = qs.filter(
            is_active=True, revoked_at__isnull=True,
            expires_at__gt=now, expires_at__lte=now + timedelta(days=7)
        ).count()

        exam_count = qs.filter(code_category='exam').count()
        subscription_count = qs.filter(code_category='subscription').count()

        # Frequently used codes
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
            'expired_codes': expired_count,
            'deactivated_codes': deactivated_count,
            'revoked_codes': revoked_count,
            'total_redemptions': total_redemptions,
            'expiring_soon': expiring_soon,
            'exam_codes_count': exam_count,
            'subscription_codes_count': subscription_count,
            'frequently_used': frequent,
        })

    @action(detail=False, methods=['get'], url_path='export', permission_classes=[IsSuperadminOnly])
    def export(self, request):
        """Export codes to Excel (.xlsx), CSV, or ReportLab PDF with PassMark branding."""
        from django.http import HttpResponse
        from .services import code_exports

        qs = self.filter_queryset(self.get_queryset())
        code_ids_param = request.query_params.get('code_ids')
        if code_ids_param:
            ids = [i.strip() for i in code_ids_param.split(',') if i.strip()]
            qs = qs.filter(pk__in=ids)

        # ``fmt``, not ``format``: DRF reserves that parameter (it 404'd every export).
        fmt = str(request.query_params.get('fmt', 'csv')).lower()
        view_mode = str(request.query_params.get('view', 'report')).lower()
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M')
        if fmt == 'pdf' and view_mode == 'vouchers':
            # Stored codes are hashed: vouchers can only be printed from the
            # codes shown at creation (``print-new``).
            return _err('vouchers_need_new_codes', 400)

        if fmt == 'xlsx':
            content = code_exports.codes_to_xlsx(qs)
            resp = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            resp['Content-Disposition'] = f'attachment; filename="passmark-codes-{stamp}.xlsx"'
            resp['Cache-Control'] = 'no-store'
            return resp

        if fmt == 'pdf':
            content = code_exports.codes_to_pdf(qs, actor=request.user, mode=view_mode)
            resp = HttpResponse(content, content_type='application/pdf')
            disp = 'attachment' if request.query_params.get('download') == '1' else 'inline'
            prefix = 'vouchers' if view_mode == 'vouchers' else 'access-codes'
            resp['Content-Disposition'] = f'{disp}; filename="passmark-{prefix}-{stamp}.pdf"'
            resp['Cache-Control'] = 'no-store'
            return resp

        # Default: CSV
        content = code_exports.codes_to_csv(qs)
        resp = HttpResponse(content, content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = f'attachment; filename="passmark-codes-{stamp}.csv"'
        resp['Cache-Control'] = 'no-store'
        return resp

    @action(detail=False, methods=['post'], url_path='print-new')
    def print_new(self, request):
        """Vouchers / CSV / Excel for codes the caller was just shown.

        Body: ``{codes: ['XXXXX-XXXXX', ...], format: 'pdf'|'csv'|'xlsx'}``.
        Each code is matched by hash inside the caller's own scope, so this
        never reveals anything the caller does not already hold. Up to 500.
        """
        from django.http import HttpResponse
        from .services import code_exports

        raw = request.data.get('codes') or []
        if not isinstance(raw, list) or not raw:
            return _err('codes_required', 400)
        pairs = access_codes.rows_for_plain_codes(raw, queryset=exam_admin.scope(
            ExamAccessCode.objects.select_related('organization'), request.user))
        if not pairs:
            return _err('codes_not_found', 404)
        plains = {row.pk: plain for row, plain in pairs}
        qs = ExamAccessCode.objects.filter(pk__in=list(plains))
        fmt = str(request.data.get('format', 'pdf')).lower()
        record_admin_action(request.user, 'EXAM_CODE_PRINT', 'exam_access_code', '', request=request,
                            extra={'count': len(plains), 'format': fmt,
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
            resp = HttpResponse(code_exports.codes_to_pdf(qs, actor=request.user, mode='vouchers', plains=plains),
                                content_type='application/pdf')
            resp['Content-Disposition'] = f'attachment; filename="passmark-vouchers-{stamp}.pdf"'
        resp['Cache-Control'] = 'no-store'
        return resp

    @action(detail=True, methods=['post'], permission_classes=[IsSuperadminOnly])
    def deactivate(self, request, pk=None):
        row = self.get_object()
        try:
            row = access_codes.deactivate(request.user, row, request.data.get('reason', ''), request=request)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        return Response(CodeSerializer(row, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[IsSuperadminOnly])
    def reactivate(self, request, pk=None):
        row = self.get_object()
        try:
            row = access_codes.reactivate(request.user, row, request=request)
        except access_codes.CodeError as exc:
            return _err(exc.code, exc.http, field=exc.field)
        return Response(CodeSerializer(row, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[IsSuperadminOnly])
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

    @action(detail=True, methods=['post'])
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
        out = []
        for g in row.grants.select_related('user', 'visitor').order_by('-created_at')[:500]:
            if g.user_id:
                who = g.user.get_full_name() or getattr(g.user, 'display_identifier', '')
                email = getattr(g.user, 'email', '')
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
                notify_published_assessment_task.delay('mock', mock_id)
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
