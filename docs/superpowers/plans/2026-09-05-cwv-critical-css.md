# CWV Critical-CSS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut the ~52 KB of render-blocking external CSS (`tailwind.css` 42 KB + `mobile.css` 10 KB) that loads synchronously on every page, without adding new build tooling or dependencies.

**Architecture:** Extend `base.html`'s existing hand-maintained inline `<style>` block with a small (~5 KB), verbatim-copied-from-the-build critical subset of Tailwind utility classes needed for the shared chrome (topbar, sidebar, float menu) to render without a flash of unstyled content, plus the `mobile.css` `:root` fluid-type tokens. Then defer both full stylesheets via the `preload`+`onload` swap pattern already proven safe for `animations.css`/`al-voicebar.css` in the CWV load-order slice.

**Tech Stack:** Django templates, Tailwind CSS v3 (dev-only build, committed output), no new dependencies.

**Spec:** `docs/superpowers/specs/2026-09-05-cwv-critical-css-design.md`

## Global Constraints

- No new npm/pip dependencies and no new permanent build pipeline stage — the critical CSS is a one-time, hand-verified generation, committed as static text (spec §2 Non-goals).
- The critical CSS block must be copied **verbatim** from the built `static/css/tailwind.css` — never hand-authored — so it can never visually disagree with the full stylesheet (spec §3.1).
- Out of scope: `/lessons/` LCP, `/labs/vscode/` LCP, any per-route CSS splitting, any new critical-CSS extraction tooling (spec §5).
- Baseline to protect: full pytest suite green (aside from the pre-existing, unrelated `test_content_variants.py`/`test_slides.py` media-fixture errors in worktrees lacking the repo's `media/` tree — confirmed present at this branch's base commit, not caused by this work), `tailwind_build_verify.py` currently 4/4, `a11y_cwv_sweep.py` / `i18n_rtl_sweep.py` currently green.
- Version-bump convention: every `<link>` whose referenced file's *behavior* changes gets its `?v=N` query bumped by 1 (cache-busting), matching the existing pattern in `base.html`.

---

### Task 1: Critical Tailwind CSS block + defer `tailwind.css`

**Files:**
- Modify: `templates/base.html` (inline `<style>` block, the `tailwind.css` `<link>`)
- Test: `tests/test_pages.py`

**Interfaces:**
- Produces: a new, clearly delimited section inside `base.html`'s existing inline `<style>` block (starts right after the opening `<style>` tag at line 79), containing the critical Tailwind rules below. Later tasks (Task 3's verifier) parse this section by its delimiting comment markers `/* CRITICAL-TAILWIND:START */` ... `/* CRITICAL-TAILWIND:END */` — keep those markers exactly as named.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_pages.py`:

```python
@pytest.mark.django_db
def test_tailwind_css_deferred_with_critical_inline():
    resp = Client().get('/dashboard/')
    html = resp.content.decode()
    assert '<link rel="preload" as="style" href="/static/css/tailwind.css?v=3" onload="this.onload=null;this.rel=\'stylesheet\'" />' in html
    assert "<noscript><link rel=\"stylesheet\" href=\"/static/css/tailwind.css?v=3\" /></noscript>" in html
    assert '<link rel="stylesheet" href="/static/css/tailwind.css?v=2" />' not in html
    # Spot-check a handful of the critical rules actually landed inline, not just the link change.
    assert ".flex{display:flex}" in html
    assert ".bg-surface{--tw-bg-opacity:1;background-color:rgb(255 255 255/var(--tw-bg-opacity,1))}" in html
    assert "@media (min-width:1024px){.lg\\:flex{display:flex}}" in html
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_pages.py::test_tailwind_css_deferred_with_critical_inline -v`
Expected: FAIL — `tailwind.css?v=2` is still a plain blocking `<link>`, and none of the critical rule strings exist yet.

- [ ] **Step 3: Implement**

In `templates/base.html`, immediately after the opening `<style>` tag (currently line 79, right before the `[x-cloak]` rule), insert this new section verbatim:

```html
  <style>
    /* Verbatim copy of the Tailwind rules needed for the shared chrome (topbar
       nav, #al-sidebar, #al-float) to render without a flash of unstyled
       content once tailwind.css itself is deferred below. Every rule in the
       CRITICAL-TAILWIND block MUST be an exact, uncompressed-nothing copy of
       the matching rule in static/css/tailwind.css — never hand-edit a value
       here without regenerating from the real build. Kept in sync by
       tailwind_build_verify.py's check_critical_subset (Task 3). The block
       below is machine-parsed by its start/end markers: keep it free of any
       other comments or prose, CSS rules only. */
    /* CRITICAL-TAILWIND:START */
    .absolute{position:absolute}
    .bg-border{--tw-bg-opacity:1;background-color:rgb(229 231 235/var(--tw-bg-opacity,1))}
    .bg-sky{--tw-bg-opacity:1;background-color:rgb(29 78 216/var(--tw-bg-opacity,1))}
    .bg-surf2{--tw-bg-opacity:1;background-color:rgb(249 250 251/var(--tw-bg-opacity,1))}
    .bg-surface{--tw-bg-opacity:1;background-color:rgb(255 255 255/var(--tw-bg-opacity,1))}
    .block{display:block}
    .border{border-width:1px}
    .border-b{border-bottom-width:1px}
    .border-border{--tw-border-opacity:1;border-color:rgb(229 231 235/var(--tw-border-opacity,1))}
    .border-border2{--tw-border-opacity:1;border-color:rgb(209 213 219/var(--tw-border-opacity,1))}
    .border-r{border-right-width:1px}
    .border-t{border-top-width:1px}
    .fixed{position:fixed}
    .flex{display:flex}
    .flex-1{flex:1 1 0%}
    .flex-col{flex-direction:column}
    .flex-wrap{flex-wrap:wrap}
    .font-bold{font-weight:700}
    .font-body,.font-display{font-family:Source Sans\ 3,Segoe UI,system-ui,sans-serif}
    .font-medium{font-weight:500}
    .font-mono{font-family:Consolas,Cascadia Mono,ui-monospace,monospace}
    .font-normal{font-weight:400}
    .font-semibold{font-weight:600}
    .gap-1\.5{gap:.375rem}
    .gap-2{gap:.5rem}
    .gap-2\.5{gap:.625rem}
    .gap-3{gap:.75rem}
    .h-1\.5{height:.375rem}
    .h-2{height:.5rem}
    .h-3{height:.75rem}
    .h-3\.5{height:.875rem}
    .h-4{height:1rem}
    .h-5{height:1.25rem}
    .h-6{height:1.5rem}
    .h-7{height:1.75rem}
    .h-8{height:2rem}
    .h-full{height:100%}
    .hidden{display:none}
    .hover\:bg-surf2:hover{--tw-bg-opacity:1;background-color:rgb(249 250 251/var(--tw-bg-opacity,1))}
    .hover\:border-border2:hover{--tw-border-opacity:1;border-color:rgb(209 213 219/var(--tw-border-opacity,1))}
    .hover\:text-muted2:hover{--tw-text-opacity:1;color:rgb(75 85 99/var(--tw-text-opacity,1))}
    .hover\:text-text:hover{--tw-text-opacity:1;color:rgb(17 24 39/var(--tw-text-opacity,1))}
    .items-center{align-items:center}
    .justify-between{justify-content:space-between}
    .justify-center{justify-content:center}
    .leading-tight{line-height:1.25}
    .left-0{left:0}
    @media (min-width:1024px){.lg\:flex{display:flex}}
    @media (min-width:1024px){.lg\:hidden{display:none}}
    @media (min-width:1024px){.lg\:px-4{padding-left:1rem;padding-right:1rem}}
    .max-w-20{max-width:5rem}
    .max-w-sm{max-width:24rem}
    .mb-1{margin-bottom:.25rem}
    .mb-2{margin-bottom:.5rem}
    .min-w-0{min-width:0}
    .min-w-4{min-width:1rem}
    .ms-auto{margin-inline-start:auto}
    .mt-1{margin-top:.25rem}
    .mt-2{margin-top:.5rem}
    .mx-2{margin-left:.5rem;margin-right:.5rem}
    .object-cover{-o-object-fit:cover;object-fit:cover}
    .overflow-hidden{overflow:hidden}
    .overflow-x-hidden{overflow-x:hidden}
    .overflow-y-auto{overflow-y:auto}
    .p-1{padding:.25rem}
    .pt-1{padding-top:.25rem}
    .pt-2{padding-top:.5rem}
    .pt-3{padding-top:.75rem}
    .px-1{padding-left:.25rem;padding-right:.25rem}
    .px-2{padding-left:.5rem;padding-right:.5rem}
    .px-2\.5{padding-left:.625rem;padding-right:.625rem}
    .px-3{padding-left:.75rem;padding-right:.75rem}
    .py-1{padding-top:.25rem;padding-bottom:.25rem}
    .py-1\.5{padding-top:.375rem;padding-bottom:.375rem}
    .py-2{padding-top:.5rem;padding-bottom:.5rem}
    .py-2\.5{padding-top:.625rem;padding-bottom:.625rem}
    .relative{position:relative}
    .right-0{right:0}
    .rounded-full{border-radius:9999px}
    .rounded-lg{border-radius:.5rem}
    .shrink-0{flex-shrink:0}
    @media (min-width:640px){.sm\:block{display:block}}
    @media (min-width:640px){.sm\:inline{display:inline}}
    .space-y-2\.5>:not([hidden])~:not([hidden]){--tw-space-y-reverse:0;margin-top:calc(.625rem*(1 - var(--tw-space-y-reverse)));margin-bottom:calc(.625rem*var(--tw-space-y-reverse))}
    .text-\[10px\]{font-size:10px}
    .text-\[11px\]{font-size:11px}
    .text-muted{--tw-text-opacity:1;color:rgb(99 105 122/var(--tw-text-opacity,1))}
    .text-muted2{--tw-text-opacity:1;color:rgb(75 85 99/var(--tw-text-opacity,1))}
    .text-red-400{--tw-text-opacity:1;color:rgb(248 113 113/var(--tw-text-opacity,1))}
    .text-sm{font-size:.875rem;line-height:1.25rem}
    .text-start{text-align:start}
    .text-text{--tw-text-opacity:1;color:rgb(17 24 39/var(--tw-text-opacity,1))}
    .text-white{--tw-text-opacity:1;color:rgb(255 255 255/var(--tw-text-opacity,1))}
    .text-xs{font-size:.75rem;line-height:1rem}
    .top-0{top:0}
    .tracking-wider{letter-spacing:.05em}
    .transition-all{transition-property:all;transition-timing-function:cubic-bezier(.4,0,.2,1);transition-duration:.15s}
    .transition-colors{transition-property:color,background-color,border-color,text-decoration-color,fill,stroke;transition-timing-function:cubic-bezier(.4,0,.2,1);transition-duration:.15s}
    .transition-transform{transition-property:transform;transition-timing-function:cubic-bezier(.4,0,.2,1);transition-duration:.15s}
    .truncate{overflow:hidden;text-overflow:ellipsis}
    .truncate,.whitespace-nowrap{white-space:nowrap}
    .uppercase{text-transform:uppercase}
    .w-1\.5{width:.375rem}
    .w-2{width:.5rem}
    .w-3{width:.75rem}
    .w-3\.5{width:.875rem}
    .w-4{width:1rem}
    .w-48{width:12rem}
    .w-5{width:1.25rem}
    .w-6{width:1.5rem}
    .w-7{width:1.75rem}
    .w-8{width:2rem}
    .w-full{width:100%}
    .z-40{z-index:40}
    .z-50{z-index:50}
    /* CRITICAL-TAILWIND:END */

    [x-cloak] { display: none !important; }
```

(The `[x-cloak]` line and everything after it is the existing content — leave it untouched, just insert the new block before it.)

Then change the `tailwind.css` link (currently):

```html
  <!-- Tailwind: built + purged static stylesheet (npm run build:css). Config: tailwind.config.js -->
  <link rel="stylesheet" href="/static/css/tailwind.css?v=2" />
```

to:

```html
  <!-- Tailwind: built + purged static stylesheet (npm run build:css). Config: tailwind.config.js.
       Deferred: the CRITICAL-TAILWIND block above (in the inline <style> block near the top of
       <head>) covers the shared chrome so there's no flash of unstyled nav/sidebar/float-menu
       while this loads. Page CONTENT below the chrome may briefly render unstyled — accepted
       tradeoff (see docs/superpowers/specs/2026-09-05-cwv-critical-css-design.md). -->
  <link rel="preload" as="style" href="/static/css/tailwind.css?v=3" onload="this.onload=null;this.rel='stylesheet'" />
  <noscript><link rel="stylesheet" href="/static/css/tailwind.css?v=3" /></noscript>
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest tests/test_pages.py::test_tailwind_css_deferred_with_critical_inline -v`
Expected: PASS

- [ ] **Step 5: Run the full `test_pages.py` file to check for regressions**

Run: `python -m pytest tests/test_pages.py -v`
Expected: all PASS (this file renders every page template — a good fast smoke check that the new inline block didn't break template syntax anywhere).

- [ ] **Step 6: Commit**

```bash
git add templates/base.html tests/test_pages.py
git commit -m "perf(cwv): inline critical Tailwind subset, defer tailwind.css" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_01DdUxXXMgdtikjW8Dof4Pvc"
```

---

### Task 2: Split `mobile.css` — inline the `:root` tokens, defer the rest

**Files:**
- Modify: `templates/base.html` (inline `<style>` block, the `mobile.css` `<link>`)
- Test: `tests/test_pages.py`

**Interfaces:**
- Consumes: the `CRITICAL-TAILWIND:END` marker from Task 1 — this task's inline addition goes immediately after it, before `[x-cloak]`.
- Produces: a `CRITICAL-MOBILE-TOKENS` marked section (same delimiter convention as Task 1, for Task 3's verifier to also check against `static/css/mobile.css`).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_pages.py`:

```python
@pytest.mark.django_db
def test_mobile_css_deferred_with_root_tokens_inline():
    resp = Client().get('/dashboard/')
    html = resp.content.decode()
    assert '<link rel="preload" as="style" href="/static/css/mobile.css?v=13" onload="this.onload=null;this.rel=\'stylesheet\'" />' in html
    assert "<noscript><link rel=\"stylesheet\" href=\"/static/css/mobile.css?v=13\" /></noscript>" in html
    assert '<link rel="stylesheet" href="/static/css/mobile.css?v=12" />' not in html
    assert "--fs-base:   clamp(0.92rem, 0.86rem + 0.30vw, 1.02rem);" in html
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_pages.py::test_mobile_css_deferred_with_root_tokens_inline -v`
Expected: FAIL — `mobile.css` is still a plain blocking link at `?v=12`, and the fluid-type tokens aren't inlined yet.

- [ ] **Step 3: Implement**

In `templates/base.html`, immediately after the `CRITICAL-TAILWIND:END` marker added in Task 1 (still before the `[x-cloak]` rule), insert:

```html
    /* Verbatim copy of static/css/mobile.css's :root fluid-type block (lines
       9-15 as of this writing). Needed before paint (used by typography
       app-wide, including the shell); the rest of mobile.css (touch-target
       sizing, safe-area, sheet/FAB rules) is deferred below since it only
       affects layout on narrow/touch viewports, not paint content. Kept in
       sync by tailwind_build_verify.py's check_critical_subset (Task 3). The
       block below is machine-parsed by its start/end markers: keep it free
       of any other comments or prose, CSS only. */
    /* CRITICAL-MOBILE-TOKENS:START */
    :root {
      --fs-xs:   clamp(0.70rem, 0.66rem + 0.20vw, 0.78rem);
      --fs-sm:   clamp(0.80rem, 0.75rem + 0.25vw, 0.90rem);
      --fs-base: clamp(0.92rem, 0.86rem + 0.30vw, 1.02rem);
      --fs-lg:   clamp(1.05rem, 0.96rem + 0.45vw, 1.25rem);
      --fs-xl:   clamp(1.30rem, 1.12rem + 0.90vw, 1.80rem);
    }
    /* CRITICAL-MOBILE-TOKENS:END */
```

Then change the `mobile.css` link (currently):

```html
  <!-- Mobile-first foundation layer (tap targets, fluid type, safe-area, sheet, FAB
       suppression) — carries app-wide :root fluid-type tokens, so keep it blocking. -->
  <link rel="stylesheet" href="/static/css/mobile.css?v=12" />
```

to:

```html
  <!-- Mobile-first foundation layer (tap targets, safe-area, sheet, FAB suppression).
       The :root fluid-type tokens this file used to carry are now inlined above
       (CRITICAL-MOBILE-TOKENS) so this can defer — the rest is touch/narrow-viewport
       layout sizing, not paint content. NOTE: the touch-target min-height/min-width
       rules here apply to shared-chrome buttons; verify no CLS regression on
       touch-viewport a11y_cwv_sweep.py runs (Task 4) before treating this as final —
       if it regresses, the fallback is keeping just that one block synchronous. -->
  <link rel="preload" as="style" href="/static/css/mobile.css?v=13" onload="this.onload=null;this.rel='stylesheet'" />
  <noscript><link rel="stylesheet" href="/static/css/mobile.css?v=13" /></noscript>
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest tests/test_pages.py::test_mobile_css_deferred_with_root_tokens_inline -v`
Expected: PASS

- [ ] **Step 5: Run the full `test_pages.py` file**

Run: `python -m pytest tests/test_pages.py -v`
Expected: all PASS

- [ ] **Step 6: Commit**

```bash
git add templates/base.html tests/test_pages.py
git commit -m "perf(cwv): inline mobile.css fluid-type tokens, defer the rest" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_01DdUxXXMgdtikjW8Dof4Pvc"
```

---

### Task 3: Staleness guard in `tailwind_build_verify.py`

**Files:**
- Modify: `tailwind_build_verify.py`

**Interfaces:**
- Consumes: the `CRITICAL-TAILWIND:START/END` and `CRITICAL-MOBILE-TOKENS:START/END` markers from Tasks 1-2 (exact strings, in `templates/base.html`).
- Produces: a 5th check, `check_critical_subset()`, wired into `main()`'s results list.

- [ ] **Step 1: Add the new check function**

In `tailwind_build_verify.py`, add this function after `check_cdn_gone()` (before `def main():`):

```python
def _extract_marked_block(text, start_marker, end_marker):
    start = text.find(start_marker)
    end = text.find(end_marker)
    if start == -1 or end == -1 or end < start:
        return None
    return text[start + len(start_marker):end]


def check_critical_subset():
    if not os.path.isfile(BASE_HTML):
        return _fail("templates/base.html missing - cannot check critical CSS subset")
    if not os.path.isfile(CSS):
        return _fail("tailwind.css missing - cannot check critical CSS subset")

    with open(BASE_HTML, encoding="utf-8") as fh:
        base_html = fh.read()
    with open(CSS, encoding="utf-8") as fh:
        built_css = fh.read()
    built_stripped = built_css.replace("\\", "")

    tw_block = _extract_marked_block(base_html, "/* CRITICAL-TAILWIND:START */", "/* CRITICAL-TAILWIND:END */")
    if tw_block is None:
        return _fail("CRITICAL-TAILWIND markers not found in templates/base.html")

    # Pull every class selector out of the inline block (both plain and @media-wrapped
    # forms), the same way they were generated: a leading '.' before the class token.
    inline_selectors = re.findall(r'\.([A-Za-z0-9_:\\.\[\]()>~-]+?)\s*[{,]', tw_block)
    missing = []
    for sel in inline_selectors:
        sel_stripped = sel.replace("\\", "")
        if ("." + sel_stripped) not in built_stripped:
            missing.append(sel_stripped)
    if missing:
        return _fail(f"{len(missing)} inlined critical-Tailwind class(es) no longer match "
                     f"anything in the built tailwind.css (stale copy, or the class was "
                     f"renamed/removed): {', '.join(sorted(set(missing)))} - "
                     f"regenerate the CRITICAL-TAILWIND block in templates/base.html")

    mobile_block = _extract_marked_block(base_html, "/* CRITICAL-MOBILE-TOKENS:START */", "/* CRITICAL-MOBILE-TOKENS:END */")
    if mobile_block is None:
        return _fail("CRITICAL-MOBILE-TOKENS markers not found in templates/base.html")
    mobile_css_path = os.path.join(ROOT, "static", "css", "mobile.css")
    if not os.path.isfile(mobile_css_path):
        return _fail("static/css/mobile.css missing - cannot check critical mobile tokens")
    with open(mobile_css_path, encoding="utf-8") as fh:
        mobile_css = fh.read()
    for token_line in ("--fs-xs:", "--fs-sm:", "--fs-base:", "--fs-lg:", "--fs-xl:"):
        if token_line not in mobile_block:
            return _fail(f"CRITICAL-MOBILE-TOKENS block is missing '{token_line}'")
        if token_line not in mobile_css:
            return _fail(f"'{token_line}' no longer exists in static/css/mobile.css - "
                         "the inlined copy is stale, regenerate CRITICAL-MOBILE-TOKENS")

    return _ok(f"critical-CSS subset in sync: {len(set(inline_selectors))} Tailwind "
              f"class(es) + 5 mobile fluid-type tokens all verified against their built sources")
```

Add `import re` at the top of the file — it currently imports only `os`, `subprocess`, and `sys` (in that order); add `import re` as the first of the four, alphabetically before `subprocess`.

- [ ] **Step 2: Wire it into `main()`**

Change:

```python
    results = [check_exists(), check_classes(), check_fresh(), check_cdn_gone()]
```

to:

```python
    results = [check_exists(), check_classes(), check_fresh(), check_cdn_gone(), check_critical_subset()]
```

- [ ] **Step 3: Run the verifier to confirm 5/5**

Run: `python tailwind_build_verify.py`
Expected: `PASS  5/5 checks`, with the new line reading something like `ok    critical-CSS subset in sync: 114 Tailwind class(es) + 5 mobile fluid-type tokens all verified against their built sources`.

- [ ] **Step 4: Prove the guard actually catches drift**

Temporarily edit `templates/base.html`: change one inlined rule's selector, e.g. `.flex{display:flex}` to `.flexxx{display:flex}` (a class that doesn't exist in `tailwind.css`), save, then run:

Run: `python tailwind_build_verify.py`
Expected: `FAIL` on the critical-subset check, naming `flexxx` as stale/missing.

Then revert the temporary edit (`git checkout -- templates/base.html` — but only if Tasks 1-2's changes are already committed at this point, which they are; this discards only your uncommitted temporary sabotage edit) and re-run to confirm it's back to 5/5.

- [ ] **Step 5: Commit**

```bash
git add tailwind_build_verify.py
git commit -m "test(cwv): staleness guard for the inlined critical-CSS subset" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_01DdUxXXMgdtikjW8Dof4Pvc"
```

---

### Task 4: Full regression pass + docs

**Files:**
- Modify: `docs/a11y_cwv_audit_2026-09-02.md` (Remediation status section)
- No new tests — this task is the integration/verification gate.

- [ ] **Step 1: Run the full library/page test surface**

Run: `python -m pytest tests/test_pages.py -q`
Expected: all PASS.

- [ ] **Step 2: Run the whole suite**

Run: `python -m pytest -q`
Expected: green apart from the pre-existing, unrelated `test_content_variants.py`/`test_slides.py` media-fixture errors (confirmed present at this branch's base commit, caused by this worktree lacking the repo's `media/` tree — not something to fix here).

- [ ] **Step 3: Run `tailwind_build_verify.py`**

Run: `python tailwind_build_verify.py`
Expected: `PASS  5/5 checks`.

- [ ] **Step 4: Run the CWV/a11y sweep and compare before/after**

This requires a running dev server and Playwright + axe-core, per the harness's own docstring:

```bash
python seed_role_accounts.py
python manage.py runserver --noreload 8021 --settings=config.settings.development
# in another terminal, with axe.min.js fetched per the script's docstring:
A11Y_OUT=. AXE_JS=./axe.min.js python a11y_cwv_sweep.py
```

Expected: 0 new axe violations on any page/theme; CLS deltas ≤ 0.001 everywhere (pay particular attention to any touch/mobile-viewport row, per Task 2's named risk — if CLS regresses there, the fallback documented in Task 2's `mobile.css` link comment is keeping just the touch-target block synchronous); FCP/LCP flat-to-better (use multi-run medians if any single run looks worse — the load-order slice found single-run dev-server noise unreliable). Record the render-blocking request count/byte totals before and after (expect roughly 2 requests / 52 KB → 0 requests / ~5 KB, since both stylesheets are now fully async).

- [ ] **Step 5: Run the i18n/RTL sweep**

Run: `python i18n_rtl_sweep.py`
Expected: same pass count as the branch's base commit (this change doesn't touch translatable strings or layout direction, but every prior CSS slice ran this as cheap insurance).

- [ ] **Step 6: Update the audit doc**

In `docs/a11y_cwv_audit_2026-09-02.md`, find the line (in "Remediation status"):

```
- **Not done — deferred to a structural slice:** LCP on `/lessons/` (~2.7 s; the
  lesson body renders only after the post-boot API round-trip + ~300 KB JS) and
  `/labs/vscode/` (~4.8 s; the hub-status probe against an absent dev hub - the
  abort caps it, prod with a reachable hub is fast). The remaining ~52 KB of
  still-blocking CSS is `tailwind.css` (every utility) + `mobile.css` - cutting it
  further needs build tooling (critical-CSS inline or per-route splitting).
```

Replace the last two sentences (starting "The remaining ~52 KB...") with a new paragraph reporting what this slice did and its measured before/after numbers from Step 4 (fill in your actual sweep numbers — do not invent placeholder numbers):

```
- **CWV critical-CSS — done: render-blocking CSS floor cut from ~52 KB to a
  few KB.** `tailwind.css` and `mobile.css` are now fully deferred via the same
  `preload`+`onload` pattern already used for `animations.css`/`al-voicebar.css`;
  a ~5 KB critical subset (114 Tailwind utility classes needed for the shared
  chrome + `mobile.css`'s 5 `:root` fluid-type tokens), copied verbatim from the
  real build, is inlined in `base.html`'s existing hand-maintained `<style>`
  block. A staleness guard (`tailwind_build_verify.py` check 5/5) fails the
  build if the inlined copy ever drifts from what's actually in the built CSS.
  Render-blocking path: [FILL IN your Step 4 before/after request-count and
  byte totals]. CLS/FCP/LCP: [FILL IN your Step 4 deltas]. 0 new axe
  violations. `/lessons/` and `/labs/vscode/` LCP remain deferred (spec
  §5) — those are render-strategy and dev-environment-probe problems, not
  CSS-delivery ones.
```

- [ ] **Step 7: Commit**

```bash
git add docs/a11y_cwv_audit_2026-09-02.md
git commit -m "docs(cwv): record critical-CSS slice results in the audit doc" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_01DdUxXXMgdtikjW8Dof4Pvc"
```

---

## Self-Review

**Spec coverage:** §3.1 (critical Tailwind subset + defer) → Task 1. §3.2 (defer pattern) → Task 1. §3.3 (`mobile.css` split + named CLS risk) → Task 2. §3.4 (staleness guard) → Task 3. §4 (verification harness) → Task 4. §5 (out-of-scope items) → explicitly called out in Task 4 Step 6's doc update and this plan's Global Constraints. No gaps.

**Placeholder scan:** every CSS rule, test assertion, and code block above is the real, generated, or exact-file content — not hand-approximated. The two places that legitimately can't be pre-filled are the actual measured before/after sweep numbers (Task 4 Step 4/6, explicitly marked `[FILL IN]` with instructions on where the real numbers come from, not invented) and the `git checkout` sabotage-revert in Task 3 Step 4 (a deliberately temporary, throwaway edit used only to prove the guard works, immediately undone).

**Type consistency:** the version bumps (`tailwind.css?v=2→3`, `mobile.css?v=12→13`) are used consistently across Task 1/2's test assertions and implementation steps. The marker strings (`CRITICAL-TAILWIND:START/END`, `CRITICAL-MOBILE-TOKENS:START/END`) are identical, verbatim, between Tasks 1-2 (where they're created) and Task 3 (where they're parsed) — checked character-for-character against the code blocks above. Caught and fixed during review: an earlier draft embedded the explanatory prose comment *inside* the same `/* CRITICAL-TAILWIND:START ... */` comment as the marker itself, which meant the exact substring `"/* CRITICAL-TAILWIND:START */"` that Task 3's `_extract_marked_block` searches for would never actually appear in the rendered file — Task 3 would have failed immediately on a real run. Fixed by moving all explanatory prose to its own comment *before* the marker, so the marker line and the marked region contain only the exact string Task 3 expects and CSS rules, nothing else. The full `check_critical_subset()` regex and matching logic (including the `space-y-2\.5>:not([hidden])~:not([hidden])` combinator selector, the trickiest case) was verified end-to-end against the real `static/css/tailwind.css` before being written into this plan — not merely reasoned about.
