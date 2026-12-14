# ClamAV Upload Scanning (Design)

**Audited against:** `main` @ `5d5148b` (2026-10-20, after student dashboard Slice 3).

**Approved choices (brainstorm, 2026-10-20):**
- **Fail closed.** If the scanner is unreachable or its signatures are too old, uploads are rejected until it's fixed.
- **Scan everything.** Every user upload is scanned, through every path and from every role.
- **Hook point: Django's upload handlers.** Not a middleware (it would miss PUT/PATCH), and not per-field validators (they'd miss hand-written views and future fields).

## 1. Goal

No file containing known malware is ever stored in `MEDIA_ROOT` or served to anyone. This holds on an offline LAN server, where ClamAV signatures can't update themselves. Dev and CI keep working with no ClamAV installed.

Success means all of the following:
- The EICAR test file is rejected on every upload path: DRF POST, DRF PATCH/PUT, plain Django views and the Django admin. Nothing is written to storage.
- A clean upload behaves exactly as before.
- A scanner outage gives a clear 503, never a 500, and never a silently stored, unscanned file.
- An admin can see the scanner's state and signature age without a shell.

## 2. What exists today

- `apps/chat/services.py::validate_upload` has a documented "malware-scanning seam" comment. It only checks the extension allowlist and per-role size. No scanning happens anywhere in the codebase.
- **Upload paths:**
  - hand-written views reading `request.FILES`: `apps/chat/views.py`, `apps/library/views.py`, `apps/labs/views.py`, `apps/presentations/views.py` and `ai_tutor/views.py`;
  - DRF `ModelSerializer` file fields for assignment submissions, lesson media (`video_file`, `audio_file`, `pdf_file`, `epub_file`, `doc_file`, `slides_file`, `attachment`), `User.avatar`, `User.id_document`, `Organization.logo`, course posters/thumbnails/covers, quiz question images and presentation assets;
  - the Django admin.
- **All of them are multipart.** No endpoint uses `FileUploadParser`, raw bodies or base64 file payloads. Every `ContentFile(...)` save in app code is a server-generated file (certificate PDFs, thumbnails, avatar resizes, poster thumbs, seed data).
- **Django vs DRF parsing:** Django parses multipart into `request.FILES` only for POST. DRF's `MultiPartParser` parses PUT/PATCH itself, but builds the files with `request.upload_handlers`, which come from `settings.FILE_UPLOAD_HANDLERS`.
- **Size limits:**
  - `MAX_UPLOAD_SIZE`/`DATA_UPLOAD_MAX_MEMORY_SIZE` are 50 MB;
  - chat attachments go up to 200 MB (admin);
  - lesson video has no app-level limit.
- **Infrastructure:**
  - `docker-compose.local.yml` has no ClamAV service;
  - there's no Python ClamAV client in `requirements.txt`;
  - an admin-only `GET /api/v1/analytics/system_health/` (`AnalyticsViewSet.system_health`) already reports database, AI and storage, and feeds the admin dashboard's "System health" card and sidebar pill;
  - `AuditLog.action` is a free-text `CharField(max_length=50)`.

## 3. Scope

**In scope:**
- New `apps/core/scanning.py`: the scanner client, backends, verdicts, and the signature-age check.
- New `apps/core/upload_handlers.py`: scanning subclasses of Django's two default upload handlers, and the `UploadRejected` exception.
- New `apps/core/middleware.py`: `UploadRejectedMiddleware` for non-DRF responses.
- Settings in `config/settings/base.py`, `development.py` and `local_server.py` (§7).
- Scanner status in the existing `system_health` endpoint (§6.1), a dashboard banner in `templates/dashboard/_dash_admin.html` (§6.2), and `manage.py scanner_status`.
- `manage.py scan_media [--dry-run]`, which reports on existing files only (§6.3).
- A `clamav` service in `docker-compose.local.yml` plus config, and `docs/clamav.md` (§8).
- A one-line docstring update on `apps/chat/services.py::validate_upload`: the seam is now filled centrally.
- New i18n strings, with catalogs regenerated.

**Out of scope:**
- Scanning server-generated files.
- "Accept and scan later" modes, a quarantine store, or keeping copies of infected files.
- Archive-content policy beyond ClamAV defaults.
- Any hosted or cloud scanner.
- Fixing `config/settings/production.py` (separately tracked).
- Changes to existing per-feature size limits.

## 4. Scanner: `apps/core/scanning.py`

### 4.1 Verdicts

```python
@dataclass(frozen=True)
class Verdict:
    status: str            # 'clean' | 'infected' | 'unavailable'
    signature: str = ''    # set when infected, e.g. 'Eicar-Test-Signature'
    reason: str = ''       # set when unavailable, short and safe to log (no file content)
```

### 4.2 Interface

```python
def scan_file(django_file) -> Verdict      # reads the file from position 0, restores the position
def scanner_status() -> dict               # see §6.1; cached
def get_backend() -> ScanBackend           # from settings.UPLOAD_SCAN_BACKEND
```

### 4.3 Backends (`UPLOAD_SCAN_BACKEND`)

**`'clamd'`** speaks the clamd protocol over TCP (`UPLOAD_SCAN_CLAMD_HOST`/`PORT`) or a Unix socket (`UPLOAD_SCAN_CLAMD_SOCKET`; it wins if set), with no third-party dependency.
- **Scan:** send `zINSTREAM\0`, then chunks of ≤ 64 KiB, each prefixed by a 4-byte big-endian length, then a zero-length chunk. Read the reply up to `\0`:
  - `stream: OK` → clean;
  - `stream: <SIG> FOUND` → infected(`<SIG>`);
  - anything else (including `INSTREAM size limit exceeded. ERROR`) → unavailable(`'clamd error'`).
- **Version:** send `zVERSION\0` and parse the reply `ClamAV <ver>/<dbver>/<db date>`, e.g. `ClamAV 1.3.1/27432/Mon Oct 19 08:24:01 2026`. The date is read with `datetime.strptime(..., '%a %b %d %H:%M:%S %Y')`, treated as UTC. A reply without a date means the age is unknown.
- **Failures:**
  - connection refused, timeout (`UPLOAD_SCAN_TIMEOUT_SECONDS`, default 60), `OSError` → unavailable(`'unreachable'` / `'timeout'`);
  - signature age > `UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS` (default 30) → `scan_file` returns unavailable(`'signatures outdated'`) **without scanning**;
  - unknown age → scanning proceeds, and status reports `signatures_age_days: null`.
- **Caching:** the version/age check is cached in the Django cache for 300 s under `upload_scan:version`. Errors are cached for only 30 s, so a restored clamd is picked up quickly.

**`'disabled'`** always returns clean. On first use per process it logs `logger.warning('Upload scanning is DISABLED (UPLOAD_SCAN_BACKEND=disabled)')`. `scanner_status()` reports `state: 'disabled'`.

**`'eicar'`** is the test backend:
- infected(`'Eicar-Test-Signature'`) if the file contains the standard 68-byte EICAR string;
- unavailable(`'test outage'`) when `settings.UPLOAD_SCAN_TEST_OUTAGE` is truthy;
- clean otherwise.

It never touches the network.

## 5. Upload handlers: `apps/core/upload_handlers.py`

```python
class UploadRejected(APIException):            # rest_framework.exceptions.APIException
    # status_code 400 (infected) or 503 (unavailable); detail is translated text
    def __init__(self, verdict, filename): ...

class ScanningMemoryFileUploadHandler(MemoryFileUploadHandler): ...
class ScanningTemporaryFileUploadHandler(TemporaryFileUploadHandler): ...
```

**How the handlers work:**
- Each `file_complete(file_size)` calls `super().file_complete(file_size)`.
- If that returns a file, they call `scan_file(file)`.
- If the verdict is clean, they return the file unchanged.
- Otherwise they close the file (the temporary file is deleted), record the block (§5.2), and raise `UploadRejected`.

`settings.FILE_UPLOAD_HANDLERS` is replaced with the two scanning handlers, in Django's default order.

**Every upload is covered.** Django's `MultiPartParser` (POST forms, admin, `request.FILES` in plain views) and DRF's `MultiPartParser` (POST/PUT/PATCH) both build files through these handlers.

### 5.1 Error responses

| Verdict | HTTP | `detail` (translated) |
|---|---|---|
| infected | 400 | `"%(name)s" was blocked because it contains malware (%(signature)s).` |
| unavailable | 503 | `File scanning is unavailable, so uploads are paused. Please try again later.` |

- **DRF views:** `UploadRejected` propagates out of `request.data`/`request.FILES`, and `utils.exceptions.custom_exception_handler` formats it as `{detail, status_code, error_type}`. `error_type` is `'UploadBlocked'` (400) or `'ScanUnavailable'` (503). The handler gains these two branches.
- **Non-DRF views and the admin:** `apps.core.middleware.UploadRejectedMiddleware.process_exception` catches `UploadRejected`.
  - It returns a `JsonResponse` of the same shape when the path starts with `/api/`.
  - Otherwise it returns a plain `HttpResponse` with the same text, status and `content_type='text/plain; charset=utf-8'`.
  - It goes into `MIDDLEWARE` directly **before** `CsrfViewMiddleware`. Its `process_view` pre-parses multipart POSTs for views that are not `csrf_exempt`. Otherwise `CsrfViewMiddleware.process_view` would be first to read `request.POST`, and a rejection raised there skips every `process_exception` and becomes a 500.
  - DRF views are `csrf_exempt`, so they're left to parse inside the view, where DRF has already authenticated the JWT user and formats the error itself.
  - `request.user` is set by `AuthenticationMiddleware.__call__` before any `process_view` runs.
- `filename` in messages is the client-supplied basename, truncated to 100 characters. The **file content is never echoed or logged.**

### 5.2 Audit and logging

- **Infected:** one `AuditLog` row with `action='UPLOAD_BLOCKED'`, `resource_type='upload'`, `path` set to the request path, `method` set to the request method, `status_code=400`, `user` set to the uploader (or NULL), and `request_data` (the existing JSON field) set to `{'filename': <basename, ≤100 chars>, 'signature': <sig>, 'size': <bytes>}`. The upload handler holds `self.request`, so it writes the row itself. `logger.warning('Upload blocked: %s (%s)', signature, path)`.
- **Unavailable:** no audit row. `logger.error('Upload scanning unavailable: %s', reason)`, throttled to once per 60 s per process.

## 6. Admin visibility and existing files

### 6.1 Scanner status in `GET /api/v1/analytics/system_health/` (admin-only, existing)

*Amended while planning (2026-10-20):* this replaces the separate `/api/v1/system/scanner-status/` endpoint. `system_health` already feeds the admin dashboard's health card and the sidebar pill, so one endpoint gives the banner, the card and the pill without duplicating health logic. The permission stays as it is (`IsAdminOrAbove`).

Two additions to its response:
- a `services` entry `{'key': 'scanner', 'label': 'Virus scanner' (translated), 'ok': state in ('ok', 'stale_warning')}`, omitted when the backend is `disabled`;
- a top-level `scanner` object:

```json
{"backend": "clamd", "state": "ok", "version": "ClamAV 1.3.1", "signatures_date": "2026-10-19T08:24:01",
 "signatures_age_days": 1, "max_signature_age_days": 30, "warn_signature_age_days": 7, "reason": ""}
```

`state` is one of:
- `ok`;
- `stale_warning` (age > `UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS`, default 7; uploads still work);
- `outdated` (age > max; uploads blocked);
- `unavailable` (clamd unreachable or erroring; uploads blocked);
- `disabled`.

No PII and no paths beyond these fields.

`manage.py scanner_status` prints the same dict and exits 1 when `state` is `outdated` or `unavailable`.

### 6.2 Admin dashboard banner

`templates/dashboard/_dash_admin.html` fetches the endpoint once on load. Unless `state` is `ok` or `disabled`, it shows a `role="status"` banner (`role="alert"` for `outdated`/`unavailable`):

| State | Banner text |
|---|---|
| `stale_warning` | "Virus definitions are %(days)s days old. Uploads will pause after %(max)s days. Update them (see docs/clamav.md)." |
| `outdated` | "Virus definitions are out of date, so all uploads are paused. Update them (see docs/clamav.md)." |
| `unavailable` | "The virus scanner isn't responding, so all uploads are paused." |

It uses `--t-*` tokens, has no new colours, and the strings are translated.

### 6.3 `manage.py scan_media [--path SUBDIR] [--dry-run]`

- Walks `MEDIA_ROOT` (optionally a subdirectory) and scans every regular file with `scan_file`.
- Prints one line per infected file (relative path and signature) and a summary: `scanned=N infected=N unavailable=N`.
- **It never deletes, moves or modifies anything.** `--dry-run` only lists what would be scanned.
- It stops with exit code 2 on the first `unavailable` verdict, since there's no point continuing with the scanner down.

## 7. Settings

`base.py` (shared defaults, read with `env`):

```python
UPLOAD_SCAN_BACKEND = env('UPLOAD_SCAN_BACKEND', default='clamd')
UPLOAD_SCAN_CLAMD_HOST = env('UPLOAD_SCAN_CLAMD_HOST', default='127.0.0.1')
UPLOAD_SCAN_CLAMD_PORT = env.int('UPLOAD_SCAN_CLAMD_PORT', default=3310)
UPLOAD_SCAN_CLAMD_SOCKET = env('UPLOAD_SCAN_CLAMD_SOCKET', default='')
UPLOAD_SCAN_TIMEOUT_SECONDS = env.int('UPLOAD_SCAN_TIMEOUT_SECONDS', default=60)
UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS = env.int('UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS', default=30)
UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS = env.int('UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS', default=7)
FILE_UPLOAD_HANDLERS = [
    'apps.core.upload_handlers.ScanningMemoryFileUploadHandler',
    'apps.core.upload_handlers.ScanningTemporaryFileUploadHandler',
]
```

- **`development.py`:** `UPLOAD_SCAN_BACKEND = env('UPLOAD_SCAN_BACKEND', default='disabled')`. Dev and the pytest suite (`pytest.ini` uses `development`) run without ClamAV. Scanning tests opt in with `override_settings(UPLOAD_SCAN_BACKEND='eicar')`.
- **`local_server.py`:** `UPLOAD_SCAN_CLAMD_HOST = env('UPLOAD_SCAN_CLAMD_HOST', default='clamav')`, the compose service name. The backend stays `clamd`, so fail-closed is the real deployment's default.
- **`offline.py`:** inherits base (`clamd`).

## 8. Deployment: `docker-compose.local.yml` and `docs/clamav.md`

- **New `clamav` service:**
  - image `clamav/clamav:stable`;
  - config mounted from `deploy/clamav/clamd.conf`, which sets `TCPSocket 3310`, `StreamMaxLength 256M`, `MaxFileSize 256M`, `MaxScanSize 512M`, `ReadTimeout 120` and `ConcurrentDatabaseReload no`;
  - named volume `clamav-db` at `/var/lib/clamav`;
  - healthcheck `clamdcheck.sh`;
  - on the existing internal network, with **no published ports**.
- `django`, `celery-worker` and `celery-beat` get `UPLOAD_SCAN_CLAMD_HOST=clamav` and `depends_on: clamav` (`condition: service_healthy`).
- **`freshclam`** runs inside the image when there's internet. Offline, the definitions are updated by copying `main.cvd`, `daily.cvd` (or `.cld`) and `bytecode.cvd` into the `clamav-db` volume. `docs/clamav.md` gives the exact `docker cp` commands, how to produce the files on a connected machine (`cvdupdate`), how to check with `manage.py scanner_status`, what the 7- and 30-day thresholds mean, and the memory needs (clamd uses about 1–1.5 GB of RAM with full signatures).

## 9. Testing (TDD; fixtures built inline)

**`tests/test_upload_scanning.py`**, with the clamd client tested against an in-test fake clamd: a `socketserver` on `127.0.0.1:0`, run in a thread, speaking `INSTREAM`/`VERSION`.
- **Verdicts:** clean, infected (signature parsed), the `size limit exceeded` reply and garbage replies → unavailable; connection refused → unavailable(`'unreachable'`); a server that never answers → unavailable(`'timeout'`), using a 1 s timeout in the test.
- **Chunking:** a file larger than one chunk is streamed in ≤ 64 KiB frames, terminated by a zero-length frame, and the file position is restored.
- **VERSION parsing:** a dated reply gives the age; an undated reply gives an unknown age; age > max → `scan_file` is unavailable(`'signatures outdated'`) without sending `INSTREAM`; the cache hit avoids a second `VERSION` call.
- **`disabled` backend:** always clean and logs its warning once.

**Upload-handler tests** (backend `eicar`):
- EICAR is blocked with 400 and `error_type: UploadBlocked` on:
  - (a) a DRF POST (chat attachment upload);
  - (b) a DRF PATCH: multipart `PATCH /api/v1/users/me/` with `avatar` (DRF's default parsers include `MultiPartParser`);
  - (c) a plain (non-DRF) Django view: a minimal test-only view, wired in the test's `urlpatterns` via `@pytest.mark.urls`, that reads `request.FILES`;
  - (d) the Django admin add form for `library.LibraryResource`, as a superuser, falling back to any registered admin model with a `FileField` if that one isn't registered.
- In each case no file appears under `MEDIA_ROOT` (`tmp_path`) and no model row is created or changed.
- A clean file through each of those paths still succeeds.
- `UPLOAD_SCAN_TEST_OUTAGE=True` gives 503 and `error_type: ScanUnavailable` on (a), and nothing is stored.
- **Audit:** one `UPLOAD_BLOCKED` row with filename, signature and size, and no file bytes. Nothing is written for the outage case.
- **Errors:** for a non-`/api/` path the middleware returns `text/plain` with the right status, and for an `/api/` path it returns JSON of the same shape.

**Status and commands:**
- `system_health`: the `scanner` object and services entry for each state (mocked `scanner_status`); no scanner service entry when disabled; teacher/student 403.
- `scanner_status`: exit codes.
- `scan_media`: reports EICAR in a temp `MEDIA_ROOT` without touching it; `--dry-run` scans nothing; exits 2 on unavailable.

**Template:** the admin dashboard contains the banner markup bound to the endpoint (markup assertion).

**Regression:** the existing chat, library, labs, presentations, assignments, lessons and accounts upload tests still pass under `development` (backend `disabled`).

**Gates:**
- i18n catalogs regenerated;
- `makemigrations --check` shows no changes, since this slice adds no models;
- the full suite runs (only the known-flaky `test_content_variants` media test may fail);
- the a11y sweep shows no new admin `/dashboard/` violations;
- RTL sweep and Tailwind verify pass.

## 10. Risks

- **A broken scanner blocks all uploads.** That's fail-closed, as chosen. It's mitigated by the dashboard banner, `scanner_status` and `docs/clamav.md`.
- **Offline signatures go stale.** The 30-day hard limit can pause uploads on a truly air-gapped server. The 7-day warning gives admins three weeks of notice, and both thresholds are env-configurable.
- **Slower large uploads.** A 200 MB video is now streamed to clamd once more, a few seconds on a LAN server. It's acceptable, and `ReadTimeout`/`UPLOAD_SCAN_TIMEOUT_SECONDS` cover it.
- **clamd's memory footprint** (~1–1.5 GB) on small LAN servers. This is documented, and `deploy/setup_local_server.sh` sizing notes get a line.
- **Unscanned historic files.** Files uploaded before this change aren't scanned automatically. `scan_media` reports on them, and an admin decides.
