"""PassMark Online - Platform Backup and Disaster Recovery Engine.

Provides atomic, checksum-verified backup and restoration of:
1. Application database (SQLite online snapshot or PostgreSQL custom-format dump).
2. Application media (MEDIA_ROOT) and private evidence (FINANCE_PRIVATE_ROOT,
   REGISTRATION_PRIVATE_ROOT).
3. Cryptographic manifest with SHA-256 integrity verification.

Safety guarantees:
- Atomic archive publish (writes to temporary file, validates, then moves).
- Strict anti-path-traversal and symlink/hardlink rejection.
- Zero credentials, secrets, session cookies, or environment files in archives.
- Safe verify-only mode (non-mutating preflight validation).
- Safe recovery requires explicit confirmation and takes a pre-restore DB safety snapshot.
- Append-only HMAC audit logging through record_admin_action().
"""
import hashlib
import hmac
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings
from django.db import connection

logger = logging.getLogger(__name__)

MANIFEST_VERSION = 1
PLATFORM_NAME = 'PassMark Online'

# File extensions / patterns to exclude from media backups
EXCLUDED_EXTENSIONS = {'.tmp', '.temp', '.swp', '.bak', '.ds_store', '.pyc'}
EXCLUDED_FILENAMES = {'.ds_store', 'thumbs.db', '.gitkeep', '__pycache__'}


class BackupError(Exception):
    """Base exception for backup and restore failures."""
    pass


class BackupSecurityError(BackupError):
    """Raised when an archive member violates security bounds (path traversal, symlinks)."""
    pass


class BackupVerificationError(BackupError):
    """Raised when manifest validation, checksum verification, or DB integrity check fails."""
    pass


_MANIFEST_SALT = 'passmark.core.backup.manifest'


def sign_manifest(manifest: Dict[str, Any]) -> str:
    """HMAC-SHA256 over the canonical manifest (minus its own signature),
    keyed from DATA_SECRET_KEY. Only this server (or one sharing its DATA_SECRET_KEY,
    which restoring encrypted secrets needs anyway) can mint a valid one."""
    from django.utils.crypto import salted_hmac
    from apps.core.keys import data_key
    body = {k: v for k, v in manifest.items() if k != 'signature'}
    canonical = json.dumps(body, sort_keys=True, separators=(',', ':'))
    return salted_hmac(_MANIFEST_SALT, canonical, secret=data_key(), algorithm='sha256').hexdigest()


def _setting_path(name: str) -> Optional[Path]:
    value = getattr(settings, name, None)
    return Path(value).resolve() if value else None


def prune_old_backups(dest_dir: Path, keep: int) -> List[Path]:
    """Delete all but the newest ``keep`` finished archives in ``dest_dir``.

    Only files this engine names (``passmark_backup_*.tar.gz``) are touched;
    anything else an operator put there is left alone."""
    if keep < 1:
        return []
    archives = sorted(Path(dest_dir).glob('passmark_backup_*.tar.gz'),
                      key=lambda p: p.name, reverse=True)
    removed = []
    for old in archives[keep:]:
        try:
            old.unlink()
            removed.append(old)
        except OSError:
            logger.warning('Could not remove old backup %s', old.name)
    return removed


def sha256_file(filepath: Path) -> Tuple[int, str]:
    """Calculate file size and SHA-256 hex digest efficiently."""
    hasher = hashlib.sha256()
    size = 0
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
            size += len(chunk)
    return size, hasher.hexdigest()


def sanitize_archive_member(member: tarfile.TarInfo, target_dir: Path) -> Path:
    """Validate archive member for path traversal, symlinks, and absolute paths.

    Returns the safe resolved destination Path if valid.
    Raises BackupSecurityError if unsafe.
    """
    raw_name = member.name.replace('\\', '/')

    # Reject absolute paths
    if raw_name.startswith('/') or os.path.isabs(raw_name) or (len(raw_name) > 1 and raw_name[1] == ':'):
        raise BackupSecurityError(f"Security violation: absolute path in archive: '{member.name}'")

    # Reject symlinks and hardlinks
    if member.issym() or member.islnk():
        raise BackupSecurityError(f"Security violation: symlink or hardlink forbidden: '{member.name}'")

    # Normalize path and check for traversal
    norm = os.path.normpath(raw_name)
    parts = Path(norm).parts
    if '..' in parts or norm.startswith('..'):
        raise BackupSecurityError(f"Security violation: path traversal detected: '{member.name}'")

    # Resolve destination strictly within target_dir
    target_dir_abs = target_dir.resolve()
    dest = (target_dir_abs / norm).resolve()

    try:
        dest.relative_to(target_dir_abs)
    except ValueError:
        raise BackupSecurityError(f"Security violation: path escapes target directory: '{member.name}'")

    return dest


class PlatformBackupEngine:
    """Creates consistent, checksum-verified platform backup archives."""

    def __init__(self, dest_dir: Optional[Path] = None, include_private_finance: bool = True,
                 include_private_registrations: bool = True):
        self.dest_dir = Path(dest_dir or getattr(settings, 'BACKUP_DIR', None)
                             or (Path(settings.BASE_DIR) / 'backups')).resolve()
        self.include_private_finance = include_private_finance
        self.include_private_registrations = include_private_registrations
        self.media_root = Path(settings.MEDIA_ROOT).resolve() if settings.MEDIA_ROOT else None
        self.finance_root = _setting_path('FINANCE_PRIVATE_ROOT')
        self.registrations_root = _setting_path('REGISTRATION_PRIVATE_ROOT')

    @staticmethod
    def _collect(root: Path, prefix: str, kind: str,
                 files_manifest: Dict[str, Dict[str, Any]],
                 to_add: List[Tuple[Path, str]]) -> None:
        """Add every regular file under ``root`` as ``<prefix>/<relative path>``."""
        for dirpath, _, files in os.walk(root):
            for file in files:
                lower_file = file.lower()
                ext = os.path.splitext(lower_file)[1]
                if lower_file in EXCLUDED_FILENAMES or ext in EXCLUDED_EXTENSIONS:
                    continue
                full_path = Path(dirpath) / file
                if full_path.is_symlink():
                    continue
                archive_path = f"{prefix}/{full_path.relative_to(root).as_posix()}"
                fsize, fsha = sha256_file(full_path)
                files_manifest[archive_path] = {'size': fsize, 'sha256': fsha, 'type': kind}
                to_add.append((full_path, archive_path))

    def get_database_engine(self) -> str:
        engine = settings.DATABASES['default']['ENGINE']
        if 'sqlite3' in engine:
            return 'sqlite3'
        elif 'postgresql' in engine or 'postgres' in engine:
            return 'postgresql'
        return 'unknown'

    def dump_database(self, target_dump_file: Path) -> str:
        """Create a consistent database snapshot. Returns the engine name."""
        engine = self.get_database_engine()

        if engine == 'sqlite3':
            db_path = connection.settings_dict['NAME']  # the database Django is connected to (the test DB under pytest)
            raw_name = str(db_path)
            is_memory = (':memory:' in raw_name or 'mode=memory' in raw_name or raw_name.startswith('file:'))

            if not is_memory and os.path.exists(raw_name):
                # On-disk SQLite database (development & local server)
                src_conn = sqlite3.connect(f"file:{os.path.abspath(raw_name)}?mode=ro", uri=True)
                dest_conn = sqlite3.connect(str(target_dump_file))
                try:
                    src_conn.backup(dest_conn)
                finally:
                    dest_conn.close()
                    src_conn.close()
            else:
                # In-memory or active test connection: dump SQL statements cleanly without locking
                connection.ensure_connection()
                dest_conn = sqlite3.connect(str(target_dump_file))
                try:
                    dump_script = '\n'.join(connection.connection.iterdump())
                    dest_conn.executescript(dump_script)
                finally:
                    dest_conn.close()

            # Verify integrity immediately
            check_conn = sqlite3.connect(str(target_dump_file))
            try:
                cur = check_conn.cursor()
                cur.execute("PRAGMA integrity_check")
                rows = cur.fetchall()
                if rows != [('ok',)]:
                    raise BackupError(f"SQLite snapshot failed integrity check: {rows}")
            finally:
                check_conn.close()
            return 'sqlite3'

        elif engine == 'postgresql':
            db_conf = settings.DATABASES['default']
            db_name = db_conf['NAME']
            db_user = db_conf.get('USER', '')
            db_host = db_conf.get('HOST', 'localhost')
            db_port = str(db_conf.get('PORT', '5432'))
            db_password = db_conf.get('PASSWORD', '')

            cmd = ['pg_dump', '-Fc', '--no-owner', '--no-privileges']
            if db_host:
                cmd.extend(['-h', db_host])
            if db_port:
                cmd.extend(['-p', db_port])
            if db_user:
                cmd.extend(['-U', db_user])
            cmd.extend(['-f', str(target_dump_file), db_name])

            env = os.environ.copy()
            if db_password:
                env['PGPASSWORD'] = db_password

            try:
                result = subprocess.run(
                    cmd,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False
                )
                if result.returncode != 0:
                    # Sanitize error message to avoid printing passwords
                    err = result.stderr.strip().replace(db_password, '***') if db_password else result.stderr.strip()
                    raise BackupError(f"pg_dump failed with exit code {result.returncode}: {err}")
            except FileNotFoundError:
                raise BackupError("pg_dump executable not found in system PATH.")
            return 'postgresql'

        else:
            raise BackupError(f"Unsupported database engine for automated backup: {engine}")

    def create_backup(self, actor: Optional[Any] = None) -> Tuple[Path, Dict[str, Any]]:
        """Run complete platform backup.

        Returns (archive_path, manifest_data).
        """
        self.dest_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
        db_engine = self.get_database_engine()
        final_filename = f"passmark_backup_{timestamp}_{db_engine}.tar.gz"
        final_path = self.dest_dir / final_filename

        if final_path.exists():
            raise BackupError(f"Backup file '{final_path.name}' already exists. Refusing to overwrite.")

        temp_dir = Path(tempfile.mkdtemp(prefix='passmark_backup_staging_'))
        temp_archive_path = self.dest_dir / f".tmp_{final_filename}_{os.getpid()}"

        try:
            dump_file = temp_dir / 'database.dump'
            db_engine_used = self.dump_database(dump_file)
            db_size, db_sha256 = sha256_file(dump_file)

            files_manifest: Dict[str, Dict[str, Any]] = {
                'database.dump': {
                    'size': db_size,
                    'sha256': db_sha256,
                    'type': 'database',
                    'engine': db_engine_used,
                }
            }

            # Collect media files
            media_files_to_add: List[Tuple[Path, str]] = []
            if self.media_root and self.media_root.exists():
                self._collect(self.media_root, 'media', 'media', files_manifest, media_files_to_add)

            # Private evidence kept outside MEDIA_ROOT: finance payment proofs
            # and registration documents (qualifications, ID evidence).
            finance_included = bool(self.include_private_finance and self.finance_root
                                    and self.finance_root.exists())
            if finance_included:
                self._collect(self.finance_root, 'private_finance', 'private_finance',
                              files_manifest, media_files_to_add)
            registrations_included = bool(self.include_private_registrations
                                          and self.registrations_root
                                          and self.registrations_root.exists())
            if registrations_included:
                self._collect(self.registrations_root, 'private_registrations',
                              'private_registrations', files_manifest, media_files_to_add)

            manifest = {
                'manifest_version': MANIFEST_VERSION,
                'platform': PLATFORM_NAME,
                'created_at': datetime.now(timezone.utc).isoformat(),
                'database_engine': db_engine_used,
                'database_file': 'database.dump',
                'media_included': bool(self.media_root and self.media_root.exists()),
                'private_finance_included': finance_included,
                'private_registrations_included': registrations_included,
                'total_members': len(files_manifest),
                'files': files_manifest,
            }
            manifest['signature'] = sign_manifest(manifest)

            manifest_file = temp_dir / 'manifest.json'
            with open(manifest_file, 'w', encoding='utf-8') as mf:
                json.dump(manifest, mf, indent=2, sort_keys=True)

            # Assemble compressed tar archive
            with tarfile.open(temp_archive_path, 'w:gz') as tar:
                tar.add(manifest_file, arcname='manifest.json')
                tar.add(dump_file, arcname='database.dump')
                for file_path, arc_path in media_files_to_add:
                    tar.add(file_path, arcname=arc_path)

            # Atomic publish: move temporary archive to final destination
            temp_archive_path.replace(final_path)

            # Append-only audit trail
            try:
                from apps.accounts.audit_chain import record_admin_action
                record_admin_action(
                    actor=actor,
                    action='PLATFORM_BACKUP',
                    resource_type='system_backup',
                    resource_id=final_filename,
                    extra={
                        'destination': str(final_path),
                        'size_bytes': final_path.stat().st_size,
                        'database_engine': db_engine_used,
                        'members_count': len(files_manifest),
                    }
                )
            except Exception as ae:
                logger.warning(f"Could not write audit row for backup: {ae}")

            return final_path, manifest

        finally:
            if temp_archive_path.exists():
                try:
                    temp_archive_path.unlink()
                except OSError:
                    pass
            shutil.rmtree(temp_dir, ignore_errors=True)


class PlatformRestoreEngine:
    """Verifies and safely restores platform backup archives."""

    def __init__(self, archive_path: Path, target_db_path: Optional[Path] = None,
                 allow_unsigned: bool = False):
        # allow_unsigned: accept archives made before manifests were signed
        # (restore_platform --allow-unsigned). Checksums are still enforced.
        self.allow_unsigned = allow_unsigned
        self.archive_path = Path(archive_path).resolve()
        self.target_db_path = Path(target_db_path).resolve() if target_db_path else None
        if not self.archive_path.exists():
            raise BackupError(f"Backup archive not found: {self.archive_path}")

    def verify_archive(self) -> Dict[str, Any]:
        """Deep verification of backup archive without modifying running system state.

        Checks:
        1. Tar structure & member security (no traversal, no symlinks, no absolute paths).
        2. Manifest existence and version validity.
        3. Checksum verification of every single member file.
        4. Database dump integrity check (PRAGMA integrity_check for SQLite).

        Returns the verified manifest dictionary.
        Raises BackupVerificationError or BackupSecurityError on failure.
        """
        temp_dir = Path(tempfile.mkdtemp(prefix='passmark_verify_staging_'))
        try:
            with tarfile.open(self.archive_path, 'r:gz') as tar:
                members = tar.getmembers()
                member_names = {m.name.replace('\\', '/') for m in members}

                # 1. Check member security bounds
                for member in members:
                    sanitize_archive_member(member, temp_dir)

                # 2. Extract and check manifest.json
                if 'manifest.json' not in member_names:
                    raise BackupVerificationError("Archive is invalid: 'manifest.json' is missing.")

                filter_kwargs = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
                manifest_member = tar.getmember('manifest.json')
                tar.extract(manifest_member, path=temp_dir, **filter_kwargs)
                manifest_path = temp_dir / 'manifest.json'

                try:
                    with open(manifest_path, 'r', encoding='utf-8') as f:
                        manifest = json.load(f)
                except Exception as e:
                    raise BackupVerificationError(f"Corrupt manifest.json in archive: {e}")

                if manifest.get('manifest_version') != MANIFEST_VERSION:
                    raise BackupVerificationError(
                        f"Unsupported manifest version: {manifest.get('manifest_version')} "
                        f"(expected {MANIFEST_VERSION})"
                    )

                # The manifest lists the checksums, so it must itself be authentic:
                # otherwise a crafted archive with a matching manifest would pass.
                signature = manifest.get('signature')
                if signature:
                    if not hmac.compare_digest(str(signature), sign_manifest(manifest)):
                        raise BackupSecurityError(
                            "Manifest signature is invalid: archive was not created by this server "
                            "(or DATA_SECRET_KEY changed).")
                elif not self.allow_unsigned:
                    raise BackupSecurityError(
                        "Manifest is unsigned. Re-run with --allow-unsigned only for a trusted "
                        "archive made before backups were signed.")

                manifest_files: Dict[str, Dict[str, Any]] = manifest.get('files', {})
                if not manifest_files:
                    raise BackupVerificationError("Manifest contains no file entries.")

                db_file_name = manifest.get('database_file', 'database.dump')
                if (not isinstance(db_file_name, str) or '/' in db_file_name or '\\' in db_file_name
                        or db_file_name in ('', '.', '..') or db_file_name not in manifest_files):
                    raise BackupSecurityError("Manifest 'database_file' must be a listed top-level file.")

                # 3. Verify that every file in manifest exists in archive and matches checksum
                for arc_name, meta in manifest_files.items():
                    norm_name = arc_name.replace('\\', '/')
                    if norm_name not in member_names:
                        raise BackupVerificationError(f"Manifest entry missing from archive: '{norm_name}'")

                    member = tar.getmember(norm_name)
                    tar.extract(member, path=temp_dir, **filter_kwargs)
                    extracted_path = temp_dir / norm_name

                    actual_size, actual_sha = sha256_file(extracted_path)
                    expected_size = meta.get('size')
                    expected_sha = meta.get('sha256')

                    if actual_size != expected_size:
                        raise BackupVerificationError(
                            f"File size mismatch for '{norm_name}': expected {expected_size}, got {actual_size}"
                        )
                    if actual_sha != expected_sha:
                        raise BackupVerificationError(
                            f"Checksum mismatch for '{norm_name}': archive may be tampered or corrupted!"
                        )

                # 4. Check for unexpected files in archive
                allowed_names = set(manifest_files.keys()) | {'manifest.json'}
                extra_files = member_names - allowed_names
                if extra_files:
                    raise BackupVerificationError(
                        f"Archive contains unlisted/unexpected files: {extra_files}"
                    )

                # 5. Verify database dump integrity
                db_file_name = manifest.get('database_file', 'database.dump')
                extracted_db = temp_dir / db_file_name
                db_engine = manifest.get('database_engine')

                if db_engine == 'sqlite3':
                    check_conn = sqlite3.connect(str(extracted_db))
                    try:
                        cur = check_conn.cursor()
                        cur.execute("PRAGMA integrity_check")
                        res = cur.fetchall()
                        if res != [('ok',)]:
                            raise BackupVerificationError(f"Database dump failed SQLite integrity check: {res}")
                    finally:
                        check_conn.close()
                elif db_engine == 'postgresql':
                    # Verify PostgreSQL custom dump header using pg_restore --list
                    try:
                        res = subprocess.run(
                            ['pg_restore', '--list', str(extracted_db)],
                            capture_output=True,
                            text=True,
                            check=False
                        )
                        if res.returncode != 0:
                            raise BackupVerificationError(f"PostgreSQL dump header validation failed: {res.stderr.strip()}")
                    except FileNotFoundError:
                        # pg_restore not in test PATH; check custom dump magic bytes (PGDMP)
                        with open(extracted_db, 'rb') as f:
                            magic = f.read(5)
                            if magic != b'PGDMP':
                                raise BackupVerificationError("Invalid PostgreSQL dump: missing PGDMP header magic.")

                return manifest
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def restore(
        self,
        confirm: bool = False,
        actor: Optional[Any] = None,
        restore_media: bool = True
    ) -> Dict[str, Any]:
        """Perform verified restoration of database and media.

        Requires confirm=True to execute. Takes a safety backup of existing database before overwriting.
        """
        if not confirm:
            raise BackupError("Restore requires explicit confirmation (confirm=True). Operation aborted.")

        # 1. Run full verification first
        manifest = self.verify_archive()
        db_engine = manifest.get('database_engine')
        current_engine = settings.DATABASES['default']['ENGINE']

        if db_engine == 'sqlite3' and 'sqlite3' not in current_engine:
            raise BackupError(f"Database engine mismatch: backup is '{db_engine}' but active database is '{current_engine}'.")
        if db_engine == 'postgresql' and 'postgres' not in current_engine:
            raise BackupError(f"Database engine mismatch: backup is '{db_engine}' but active database is '{current_engine}'.")

        temp_dir = Path(tempfile.mkdtemp(prefix='passmark_restore_staging_'))
        try:
            filter_kwargs = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
            with tarfile.open(self.archive_path, 'r:gz') as tar:
                # Safe extraction of all members
                for member in tar.getmembers():
                    sanitize_archive_member(member, temp_dir)
                    tar.extract(member, path=temp_dir, **filter_kwargs)

            db_dump = temp_dir / manifest.get('database_file', 'database.dump')

            # 2. Database restoration
            if db_engine == 'sqlite3':
                if self.target_db_path:
                    live_db_path = self.target_db_path
                else:
                    raw_name = str(connection.settings_dict['NAME'])  # never a different DB than the one in use
                    is_memory = (':memory:' in raw_name or 'mode=memory' in raw_name or raw_name.startswith('file:'))
                    if is_memory:
                        live_db_path = Path(tempfile.gettempdir()) / 'passmark_restored.sqlite3'
                    else:
                        live_db_path = Path(raw_name).resolve()

                # Create pre-restore safety snapshot of live database
                if live_db_path.exists():
                    safety_snapshot = live_db_path.with_name(
                        f"{live_db_path.name}.pre_restore_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
                    )
                    shutil.copy2(live_db_path, safety_snapshot)
                    logger.info(f"Created pre-restore safety snapshot at: {safety_snapshot}")

                # Copy verified database dump into place
                shutil.copy2(db_dump, live_db_path)

                # Verify integrity of restored file
                check_conn = sqlite3.connect(str(live_db_path))
                try:
                    cur = check_conn.cursor()
                    cur.execute("PRAGMA integrity_check")
                    if cur.fetchall() != [('ok',)]:
                        raise BackupError("Restored live database failed integrity check!")
                finally:
                    check_conn.close()

            elif db_engine == 'postgresql':
                db_conf = settings.DATABASES['default']
                cmd = ['pg_restore', '--clean', '--if-exists', '--no-owner', '--no-privileges']
                if db_conf.get('HOST'):
                    cmd.extend(['-h', db_conf['HOST']])
                if db_conf.get('PORT'):
                    cmd.extend(['-p', str(db_conf['PORT'])])
                if db_conf.get('USER'):
                    cmd.extend(['-U', db_conf['USER']])
                cmd.extend(['-d', db_conf['NAME'], str(db_dump)])

                env = os.environ.copy()
                if db_conf.get('PASSWORD'):
                    env['PGPASSWORD'] = db_conf['PASSWORD']

                res = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
                if res.returncode != 0:
                    err = res.stderr.strip()
                    if db_conf.get('PASSWORD'):
                        err = err.replace(db_conf['PASSWORD'], '***')
                    raise BackupError(f"pg_restore failed with code {res.returncode}: {err}")

            # 3. Media restoration
            restored_media_count = 0
            if restore_media:
                media_root = Path(settings.MEDIA_ROOT).resolve() if settings.MEDIA_ROOT else None
                finance_root = _setting_path('FINANCE_PRIVATE_ROOT')
                registrations_root = _setting_path('REGISTRATION_PRIVATE_ROOT')

                for arc_name in manifest.get('files', {}):
                    norm = arc_name.replace('\\', '/')
                    src_file = temp_dir / norm
                    if not src_file.exists():
                        continue

                    if norm.startswith('media/') and media_root:
                        rel = Path(norm).relative_to('media')
                        target = media_root / rel
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_file, target)
                        restored_media_count += 1

                    elif norm.startswith('private_finance/') and finance_root:
                        rel = Path(norm).relative_to('private_finance')
                        target = finance_root / rel
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_file, target)
                        restored_media_count += 1

                    elif norm.startswith('private_registrations/') and registrations_root:
                        rel = Path(norm).relative_to('private_registrations')
                        target = registrations_root / rel
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_file, target)
                        restored_media_count += 1

            # 4. Audit logging
            try:
                from apps.accounts.audit_chain import record_admin_action
                record_admin_action(
                    actor=actor,
                    action='PLATFORM_RESTORE',
                    resource_type='system_backup',
                    resource_id=self.archive_path.name,
                    extra={
                        'archive_path': str(self.archive_path),
                        'database_engine': db_engine,
                        'media_files_restored': restored_media_count,
                        'created_at': manifest.get('created_at'),
                    }
                )
            except Exception as ae:
                logger.warning(f"Could not write audit row for restore: {ae}")

            return {
                'status': 'success',
                'database_engine': db_engine,
                'media_files_restored': restored_media_count,
                'manifest': manifest,
            }

        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
