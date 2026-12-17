"""Input validation & rate-limit hardening (security audit 2026-12-17).

- Malformed UUIDs in request bodies return 404, never a 500.
- Public account endpoints (register, password-reset confirm) and checkout /
  promo quote carry a dedicated throttle scope.
"""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.accounts.user_admin_views import PasswordResetConfirmView
from apps.accounts.views import RegisterView

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture
def client_user():
    u = User.objects.create_user(email='hard@p.test', password='Password@123',
                                 first_name='A', last_name='B', role='student')
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.mark.parametrize('url,body', [
    ('/api/v1/billing/checkout/', {'plan_id': 'not-a-uuid', 'gateway': 'orange_money'}),
    ('/api/v1/billing/promo/quote/', {'plan_id': 'not-a-uuid', 'promo_code': 'X'}),
])
def test_bad_plan_uuid_is_404_not_500(client_user, url, body):
    r = client_user.post(url, body, format='json')
    assert r.status_code == 404, r.content


def _scopes(view_cls):
    return {getattr(t, 'scope', None) for t in view_cls().get_throttles()}


def test_register_has_dedicated_throttle():
    assert 'register' in _scopes(RegisterView)


def test_password_reset_confirm_has_dedicated_throttle():
    assert 'login' in _scopes(PasswordResetConfirmView)


def test_checkout_and_promo_quote_are_throttled():
    from apps.billing import promo_views, views
    for fn in (views.checkout_start, promo_views.promo_quote):
        scopes = {getattr(t, 'scope', None) for t in fn.cls.throttle_classes}
        assert 'checkout' in scopes


def test_new_scopes_have_rates():
    # development.py empties DEFAULT_THROTTLE_RATES in place, so read the source.
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / 'config' / 'settings' / 'base.py').read_text(encoding='utf-8')
    assert "'register':" in src and "'checkout':" in src


def test_report_service_rejects_malformed_ids(client_user):
    from apps.exambank.services import question_reports as qr
    user = User.objects.get(email='hard@p.test')
    with pytest.raises(qr.ReportError) as e:
        qr.file_report(user, item_id='abc; DROP TABLE x', reason=next(iter(
            dict(qr.ExamQuestionReport.REASON_CHOICES))))
    assert e.value.status == 404


def test_seat_request_rejects_malformed_plan_id():
    from django.core.exceptions import PermissionDenied, ValidationError
    from apps.billing import seats
    admin = User.objects.create_user(email='sch@p.test', password='Password@123',
                                     first_name='A', last_name='B', role='admin')
    with pytest.raises((ValidationError, PermissionDenied)) as e:
        seats.request_license(admin, plan_id='not-a-uuid', seats=5)
    if isinstance(e.value, ValidationError):
        assert e.value.code == 'invalid_plan'


def test_django_validation_error_maps_to_400():
    from django.core.exceptions import ValidationError
    from utils.exceptions import custom_exception_handler
    r = custom_exception_handler(ValidationError('“x” is not a valid UUID.'), {})
    assert r is not None and r.status_code == 400


def test_parse_uuid():
    from utils.ids import parse_uuid
    assert parse_uuid('not-a-uuid') is None
    assert parse_uuid(None) is None
    assert parse_uuid(['x']) is None
    assert parse_uuid(' 12345678-1234-5678-1234-567812345678 ') == '12345678-1234-5678-1234-567812345678'
