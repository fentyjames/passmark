"""Course approval policy settings (runtime_config section `courses`)."""
import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, Organization
from apps.core import runtime_config

URL = '/api/v1/platform-config/courses/'
SECTION_URL = '/api/v1/platform-config/sections/courses/'


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.delete(runtime_config.CACHE_PREFIX + 'courses')
    yield
    cache.delete(runtime_config.CACHE_PREFIX + 'courses')


def mk(email, role, org=None):
    return get_user_model().objects.create_user(
        email=email, password='Str0ng!pass-x', role=role, status='active', organization=org)


def test_defaults(db):
    assert runtime_config.courses() == {
        'approval_public': 'platform', 'approval_professional': 'platform',
        'approval_paid': 'platform', 'teacher_pricing': True, 'independent_classes': True,
        'school_fees': True}


def test_override_changes_value_and_audits(db):
    root = mk('root@pol.test', 'superadmin')
    runtime_config.set_overrides(root, 'courses', {'approval_public': 'none'})
    assert runtime_config.courses()['approval_public'] == 'none'
    assert AuditLog.objects.filter(action='SERVICE_SETTINGS_CHANGED').exists()


def test_invalid_level_rejected(db):
    root = mk('root@pol.test', 'superadmin')
    with pytest.raises(ValidationError):
        runtime_config.set_overrides(root, 'courses', {'approval_paid': 'everyone'})


def test_api_superadmin_ok_institution_admin_forbidden(db):
    root = mk('root@pol.test', 'superadmin')
    c = APIClient(); c.force_authenticate(root)
    r = c.put(SECTION_URL, {'approval_paid': 'institution_admin', 'teacher_pricing': False}, format='json')
    assert r.status_code == 200
    assert runtime_config.courses()['approval_paid'] == 'institution_admin'
    assert runtime_config.courses()['teacher_pricing'] is False
    org = Organization.objects.create(name='Sch', code='sch')
    adm = mk('adm@pol.test', 'admin', org)
    c2 = APIClient(); c2.force_authenticate(adm)
    assert c2.put(SECTION_URL, {'approval_paid': 'none'}, format='json').status_code == 403


def test_page_has_courses_card(db, client):
    root = mk('root@pol.test', 'superadmin')
    client.force_login(root)
    html = client.get('/admin-tools/system-config/').content.decode()
    for name in ('approval_public', 'approval_professional', 'approval_paid',
                 'teacher_pricing', 'independent_classes'):
        assert name in html


def test_independent_classes_switch_is_live(db, client):
    # slice 4 (open classes) acts on the switch, so the "later release" note is gone
    root = mk('root2@pol.test', 'superadmin')
    client.force_login(root)
    html = client.get('/admin-tools/system-config/').content.decode()
    assert 'forms.courses.independent_classes' in html
    assert 'Takes effect in a later release' not in html
