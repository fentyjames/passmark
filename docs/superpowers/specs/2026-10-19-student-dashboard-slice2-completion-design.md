# Student Dashboard Slice 2: Completed Courses, Certificates, Course Standing (Design)

**Audited against:** `main` @ `9fbe100` (2026-10-19, after the live-hub stack and PR #38 merged).
**Follows:** `docs/superpowers/specs/2026-09-19-student-dashboard-foundation-design.md` (Slice 1).
**Approved choices (brainstorm, 2026-10-19):**
- "Grades" means **per-course standing** (option A), not a recent-results feed.
- **Approach 1:** a shared, bulk standing service, which also fixes certificate eligibility.
- The `Enrollment.update_progress()` fix and a one-off `recalculate_progress` command are **in scope**.

## 1. Goal

Students can see on `/dashboard/` what they've **finished** and **how they're doing**, not only what's in progress:
- each course card shows its standing toward the certificate;
- a new Completed Courses section;
- a new Certificates section.

All of it arrives in the single existing `student_summary` request, with a query count that doesn't grow with the number of enrollments.

The dashboard and certificate issuance must never disagree. Both read one definition of "what counts toward finishing a course".

## 2. Problems found in current code (fixed by this slice)

`apps/certificates/services.py::check_eligibility()` and `Enrollment.update_progress()`:

1. **Draft and deactivated graded work counts.** Graded quizzes are `Quiz.objects.filter(course=course, quiz_type=graded)`, and assignments are filtered the same way, with no `is_published` or `is_active` filter. An unpublished graded quiz (which students can't open) blocks every certificate in the course.
2. **Lessons in deleted or unpublished modules count.** Module soft-delete (3182fe8) sets only `Module.is_active=False`; its lessons stay `is_active=True`. Both functions filter on `lesson.is_active` alone, so `total_lessons` includes hidden lessons and 100% becomes unreachable. Unpublished modules (`Module.is_published`, enforced for learners since c6cef47) have the same problem.
3. **Quizzes linked only by module or lesson are missed.** The quiz and assignment serializers backfill `course`, but rows created in admin or by seeds may not have it. `apps/courses/analytics.py` already matches `course | module__course | lesson__module__course`; eligibility doesn't. (`certificates/signals.py::_quiz_course` already resolves all three.)
4. **N+1 queries.** Eligibility runs one query per quiz and one per assignment. Calling it per dashboard card (up to 20) would cost more than 100 queries.

Related existing behaviour that the UI must represent honestly: an enrollment turns `completed` at 100% of lessons, whatever the quiz and assignment results. "Completed" does not mean "certificate earned".

## 3. Scope

**In scope:**
- New `apps/certificates/standing.py` (§4).
- `check_eligibility()` and `_compute_final_score()` rewired onto it (§4.4).
- `Enrollment.recalculate_progress(touch=True)`; `update_progress()` delegates to it (§5.1).
- New `apps/courses/management/commands/recalculate_progress.py` (§5.2).
- `EnrollmentViewSet.student_summary`: additions only (§6).
- `templates/dashboard/_dash_student.html` and `templates/dashboard/_course_card.html` (§7).
- The `al-enums` island: `status_valid` / `status_revoked` / `status_expired`.
- Catalog regeneration.
- Tests (§8).

**Out of scope:**
- No new models, fields or migrations.
- Recommendations and Skills to grow next (Slice 3).
- A recent-grades feed (option B).
- Any billing behind "Upgrade Now".
- `CourseProgressSummary` (dead code, as Slice 1 noted).
- Other roles' dashboards.
- The `/certificates/` page itself.
- Reverting `completed` enrollments to active.
- Scheduling the recalculation command in Celery beat.

## 4. Standing service: `apps/certificates/standing.py`

The single source of truth for what counts toward finishing a course. It takes a list of course ids so that one call serves a whole dashboard.

### 4.1 Countable sets

```python
def countable_lessons(course_ids) -> QuerySet[Lesson]:
    # Lesson.is_active AND module.is_active AND module.is_published,
    # module__course_id__in=course_ids

def graded_quizzes(course_ids) -> QuerySet[Quiz]:
    # quiz_type=TYPE_GRADED, is_active, is_published,
    # matched via course_id | module__course_id | lesson__module__course_id in course_ids,
    # annotated `resolved_course_id` = Coalesce(course_id, module__course_id, lesson__module__course_id),
    # distinct

def graded_assignments(course_ids) -> QuerySet[Assignment]:
    # is_active, is_published, same three-way match + `resolved_course_id` annotation
```

Every graded item has to resolve to exactly one course. The serializers already reject a `lesson`/`module` that belongs to a different `course` than the one given, so the `Coalesce` order (course, then module, then lesson) agrees with the other paths whenever more than one is set.

### 4.2 `Standing`

```python
@dataclass(frozen=True)
class Standing:
    lessons_total: int
    lessons_done: int
    quizzes_total: int
    quizzes_passed: int          # graded quizzes with ≥1 is_passed attempt
    assignments_total: int
    assignments_submitted: int   # graded assignments with ≥1 submission in any status
    assignments_graded: int      # graded assignments with ≥1 submission in status 'graded'
    average_score: float | None  # mean of best attempt % across graded quizzes attempted; None if quizzes_total == 0
    eligible: bool               # lessons_total > 0 and lessons_done >= lessons_total
                                 # and quizzes_passed == quizzes_total
                                 # and assignments_graded == assignments_total
    def remaining(self) -> dict  # {'lessons', 'quizzes', 'assignments_to_submit', 'assignments_awaiting_grading'}
    def as_dict(self) -> dict    # JSON-safe, includes remaining
```

`average_score` averages only graded quizzes the student has attempted. If none have been attempted (but some exist), it's `None`. It is never a made-up 100.

### 4.3 `course_standing_bulk(student, course_ids) -> dict[course_id, Standing]`

A fixed number of grouped queries, independent of `len(course_ids)`:
1. countable lessons per course (`values('module__course_id').annotate(Count)`);
2. completed `LessonProgress` for this student over countable lessons, per course;
3. graded quizzes per resolved course;
4. per (resolved course, quiz): whether passed, and the best `percentage`, for this student. One grouped query over `QuizAttempt` filtered to the graded-quiz set, reduced in Python;
5. graded assignments per resolved course;
6. per (resolved course, assignment): whether submitted and whether graded, for this student. One grouped query over `AssignmentSubmission`.

Course ids with no rows get an all-zero `Standing` (not eligible). Other students' rows never contribute; every progress, attempt and submission query filters on `student`.

### 4.4 Rewiring existing callers

- `check_eligibility(student, course)` returns `(standing.eligible, details)` for `course_standing_bulk(student, [course.id])[course.id]`. `details` keeps today's keys: `total_lessons`, `completed_lessons`, `lessons_ok`, `quizzes_total`, `quizzes_ok`, `assignments_total`, `assignments_ok`. Callers (`views.issue`, `signals._try_issue` via `issue_certificate`, admin) are unchanged.
- `_compute_final_score(student, course)` uses `graded_quizzes([course.id])`. It keeps its **existing** "100.00 when there are no graded quizzes" return for the certificate PDF; only the dashboard shows `None`.
- `signals.py` is unchanged.

**Behaviour change, intended:** certificates that were wrongly blocked (problems 1–3) become issuable. No certificate that was correctly blocked becomes issuable.

## 5. Progress fix and recalculation

### 5.1 `Enrollment.recalculate_progress(touch=True)`

- `total_lessons` is `countable_lessons([course_id]).count()`. `completed_lessons` counts completed `LessonProgress` for this student over that same set.
- `progress_percentage` is computed as today.
- Status: if `progress_percentage >= 100` and status isn't already `completed`, set `status=completed`, and set `completed_at` **only if it's null**. It never goes back from `completed`.
- `touch=True` sets `last_accessed_at=now()` (today's behaviour). `touch=False` leaves it alone.
- It saves with `save()`, so signals fire.
- `update_progress()` becomes `return self.recalculate_progress(touch=True)`. Its four callers in `apps/lessons/views.py` are unchanged.

### 5.2 `manage.py recalculate_progress [--course SLUG] [--dry-run]`

- Iterates `Enrollment` with status in pending/active/completed (optionally one course), with `select_related('course', 'student')`.
- The value computation is split out as a pure `Enrollment.compute_progress() -> (total, done, pct, would_complete)` that reads and never writes; `recalculate_progress()` uses it.
- `--dry-run` calls only `compute_progress()` and **never `save()`**. A savepoint rollback isn't enough, because the signal-driven `issue_certificate` writes the PDF to disk, and that isn't transactional.
- A real run calls `recalculate_progress(touch=False)` per enrollment inside `transaction.atomic()`.
- Reports each change (`<student email> · <course slug>: 40.0% → 50.0%`, `status active → completed`) and a summary: changed, newly completed, certificates issued (dry run: "look certificate-eligible", from `course_standing_bulk` before any save), errors.
- A row that raises is logged to stderr, counted and skipped; the run continues.
- After recalculation, any enrollment that is `completed` and has `certificate_issued=False` also gets an explicit `issue_certificate(student, course)` call. That function is a no-op when the student isn't eligible or already holds a valid certificate. This covers students who finished their lessons long ago but were blocked by bugs 1–3, whose progress row doesn't change and so wouldn't fire the signal. *(Amended during planning.)*
- Newly completed enrollments trigger the existing `on_enrollment` signal → `issue_certificate`, with PDF and notification. That's intended, since those students met the corrected rules. Run `--dry-run` first and review the report.
- Not scheduled. It's a one-off for existing data; new activity self-corrects through `update_progress()`.

## 6. API: `GET /api/v1/enrollments/student_summary/` (additions only)

Existing keys and semantics are unchanged (`stats`, `continue_learning`, `my_courses`). `stats.certificates` keeps counting every certificate.

- **`standing` on every card** (`continue_learning`, `my_courses`, `completed_courses`): `Standing.as_dict()`. All standings come from **one** `course_standing_bulk(request.user, [all card course ids])` call.
- **Begin vs resume** keeps Slice 1's meaning: `resume` if the student has *any* `LessonProgress` row in the course, including started but not completed. One grouped query (`values_list('lesson__module__course_id').distinct()`) over all active cards replaces the per-card `LessonProgress...exists()`. *(Amended during planning: the original "`lessons_done > 0`" wording would have flipped a started-but-not-finished course from Resume to Begin.)*
- **Next lesson** moves to a bulk `apps/courses/services.py::resolve_next_lessons(student, course_ids) -> {course_id: dict | None}`: one query over `countable_lessons(ids).filter(is_published=True)` minus completed lessons, ordered `module__course_id, module__order, order`, taking the first row per course. `resolve_next_lesson(student, course)` becomes a wrapper around it. This also stops "Next:" pointing into an unpublished module, which a learner can't open. *(Amended during planning: Slice 1's per-card `resolve_next_lesson` would otherwise break the constant-query requirement.)*
- **`completed_courses`:** enrollments with `status=completed`, ordered `-completed_at` (nulls last), then `-enrolled_at`, capped at **6**. Each uses the same card builder with `action='view'`, `next_lesson=None`, `completed_at` (ISO or null) and `certificate` (the §6 certificate item for this course, or null).
- **`certificates`:** `request.user.certificates`, newest `issue_date` first, capped at **3**. Item fields:
  - `id`, `course_title`, `course_slug`, `certificate_number`;
  - `final_score` (float), `issue_date` (ISO);
  - `state`: `revoked` if `is_revoked`, else `expired` if `expiry_date` is in the past, else `valid`;
  - `verify_url`: `certificates.services.verify_path(cert)`, the public verify page.

  **Not** included: `pdf_file`, `student`, `revoked_reason`. The verification code only appears inside the public `verify_url`. Downloading stays on `/certificates/`.
- **Scoping:** enrollments are `self.get_queryset().filter(student=request.user)` (unchanged). Certificates are the user's own only.
- **Query budget:** constant with respect to the number of enrollments and certificates (§8 guard).

## 7. Dashboard UI

### 7.1 Layout (main column; sidebar unchanged)

1. Continue Learning (existing).
2. My Courses (existing).
3. **Completed Courses:** `<section aria-labelledby>` with an `<h2>`, rendered only when `completed_courses.length > 0`, with a "View all →" link to `/courses/`. It reuses `_course_card.html`.
4. **Certificates:** `<section aria-labelledby>` with an `<h2>` and an "All certificates →" link to `/certificates/`. A `<ul>` of rows: course title, certificate number (mono), localized issue date, final score, state chip, and a "Verify" link with `aria-label` "Verify certificate for {course}".
   - Empty state when there are no certificates but some enrollments: "Finish a course to earn your first certificate".
   - Hidden when there are no enrollments at all; the existing "No courses yet" state covers that.

### 7.2 Course card (`_course_card.html`), one partial with branches

There's one new standing line under the progress bar:

| Condition | Rendered |
|---|---|
| `standing.eligible` and `enrollment.certificate.state === 'valid'` | chip "Certificate earned" (`bg-success-subtle text-green`) |
| `standing.eligible`, no valid certificate | "All requirements met" (green text) |
| not eligible, graded work remaining | muted list of the non-zero parts: "%s graded quiz to pass" / "%s assignment to submit" / "%s assignment awaiting grading" (each `ngettext` + `interpolate`, joined with " · ") |
| `standing.average_score !== null` | "Avg. quiz score %s%" |
| otherwise | nothing extra |

Completed variant (`action === 'view'`):
- The button reads "View Course" and links to `/courses/<slug>/`.
- The "Next:" line is hidden.
- The percentage label becomes "Completed {date}" (`toLocaleDateString(document.documentElement.lang || undefined)`).

Existing defect fixed in passing: `completed_lessons + ' / ' + total_lessons + ' lessons'` becomes `interpolate(ngettext('%(done)s / %(total)s lesson', '%(done)s / %(total)s lessons', total), {done, total}, true)`.

### 7.3 Conventions

- **State chips:** `valid` uses `bg-success-subtle`, `revoked` uses `bg-error-subtle`, `expired` uses `bg-warning-subtle`. Labels go through `alEnum('status', state)`, so `status_valid`/`status_revoked`/`status_expired` are added to the island.
- **Colour:** only `--t-*` tokens and the mapped utilities; no raw hex.
- **Touch targets:** at least 44px, via `.al-btn-sm` and `mobile.css`. One primary button per card.
- **Tailwind:** prefer utilities already in the build. If a new one is needed: `npm run build:css`, bump `?v=10`→`?v=11` in `base.html` **and** `accounts/auth_base.html`, commit `tailwind.css`, and `tailwind_build_verify.py` must pass.
- **Offline:** a read-only GET through the existing network-first service-worker API cache; nothing new to queue.

## 8. Testing (TDD; fixtures built inline in each test)

- **`tests/test_course_standing.py` (new):**
  - countable-lesson exclusions (inactive lesson, soft-deleted module, unpublished module);
  - graded-set exclusions (draft or inactive quiz/assignment, practice and survey quizzes);
  - module-only and lesson-only quiz linkage, and no double counting;
  - best-attempt pass; submitted vs graded; `average_score` (including `None`);
  - unchanged eligibility on a clean course; zero lessons means ineligible;
  - bulk across 3 courses with no cross-talk; constant queries for 1 vs 5 courses;
  - other students' data excluded.
- **`apps/certificates/tests.py` (extend):**
  - `check_eligibility` keeps the same `details` shape;
  - a draft graded quiz no longer blocks a certificate (fails on current code), nor does a lesson in a deleted module;
  - `_compute_final_score` ignores drafts; signal auto-issue still fires.
- **`tests/test_enrollment_progress.py` (new):**
  - countable-lesson progress;
  - `touch` semantics;
  - `completed_at` set once; no reverting from `completed`;
  - `compute_progress()` writes nothing;
  - command: dry-run writes nothing (no DB rows changed, no certificate or PDF created) and reports counts; a real run updates and issues the certificate; `--course` limits the run; an erroring row is skipped and the run continues.
- **`tests/test_dashboard_student.py` (extend):**
  - `standing` on every card;
  - `completed_courses` ordering, cap and `action='view'` with a nested certificate;
  - `certificates` cap, `state`, and the excluded fields;
  - begin/resume from `lessons_done`;
  - constant query count for 1 vs 10 enrollments (with completed ones and certificates);
  - cross-student isolation;
  - the rendered page has the new section landmarks and course-named Verify labels.
- **i18n:**
  - `test_i18n_enums` covers `status_valid/revoked/expired`;
  - `test_no_number_plus_trans_fragment_concat` still passes;
  - catalogs regenerated with `al_makemessages` + `bootstrap_translations --compile-only`.

**Gates before merge:**
- full `pytest -q` (only the known flaky `test_content_variants` failure is allowed, compared against a fresh baseline);
- `makemigrations --check` (no migrations);
- `tailwind_build_verify.py` if utilities changed;
- against a dev server on `:8021`: `a11y_cwv_sweep.py` on `/dashboard/` in light, dark and contrast (0 new violations) and `i18n_rtl_sweep.py`;
- `recalculate_progress --dry-run` on the dev database, with the report reviewed by the user before any real run.
