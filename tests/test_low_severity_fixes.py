"""Regression tests for the lower-severity review batch (2026-12-15)."""
import json
import os
import subprocess
import sys
import tarfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pyotp
import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import mfa as mfa_service
from apps.accounts.models import LoginSession, UserMFA
from apps.billing import services
from apps.billing.models import ExamOrder, ExamPlan
from apps.core import outbound
from apps.core.backup import (
    BackupSecurityError, PlatformBackupEngine, PlatformRestoreEngine, sign_manifest,
)
from apps.exambank.access_views import _mask_email
from apps.exambank.models import ExamVisitor, ExamVisitorCode
from apps.exambank.services import visitors

User = get_user_model()
ROOT = Path(__file__).resolve().parent.parent
PW = 'Passw0rd!23'


@pytest.fixture
def student(db):
    return User.objects.create_user(email='low-s@passmark.test', password=PW,
                                    first_name='L', last_name='S', role='student')


# --- Refresh-token reuse ends the session ---

def _login(user):
    r = APIClient().post(reverse('token_obtain_pair'),
                         {'email': user.email, 'password': PW, 'device_token': 'low-dev'}, format='json')
    assert r.status_code == 200, r.data
    return r.data


def _refresh(token):
    return APIClient().post(reverse('token_refresh'), {'refresh': token}, format='json')


@pytest.mark.django_db
def test_replayed_refresh_after_grace_revokes_session(student):
    old = _login(student)['refresh']
    new = _refresh(old)
    assert new.status_code == 200
    # Age the rotation past the grace window: a later replay is token theft.
    BlacklistedToken.objects.filter(token__jti=RefreshToken(old, verify=False)['jti']).update(
        blacklisted_at=timezone.now() - timedelta(minutes=5))
    assert _refresh(old).status_code == 401
    s = LoginSession.objects.get(user=student)
    assert s.status == LoginSession.STATUS_REVOKED
    assert s.revoke_reason == LoginSession.REASON_TOKEN_REUSE
    # ...so the thief's (or victim's) rotated token is dead too.
    assert _refresh(new.data['refresh']).status_code == 401


@pytest.mark.django_db
def test_forged_token_cannot_end_someone_elses_session(student):
    import jwt
    old = _login(student)['refresh']
    good = RefreshToken(old, verify=False)
    _refresh(old)
    BlacklistedToken.objects.filter(token__jti=good['jti']).update(
        blacklisted_at=timezone.now() - timedelta(minutes=5))
    forged = jwt.encode(dict(good.payload), 'not-the-server-key', algorithm='HS256')
    assert _refresh(forged).status_code == 401
    assert LoginSession.objects.get(user=student).status == LoginSession.STATUS_ACTIVE


@pytest.mark.django_db
def test_replay_within_grace_keeps_session(student):
    """Two tabs refreshing at once must not log the user out."""
    old = _login(student)['refresh']
    new = _refresh(old)
    assert _refresh(old).status_code == 401
    assert LoginSession.objects.get(user=student).status == LoginSession.STATUS_ACTIVE
    assert _refresh(new.data['refresh']).status_code == 200


# --- TOTP step consumed atomically ---

@pytest.mark.django_db
def test_totp_code_cannot_be_used_twice(student):
    data = mfa_service.start_setup(student, password=PW)
    mfa_service.activate(student, pyotp.TOTP(data['secret']).now())
    UserMFA.objects.filter(user=student).update(last_used_step=0)
    code = pyotp.TOTP(data['secret']).now()
    # Two stale in-memory copies, as two parallel requests would hold.
    a = UserMFA.objects.get(user=student)
    b = UserMFA.objects.get(user=student)
    assert mfa_service.verify_totp(a, code) is True
    assert mfa_service.verify_totp(b, code) is False


# --- SECRET_KEY has no shared fallback outside development ---

def _import_base(module):
    env = dict(os.environ, SECRET_KEY='', DJANGO_SETTINGS_MODULE=module)
    return subprocess.run([sys.executable, '-c', 'import config.settings.base'],
                          cwd=ROOT, env=env, capture_output=True, text=True)


def test_missing_secret_key_refused_outside_development():
    r = _import_base('config.settings.local_server')
    assert r.returncode != 0 and 'SECRET_KEY' in r.stderr


def test_missing_secret_key_allowed_in_development():
    assert _import_base('config.settings.development').returncode == 0


# --- Numeric/hex host names are IPs in disguise ---

@pytest.mark.parametrize('url', ['https://0x7f000001', 'https://127.1', 'https://0x7f.1', 'https://2130706433'])
def test_inet_aton_shorthand_hosts_blocked(url):
    with pytest.raises(ValidationError):
        outbound.validate_server_url(url)


def test_public_names_still_allowed():
    assert outbound.validate_server_url('https://api.example.com') == 'https://api.example.com'


# --- Backup manifest signature ---

@pytest.fixture
def backup_archive(tmp_path, db):
    media = tmp_path / 'media'
    (media / 'a').mkdir(parents=True)
    (media / 'a' / 'f.txt').write_bytes(b'hello')
    with override_settings(MEDIA_ROOT=str(media), FINANCE_PRIVATE_ROOT=str(tmp_path / 'fin'),
                           REGISTRATION_PRIVATE_ROOT=str(tmp_path / 'reg')):
        dest = tmp_path / 'dest'
        dest.mkdir()
        path, manifest = PlatformBackupEngine(dest_dir=dest).create_backup()
        yield path, manifest


def _rewrite_manifest(src, tmp_path, mutate):
    work = tmp_path / 'rewrite'
    work.mkdir()
    kw = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
    with tarfile.open(src, 'r:gz') as tar:
        tar.extractall(work, **kw)
    mf = work / 'manifest.json'
    manifest = json.loads(mf.read_text())
    mutate(manifest)
    mf.write_text(json.dumps(manifest))
    out = tmp_path / 'rewritten.tar.gz'
    with tarfile.open(out, 'w:gz') as tar:
        for item in sorted(work.rglob('*')):
            if item.is_file():   # members only, like create_backup (no dir entries)
                tar.add(item, arcname=item.relative_to(work).as_posix())
    return out


def test_backup_manifest_is_signed(backup_archive):
    _, manifest = backup_archive
    assert manifest['signature'] == sign_manifest(manifest)


def test_edited_manifest_rejected(backup_archive, tmp_path):
    bad = _rewrite_manifest(backup_archive[0], tmp_path, lambda m: m.update(platform='Other'))
    with pytest.raises(BackupSecurityError, match='signature'):
        PlatformRestoreEngine(bad).verify_archive()


def test_unsigned_manifest_needs_explicit_opt_in(backup_archive, tmp_path):
    bad = _rewrite_manifest(backup_archive[0], tmp_path, lambda m: m.pop('signature'))
    with pytest.raises(BackupSecurityError, match='unsigned'):
        PlatformRestoreEngine(bad).verify_archive()
    assert PlatformRestoreEngine(bad, allow_unsigned=True).verify_archive()['platform']


def test_database_file_must_be_listed_top_level_member(backup_archive, tmp_path):
    def mutate(m):
        m['database_file'] = '../../etc/passwd'
        m['signature'] = sign_manifest(m)
    bad = _rewrite_manifest(backup_archive[0], tmp_path, mutate)
    with pytest.raises(BackupSecurityError, match='database_file'):
        PlatformRestoreEngine(bad).verify_archive()


# --- Billing: manual flows only for manual gateways ---

def _plan():
    return ExamPlan.objects.create(
        code='low-pack', name='Pack', plan_kind=ExamPlan.KIND_PACK,
        billing_interval=ExamPlan.INTERVAL_ONE_TIME, valid_days=30, attempts_count=3,
        price=Decimal('20.00'), currency='SLE', exam_types=['WASSCE'])


def _order(user, gateway):
    plan = _plan()
    return ExamOrder.objects.create(user=user, plan=plan, amount=plan.price, currency=plan.currency,
                                    gateway=gateway, gateway_mode='live')


@pytest.mark.django_db
def test_staff_cannot_mark_online_order_paid(student):
    boss = User.objects.create_user(email='low-boss@passmark.test', password=PW, role='superadmin',
                                    is_staff=True, is_superuser=True)
    order = _order(student, 'monime')
    with pytest.raises(ValidationError):
        services.verify_manual_order(order, actor=boss)
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_PENDING


@pytest.mark.django_db
def test_proof_refused_for_online_order(student):
    order = _order(student, 'monime')
    with pytest.raises(ValidationError):
        services.submit_manual_proof(order, user=student, payer_reference='TX-12345')


@pytest.mark.django_db
def test_proof_accepted_for_manual_order(student):
    order = _order(student, 'orange_money')
    out = services.submit_manual_proof(order, user=student, payer_reference='TX-12345')
    assert out.status == ExamOrder.STATUS_AWAITING_VERIFICATION


def test_sales_view_masks_customer_email():
    assert _mask_email('aminata.k@example.com') == 'a\u2022\u2022\u2022@example.com'
    assert _mask_email('') == ''


# --- Exam bank: malformed paper id ---

@pytest.mark.django_db
def test_malformed_paper_filter_is_empty_not_500():
    boss = User.objects.create_user(email='low-qb@passmark.test', password=PW, role='superadmin',
                                    is_staff=True, is_superuser=True)
    c = APIClient()
    c.force_authenticate(boss)
    r = c.get('/api/v1/exam-bank/questions/', {'paper': 'not-a-uuid'})
    assert r.status_code == 200
    assert r.data['count'] == 0


# --- Guest OTP: limits survive code re-issue ---

def _code(chash, code, attempts=0):
    now = timezone.now()
    row = ExamVisitorCode.objects.create(
        contact_hash=chash, contact_kind=ExamVisitor.KIND_EMAIL, contact_masked='g***@example.com',
        full_name='Guest', consent_version=visitors.CONSENT_VERSION, code_hash='', sent_at=now,
        expires_at=now + timedelta(minutes=10), ip_hash='', attempts=attempts)
    row.code_hash = visitors._code_hash(row.pk, code)
    row.save(update_fields=['code_hash'])
    return row


@pytest.mark.django_db
def test_new_code_does_not_reset_guess_budget():
    chash = visitors.contact_hash(ExamVisitor.KIND_EMAIL, 'guest@example.com')
    _code(chash, '111111', attempts=visitors.MAX_WRONG_TRIES)
    _code(chash, '222222', attempts=visitors.MAX_WRONG_TRIES)
    _code(chash, '333333')  # the newest, correct code
    with pytest.raises(visitors.VisitorError) as exc:
        visitors._check_code(chash, '333333')
    assert exc.value.code == 'code_locked'


@pytest.mark.django_db
def test_failed_confirms_rate_limited_per_ip():
    cache.clear()
    req = RequestFactory().post('/', REMOTE_ADDR='203.0.113.9')
    for _ in range(visitors.IP_MAX_CONFIRMS_PER_HOUR):
        visitors._check_confirm_rate(req)
        visitors._count_failed_confirm(req)
    with pytest.raises(visitors.VisitorError) as exc:
        visitors._check_confirm_rate(req)
    assert exc.value.code == 'rate_limited'
    cache.clear()


@pytest.mark.django_db
def test_correct_codes_behind_one_ip_are_not_rate_limited():
    """A school lab behind one NAT address: every student verifies."""
    cache.clear()
    req = RequestFactory().post('/', REMOTE_ADDR='203.0.113.10')
    for n in range(visitors.IP_MAX_CONFIRMS_PER_HOUR + 5):
        chash = visitors.contact_hash(ExamVisitor.KIND_EMAIL, f'student{n}@example.com')
        _code(chash, '123456')
        visitors._check_confirm_rate(req)
        assert visitors._check_code_counted(chash, '123456', req)
    cache.clear()


@pytest.mark.django_db
def test_wrong_code_counts_toward_ip_limit():
    cache.clear()
    req = RequestFactory().post('/', REMOTE_ADDR='203.0.113.11')
    chash = visitors.contact_hash(ExamVisitor.KIND_EMAIL, 'wrong@example.com')
    _code(chash, '123456')
    with pytest.raises(visitors.VisitorError):
        visitors._check_code_counted(chash, '000000', req)
    assert cache.get(visitors._confirm_rate_key(req)) == 1
    cache.clear()


# --- Sales staff selling admin-made stock cards ---

@pytest.fixture
def seller(db):
    return User.objects.create_user(email='low-pos@passmark.test', password=PW, role='sales',
                                    first_name='P', last_name='S')


@pytest.fixture
def boss(db):
    return User.objects.create_user(email='low-admin@passmark.test', password=PW, role='superadmin',
                                    is_staff=True, is_superuser=True)


def _stock_card(boss, **kw):
    from apps.exambank.services import access_codes
    base = dict(sale_status='unsold', sale_price='50.00', sale_currency='SLE', valid_days=30)
    base.update(kw)
    row, _ = access_codes.create(boss, **base)
    return row


def test_sales_cannot_sell_below_admin_list_price(seller, boss):
    from apps.exambank.services import access_codes
    row = _stock_card(boss)
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.record_sale(seller, row, sale_price='2.00', sale_currency='SLE', payment_method='cash')
    assert exc.value.code == 'price_below_list'
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.record_sale(seller, row, sale_price='50.00', sale_currency='USD', payment_method='cash')
    assert exc.value.code == 'price_below_list'
    sold = access_codes.record_sale(seller, row, sale_price='55.00', sale_currency='SLE', payment_method='cash')
    assert sold.sale_status == 'sold'


def test_sales_cannot_sell_planless_card_beyond_starter_pass(seller, boss):
    from apps.exambank.services import access_codes
    row = _stock_card(boss, attempts_per_redemption=20, valid_days=730)
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.record_sale(seller, row, payment_method='cash')
    assert exc.value.code == 'sales_limit_exceeded'


def test_admin_can_still_sell_at_any_price(boss):
    from apps.exambank.services import access_codes
    row = _stock_card(boss, attempts_per_redemption=20, valid_days=730)
    sold = access_codes.record_sale(boss, row, sale_price='2.00', sale_currency='SLE', payment_method='cash')
    assert sold.sale_status == 'sold'


# --- Pinned outbound connections fall back across vetted addresses ---

def test_pinned_adapter_falls_back_to_next_vetted_address():
    import http.server
    import threading

    import requests

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'ok')

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        session = requests.Session()
        session.trust_env = False
        # Nothing listens on [::1]:port, so the first vetted address refuses
        # (or is unreachable); the adapter must move on to the next one.
        session.mount('http://', outbound._pinned_adapter('dual.invalid', ['::1', '127.0.0.1']))
        resp = session.get(f'http://dual.invalid:{port}/', timeout=5)
        assert resp.status_code == 200 and resp.text == 'ok'
    finally:
        srv.shutdown()


def test_vetted_ips_prefers_ipv4():
    from unittest.mock import patch
    infos = [(None, None, None, '', ('2001:4860:4860::8888', 443, 0, 0)),
             (None, None, None, '', ('8.8.8.8', 443))]
    with patch('socket.getaddrinfo', return_value=infos):
        assert outbound._vetted_ips('dns.example', 443) == ['8.8.8.8', '2001:4860:4860::8888']
