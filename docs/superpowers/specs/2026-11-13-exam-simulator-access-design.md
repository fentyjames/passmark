# Exam practice, full exam simulator, visitor free exam, paid/code/institution access

Date: 2026-11-13. Branch: `feat/exambank-answer-review` (uncommitted, not to be committed without the owner's word).
Target pages: `/exams/practice/`, new `/exams/free/`, homepage `/`, new `/admin-tools/exam-settings/`.

This extends the existing exam bank and practice page. It does **not** add a second exam module,
a second payment system or a second sync system.

## 0. What exists (reused) and the gaps

| Exists | Where | Reused for |
|---|---|---|
| Question bank, `ExamQuestion` / `ExamPaper`, publish gate, `answer_status` | `apps/exambank/models.py`, `serializers.publish_blockers` | the only source of past-paper questions |
| Practice paper builder | `apps/curriculum/services/exam_simulator.get_simulator_questions`, `apps/exambank/services/practice.py` (`bank_items`, `published_qs`, `student_scope_q`) | building practice sets and mock exams |
| Attempts + snapshot items | `ExamPracticeAttempt`, `ExamAttemptItem` | every signed-in result (practice and exam) |
| Reports, deletion policy | `apps/exambank/services/reports.py` | staff/institution reports (extended, not copied) |
| Level targeting | `apps/accounts/levels.py` (`allowed_exam_types`) | still applies to signed-in students |
| Money | `apps/finance/services.py` (`post_charge`, `record_payment`, `verify_payment`, `issue_receipt`), `FeeAccount` | paying for exam access (new `kind='exam'`) |
| Codes + throttle | `apps/curriculum/join.py` (`JOIN_ALPHABET`, `normalise_code`, failed-lookup IP counter) | exam access codes |
| SMS / OTP | `apps/notifications/sms.queue_sms`, `apps/accounts/phone.normalize_phone/mask_phone`, pattern of `apps/registrations/phone_verification.py` | visitor verification |
| Email | `apps.core.mailer.send` | visitor verification by email |
| Contact hashing | `apps.accounts.sessions.hash_email` (salted HMAC) | visitor identity key |
| Audit | `apps.accounts.audit_chain.record_admin_action` | every grant, code, payment hook, submission, admin change |
| Platform settings | `apps/core/runtime_config.py` sections + System configuration page | the `exams` section |

Gaps found:
1. The timer is **browser-only**: no server session, no start time, the client sends `elapsed` and `timed_out` and the server trusts them; `timed_out=true` also skips the 20 % minimum.
2. The paper is a seed + filters rebuilt at submit, so publishing between start and submit changes the paper.
3. Students see "checked by a reviewer" even when `answer_status` is only `unverified`.
4. No exam durations per subject/paper, no visitor identity, no access codes, no exam entitlements, no institution exam policy.
5. Only 1 of 1 163 bank questions is published today. Past-paper exams appear as the owner publishes; until then only generated/built-in **mock** sets exist and are labelled as such.

## 1. Data model (all new tables in `apps/exambank`, one migration `0007_exam_sessions_access`; plus `finance` migration for `kind='exam'`)

- **`ExamDuration`** — `exam_type`, `subject`, `paper_label` (blank = any paper), `minutes`, `question_count` (number of questions in the real paper, nullable), `basis` = `official` | `recommended`, `source` (text: e.g. WAEC instructions on the paper / timetable reference), `approved_by`, `approved_at`, `is_active`, timestamps. Unique active (`exam_type`, `subject`, `paper_label`). An `official` row needs a non-empty `source`. **No official row is seeded** — we never invent official WAEC timings. Rows only take effect when approved.
- **`ExamSession`** — the server-side sitting. `id` UUID; `token_hash` (for visitor sessions); owner = `user` (FK, null) **or** `visitor` (FK, null), exactly one; `mode` = `practice` | `exam`; `exam_type`, `subject`, `year`, `paper_label`, `paper` (FK ExamPaper, null), `mock` (FK ExamMock, null), `filters` JSON; `items` JSON — the **frozen** question list: `[{key, question_id|null, options:[text...], correct_index, topic, origin, answer_status}]` (never sent to the client in exam mode while active); `answers` JSON `{key: option_index}`; `is_complete_paper` bool; `duration_seconds`, `duration_basis` (`official`/`recommended`/`estimated`), `duration_label`; `started_at`, `deadline_at` (server); `last_saved_at`; `status` = `active` | `submitted` | `expired` | `abandoned`; `submitted_at`, `submit_reason` (`candidate`/`time_up`); score fields `total`, `answered`, `correct`, `percentage`, `grade`; `attempt` (OneToOne ExamPracticeAttempt, null — signed-in users); `grant` (FK ExamAccessGrant, null) and `entitlement_source` (`free`/`institution`/`code`/`payment`/`staff`/`practice`); `organization` (snapshot of the user's org, for tenant reports); `client_ip_hash`.
- **`ExamVisitor`** — `full_name`, `contact_kind` (`phone`/`email`), `contact_hash` (unique; HMAC of normalised phone E.164 or lower-cased email), `contact_masked`, `verified_at`, `consent_at`, `consent_version`, `free_used_at`, `token_hash` (current browser token, rotated on each verification), `linked_user` (FK, null — set when a user registers/signs in with the same contact), `created_ip_hash`, timestamps. **No national ID is collected** (see §5).
- **`ExamVisitorCode`** — one-time verification code (pattern of `PhoneVerification`, keyed on `contact_hash` not a user): `code_hash`, `attempts`, `expires_at`, `consumed_at`, `sent_at`.
- **`ExamAccessCode`** — `code_hash` (HMAC, unique), `code_hint` (last 3 chars), `label`, `organization` (null = general), `exam_types` JSON (empty = all), `subjects` JSON (empty = all), `max_redemptions` (1 = single-use), `redemptions`, `attempts_per_redemption`, `valid_days` (grant lifetime after redemption, null = until `expires_at`), `expires_at`, `is_active`, `revoked_at`, `revoked_by`, `revoke_reason`, `created_by`, timestamps. The plain code is shown **once** at creation (like the PIN reveal) and never stored.
- **`ExamAccessGrant`** — the entitlement ledger. Holder `user` or `visitor`; `source` = `code` | `payment` | `staff`; `code` (FK, null), `fee_account` (FK finance.FeeAccount, null), `attempts_allowed` (null = unlimited within dates), `attempts_used`, `exam_types`, `subjects`, `starts_at`, `expires_at`, `revoked_at`, `granted_by`, timestamps. One redemption = one grant (unique `code`+holder).
- **`InstitutionExamPolicy`** — one per `organization` (unique): `mode` = `unlimited` | `limited` | `none`, `attempts_per_period`, `period` = `week` | `month` | `term` | `total`, `exam_types`, `subjects`, `years` (JSON lists, empty = all), `valid_from`, `valid_until`, `sponsored` (bool, display), `is_active`, `updated_by`, timestamps.
- **`ExamMock`** — a configured mock/assigned exam: `title`, `exam_type`, `subject`, `year` (null), `paper` (FK, null), `paper_label`, `question_count`, `duration` (FK ExamDuration, null → computed), `organization` (null = platform), `class_arm` (FK, null — teacher-assigned to a class), `created_by`, `opens_at`, `closes_at`, `public` (offered to visitors; platform staff only), `is_active`.

## 2. Configuration — runtime_config section `exams` (`platform.exams`, System configuration)

`visitor_free_exams` (int, default 1), `visitor_verification` (`phone_or_email` | `phone` | `email`, default `phone_or_email`), `registered_free_exams` (default 1 — org-less signed-in students; shared with their visitor record by contact), `institution_default` (`unlimited` | `none`, default `unlimited` — orgs without a policy row keep today's behaviour), `warn_minutes` (text `"30,10,5"`), `recommended_seconds_per_question` (WASSCE 72, BECE 60, NPSE 60 — today's constants), `min_minutes` (5), `exam_price` (decimal, default 0 = selling off), `exam_currency` (`SLE`), `exams_per_purchase` (default 5), `purchase_valid_days` (default 90), `grace_seconds` (default 20 — network grace on submit after the deadline). Read only through `runtime_config.exams()`.

## 3. Services (`apps/exambank/services/`)

- **`durations.py`** — `resolve(exam_type, subject, paper_label, question_count) -> Duration(seconds, basis, label, is_complete_paper)`. Order: approved `official` row (exact paper, then any paper) → approved `recommended` row → `estimated` = `recommended_seconds_per_question × count`, at least `min_minutes`. If the row has `question_count` and the session has fewer questions, time is pro-rated and the label says it is a shortened paper. The label always says which basis applies ("Official WAEC time for this paper", "Recommended time (not an official WAEC time)", "Estimated from the number of questions").
- **`sessions.py`** — `start(actor, spec, mode)`, `state(session)` (no keys in exam mode while active), `save_answers(session, answers)` (refused after `deadline_at + grace`), `submit(session, reason)`, `expire_due()` (beat/sweep + lazy on read: an active exam past its deadline is submitted with `time_up`). Server time only; `elapsed` from the client is ignored. Scoring uses the frozen `items`. Signed-in users get an `ExamPracticeAttempt` + `ExamAttemptItem` rows (existing reports keep working); visitors get scores on the session. One active `exam`-mode session per holder: starting another returns the existing one (`resume`). Submit is idempotent.
- **`entitlements.py`** — the **only** place that decides who may start a full exam: `decide(actor, spec) -> Decision(allowed, source, grant, reason_code, unlock_options)` and `consume(...)` inside the same transaction as `sessions.start` (row locks on visitor / grant / policy counter). Order: staff (teacher+ / platform) → institution policy (valid membership: active user, role student/guest, `user.organization` active and not `institution_type='independent'` unless a policy row exists) → active grants (code / payment) matching exam_type/subject, not expired/revoked, attempts left → free allowance (visitor: `free_used_at` null on the **contact identity**; org-less user: `registered_free_exams` minus exams already used by the user **and** by any visitor with the same verified contact). Practice mode for signed-in users stays free as today. Reason codes: `visitor_not_verified`, `free_used`, `policy_none`, `policy_exhausted`, `policy_expired`, `not_in_policy_scope`, `code_scope`, …
- **`visitors.py`** — `begin(full_name, contact, consent)` → sends a 6-digit code (SMS via `queue_sms` or email via `mailer.send`; HMAC-stored, 10 min TTL, 5 tries, 60 s resend, 3/h per contact, 10/h per IP); `confirm(contact, code)` → issues a new random browser token (cookie `al_xv`, HttpOnly, SameSite=Lax, Secure when HTTPS; only its hash is stored). Clearing cookies or switching browsers means verifying the **same contact** again, which lands on the same `ExamVisitor` and its `free_used_at`. Enumeration-safe: same answer whether the contact is new or known.
- **`access_codes.py`** — `create(actor, **rules) -> (code, plain)`, `redeem(holder, plain, ip)` (IP failed-lookup throttle via a parameterised copy of `join.record_failed_lookup`; locks the code row; refuses expired/revoked/inactive/exhausted/wrong-org; one redemption per holder), `revoke(actor, code, reason)`. All audited via `record_admin_action` (`EXAM_CODE_CREATE/REDEEM/REVOKE`), never logging the plain code.
- **`purchases.py`** — `start_purchase(user)` → `FeeAccount(kind='exam')` + `post_charge(exam_price)`; payment goes through the existing self-report + second-person verification. `finance.services.verify_payment` gains one hook: when the account is `kind='exam'` and fully paid, `purchases.on_paid(account)` creates the `ExamAccessGrant(source='payment')` once (idempotent on `fee_account`). **No access from a browser "success" message**; visitors must sign in (a free account) to pay, because the ledger needs a `User`.

## 4. Endpoints (`/api/v1/exam-bank/…`, existing router)

- `GET catalog/` (AllowAny) — categories → subjects → years → papers with counts of **published** questions and generated/mock availability; only non-empty entries; scoped by `student_scope_q` for the viewer.
- `POST sessions/` (start; AllowAny with visitor token or user), `GET sessions/<id>/`, `PATCH sessions/<id>/answers/`, `POST sessions/<id>/submit/`. Session ownership: user FK, or visitor token hash; otherwise 404. Session ids are UUID4, never sequential.
- `GET access/status/` — what the caller may do + unlock options. `POST access/redeem/`. `POST access/purchase/` (signed-in).
- Visitor: `POST visitors/start/`, `POST visitors/verify/`, `POST visitors/sign-out/`.
- Admin (platform staff; institution admins for their own org's policy/codes/mocks/reports): `durations/`, `policies/`, `codes/` (+`revoke`), `mocks/`, `exam-reports/` (visitors: platform staff only; institution: own org only).
- Throttle scopes `exam_visitor` and `exam_code` added to `DEFAULT_THROTTLE_RATES`.

## 5. Privacy

- Collected from visitors: full name, **one** contact (phone or email) used to send the code and to stop repeat free exams, consent timestamp + notice version. Stored: name, contact **HMAC**, masked contact. The plain contact is used only to send the code and is not kept.
- **National ID is not collected.** The free-exam limit is enforced on a verified phone/email, which is enough, and CLAUDE.md forbids adding national-ID lookups. This is a deliberate choice against §4.5 of the request ("where appropriate").
- Visitor sessions/results are reachable only with the visitor's token; no visitor endpoint takes an id it does not own. Visitor records are visible only to platform staff; institution admins never see visitors.
- Results never carry other people's data; IPs are stored as HMACs.

## 6. Integrity

Server-authoritative timing (`deadline_at`), frozen items, answer keys withheld until submit in exam mode, ownership checks on every session call, entitlement consumed in the start transaction (`select_for_update`), single active exam per holder, idempotent submit, codes hashed + throttled + row-locked, payment grants only from verified ledger payments, tenant scoping via `organization` snapshot + existing `reports.attempts_in_scope`. Only `answer_status='verified'` keys are presented as "Verified answer"; other published keys show "Answer key not yet verified by a subject specialist".

## 7. UI

- `/exams/practice/`: category → subject → year → paper cascades from `catalog/` (no reload), counts beside each choice, two clearly different cards: **Practice** (flexible count, instant feedback, pause/resume) and **Standard exam** (fixed structure, official/recommended time shown, countdown from server timestamps, warnings at `warn_minutes`, navigator grid with answered/flagged, review-before-submit, autosave every answer + every 15 s, resume after reload, auto-submit at 0). Partial sets carry a "Not the complete paper" badge. Works at 360 px and with the offline outbox for answer saves where possible (submission needs the server).
- `/exams/free/`: choose exam → instructions/duration → name + contact + consent → code → exam → result + summary; after use, explains code/payment/institution options.
- Homepage: an "Are You Ready for Your Next Examination?" section in the existing `section`/`card` style, server-rendered from the catalog.
- `/admin-tools/exam-settings/`: durations (approve), institution policies, access codes (create/reveal once/revoke/history), mocks, reports.

## 8. Slices

A. Core sessions + durations + config + answer-status honesty (models, migration, services, APIs, tests).
B. Access: visitors, codes, grants, institution policies, entitlements, finance hook (tests).
C. Practice page + free visitor page UI.
D. Admin page, reports, homepage section.
E. Independent security review + fixes; regression run.
