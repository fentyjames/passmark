# Child PIN Sign-in Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Children without email sign in with a username + 6-digit PIN; teachers add them to class groups or accept them after they join with a class code, and class groups enrol them in every course the class takes.

**Architecture:** PIN children are ordinary `student` Users with `pin_login=True`, a unique `username`, the PIN in the normal password hash, and a non-deliverable `<username>@pin.invalid` email. Class-group membership goes through one service (`apps/curriculum/class_enrolment.py`) that also creates course `Enrollment`s (admission approved, finance unchanged). A gate keeps never-accepted children out of everything except their own status.

**Tech Stack:** Django 5.2, DRF, simplejwt + `apps/accounts/sessions.py`, Alpine.js 3 templates, pytest-django (SQLite).

**Spec:** `docs/superpowers/specs/2026-11-05-child-pin-signin-design.md` (read it first; this plan argues from it).

**Where:** worktree `E:\passmark-fixes`. Before Task 1: `git switch -c feat/child-pin-signin` (from `2a3197f`, which carries the spec). Python: `E:/passmark/venv/Scripts/python.exe` (written `PY` below), run from the worktree root; the worktree needs a `logs/` folder (already created).

## Global Constraints

- PINs: exactly 6 digits; refuse all-same-digit, `123456`, `654321`. Stored only via `set_password`. Never in logs, audit rows, `LoginAttempt`, serializers (except the one-time reveal response) or `localStorage`.
- Placeholder email: `<username>@pin.invalid`; `apps/core/mailer.send` and password-reset email must never send to `*@pin.invalid`.
- Usernames: lowercase `[a-z0-9.]`, 3–30 chars, unique across the server (case-insensitive), pattern `firstname.lastinitial` then `2`, `3`, … ; transliterate accents; fallback `student` + digits.
- Lockout: PIN children 15 min after 5 failures; everyone else unchanged (30 min). A PIN reset unlocks and revokes sessions.
- Join codes: 6 chars from `ABCDEFGHJKMNPQRSTUVWXYZ23456789` (no O/0/I/1/L); input normalised (strip spaces, uppercase); unique among enabled codes; wrong code → one generic message; ≤10 join attempts per IP per 600 s (cache counter, works in dev); ≤60 `pending` children per class.
- PIN accounts are always `role='student'`; never accept `role`/`status`/`is_staff`/`is_superuser` from a body. Accounts live in the class's organisation.
- Audit via `apps/accounts/audit_chain.record_admin_action` only: `PIN_STUDENT_CREATE`, `PIN_RESET`, `CLASS_JOIN_ACCEPT`, `CLASS_JOIN_REJECT`, `CLASS_JOIN_CODE` (regenerate/enable/disable), `CLASS_COURSE_ADD`, `CLASS_COURSE_REMOVE`.
- Sign-in still mints tokens only through `sessions.open_session()`.
- All strings translated; RTL logical utilities; real `<label for>`; 44 px targets; PIN inputs `inputmode="numeric"`, `autocomplete="current-password"` (sign-in) / `"new-password"` (join); `AlDialog` for confirms/errors; print via a standalone document in a hidden iframe (pattern: `printHtml` in `templates/teach/ai_companion.html`), never `window.print()` on the app shell.
- Each task ends with `PY manage.py makemigrations --check --dry-run` → "No changes detected".

## Review Focus

1. Username typed with capitals or surrounding spaces (`" Aminata.K "`) → signs in (Task 2 test `test_username_login_ignores_case_and_spaces`).
2. Child names with accents or no Latin letters (`"Ọlá Adébáyọ̀"`, `"محمد"`) → a valid username (`ola.a`, `student…`) (Task 1 test `test_username_from_non_ascii_names`).
3. Join code typed lowercase with spaces (`"ab3 k9z"`) → accepted; regenerated old code → generic refusal (Task 6 tests `test_join_code_input_is_normalised`, `test_old_code_stops_working`).
4. Double-click / repeat of add, accept, or add-course → no duplicate `ClassArmStudent` or `Enrollment` (Task 3 test `test_place_in_class_is_idempotent`, Task 6 test `test_accept_twice_is_harmless`).
5. Teacher of class A (same school) tries to reset a PIN / accept a child in class B → 403; admin of another school → 404 (Task 4 tests).

---

### Task 1: PIN child accounts

**Files:**
- Modify: `apps/accounts/models.py` (User: `username`, `pin_login`; `record_failed_login` lock minutes)
- Create: `apps/accounts/pin_accounts.py`
- Create migration: `apps/accounts/migrations/00xx_user_username_pin_login.py` (via makemigrations)
- Modify: `apps/core/mailer.py` (`send` drops `@pin.invalid` recipients), `apps/accounts/user_admin.py` (`_email_password_reset_link` / `request_password_reset` never email a placeholder)
- Test: `tests/test_pin_signin_accounts.py`

**Interfaces:**
- Produces (`apps/accounts/pin_accounts.py`):
  - `PIN_EMAIL_DOMAIN = 'pin.invalid'`
  - `placeholder_email(username: str) -> str`; `is_placeholder_email(email: str) -> bool`
  - `generate_username(first_name: str, last_name: str) -> str` (unique at call time)
  - `generate_pin() -> str`; `validate_child_pin(pin: str) -> None` (raises `django.core.exceptions.ValidationError`)
  - `create_pin_child(*, first_name: str, last_name: str, organization, pin: str | None = None) -> tuple[User, str]` — returns the user and the plain PIN (generated when `pin` is None, validated otherwise); `role='student'`, `pin_login=True`, `status='active'`.
  - `set_new_pin(child: User) -> str` — new PIN, `set_password`, `unlock_account()`; caller audits/revokes.
- `User.username`: `CharField(max_length=30, unique=True, null=True, blank=True)`; `User.pin_login`: `BooleanField(default=False)`.

- [ ] **Step 1: Write failing tests** in `tests/test_pin_signin_accounts.py`:
  - `test_create_pin_child_has_no_real_email`: user.email == `f'{user.username}@pin.invalid'`, `pin_login`, role `student`, `check_password(pin)`, `len(pin)==6 and pin.isdigit()`.
  - `test_username_pattern_and_uniqueness`: two "Aminata Kamara" → `aminata.k`, `aminata.k2`.
  - `test_username_from_non_ascii_names`: `("Ọlá","Adébáyọ̀")` → `ola.a`; `("محمد","")` → matches `^student\d+$`.
  - `test_validate_child_pin_refuses_weak`: `111111`, `123456`, `654321`, `12345`, `12a456` raise; `402917` passes.
  - `test_pin_child_locks_for_15_minutes`: 5× `record_failed_login()` → `locked_until - now` between 14 and 15 min; an email student still gets 30.
  - `test_mailer_never_sends_to_pin_placeholder` (`mail.outbox` empty when the only recipient is `x@pin.invalid`; a mixed list sends only to the real one).
  - `test_password_reset_request_for_pin_child_sends_nothing`.
- [ ] **Step 2: Run** `PY -m pytest tests/test_pin_signin_accounts.py -q` → fails (ImportError).
- [ ] **Step 3: Implement** the model fields + migration, `pin_accounts.py` (transliterate with `unicodedata.normalize('NFKD')` and drop non-ASCII), the lock-minutes branch in `record_failed_login`, and the two mail guards.
- [ ] **Step 4: Run** the test file → all pass; run `PY -m pytest tests/test_user_admin_console.py tests/test_mfa*.py -q` → pass.
- [ ] **Step 5: Commit** `feat(accounts): PIN child accounts (username, placeholder email, PIN rules)`.

### Task 2: Sign in with username + PIN

**Files:**
- Modify: `apps/accounts/mfa_views.py` (`MFATokenObtainPairView.post`)
- Modify: `templates/accounts/login.html` (label "Email or username", `type="text"`, `autocomplete="username"`, `inputmode` default; forgot stage: identifier without `@` → message "Ask your teacher to reset your PIN." and no request is sent)
- Test: `tests/test_pin_signin_login.py`

**Interfaces:**
- Consumes: Task 1 `create_pin_child`.
- Request body unchanged (`email`, `password`); `email` may now hold a username.

- [ ] **Step 1: Write failing tests:**
  - `test_pin_child_signs_in_with_username_and_pin` → 200, `access` + `refresh`, a `LoginSession` exists for the child.
  - `test_username_login_ignores_case_and_spaces` (`" Aminata.K "`).
  - `test_wrong_pin_and_unknown_username_get_the_same_error` (same status + body).
  - `test_wrong_pin_counts_toward_lockout` (5 wrong → 6th with correct PIN refused).
  - `test_login_attempt_never_stores_username_in_clear` (`LoginAttempt` row fields don't contain the username).
  - `test_email_login_unchanged` (existing teacher signs in by email).
  - `test_pin_child_cannot_enrol_mfa` (the MFA setup-begin endpoint in `apps/accounts/mfa_views.py` returns 400 for a `pin_login` user; find its route in `apps/accounts/urls.py`).
  - `test_login_page_says_email_or_username` (GET `/login/` contains the translated label and `autocomplete="username"`). Check the real login URL in `config/urls.py`.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement:** refuse MFA setup for `pin_login` users. At the top of `post`, if the stripped identifier has no `@`, look up `username__iexact`; when found, continue with `target.email` as the identifier passed to the serializer (copy `request.data` into a dict with `email` replaced). Keep `record_attempt(email=<typed identifier>)` (it HMACs). Template changes as listed.
- [ ] **Step 4: Run** this file + `PY -m pytest tests/test_session_*.py tests/test_mfa*.py -q` → pass.
- [ ] **Step 5: Commit** `feat(accounts): sign in with username and PIN`.

### Task 3: Class groups take courses; one enrolment service

**Files:**
- Modify: `apps/curriculum/models.py` (`ClassArmStudent` statuses `pending`, `rejected`; new `ClassArmCourse(class_arm FK, course FK, added_by FK null, created_at; unique (class_arm, course); db_table 'class_arm_courses')`)
- Create: `apps/curriculum/class_enrolment.py`
- Modify: `apps/curriculum/views.py` (`ClassArmViewSet.roster` POST and `bulk_promote` go through the service; new `courses` action)
- Modify: `apps/curriculum/serializers.py` (course list in `ClassArmSerializer` as read-only `[{id, title, slug}]`)
- Test: `tests/test_class_courses.py`

**Interfaces:**
- Produces (`class_enrolment.py`):
  - `IN_CLASS = ('enrolled', 'repeated')`
  - `place_in_class(actor, arm, student, *, status='enrolled', roll_number='') -> ClassArmStudent` — idempotent `update_or_create`; when the resulting status is in `IN_CLASS`, calls `enrol_in_class_courses`.
  - `enrol_in_class_courses(actor, arm, student) -> list[Enrollment]` — for each class course: `get_or_create` Enrollment with `status=finance.initial_enrollment_status(course, student, None)`, `admission_status='approved'`, `admission_reviewed_by=actor`, `admission_reviewed_at=now`; `finance.open_account(enrollment, actor)` when created; refresh `course.total_students` like `CourseViewSet.enroll`. Existing enrolments untouched.
  - `add_course_to_class(actor, arm, course) -> ClassArmCourse` — course must be `status='published'` and `course.organization_id == arm.organization_id` else `ValidationError`; enrols every student whose row is in `IN_CLASS`; audits `CLASS_COURSE_ADD`.
  - `remove_course_from_class(actor, arm, course) -> None` — deletes the link only; audits `CLASS_COURSE_REMOVE`.
- API: `GET/POST /api/v1/curriculum/class-arms/<id>/courses/` (POST `{course_id}`), `DELETE …/courses/<course_id>/`. Check the curriculum router's actual mount path in `config/urls.py` and use it.

- [ ] **Step 1: Write failing tests:**
  - `test_adding_child_to_class_enrols_in_class_courses` (2 courses → 2 Enrollments, `admission_status='approved'`).
  - `test_course_added_later_reaches_existing_children`.
  - `test_place_in_class_is_idempotent` (twice → one row, one Enrollment per course).
  - `test_paid_class_course_still_goes_through_finance` (paid course → finance account exists and `finance.access.check_lesson_access` denies until paid, matching `tests/test_finance.py` fixtures).
  - `test_pending_child_gets_no_courses` (status `pending` → zero Enrollments).
  - `test_bulk_promote_gives_new_class_courses`.
  - `test_bulk_promote_refuses_target_in_other_org` (404) — fixes the existing cross-organisation write.
  - `test_roster_post_ignores_status_from_body` (`{'status': 'graduated'}` → stored `enrolled`).
  - `test_cannot_add_unpublished_or_other_org_course` (400).
  - `test_removing_course_keeps_enrolments`.
- [ ] **Step 2: Run** → fail.
- [ ] **Step 3: Implement** models + migration, service, view changes (`bulk_promote` target lookup via `self.get_queryset()`; roster POST always passes `status='enrolled'`).
- [ ] **Step 4: Run** this file + `PY -m pytest -q -k "curriculum or class_arm or finance or admission"` → pass.
- [ ] **Step 5: Commit** `feat(curriculum): class groups enrol children in their courses`.

### Task 4: Who may manage a class's children

**Files:**
- Create: `apps/curriculum/class_access.py`
- Test: `tests/test_class_access.py`

**Interfaces:**
- Produces:
  - `teaches_class(user, arm) -> bool` — `arm.class_teacher_id == user.pk` or user is `instructor` of a course linked to `arm`.
  - `can_manage_class_children(actor, arm) -> bool` — superadmin: yes; admin (`has_role_or_above('admin')`): org-less → yes, else `arm.organization_id == actor.organization_id`; teacher: `teaches_class`; everyone else no. Actor must pass `IsActiveUser` semantics (active, not locked).
  - `can_reset_pin(actor, child) -> bool` — `child.pin_login` required; superadmin yes; admin: same rule as `user_admin.scoped_users`; teacher: `teaches_class` for some arm where the child's row is in `IN_CLASS` or `pending`.
  - `class_for_actor_or_404(actor, arm_id) -> ClassArm` — out-of-organisation → `Http404`; in-organisation but not allowed → `PermissionDenied`.

- [ ] **Step 1: Write failing tests:** `test_class_teacher_can_manage`, `test_course_instructor_can_manage`, `test_other_teacher_same_school_cannot` (403 via `class_for_actor_or_404`), `test_admin_other_school_gets_404`, `test_org_less_admin_and_superadmin_can`, `test_teacher_cannot_reset_pin_of_child_outside_their_classes`, `test_nobody_resets_pin_of_email_student` (`can_reset_pin` False when `pin_login` False).
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** **Step 4: Run** → pass.
- [ ] **Step 5: Commit** `feat(curriculum): class-children permissions`.

### Task 5: Teacher adds children; PIN resets

**Files:**
- Modify: `apps/curriculum/views.py` (`ClassArmViewSet` actions `children`, `reset_pins`)
- Modify: `apps/accounts/views.py` (`UserViewSet` action `reset_pin`)
- Test: `tests/test_pin_signin_teacher.py`

**Interfaces:**
- Consumes: Task 1 `create_pin_child`, `set_new_pin`; Task 3 `place_in_class`; Task 4 `class_for_actor_or_404`, `can_reset_pin`; `sessions.revoke_all_for_user(actor, user, reason=..., request=...)`.
- API:
  - `POST …/class-arms/<id>/children/` `{children: [{first_name, last_name}]}` (1–60) → 201 `{children: [{id, first_name, last_name, username, pin}]}`; each child created in `arm.organization`, `place_in_class(status='enrolled')`, audit `PIN_STUDENT_CREATE` (after = `{username, class_arm}`), all in one `transaction.atomic()`.
  - `POST …/class-arms/<id>/reset-pins/` `{student_ids: [...]}` (empty = every PIN child in the class) → `{children: [{id, first_name, last_name, username, pin}]}`.
  - `POST /api/v1/users/<id>/reset-pin/` → `{username, pin}`; 404 when `can_reset_pin` is False because of organisation, 403 otherwise.
  - Every reset: `set_new_pin`, `revoke_all_for_user`, audit `PIN_RESET` (no PIN).

- [ ] **Step 1: Write failing tests:** `test_teacher_adds_children_and_sees_pins_once` (second GET of roster has no `pin` key anywhere), `test_children_join_the_class_courses`, `test_add_children_caps_at_60`, `test_add_children_ignores_role_in_body`, `test_reset_pin_unlocks_and_signs_out` (locked child + active session → unlocked, session revoked, old PIN fails, new works), `test_no_pin_in_any_audit_row` (scan `AuditLog.request_data` JSON for each revealed PIN), `test_admin_reset_pin_other_org_404`, `test_reset_pin_on_email_student_refused`.
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** **Step 4: Run** this file + Tasks 1–4 files → pass.
- [ ] **Step 5: Commit** `feat(curriculum): teachers add PIN children and reset PINs`.

### Task 6: Join codes, self-join, accept / turn down

**Files:**
- Modify: `apps/curriculum/models.py` (`ClassArm.join_code` `CharField(6, blank=True, db_index=True)`, `join_enabled` `BooleanField(default=False)`)
- Create: `apps/curriculum/join.py`
- Modify: `apps/curriculum/views.py` (`ClassArmViewSet` actions `join_code`, `waiting`, `decide`); create public views `JoinCheckView`, `JoinView`
- Modify: URL wiring (`apps/curriculum/urls.py` or `config/urls.py`): `POST /api/v1/join/check/`, `POST /api/v1/join/`
- Test: `tests/test_class_join.py`

**Interfaces:**
- Produces (`join.py`): `JOIN_ALPHABET`, `normalise_code(raw: str) -> str`, `new_join_code() -> str` (unique among `join_enabled` arms), `find_open_class(code: str) -> ClassArm | None`, `join_attempt_allowed(ip: str) -> bool` (cache key per IP, 10 per 600 s), `MAX_PENDING = 60`.
- API:
  - `GET …/class-arms/<id>/join-code/` → `{code, enabled}`; `POST` `{action: 'regenerate'|'enable'|'disable'}` (enable generates a code if none); audit `CLASS_JOIN_CODE`.
  - `POST /api/v1/join/check/` (AllowAny) `{code}` → `{class_name, school_name}` or 400 generic `{detail}`; counts toward the IP limit; 429 over limit.
  - `POST /api/v1/join/` (AllowAny) `{code, first_name, last_name, pin, pin_confirm}` → 201 `{username, access, refresh}` via `sessions.open_session(user, request, mfa_used=False, device_hash=None, remember_me=True)`; child created by `create_pin_child(pin=...)`, `place_in_class(actor=None, status='pending')`; refuses when `MAX_PENDING` reached ("ask your teacher").
  - `GET …/class-arms/<id>/waiting/` → pending rows; `POST …/class-arms/<id>/waiting/<student_id>/accept/` → `place_in_class(actor, status='enrolled')`, audit `CLASS_JOIN_ACCEPT`; `…/reject/` → row `rejected`, user `is_active=False`, `status='inactive'`, `revoke_all_for_user`, audit `CLASS_JOIN_REJECT`. Both need `can_manage_class_children`.

- [ ] **Step 1: Write failing tests:** `test_join_creates_pending_child_and_signs_in`, `test_join_code_input_is_normalised`, `test_disabled_or_unknown_code_same_error`, `test_old_code_stops_working`, `test_join_rate_limited_per_ip` (11th → 429; use `cache.clear()` fixture), `test_pending_cap`, `test_join_refuses_weak_pin_and_mismatch`, `test_join_ignores_role_in_body`, `test_accept_enrols_in_class_courses`, `test_accept_twice_is_harmless`, `test_reject_deactivates_and_signs_out`, `test_other_teacher_cannot_accept`.
- [ ] **Step 2: Run** → fail. **Step 3: Implement** (+ migration). **Step 4: Run** → pass.
- [ ] **Step 5: Commit** `feat(curriculum): class join codes and waiting list`.

### Task 7: The waiting gate

**Files:**
- Create: `apps/accounts/pin_gate.py`
- Modify: `apps/accounts/authentication.py` (both `SessionJWTAuthentication` and `MFASessionAuthentication` call the gate after authenticating)
- Modify: `apps/accounts/middleware.py` (new `PinWaitingPageMiddleware`) + `config/settings/base.py` MIDDLEWARE (after `JWTCookieAuthenticationMiddleware`)
- Modify: `apps/accounts/channels_middleware.py` (waiting child → `AnonymousUser`)
- Create: `templates/accounts/join_waiting.html` (page route `/join/waiting/`)
- Test: `tests/test_pin_waiting_gate.py`

**Interfaces:**
- Produces: `is_waiting_child(user) -> bool` — `pin_login` and no `ClassArmStudent` row outside `('pending', 'rejected')`; memoised on the user object (`user._al_waiting`). `API_ALLOW = ('/api/v1/auth/', '/api/v1/users/me/', '/api/v1/join/status/')`; `PAGE_ALLOW = ('/join/', '/login/', '/logout/', '/static/', '/jsi18n/', '/sw.js', '/offline/')` (check real logout/login paths).
- `GET /api/v1/join/status/` → `{waiting: bool, classes: [{name, status}]}` for the caller (the waiting page polls this every 30 s and goes to `/dashboard/` once accepted).
- Gate response: 403 `{detail, status_code: 403, error_type: 'pin_waiting'}`.

- [ ] **Step 1: Write failing tests:** `test_waiting_child_api_blocked` (courses list, chat rooms, AI tutor POST → 403 `pin_waiting`), `test_waiting_child_can_read_me_and_status`, `test_waiting_child_pages_redirect_to_waiting` (`/dashboard/` → 302 `/join/waiting/`), `test_accepted_child_not_gated`, `test_graduated_child_not_gated` (rows `promoted`/`graduated` only), `test_email_students_never_gated`, `test_gate_query_count_constant` (`django_assert_max_num_queries` on two consecutive API calls).
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** **Step 4: Run** this file + `PY -m pytest tests/test_session_*.py tests/test_chat*.py -q` → pass.
- [ ] **Step 5: Commit** `feat(accounts): keep waiting children out until accepted`.

### Task 8: Teacher class page — courses, children, join code, waiting list, cards

**Files:**
- Modify: `templates/teach/class_arms.html` (per-class panel: **Courses** (add/remove published school courses), **Add children** (one form + "paste names, one per line"), **Join code** (show large, regenerate, on/off switch `.al-switch`), **Waiting** (Accept / Turn down with `AlDialog` danger confirm), **Reset PINs** (one child or whole class, `AlDialog` confirm))
- Create: `static/js/curriculum/class_cards.js` (`window.AlClassCards.print(classInfo, children)` builds a standalone A4 document, 8 cards/page, black-and-white, and prints via hidden iframe)
- Test: `tests/test_teach_class_children_page.py`

**Interfaces:**
- Consumes: Task 3/5/6 endpoints exactly as listed there.
- Reveal panel: after add/reset, a panel lists name, username, PIN with "These PINs are shown only now" and a **Print class cards** primary button; PINs live only in component state and are cleared on close / navigation (never `localStorage`).
- Card content: child full name, class name, username, PIN, school name, sign-in address (`window.location.origin + '/login/'`), "Keep this card safe".

- [ ] **Step 1: Write failing tests** (template render as a teacher): the page contains the section ids `cls-courses`, `cls-add-children`, `cls-join-code`, `cls-waiting`, `cls-reset-pins`; loads `class_cards.js` above Alpine; no `localStorage` write mentioning `pin` in the template or `class_cards.js` (string scan); `printHtml`-style iframe (no `window.print()` call on `document` of the app) in `class_cards.js`.
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** **Step 4: Run** → pass; then manual check: start the dev server on :8000 (`PY manage.py runserver 8000`), as a teacher add 3 children, print cards preview, toggle join code, accept a waiting child created via `/api/v1/join/`.
- [ ] **Step 5: Commit** `feat(teach): manage class children, join codes and class cards`.

### Task 9: Join pages and the admin console

**Files:**
- Create: `templates/accounts/join.html` (route `/join/`: code step → name + PIN step → "Your username is **aminata.k** — write this down" → continue to `/join/waiting/`), linked from `login.html` as "Join my class"
- Modify: `templates/admin_tools/users.html` and the user-console serializer/filter in `apps/accounts/user_admin_views.py` (or wherever `/api/v1/user-admin/` lives): show `username` for PIN children instead of the placeholder email, filter `?pin_login=1`, **Reset PIN** button (reveal once) when `can_reset_pin`
- Replace any visible `@pin.invalid` in the avatar menu (`base.html` `appShell`) with the username (`/users/me/` returns `username` and `pin_login`)
- Test: `tests/test_pin_signin_pages.py`

**Interfaces:** Consumes Task 6 join endpoints, Task 5 `reset-pin`, Task 7 status endpoint.

- [ ] **Step 1: Write failing tests:** `/join/` renders with labelled code field (`autocomplete="off"`, `autocapitalize="characters"`) and PIN fields (`inputmode="numeric"`, `autocomplete="new-password"`); `/login/` links to `/join/`; `/api/v1/users/me/` includes `username`, `pin_login`; user console list never contains `pin.invalid`; `?pin_login=1` filters; console reset-pin button present.
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** **Step 4: Run** → pass.
- [ ] **Step 5: Commit** `feat(accounts): join-my-class pages and PIN tools in the user console`.

### Task 10: Translations, CSS, docs, full verification

**Files:** `locale/*/LC_MESSAGES/*.po`, `static/css/tailwind.css`, `templates/base.html` + `templates/accounts/auth_base.html` (`?v=` bump if CSS changed), `CLAUDE.md` §0 (new entry "PIN child accounts / class join codes"), `docs/pin_signin.md`.

- [ ] **Step 1:** `PY manage.py al_makemessages` then `PY manage.py bootstrap_translations --compile-only`.
- [ ] **Step 2:** `npm run build:css`; if `static/css/tailwind.css` changed, bump `?v=` in both templates; `PY tailwind_build_verify.py` after committing the CSS.
- [ ] **Step 3:** Write `docs/pin_signin.md` (how teachers add children, join codes, resets, cards; security rules from Global Constraints) and the CLAUDE.md §0 entry (files, rules, tests).
- [ ] **Step 4:** `PY manage.py makemigrations --check --dry-run` → "No changes detected"; `PY -m pytest -q` (full suite, ~80 min) → only failures already known on `main` (none expected on this branch).
- [ ] **Step 5: Commit** `docs,chore(i18n): PIN sign-in docs, catalogs, CSS`.
