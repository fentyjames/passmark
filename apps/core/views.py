"""Security settings API (super admins only): turn upload virus scanning on
or off and test the connection to ClamAV (docs/clamav.md); change the AI
tutor, Jitsi and MediaMTX settings (apps.core.runtime_config); and check what
phones on the Wi-Fi need to reach live sessions and meetings."""
import socket

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsActiveUser, IsSuperAdmin

from . import lan_network, runtime_config, scanning


def _payload():
    status_ = scanning.scanner_status()
    return {
        'enabled': status_['backend'] != 'disabled',
        'source': status_['source'],
        'address': scanning.clamd_address(),
        'status': status_,
    }


def _home_contact_box():
    """The homepage contact bar; never lets a settings problem break the landing page."""
    try:
        from apps.core.contact_box import get_contact_box
        return get_contact_box()
    except Exception:
        return None


def _home_hero():
    """The homepage hero carousel & background config; never lets an error break the landing page."""
    try:
        from apps.core.hero_services import get_hero_slides
        return get_hero_slides()
    except Exception:
        return {'slides': [], 'interval': 6, 'bg': {'mode': 'default', 'css': '', 'animate': False}}


def _home_guide_video():
    """The floating "how to use" video box; never lets an error break the landing page."""
    try:
        from apps.core.guide_video import get_guide_video
        return get_guide_video()
    except Exception:
        return None


def _home_usage():
    """Students practising / exams taken for the home page; never breaks the landing page."""
    try:
        from apps.core import usage_stats
        return usage_stats.home_usage_stats()
    except Exception:
        return None


def home_view(request):
    """PassMark Online Landing Page (/): West Africa exam hub, live bank stats, featured plans & code redemption."""
    from django.db.models import Count
    from django.shortcuts import render
    from apps.billing.models import ExamPlan
    from apps.core.faq import get_homepage_faqs
    from apps.exambank.models import COUNTRY_CHOICES, EXAM_TYPE_CHOICES, ExamPaper, ExamQuestion
    from apps.quizzes.models import Quiz

    published_q = ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED)
    by_exam = {
        row['exam_type']: row['n']
        for row in published_q.values('exam_type').annotate(n=Count('id'))
    }
    plans = list(ExamPlan.objects.filter(is_active=True).order_by('sort_order', 'price')[:12])
    plan_currencies = sorted({p.currency for p in plans})
    from apps.billing.models import CodeVendor
    from apps.billing.vendors import public_payload
    vendors = [public_payload(v) for v in
               CodeVendor.objects.filter(is_active=True, show_publicly=True).order_by('name')[:24]]
    # One marquee lap holds at least 8 cards so a short list still fills the row.
    lap = vendors * max(1, -(-8 // len(vendors))) if vendors else []
    from apps.billing.promos import _referral_settings
    ref_on, ref_pct, _ref_days = _referral_settings()
    return render(request, 'index.html', {
        'referral': {'enabled': ref_on and ref_pct > 0, 'percent': ref_pct},
        'vendors': vendors,
        'vendor_lap': lap,
        'usage': _home_usage(),
        'total_questions': published_q.count(),
        'total_papers': ExamPaper.objects.count(),
        'total_quizzes': Quiz.objects.filter(is_active=True, is_published=True).count(),
        'exam_counts': by_exam,
        'jamb_neco_count': by_exam.get('JAMB', 0) + by_exam.get('NECO', 0),
        'exam_choices': EXAM_TYPE_CHOICES,
        'country_choices': COUNTRY_CHOICES,
        'plans': plans,
        'plan_currencies': plan_currencies,
        'homepage_faqs': get_homepage_faqs(limit=6),
        'contact_box': _home_contact_box(),
        'hero': _home_hero(),
        'guide_video': _home_guide_video(),
    })


def download_root_ca(request):
    """Public /ca.crt: the LAN root certificate a phone installs to trust this
    server's HTTPS. Only the public certificate; 404 where there is none (cloud)."""
    from django.http import FileResponse, Http404

    try:
        cert = open(settings.BASE_DIR / 'deploy' / 'certs' / 'lan-root-ca.crt', 'rb')
    except FileNotFoundError:
        raise Http404('No LAN root certificate on this server.')
    return FileResponse(cert, as_attachment=True, filename='passmark-lan-root-ca.crt',
                        content_type='application/x-x509-ca-cert')


def install_cert_page(request):
    """Public /install-cert/: how to install /ca.crt. 404 where there is no LAN
    certificate, so the cloud site never asks anyone to trust one."""
    from django.http import Http404
    from django.shortcuts import render

    if not (settings.BASE_DIR / 'deploy' / 'certs' / 'lan-root-ca.crt').exists():
        raise Http404('No LAN root certificate on this server.')
    return render(request, 'install_cert.html')


def install_page(request):
    """Public /install/: one-tap install where the browser supports it, and
    step-by-step guides for Android, iPhone/iPad and computers. Shareable,
    so it works signed in or out."""
    from django.shortcuts import render

    return render(request, 'install.html', {
        'install_url': request.build_absolute_uri('/install/'),
    })


def dashboard_view(request):
    """Role-aware PassMark Online Dashboard (/dashboard/)."""
    from django.contrib.auth.views import redirect_to_login
    from django.db.models import Avg, Count
    from django.shortcuts import render
    from django.utils import timezone
    from apps.accounts.permissions import resolve_request_user
    from apps.billing.models import ExamOrder
    from apps.exambank.models import ExamAccessGrant, ExamMock, ExamPracticeAttempt, ExamQuestion, ExamSession
    from apps.exambank.services import reports
    from apps.quizzes.models import Quiz, QuizAttempt

    user = resolve_request_user(request)
    if user is None or not getattr(user, 'is_authenticated', False):
        return redirect_to_login(request.get_full_path())

    now = timezone.now()
    active_exam = ExamSession.objects.filter(
        user=user, mode=ExamSession.MODE_EXAM, status=ExamSession.STATUS_ACTIVE
    ).first()
    active_grants = list(
        ExamAccessGrant.objects.filter(user=user, revoked_at__isnull=True)
        .order_by('-created_at')[:5]
    )
    summary = reports.student_summary(user)

    # Weakest topics for 1-click drill
    weak_topics = []
    topic_rows = (
        ExamPracticeAttempt.objects.filter(student=user)
        .values('exam_type', 'subject')
        .annotate(avg_pct=Avg('percentage'), n=Count('id'))
        .order_by('avg_pct')[:4]
    )
    for r in topic_rows:
        weak_topics.append({
            'exam_type': r['exam_type'],
            'subject': r['subject'],
            'avg_pct': round(float(r['avg_pct'] or 0), 1),
            'attempts': r['n'],
        })

    ctx = {
        'active_exam': active_exam,
        'active_grants': active_grants,
        'summary': summary,
        'weak_topics': weak_topics,
        'recent_attempts': summary['attempts'][:6],
        'recent_quizzes': summary['quiz_attempts'][:6],
    }
    from apps.exambank.services.review import due_qs
    ctx['review_due'] = due_qs(user).count()
    role = getattr(user, 'role', 'student')
    if role == 'student':
        from apps.exambank.services import study
        ctx['today_plan'] = study.today_plan(user)
        ctx['show_plan_prompt'] = True
        from apps.exambank.models import ResultCertificate
        ctx['certificates'] = list(ResultCertificate.objects.filter(student=user, revoked_at__isnull=True)
                                   .order_by('-issued_at')[:5])

    from apps.accounts import guardians
    from apps.accounts.models import GuardianLink

    if guardians.is_guardian_role(user):
        ctx['my_children_card'] = True
        ctx['my_children'] = _dashboard_children(user, now)
    ctx['guardian_requests'] = list(
        GuardianLink.objects.filter(student=user, status=GuardianLink.STATUS_PENDING)
        .select_related('guardian').order_by('-created_at')[:5]
    )

    role = getattr(user, 'role', 'student')
    if user.is_superuser or role in ('admin', 'superadmin', 'auditor'):
        today = now.date()
        ctx['admin_kpis'] = {
            'sittings_today': ExamSession.objects.filter(started_at__date=today).count(),
            'active_grants': ExamAccessGrant.objects.filter(revoked_at__isnull=True).count(),
            'pending_verifications': ExamOrder.objects.filter(status=ExamOrder.STATUS_AWAITING_VERIFICATION).count(),
            'published_questions': ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).count(),
            'draft_questions': ExamQuestion.objects.filter(status=ExamQuestion.STATUS_DRAFT).count(),
        }
        if role in ('admin', 'superadmin') or user.is_superuser:
            ctx['voucher_kpis'] = _dashboard_voucher_kpis(user, now)
        from apps.billing.seats import dashboard_summary
        ctx['seat_summary'] = dashboard_summary(user)
        from apps.accounts.permissions import is_platform_staff
        if is_platform_staff(user):
            from apps.analytics.models import DailyAnalytics
            # Platform-wide totals: never shown to institution-scoped admins.
            ctx['daily_trends'] = list(DailyAnalytics.objects.order_by('-date')[:14])
    elif role == 'exam_reviewer':
        ctx['reviewer_kpis'] = {
            'draft_queue': ExamQuestion.objects.filter(status=ExamQuestion.STATUS_DRAFT).count(),
            'published_total': ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).count(),
        }
    elif role == 'teacher':
        org_id = getattr(user, 'organization_id', None)
        ctx['teacher_kpis'] = {
            'my_quizzes': Quiz.objects.filter(created_by=user, is_active=True).count(),
            'org_mocks': ExamMock.objects.filter(organization_id=org_id, is_active=True).count() if org_id else 0,
            'pending_grading': QuizAttempt.objects.filter(
                quiz__created_by=user, status=QuizAttempt.STATUS_COMPLETED
            ).count(),
        }
    elif role == 'sales':
        from django.db.models import Sum
        from apps.exambank.models import ExamAccessCode
        from apps.exambank.services import exam_admin

        today = now.date()
        scoped = exam_admin.code_scope(ExamAccessCode.objects.all(), user)
        my_sold = scoped.filter(sale_status=ExamAccessCode.SALE_SOLD, sold_by=user, revoked_at__isnull=True)
        sle_total = my_sold.filter(sale_currency='SLE').aggregate(s=Sum('sale_price'))['s'] or 0
        ctx['sales_kpis'] = {
            'sold_today': my_sold.filter(sold_at__date=today).count(),
            'sold_total': my_sold.count(),
            'sle_revenue': f'{sle_total:.2f}',
            'unsold_stock': scoped.filter(sale_status=ExamAccessCode.SALE_UNSOLD, is_active=True, revoked_at__isnull=True).count(),
        }
        from apps.billing.models import CodeVendor
        from apps.billing.vendors import logo_url, statement
        ctx['my_vendors'] = [
            {'name': v.name, 'logo_url': logo_url(v), 'commission_percent': v.commission_percent,
             'statement': statement(v)}
            for v in CodeVendor.objects.filter(users=user, is_active=True).order_by('name')[:4]
        ]
    return render(request, 'dashboard/index.html', ctx)


def _dashboard_children(guardian, now):
    """One read-only summary per approved child: activity, weakest subject, access."""
    from django.db.models import Avg, Count, Max, Q

    from apps.accounts import guardians
    from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt

    cards = []
    for child in guardians.children_of(guardian):
        attempts = ExamPracticeAttempt.objects.filter(student=child)
        agg = attempts.aggregate(n=Count('id'), avg=Avg('percentage'), last=Max('submitted_at'))
        weakest = (attempts.values('exam_type', 'subject').annotate(avg=Avg('percentage'))
                   .order_by('avg').first())
        grant = (ExamAccessGrant.objects
                 .filter(user=child, revoked_at__isnull=True, starts_at__lte=now)
                 .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
                 .order_by('-expires_at').first())
        if grant is not None and grant.attempts_left is not None and grant.attempts_left <= 0:
            grant = None
        cards.append({
            'id': str(child.pk),
            'name': child.get_full_name() or child.display_identifier,
            'papers': agg['n'] or 0,
            'average': round(float(agg['avg']), 1) if agg['n'] else None,
            'last_active': agg['last'],
            'weakest': ({'label': f"{weakest['exam_type']} {weakest['subject']}",
                         'avg': round(float(weakest['avg'] or 0), 1)} if weakest else None),
            'grant': grant,
        })
    return cards


def _dashboard_voucher_kpis(user, now):
    """Voucher stock, sales and vendor money for the admin dashboard (code_scope applies)."""
    from decimal import Decimal

    from django.db.models import Count, Q, Sum

    from apps.billing.models import CodeVendor
    from apps.billing.vendors import logo_url, statement
    from apps.exambank.models import ExamAccessCode
    from apps.exambank.services import exam_admin

    live = exam_admin.code_scope(ExamAccessCode.objects.all(), user).filter(revoked_at__isnull=True)
    stock = live.filter(sale_status=ExamAccessCode.SALE_UNSOLD, is_active=True)
    sold = live.filter(sale_status=ExamAccessCode.SALE_SOLD)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month = (sold.filter(sold_at__gte=month_start).exclude(sale_price__isnull=True).order_by()
             .values('sale_currency').annotate(n=Count('id'), total=Sum('sale_price')).order_by('sale_currency'))
    kpis = {
        'in_stock': stock.count(),
        'not_printed': stock.filter(print_count=0).count(),
        'sold_today': sold.filter(sold_at__date=now.date()).count(),
        'sold_total': sold.count(),
        'used': live.filter(redemptions__gt=0).count(),
        'month_sales': [{'currency': r['sale_currency'] or 'SLE', 'count': r['n'],
                         'total': f"{r['total'] or 0:.2f}"} for r in month],
        'vendors': [],
        'vendors_active': 0,
    }
    if not exam_admin.is_platform(user):
        return kpis
    vendors = list(CodeVendor.objects.filter(is_active=True).annotate(
        n_sold=Count('access_codes', filter=Q(access_codes__sale_status=ExamAccessCode.SALE_SOLD,
                                              access_codes__revoked_at__isnull=True)),
    ).order_by('-n_sold', 'name'))
    kpis['vendors_active'] = len(vendors)
    owed = {}
    for i, v in enumerate(vendors[:50]):
        st = statement(v)
        for row in st['all_time']:
            if Decimal(row['balance']) > 0:
                owed[row['currency']] = owed.get(row['currency'], Decimal('0')) + Decimal(row['balance'])
        if i >= 5:
            continue
        kpis['vendors'].append({'id': str(v.pk), 'name': v.name, 'logo_url': logo_url(v), 'sold': v.n_sold,
                                'in_stock': st['in_stock'], 'balances': st['all_time']})
    kpis['owed'] = [{'currency': c, 'total': f'{t:.2f}'} for c, t in sorted(owed.items())]
    return kpis


def service_worker_view(request):
    """Serve the root Service Worker script with required PWA headers.

    Headers:
      - Content-Type: application/javascript
      - Service-Worker-Allowed: / (allows root origin scope)
      - Cache-Control: no-cache, no-store, must-revalidate (browser always checks for SW updates)
    """
    from django.shortcuts import render
    response = render(request, 'sw.js', content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return response


class UploadScanningSettingsView(APIView):
    """GET the current state; PUT {"enabled": true|false} to change it.

    Turning scanning on while ClamAV is unreachable is allowed on purpose:
    scanning fails closed, so uploads are refused (503) until the scanner is
    back, never accepted unscanned."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def get(self, request):
        return Response(_payload())

    def put(self, request):
        enabled = request.data.get('enabled')
        if not isinstance(enabled, bool):
            raise ValidationError({'enabled': 'Send true or false.'})
        scanning.set_scanning_enabled(request.user, enabled, request=request)
        return Response(_payload(), status=status.HTTP_200_OK)


class UploadScanningTestView(APIView):
    """POST: ask ClamAV for its version and signature date right now."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def post(self, request):
        return Response(scanning.probe_clamd())


class AITutorUnloadView(APIView):
    """POST: free the memory Ollama holds for loaded models right now."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def post(self, request):
        from apps.accounts.audit_chain import record_admin_action
        unloaded = _unload_models()
        if unloaded is None:
            return Response({'reachable': False, 'unloaded': []})
        record_admin_action(request.user, 'AI_MODELS_UNLOADED', 'system_config', 'security.ai_tutor',
                            after={'unloaded': unloaded}, request=request)
        return Response({'reachable': True, 'unloaded': unloaded})


# ── Service settings: AI tutor, meetings (Jitsi), live streams (MediaMTX) ──

class ServiceSettingsView(APIView):
    """GET /api/v1/security/services/<section>/ -> {field: {value, default, overridden}}.
    PUT a partial {field: value}; null puts a field back to the server default.
    Sections and validation live in apps.core.runtime_config."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def _section(self, section):
        # sms / email / ai_providers have their own page and API (config_views)
        if section not in runtime_config.SECTIONS or section in runtime_config.SYSTEM_CONFIG_SECTIONS:
            raise NotFound()
        return section

    def get(self, request, section):
        return Response(runtime_config.describe(self._section(section)))

    def put(self, request, section):
        section = self._section(section)
        was_on = runtime_config.ai_enabled()
        try:
            runtime_config.set_overrides(request.user, section, request.data, request=request)
        except DjangoValidationError as e:
            raise ValidationError(e.message_dict if hasattr(e, 'error_dict') else e.messages)
        if section == 'ai_tutor' and was_on and not runtime_config.ai_enabled():
            _unload_models()   # turning the tutor off also frees the server's memory
        return Response(runtime_config.describe(section))


def _ollama(timeout=5):
    from apps.core.ai.ollama_client import OllamaClient
    return OllamaClient(timeout=timeout)


def _unload_models():
    """Ask Ollama to drop every loaded model from memory. Best effort:
    returns the names it unloaded, or None when Ollama isn't reachable."""
    client = _ollama()
    try:
        names = [m.get('name') or m.get('model') for m in client.running_models()]
        for name in names:
            if name:
                client.unload_model(name)
        return [n for n in names if n]
    except Exception:
        return None


class AITutorTestView(APIView):
    """POST: ask the local Ollama (OLLAMA_BASE_URL, env-only) which models
    are installed, so the page can offer them and flag a missing one."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def post(self, request):
        client = _ollama()
        chosen = runtime_config.ai_tutor()['chat_model']
        embedding = settings.OLLAMA_EMBEDDING_MODEL
        payload = {'reachable': False, 'address': client.base_url, 'models': [], 'running': [],
                   'chat_model': chosen, 'chat_model_installed': False,
                   'embedding_model': embedding, 'embedding_model_installed': False}
        try:
            listed = [m for m in client.list_models() if m.get('name')]
        except Exception:
            return Response(payload)
        if not listed:   # list_models() swallows connection errors: ask /api/ps to tell them apart
            try:
                client.running_models()
            except Exception:
                return Response(payload)
        names = sorted(m['name'] for m in listed)
        try:
            payload['running'] = [{'name': m.get('name') or m.get('model'), 'size': m.get('size_vram') or m.get('size')}
                                  for m in client.running_models()]
        except Exception:
            pass
        payload['sizes'] = {m['name']: m.get('size') for m in listed}

        def installed(name):
            return any(n == name or n == f'{name}:latest' or n.split(':')[0] == name for n in names)

        payload.update(reachable=True, models=names, chat_model_installed=installed(chosen),
                       embedding_model_installed=installed(embedding))
        return Response(payload)


def _lan_ipv4s():
    # kept as a module-level name: tests and callers patch views._lan_ipv4s
    return lan_network.lan_ipv4s()


def _qr_svg(text):
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    return img.to_string(encoding='unicode')


class NetworkStatusView(APIView):
    """GET: the address phones on the Wi-Fi should open (with a QR code), and a
    check list of what would stop a phone from reaching the app, a live
    stream or a meeting."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def get(self, request):
        scheme = 'https' if request.is_secure() else 'http'
        # the port from the address the browser used, not the socket's (a proxy may differ)
        request_host = runtime_config.url_host(request.get_host())
        port = request.get_host().rpartition(']')[2].rpartition(':')[2] if ':' in request.get_host() else ''
        default_port = '443' if scheme == 'https' else '80'
        ips = _lan_ipv4s()
        allowed = list(settings.ALLOWED_HOSTS)

        def host_allowed(host):
            return any(a == '*' or a == host or (a.startswith('.') and host.endswith(a)) for a in allowed)

        phone_host = ips[0] if runtime_config.host_kind(request_host) == 'loopback' and ips else request_host
        phone_url = f'{scheme}://{phone_host}' + ('' if port in ('', default_port) else f':{port}') + '/'
        if runtime_config.network()['enabled']:
            # the fixed name survives address changes; QR codes and installed apps use it
            phone_url = f'https://{lan_network.NAME}/'

        jitsi = runtime_config.meetings()
        live = runtime_config.livestreams()
        checks = []

        def check(id_, level, **extra):
            checks.append({'id': id_, 'level': level, **extra})

        if not ips:
            check('lan_ip', 'warn')
        blocked = [ip for ip in ips if not host_allowed(ip)]
        check('allowed_hosts', 'bad' if blocked else 'ok', hosts=blocked)
        check('https', 'ok' if scheme == 'https' else 'warn')
        if jitsi['jitsi_domain'] == 'meet.jit.si':
            check('jitsi_host', 'warn', kind='public_jitsi')
        else:
            kind = runtime_config.host_kind(runtime_config.url_host(jitsi['jitsi_domain']))
            check('jitsi_host', {'loopback': 'bad', 'mdns': 'warn'}.get(kind, 'ok'), kind=kind)
            # A self-hosted Jitsi with sign-in on (ENABLE_AUTH=1, AUTH_TYPE=jwt) never
            # starts a room without a token: everyone waits for a moderator.
            check('jitsi_jwt', 'ok' if jitsi['jwt_enabled'] else 'warn')
        kind = runtime_config.host_kind(runtime_config.url_host(live['hls_base']))
        check('hls_host', {'loopback': 'bad', 'mdns': 'warn'}.get(kind, 'ok'), kind=kind or 'same_origin')
        kind = runtime_config.host_kind(runtime_config.url_host(live['rtmp_base']))
        check('rtmp_host', 'warn' if kind in ('loopback', 'mdns') else 'ok', kind=kind)

        ip = ips[0] if ips else ''
        ca_available = (settings.BASE_DIR / 'deploy' / 'certs' / 'lan-root-ca.crt').exists()
        return Response({
            'mode': getattr(settings, 'PASSMARK_MODE', 'lan'),
            'scheme': scheme,
            'request_host': request_host,
            'lan_ips': ips,
            'allowed_hosts': allowed,
            'phone_url': phone_url,
            'phone_qr_svg': _qr_svg(phone_url),
            'ca_certificate': '/ca.crt' if ca_available else '',
            'jitsi_domain': jitsi['jitsi_domain'],
            'jitsi_jwt_enabled': jitsi['jwt_enabled'],
            'jitsi_secret_set': bool(getattr(settings, 'JITSI_APP_SECRET', '')),
            'hls_base': live['hls_base'],
            'rtmp_base': live['rtmp_base'],
            # Values that would work for phones on this Wi-Fi, offered as
            # one-click fixes. Behind nginx (local_server) HLS is proxied at /hls.
            'suggestions': {
                'jitsi_domain': f'{ip}:8443' if ip else '',
                'hls_base': f'http://{ip}:8888' if settings.DEBUG and ip else '/hls',
                'rtmp_base': f'rtmp://{ip}:1935' if ip else '',
            },
            'checks': checks,
        })


# ── Service control: Start/Stop ClamAV, Jitsi, MediaMTX on this machine ─────

class NetworkDiagnosticsView(APIView):
    """GET: the community network's health (apps/core/lan_diagnostics.py)."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def get(self, request):
        from . import lan_diagnostics
        return Response(lan_diagnostics.collect())


class ServiceControlView(APIView):
    """GET: each service's state. 404 unless SERVICE_CONTROL_ENABLED is on
    (and never inside a container): the page hides the card then."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def get(self, request):
        from . import service_control
        if not service_control.enabled():
            raise NotFound()
        return Response(service_control.status())


class ServiceControlActionView(APIView):
    """POST /api/v1/security/service-control/<service>/<start|stop>/ -> 202.
    The work runs in the background; the page polls GET for progress."""
    permission_classes = [IsActiveUser, IsSuperAdmin]

    def post(self, request, service, action):
        from apps.accounts.audit_chain import record_admin_action
        from . import service_control
        if (not service_control.enabled() or service not in service_control.SERVICES
                or action not in service_control.ACTIONS):
            raise NotFound()
        try:
            service_control.start_job(service, action)
        except service_control.Busy:
            return Response({'detail': 'busy'}, status=status.HTTP_409_CONFLICT)
        record_admin_action(request.user, f'SERVICE_{action.upper()}', 'service', service,
                            after={'service': service, 'action': action}, request=request,
                            status_code=202)
        return Response(service_control.status(), status=status.HTTP_202_ACCEPTED)
