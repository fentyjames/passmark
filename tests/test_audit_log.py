"""Audit log page: full paginated + exportable table on /audit/, compact
preview (linking out to /audit/) on the auditor's /dashboard/ widget."""
import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import User, AuditLog


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def auditor_user():
    return User.objects.create_user(
        email='auditor@passmark.online', password='auditor123',
        first_name='Auditor', last_name='User', role='auditor',
    )


@pytest.mark.django_db
class TestAuditPageRendering:
    def test_audit_page_has_export_and_pagination_not_view_full_link(self, client, auditor_user):
        client.force_login(auditor_user)
        html = client.get('/audit/').content.decode()
        assert 'exportCsv()' in html
        assert 'goPage(pageInfo.page' in html
        assert 'al-col-lo' in html
        assert 'View full audit log' not in html


@pytest.mark.django_db
class TestAuditLogExportEndpoint:
    def test_export_respects_action_filter(self, api_client, auditor_user):
        AuditLog.objects.create(user=auditor_user, action='READ', resource_type='course',
                                 method='GET', path='/api/v1/courses/', status_code=200)
        AuditLog.objects.create(user=auditor_user, action='DELETE', resource_type='course',
                                 method='DELETE', path='/api/v1/courses/x/', status_code=204)
        api_client.force_authenticate(user=auditor_user)
        response = api_client.get('/api/v1/audit-logs/export/?action=DELETE')
        assert response.status_code == status.HTTP_200_OK
        body = b''.join(response.streaming_content).decode('utf-8-sig')
        assert '/api/v1/courses/x/' in body
        assert '/api/v1/courses/\r\n' not in body and '/api/v1/courses/\n' not in body
