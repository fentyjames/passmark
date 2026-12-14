# Admin Console Slice 1 — Certificates & Courses Management — Design

**Status:** approved (brainstorm 2026-09-11)
**Base:** `feat/ui-slice-2-buttons-forms` @ `cbabd70` · **Branch:** `feat/admin-console-certificates-courses`
**Integration target:** `main` (depends on `.al-btn`/`.al-field` primitives from UI Slice 2 and the
`AuditLog` patterns established in the MFA slice — neither is on `main` yet at time of writing).
**Parent request:** "Enhance the PassMark Online SuperAdmin/Admin dashboard with a complete
platform-management and analytics view" — decomposed into two slices (see §2).

---

## 1. Goal

Give Admin/SuperAdmin a dedicated place to manage **certificates** (view, preview, download,
verify, revoke with a reason) and **courses** (view, see enrollment counts, enable/disable) —
the two bullets of the parent request that are genuine CRUD-style management surfaces, as
opposed to read-only reporting.

## 2. Scope

This is **Slice 1 of 2**. The parent request's other bullets — platform statistics, course/
instructor analytics, recent activity, and management shortcuts — are **Slice 2**, a separate
design/plan that will read from and link to this slice's endpoints and pages once they exist.
Splitting was chosen (over one combined spec) because the two halves are naturally sequential:
Slice 2's dashboard needs real "total disabled courses" / "total revoked certificates" numbers
and real pages to link its shortcuts to, both of which this slice produces.

**In:**

- Two new server-rendered pages: `/admin-tools/certificates/`, `/admin-tools/courses/`.
- Certificates: list/filter/search/paginate, preview (inline PDF), download, revoke (reason
  required, audited), link out to the existing public verification page. CSV export.
- Courses: list/filter/search/paginate with per-course active-enrollment counts, enable
  (publish) / disable (archive) with confirmation, audited. CSV export.
- A small shared CSV-streaming utility (`utils/csv_export.py`) — no prior art exists in this
  codebase, so this is new, reusable by both new export endpoints.
- Explicit `AuditLog` rows written inside `revoke`, `publish`, and `archive` (not relying
  solely on the request middleware, which frequently can't attribute the JWT user — see
  CLAUDE.md §8 and the accounts survey below).
- `tests/test_admin_console.py` (new) + `admin_console_verify.py` (new, repo-root smoke script,
  matching the project's live-server verifier convention).

**Out (explicitly not this slice):**

- Platform statistics, course/instructor analytics aggregates, recent-activity feed,
  management shortcuts hub — all Slice 2.
- Certificate reissue in the admin UI (only revoke was asked for; reissue already exists via
  the API and isn't being surfaced here — avoids scope creep).
- Any change to who can call the existing `revoke`/`publish`/`archive`/`unpublish` endpoints —
  their permissions (teacher-or-above / `CanManageCourse`) are unchanged. Admin already
  qualifies for all of them; tightening them to admin-only would be an unrelated behavior
  change to existing teacher self-service workflows.
- Dedicated admin Students/Instructors/Settings pages — per your answer, their "management
  shortcut" targets (Slice 2) link to existing surfaces (Django `/admin/`, the existing
  `UserViewSet` filtered by role) instead.
- `CourseReview.is_approved` moderation UI (no admin action exists for it today; out of scope,
  not mentioned in the parent request).
- Any Tailwind utility or `tailwind.css` rebuild — every visual element reuses existing
  `.al-btn*`, `.al-field*`, `.smart-table`/`.al-table-cards`, `--t-*` tokens, and
  `partials/page_header.html`.
- Organization-level (multi-tenant) data isolation — see §11. A real, pre-existing,
  platform-wide gap; not introduced by, and not fixed by, this slice.

## 3. Global constraints

- Server-rendered Django + Alpine + `fetch()`, no SPA/framework change.
- New pages follow the existing `/admin-tools/` convention: a `page()` lambda route in
  `config/urls.py`, `{% extends "base.html" %}`, no server-side page gate (matches every
  other page in this app — access control lives entirely at the `/api/v1/...` permission
  layer, and unauthorized visitors see a denied/empty state, same pattern as
  `demo_accounts.html`'s `denied` flag).
- No privileged fields accepted from request bodies; no PII/secrets in logs, AI prompts, or
  client JS (unaffected by this slice — no PII surfaces are touched beyond what's already
  serialized today).
- All strings wrapped (`{% trans %}` / `gettext()` / JS i18n catalog); logical properties for
  RTL; catalogs regenerated + committed if new strings are added (they are).
- Accessibility: real `<label for>` on every control, `aria-required`/`*` marker on the
  required revoke-reason field, no `focus:outline-none`, 44px touch targets, the new
  `<dialog>` is keyboard-operable and focus-trapped, `aria-current`/`aria-label` on
  pagination controls.
- UUID PKs, `settings.AUTH_USER_MODEL`, no direct `User` import outside `apps.accounts`.
- Dev + CI stay green on SQLite + LocMem + no AuditLog/RateLimit middleware in `development`
  (tests must not assume that middleware runs — the explicit `AuditLog.objects.create()` calls
  inside the views are what tests assert against, independent of `AuditLogMiddleware`).
- Commit trailer on every commit:
  `Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>` +
  `Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj`.
- Never stage the `docker-jitsi-meet` submodule or the unrelated uncommitted labs WIP present
  in the working tree at branch-creation time (`apps/labs/models.py`, `apps/labs/services.py`,
  `tests/test_labs_versions.py`, `apps/labs/migrations/0007_alter_notebookversion_created_at.py`)
  — not part of this task; stage only files this slice creates or intentionally modifies.

## 4. Prior art this slice builds on (from the codebase survey)

- `apps/certificates/models.py` — `Certificate`: `is_revoked`, `revoked_at`, `revoked_reason`
  (already exist, just under-enforced), `is_valid` property, `verification_code`.
- `apps/certificates/views.py` — `CertificateViewSet` (`ReadOnlyModelViewSet`,
  `IsActiveUser` + teacher-or-above-sees-all queryset scoping): `revoke`, `download`,
  `public_verify` actions, `filterset_fields=['course','is_revoked']`, existing search.
- `apps/courses/models.py` — `Course.status` (`draft`/`published`/`archived`, no separate
  boolean), `Course.enrollment_count` property (active enrollments; **cannot** be reused as an
  annotation alias — it's a data-descriptor `@property`, so `queryset.annotate(enrollment_count=...)`
  would collide with it at `setattr` time).
- `apps/courses/views.py` — `CourseViewSet.publish`/`archive`/`unpublish` actions, gated
  `CanManageCourse` (course instructor or admin).
- `apps/accounts/models.py` — `AuditLog` model + `apps/accounts/permissions.py` —
  `IsAdminOrAbove` (new endpoints in this slice use this, not the shared teacher-or-above
  permissions the existing actions keep).
- `templates/admin_tools/demo_accounts.html` — page structure, denied-state pattern, table
  styling (`.smart-table`) to follow for the two new pages.
- `templates/dashboard/_dash_auditor.html` / `static/js/dashboard/audit.js` — `.al-table-cards`
  responsive table pattern and the DRF list-pagination consumption pattern.
- `templates/teach/courses.html` — the `confirm()` + i18n-template-string pattern reused for
  course enable/disable.
- `templates/partials/page_header.html`, `templates/partials/form_field.html` — reused as-is.
- No CSV export or reason-requiring confirm dialog exists anywhere in the codebase — both are
  new, minimal, and scoped to this slice (see §6, §7).

## 5. Pages & routing

```
config/urls.py
    path('admin-tools/certificates/', page('admin_tools/certificates.html'), name='admin-certificates'),
    path('admin-tools/courses/',      page('admin_tools/courses.html'),      name='admin-courses'),
```

Both templates extend `base.html`, open with
`{% include "partials/page_header.html" with title=... description=... %}`, and pick up the
`workspace()` "admin" sidebar tint automatically (path prefix match already exists in
`apps/core/context_processors.py`, no changes needed). Each defines one Alpine root component
inline (`certificatesAdminPage()`, `coursesAdminPage()`), matching `demo_accounts.html`.

**Pagination:** both pages consume the existing `StandardPagination` shape
(`{count, next, previous, page, pages, page_size, results}`) with a simple client-rendered
Prev/Next + "Page {page} of {pages}" control — no new pagination backend, no numbered-page-jump
UI (YAGNI; DRF already gives us everything a Prev/Next control needs).

**Denied state:** `demoAccountsPage()`'s existing pattern collapses 401 and 403 into the same
`denied` flag (confirmed, `templates/admin_tools/demo_accounts.html:138`) — for a not-logged-in
visitor, a redirect is friendlier than an access-denied message. This slice differentiates:
on page `init()`, check `Auth.isLoggedIn()` first (the same guard `base.html:2208` already
uses) and redirect to `/login/` immediately if false, *before* ever calling the API; only an
authenticated-but-insufficient-role 403 from the list endpoint flips the `denied` flag and
shows the access-denied message.

## 6. Certificates admin page

### 6.1 List / filter / search

- `GET /api/v1/certificates/` (existing route, unchanged permission) — extend the current
  `filterset_fields = ['course', 'is_revoked']` into a `CertificateFilter(django_filters.FilterSet)`
  adding an `issue_date` range **and** a server-side `status` filter:
  ```python
  class CertificateFilter(django_filters.FilterSet):
      # issue_date is a DateTimeField (confirmed: apps/certificates/models.py:48). A plain
      # gte/lte against a date-only value truncates to midnight and silently excludes
      # same-day certificates issued later than 00:00 — use the __date lookup transform.
      issued_after = django_filters.DateFilter(field_name='issue_date', lookup_expr='date__gte')
      issued_before = django_filters.DateFilter(field_name='issue_date', lookup_expr='date__lte')
      status = django_filters.CharFilter(method='filter_status')

      class Meta:
          model = Certificate
          fields = ['course', 'is_revoked']

      def filter_status(self, queryset, name, value):
          now = timezone.now()
          if value == 'revoked':
              return queryset.filter(is_revoked=True)
          if value == 'expired':
              return queryset.filter(is_revoked=False, expiry_date__lt=now)
          if value == 'active':
              return queryset.filter(is_revoked=False).filter(
                  Q(expiry_date__isnull=True) | Q(expiry_date__gte=now)
              )
          return queryset
  ```
  Existing `search_fields` (cert number, student email/name, course title) and `ordering`
  (default `-issue_date`, applied by `filter_queryset` whenever no explicit `?ordering=` is
  given — already deterministic, no new code needed for a stable export order) are reused
  unchanged. `is_revoked` stays as a raw boolean filter alongside the new `status` param, for
  backward compatibility with any other caller.
- **Status filter** (Active / Revoked / Expired) is a real backend filter (`?status=`), shared
  by the list and the export (§6.5) so "filter then export" can't diverge from what's on
  screen — a client-side-only derivation (the original approach) would have let list and
  export disagree. **Precedence is revoked > expired > active by construction**: a
  revoked-and-past-expiry certificate matches `status=revoked` only, never `status=expired`,
  because the `expired` branch explicitly requires `is_revoked=False`. This mirrors
  `Certificate.is_valid`'s own precedence (revoked checked before expiry). Pinned by a test
  (§9) using a certificate that is both revoked and past its `expiry_date`.
- Certificate CSV rows need `student`/`course` data, and this queryset has **no**
  `select_related` today (confirmed — `CertificateViewSet.get_queryset()` is currently a bare
  `Certificate.objects.all()` / `.filter(student=user)`), a real N+1 risk for export. Adding
  `.select_related('student', 'course')` to `get_queryset()` — safe, purely additive, and also
  benefits the existing student-facing certificate list for free.

### 6.2 Preview

`download` action gains an optional `?inline=1` query param:

```python
def download(self, request, pk=None):
    ...
    as_attachment = request.query_params.get('inline') != '1'
    return FileResponse(cert.pdf_file.open('rb'), as_attachment=as_attachment, filename=...)
```

Default behavior (no param) is unchanged for every existing caller. "Preview" in the admin UI
opens `GET /api/v1/certificates/{id}/download/?inline=1` in a new tab (browser's native PDF
viewer renders it instead of downloading).

### 6.3 Download & verify-status

- "Download" = existing `GET /{id}/download/`, unchanged.
- "View verification page" = a plain link to the existing public
  `/certificates/verify/<verification_code>/` page — reuses the existing QR/verify flow
  instead of building a second one.

### 6.4 Revoke (reason required, audited, idempotent)

- Endpoint unchanged: `POST /{id}/revoke/`, still teacher-or-above, still accepts an optional
  `reason` (backward compatible with any other caller).
- **Idempotency contract (new — the current action is an unconditional setter, confirmed:
  a second call today silently overwrites `revoked_at`/`revoked_reason` and returns 200 as if
  it were the first revoke)**: if `certificate.is_revoked` is already `True`, `revoke` becomes
  a no-op — it does **not** overwrite `revoked_at`/`revoked_reason`, does **not** write a new
  audit row, and returns `200` with the certificate's current (unchanged) serialized state.
  Only an actual `False → True` transition mutates the record and audits.
- **New**: on an actual transition, after the existing revoke logic, write an explicit audit
  row:
  ```python
  from apps.accounts.models import AuditLog

  AUDIT_ACTION_REVOKE = 'REVOKE'  # module-level constant, see note below

  AuditLog.objects.create(
      user=request.user, action=AUDIT_ACTION_REVOKE, resource_type='certificate',
      resource_id=str(cert.id), method='POST', path=request.path,
      request_data={'reason': reason},
  )
  ```
  This guarantees correct attribution regardless of `AuditLogMiddleware`'s JWT-timing gap.
  Note: `AuditLogMiddleware` **already** writes a generic `action='CREATE'` row for this same
  POST today (confirmed — it maps every POST to `'CREATE'` regardless of endpoint,
  `apps/accounts/middleware.py:58-65`), but only in `base`/`production` settings — it's
  removed in `development`, so `pytest` never sees it and the explicit row above is the only
  one a test needs to assert against. In a real (non-dev) deployment the two rows coexist:
  the generic one keeps feeding the existing `writes` KPI in `AuditLogViewSet.summary`
  unchanged, and this precise one is what Slice 2's activity feed reads for a human-readable
  "certificate X revoked by Y — reason: ..." entry. `AuditLog.action` has no formal choices
  enum (confirmed, plain `CharField`) — `REVOKE`/`PUBLISH`/`ARCHIVE` (§7.2) are defined as
  module-level string constants purely so a typo can't silently create two action buckets.
- **UI**: because a reason is required free text (not yes/no), a plain `confirm()` doesn't
  fit. A small `<dialog>`-based confirm component, scoped to this page only (first
  reason-requiring destructive action in the app — not generalized into a shared partial
  until a second consumer exists):
  - Native `<dialog>` element (built-in focus containment, `Esc` to close, top-layer
    rendering — no custom stacking-context/backdrop code needed). The triggering row button
    is stored on open and re-focused on close (native `<dialog>` doesn't do this itself) so
    keyboard/screen-reader users land back where they started, not at the top of the page.
    The textarea is autofocused when the dialog opens.
  - `.al-field` wrapper around a `<textarea>` with `required`, a visible `*`, and
    `aria-describedby` hint text — corrected from the earlier draft: **verifiers on the
    public certificate page never see this reason** (confirmed — `PublicCertificateSerializer`
    excludes `revoked_reason`), but **the certificate's own student already can**, today,
    unrelated to this slice (confirmed — `CertificateSerializer`, used for a student's own
    certificate list, includes `revoked_reason` with no extra gating,
    `apps/certificates/serializers.py:24`). Hint text: "Verifiers on the public certificate
    page will not see this reason. The student who owns this certificate can."
  - `.al-btn-danger` "Revoke certificate" (disabled until the textarea is non-empty) +
    `.al-btn-secondary` "Cancel".
  - On submit: `POST` the reason, close the dialog, refresh the row in place (flip its status
    badge to "Revoked" without a full list reload), and announce success via an
    `aria-live="polite"` toast region ("Certificate revoked") — the badge flip alone isn't
    necessarily noticed by a screen-reader user.
  - `download`/preview do not check `is_revoked` today (confirmed, unchanged) — a revoked
    certificate's PDF stays previewable/downloadable exactly as before. The admin row keeps
    its "Revoked" badge visible next to the Preview action, so that context isn't lost once
    the PDF opens in its own tab.

### 6.5 CSV export

`GET /api/v1/certificates/export/` — new action, `permission_classes` overridden to
`[IsAdminOrAbove]` in `get_permissions()` for this action name. Applies
`self.filter_queryset(self.get_queryset())` (same filters/search/`status`/date-range as the
list, read from the same query params, including the now-`select_related` queryset from
§6.1) and streams via the shared CSV utility (§8), iterating with `.iterator()` to avoid
loading the full table into memory. Columns: certificate number, student name/email,
course title, issue date, expiry date, final score, status (active/revoked/expired),
revoked reason, revoked at. Filename is date-stamped: `certificates_YYYY-MM-DD.csv`, so
repeated exports in one day don't collide as same-name downloads.

`export` is a `@action(detail=False, ...)`, same as `admin_overview` (§7.1). DRF's router
places `detail=False` action routes on their own URL pattern *before* the detail
(`{pk}`) route in `urlpatterns` — this is not dependent on the primary key's type, and this
exact `ViewSet` already proves it: `verify` and `issue` are existing `detail=False` actions
coexisting fine with the UUID detail route today. Still adding a regression test (§9)
asserting `GET /certificates/export/` returns `text/csv`, not a 404 — pinning routing
behavior with a test is worthwhile regardless of the (well-understood) mechanism.

## 7. Courses admin page

### 7.1 List / filter / search / enrollment counts

New `admin_overview` action on `CourseViewSet` (not the shared `list()` route — nothing about
existing course listing anywhere else in the app changes):

```python
@action(detail=False, methods=['get'])
def admin_overview(self, request):
    qs = self.filter_queryset(self.get_queryset()).annotate(
        admin_enrollment_count=Count(
            'enrollments', filter=Q(enrollments__status='active'), distinct=True
        )
    )
    page = self.paginate_queryset(qs)
    serializer = AdminCourseListSerializer(page, many=True)
    return self.get_paginated_response(serializer.data)
```

- Reuses `self.filter_queryset()` so the ViewSet's already-configured `filterset_fields`
  (status, etc.), `search_fields`, and `ordering_fields` all work unchanged for this action,
  with a deterministic default order (`-created_at`, already the ViewSet's `ordering`) when no
  explicit `?ordering=` is given.
- `admin_enrollment_count` is a distinct annotation name (not `enrollment_count` — see §4's
  note on why the property collides) that `AdminCourseListSerializer` maps to an
  `enrollment_count` output key via `serializers.IntegerField(source='admin_enrollment_count')`.
- No extra `select_related` needed for this action: `CourseViewSet.get_queryset()` (which
  `admin_overview` builds on via `self.get_queryset()`) already does
  `.select_related('category', 'instructor', 'instructor__organization')` (confirmed,
  `apps/courses/views.py:86`) — the N+1 risk this slice worried about for certificates (§6.1)
  doesn't exist here; it's already covered.
- `get_permissions()` gains an entry routing `admin_overview` (and `export`, §7.3) to
  `[IsAdminOrAbove]` — new actions, so no backward-compat concern, unlike `publish`/`archive`.
- `AdminCourseListSerializer` fields: `id`, `title`, `slug`, `status`, `level`, `instructor`
  (name/email), `enrollment_count`, `total_students`, `is_free`, `created_at`, `published_at`.

### 7.2 Enable / disable (confirmed, audited, idempotent)

- Reuses existing `POST /{id}/publish/` and `POST /{id}/archive/` — permission unchanged
  (`CanManageCourse`; admin already qualifies).
- **Idempotency contract (new — both actions are currently unconditional setters, confirmed:
  re-publishing an already-published course today silently re-stamps `published_at` to
  "now," and re-archiving an already-archived course is a harmless but pointless write)**:
  `publish` only sets `status`/`published_at` and audits when the course's status actually
  transitions into `published`; calling it on an already-published course is a `200` no-op
  that leaves `published_at` untouched. `archive` only mutates/audits on an actual transition
  into `archived`. This fix and the new audit call apply **only** to `publish`/`archive` — the
  two actions this slice's UI calls. `unpublish` (used elsewhere, by `teach/courses.html`) is
  left completely untouched, out of scope for this slice.
- Toggle button reflects current status: `published` → "Disable" (confirms, then calls
  `archive`); `draft`/`archived` → "Enable" (confirms, then calls `publish`). Both go through
  a plain `confirm()` with an i18n template string interpolating the course title — the exact
  pattern already used in `templates/teach/courses.html`'s archive action. No new dialog
  component needed here (no reason required, per your earlier answer). The **disable**
  confirmation additionally interpolates the course's active-enrollment count, already present
  in the same row payload from `admin_overview` (§7.1) — e.g. "Disable 'Intro to Biology'?
  12 students are actively enrolled." — materially better warning than title-only, at zero
  extra cost since the number is already on screen.
- **New**: on an actual transition, both `publish` and `archive` gain the same explicit
  `AuditLog.objects.create(...)` call pattern as `revoke` (§6.4) — module-level constants
  `AUDIT_ACTION_PUBLISH = 'PUBLISH'` / `AUDIT_ACTION_ARCHIVE = 'ARCHIVE'`,
  `resource_type='course'`. Same middleware-coexistence note as §6.4 applies (the generic
  per-request `CREATE` row from `AuditLogMiddleware` is untouched, prod-only, absent in
  `development`/tests).
- Success feedback: an `aria-live="polite"` toast ("Course disabled" / "Course enabled") after
  a successful toggle, same pattern as §6.4.

### 7.3 CSV export

`GET /api/v1/courses/export/` — new action, `[IsAdminOrAbove]`, same filter/query-param reuse
as `admin_overview` (same routing-safety note as §6.5's certificate export — `detail=False`,
pinned by a test, not by PK type), same streaming utility. Columns: title, status, level,
instructor, enrollment count, total students, is_free, created date, published date.
Filename: `courses_YYYY-MM-DD.csv`.

## 8. Shared CSV export utility

`utils/csv_export.py` (new file, sibling to the existing `utils/pagination.py` /
`utils/exceptions.py`):

```python
class Echo:
    """Write() target that just returns what it's given — lets csv.writer drive a generator."""
    def write(self, value):
        return value

def stream_csv(filename, header, rows):
    """rows: iterable of iterables, already stringified. Returns a StreamingHttpResponse."""
    writer = csv.writer(Echo())
    def generate():
        # UTF-8 BOM: Excel on Windows otherwise mojibake-renders any non-ASCII name —
        # real for this app's actual locales (Arabic script, French accents, Krio
        # names), not a hypothetical.
        yield "﻿"
        yield writer.writerow(header)
        for row in rows:
            yield writer.writerow(row)
    response = StreamingHttpResponse(generate(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
```

Constant memory regardless of table size (standard Django streaming-CSV pattern). Both export
actions call this with their own header/row-generator; no shared row-shaping logic needed since
the two exports have unrelated columns.

`RateLimitMiddleware` (confirmed, `apps/accounts/middleware.py`) is a per-minute
*request-count* limiter (admin 1000/min, superadmin 2000/min), not a payload/row-size limiter,
and — like `AuditLogMiddleware` — is absent in `development`. A CSV export is one request
against that budget; verified as a non-issue rather than left as an open risk.

## 9. Testing

`tests/test_admin_console.py` (new), covering:

- **Permissions**: non-admin (plain teacher) gets 403 on `admin_overview`/`export` for both
  apps; a teacher can still call `revoke`/`publish`/`archive` directly (one smoke test each) —
  pinning that this slice deliberately did **not** tighten those permissions (§2), so a future
  "let's lock this down to admins" change doesn't silently happen as a side effect.
- **Date filtering**: `issued_before=2026-01-31` includes a certificate with
  `issue_date=2026-01-31T15:00:00` (the exact regression case for the DateTimeField truncation
  bug) — and, symmetrically, `issued_after` on the same boundary.
- **Status filter parity**: `?status=expired` on the list and on `export` return the same set;
  a certificate that is both `is_revoked=True` and past `expiry_date` appears under
  `status=revoked` and **not** under `status=expired` (precedence, §6.1).
- **Idempotency / audit-on-transition-only**: calling `revoke` twice produces exactly one
  `AuditLog` row (`action='REVOKE'`) and the second call doesn't change `revoked_at`/
  `revoked_reason`; same shape for `publish` (doesn't reset `published_at` on a second call)
  and `archive` — each exactly one audit row, not two.
- **`inline=1`** sets `as_attachment=False` (asserted via the response's
  `Content-Disposition` header) while the default request keeps `attachment`.
- **`admin_enrollment_count`** matches a hand-built expected count (annotation correctness,
  including that a `pending`/`dropped` enrollment is excluded).
- **Export routing**: `GET /certificates/export/` and `GET /courses/export/` return
  `text/csv`, not a 404 (§6.5/§7.3's routing-safety regression test).
- **Export streaming**: response is read via `response.streaming_content` (not a buffered
  body), confirming it's actually a `StreamingHttpResponse` and not accidentally buffered.
- **Export ordering**: two export calls with the same filters and no explicit `?ordering=`
  return rows in the same (default) order — deterministic, not incidentally stable.
- `admin_console_verify.py` (new, repo root): live-server smoke script against
  `PASSMARK_BASE`, using `seed_role_accounts.py`'s admin demo account — loads both pages,
  exercises the full round trip (list → filter → revoke-with-reason → verify audit row exists
  → export downloads a parseable CSV, asserting the `Content-Disposition: inline` header on a
  `?inline=1` preview request specifically) for certificates, and (list → filter → disable →
  enable → export) for courses.
- `pytest -q` full suite must stay green; `makemigrations --check` (no new models/migrations in
  this slice — only new actions/serializers/an annotation and a new filter class, no schema
  change).
- No Tailwind rebuild needed (§2); `tailwind_build_verify.py` unaffected.
- i18n: new strings wrapped, catalogs regenerated (`al_makemessages` + `bootstrap_translations`)
  and committed; `i18n_coverage_verify.py` / `i18n_rtl_sweep.py` run since two new templates are
  added.

## 10. Open items carried to Slice 2 (not blocking this slice)

- Platform statistics (extending `AnalyticsViewSet.admin_summary`) will need `disabled_courses`
  (`status='archived'`) and `revoked_certificates` counts — both trivially queryable once this
  slice's data model understanding is settled; no schema changes needed, confirmed by this
  survey.
- Recent-activity feed will likely read the same `AuditLog` rows this slice now writes
  explicitly for `revoke`/`publish`/`archive`, giving Slice 2 real, correctly-attributed rows
  to show instead of relying on the middleware's often-null `user`.
- Management-shortcut links to `/admin-tools/certificates/` and `/admin-tools/courses/` are
  ready to wire up once Slice 2 builds the dashboard shortcuts section.

## 11. Known platform-wide gap: organization-level data isolation (documented, not fixed here)

`Organization` is real, working infrastructure — `apps/accounts/models.py:265`, docstring
"Multi-tenant organization support," with a full `OrganizationSerializer`/API and a `User.
organization` FK that's actually set on accounts. But **no endpoint anywhere in this codebase
enforces it as a data boundary today** — confirmed by reading `CourseViewSet.get_queryset()`,
`CertificateViewSet.get_queryset()`, and `UserViewSet`'s admin actions: all three already
return every organization's rows globally, platform-wide, to any admin, pre-existing and
unrelated to this slice. This slice's two new endpoints (`admin_overview`/`export` for both
apps) are consistent with that existing model — no worse than what `UserViewSet.list` already
does — not a new leak.

Decision (confirmed with the requester): **document as a known gap, don't fix it here.**
Properly closing it means auditing and scoping essentially every admin/teacher-facing
`ViewSet` in the app — deciding null-org semantics for the single-tenant-in-practice LAN
deployments this project is mostly used in today (CLAUDE.md §1), migrating existing data, and
retrofitting every `get_queryset()` — a large, separate, cross-cutting change on the scale of
the `sync_engine` deletion or `production.py` fix already tracked in CLAUDE.md §26, not
something that fits inside two new endpoints without creating a false sense of security by
scoping only those two. Recommended as a candidate for its own future scoped slice if/when
this deployment model needs genuine multi-organization isolation on one server.
