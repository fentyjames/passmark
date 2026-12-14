# UI consistency audit — 2026-09-05

Slice 0 of the "Accessible Educational Fluent UI" modernization pass. **Audit
only** — this document is the findings + prioritisation. Remediation is scoped
from it into slices 1–8 (§9). It complements, and does not repeat, the
`docs/a11y_cwv_audit_2026-09-02.md` work (slices 3a–3d: `<main>`/landmarks,
tablist roles, form control names, theme contrast tokens, CLS reservations,
render-blocking CSS) which is merged.

## 1. Method

Five parallel read-only passes over all **57 templates** (plus the 2,207-line
`base.html`), each scoring every file against a shared 15-point rubric derived
from `DESIGN_SYSTEM.md` (v2.1) and the modernization brief's "Audit Before
Redesigning" checklist:

| # | Rubric axis | # | Rubric axis |
|---|---|---|---|
| 1 | hard-coded visual values (hex/rgba/shadow/gradient/blur/radius bypassing `--t-*`) | 9 | forms (label-above, required, inline validation, control height, focus) |
| 2 | colour semantics (green/amber/red decorative; accent on non-interactive; status by colour alone) | 10 | tables (header hierarchy, separators, sticky, responsive alt, row actions) |
| 3 | radius drift (`rounded-xl/2xl/3xl/full` on standard components; pill buttons) | 11 | a11y (icon-button names, semantic HTML, heading order, tablist wiring, target size, motion gating) |
| 4 | shadow misuse (persistent shadow on resting surfaces) | 12 | responsive (fixed widths, overflow 320–390px, non-fluid gutters) |
| 5 | card nesting / overuse | 13 | states (skeleton / empty / error) |
| 6 | visual hierarchy (title → description → primary → status → content → secondary) | 14 | i18n (unwrapped strings + attributes; English literals in JS) |
| 7 | typography (heading scale, weights, placeholder-as-label) | 15 | dead / duplicated markup & CSS |
| 8 | button hierarchy (primary / secondary / ghost / danger) | | |

Coverage: **A** — `base.html` + 10 partials · **B** — 7 dashboard templates ·
**C** — courses, lessons, presentations, landing · **D** — accounts,
certificates, library, notifications, schedule, polls, attendance, offline ·
**E** — teach, admin_tools, labs, ai_tutor, chat, conference, livestream.

## 2. Headline

- **The design *philosophy* is already right, and already documented.** The
  brief's "Core Design Direction" — single `#1d4ed8` accent, semantic-only
  green/amber/red, borders over shadows, 8px grid, 4–6px radii, Source Sans 3,
  light-first + Dark + High Contrast on one token set, 150–200ms motion,
  WCAG 2.2 AA — is `DESIGN_SYSTEM.md` §1–§2 almost verbatim. **This is a
  consistency and execution problem, not a redesign.**
- **~420 findings, and the top one is monotonous:** roughly **half** are a
  single class of defect — colour that does not go through the `--t-*` token
  layer (raw Tailwind palette `text-red-500` / `bg-amber-50` / `text-violet-600`,
  hard-coded hex `#15803d` / `#0f766e` / `#7c3aed`, and opacity-modified token
  utilities `bg-sky/10` / `border-border/40`). None of it remaps for Dark /
  High Contrast / children / elderly themes. Several are **confirmed contrast
  failures** (§4). `DESIGN_SYSTEM.md` §9 forbids exactly this.
- **Silent failure is the norm.** Nearly every Alpine data fetch is `catch {}`
  with no error state; polls and attendance have no loading state at all; on a
  network error most pages render their "nothing here" empty state, so failure
  and emptiness are indistinguishable.
- **Radius / shadow / blur drift is wholesale.** `rounded-2xl` on ~100% of
  cards app-wide (spec: 6px); pill buttons; persistent `shadow-sm` /
  `shadow-2xl shadow-black/40` on resting cards; coloured button shadows;
  `backdrop-blur` on docked chrome.
- **Emoji are used as UI icons across every area** — chat, ai_tutor, teach,
  labs, lessons, dashboards — against §1.1, with no consistent icon family.
- **Two learner-facing surfaces do not exist:** there is no student
  quiz-taking template (only the teacher grading drawer, which posts
  `question_scores: {}` empty) and no student assignment page
  (title / course / due / status / instructions / submission / feedback).
- **Admin and learning surfaces are visually identical.** `teach/*` and
  `admin_tools/demo_accounts` reuse the learner accent, card system and type
  scale; a SuperAdmin credentials page looks like a student page.
- **The good news:** `base.html`'s token architecture, elevation ladder, grid
  shell, skip-link/`<main>`, reduced-motion double-gate and `:focus-visible`
  are exemplary, and there is a reference-quality implementation of nearly
  every pattern already in the tree (§7) — remediation is mostly propagation,
  not invention.

## 3. Severity rollup

| Pass | P0 | P1 | P2 | P3 | Files |
|---|---|---|---|---|---|
| A — shell + partials | 0 | 9 | 41 | 24 | 11 |
| B — dashboards | 0 | 15 | 52 | 5 | 7 |
| C — learning + landing | 1 | 11 | 52 | 21 | 12 |
| D — records + account + library | 0 | ~22 | ~42 | ~21 | 18 |
| E — teach + collab + tools | 2 | 12 | 68 | 22 | 13 |
| **Total** | **3** | **~69** | **~255** | **~93** | **61** |

P0 = WCAG-blocking / horizontal overflow / broken. P1 = clear system
violation, user-visible. P2 = consistency / polish. P3 = minor.

## 4. P0 register (fix before the program — see §8)

| # | File:line | Finding | Rule |
|---|---|---|---|
| P0-1 | `templates/chat/index.html:403-430` | Desktop header icon buttons (search, pin, members, media, bookmarks, AI, tasks, print, archive, flag) carry `data-tip` only — **no `aria-label`**; an emoji glyph is the entire accessible name. | WCAG 4.1.2 |
| P0-2 | `templates/chat/index.html:507-520` | Message-action toolbar (reply, copy, forward, AI, bookmark, edit, delete, pin, broadcast) — same: `data-tip` only, no `aria-label`. | WCAG 4.1.2 |
| P0-3 | `templates/lessons/_media_stage.html:587,620` | Quiz / assignment error text is `color:#fca5a5` on light `--t-surface` — far under 3:1; the message a learner needs when a submission fails is invisible. | WCAG 1.4.3 |

## 5. Cross-cutting themes (ranked by impact)

### T1 · Colour outside the token layer — *~200 findings, every pass*
Raw Tailwind palette (`text-red-500/600`, `text-rose-500`, `bg-amber-50`,
`text-emerald-600`, `text-violet-600`, `bg-purple-500/10`, `bg-black/40–90`),
hard-coded hex/rgba (`#15803d`, `#b45309` — the *pre-3c-ii* amber — `#b91c1c`,
`rgba(29,78,216,.05–.4)` repeated ~15× in `lessons/player.html` alone,
`#0f766e`, `#7c3aed`, `#16794d`, `#c0392b`, `#f37626`), and opacity-modified
token utilities (`bg-sky/10`, `bg-green/15`, `border-border/40`, `text-muted/50`
— ~45+ instances, the exact pattern a11y slice 3c-i removed). **None remap for
Dark / High Contrast.** Worst offenders: `templates/index.html` (redefines the
whole palette locally, with stale green/amber), `lessons/player.html`,
`lessons/_media_stage.html`, `lessons/_workspace_tabs.html`, all three
`presentations/*`, `chat/index.html`. → **Slice 1** (token layer) + **Slice 4**
(the learning-surface CSS rewrites); mechanical elsewhere.

### T2 · Missing loading / error states — *~40 findings, B/C/D*
Every dashboard fetch is `catch {}` with no error surface (B: all 6 partials).
`courses/list.html` + `courses/detail.html` show "No courses found" on network
failure. `polls` and `attendance` have **no loading state at all** — the empty
copy renders during the initial fetch. Many "Loading…" plain-text strings where
§5 mandates a skeleton. Inconsistent: `notifications` / `certificates` /
`schedule` / `courses/analytics` *do* have skeletons; their siblings don't.
→ **Slice 2** (shared skeleton / empty / error partials) then propagate in each
page slice.

### T3 · Radius / shadow / blur drift — *~90 findings, every pass*
`rounded-2xl` on ~100% of cards (spec 6px); `rounded-xl` / `rounded-full` on
inputs, buttons, chips (spec 4px); pill buttons on reaction chips and filter
toggles. Persistent `shadow-sm` on resting panels (`chat/index`, `ai_tutor/chat`),
`shadow-2xl shadow-black/40` on the resting auth cards. Coloured button shadows
`shadow-lg shadow-sky/20` / `shadow-amber/20` (§5: primary button "no shadow").
`backdrop-blur-sm` on the ai_tutor docked header **and** composer and on
`courses/list` badges (§10: glass "never on docked panels or page content").
Floating-layer radii 12–22px; `--elev-4` (spec: "critical alerts") on resting
helper windows. → **Slice 2** (card / button / surface primitives) + **Slice 1**
(floating-layer tokens).

### T4 · Semantic colour used as decoration or action fill — *~50 findings, every pass*
Amber is the de-facto **theme** of `certificates/*` (count pill, empty icon,
badge, View button, modal title). Green is the primary-action colour of
**attendance "Check in"**, and colours "Approve" buttons, teacher
"Publish", "FREE" badges, instructor-role badges, landing checkmarks. Amber is
the **primary-action** colour of the quiz "Start / Submit" buttons
(`_media_stage.html`), "Schedule live class", and livestream "Create Stream
Session". Red is brand for livestream "Go Live Now" and conference "Leave".
Accent blue (`bg-sky/10 text-sky`) sits on non-interactive labels (kind badges,
course chips, landing section labels, stat numbers). Competing accent hues
introduced: teal `#0f766e` (chat window), pink/magenta (FAB quick-actions),
purple `#7c3aed` (chat AI-attachment chip). Status-by-colour-alone: activity /
type dots (teacher, admin, auditor, teach/index), system-health dot,
status-code cells, parent pass/fail scores, review stars. → **Slice 2** (status
badge = border + dot/icon + text component; button hierarchy) then per-slice
cleanup.

### T5 · Emoji as UI icons; no icon family — *pervasive, C/E + B*
§1.1 forbids emoji icons. Present in `chat/index` (dozens), `ai_tutor` chips +
tool row, `teach/index` (📡💬🧪📅📚), `teach/builder` content-type icons,
`labs/index` rails/banners, `admin_tools/demo_accounts` (⧉👁🙈),
`lessons/player` + viewers (▶📖📝📊🎧⬇✨🗑), `courses/detail` `lessonIcon()`,
student dashboard (🔥🌱), teacher empty states (🎉). No single SVG set; inline
SVG and emoji mixed. → **Slice 2b** (choose one open-source line-icon set, add a
`{% icon %}` tag, sweep-replace) — large and mechanical, ~its own slice.

### T6 · Open accessibility gaps (beyond merged 3a–3d) — *~45 findings, every pass*
- **`div @click` as a primary control, no keyboard path:** `.lpn-section`
  lesson-nav module headers (`lessons/player.html:648`), assignment file
  dropzone (`_media_stage.html:608`), notification rows, `livestream/watch`
  stream cards, children-preset swatches (`base.html:1206`), `presentations`
  thumbnail links (no accessible name).
- **`role="tablist"` without `role="tabpanel"` / `aria-controls` / roving
  tabindex:** `teach/grading.html:45` (really a segmented filter),
  `labs/index.html:574`, `lessons/_workspace_tabs.html:26`,
  `partials/context_panel.html:35`, `partials/ai_tutor_window.html`.
- **Placeholder-only labels (no `<label>`):** every `accounts/*` form,
  `library/manage` drawer (raw untranslated field keys), `polls` question /
  options, `attendance` / `schedule` create forms, `chat` search drawer,
  `courses/list` search, `_workspace_tabs` composers, `presentations/editor`
  title input, parent + auditor inputs.
- **`focus:outline-none` + low-opacity ring** killing the visible focus ring
  (D: "platform-wide"); `focus` instead of `:focus-visible` (`livestream`).
- **Touch targets 26–32px** on table / toolbar row-action buttons:
  `teach/students`, `teach/courses`, `teach/builder`, `labs`, `livestream`,
  `demo_accounts`.
- **Ungated motion:** quiz countdown `animate-pulse`, SPA load bar
  (`lessons/player.html` RM block only covers `.cc-spin` / `.ai-dot`).
- **Missing roles/names:** progress bars without `role="progressbar"` (student
  dashboard); sparklines/charts without accessible name or data fallback
  (admin dashboard); heading-order jumps (`ai_tutor/chat` h1 `text-sm` then h2
  `text-xl`; `presentations/editor` first heading is `h3`; landing).
→ mostly **Slice 2** (form + focus + button primitives) and **Slice 8** (final
a11y sweep); the `div→button` control fixes ride with their page slice.

### T7 · i18n leaks (despite the merged coverage slice) — *~35 findings, A/B/C/E*
Islands built but not consumed: `context_panel.html` (`justNow` / `selNeedText`
/ `copied` defined, passed, then raw English used), `notif_bell.html`
(`'just now'` / `'m ago'` + hard-coded `en-GB`). `toLocaleDateString('en-GB' |
no-arg)` in dashboard index ×3, student dashboard, `labs`, `_media_stage`,
`courses`. Raw untranslated backend enums via `x-text` (`status`, `kind`,
`action`, `role`, `resource_type`, `method`) across teacher / admin / parent /
auditor dashboards, `grading`, `demo_accounts`. **`dashboard/audit.html` and
`templates/index.html` have no `{% load i18n %}` at all.** `courses/detail.html`
large untranslated surface + JS raw literals instead of its declared `i18n.*`.
Sentence-fragment trans strings concatenated with numbers (`"-day streak"`,
`" students"`, `" cards due"`, `" of "`, `'[file]'`). `offline.html` fully
unlocalized. → candidate to **pull forward** given the strong i18n verifier
culture; otherwise **Slice 8**.

### T8 · Hierarchy & information architecture — *~30 findings, B/C/E*
All four role dashboards + `teach/index` open with a generic KPI stat row and
equal-weight cards — no title → description → primary → status → content order.
Root is `al-page py-4` where §3 mandates `py-6|py-8` (`dashboard/index`,
`audit.html`, `presentations/*`). Competing primaries: dashboard header (two
tinted, neither solid), landing (nav CTA + hero CTA both `btn-primary`),
`grading` ("Return for revision" amber beside "Submit grade" sky), `livestream/host`
(three differently-coloured primaries), `conference` (ghost-tint top CTA vs
solid in-form), `presentations` (4 identical action buttons). `font-mono` for
non-code content (eyebrows, stat labels, meta) across `teach/*`. h1 scale
inconsistent: `text-3xl` (`teach/*`) vs `text-2xl` (most of the app) vs
`text-sm` (`ai_tutor` header). Same-level `<h2>` alternates `text-lg` / `text-sm`
inside a single dashboard (teacher, admin, parent, auditor). → **Slice 1**
(page-header pattern + h1 scale token + `py` fix) then **Slice 3** (dashboard).

### T9 · Student dashboard vs learner-priority target — *B, dedicated analysis*
Current top-to-bottom: header + CTAs → resume banner → flashcards-due pill →
guardian link-requests → gamification card → **4-up KPI stat row** →
two-column (Continue Learning list + "Your Progress" nested tiles + "Quick
Access" + notifications) → "My Downloads" **last**. Gaps: opens with
gamification + a KPI row the brief explicitly rejects; **no "Upcoming
Assignments / Deadlines" section exists for students**; **no "Recent Feedback /
Results" section** (only a bare notifications list); "Continue Learning" and the
resume banner are two disconnected treatments of the same idea, neither showing
current-lesson + % + last-activity + a real Continue button together; course
cards are crowded with a description paragraph + lesson counts and **miss
instructor / next-lesson / offline availability**; "Quick Access" re-adds the
third nav surface §4 deliberately removed; offline content is dead last instead
of prominent. Agent B's proposed order: **Continue Learning → Upcoming
Assignments & Deadlines → Current Courses → Downloaded / Offline Content →
Learning Progress → Recent Feedback & Results**, with gamification / flashcards /
guardian requests demoted to the right rail or context panel. → **Slice 3**.

### T10 · Responsive / overflow risk — *~20 findings, C/D/E*
- `presentations/editor.html:8` — `grid-template-columns: 170px 1fr 260px` with
  **no** mobile breakpoint → guaranteed horizontal overflow < 390px (P1).
- `chat/index.html` — `lg:grid-cols-[300px_1fr]` (not `minmax(0,1fr)`),
  `w-60`/`w-72`/`w-80 shrink-0` panels beside `flex-1` with no `min-w-0` and no
  mobile stacking.
- `courses/list.html` — filters only `flex-wrap`; no "Filters" disclosure / sheet.
- `admin_tools/demo_accounts.html` — `smart-table` **without** `al-table-cards`
  → 5-column horizontal scroll on phones.
- `library/detail.html` — `.al-page max-w-5xl` breaks the fluid-width
  page-container contract (§3).
- Non-system breakpoints: 700px (`media_viewer` / `pdf_viewer`), 900px
  (`lessons/player`), 860px + 1120px container (`index.html`).
→ **Slice 4** (catalog + lesson), **Slice 8** (editor, chat grid, breakpoints).

### T11 · Admin vs learning not visually separated — *E + B*
`teach/*` and `admin_tools/demo_accounts` reuse the learner accent, card system
and type scale; only a `font-mono` eyebrow signals context. `dashboard/index.html`
serves the learner CTAs + resume banner to admin / auditor / parent too. The
brief requires administrative functions to be visually distinct. → **Slice 1**
(a `data-workspace` shell treatment: muted band, distinct surface tint, no
change to the token set).

### T12 · Duplicated components — *A + B + C*
The AI-assistant UI (chips, voice-profile cards, TTS sliders, tool row) exists
as two near-identical implementations in `partials/ai_tutor_window.html` and
`partials/context_panel.html`; the pop-out titlebar is duplicated between
`ai_tutor_window.html` and `chat_window.html`; `dashboard/audit.html` duplicates
the `_dash_auditor.html` embed already at `/dashboard/`; `ai_tutor_window.html`
has two overlapping mobile CSS blocks; the lesson player carries three
overlapping nav surfaces (left outline + `.lp-dock` pill + in-content Prev/Next
cards — §4 removed the third surface). → **Slice 8** (extract shared partials).

### T13 · Missing surfaces — *E*
No student quiz-taking template (question hierarchy, progress, selected-answer
state, keyboard nav, submit confirmation, readable per-question feedback — none
exist; `question_scores: {}` is posted empty). No student assignment page. No
category chips on the course catalog (the brief requires them). → **Slice 5**
(quiz + assignment) and **Slice 4** (catalog chips).

### T14 · External CDN breaks offline-first — *E*
`labs/index.html:1578` loads `marked` + `dompurify` from `cdn.jsdelivr.net`
while its siblings are self-hosted; `livestream/watch.html:141` loads `hls.js`
from CDN. → **Slice 8** (self-host under `static/vendor/`).

## 6. P1 register (grouped)

**Non-token colour with no theme remap / contrast risk**
`base.html:653-655,1608,1623,1638` (FAB pink/magenta plates) ·
`base.html:601-606` (`.float-chat` teal `#0f766e`) ·
`chat_window.html:11,45,52` (`--chat-accent:#0f766e` themes the window) ·
`media_viewer.html:50` + `pdf_viewer.html:42` (`.on` state raw `#1d4ed8` /
`rgba(29,78,216,.4)`, active tab/button fails contrast in dark) ·
`_dash_student.html:238-239,279-283,327,332` · `_dash_teacher.html:35-36,106-107` ·
`_dash_admin.html:46-47,126,150-151` · `_dash_parent.html:18,26-27,116-117,147-150` ·
`_dash_auditor.html:45-46,82,130,153` (all `rose-500` / `purple-*`) ·
`index.html:20-35` (local palette, stale `--green:#15803d` / `--amber:#b45309`) ·
`courses/detail.html:239,373-375,782-783` · `lessons/player.html:62-581,776-785` ·
`chat/index.html:33,88-89,251,341,…` (`amber-*`, `red-*`, `violet-600`,
`border-[#3a3b40]`; `.al-att-chip--ai{color:#7c3aed}` 4th hue;
`.al-hdr-btn--primary` box-shadow) · `conference/index.html:24`
(`text-red-400` ≈ 2.9:1) · `livestream/host.html:64-69,114,121` ·
`livestream/watch.html:55-60,114` · `teach/grading.html:70,134-135,181,205`
(`red-500` on white ≈ 3.7:1) · `teach/index.html:148` · `labs/index.html:1450`
(`bg-surf` undefined → modal has no background).

**Keyboard / semantic control failures**
`lessons/player.html:648` (`.lpn-section` module toggle = `div @click`) ·
`_media_stage.html:608-615` (assignment dropzone = `div @click`) ·
`livestream/watch.html:52-53` (stream card = `div @click cursor-pointer`) ·
`_dash_student.html:15` (`<a href="#">` as button) ·
`teach/grading.html:45-52` (`role="tablist"` with no tabpanels) ·
notifications rows (div-as-button, D).

**Forms / labels**
`_dash_parent.html:10-11` + `_dash_auditor.html:101-102` (inputs with
placeholder only) · every `accounts/*` `<label>` has no `for`/`id` (D) ·
`library/manage` drawer placeholder-only with raw keys (D) · `polls`
question/options placeholder-only (D) · weak/absent focus ring platform-wide (D).

**States**
`dashboard/index.html` + all 6 partials (`catch {}`, no error state) ·
`courses/list.html:326-336` (error → "No courses found") ·
`courses/detail.html` (JS raw literals) · `polls` + `attendance` (no loading
state, D) · `presentations/editor.html:140-146` (no loading/error).

**Hierarchy / button hierarchy**
`dashboard/index.html:18-25` (two header actions, neither primary) ·
`_dash_student.html:13-128` + `_dash_teacher.html:9-65` (KPI row first) ·
`_dash_student.html:29-32` (green as primary fill; Decline not distinct) ·
`presentations/index.html:38-41` + `presentations/editor.html:44-64` (identical
action buttons, destructive Delete not distinct) · `livestream/host.html:64-121`
(three coloured primaries) · `teach/index.html:26-39` +
`admin_tools/demo_accounts.html:14-25` (admin surface = learner surface) ·
`_dash_student.html:156-185` (course cards crowded, missing instructor/next/offline).

**Responsive**
`presentations/editor.html:8` (fixed 430px of rails, no breakpoint) ·
`courses/list.html:129-163` (`backdrop-blur` on badges).

**i18n**
`dashboard/audit.html:2,8,9` (no `{% load i18n %}`) · `templates/index.html`
(no `{% load i18n %}`, whole page) · `notif_bell.html:149-151` +
`context_panel.html:491-503,621-624` (islands defined but unused) ·
`courses/detail.html` (large surface) · `offline.html` (whole file) ·
`attendance` primary action "Check in" is green (D).

**Shadows on resting surfaces**
`accounts/*` auth cards `shadow-2xl shadow-black/40` (D) · `chat/index.html:271,353`
(`shadow-sm` on sidebar + panels) · `ai_tutor/chat.html:44` (`shadow-sm` shell) ·
`courses/detail.html:322,341-342` + login/register/certificates submit buttons
(`shadow-lg shadow-sky/20`).

## 7. Reference-quality files — do **not** redesign

| File | Why it's the reference |
|---|---|
| `templates/courses/analytics.html` | Real loading skeleton, error state with back-link, empty state, sanctioned `.smart-table.al-table-cards` + `.card-hover`, correct top-down hierarchy, chart with `aria-label` + per-bar `<title>`, clean i18n island. Model for every data page. |
| `templates/teach/students.html` | Reference responsive table: `al-table-cards` + `data-label` on every cell, `overflow-x-auto`, `divide-y`, **real `<button>` row actions**, thead hierarchy, skeleton, dual empty states, confirm-on-destroy, i18n island. |
| `templates/dashboard/_dash_auditor.html` (activity-log table) | Only fully §10/§11-compliant table in the dashboards — the structural model; its problems are colour/state, not layout. |
| `templates/partials/pdf_viewer.html` | Best states coverage in the shell: explicit loading **and** failed state with a download fallback. Model for `media_viewer.html`. |
| `templates/partials/command_palette.html` | Gold-standard i18n (`{% trans as %}` + `{% i18n_script %}` island) + full keyboard nav. |
| `templates/schedule/index.html` | Exemplary month-grid keyboard/ARIA + phone→agenda fallback. |
| `templates/attendance/index.html` | Table *structure* is the reference (`smart-table` + `al-table-cards` + `data-label`). |
| `templates/lessons/_workspace_tabs.html` (empty-state copy) | Warm, specific, adult-appropriate: "No notes yet — your notes are private to you", "Be the first to ask!" — the tone model for Slice 7. |
| `base.html` token layer, elevation ladder, grid shell, skip-link/`<main>`, RM double-gate, `:focus-visible` | The foundation is correct; slices build on it. |

## 8. Recommended immediate hotfix (pre-program)

Ship P0-1/P0-2/P0-3 as one small PR **before** Slice 1 — they are WCAG-blocking,
isolated to two files, and need no design work:

- `chat/index.html` — add `aria-label` (translated) to every icon-only header
  and message-action button; bind `:aria-label` where the tip toggles.
- `_media_stage.html` — swap `#fca5a5` quiz/assignment error text for
  `var(--t-error)`.

Verify with `a11y_cwv_sweep.py` (target: `button-name` / `link-name` /
`color-contrast` unchanged-or-better) + `i18n_rtl_sweep.py`.

## 9. Remediation slice plan

Each slice = one spec → one implementation plan → parallel-subagent execution →
its own before/after verifier run → one PR to `main`. Token names stay `--t-*`
(the `--color-*` vocabulary from the brief is documented as a mapping in
`DESIGN_SYSTEM.md`, not migrated). Personality imagery is flat CSS/SVG only.

| Slice | Scope | Closes | Depends on |
|---|---|---|---|
| **1 · Tokens + global layout / nav** | Add missing semantic tokens (`--t-success/-warning/-error` fg+bg pairs, `--t-scrim`, on-gradient text tokens, floating-layer radius/elev vars); document `--color-*`→`--t-*` map. Page-header pattern partial (title → description → primary → status). Standardise h1 scale + `.al-page py-6/8`. Nav active-state token unification (`nav-active` vs `active` vs `{% block nav_* %}`), collapsed-rail `aria-label`/tooltip. `data-workspace` admin-surface treatment. | T8, T11, part of T1, T3 (floating layer) | audit |
| **2 · Primitives** | Button hierarchy (primary/secondary/ghost/**danger**) as classes + partials. Form field partial (label-above, required indicator, `.field-invalid` inline validation, `:focus-visible`). Card/surface pass (de-nest, kill resting shadows, 6px/4px radius). Status badge component (1px border + dot/icon + semantic **text**). Shared skeleton / empty / error partials. | T2, T3, T4, most of T6 | Slice 1 |
| **2b · Icon family** | Choose one open-source line-icon set; add `{% icon %}` tag; sweep-replace emoji + ad-hoc SVG. | T5 | Slice 1 |
| **3 · Student dashboard** | Reorder to the learner-priority list (T9). Build the "Continue Learning" component (course, lesson, %, last activity, Continue). Slim course cards (title, instructor/institution, progress, next action, offline badge). Add "Upcoming Assignments & Deadlines" + "Recent Feedback & Results". Drop "Quick Access". Demote gamification/flashcards/guardian to the rail. | T9, part of T8 | Slices 1, 2, 2b |
| **4 · Catalog + learning pages** | Catalog: category chips, mobile filter sheet, de-marketplace the cards (no lift/zoom/gradient/blur), real error state. Lesson player + `_media_stage` + `_workspace_tabs`: migrate the inline-CSS colour/radius to tokens, remove the redundant nav surface, `div→button` module headers, de-decorate content, extend the RM block. | part of T1, T2, T6, T10, T13 (chips) | Slices 1, 2, 2b |
| **5 · Assignments + quizzes** | Build the student quiz-taking template (question hierarchy, progress, selected-answer state, keyboard nav, submit confirmation, per-question feedback). Build the student assignment page. Restrained status in `grading` (badge + icon + text; fix the tablist). | T13, part of T4/T6 | Slices 1, 2, 2b |
| **6 · Offline / low-bandwidth UX** | Rebuild `offline.html` (localise, dark, AA). Plain-language network-state vocabulary ("Available offline", "Saved on this device", "Will sync when you reconnect") replacing jargon. Download-progress + quality-option (Best / Data Saver / Audio only / Transcript) presentation. Status not by colour alone. | T7 (offline.html), brief §"Offline UX" | Slices 1, 2 |
| **7 · Educational personality** | Flat on-brand SVG spot illustrations for empty states + milestones; encouraging-but-professional microcopy pass (kill "No records found."); course-completion moment. Tone model = `_workspace_tabs.html`. | brief §"Educational Personality" | Slices 2, 2b |
| **8 · Responsive + a11y sweep + cleanup** | `presentations/editor` responsive; `chat/index` grid + `min-w-0`; non-system breakpoints → system. Remaining touch-target + focus + heading-order + i18n-leak fixes. Extract duplicated partials (T12). Self-host CDN JS (T14). Remove dead CSS (`.bnav-fab`, `[data-theme=dark] .chat-md a`, etc.). Final `a11y_cwv_sweep` + `i18n_rtl_sweep` + full pytest. | T6 residue, T7 residue, T10 residue, T12, T14 | all prior |

**Note — T7 (i18n) may be pulled forward** as its own slice between 1 and 2
given the project's i18n verifier gate; the `audit.html` / `index.html` missing
`{% load i18n %}` and the unused-island bugs are cheap and high-value.

## 10. Regression gates (every slice)

- `venv/Scripts/python.exe a11y_cwv_sweep.py` — target rules → 0 nodes, no new
  violations (needs `seed_role_accounts.py` + a running server + `axe.min.js`).
- `venv/Scripts/python.exe i18n_rtl_sweep.py` — 234/234 (or the seeded-data
  subset), zero horizontal overflow 320–1920px.
- `venv/Scripts/python.exe i18n_coverage_verify.py` — no `fr` canary phrases,
  `ar` dir/overflow clean.
- `python tailwind_build_verify.py` — after any `templates/**` or
  `static/js/**` utility-class change: `npm run build:css`, bump `?v=` on the
  `<link>` in `base.html`, commit `static/css/tailwind.css`.
- `venv/Scripts/python.exe -m pytest` — full suite green (baseline 522/0, one
  known `test_content_variants` flake).
- Light / Dark / High Contrast screenshot pairs on touched surfaces —
  no-regression.

## 11. Deliberate exceptions to `DESIGN_SYSTEM.md` (already sanctioned; carry forward)

- `templates/accounts/auth_base.html` still on the Tailwind Play CDN with a
  divergent `green #047857` and no `success`/`warning` tokens (§13 "Known
  gap"); `sw.js` `CDN_ORIGINS` tracks it. Fold onto the built stylesheet in
  Slice 2 (it owns the auth-form pass).
- `#1d4ed8` literal in `lessons/player.html` ribbon + `labs/index.html`
  `.labs-top-primary` — documented AA rationale (the `--t-primary` dark/contrast
  values fail AA on those specific white fills). Keep; annotate.
- Presenter stages (`presentations/present.html`, `editor.html` canvas) may stay
  dark-literal, but their **bar controls** move to `--t-*`.
- Native-script language names are intentionally not translated (§12.1).
- CSV export header rows hard-coded English (data interchange, not UI).
