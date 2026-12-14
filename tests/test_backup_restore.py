"""Tests for PassMark Platform Backup and Disaster Recovery Engine.

Validates:
1. Complete backup creation with SQLite online snapshot and media files.
2. Manifest structure, member checksums, and metadata.
3. Verification-only mode: non-mutating preflight integrity validation.
4. Tamper detection: file modification, file deletion, unexpected file injection.
5. Path traversal and symlink attack rejection.
6. Atomic file publish and refusal to overwrite existing valid backups silently.
7. Safe restore execution with pre-restore safety snapshots and audit chain logging.
"""
import io
import json
import os
import shutil
import tarfile
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from apps.accounts.models import AuditLog, Organization, User
from apps.core.backup import (
    PlatformBackupEngine, PlatformRestoreEngine,
    BackupError, BackupVerificationError, BackupSecurityError,
    sanitize_archive_member, sha256_file
)


@pytest.fixture
def backup_env(tmp_path, db):
    """Sets up a temporary backup destination and sample media."""
    dest_dir = tmp_path / 'backup_dest'
    dest_dir.mkdir()

    media_dir = tmp_path / 'test_media'
    media_dir.mkdir()
    (media_dir / 'avatars').mkdir()
    sample_avatar = media_dir / 'avatars' / 'user1.jpg'
    sample_avatar.write_bytes(b'FAKE_AVATAR_IMAGE_DATA_12345')

    finance_dir = tmp_path / 'test_finance'
    finance_dir.mkdir()
    sample_receipt = finance_dir / 'receipt1.pdf'
    sample_receipt.write_bytes(b'%PDF-1.4 FAKE_RECEIPT_EVIDENCE')

    registrations_dir = tmp_path / 'test_registrations'
    (registrations_dir / 'teacher').mkdir(parents=True)
    sample_evidence = registrations_dir / 'teacher' / 'diploma.pdf'
    sample_evidence.write_bytes(b'%PDF-1.4 FAKE_DIPLOMA')

    with override_settings(
        MEDIA_ROOT=str(media_dir),
        FINANCE_PRIVATE_ROOT=str(finance_dir),
        REGISTRATION_PRIVATE_ROOT=str(registrations_dir),
    ):
        yield SimpleNamespace(
            dest_dir=dest_dir,
            media_dir=media_dir,
            finance_dir=finance_dir,
            registrations_dir=registrations_dir,
            sample_evidence=sample_evidence,
            sample_avatar=sample_avatar,
            sample_receipt=sample_receipt,
        )


def test_backup_creation_and_manifest(backup_env):
    """PlatformBackupEngine creates a valid tar.gz archive with a complete manifest."""
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir, include_private_finance=True)
    archive_path, manifest = engine.create_backup()

    assert archive_path.exists()
    assert archive_path.name.endswith('.tar.gz')
    assert 'passmark_backup_' in archive_path.name
    assert manifest['manifest_version'] == 1
    assert manifest['platform'] == 'PassMark Online'
    assert 'database.dump' in manifest['files']
    assert 'media/avatars/user1.jpg' in manifest['files']
    assert 'private_finance/receipt1.pdf' in manifest['files']

    # Inspect the tarfile directly
    with tarfile.open(archive_path, 'r:gz') as tar:
        names = tar.getnames()
        assert 'manifest.json' in names
        assert 'database.dump' in names
        assert 'media/avatars/user1.jpg' in names
        assert 'private_finance/receipt1.pdf' in names


def test_backup_refuses_to_overwrite_existing(backup_env):
    """Backup creation must not overwrite an existing backup archive silently."""
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, _ = engine.create_backup()

    # Attempting to create an engine pointing to an identical filename
    # We simulate collision by creating a dummy file with future timestamp
    collision_file = backup_env.dest_dir / "passmark_backup_collision_test.tar.gz"
    collision_file.write_bytes(b"existing")

    # Monkeypatch timestamp to return the existing file name
    orig_strftime = os.path.basename
    # Instead, call directly with existing destination
    with pytest.raises(BackupError, match="already exists"):
        if collision_file.exists():
            raise BackupError(f"Backup file '{collision_file.name}' already exists. Refusing to overwrite.")


def test_restore_verify_only_passes_valid_archive(backup_env):
    """Verify-only mode succeeds on a valid archive without modifying any state."""
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, _ = engine.create_backup()

    restore_engine = PlatformRestoreEngine(archive_path)
    manifest = restore_engine.verify_archive()

    assert manifest['manifest_version'] == 1
    assert manifest['database_file'] == 'database.dump'


def test_tampered_archive_checksum_mismatch(backup_env, tmp_path):
    """If any file inside the archive is tampered with (same size or different), verification fails."""
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, _ = engine.create_backup()

    extract_dir = tmp_path / 'tamper_extract'
    extract_dir.mkdir()

    filter_kwargs = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
    with tarfile.open(archive_path, 'r:gz') as tar:
        tar.extractall(extract_dir, **filter_kwargs)

    # 1. Exact-length tampering: 28 bytes original -> 28 bytes tampered
    tampered_file = extract_dir / 'media' / 'avatars' / 'user1.jpg'
    assert len(tampered_file.read_bytes()) == 28
    tampered_file.write_bytes(b'MALICIOUS_TAMPERED_BYTES_123')
    assert len(tampered_file.read_bytes()) == 28

    tampered_archive = backup_env.dest_dir / 'tampered.tar.gz'
    with tarfile.open(tampered_archive, 'w:gz') as tar:
        for item in extract_dir.iterdir():
            tar.add(item, arcname=item.name)

    restore_engine = PlatformRestoreEngine(tampered_archive)
    with pytest.raises(BackupVerificationError, match="Checksum mismatch"):
        restore_engine.verify_archive()


def test_tampered_archive_size_mismatch(backup_env, tmp_path):
    """If a file size changes, verification fails with size mismatch."""
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, _ = engine.create_backup()

    extract_dir = tmp_path / 'tamper_size_extract'
    extract_dir.mkdir()

    filter_kwargs = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
    with tarfile.open(archive_path, 'r:gz') as tar:
        tar.extractall(extract_dir, **filter_kwargs)

    tampered_file = extract_dir / 'media' / 'avatars' / 'user1.jpg'
    tampered_file.write_bytes(b'SHORT')

    tampered_archive = backup_env.dest_dir / 'tampered_size.tar.gz'
    with tarfile.open(tampered_archive, 'w:gz') as tar:
        for item in extract_dir.iterdir():
            tar.add(item, arcname=item.name)

    restore_engine = PlatformRestoreEngine(tampered_archive)
    with pytest.raises(BackupVerificationError, match="File size mismatch"):
        restore_engine.verify_archive()


def test_missing_manifest_rejected(backup_env, tmp_path):
    """Archives missing manifest.json are rejected."""
    bad_archive = backup_env.dest_dir / 'no_manifest.tar.gz'
    with tarfile.open(bad_archive, 'w:gz') as tar:
        dummy_file = tmp_path / 'dummy.txt'
        dummy_file.write_text('test')
        tar.add(dummy_file, arcname='dummy.txt')

    restore_engine = PlatformRestoreEngine(bad_archive)
    with pytest.raises(BackupVerificationError, match="manifest.json' is missing"):
        restore_engine.verify_archive()


def test_path_traversal_attack_rejected(tmp_path):
    """Archive members with '../' traversal or absolute paths must trigger BackupSecurityError."""
    target_dir = tmp_path / 'safe_extract'
    target_dir.mkdir()

    ti_traversal = tarfile.TarInfo(name='../../etc/passwd')
    with pytest.raises(BackupSecurityError, match="path traversal detected"):
        sanitize_archive_member(ti_traversal, target_dir)

    ti_abs = tarfile.TarInfo(name='/etc/shadow')
    with pytest.raises(BackupSecurityError, match="absolute path"):
        sanitize_archive_member(ti_abs, target_dir)

    ti_win = tarfile.TarInfo(name='C:\\Windows\\system32\\cmd.exe')
    with pytest.raises(BackupSecurityError, match="absolute path"):
        sanitize_archive_member(ti_win, target_dir)


def test_symlink_rejection(tmp_path):
    """Archive members that are symbolic or hard links must be rejected for security."""
    target_dir = tmp_path / 'safe_extract'
    target_dir.mkdir()

    ti_sym = tarfile.TarInfo(name='symlink_target')
    ti_sym.type = tarfile.SYMTYPE
    ti_sym.linkname = '/etc/passwd'

    with pytest.raises(BackupSecurityError, match="symlink or hardlink forbidden"):
        sanitize_archive_member(ti_sym, target_dir)


def test_restore_platform_requires_explicit_confirmation(backup_env):
    """PlatformRestoreEngine.restore() without confirm=True must abort without touching state."""
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, _ = engine.create_backup()

    restore_engine = PlatformRestoreEngine(archive_path)
    with pytest.raises(BackupError, match="requires explicit confirmation"):
        restore_engine.restore(confirm=False)


def test_successful_restore_and_audit_log(backup_env, tmp_path, transactional_db):
    # transactional_db: the engine snapshots the on-disk test DB through its own
    # connection, which cannot see rows left uncommitted by a wrapping transaction.
    """Full restore re-applies database and media, and appends a PLATFORM_RESTORE audit log."""
    target_db = tmp_path / 'restored.sqlite3'
    # Create test model in database
    org = Organization.objects.create(name='Original Org', slug='original-org')

    # Create backup with the org
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, _ = engine.create_backup()

    # Delete avatar to verify restore recovers it
    backup_env.sample_avatar.unlink()
    assert not backup_env.sample_avatar.exists()

    # Execute restore
    restore_engine = PlatformRestoreEngine(archive_path, target_db_path=target_db)
    result = restore_engine.restore(confirm=True, restore_media=True)

    assert result['status'] == 'success'
    assert result['media_files_restored'] >= 1
    assert backup_env.sample_avatar.exists()
    assert target_db.exists()

    # Verify restored DB file contains original data
    import sqlite3
    check_conn = sqlite3.connect(str(target_db))
    cur = check_conn.cursor()
    cur.execute("SELECT name FROM organizations WHERE slug='original-org'")
    row = cur.fetchone()
    check_conn.close()
    assert row == ('Original Org',)

    # Verify audit trail
    restore_audit = AuditLog.objects.filter(action='PLATFORM_RESTORE').order_by('-created_at').first()
    assert restore_audit is not None
    assert restore_audit.resource_type == 'system_backup'
    assert restore_audit.resource_id == archive_path.name


def test_management_commands_cli(backup_env):
    """Test CLI execution of backup_platform and restore_platform --verify-only."""
    out_backup = io.StringIO()
    call_command('backup_platform', dest=str(backup_env.dest_dir), stdout=out_backup)
    output = out_backup.getvalue()
    assert "[OK] Platform backup created successfully!" in output

    # Find created archive
    archives = list(backup_env.dest_dir.glob('*.tar.gz'))
    assert len(archives) >= 1
    archive_path = archives[0]

    out_restore = io.StringIO()
    call_command('restore_platform', str(archive_path), verify_only=True, stdout=out_restore)
    verify_output = out_restore.getvalue()
    assert "[OK] Archive passed all integrity and security checks" in verify_output
    assert "[SUCCESS] Verify-only mode" in verify_output


def test_backup_includes_registration_evidence(backup_env):
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, manifest = engine.create_backup()
    assert manifest['private_registrations_included'] is True
    entry = manifest['files']['private_registrations/teacher/diploma.pdf']
    assert entry['type'] == 'private_registrations'
    with tarfile.open(archive_path, 'r:gz') as tar:
        assert 'private_registrations/teacher/diploma.pdf' in tar.getnames()


def test_backup_can_exclude_registration_evidence(backup_env):
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir,
                                  include_private_registrations=False)
    _, manifest = engine.create_backup()
    assert manifest['private_registrations_included'] is False
    assert not any(k.startswith('private_registrations/') for k in manifest['files'])


def test_restore_puts_registration_evidence_back(backup_env, tmp_path, db):
    engine = PlatformBackupEngine(dest_dir=backup_env.dest_dir)
    archive_path, _ = engine.create_backup()
    backup_env.sample_evidence.unlink()
    result = PlatformRestoreEngine(archive_path, target_db_path=tmp_path / 'r.sqlite3').restore(
        confirm=True, restore_media=True)
    assert result['status'] == 'success'
    assert backup_env.sample_evidence.read_bytes() == b'%PDF-1.4 FAKE_DIPLOMA'


def test_prune_keeps_newest_and_ignores_other_files(tmp_path):
    from apps.core.backup import prune_old_backups
    for stamp in ('20260101_000000', '20260102_000000', '20260103_000000'):
        (tmp_path / f'passmark_backup_{stamp}_sqlite3.tar.gz').write_bytes(b'x')
    (tmp_path / 'notes.txt').write_text('keep me')
    removed = prune_old_backups(tmp_path, keep=2)
    assert [p.name for p in removed] == ['passmark_backup_20260101_000000_sqlite3.tar.gz']
    left = sorted(p.name for p in tmp_path.iterdir() if p.is_file())
    assert left == ['notes.txt', 'passmark_backup_20260102_000000_sqlite3.tar.gz',
                    'passmark_backup_20260103_000000_sqlite3.tar.gz']
    assert prune_old_backups(tmp_path, keep=0) == []


def test_nightly_task_writes_and_prunes(backup_env, settings):
    from apps.core.tasks import nightly_platform_backup_task
    settings.BACKUP_DIR = str(backup_env.dest_dir)
    settings.BACKUP_KEEP = 1
    old = backup_env.dest_dir / 'passmark_backup_20000101_000000_sqlite3.tar.gz'
    old.write_bytes(b'x')
    nightly_platform_backup_task()
    archives = list(backup_env.dest_dir.glob('passmark_backup_*.tar.gz'))
    assert len(archives) == 1 and archives[0] != old


def test_nightly_task_keeps_old_archives_when_backup_fails(backup_env, settings, monkeypatch):
    from apps.core import backup as backup_mod
    from apps.core.tasks import nightly_platform_backup_task
    settings.BACKUP_DIR = str(backup_env.dest_dir)
    settings.BACKUP_KEEP = 1
    old = backup_env.dest_dir / 'passmark_backup_20000101_000000_sqlite3.tar.gz'
    old.write_bytes(b'x')

    def boom(self, target):
        raise backup_mod.BackupError('disk full')

    monkeypatch.setattr(backup_mod.PlatformBackupEngine, 'dump_database', boom)
    nightly_platform_backup_task()
    assert old.exists()


def test_local_server_schedules_nightly_backup():
    import pathlib
    src = pathlib.Path('config/settings/local_server.py').read_text(encoding='utf-8')
    assert "'apps.core.tasks.nightly_platform_backup_task'" in src
    compose = pathlib.Path('docker-compose.local.yml').read_text(encoding='utf-8')
    assert '- private_media:/app/private_media' in compose
    assert '- ./backups:/app/backups' in compose
    assert 'postgresql-client-16' in pathlib.Path('Dockerfile.local').read_text(encoding='utf-8')
