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
