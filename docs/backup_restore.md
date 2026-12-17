# Platform Backup and Restore

`apps/core/backup.py` produces a single checksum-verified archive (`passmark_backup_<UTC timestamp>_<engine>.tar.gz`) containing:

| Archive Member | Source |
|----------------|--------|
| `database.dump` | SQLite online backup snapshot, or PostgreSQL `pg_dump -Fc` |
| `media/…` | `MEDIA_ROOT` (institution logos, question diagrams, hero/staff images) |
| `private_finance/…` | Private payment slip evidence (`BILLING_PRIVATE_ROOT` / `FINANCE_PRIVATE_ROOT` under `private_media/`) |
| `private_registrations/…` | `REGISTRATION_PRIVATE_ROOT` (qualification / verification documents) |
| `manifest.json` | Platform metadata (`PassMark Online`), byte size, and SHA-256 digest of every archived member |

> **Important:** `.env` and environment secrets are intentionally excluded from backup archives. Keep an offline copy of your `.env` (`SECRET_KEY`, `DATA_SECRET_KEY` and `CONFIG_ENCRYPTION_KEY`): encrypted gateway credentials require `CONFIG_ENCRYPTION_KEY` (or `DATA_SECRET_KEY`), and voucher codes, MFA and the tamper-evident `AuditLog` hash chain require `DATA_SECRET_KEY` (or `AUDIT_CHAIN_SECRET`). See docs/secret_keys.md.

---

## 1. Creating a Backup

```bash
python manage.py backup_platform                      # writes to BACKUP_DIR (default ./backups)
python manage.py backup_platform --dest /mnt/backups --keep 7
python manage.py backup_platform --no-finance --no-registrations
```

When Celery Beat is running (`apps.core.tasks.nightly_platform_backup_task`), automated backups write to `BACKUP_DIR` and prune older `passmark_backup_*.tar.gz` files beyond `BACKUP_KEEP` (default `7`). Non-backup files in `BACKUP_DIR` are never touched, and pruning only runs after a new archive is verified.

---

## 2. Verifying and Restoring

```bash
# Dry-run integrity & SHA-256 manifest check
python manage.py restore_platform backups/passmark_backup_<timestamp>_<engine>.tar.gz --verify-only

# Execute full database + media restore
python manage.py restore_platform backups/passmark_backup_<timestamp>_<engine>.tar.gz --confirm
```

`restore_platform` validates every SHA-256 digest in `manifest.json`, rejects symlinks and path-traversal entries, snapshots the current database before replacing it, and records a chained `PLATFORM_RESTORE` audit event.

---

## 3. Manifest Signature

The checksums only prove the files match the manifest, so the manifest itself is signed. `backup_platform` adds a `signature` field: an HMAC-SHA256 (`django.utils.crypto.salted_hmac`, salt `passmark.core.backup.manifest`, keyed from `DATA_SECRET_KEY`) over the canonical JSON of every other manifest field. `restore_platform`:

- rejects an archive whose signature doesn't match (edited manifest, or a server with a different `DATA_SECRET_KEY`);
- rejects an unsigned archive unless you pass `--allow-unsigned`;
- requires `database_file` to be a plain top-level name listed in the manifest.

Archives made before signing was added are unsigned. Restore one only if you trust where it came from:

```bash
python manage.py restore_platform backups/<old archive>.tar.gz --verify-only --allow-unsigned
python manage.py restore_platform backups/<old archive>.tar.gz --confirm --allow-unsigned
```

File checksums are still verified with `--allow-unsigned`. Keep the `DATA_SECRET_KEY` that made your backups: a server with another key cannot verify them. (Before the key split, backups were keyed from `SECRET_KEY`; this server's `DATA_SECRET_KEY` is that old value, so they still verify.)
