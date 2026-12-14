"""Retention purge for per-request audit rows (apps/accounts/audit_retention.py)."""
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.audit_chain import record_admin_action, verify_chain
from apps.accounts.audit_retention import purge_request_audit_rows
from apps.accounts.models import AuditLog, AuditLogImmutable, User

OLD = timezone.now() - timedelta(days=400)


def _request_row(created_at=OLD, action='READ'):
    return AuditLog.objects.create(action=action, resource_type='courses', method='GET',
                                   path='/api/v1/courses/', request_data={'body_preview': ''},
                                   created_at=created_at)


@pytest.mark.django_db
def test_old_request_rows_are_purged_recent_kept(settings):
    settings.AUDIT_LOG_RETENTION_DAYS = 365
    old = _request_row()
    recent = _request_row(created_at=timezone.now() - timedelta(days=10))
    result = purge_request_audit_rows()
    assert result['deleted'] == 1
    assert not AuditLog.objects.filter(pk=old.pk).exists()
    assert AuditLog.objects.filter(pk=recent.pk).exists()


@pytest.mark.django_db
def test_explicit_and_chained_rows_survive(settings):
    settings.AUDIT_LOG_RETENTION_DAYS = 365
    admin = User.objects.create_user(email='ar-a@x.test', password='x', role='superadmin')
    # Same action name as the middleware, but written by CourseViewSet.destroy.
    course_delete = AuditLog.objects.create(
        user=admin, action='DELETE', resource_type='course', method='DELETE',
        request_data={'title': 'T', 'slug': 's'}, created_at=OLD)
    export = AuditLog.objects.create(action='EXPORT', resource_type='audit_log',
                                     request_data={'filters': {}, 'count': 1}, created_at=OLD)
    chained = record_admin_action(admin, 'USER_SUSPEND', 'user', 'x')
    _request_row()

    assert purge_request_audit_rows()['deleted'] == 1
    for row in (course_delete, export, chained):
        assert AuditLog.objects.filter(pk=row.pk).exists()
    assert verify_chain()['ok']


@pytest.mark.django_db
def test_purge_is_recorded_in_chain(settings):
    settings.AUDIT_LOG_RETENTION_DAYS = 365
    _request_row(); _request_row(action='CREATE')
    purge_request_audit_rows()
    row = AuditLog.objects.get(action='AUDIT_PURGE')
    assert row.chain_seq is not None and row.request_data['deleted'] == 2
    assert verify_chain()['ok']


@pytest.mark.django_db
def test_zero_days_keeps_everything(settings):
    settings.AUDIT_LOG_RETENTION_DAYS = 0
    _request_row()
    assert purge_request_audit_rows() == {'deleted': 0, 'cutoff': None}
    assert AuditLog.objects.count() == 1


@pytest.mark.django_db
def test_nothing_to_purge_writes_no_purge_row(settings):
    settings.AUDIT_LOG_RETENTION_DAYS = 365
    _request_row(created_at=timezone.now())
    purge_request_audit_rows()
    assert not AuditLog.objects.filter(action='AUDIT_PURGE').exists()


@pytest.mark.django_db
def test_orm_delete_still_refused():
    row = _request_row()
    with pytest.raises(AuditLogImmutable):
        AuditLog.objects.filter(pk=row.pk).delete()


@pytest.mark.django_db
def test_command_days_override(settings, capsys):
    settings.AUDIT_LOG_RETENTION_DAYS = 0
    _request_row()
    call_command('purge_audit_log', '--days', '30')
    assert AuditLog.objects.filter(action='READ').count() == 0
    assert 'Deleted 1' in capsys.readouterr().out


def test_beat_schedules_the_purge():
    from pathlib import Path
    src = Path('config/settings/local_server.py').read_text(encoding='utf-8')
    assert 'apps.accounts.tasks.purge_request_audit_rows_task' in src
