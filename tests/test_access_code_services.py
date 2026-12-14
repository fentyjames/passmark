import pytest
from datetime import timedelta
from django.utils import timezone
from apps.accounts.models import User
from apps.exambank.services import access_codes
from apps.exambank.models import ExamAccessCode


@pytest.fixture
def superuser(db):
    user, _ = User.objects.get_or_create(
        email='superadmin@passmark.online',
        defaults={
            'username': 'superadmin_test',
            'role': 'superadmin',
            'is_superuser': True,
            'is_staff': True,
            'is_active': True,
        }
    )
    return user


@pytest.mark.django_db
def test_access_code_lifecycle_and_bulk(superuser):
    now = timezone.now()
    # 1. Bulk create 5 unlimited shared codes
    codes = access_codes.bulk_create(
        superuser,
        count=5,
        code_category='exam',
        code_type='unlimited_shared',
        max_redemptions=None,
        label='National Free Mock'
    )
    assert len(codes) == 5
    code_row, plain = codes[0]
    assert code_row.code_hash == access_codes.code_hash(access_codes.normalise(plain))
    assert not hasattr(code_row, 'code_plain')
    assert code_row.code_type == 'unlimited_shared'
    assert code_row.max_redemptions is None
    assert access_codes.status_of(code_row) == 'active'

    # 2. Deactivate
    access_codes.deactivate(superuser, code_row, reason="Testing pause")
    code_row.refresh_from_db()
    assert access_codes.status_of(code_row) == 'deactivated'
    assert not code_row.is_active
    assert code_row.deactivate_reason == "Testing pause"

    # 3. Reactivate
    access_codes.reactivate(superuser, code_row)
    code_row.refresh_from_db()
    assert access_codes.status_of(code_row) == 'active'
    assert code_row.is_active

    # 4. Extend expiration
    future = now + timedelta(days=30)
    access_codes.extend_expiration(superuser, code_row, future)
    code_row.refresh_from_db()
    assert code_row.expires_at is not None
    assert abs((code_row.expires_at - future).total_seconds()) < 2


@pytest.mark.django_db
def test_access_code_pending_activation(superuser):
    future_start = timezone.now() + timedelta(days=2)
    code_row, plain = access_codes.create(
        superuser,
        code_category='exam',
        starts_at=future_start
    )
    assert access_codes.status_of(code_row) == 'pending_activation'
