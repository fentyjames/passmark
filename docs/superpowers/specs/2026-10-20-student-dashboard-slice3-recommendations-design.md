# Student Dashboard Slice 3: Recommendations and Skills to Grow Next (Design)

**Audited against:** `main` @ `e2014d9` (2026-10-20, after Slice 2 and the `recalculate_progress` console fix landed).
**Follows:**
- `docs/superpowers/specs/2026-09-19-student-dashboard-foundation-design.md` (Slice 1)
- `docs/superpowers/specs/2026-10-19-student-dashboard-slice2-completion-design.md` (Slice 2)

**Approved choices (brainstorm, 2026-10-20):**
- **Existing data only.** Recommendations are rules over `Course.category` and `Course.level`. There's no new model, no skill tags and no AI.
- **Approach 1.** The data rides on the existing `student_summary` response, computed by a dedicated service with a constant number of queries.
- **Ranking.** First `next_step`, then `same_subject`, then `popular`, as defined in §4.3.

## 1. Goal

A student on `/dashboard/` sees a few courses worth taking next, each with a reason, plus the subjects they haven't tried yet. A brand-new student with no enrollments gets something useful too, instead of only "No courses yet".

Success means all of the following:
- every recommended course is one the student could enroll in today;
- no recommended course is one they already have any enrollment in;
- no recommended course is outside their organisation's visibility;
- the dashboard's query count stays independent of the number of courses, enrollments and categories.

## 2. What exists today (and why it isn't reused)

- `Course` has `category` (FK to `CourseCategory`, nullable) and `level` (`beginner`/`intermediate`/`advanced`). It has no tags, prerequisites or skills.
- `/api/ai-tutor/recommend/` asks the local Ollama model to pick from the catalogue for an interest the student types. It isn't used here:
  - it's slow;
  - it's rate-limited (`ai_summary` 20/min);
  - it needs the model running.

  The dashboard loads on every visit and must not depend on any of that. The endpoint is left untouched.
- The catalogue page (`templates/courses/list.html`) has no category filter. The list API already accepts `?category=<uuid>` (`CourseViewSet.filterset_fields`).
- Enrollment goes through `CourseViewSet.enroll`, which gates on `Course.can_enroll`. It already handles free, paid and approval-required courses. Recommendation cards link to `/courses/<slug>/`; they don't enroll directly.

## 3. Scope

**In scope:**
- New `apps/courses/recommendations.py` (§4).
- `EnrollmentViewSet.student_summary` gains `recommendations` and `skills_to_grow` (§5).
- `templates/dashboard/_dash_student.html` gets a "Recommended for you" section. A new partial, `templates/dashboard/_recommend_card.html`, renders its cards (§6).
- `templates/courses/list.html` reads `?category=` from the URL (§7).
- `templates/base.html`: `level_*` keys added to the `AL_ENUMS` island (§6.2).
- i18n catalogs regenerated, plus a note in `docs/i18n_translation_review.md`.

**Out of scope:**
- Dismissing a recommendation or marking it "not interested".
- AI or embedding-based suggestions.
- Skill tags or prerequisites on courses.
- Other roles' dashboards.
- Email or push notifications.
- Showing enrollment or popularity counts on cards.
- `CourseCategory.parent` hierarchy: categories are matched by exact id; a parent doesn't imply its children.

## 4. Service: `apps/courses/recommendations.py`

### 4.1 Interface

```python
REASON_NEXT_STEP = 'next_step'
REASON_SAME_SUBJECT = 'same_subject'
REASON_POPULAR = 'popular'

def dashboard_recommendations(user, *, limit=4, skills_limit=5) -> dict:
    """{'recommendations': [Recommendation...], 'skills_to_grow': [Skill...]}"""
```

`Recommendation` and `Skill` are frozen dataclasses:

```python
@dataclass(frozen=True)
class Recommendation:
    course: Course            # with category selected
    reason: str               # one of the REASON_* constants

@dataclass(frozen=True)
class Skill:
    category_id: UUID
    name: str
    course_count: int         # recommendable courses in this category
```

Serialising for the API is the view's job (§5); the service returns model instances.

### 4.2 Candidate courses

A course is a **candidate** when all of these hold:
1. `status='published'`.
2. It's visible to the user under the catalogue's organisation rule: `scope_for_user(qs, user)`, the same call `CourseViewSet.get_queryset` makes, without the instructor carve-out.
3. The user has **no** `Enrollment` for it, in any status (pending, active, completed, suspended, dropped). A dropped course is the student's own decision and isn't re-suggested.
4. It's open for enrollment now, matching `Course.can_enroll`, in-query:
   - `enrollment_start` is NULL or ≤ now;
   - `enrollment_end` is NULL or ≥ now;
   - `max_students = 0`, or the count of the course's `status='active'` enrollments is less than `max_students`.

   The count matches `Course.enrollment_count`.
5. It has at least one countable lesson (`Exists` over `apps.certificates.standing.countable_lessons`), so an empty or all-draft course is never recommended.

Candidates come from **one** query. It selects `category` and annotates:
- `active_count`, the active enrollments for rule 4;
- `local_popularity`, the course's `active`+`completed` enrollments whose student has the same `organization_id` as the user (`NULL` matches `NULL`).

### 4.3 History and ranking

**History.** One query over the user's own enrollments with status `pending`, `active` or `completed` gives, per category id, the highest level reached. Order: beginner < intermediate < advanced. Enrollments whose course has no category contribute nothing. Suspended and dropped enrollments are excluded from history, though they still exclude their course under §4.2 rule 3.

**Reason for each candidate:**
- `next_step`: the course's category is in history, and its level is exactly one above the highest level reached there. Reaching advanced means no next step in that category.
- `same_subject`: the category is in history but the course isn't a next step (any level, including lower ones).
- `popular`: everything else, including uncategorised courses.

**Order.**
1. By tier: `next_step`, then `same_subject`, then `popular`.
2. Within a tier: `is_featured` descending, `average_rating` descending, `local_popularity` descending, `title`, `id`.

The first `limit` candidates (default 4) are returned. Sorting happens in Python over the candidate list. The candidate set is bounded by the published catalogue (tens of courses), and there's no per-row query.

### 4.4 Skills to grow next

A category is a skill to grow when:
- it's `is_active`;
- it isn't in the user's history;
- at least one candidate (§4.2) belongs to it. Candidates are counted before the `limit` cut, not just the four shown.

Order: `course_count` descending, then `name`, `id`. The first `skills_limit` (default 5) are returned. They're computed from the candidate list already in memory, with no extra query.

### 4.5 Query budget

The service runs a fixed number of queries, whatever the number of courses, enrollments and categories: the candidate query (with its subqueries) plus the history query. A test pins `dashboard_recommendations` at constant query count across 1 and 5 enrolled categories × several candidates.

## 5. API: `GET /api/v1/enrollments/student_summary/` (additions only)

Two keys are added to the existing response:

```json
"recommendations": [
  {
    "course_slug": "biology-the-web-of-life",
    "course_title": "Biology: The Web of Life",
    "course_short_description": "...",
    "course_poster_thumbnail": "/media/... or null",
    "category_id": "uuid or null",
    "category_name": "Science or null",
    "level": "intermediate",
    "is_free": true, "price": "0.00", "currency": "SLL",
    "reason": "next_step"
  }
],
"skills_to_grow": [
  {"category_id": "uuid", "name": "Mathematics", "course_count": 2}
]
```

- `course_poster_thumbnail` uses the existing `_poster_thumb_url(course, request)` helper.
- The response contains **no** enrollment counts, popularity numbers or any other user's data.
- `student_summary` keeps a constant query count. Its existing constant-query test is extended so the added queries are counted and still don't grow with enrollments or catalogue size.
- If the service raises, `student_summary` doesn't 500. It logs the exception (`logger.exception`, no user data in the message) and returns both keys as empty lists. Recommendations are optional on this page; the rest of the dashboard must still load.

## 6. Dashboard UI

### 6.1 Placement

"Recommended for you" goes in the main column, **directly after My Courses** and before Completed Courses. For a student with no enrollments it appears under the existing "No courses yet" empty state.

- `<section aria-labelledby="dash-reco-h">` with `<h2 id="dash-reco-h">`, styled like the other main-column headings.
- It renders while `loadingCourses` is false and `recommendations.length > 0 || skillsToGrow.length > 0`. It's hidden entirely when both are empty.
- The cards grid renders only when `recommendations.length > 0`.
- Cards sit in a responsive grid: one column on phones, two from `sm`.

### 6.2 Recommendation card (`dashboard/_recommend_card.html`)

The card is a single `<a href="/courses/<slug>/">`, so the whole card is one link and one tab stop. Its accessible name starts with the course title, followed by the reason, level and price text, so screen-reader users hear why it's suggested. It shows:
- the poster thumbnail, or the same fallback the course card uses when there's none, with an empty `alt` because it's decorative;
- the title and the short description, clamped to two lines;
- a reason chip:
  - `next_step`: "Next step in %(category)s";
  - `same_subject`: "More in %(category)s";
  - `popular`: "Popular at your school".

  The text goes through `interpolate()`; no strings are concatenated.
- the level via `window.alEnum('level', level)`. The `AL_ENUMS` island in `base.html` has no level group today. This slice adds `level_beginner`, `level_intermediate` and `level_advanced` to its `{% i18n_script "al-enums" %}` call, labelled from `Course.LEVEL_CHOICES`, so `tests/test_i18n_enums.py` keeps the island keyed to real choices;
- a "Free" or "Paid" chip, styled as in `_course_card.html` (the payload still carries price and currency for later use).

It uses `--t-*` tokens and mapped utilities only, with logical properties for RTL.

### 6.3 Skills to grow next

Under the cards (still inside the section) there's an `<h3>` "Skills to grow next" and a `<ul>` of chips. Each chip is an `<a href="/courses/?category=<id>">` showing the category name and, through `ngettext`, "%s course" / "%s courses". The block is hidden when `skills_to_grow` is empty. If there are skills but no recommendations, the section still renders, showing just the skills block.

### 6.4 Conventions

- Strings use `{% trans %}` or `gettext`, `ngettext` and `interpolate` from the JS catalog. New JS strings get anchors in `static/js/i18n.js`.
- New utility classes follow the Tailwind workflow: `npm run build:css`, bump `?v=` in **both** `base.html` and `accounts/auth_base.html`, commit `static/css/tailwind.css`, and `tailwind_build_verify.py` must pass.
- Touch targets are at least 44px; chips and cards get a visible focus outline from the global `:focus-visible`.
- The data comes from the same `student_summary` fetch; there's no new request.

## 7. Catalogue: `?category=` (`templates/courses/list.html`)

- On `init()`, `filters.category` is read from `URLSearchParams(location.search)`. It's accepted only if it looks like a UUID, and ignored otherwise.
- When set, `fetchCourses()` passes `category=<id>` to the API.
- A removable chip, "Category: <name>", shows next to the filters. The name comes from the first result's `category_name`. If there are no results, the chip says "Category". The chip has an `aria-label` and clears the filter.
- `clearFilters()` also clears `category` and removes the query parameter with `history.replaceState`.
- If the category is set but nothing matches, the existing "Try adjusting your search or filters" empty state is shown.

## 8. Testing (TDD; fixtures built inline per test, as in Slices 1–2)

Service tests go in `tests/test_course_recommendations.py`:
- Each reason:
  - a next step one level above the highest reached;
  - an advanced ceiling gives no next step;
  - a lower-level course in a touched category is `same_subject`;
  - an uncategorised course can only be `popular`.
- Ordering:
  - tiers before tie-breaks;
  - featured, then rating, then local popularity within a tier;
  - local popularity counts only same-organisation `active`/`completed` enrollments.
- Every exclusion in §4.2:
  - enrolled in any of the 5 statuses;
  - another organisation's course;
  - a draft;
  - enrollment not yet open;
  - enrollment closed;
  - full (and `max_students=0` is not full);
  - no countable lessons.
- History: suspended and dropped enrollments don't count as history, but do exclude their course.
- Skills: untouched active categories only; an inactive category is excluded; counts come from the full candidate set; order and limit.
- The `limit` and `skills_limit` defaults.
- The query-form enrollment check (§4.2 rule 4) agrees with `Course.can_enroll` on the same fixtures: open, not yet open, closed, full, and unlimited.
- Constant query count.
- A new student with no enrollments gets `popular` recommendations and skills for every category that has candidates.

Endpoint tests:
- the shape of both new keys;
- no count or popularity fields in the payload;
- the service raising still gives a 200 with empty lists;
- the constant-query test still passes.

Catalogue: a template test that `courses/list.html` wires `category` from the URL. A Python-side check of the inline JS is enough, matching how existing template tests assert on markup.

Gates (same as Slice 2):
- `al_makemessages` + `bootstrap_translations --compile-only`; no existing translation changed;
- the i18n guard tests;
- `makemigrations --check` (expected: no changes, since this slice adds no migrations);
- the full suite, where only the known-flaky `test_content_variants` media test may fail;
- the a11y sweep shows no new `/dashboard/` or `/courses/` violations in any theme;
- RTL sweep and Tailwind verify.

## 9. Risks

- **Small catalogues.** With few published courses, the `popular` tier dominates and recommendations look generic. That's acceptable, and it improves as the catalogue grows.
- **Popularity leaks.** Popularity can't reveal individuals, because counts are never sent. Only the ordering reflects them.
- **Inconsistent levels.** Teacher-set levels can be wrong, giving a poor `next_step`. That's a content-quality issue, not this slice's.
- **Enrollment rules.** Rule 4 duplicates `Course.can_enroll` in query form. A test asserts the two agree on the same fixtures, so a future change to `can_enroll` fails loudly here.
