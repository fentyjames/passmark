# PassMark Online — FAQ System & Front-Page / Shell UI Polish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an admin-managed Frequently Asked Questions system (`/faq/`, homepage `#faq` preview, and `/admin-tools/faq/` pre-seeded with 12 PassMark Online FAQs) alongside targeted front-page and system-shell UI/UX improvements.

**Architecture:** `FAQItem` lives in `apps.core` (preserving the strict 7-app architecture) with a cached query helper (`apps/core/faq.py`) invalidated by `post_save`/`post_delete` signals. Public `/faq/` and the homepage `#faq` preview render native `<details>`/`<summary>` accordions (zero-JS resilient, Alpine.js-enhanced search/category filtering, safely escaped `FAQPage` JSON-LD). Admin CRUD at `/admin-tools/faq/` uses standard server-rendered POST forms guarded by `admin`/`superadmin` RBAC and audited via `record_admin_action`.

**Tech Stack:** Django 5.2, Alpine.js 3.17.5, Tailwind CSS v3 + `--t-*` CSS custom properties, Django i18n, pytest-django.

**Spec:** [docs/superpowers/specs/2026-12-15-faq-and-ui-polish-design.md](../../specs/2026-12-15-faq-and-ui-polish-design.md)

## Global Constraints

- Strict 7-app architecture (`LOCAL_APPS` unchanged; `FAQItem` and views live in `apps.core`, enforced by `tests/test_lean_architecture.py`).
- Design tokens only (`--t-*` CSS custom properties and logical RTL properties `ps-*`, `pe-*`, `ms-*`, `me-*`, `inset-inline-*`; zero raw hex in new component CSS).
- Preserve the verbatim CSS sync invariant between `templates/base.html` and `templates/accounts/auth_base.html` (`tests/test_ui_primitives.py`).
- Standard admin shell pages use `<header class="al-page-head">` and `<h1 class="al-page-head__title">` (`tests/test_shell_chrome.py`).
- Every admin FAQ mutation calls `apps.accounts.audit_chain.record_admin_action(...)`.
- Zero `Afrilumen` (case-insensitive) or `Offline-First` copy leaks (`tests/test_passmark_pages.py`).
- Never render FAQ answers with `|safe` (always plain text + `linebreaks` so HTML tags are escaped).
- Support Light, Dark, High-Contrast themes on public pages, plus `prefers-reduced-motion: reduce` and `html[data-motion="reduce"]`.

## Review Focus

1. **Stored XSS in FAQ question/answer:** An admin saves `<script>alert(1)</script>` or `<img src=x onerror=alert(1)>` in a question or answer; public `/faq/`, homepage `#faq`, and `FAQPage` JSON-LD must escape it cleanly without executing or breaking JSON-LD (`</script>` escaping). → Pinned in Task 2 (`test_faq_escapes_html_and_jsonld_safely`).
2. **Homepage fallback when zero items are pinned:** If an admin unpins every FAQ (`show_on_homepage=False`) while active FAQs still exist, `get_homepage_faqs()` must fall back to the first `limit` active FAQs rather than leaving the homepage preview broken; if zero active FAQs exist, the `#faq` section omits cleanly. → Pinned in Task 1 (`test_homepage_faqs_fallback_and_empty_state`).
3. **Invalid/negative form inputs on `/admin-tools/faq/save/`:** Blank question, blank answer, unknown category, or non-integer/negative `display_order` must return 200 with inline validation errors (never 500 `ValueError`) and must not create a partial row. → Pinned in Task 3 (`test_admin_faq_save_validation_errors`).
4. **Stale cache after admin mutation:** Creating, editing, toggling active/homepage, or deleting an FAQ must immediately invalidate `faq_public_v1` so the very next `GET /faq/` reflects the change without waiting 300s. → Pinned in Task 3 (`test_admin_faq_crud_and_cache_invalidation`).
5. **Currency tab with zero plans on homepage `#pricing-preview`:** Clicking a currency filter (e.g., `GHS`) when no active plans exist for that currency must display a helpful empty-state message with a reset/view-all action instead of an empty void. → Pinned in Task 4 (`test_homepage_ui_sections_and_help_anchor`).

---

## File Map

- **Modify:** `apps/core/models.py` — Add `FAQItem` model.
- **Create:** `apps/core/migrations/0008_faqitem.py` — Schema migration for `FAQItem`.
- **Create:** `apps/core/migrations/0009_seed_faq_items.py` — Idempotent seed migration for 12 PassMark Online FAQs.
- **Create:** `apps/core/faq.py` — Cached `get_public_faqs()`, `get_homepage_faqs()`, `build_faq_jsonld()`, `clear_cache()` signals, public `public_faq_page` view, and admin CRUD views (`admin_faq_page`, `admin_faq_save`, `admin_faq_toggle`, `admin_faq_delete`).
- **Modify:** `config/urls.py` — Wire `/faq/` and `/admin-tools/faq/` routes.
- **Create:** `templates/faq.html` — Public searchable/filterable FAQ page with JSON-LD.
- **Create:** `templates/admin_tools/faq.html` — Admin FAQ management console.
- **Modify:** `apps/core/views.py` — Pass `homepage_faqs` and per-exam counts to `home_view`.
- **Modify:** `templates/index.html` — Add live per-exam counts, `#how-it-works` strip, currency filter empty state, `#faq` preview, and `#help` support banner.
- **Modify:** `templates/partials/public_head.html` — Add active nav link `.is-active` style, shared `.pm-faq-*` accordion styles, and grouped footer layout styles.
- **Modify:** `templates/partials/public_header.html` — Add `FAQ` link and `aria-current="page"` / `.is-active` highlighting.
- **Modify:** `templates/partials/public_footer.html` — Group footer links cleanly and add `FAQ` and `Voucher Vendors` links.
- **Modify:** `templates/base.html` — Add `FAQ & Help` sidebar link (all roles) and `FAQ management` admin sidebar link (`Security & System`).
- **Modify:** `templates/partials/command_palette.html` — Add `FAQ & Help` and admin `Manage FAQs` entries.
- **Create:** `tests/test_faq.py` — Comprehensive tests for model, caching, seed data, public `/faq/`, admin RBAC/CRUD/audit, and homepage/shell UI.

---

### Task 1: `FAQItem` Model, Migrations & Cached Service

**Files:**
- Modify: `apps/core/models.py` (append `FAQItem` after `ContactBoxConfig`)
- Create: `apps/core/migrations/0008_faqitem.py`
- Create: `apps/core/migrations/0009_seed_faq_items.py`
- Create: `apps/core/faq.py`
- Test: `tests/test_faq.py`

**Interfaces:**
- Produces:
  - `apps.core.models.FAQItem` with `CATEGORY_EXAMS`, `CATEGORY_VOUCHERS`, `CATEGORY_BILLING`, `CATEGORY_ACCOUNTS`, `CATEGORY_TECHNICAL`, `CATEGORY_CHOICES`
  - `apps.core.faq.get_public_faqs() -> list[dict]`
  - `apps.core.faq.get_homepage_faqs(limit: int = 6) -> list[dict]`
  - `apps.core.faq.build_faq_jsonld(items: list[dict]) -> dict`
  - `apps.core.faq.clear_cache() -> None`

- [ ] **Step 1: Write the failing tests for `FAQItem`, seeded data, caching, and fallback behavior**

Create `tests/test_faq.py`:

```python
"""Tests for PassMark Online FAQ system and front-page/shell UI polish."""
import pytest
from django.core.cache import cache


@pytest.mark.django_db
def test_faq_seed_migration_and_public_query():
    from apps.core.faq import clear_cache, get_homepage_faqs, get_public_faqs
    from apps.core.models import FAQItem

    clear_cache()
    assert FAQItem.objects.count() >= 12
    items = get_public_faqs()
    assert len(items) >= 12
    categories = {item['category'] for item in items}
    assert {'exams', 'vouchers', 'billing', 'accounts', 'technical'}.issubset(categories)

    homepage = get_homepage_faqs(limit=6)
    assert len(homepage) == 6
    assert all(item['show_on_homepage'] for item in homepage)


@pytest.mark.django_db
def test_homepage_faqs_fallback_and_empty_state():
    from apps.core.faq import clear_cache, get_homepage_faqs
    from apps.core.models import FAQItem

    # Unpin all items: should fall back to first N active items.
    FAQItem.objects.all().update(show_on_homepage=False)
    clear_cache()
    fallback = get_homepage_faqs(limit=4)
    assert len(fallback) == 4

    # Deactivate all items: should return empty list cleanly.
    FAQItem.objects.all().update(is_active=False)
    clear_cache()
    assert get_homepage_faqs(limit=6) == []


@pytest.mark.django_db
def test_faq_cache_invalidated_by_model_signals():
    from apps.core.faq import CACHE_KEY, get_public_faqs
    from apps.core.models import FAQItem

    get_public_faqs()
    assert cache.get(CACHE_KEY) is not None

    item = FAQItem.objects.create(
        category=FAQItem.CATEGORY_EXAMS,
        question='Signal test question?',
        answer='Signal test answer.',
        display_order=999,
        is_active=True,
    )
    assert cache.get(CACHE_KEY) is None
    assert any(x['question'] == 'Signal test question?' for x in get_public_faqs())

    item.delete()
    assert cache.get(CACHE_KEY) is None
    assert not any(x['question'] == 'Signal test question?' for x in get_public_faqs())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_faq.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'apps.core.faq'` or `ImportError: cannot import name 'FAQItem'`.

- [ ] **Step 3: Add `FAQItem` to `apps/core/models.py`**

Append to `apps/core/models.py`:

```python
class FAQItem(models.Model):
    """Admin-managed Frequently Asked Question shown on /faq/ and pinned to /#faq."""

    CATEGORY_EXAMS = 'exams'
    CATEGORY_VOUCHERS = 'vouchers'
    CATEGORY_BILLING = 'billing'
    CATEGORY_ACCOUNTS = 'accounts'
    CATEGORY_TECHNICAL = 'technical'

    CATEGORY_CHOICES = [
        (CATEGORY_EXAMS, _('Exams & CBT Practice')),
        (CATEGORY_VOUCHERS, _('Vouchers & Vendors')),
        (CATEGORY_BILLING, _('Plans & Payments')),
        (CATEGORY_ACCOUNTS, _('Accounts & Schools')),
        (CATEGORY_TECHNICAL, _('Reports & Technical Help')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.CharField(
        max_length=32,
        choices=CATEGORY_CHOICES,
        default=CATEGORY_EXAMS,
        db_index=True,
        verbose_name=_('Category'),
    )
    question = models.CharField(max_length=255, verbose_name=_('Question'))
    answer = models.TextField(verbose_name=_('Answer'))
    display_order = models.PositiveIntegerField(default=0, db_index=True, verbose_name=_('Display order'))
    is_active = models.BooleanField(default=True, db_index=True, verbose_name=_('Active'))
    show_on_homepage = models.BooleanField(default=False, db_index=True, verbose_name=_('Pin to homepage'))
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_faqs',
        verbose_name=_('Created by'),
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_faqs',
        verbose_name=_('Updated by'),
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_('Created at'))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_('Updated at'))

    class Meta:
        db_table = 'faq_items'
        verbose_name = _('FAQ Item')
        verbose_name_plural = _('FAQ Items')
        ordering = ['display_order', 'created_at']
        indexes = [
            models.Index(fields=['is_active', 'show_on_homepage', 'display_order']),
        ]

    def __str__(self):
        return self.question
```

- [ ] **Step 4: Generate `0008_faqitem.py` and create `0009_seed_faq_items.py`**

Run: `.\venv\Scripts\python.exe manage.py makemigrations core --name faqitem`

Then create `apps/core/migrations/0009_seed_faq_items.py`:

```python
from django.db import migrations


INITIAL_FAQS = [
    (
        10,
        'exams',
        True,
        'Which national examinations does PassMark Online cover?',
        'PassMark Online covers WASSCE (West African Senior School Certificate Examination), BECE (Basic Education Certificate Examination), NPSE (National Primary School Examination), JAMB / UTME, and NECO SSCE, plus custom school and coaching-centre mocks across Sierra Leone, Nigeria, Ghana, and West Africa.',
    ),
    (
        20,
        'exams',
        True,
        'What is the difference between Study Practice and Timed CBT Exam Mode?',
        'Study Practice is untimed and shows the correct answer and worked explanation right after each question so you can learn topic by topic. Timed CBT Exam Mode simulates the real examination hall with a server-enforced countdown timer, question navigator, and full grading once you submit.',
    ),
    (
        30,
        'exams',
        False,
        'Can I try a free mock exam before subscribing?',
        'Yes. Visit the Free Mock Exam page (/exams/free/) to sit a verified, timed practice exam and receive instant grading and topic feedback before choosing a subscription or redeeming a voucher code.',
    ),
    (
        40,
        'vouchers',
        True,
        'How do I redeem a 10-character subscription or scratch code?',
        'Enter your 10-character code (for example PMK7X9K2M4) in the Redeem Code box on the homepage or on your Billing page (/billing/). Once signed in, the code unlocks your unlimited subscription or exam attempt pack immediately.',
    ),
    (
        50,
        'vouchers',
        True,
        'Where can I buy a PassMark Online voucher card near me?',
        'You can buy physical or digital voucher codes from any approved PassMark Online vendor, school bursar, or coaching-centre agent. Browse the Approved Vendors directory (/vendors/) for addresses, opening hours, phone numbers, and WhatsApp contacts.',
    ),
    (
        60,
        'billing',
        True,
        'Which payment methods and currencies are supported?',
        'PassMark Online accepts SLE (Sierra Leone), NGN (Nigeria), GHS (Ghana), and USD (Global). You can pay online via Monime, Paystack, Flutterwave, Stripe, or PayPal, or submit manual payment proof for Orange Money (*144#), Afrimoney (*161#), or bank transfer.',
    ),
    (
        70,
        'billing',
        False,
        'What is the difference between a Time Subscription and an Attempt Pack?',
        'A Time Subscription (weekly, monthly, termly, or annual) gives you unlimited timed CBT exams and premium quizzes until your pass expires, and renewals stack onto your remaining days. An Attempt Pack gives you a fixed number of timed exam sittings that you can use within the validity window.',
    ),
    (
        80,
        'billing',
        False,
        'How long does manual Orange Money, Afrimoney, or bank transfer verification take?',
        'After you upload your payment reference or receipt slip on the Billing page, our team reviews and approves it promptly. As soon as your payment is verified, your exam pass activates automatically and you receive a QR-verifiable PDF receipt.',
    ),
    (
        90,
        'accounts',
        True,
        'Can schools, teachers, or coaching centres register a whole class?',
        'Yes. Schools and coaching centres can manage student cohorts, assign custom mocks and standalone topic quizzes, issue bulk voucher codes, and export class-wide PDF and Excel readiness reports from the Teaching and Institution consoles.',
    ),
    (
        100,
        'accounts',
        False,
        'How can parents monitor their child\'s exam readiness?',
        'Parents and guardians can link their account to their child\'s candidate profile to view completed CBT sittings, quiz scores, weak-topic trends, and downloadable performance transcripts from the dashboard.',
    ),
    (
        110,
        'technical',
        False,
        'Can I download or print my performance reports and payment receipts?',
        'Yes. From the Performance & Reports page (/reports/), you can preview and download official PDF and Excel readiness transcripts for overall progress or individual exam sittings. All verified payments also generate downloadable QR-verifiable PDF receipts on /billing/.',
    ),
    (
        120,
        'technical',
        False,
        'Does PassMark Online work on mobile phones and slower internet connections?',
        'Yes. PassMark Online is built for phones, tablets, laptops, and desktop browsers with lightweight pages, dark and high-contrast reading themes, adjustable font sizes, and automatic answer saving during timed CBT exams.',
    ),
]


def seed_faqs(apps, schema_editor):
    FAQItem = apps.get_model('core', 'FAQItem')
    if FAQItem.objects.exists():
        return
    FAQItem.objects.bulk_create([
        FAQItem(
            display_order=order,
            category=category,
            show_on_homepage=homepage,
            question=question,
            answer=answer,
            is_active=True,
        )
        for order, category, homepage, question, answer in INITIAL_FAQS
    ])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_faqitem'),
    ]

    operations = [
        migrations.RunPython(seed_faqs, noop_reverse),
    ]
```

- [ ] **Step 5: Create `apps/core/faq.py` (caching, signals, JSON-LD helper)**

Create `apps/core/faq.py`:

```python
"""Frequently Asked Questions: cached public queries, JSON-LD builder, public page,
and admin CRUD console (/admin-tools/faq/)."""
import logging

from django.contrib.auth.views import redirect_to_login
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import resolve_request_user
from apps.core.models import FAQItem

logger = logging.getLogger(__name__)

CACHE_KEY = 'faq_public_v1'
CACHE_TTL = 300
ADMIN_ROLES = ('admin', 'superadmin')


def _serialize_item(item):
    return {
        'id': str(item.id),
        'category': item.category,
        'category_label': str(item.get_category_display()),
        'question': item.question,
        'answer': item.answer,
        'display_order': item.display_order,
        'show_on_homepage': bool(item.show_on_homepage),
    }


def get_public_faqs():
    """Return cached list of active FAQ dicts ordered by display_order, created_at. Never raises."""
    cached = cache.get(CACHE_KEY)
    if cached is not None:
        return cached
    try:
        rows = list(
            FAQItem.objects.filter(is_active=True).order_by('display_order', 'created_at')
        )
        data = [_serialize_item(item) for item in rows]
    except Exception as exc:
        logger.warning('Public FAQs unavailable: %s', exc.__class__.__name__)
        return []
    cache.set(CACHE_KEY, data, CACHE_TTL)
    return data


def get_homepage_faqs(limit=6):
    """Return pinned active FAQs for the homepage preview, falling back to first active items."""
    items = get_public_faqs()
    if not items:
        return []
    pinned = [item for item in items if item['show_on_homepage']]
    return (pinned or items)[:limit]


def build_faq_jsonld(items):
    """Build schema.org FAQPage structured data dict (embed via Django json_script)."""
    return {
        '@context': 'https://schema.org',
        '@type': 'FAQPage',
        'mainEntity': [
            {
                '@type': 'Question',
                'name': item['question'],
                'acceptedAnswer': {
                    '@type': 'Answer',
                    'text': item['answer'],
                },
            }
            for item in items
        ],
    }


def clear_cache():
    cache.delete(CACHE_KEY)


@receiver(post_save, sender=FAQItem)
@receiver(post_delete, sender=FAQItem)
def _invalidate_faq_cache(**kwargs):
    clear_cache()
```

- [ ] **Step 6: Run migrations and tests to verify Task 1 passes**

Run:
```powershell
.\venv\Scripts\python.exe manage.py migrate core
.\venv\Scripts\python.exe -m pytest tests/test_faq.py -v
```
Expected: 3 passed.

- [ ] **Step 7: Commit Task 1**

```powershell
git add apps/core/models.py apps/core/faq.py apps/core/migrations/0008_faqitem.py apps/core/migrations/0009_seed_faq_items.py tests/test_faq.py
git commit -m "feat(faq): add FAQItem model, seed migration, and cached query service"
```

---

### Task 2: Public `/faq/` Page with Search, Category Filter & JSON-LD

**Files:**
- Modify: `apps/core/faq.py` (add `public_faq_page`)
- Modify: `config/urls.py` (wire `path('faq/', faq_views.public_faq_page, name='faq')`)
- Create: `templates/faq.html`
- Modify: `templates/partials/public_head.html` (add shared `.pm-faq-*` accordion styles)
- Test: `tests/test_faq.py`

**Interfaces:**
- Consumes: `apps.core.faq.get_public_faqs()`, `apps.core.faq.build_faq_jsonld()`, `apps.core.models.FAQItem.CATEGORY_CHOICES`
- Produces: Public route `GET /faq/` (`name='faq'`) and reusable `.pm-faq-list` / `.pm-faq-item` / `.pm-faq-summary` / `.pm-faq-answer` CSS classes in `public_head.html`.

- [ ] **Step 1: Write failing tests for public `/faq/` page and XSS/JSON-LD safety**

Append to `tests/test_faq.py`:

```python
@pytest.mark.django_db
def test_public_faq_page_renders_seeded_items_and_jsonld():
    import json
    import re
    from django.test import Client

    client = Client()
    resp = client.get('/faq/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')
    assert 'PassMark Online' in html
    assert 'afrilumen' not in html.lower()
    assert 'Offline-First' not in html
    assert 'Frequently Asked Questions' in html
    assert 'Which national examinations does PassMark Online cover?' in html

    m = re.search(
        r'<script[^>]*id="pm-faq-jsonld"[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert m, 'FAQPage JSON-LD script tag missing'
    data = json.loads(m.group(1))
    assert data['@type'] == 'FAQPage'
    assert len(data['mainEntity']) >= 12


@pytest.mark.django_db
def test_faq_escapes_html_and_jsonld_safely():
    from django.test import Client
    from apps.core.models import FAQItem

    FAQItem.objects.create(
        category=FAQItem.CATEGORY_TECHNICAL,
        question='XSS <script>alert(1)</script> test?',
        answer='Unsafe </script><img src=x onerror=alert(1)> payload.',
        display_order=1,
        is_active=True,
        show_on_homepage=True,
    )
    client = Client()
    for path in ('/faq/', '/'):
        resp = client.get(path)
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert '<img src=x onerror=alert(1)>' not in html
        assert '<script>alert(1)</script>' not in html
```

- [ ] **Step 2: Run new tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_faq.py -k "public_faq or escapes_html" -v`
Expected: FAIL with 404 on `/faq/`.

- [ ] **Step 3: Add `public_faq_page` to `apps/core/faq.py` and wire `/faq/` in `config/urls.py`**

In `apps/core/faq.py`, add:

```python
def public_faq_page(request):
    """Public Frequently Asked Questions page (/faq/)."""
    items = get_public_faqs()
    counts = {}
    for item in items:
        counts[item['category']] = counts.get(item['category'], 0) + 1
    categories = [
        {'key': key, 'label': str(label), 'count': counts.get(key, 0)}
        for key, label in FAQItem.CATEGORY_CHOICES
        if counts.get(key, 0) > 0
    ]
    return render(request, 'faq.html', {
        'faqs': items,
        'categories': categories,
        'faq_jsonld': build_faq_jsonld(items),
    })
```

In `config/urls.py`, import `faq as faq_views` from `apps.core` and add:
```python
    path('faq/', faq_views.public_faq_page, name='faq'),
```

- [ ] **Step 4: Add shared `.pm-faq-*` accordion CSS to `templates/partials/public_head.html` and create `templates/faq.html`**

Add shared `--t-*` accordion styles in `templates/partials/public_head.html` (used by both `/faq/` and `/#faq`, supporting Light/Dark/High-Contrast themes, RTL logical spacing, and `prefers-reduced-motion: reduce` / `html[data-motion="reduce"]`).

Create `templates/faq.html` using `partials/public_head.html`, `partials/public_header.html`, `partials/public_footer.html`, Alpine.js live search + category filter pills + Expand/Collapse all toggle, native `<details>`/`<summary>` accordions with `{{ item.answer|linebreaks }}` (no `|safe`), empty-search state with "Clear filters", "Still need help?" band, and safe `<script id="pm-faq-jsonld" type="application/ld+json">` via `json_script` (note: Django's `json_script` outputs `type="application/json"`, so render `faq_jsonld` with a small custom `<script id="pm-faq-jsonld" type="application/ld+json">{{ faq_jsonld_str|safe }}</script>` where `faq_jsonld_str` is escaped with `django.utils.html._json_script_escapes` so `<`, `>`, `&` are `\u003C`, `\u003E`, `\u0026` — completely immune to `</script>` breakout!).

- [ ] **Step 5: Run tests to verify Task 2 passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_faq.py -v`
Expected: 5 passed.

- [ ] **Step 6: Commit Task 2**

```powershell
git add apps/core/faq.py config/urls.py templates/faq.html templates/partials/public_head.html tests/test_faq.py
git commit -m "feat(faq): add searchable public /faq/ page with JSON-LD"
```

---

### Task 3: Admin FAQ Management Console (`/admin-tools/faq/`)

**Files:**
- Modify: `apps/core/faq.py` (add `_require_faq_admin`, `admin_faq_page`, `admin_faq_save`, `admin_faq_toggle`, `admin_faq_delete`)
- Modify: `config/urls.py` (wire `/admin-tools/faq/*` routes)
- Create: `templates/admin_tools/faq.html`
- Test: `tests/test_faq.py`

**Interfaces:**
- Consumes: `apps.accounts.permissions.resolve_request_user`, `apps.accounts.audit_chain.record_admin_action`, `apps.core.models.FAQItem`
- Produces: Routes `admin-faq`, `admin-faq-save`, `admin-faq-toggle`, `admin-faq-delete`.

- [ ] **Step 1: Write failing tests for admin RBAC, validation errors, CRUD, toggles, delete, cache invalidation, and audit logging**

Append to `tests/test_faq.py`:

```python
@pytest.mark.django_db
def test_admin_faq_rbac():
    from django.contrib.auth import get_user_model
    from django.test import Client

    User = get_user_model()
    anon = Client()
    assert anon.get('/admin-tools/faq/').status_code == 302

    for role in ('student', 'teacher'):
        u = User.objects.create_user(
            email=f'faq.{role}@passmark.test',
            password='Password@123',
            first_name=role.title(),
            last_name='User',
            role=role,
        )
        c = Client()
        c.force_login(u)
        assert c.get('/admin-tools/faq/').status_code == 403

    for role in ('admin', 'superadmin'):
        u = User.objects.create_user(
            email=f'faq.{role}@passmark.test',
            password='Password@123',
            first_name=role.title(),
            last_name='User',
            role=role,
        )
        c = Client()
        c.force_login(u)
        resp = c.get('/admin-tools/faq/')
        assert resp.status_code == 200
        assert 'Frequently Asked Questions' in resp.content.decode('utf-8')


@pytest.mark.django_db
def test_admin_faq_save_validation_errors():
    from django.contrib.auth import get_user_model
    from django.test import Client
    from apps.core.models import FAQItem

    User = get_user_model()
    admin_user = User.objects.create_user(
        email='faq.val@passmark.test',
        password='Password@123',
        first_name='Admin',
        last_name='Val',
        role='admin',
    )
    c = Client()
    c.force_login(admin_user)
    before = FAQItem.objects.count()

    resp = c.post('/admin-tools/faq/save/', {
        'category': 'not-a-category',
        'question': '   ',
        'answer': '',
        'display_order': '-5',
    })
    assert resp.status_code == 200
    assert FAQItem.objects.count() == before
    html = resp.content.decode('utf-8')
    assert 'Please enter a question.' in html
    assert 'Please enter an answer.' in html


@pytest.mark.django_db
def test_admin_faq_crud_and_cache_invalidation():
    from django.contrib.auth import get_user_model
    from django.test import Client
    from apps.accounts.models import AuditLog
    from apps.core.models import FAQItem

    User = get_user_model()
    admin_user = User.objects.create_user(
        email='faq.crud@passmark.test',
        password='Password@123',
        first_name='Admin',
        last_name='Crud',
        role='superadmin',
    )
    c = Client()
    c.force_login(admin_user)

    # Prime public cache first.
    assert c.get('/faq/').status_code == 200

    # Create
    resp = c.post('/admin-tools/faq/save/', {
        'category': FAQItem.CATEGORY_VOUCHERS,
        'question': 'How fast does a voucher activate?',
        'answer': 'Immediately after redemption.',
        'display_order': '5',
        'is_active': 'on',
        'show_on_homepage': 'on',
    })
    assert resp.status_code == 302
    item = FAQItem.objects.get(question='How fast does a voucher activate?')
    assert item.show_on_homepage is True
    assert 'How fast does a voucher activate?' in c.get('/faq/').content.decode('utf-8')
    assert AuditLog.objects.filter(action='FAQ_ITEM_SAVED', actor=admin_user).exists()

    # Toggle active -> off
    resp = c.post(f'/admin-tools/faq/{item.id}/toggle/', {'field': 'is_active'})
    assert resp.status_code == 302
    item.refresh_from_db()
    assert item.is_active is False
    assert 'How fast does a voucher activate?' not in c.get('/faq/').content.decode('utf-8')
    assert AuditLog.objects.filter(action='FAQ_ITEM_TOGGLED', actor=admin_user).exists()

    # Delete
    resp = c.post(f'/admin-tools/faq/{item.id}/delete/')
    assert resp.status_code == 302
    assert not FAQItem.objects.filter(id=item.id).exists()
    assert AuditLog.objects.filter(action='FAQ_ITEM_DELETED', actor=admin_user).exists()
```

- [ ] **Step 2: Run new tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_faq.py -k "admin_faq" -v`
Expected: FAIL with 404 on `/admin-tools/faq/`.

- [ ] **Step 3: Implement admin FAQ views in `apps/core/faq.py` and wire routes in `config/urls.py`**

Add `_require_faq_admin`, `_validate_faq_post`, `admin_faq_page`, `admin_faq_save`, `admin_faq_toggle`, and `admin_faq_delete` to `apps/core/faq.py`.
Wire in `config/urls.py`:
```python
    path('admin-tools/faq/', faq_views.admin_faq_page, name='admin-faq'),
    path('admin-tools/faq/save/', faq_views.admin_faq_save, name='admin-faq-save'),
    path('admin-tools/faq/<uuid:pk>/toggle/', faq_views.admin_faq_toggle, name='admin-faq-toggle'),
    path('admin-tools/faq/<uuid:pk>/delete/', faq_views.admin_faq_delete, name='admin-faq-delete'),
```

- [ ] **Step 4: Create `templates/admin_tools/faq.html`**

Create `templates/admin_tools/faq.html` extending `base.html`, with:
- `{% block nav_admin_faq %}nav-active{% endblock %}`
- `<header class="al-page-head">` + `<h1 class="al-page-head__title">` + secondary button to `/faq/`
- Status banners (`saved`, `deleted`, `toggled`, `errors`)
- Two-column responsive layout: Create/Edit FAQ form on left (`.al-card`, `.al-field`, `.al-btn`) + category-filterable list of FAQs on right with Pin/Unpin Homepage, Show/Hide, Edit, and Delete actions.

- [ ] **Step 5: Run tests to verify Task 3 passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_faq.py -v`
Expected: 8 passed.

- [ ] **Step 6: Commit Task 3**

```powershell
git add apps/core/faq.py config/urls.py templates/admin_tools/faq.html tests/test_faq.py
git commit -m "feat(faq): add audited /admin-tools/faq/ management console"
```

---

### Task 4: Front-Page & System Shell UI/UX Polish + Full Verification

**Files:**
- Modify: `apps/core/views.py` (`home_view` — add `homepage_faqs` and `exam_counts_map` / `jamb_neco_count`)
- Modify: `templates/index.html` (per-exam live counts, `#how-it-works` strip, currency filter empty state, `#faq` preview, `#help` support banner, clean `.pm-*` classes)
- Modify: `templates/partials/public_head.html` (active nav `.is-active`, grouped footer styles, `#how-it-works` & `#help` token-based styling)
- Modify: `templates/partials/public_header.html` (add `FAQ` link + `aria-current="page"` / `.is-active`)
- Modify: `templates/partials/public_footer.html` (structured footer link groups with `FAQ` and `Voucher Vendors`)
- Modify: `templates/base.html` (add `FAQ & Help` sidebar link + `FAQ management` admin link in `Security & System`)
- Modify: `templates/partials/command_palette.html` (add `FAQ & Help` + admin `Manage FAQs`)
- Test: `tests/test_faq.py`

**Interfaces:**
- Consumes: `apps.core.faq.get_homepage_faqs()`, `/faq/`, `/admin-tools/faq/`
- Produces: Polished front page (`/`), active public header/footer, sidebar & command palette integration.

- [ ] **Step 1: Write failing tests for homepage UI sections, `#help` anchor, public nav/footer links, and shell sidebar links**

Append to `tests/test_faq.py`:

```python
@pytest.mark.django_db
def test_homepage_ui_sections_and_help_anchor():
    from django.test import Client

    client = Client()
    resp = client.get('/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')
    assert 'id="how-it-works"' in html
    assert 'id="faq"' in html
    assert 'id="help"' in html
    assert 'href="/faq/"' in html
    assert 'No plans currently listed for' in html

    # /contact/ redirects cleanly to /#help
    c_resp = client.get('/contact/')
    assert c_resp.status_code == 302
    assert c_resp['Location'] == '/#help'


@pytest.mark.django_db
def test_shell_sidebar_includes_faq_links():
    from django.contrib.auth import get_user_model
    from django.test import Client

    User = get_user_model()
    admin_user = User.objects.create_user(
        email='shell.admin@passmark.test',
        password='Password@123',
        first_name='Shell',
        last_name='Admin',
        role='admin',
    )
    c = Client()
    c.force_login(admin_user)
    resp = c.get('/dashboard/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')
    assert 'href="/faq/"' in html
    assert 'href="/admin-tools/faq/"' in html
```

- [ ] **Step 2: Run new tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_faq.py -k "homepage_ui or shell_sidebar" -v`
Expected: FAIL (`id="how-it-works"` / `id="faq"` / `href="/faq/"` missing).

- [ ] **Step 3: Update `apps/core/views.py` (`home_view`)**

In `home_view`, load `homepage_faqs = get_homepage_faqs(limit=6)` and compute `jamb_neco_count = by_exam.get('JAMB', 0) + by_exam.get('NECO', 0)` plus `plan_currencies = sorted({p.currency for p in plans})` and pass them into `index.html`.

- [ ] **Step 4: Polish `templates/index.html`, `public_head.html`, `public_header.html`, `public_footer.html`**

- `public_header.html`: add `FAQ` (`/faq/`) to desktop and mobile nav; add `{% if request.path == ... %}class="is-active" aria-current="page"{% endif %}` on public nav links.
- `public_footer.html`: organize footer links into clean responsive groups (Exams & Practice, Plans & Vouchers, Help & Institutions) including `FAQ` and `Voucher Vendors`.
- `public_head.html`: add `.nav-links > li > a.is-active`, `.footer-cols`, `.pm-steps-grid`, and `.pm-help-band` styles using `--t-*` tokens only.
- `index.html`:
  - Show live published question counts on WASSCE, BECE, NPSE, and JAMB/NECO cards when `> 0`.
  - Add `#how-it-works` 3-step strip.
  - Add Alpine currency empty state (`x-show="cur !== 'ALL' && !currencies.includes(cur)"`) in `#pricing-preview` with "Show all currencies" button.
  - Add `#faq` homepage preview section rendering `homepage_faqs` in `<details class="pm-faq-item">` accordions with "View all FAQs →" CTA.
  - Add `#help` support CTA band above the footer.

- [ ] **Step 5: Wire FAQ into `templates/base.html` and `templates/partials/command_palette.html`**

- `templates/base.html`:
  - Add `FAQ & Help` (`/faq/`) link at the bottom of the *Plans & Billing* sidebar section.
  - Add `FAQ management` (`/admin-tools/faq/`) link inside the Admin `Security & System` sidebar group (matching `Homepage pictures`), and add `'/admin-tools/faq/' in request.path` to the group's `is-open has-active` check.
  - Do NOT alter either of the two mirrored CSS blocks (`auth_base.html` invariant).
- `templates/partials/command_palette.html`:
  - Add `faq` (`FAQ & Help`, `/faq/`) and `adminFaq` (`FAQ Management`, `/admin-tools/faq/`, gated by `admin`/`superadmin`) to `i18n_script` and `staticPages()`.

- [ ] **Step 6: Run verification suite**

Run:
```powershell
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\venv\Scripts\python.exe -m pytest tests/test_faq.py tests/test_passmark_pages.py tests/test_shell_chrome.py tests/test_ui_primitives.py tests/test_lean_architecture.py -v
```
Expected: All checks and tests pass with 0 failures.

- [ ] **Step 7: Commit Task 4**

```powershell
git add apps/core/views.py templates/index.html templates/partials/public_head.html templates/partials/public_header.html templates/partials/public_footer.html templates/base.html templates/partials/command_palette.html tests/test_faq.py
git commit -m "feat(ui): polish front-page hierarchy, add homepage FAQ & help band, wire FAQ into shell"
```
