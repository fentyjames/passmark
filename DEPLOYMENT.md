# PassMark Online — Deployment Guide

This guide covers deploying **PassMark Online** (`passmark.online`) in cloud production, running the containerized Docker Compose stack, configuring payment gateways & webhooks, managing backups, and running local development.

---

## 1. Cloud Production Deployment (`config.settings.production`)

### Required Services
- **Python 3.12+** application server (`gunicorn` / `daphne` ASGI workers)
- **PostgreSQL 16+** (`DATABASE_URL`)
- **Redis 7+** (`REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`)
- **Celery Worker & Beat** (async past-paper OCR/extraction, email/SMS dispatch, scheduled backups & KPI rollups)
- **Nginx / Reverse Proxy with TLS** (terminates HTTPS, serves `/static/` from `staticfiles/`, forwards `X-Forwarded-Proto: https`)

### Environment Configuration (`.env`)
Copy `.env.example` to `.env` and set production values:

```ini
DJANGO_SETTINGS_MODULE=config.settings.production
DEBUG=False
SECRET_KEY=<long-cryptographic-random-secret>
CONFIG_ENCRYPTION_KEY=<fernet-key-for-encrypted-gateway-and-platform-secrets>

PASSMARK_DOMAIN=passmark.online
PASSMARK_PUBLIC_BASE_URL=https://passmark.online
ALLOWED_HOSTS=passmark.online,www.passmark.online
CSRF_TRUSTED_ORIGINS=https://passmark.online,https://www.passmark.online

DATABASE_URL=postgres://passmark:<strong-db-password>@db-host:5432/passmark_db
REDIS_URL=redis://redis-host:6379/0
CELERY_BROKER_URL=redis://redis-host:6379/1
CELERY_RESULT_BACKEND=redis://redis-host:6379/2
```

Generate a fresh Fernet key for `CONFIG_ENCRYPTION_KEY`:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### Release & Preflight Steps

```bash
pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput
python manage.py check --deploy
```

### Payment Gateways & Webhook Registration
Configure credentials either via environment variables (`PASSMARK_<PROVIDER>_<SANDBOX|LIVE>_<FIELD>` in `.env`) or through the encrypted superadmin console at `/admin-tools/billing/gateways/`:

| Gateway | Markets & Currencies | Webhook Endpoint (`mode` = `sandbox` or `live`) |
|---------|----------------------|-------------------------------------------------|
| **Monime** | Sierra Leone (`SLE`, `USD` — Orange Money, Afrimoney, cards) | `https://passmark.online/api/v1/billing/webhooks/monime/<mode>/` |
| **Paystack** | Nigeria (`NGN`), Ghana (`GHS`), `USD` | `https://passmark.online/api/v1/billing/webhooks/paystack/<mode>/` |
| **Flutterwave** | West Africa (`NGN`, `GHS`, `SLE`, `USD`) | `https://passmark.online/api/v1/billing/webhooks/flutterwave/<mode>/` |
| **Stripe** | International (`USD`, `GBP`, `EUR`) | `https://passmark.online/api/v1/billing/webhooks/stripe/<mode>/` |
| **PayPal** | International (`USD`, `GBP`, `EUR`) | `https://passmark.online/api/v1/billing/webhooks/paypal/<mode>/` |
| **Manual Mobile Money / Bank** | Orange Money (`*144#`), Afrimoney (`*161#`), Bank Transfer | Verified by finance/admin staff at `/admin-tools/billing/` |

Use the **Test Connection** action on `/admin-tools/billing/gateways/` before toggling a gateway live.

---

## 2. Containerized Stack (`docker-compose.yml`)

| Service | Image / Build | Role |
|---------|---------------|------|
| `web` | build `.` (`Dockerfile`) | Django ASGI (`gunicorn` + `uvicorn` worker) |
| `celery` | build `.` | Background tasks (paper ingestion, notifications, backups) |
| `postgres` | `postgres:16-alpine` | Primary database (`passmark_db`) |
| `redis` | `redis:7-alpine` | Cache, session/rate-limit store, Celery broker |
| `ollama` | `ollama/ollama` | Optional local LLM inference for ExamBank AI drafting/review (`--profile ai`) |
| `nginx` | `nginx:alpine` | Reverse proxy + static/media (`--profile proxy`, `nginx/cloud.conf`) |
| `prometheus` / `grafana` | Monitoring stack | Metrics scraping (`/metrics`) + **PassMark Overview** dashboard (`--profile monitoring`) |

```bash
cp .env.example .env
docker compose up -d
# Optional profiles:
docker compose --profile proxy --profile monitoring up -d
```

`entrypoint.sh` waits for PostgreSQL, runs `migrate`, creates the initial superadmin account (`DJANGO_SUPERUSER_EMAIL` / `DJANGO_SUPERUSER_PASSWORD`), and starts the ASGI server.

---

## 3. Upgrading Legacy Databases

When upgrading an older database that still holds tables from retired LMS modules, preserve all users, organizations, and `ExamQuestion` / `ExamPaper` data, run migrations, and prune orphaned legacy tables:

```bash
python manage.py migrate
python manage.py passmark_prune_legacy_tables          # dry-run table list
python manage.py passmark_prune_legacy_tables --confirm # drop retired legacy tables
```

---

## 4. Backups, Audit Integrity & Secret Rotation

- **Checksum-verified platform backups (`docs/backup_restore.md`):**
  ```bash
  python manage.py backup_platform --keep 7
  python manage.py restore_platform backups/passmark_backup_<timestamp>_<engine>.tar.gz --verify-only
  ```
  Archives store `database.dump`, `media/`, private payment/registration evidence (`private_media/`), and SHA-256 `manifest.json`. Always store `.env` (`SECRET_KEY` and `CONFIG_ENCRYPTION_KEY`) separately off-server.
- **Audit chain check:**
  ```bash
  python manage.py verify_audit_chain
  ```
- **Zero-downtime `CONFIG_ENCRYPTION_KEY` rotation:**
  1. Set `CONFIG_ENCRYPTION_KEY=<new_key>,<old_key>` and restart.
  2. Run `python manage.py reencrypt_config_secrets`.
  3. Remove `<old_key>` and restart.

---

## 5. Local Development & CI

```powershell
# Windows PowerShell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env

python manage.py migrate
python seed_role_accounts.py
python manage.py runserver
```

- **CI (`.github/workflows/ci.yml`):** Installs dependencies, runs `manage.py check`, `manage.py makemigrations --check --dry-run`, and executes the full `pytest` suite (`1,217` tests on `config.settings.development`).
- **Health endpoint:** `GET /api/v1/health/`
