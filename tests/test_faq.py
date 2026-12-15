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
    assert AuditLog.objects.filter(action='FAQ_ITEM_SAVED', user=admin_user).exists()

    # Toggle active -> off
    resp = c.post(f'/admin-tools/faq/{item.id}/toggle/', {'field': 'is_active'})
    assert resp.status_code == 302
    item.refresh_from_db()
    assert item.is_active is False
    assert 'How fast does a voucher activate?' not in c.get('/faq/').content.decode('utf-8')
    assert AuditLog.objects.filter(action='FAQ_ITEM_TOGGLED', user=admin_user).exists()

    # Delete
    resp = c.post(f'/admin-tools/faq/{item.id}/delete/')
    assert resp.status_code == 302
    assert not FAQItem.objects.filter(id=item.id).exists()
    assert AuditLog.objects.filter(action='FAQ_ITEM_DELETED', user=admin_user).exists()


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


@pytest.mark.django_db
def test_public_faq_deep_links_and_accessible_filters():
    from django.test import Client
    from apps.core.models import FAQItem

    item = FAQItem.objects.create(
        category=FAQItem.CATEGORY_TECHNICAL,
        question="Can I link straight to one answer?",
        answer="Yes — every answer has a permalink.",
        display_order=1,
        is_active=True,
    )
    html = Client().get('/faq/').content.decode('utf-8')
    # Per-answer anchor + copy-link control.
    assert f'id="q-{item.id}"' in html
    assert f'href="#q-{item.id}"' in html
    # Category pills are toggle buttons in a group, not a tablist without tabs.
    assert 'role="tablist"' not in html
    assert ':aria-pressed=' in html
    # Live result count for assistive tech; format string arrives with single %.
    assert 'aria-live="polite"' in html
    assert 'Showing %(n)s of %(total)s questions' in html
    assert '%%(n)s' not in html


@pytest.mark.django_db
def test_admin_faq_delete_uses_escaped_dialog_and_search():
    from django.contrib.auth import get_user_model
    from django.test import Client
    from apps.core.models import FAQItem

    item = FAQItem.objects.create(
        category=FAQItem.CATEGORY_TECHNICAL,
        question='Admin search target?',
        answer='Visible on the public page.',
        display_order=1,
        is_active=True,
    )
    User = get_user_model()
    admin_user = User.objects.create_user(
        email='faq.ux@passmark.test',
        password='Password@123',
        first_name='Admin',
        last_name='Ux',
        role='admin',
    )
    c = Client()
    c.force_login(admin_user)
    html = c.get('/admin-tools/faq/').content.decode('utf-8')
    # No inline native confirm() with unescaped translations.
    assert "onsubmit=\"return confirm(" not in html
    assert 'data-fq-delete' in html
    assert 'AlDialog.confirm' in html
    assert 'text-danger' not in html
    assert 'id="fq-search"' in html
    assert f'href="/faq/#q-{item.id}"' in html
