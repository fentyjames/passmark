"""ID documents live in private storage and leave only through IdDocumentView."""
import importlib
from pathlib import Path

import pytest
from django.apps import apps as django_apps
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, Organization, User

PDF = b'%PDF-1.4 id'


@pytest.fixture(autouse=True)
def private_root(settings, tmp_path):
    settings.REGISTRATION_PRIVATE_ROOT = str(tmp_path / 'private')
    return Path(settings.REGISTRATION_PRIVATE_ROOT)


def _as(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def owner(db):
    org = Organization.objects.create(name='A', slug='idd-a')
    u = User.objects.create_user(email='idd-s@x.test', password='x', role='student',
                                 status='active', organization=org)
    u.id_document.save('passport.pdf', ContentFile(PDF))
    return u


def _url(user):
    return f'/api/v1/users/{user.pk}/id-document/'


def test_upload_lands_outside_media_root(db, settings, private_root):
    u = User.objects.create_user(email='idd-u@x.test', password='x', role='student', status='active')
    up = SimpleUploadedFile('card.pdf', PDF, content_type='application/pdf')
    r = _as(u).patch('/api/v1/users/me/', {'id_document': up}, format='multipart')
    assert r.status_code == 200, r.content
    u.refresh_from_db()
    assert (private_root / u.id_document.name).is_file()
    assert not (Path(settings.MEDIA_ROOT) / u.id_document.name).exists()
    assert r.json()['id_document'] == _url(u)


def test_owner_can_open_their_document(owner):
    r = _as(owner).get(_url(owner))
    assert r.status_code == 200
    assert b''.join(r.streaming_content) == PDF
    assert r['Cache-Control'] == 'private, no-store'


def test_other_student_and_plain_admin_get_404(owner):
    other = User.objects.create_user(email='idd-o@x.test', password='x', role='student', status='active')
    assert _as(other).get(_url(owner)).status_code == 404
    admin = User.objects.create_user(email='idd-ad@x.test', password='x', role='admin',
                                     status='active', organization=owner.organization)
    assert _as(admin).get(_url(owner)).status_code == 404   # no view_sensitive


def test_superadmin_view_is_audited(owner):
    sa = User.objects.create_user(email='idd-sa@x.test', password='x', role='superadmin', status='active')
    r = _as(sa).get(_url(owner))
    assert r.status_code == 200
    row = AuditLog.objects.get(action='ID_DOCUMENT_VIEW')
    assert row.resource_id == str(owner.pk) and row.chain_seq is not None


def test_other_organisation_admin_with_grant_gets_404(owner):
    from django.contrib.auth.models import Permission
    org_b = Organization.objects.create(name='B', slug='idd-b')
    admin = User.objects.create_user(email='idd-ab@x.test', password='x', role='admin',
                                     status='active', organization=org_b)
    from apps.accounts.user_admin import GRANTABLE_PERMS, CAP_VIEW_SENSITIVE
    app_label, codename = GRANTABLE_PERMS[CAP_VIEW_SENSITIVE].split('.')
    admin.user_permissions.add(Permission.objects.get(content_type__app_label=app_label,
                                                      codename=codename))
    admin = User.objects.get(pk=admin.pk)
    assert _as(admin).get(_url(owner)).status_code == 404


def test_migration_moves_existing_public_files(db, settings, private_root):
    u = User.objects.create_user(email='idd-m@x.test', password='x', role='student', status='active')
    name = default_storage.save('id_documents/old.pdf', ContentFile(PDF))
    User.objects.filter(pk=u.pk).update(id_document=name)
    mig = importlib.import_module('apps.accounts.migrations.0013_id_document_private_storage')
    mig.forwards(django_apps, None)
    assert not default_storage.exists(name)
    assert (private_root / name).read_bytes() == PDF
    mig.forwards(django_apps, None)          # idempotent
    assert (private_root / name).read_bytes() == PDF
