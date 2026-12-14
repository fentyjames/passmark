# Translation review workflow

## How strings get into the app

1. Developers wrap user-facing text in `{% trans %}` / `{% blocktrans %}`
   (templates) or feed it to Alpine via `{% i18n_bundle %}` (see
   `apps/core/templatetags/al_i18n.py`).
2. `python manage.py makemessages -l fr -l kri -l ar -i venv -i staticfiles`
   extracts the literals into `locale/<lang>/LC_MESSAGES/django.po`.
3. `python manage.py bootstrap_translations --lang fr` fills every empty `msgstr`
   with a machine translation from the local Ollama model, **flags each one
   `#, fuzzy`**, and compiles `django.mo` (fuzzy entries are stripped from the
   `.mo` copy so they still display while flagged).

A `fuzzy` entry means: *shown to users, but not yet reviewed by a human.*

> ⚠️ **Never run `bootstrap_translations` against `ar`/`kri` without
> `--compile-only`.** `_needs_translation()` treats *any* entry with an empty
> `msgstr` as work to do — not just newly-added ones. `ar` and `kri` carry
> hundreds of pre-existing empty entries by design (English-fallback until a
> human translates them, see below), so an unscoped `--lang fr,kri,ar` (or
> the no-`--lang` default, which is the same three languages) kicks off an
> **hours-long, uncontrolled background retranslation of the entire ar/kri
> backlog** via Ollama — not just the strings you just added. See *Admin
> Console Slice 1 batch* below for the incident this caused and how it was
> reverted. The safe commands are `bootstrap_translations --lang fr`
> (translate only `fr`, which is meant to be fully translated) and
> `bootstrap_translations --lang ar,kri --compile-only` (recompile `.mo`
> from whatever's already in the `.po`, with zero Ollama calls, zero risk of
> retranslating the backlog).

## Reviewing a language (native speaker)

Requirements: `pip install polib` or [Poedit](https://poedit.net/).

### With Poedit

1. Open `locale/fr/LC_MESSAGES/django.po`.
2. Poedit lists fuzzy entries in orange. For each: fix the translation if
   needed, then **remove the "Needs work / fuzzy" flag** (Edit menu, or the
   toolbar toggle).
3. Save. Poedit compiles `django.mo` automatically.

### With a plain editor

1. Edit `msgstr` values under `#, fuzzy` entries in `django.po`.
2. Delete the `#, fuzzy` line above each entry you've approved.
3. Recompile: `python manage.py bootstrap_translations --lang fr --compile-only`.

## Adding a brand-new translation from scratch

Leave `msgstr ""` and do **not** run `bootstrap_translations` for that language —
run `--compile-only` so untranslated strings fall back to English.

## Checklist per language

- [ ] Every `#, fuzzy` reviewed and flag cleared
- [ ] Placeholders (`%s`, `%(name)s`, `{count}`) preserved exactly
- [ ] Plural forms correct for the language (`nplurals` in the `.po` header)
- [ ] No English left in `msgstr`
- [ ] UI checked at the page level — run the app with that language and walk the
      12 in-scope surfaces; watch for text truncation / overflow (also catchable
      early with the `xx` pseudolocale: `bootstrap_translations --pseudo`)
- [ ] `python i18n_coverage_verify.py` passes

## Strings already flagged for native review — slice 1 (2026-08-29)

Spotted while running `i18n_rtl_sweep.py` / `i18n_coverage_verify.py`. These are
machine-translation quality problems only — **no application-code fix is needed or
wanted**; fix them in the `.po` during the native-speaker pass and clear the
`#, fuzzy` flag.

### Arabic (`locale/ar/LC_MESSAGES/django.po`)

| `msgid` (approx.) | Current `msgstr` problem | Notes |
|---|---|---|
| sync-status footer strings ("Data synced" / "All systems operational" / "Synced") | rendered as **`同步数据`** (Chinese, "synchronize data") | wrong-language MT output; retranslate to Arabic |
| `Analytics` (sidebar nav item) | renders as **`Isond`** / `lsond` (Latin garble, not Arabic) | retranslate to `التحليلات` |
| `Teach` (nav link) vs the "Teaching" section header | both collapse to **`تعليم`** (`ميلعت` reversed in the RTL screenshot) — collision | give the nav link a distinct term, e.g. `التدريس` for the link |
| Many buttons still English ("Ask AI Tutor", "Browse Courses", "New channel", "Requests", "Chats", "Menu", "Back", …) | expected — `ar` is English-fallback by design right now | translate opportunistically during the pass |

### French (`locale/fr/LC_MESSAGES/django.po`)

| `msgid` | Current `msgstr` | Problem |
|---|---|---|
| `Select a room to start chatting` | `Sélectionnez une chambre pour commencer à chat` | `chambre` = bedroom (want `un salon` / `une conversation`); `à chat` is not conjugated → `pour commencer à discuter` |

The French catalog is otherwise machine-translated end-to-end and every `#, fuzzy`
entry still needs a human pass (see the checklist above).

## Strings already flagged for native review — slice 1b / teach (2026-08-29)

Spotted while machine-translating `teach/*`. Same rule: fix in the `.po` during the
native pass, no app-code change.

### French (`locale/fr/LC_MESSAGES/django.po`)

| `msgid` | Current `msgstr` | Problem |
|---|---|---|
| `Course Builder` | `Construteur de cours` | typo — should be `Constructeur de cours` |
| `Restart Kernel` | `Rebooter le noyau` | anglicism — prefer `Redémarrer le noyau` |
| `Who can see this notebook?` | `Qui peut voir ce cahier ?` | `cahier` = school exercise book; the app renders "notebook" elsewhere as `Bloc-notes` (`New Notebook` → `Nouveau Bloc-notes`) — make the term consistent across `labs/*` |

## Strings already flagged for native review — slice 1b-D part 2 / Code Labs JS (2026-08-29)

Spotted while machine-translating the **`djangojs`** catalog for `static/js/labs/labs-app.js`
(toasts, SweetAlert dialogs, `kernelLabel` / `scopeChip` / `envLabel` / `relTime`).
These live in `locale/fr/LC_MESSAGES/**djangojs**.po` (not `django.po`) and are all
`#, fuzzy`. Fix in the `.po` during the native pass — no app-code change.

| `msgid` | Current `msgstr` | Problem |
|---|---|---|
| `Python ready` | `Prêt à Python` | word order — `Python prêt` (kernel-status pill; keep it short) |
| `Delete this notebook?` | `Supprimer ce cahier ?` | same `cahier` vs `Bloc-notes` inconsistency as the `django.po` row above — pick one term for "notebook" across `django.po` **and** `djangojs.po` |
| `%(n)sm ago` / `%(n)sh ago` / `%(n)sd ago` / `%(n)smo ago` / `%(n)sy ago` | `Il y a %(n)sm` … | compact relative-time tokens; confirm the abbreviations read naturally in French (`il y a 5 min` / `5 h` / `5 j`) and stay short enough for the history list |
| `Available offline ✓` | machine output | keep the trailing `✓` glyph; verify the phrasing (`Disponible hors ligne ✓`) |

The whole `djangojs` catalog (148 entries — the pre-existing 44 chrome strings plus the
new Labs ones) was machine-translated in this pass; every entry still needs the human
review described in the checklist above.

---

## Translation QA task (opened 2026-09-02)

i18n slices 1 + 1b are merged to `main` (PRs #2, #3). Every non-English string a
user sees today is **machine-translated and `#, fuzzy`** — displayed, but never
checked by a person. This task is the human pass. No application-code changes are
in scope; all edits happen in `locale/**/*.po`.

### Current catalog state

| Catalog | Entries | `#, fuzzy` (unreviewed) | Still empty → English fallback |
|---|---|---|---|
| `locale/fr/LC_MESSAGES/django.po` | 1676 | ~1676 | 52 |
| `locale/fr/LC_MESSAGES/djangojs.po` | 148 | 148 | 5 |
| `locale/ar/LC_MESSAGES/django.po` | 1676 | 198 | 1485 |
| `locale/kri/LC_MESSAGES/django.po` | 1676 | 678 | 1008 |

`fr` is the only locale intended to be fully translated. `ar` and `kri` are
English-fallback by design right now — only their already-populated entries need
review.

### Priority order

1. **`ar` — fix the actively-wrong entries first (small, ~198 entries).**
   Several `ar` `msgstr` values are *worse than the English fallback*: the
   `同步数据` Chinese output in the sync-status strings, the `Isond` / `lsond`
   garble for `Analytics`, the `Teach` / "Teaching" collision. See the Arabic
   table under *slice 1*. Retranslate or, if no native reviewer is available,
   **blank the bad `msgstr` and clear its `#, fuzzy`** so the string falls back
   to English instead of showing garbage.
2. **`fr` — the ~20 specifically flagged strings.** Every French table in this
   doc (slices 1, 1b, 1b-D). Quick, high-visibility wins: `Course Builder` typo,
   `chambre` → `salon`, `cahier` vs `Bloc-notes` consistency, `Prêt à Python`
   word order, compact relTime abbreviations.
3. **`fr` — triage pass on high-traffic surfaces.** Walk `base.html` chrome, the
   dashboards, course list/detail, and the chat shell with `?lang=fr`; fix and
   un-fuzzy what those pages show. The long tail (labs internals, presentations,
   livestream) can stay fuzzy and be scheduled as a follow-up.
4. **`kri` — 678 fuzzy entries.** Lowest priority; English-fallback is acceptable
   in the interim.

### Per-language procedure

Use Poedit, or a plain editor + `manage.py bootstrap_translations --lang <l> --compile-only`
to recompile. Full steps and the acceptance checklist are in
*Reviewing a language (native speaker)* and *Checklist per language* above. In
short: fix `msgstr`, delete the `#, fuzzy` line, keep every `%(name)s` / `{count}`
placeholder and trailing glyph (`✓`) intact, recompile the `.mo`, then run
`python i18n_coverage_verify.py` (expects a live server on `:8021`).

### Done when

- [ ] `ar`: all 198 populated entries reviewed or blanked-to-fallback; zero
      non-Arabic output remains
- [ ] `fr`: every flagged string in this doc fixed and un-fuzzied
- [ ] `fr`: high-traffic surfaces (checklist item above) walked at `?lang=fr` and
      clean
- [ ] `i18n_coverage_verify.py` and `i18n_rtl_sweep.py` still green
- [ ] Remaining `fr` fuzzy count recorded here as the follow-up backlog size

---

## Slice 1.5 batch (2026-09-06)

Slice 1.5 (i18n leak remediation — audit T7) wrapped the last unwrapped
learner-facing surfaces and moved backend-enum labels + client relative-time
strings onto the island/`ngettext` mechanisms. Running `al_makemessages
--lang fr,ar,kri` then the `djangojs` sync afterwards extracted **201 new
`django`-domain msgids** and brought the **`ar`/`kri` `djangojs` catalogs
up from 35 → 154 entries** (they had never been synced past an early slice).

**All new entries are English-fallback (`msgstr ""`) except one:** the
`/library/` offline-count plural was translated into French this slice
(`%(counter)s ressource disponible hors ligne` / `…ressources disponibles
hors ligne`). `ar` and `kri` stay English-fallback by design.

### New untranslated `fr` `django` msgids by surface

| Surface | New msgids | Notes |
|---|---:|---|
| `templates/index.html` (landing page) | 147 | Slice 1.5 Task 6 — full wrap. Hero, problem/solution, capabilities, stats, deployment, audience personas, field-report quotes, CTA, footer. Three testimonial quotes are `{% blocktrans %}` blocks. |
| `templates/library/*` + `apps/library/views_web.py` | ~40 | **Not Slice 1.5 work** — pre-existing wrapped strings (library-management slice) that were missing from the catalog because `al_makemessages` had not been run since. Now captured with English fallback; no behaviour change. |
| `base.html` enum labels + chrome | 9 | `Assignment`, `Created`, `Updated`, `Viewed`, `Signed in/out`, `In progress`, `Super admin`, `Workspace sidebar`. Task 1 `AL_ENUMS` island labels + a landmark label. |
| `templates/accounts/login.html`, `templates/courses/list.html` | 4 | Pre-existing wrapped strings (`Show/Hide password`, `Filter by level`, `Sort courses`), same catalog-staleness cause. |
| `dashboard/audit.html`, `context_panel.html` | 2 | Task 5 audit-dashboard title/subtitle + a Task-4-adjacent landmark label. |

### Newly obsoleted (`#~`) — 15 entries, all languages

Four are the number+fragment strings Slice 1.5 Task 7 deliberately removed
(` cards due`, `-day streak`, ` students`, ` of `). Eleven are genuinely
dead msgids from earlier-slice copy changes (`My Certificates` → reworded
to `Certificates` / `Your completed courses and their certificates.`;
`resources available offline` plain → superseded by the `{% blocktrans
count %}` form; ellipsis-char changes on a few search placeholders).
Their translations are preserved in the `#~` blocks. No live string lost
its translation (verified via polib old-vs-new: 0 `msgstr` values changed
to a different non-empty value in any of `fr`/`ar`/`kri`).

### QA priority for this batch

1. **`fr` landing page** (`?lang=fr` on `/`) — 147 strings, highest visibility,
   the public front door. Machine-translate + human review.
2. **`fr` library pages** (`/library/`, `/library/<id>/`, `/library/manage/`) —
   ~40 strings, already shipped in English, now catalog-visible.
3. `ar`/`kri` stay English-fallback (per the project's standing i18n policy);
   the `djangojs` catalog top-up is structural only.

---

## Admin Console Slice 1 batch (2026-09-11)

The new `/admin-tools/certificates/` and `/admin-tools/courses/` pages added
22 new strings (`templates/admin_tools/certificates.html`,
`templates/admin_tools/courses.html`, and one string in `base.html`,
`"Revoked"`). `fr` was machine-translated + `#, fuzzy` per the usual
workflow; `ar`/`kri` are English-fallback, per design, same as every prior
batch.

### Incident: unscoped `bootstrap_translations` contaminated `kri`

The task that regenerated these catalogs ran the plain
`bootstrap_translations` command (all three languages, no `--lang`
restriction) — the exact hazard now called out at the top of this doc. It
retranslated not just the 22 new strings but **108 unrelated, pre-existing
`kri` entries** that were empty (English-fallback) before this batch, and
kept running as an orphaned background process for over three hours after
the implementing task had already committed and moved on — some of that
contamination landed inside the commit itself, because the command
checkpoints its `.po` to disk every 10 translated entries.

This was caught by a whole-branch final review, not by the per-task review
(the per-task check only verified the `.po`'s *entry count*, not the
content of every `msgstr`). Fix: every `kri` entry that was empty
immediately before this batch was programmatically reverted back to empty
(matched against the pre-batch catalog, msgid by msgid) and `kri.mo`
recompiled with `--compile-only`. Verified via `polib`: 0 keys added or
removed by the revert, and a sample of legitimately pre-existing `kri`
translations (unrelated to this incident) confirmed byte-identical
before/after.

**Takeaway for the next i18n batch:** use `bootstrap_translations --lang fr`
to translate, then `bootstrap_translations --lang ar,kri --compile-only` if
`ar`/`kri`'s `.mo` needs recompiling for any reason (e.g. obsolete-entry
cleanup) — never the bare multi-language form. This doc's *How strings get
into the app* section above has been corrected to show the safe command.

### Current catalog state (as of this batch)

| Catalog | Entries | `#, fuzzy` (unreviewed) | Still empty → English fallback |
|---|---|---|---|
| `locale/fr/LC_MESSAGES/django.po` | 1937 | 1936 | 0 |
| `locale/ar/LC_MESSAGES/django.po` | 1937 | 192 | 1743 |
| `locale/kri/LC_MESSAGES/django.po` | 1937 | 662 | 1273 |

(`fr`'s fuzzy count is effectively "everything" because no human pass has
happened yet since slice 1 opened this task on 2026-09-02 — the backlog has
only grown as more slices ship, it has not shrunk. The `ar`/`kri` fuzzy
counts, 192/662, are unchanged by this batch — confirming the revert above
left the pre-existing backlog exactly where it was.)

### QA priority for this batch

No new priority beyond the existing backlog (§ *Priority order* above) — 22
strings on two low-traffic admin-only pages don't warrant jumping the
queue. Fold them into whichever `fr` pass eventually reaches "admin
consoles" in the surface walk.

## Student dashboard Slice 2 batch (2026-10-19)

New msgids, empty in fr/ar/kri (English fallback until reviewed):
- django: "Valid", "All certificates →", "All requirements met", "Certificate earned",
  "Completed %(date)s", "Completed Courses", "Finish a course to earn your first certificate",
  "Verify certificate for %(course)s", "View all →".
  (The existing "View Course" and "Verify" msgids gained a dashboard reference only; their
  translations are unchanged.)
- djangojs: "%(done)s / %(total)s lesson(s)", "%s graded quiz/quizzes to pass",
  "%s assignment(s) to submit", "%s assignment(s) awaiting grading",
  "Avg. quiz score %s", "Score %s".
- Removed from the dashboard (entry kept, now referenced only by teach templates): " lessons".

Translator note: keep the translated "Verify" inside the translated
"Verify certificate for %(course)s" (WCAG 2.5.3 label-in-name).

## Student dashboard Slice 3 batch (2026-10-20)

New msgids, empty in fr/ar/kri (English fallback until reviewed):
- django: "Next step in %(category)s", "More in %(category)s", "Popular at your school",
  "Recommended for you", "Skills to grow next".
- Not new: "Beginner", "Intermediate" and "Advanced" now also back the `level_*` AL_ENUMS
  keys in base.html; their existing translations moved unchanged.
- djangojs: "%s course" / "%s courses", "Category: %s", "Category",
  "Remove category filter: %s".

## ClamAV upload scanning batch (2026-10-20)

New django msgids, empty in fr/ar/kri (English fallback until reviewed):
"%(name)s" was blocked because it contains malware (%(signature)s).;
"File scanning is unavailable, so uploads are paused. Please try again later.";
"Virus scanner"; and the three admin-dashboard scanner banners
("Virus definitions are %(days)s days old. …", "Virus definitions are out of date, …",
"The virus scanner isn't responding, …", "Upload virus scanning is turned off on this server …").
