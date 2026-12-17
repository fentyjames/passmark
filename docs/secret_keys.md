# Secret keys: SECRET_KEY and DATA_SECRET_KEY

PassMark keeps two keys apart, so the key that signs sign-ins can be changed
without breaking anything already stored. Code: `apps/core/keys.py`
(`data_key()`), `config/settings/base.py`, `tests/test_secret_key_split.py`.

| Setting (`.env`) | Signs / protects | Changing it means |
|---|---|---|
| `SECRET_KEY` | sign-in tokens (JWT), Django sessions, signed links (MFA sign-in step, payment return links, password resets) | everyone signs in once more |
| `SECRET_KEY_FALLBACKS` | previous `SECRET_KEY`s, still accepted for sessions and signed links (not for JWTs) | nothing; drop an old key once its links have expired |
| `DATA_SECRET_KEY` | stored data, listed below. Empty = `SECRET_KEY` | stored data becomes unreadable: **don't change it** |
| `AUDIT_CHAIN_SECRET` | the audit-log hash chain (optional). Empty = `DATA_SECRET_KEY` | every audit row fails `verify_audit_chain` |
| `CONFIG_ENCRYPTION_KEY` | System-config and gateway secrets, stock voucher copies (optional). The `DATA_SECRET_KEY`-derived key always decrypts too | rotate with `manage.py reencrypt_config_secrets` (docs/platform_config.md) |

Stored data keyed by `DATA_SECRET_KEY`:
- voucher codes (`ExamAccessCode.code_hash`): printed codes stop working if it changes;
- MFA authenticator secrets and recovery codes: users are locked out of MFA;
- saved secrets (System configuration, VAPID key) and queued SMS bodies;
- guest-trial visitor contacts and tokens, guardian-request digests, device and
  e-mail digests on sign-in records, the guest daily-quota cache;
- backup manifest signatures: `restore_platform` needs the same key;
- the audit chain, unless `AUDIT_CHAIN_SECRET` is set.

## Rotating SECRET_KEY

1. If `DATA_SECRET_KEY` is not in `.env` yet, add it with the **current**
   `SECRET_KEY` value (that is what the stored data was made with).
2. Add the current value to `SECRET_KEY_FALLBACKS` (comma-separated list).
3. Set `SECRET_KEY` to a new random value, 50+ characters, no `$ # , " '`:
   `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
4. Restart the server (`Restart` the "PassMark HTTPS server" task). Everyone signs in
   again; sessions and links made before still work through the fallback.
5. Check: `python manage.py verify_audit_chain`, and a voucher still validates.
6. After a few days (the longest signed link lives 3 days), remove the old key
   from `SECRET_KEY_FALLBACKS` and restart. Until then `check --deploy` warns
   `security.W025` if the old key was weak.

Keep an offline copy of `.env`: backups don't include it (docs/backup_restore.md).

## History

- 2026-12-17: `SECRET_KEY` rotated to a 64-character random key. The previous key
  (41 characters, weak) is kept as `DATA_SECRET_KEY` and, for a few days, as the
  fallback. Moving stored data onto a strong data key would mean new voucher
  stock and MFA re-enrolment; not done.
