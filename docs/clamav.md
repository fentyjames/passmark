# Upload virus scanning (ClamAV)

Every file a user uploads (chat, assignments, library, lesson media, labs, presentations, AI-tutor documents, avatars, logos, posters, quiz images, ID documents) is scanned by **ClamAV** before Django stores it.

The check happens in `apps/core/upload_handlers.py`. Design: `docs/superpowers/specs/2026-10-20-clamav-upload-scanning-design.md`.

**It fails closed:**
- an infected file is rejected with **400** and recorded in the audit log as `UPLOAD_BLOCKED` (filename, signature and size only, never the content);
- if the scanner is unreachable, or its virus definitions are older than `UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS`, **every upload is rejected with 503** until it's fixed. Nothing else on the site is affected.

## Settings (env)

| Setting | Default | Meaning |
|---|---|---|
| `UPLOAD_SCAN_BACKEND` | `clamd` (`disabled` under `config.settings.development`) | `clamd`, `disabled` (dev/CI: uploads are NOT scanned), or `eicar` (tests only) |
| `UPLOAD_SCAN_CLAMD_HOST` / `UPLOAD_SCAN_CLAMD_PORT` | `clamav` on the LAN server / `3310` | clamd over TCP |
| `UPLOAD_SCAN_CLAMD_SOCKET` | empty | clamd Unix socket (wins over host/port) |
| `UPLOAD_SCAN_TIMEOUT_SECONDS` | `60` | per-scan network timeout |
| `UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS` | `7` | the admin dashboard warns after this many days |
| `UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS` | `30` | **uploads pause** after this many days |

## Turning scanning on or off: Security settings

Super admins can turn scanning on or off at **`/admin-tools/security/`** (sidebar: *Admin tools → Security settings*). The page shows the scanner address, the ClamAV version and how old the virus definitions are, and has a **Test connection** button.

- The choice is stored as the `SystemConfig` row `security.upload_scanning` (`{"enabled": true|false}`). It **overrides** `UPLOAD_SCAN_BACKEND` (`on` → `clamd`, `off` → `disabled`). With no row, the env setting applies. `UPLOAD_SCAN_BACKEND=eicar` (tests) is never overridden.
- Each process caches the choice for 15 seconds (`apps/core/scanning.py`, `_stored_choice`).
- Every change is written to the hash-chained audit log as `UPLOAD_SCANNING_ENABLED` / `UPLOAD_SCANNING_DISABLED`, with the backend before and after.
- **Only super admins** can change it: `PUT /api/v1/security/upload-scanning/` and `POST /api/v1/security/upload-scanning/test/` use `IsSuperAdmin`. The generic `/api/v1/system-config/` endpoint (open to admins) hides and refuses every `security.*` key, and Django admin shows those rows read-only.
- Turning scanning **on while ClamAV is unreachable is allowed**, after a warning. It fails closed: uploads are refused (503) until the scanner answers. Turning it **off** asks for confirmation; Cancel is focused, so pressing Enter keeps scanning on.
- The scanner address (`UPLOAD_SCAN_CLAMD_*`) can only be set through env, not from the page. A page that made the server connect to any host:port would be a server-side request forgery risk.

## Running it

`docker-compose.local.yml` starts a `clamav` service (`clamav/clamav:stable`) on the internal network only; no port is published.
- Its config is `deploy/clamav/clamd.conf`. The stream/file limits are 512 MB, which covers nginx's 500 MB `client_max_body_size` for Django. If you raise that nginx limit, raise `StreamMaxLength`/`MaxFileSize` with it, or larger uploads will be refused as "scanning unavailable".
- Signatures live in the `clamav_db` volume.
- clamd runs as the image's unprivileged `clamav` user (`User clamav` in the config), not root.
- **Memory:** clamd needs about **1–1.5 GB of RAM** with full signatures. Size the LAN server for it.
- On first start, clamd loads the signatures, which takes a few minutes. Uploads return 503 until it's ready; the rest of the site works.

On a Windows machine running the app directly (`deploy/serve-lan-https.ps1`), the script starts ClamAV in Docker for you, and Security settings can have a **Start** button for it. See docs/service_control.md.

Check it:

```bash
docker compose -f docker-compose.local.yml exec django python manage.py scanner_status
```

This prints the version, the signature date and age, and `state`: `ok`, `stale_warning`, `outdated`, `unavailable` or `disabled`. It exits 1 when uploads are paused. Admins also see the state in **System health** on `/dashboard/`, and a warning banner from day 7.

## Updating virus definitions

**With internet:** `freshclam` inside the container updates the definitions automatically.

**Offline (the usual LAN case):** update at least every few weeks; uploads pause at 30 days.

1. On any internet-connected machine with Python:

   ```bash
   pip install cvdupdate
   cvd update            # downloads main.cvd, daily.cvd, bytecode.cvd into ~/.cvdupdate/database
   ```

2. Copy those three files to a USB stick, then onto the LAN server, and into the volume:

   ```bash
   docker cp main.cvd     $(docker compose -f docker-compose.local.yml ps -q clamav):/var/lib/clamav/
   docker cp daily.cvd    $(docker compose -f docker-compose.local.yml ps -q clamav):/var/lib/clamav/
   docker cp bytecode.cvd $(docker compose -f docker-compose.local.yml ps -q clamav):/var/lib/clamav/
   docker compose -f docker-compose.local.yml restart clamav
   ```

3. After about a minute, confirm with `manage.py scanner_status` that the signature age is back near 0.

## Files uploaded before scanning existed

```bash
docker compose -f docker-compose.local.yml exec django python manage.py scan_media            # whole MEDIA_ROOT
docker compose -f docker-compose.local.yml exec django python manage.py scan_media --path chat_attachments
docker compose -f docker-compose.local.yml exec django python manage.py scan_media --dry-run  # list only
```

`scan_media` **only reports** (`path: signature` lines and a summary). It never deletes or moves anything; an admin decides. It stops with exit code 2 if the scanner becomes unavailable.

## `deploy/serve-lan-https.ps1` (Windows LAN serving)

That script runs Django with `config.settings.development` (env default: scanning `disabled`), so scanning depends on the **Security settings** switch, which overrides env. With scanning on, the script starts the `passmark-clamav` container (`manage.py services start --wait`, see docs/service_control.md) and waits for clamd on `127.0.0.1:3310` before daphne starts. It prints `Upload scanning: on (ClamAV)` or `OFF`. Admins also see "Upload virus scanning is turned off on this server" on `/dashboard/` while it is off.

With `-Hardened` it runs `config.settings.lan_https` instead, where the env default is `clamd` (scanning on). If another project's ClamAV already answers on `127.0.0.1:3310`, start with `-NoServices` to use it rather than a second container; `install-autostart.ps1` does that by itself.

To start it at every sign-in, run `deploy\install-autostart.ps1 -Hardened` once.

## Development and tests

- Dev machines and CI have no ClamAV: `config.settings.development` sets `UPLOAD_SCAN_BACKEND=disabled`, and the server logs `Upload scanning is DISABLED` once.
- Tests that exercise scanning use `override_settings(UPLOAD_SCAN_BACKEND='eicar')`. That backend flags the standard EICAR test string with no network access.
- `tests/test_upload_scanning.py` also runs a fake clamd to test the real client.
