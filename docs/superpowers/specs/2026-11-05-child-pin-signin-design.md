# Email-free sign-in for children: design

Date: 2026-11-05. Status: draft for owner review.
Decisions marked **(owner)** came from the project owner; **(builder's call)** marks
defaults chosen while writing this that the owner has not explicitly confirmed.

## 1. Why

PassMark is for children in Sierra Leone, Liberia, Nigeria, Ghana and similar places.
Today every account needs a unique email address (`User.USERNAME_FIELD = 'email'`), and
most primary and junior-secondary children don't have one. This blocks the main audience
from using the platform at all. The goal: a teacher can get a whole class signed in
without a single email address.

## 2. Goals

1. A teacher adds children to a **class group** (`curriculum.ClassArm`). Each child gets
   an account with **no email**, a generated **username** and a **PIN**. **(owner)**
2. A child can also **join on their own** with a class **join code**. They then wait until
   the teacher or a school admin accepts them. **(owner)**
3. Children sign in each day with **username + PIN**. **(owner)**
4. Teachers, admins and superadmins can **reset** a child's PIN. The new PIN is shown
   **once**, and teachers can **print class cards** (username + PIN). PINs are never
   viewable afterwards. **(owner)**
5. Accepting a child into a class group **enrols them in every course that class takes**.
   That acceptance **counts as course admission**; fees stay with the finance app as
   today. **(owner)**

## 3. Non-goals

- Teachers, parents, admins and existing students keep email + password. Nothing changes
  for them.
- No "pick your picture" or QR-code sign-in in this slice.
- No way for a PIN child to add an email later (possible future slice).
- No offline (server-less) sign-in: sign-in still needs the school's LAN server.
- Course-level join codes: codes belong to class groups only.

## 4. Anti-goals (a failure even if it "works")

- PINs stored reversibly, logged, put in audit rows, or returned after the one-time
  reveal.
- A join code that lets a stranger get into courses or chat without an adult accepting
  them.
- A teacher being able to reset PINs or accept children outside their own classes, or an
  institution admin outside their own school.
- Breaking any existing email sign-in, MFA, session or audit behaviour.
- Mail code trying to send to a PIN child's placeholder address.

## 5. Current state (what exists)

- `apps/accounts/models.User`: `email` unique and required, `USERNAME_FIELD='email'`;
  lockout via `failed_login_attempts`/`locked_until`, `record_failed_login()` locks for
  30 min after 5 failures.
- Sign-in: `apps/accounts/mfa_views.MFATokenObtainPairView` at `/api/v1/auth/login/`
  looks the user up by `email__iexact`, records `LoginAttempt`s via `sessions.record_attempt`,
  and opens a `LoginSession` through `sessions.open_session()` (see CLAUDE.md §0, "Login
  sessions"). Template: `templates/accounts/login.html` (email field).
- Class groups: `curriculum.ClassArm` (organisation, grade level, academic year,
  `class_teacher`) and `ClassArmStudent` (roster, `status`), managed at
  `/teach/class-arms/` (`templates/teach/class_arms.html`, `ClassArmViewSet`, teacher+,
  organisation-scoped). There is **no link** between a ClassArm and Courses.
- Course admission: `courses.Enrollment.admission_status` + `apps/courses/admissions.py`
  (`decide()`); lessons are locked in `apps/finance/access.py` while admission is open or
  rejected. Fees: `apps/finance` ledger.
- Admin-side user lifecycle: `apps/accounts/user_admin.py` (the only place that decides who
  may change which user); audit rows via `audit_chain.record_admin_action()`.

## 6. Design

### 6.1 Accounts for PIN children

- Add to `User`: `username` (CharField, unique, nullable, case-insensitive uniqueness) and
  `pin_login` (bool, default False). A PIN child has `role='student'`, `pin_login=True`,
  a `username`, and their PIN stored with Django's normal password hashing
  (`set_password`). **(builder's call:** reuse the password hash field rather than a new
  PIN field, so all existing hashing, rehashing and `check_password` paths apply.)
- `email` stays the `USERNAME_FIELD` and stays required. A PIN child gets a
  non-deliverable placeholder: `<username>@pin.invalid` (`.invalid` is reserved by RFC
  2606). **(builder's call:** this avoids touching the dozens of places that read
  `user.email`.) The UI shows the username instead of the placeholder wherever a PIN
  child's email would appear (avatar menu, rosters, user console). `apps/core/mailer.send`
  and the password-reset flow must skip any `@pin.invalid` recipient.
- Usernames are unique across the whole server (one sign-in box for every school).
- Consent: the school accepting the child (teacher/admin) is the adult check for self-joined
  children; no separate parental-consent step in this slice. **(builder's call;** worth a
  legal check per country before a public rollout.)
- Usernames: generated as `firstname.lastinitial` plus a number when needed (`aminata.k`,
  `aminata.k2`), lowercase ASCII letters/digits/dots, 3–30 chars. Accented names are
  transliterated; if nothing usable remains, `student` + digits. **(builder's call)**
- PIN: 6 digits, generated by the server with `secrets`. A child joining with a code
  chooses their own 6-digit PIN; trivial ones (all the same digit, 123456/654321) are
  refused. **(builder's call:** 6 digits rather than 4 to make guessing harder.)

### 6.2 Signing in

- The existing sign-in page and `/api/v1/auth/login/` accept **either** an email **or** a
  username in the same box, with password or PIN in the same secret box. Lookup: an
  input containing `@` is an email; otherwise it's a username (case-insensitive). The
  rest of the flow (`record_attempt`, MFA check, `open_session`) is unchanged. Field label
  becomes "Email or username". Errors stay non-enumerating (same message for an unknown
  username and a wrong PIN).
- Lockout for PIN children: 5 wrong PINs → locked for **15 minutes** (others keep 30).
  A PIN reset also unlocks. **(builder's call)**
- `LoginAttempt` stores typed emails as HMACs; typed usernames get the same treatment
  (never stored in clear on failed attempts).
- MFA does not apply to PIN children (they cannot enrol). Session policy is the normal
  `student` role policy.
- "Forgot password" on the sign-in page: for a username, show "Ask your teacher to reset
  your PIN" instead of the email reset flow.

### 6.3 Teacher adds children

- On `/teach/class-arms/`, a class group gets an **"Add children"** action: a form for one
  child, or a pasted list of names (one per line, up to 60 at a time). For each child the
  server creates the PIN account in the class's organisation, adds a `ClassArmStudent`
  row (`status=enrolled`), enrols them in the class courses (6.5), and audits
  `PIN_STUDENT_CREATE` via `record_admin_action` (no PIN in the row).
- The response shows each new child's username + PIN **once**, with a **Print class cards**
  button (see 6.6). Leaving the page loses the PINs; the teacher can reset to get new
  ones.

### 6.4 Join codes and waiting children

- Each ClassArm gets a `join_code` (6 chars from an unambiguous alphabet, no O/0/I/1/L),
  `join_enabled` (bool, default off) and the teacher can **show**, **regenerate** (old code
  stops working) or **switch off** joining. Codes are unique among enabled codes.
- Sign-in page link "Join my class" → page asks for the code, then first name, last name
  and a chosen PIN (entered twice). The server creates the PIN account (role `student`,
  in the class's organisation) and a `ClassArmStudent` row with a new **`pending`** status.
  The child sees their **username big on screen** with "Write this down", then is signed
  in.
- A pending child who signs in sees only a "Your teacher hasn't let you in yet" page:
  no courses, chat, AI tutor, library or live sessions. The gate holds back a PIN child
  who has **never been accepted**: every ClassArmStudent row they have is `pending` or
  `rejected`. A child who was accepted and later promoted, transferred or graduated is
  **not** gated, so they keep their past work and certificates. **(builder's call:**
  enforce it for the API as well as pages, e.g. alongside `IsActiveUser`; mechanism is the
  builder's choice. Cache the "ever accepted" answer per request, not per query.)
- `ClassArmStudent.STATUS_CHOICES` gains `pending` and `rejected` (migration). Existing
  statuses keep their meaning; `enrolled` and `repeated` both count as "in the class" for
  6.5.
- The class page lists waiting children with **Accept** / **Turn down**. Accept → status
  `enrolled` + course enrolments (6.5). Turn down → `ClassArmStudent` status `rejected`
  and the account is deactivated (`is_active=False`, status `inactive`); an admin can
  remove it later in the user console. Both are audited (`CLASS_JOIN_ACCEPT` /
  `CLASS_JOIN_REJECT`).
- Abuse limits: join-code attempts are rate-limited per IP (e.g. 10 per 10 minutes) and a
  wrong code gives no hint whether it exists. Each class allows at most 60 waiting
  children; beyond that, joining says "ask your teacher". **(builder's call)**

### 6.5 Class groups give access to courses

- New link: a ClassArm has a list of courses (new through-model `ClassArmCourse`, or a
  ManyToMany with a through table; builder's choice). Only **published** courses from the
  **same organisation** can be added.
- When a child becomes `enrolled` in a class (added by teacher or accepted), they get an
  `Enrollment` in every class course. When a course is added to a class later, every
  enrolled child in that class gets one. Enrolments created this way get
  `admission_status='approved'` with `admission_reviewed_by` = the accepting/adding user
  **(owner:** class acceptance counts as admission). Paid courses: the existing finance
  flow (accounts, payments, the paid-lesson lock in `finance/access.py`) applies exactly as
  for any other enrolment. Don't bypass it.
- Every path that puts a student into a class must apply this rule through one shared
  service function: teacher add, join-code accept, the existing roster endpoints, **and the
  existing `ClassArmViewSet.bulk_promote`** (it creates `enrolled` rows in the target class
  with `update_or_create`). The bulk-marksheet/roster code must not create class
  enrolments any other way.
- Removing a course from a class leaves existing enrolments in place.
- A child who leaves a class (status changed off `enrolled`) keeps existing enrolments,
  progress and certificates; they just stop receiving new class courses. **(builder's call)**
- This applies to **all** students in the class, not only PIN children. A normal email
  student added to a class gets the class courses too.

### 6.6 PIN reset and class cards

- **Who may reset:** a teacher, for children in a class they are `class_teacher` of or that
  takes a course they instruct **(builder's call** on what "their class" means); an
  admin, for PIN children in their own organisation; a superadmin, any. Lives in
  `user_admin.py` next to the existing capability checks (don't hand-roll it in a view).
  Reset unlocks the account and revokes its sessions (`sessions.revoke_all_for_user`).
  Audited as `PIN_RESET` with no PIN.
- **Bulk reset** for a whole class (for when cards are lost), same rules.
- The new PIN is returned once in the response and never stored in clear.
- **Class cards:** a printable page (standalone document in a hidden iframe, like the AI
  studio's `printHtml`, not `window.print()` on the app shell) with one card per child:
  child name, class, username, PIN, the school's sign-in address, and "Keep this card
  safe". 8 cards per A4 page, readable in black and white. Cards can only be printed from
  the reveal screen that has the PINs; there is no "print cards later" without a reset.

### 6.7 Admin / superadmin

- User console (`/admin-tools/users/`) shows the username for PIN children, can filter
  "PIN sign-in", and offers **Reset PIN** under the same rules.
- Superadmin and org-less platform admins see all; institution admins only their school,
  as the console does today.

### 6.8 Parents

- Parent linking by email doesn't apply to PIN children; linking by school code + student
  number or by phone keeps working unchanged.

## 7. Constraints (from CLAUDE.md, apply throughout)

- Never accept `role`, `is_staff`, `is_superuser`, `status` from request bodies; PIN
  accounts are always `student`.
- New list endpoints scope by organisation/role; join and accept paths respect
  organisation boundaries.
- Sign-in still goes only through `sessions.open_session()`; never mint tokens elsewhere.
- No PIN in logs, audit rows, serializers (except the one-time reveal response), AI
  prompts or client storage (`localStorage`).
- All strings translated (`{% trans %}`/`gettext`), RTL-safe, WCAG 2.2 AA: real labels,
  44 px targets, visible focus; PIN inputs use `inputmode="numeric"` and
  `autocomplete="one-time-code"`-free (use `current-password`).
- Mutations from the teacher page go through `Auth.apiFetch`; these are online-only admin
  actions like the other admin mutations (no outbox).
- New migrations committed; `makemigrations --check` clean; Tailwind rebuild + `?v=` bump
  if utilities change.
- Tests under `tests/test_pin_signin*.py`: sign-in by username, non-enumeration, lockout,
  join-code flow, pending gate on API, accept/reject, class→course enrolment incl. paid
  course lock still applying, reset permissions (teacher outside class refused, admin
  other org refused), no PIN in audit rows, mailer skips `@pin.invalid`.

## 8. Left to the builder

- Exact model shapes (through-model vs M2M), endpoint paths (under `/api/v1/curriculum/
  class-arms/<id>/…` is the natural home), and how the pending gate is enforced, within
  the rules above.
- Page layout for the add-children form, waiting list and card sheet, following
  `DESIGN_SYSTEM.md` (`.al-btn`, `.al-field`, `--t-*` tokens, `AlDialog` for confirms).
- How to transliterate names for usernames.
