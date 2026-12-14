"""Static + render checks for the Slice D pages."""
from pathlib import Path

import pytest
from django.test import Client

TEMPLATES = Path(__file__).resolve().parent.parent / 'templates'


def read(rel):
    return (TEMPLATES / rel).read_text(encoding='utf-8')


@pytest.mark.django_db
def test_settings_page_renders_with_sessions_section(superadmin_client):
    html = superadmin_client.get('/settings/').content.decode()
    assert 'id="sessions"' in html and 'mySessions()' in html


def test_my_sessions_contract():
    src = read('accounts/settings.html')
    assert "'/api/v1/sessions/mine/'" in src and 'end-others/' in src
    assert ("end/'" in src) or ('end/`' in src)
    assert 'AlDialog.confirm(' in src and 'danger: true' in src and 'returnFocus' in src
    assert 'navigator.onLine' in src and 'Auth.clear()' in src
    assert 'x-html' not in src and 'x-init="init()"' not in src and 'window.Auth' not in src
    assert 'scroll-margin-top' in src


@pytest.mark.parametrize('rel', ['accounts/settings.html', 'admin_tools/sessions.html', 'admin_tools/user_detail.html'])
def test_fail_helpers_read_field_errors(rel):
    src = read(rel)
    assert 'field_errors' in src and "ErrorDetail(" in src


def test_security_page_has_sessions_policy_card():
    src = read('admin_tools/security.html')
    assert "'sessions'" in src and 'sess-title' in src
    for field in ('limit_student', 'limit_teacher', 'limit_parent', 'limit_auditor', 'limit_admin',
                  'limit_superadmin', 'limit_guest', 'idle_timeout_hours', 'max_lifetime_days',
                  'new_device_stepup', 'suspicious_alerts'):
        assert f'forms.sessions.{field}' in src, field
    assert "save('sessions')" in src
