# Registration, verification, admissions and SMS

Code: `apps/registrations/` (institutions, teacher/student requests, parent
links, phone verification), `apps/courses/admissions.py` (course admission
modes), `apps/notifications/sms.py` (SMS queue). Tests:
`tests/test_registrations.py`, `tests/test_admissions.py`,
`tests/test_guardian_linking.py`, `tests/test_sms_and_phone_verification.py`.

## Pages

| Route | Who | What |
|---|---|---|
| `/register/` | anyone | Account sign-up. "I am registering as" student / parent / teacher / institution representative. Teacher and institution accounts are created as **`guest`** and sent to the matching application page. |
| `/register/institution/` | signed in | Institution application (draft kept on the device; logo + certificate uploaded after submit). |
| `/register/teacher/` | signed in | Join an approved institution (search by name, district or code) or apply as an independent teacher. |
| `/registration/` | signed in | "My registrations": status of every application, reviewer questions + answers, file upload, course enrolment requests, joining a school as a student, parent link requests, phone verification. |
| `/institution/profile/` | institution admin (staff: `?org=<id>`) | Edit the institution's public details and replace its logo. |
| `/admin-tools/institutions/` | platform staff, superadmin | Institution & Organization Management Portal: list/card views, provision institutions, adjust quotas, manage campuses and status. Cross-linked with application review queue. |
| `/admin-tools/registrations/` | platform staff, institution admins, teachers (enrolments only) | Review queues: institutions, teachers & students, course enrolments, parent links, approved institutions (suspend/reinstate). |
| `/admin-tools/sms/` | platform staff | SMS configuration (no secrets) and delivery status, retry/cancel. |

All of these paths are network-only in the service worker. No review page,
evidence file or student record is cached offline.

## Who decides what (`apps/registrations/policy.py`)

*Platform staff* = `superadmin`, or an `admin` with **no** organisation.

- **Institution applications** — platform staff only, never the applicant.
  Approval creates the `Organization` (code `AL` + 6 digits), copies the logo,
  and makes the applicant `admin` of it. Until then the applicant is a `guest`
  with no institutional rights. Possible duplicates (same name/district or
  email as an organisation or another open application) are flagged for the
  reviewer, not auto-rejected.
- **Suspended institutions** (`Organization.is_active = False`): their admins
  fail `IsAdminOrAbove` and cannot review anything (`organization_suspended`).
- **Teacher join** — admins of *that* institution, or platform staff.
  **Independent teacher** (no institution) — platform staff only; on approval
  the user becomes `teacher` with no organisation. **Student join** — that
  institution's admins; the student number is unique per institution among
  approved requests.
- Nobody reviews their own request. Users never set their own role or
  organisation: `RegisterSerializer` still clamps `role`, and only an approval
  changes `role`/`organization`. Suspending a request takes back only what it
  granted (never demotes an admin).
- Decisions use `select_for_update` and refuse an already-decided record
  (409), so two reviewers cannot both decide. Reject, request-information and
  suspend need a reason; the applicant sees it.
- Every decision is written with `record_admin_action` (hash-chained
  `AuditLog`): `INSTITUTION_*`, `REGISTRATION_*`, `ENROLLMENT_*`,
  `GUARDIAN_LINK_*`, `INSTITUTION_SUSPEND/REINSTATE` (organisations),
  `INSTITUTION_PROFILE_UPDATE`, `SMS_RETRY/CANCEL`.

## Course admission modes (`Course.admission_mode`)

`auto` (default — unchanged behaviour), `teacher`, `identity` (institution
admin verifies identity, then the teacher approves), `institution`,
`superadmin`. Set in the course create/edit modal ("Who approves new
students"). `institution` needs the course to belong to an organisation.

`Enrollment.admission_status`: blank (not reviewed), `pending`,
`identity_required`, `info_required`, `approved`, `rejected`. While it is open
or rejected the enrolment stays `pending`/`dropped` and
`apps/finance/access.py` refuses lessons (free courses included), with reasons
`AdmissionPending`, `IdentityRequired`, `AdmissionInfoRequired`,
`AdmissionRejected`. Approval re-runs the finance check, so a paid course still
needs payment. A rejected student may apply again (same row, reset). The old
`EnrollmentViewSet.approve` route delegates to `admissions.decide` for
reviewed courses.

## Parent ↔ student links (`apps/registrations/guardians.py`)

A parent asks by the child's **email**, by **institution code + student
number** (from an approved student-join request), or by **phone number** — the
child's own phone or the parent/guardian phone the child gave when registering
(normalised, so `076 123456` matches a stored `+232 76 123 456`). Siblings who
share a family phone each get their own pending request; a number shared by more
than 5 students (a school office, a shop) matches nothing. The guardian
dashboard's "Link Student Account" modal (`/guardian/`) offers email or phone;
`/registration/` offers all three. The answer is always the same
202 message, and a non-matching request is stored with no student, so the API
cannot be used to find out whether a student exists. The parent sees only the
masked text they typed until the link is approved. The child or their
institution's admins approve; a matching guardian phone is shown to the
reviewer as a hint (`phone_match`) and **never** approves anything on its own.
National ID numbers are not used for matching. Limit: 10 requests per parent
per day.

## Phone numbers

`apps/accounts/phone.py` normalises to E.164 using
`PHONE_DEFAULT_COUNTRY_CODE` (default `232`, Sierra Leone) and
`PHONE_LOCAL_NSN_LENGTHS` (default `8`); `+…` and `00…` numbers from any
country are accepted. Students may give their own number, a guardian's, both or
none (`preferred_contact = none` → contact through the school). A number is
"provided" until an SMS code verifies it; changing it clears the verification.
Codes: 6 digits, stored as an HMAC, 10 min TTL, 5 wrong tries, 60 s between
sends, 3 per hour. Codes are never logged, stored in plain text, or kept in the
SMS row.

## SMS (`apps/notifications/sms.py`)

Environment only — nothing secret is stored in the database or shown in the UI:

```
SMS_BACKEND=disabled|console|http   # console logs a masked line, sends nothing
SMS_SENDER_ID=PassMark
SMS_HTTP_URL=https://gateway.example/send   # POST {to, from, text, reference}
SMS_HTTP_AUTH_HEADER=Authorization
SMS_HTTP_API_KEY=...
SMS_WEBHOOK_SECRET=...               # needed for delivery reports
SMS_MAX_ATTEMPTS=5  SMS_PER_RECIPIENT_PER_HOUR=5  SMS_GLOBAL_PER_HOUR=500
SMS_REQUIRE_VERIFIED=true            # only send to verified numbers (codes excepted)
```

A provider that needs a different request shape gets its own backend class in
`sms.py`; business code only calls `notify_user` / `queue_sms`.

Requests never send synchronously: they insert an `SmsMessage` (`queued`) with
an idempotency key, so a retried request queues nothing twice. The Celery beat
task `dispatch-sms-queue` (every 30 s, `local_server`) or
`manage.py send_queued_sms` delivers. Status meanings:

- `submitted` — the gateway answered 2xx without a message id;
- `accepted` — the gateway returned an id (it has the message, **not** that the
  phone got it);
- `delivered` / `failed` — only from a delivery report
  (`POST /api/v1/sms/delivery-report/`, header `X-SMS-Webhook-Secret`), or
  `failed` after permanent errors / the attempt limit / expiry;
- 429, 5xx and network errors retry with backoff.

Users only get SMS if they opted in (`sms_notifications`). Message text is
stored encrypted (Fernet from `SECRET_KEY`) and wiped once a message is final
(failed non-code messages keep it 7 days so staff can retry). If the server is
offline the message waits in the queue; nothing claims it was delivered.

## Offline behaviour

- Application forms keep a draft per user in `localStorage`
  (`Auth.userKey('al-reg-draft-*')`) — plain fields only, never passwords,
  codes, ID numbers or files.
- Submissions go through `Auth.apiFetchQueued` with a `client_id`; an offline
  submit shows "Saved — waiting to sync" and the outbox replays it later. The
  server de-duplicates on `client_id` (one application, never two).
- File uploads, reviews, decisions, phone verification and link requests need
  a connection. No approval or identity decision is ever made on the device.

## Evidence files

Logos: JPEG/PNG/WebP ≤ 2 MB, re-encoded to PNG ≤ 512 px (SVG refused). Supporting
documents: PDF/JPEG/PNG ≤ 5 MB, checked by content (magic bytes), plus the
global upload virus scan. Stored under `REGISTRATION_PRIVATE_ROOT`
(`private_media/registrations/`, gitignored, outside `MEDIA_ROOT`) and served
only by `…/files/<which>/` endpoints that re-check permissions, with
`Cache-Control: private, no-store`.

## Known gaps

- `User.id_document` (pre-existing) is still stored under public
  `MEDIA_ROOT/id_documents/`; reviewers see only whether one exists. Moving it
  to private storage needs a data migration and was not done here.
- The HTTP SMS backend has not been tested against a real gateway.
- French/Krio/Arabic text for these pages falls back to English until
  translated.
