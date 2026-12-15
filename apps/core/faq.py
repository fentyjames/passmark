"""Frequently Asked Questions: cached public queries, JSON-LD builder, public page,
and admin CRUD console (/admin-tools/faq/)."""
import json
import logging

from django.core.cache import cache
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.shortcuts import render
from django.utils.html import _json_script_escapes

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
    """Build schema.org FAQPage structured data dict."""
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


def render_faq_jsonld(items):
    """Serialize FAQPage JSON-LD safely for embedding inside a <script type='application/ld+json'> tag."""
    return json.dumps(build_faq_jsonld(items), ensure_ascii=False).translate(_json_script_escapes)


def clear_cache():
    cache.delete(CACHE_KEY)


@receiver(post_save, sender=FAQItem)
@receiver(post_delete, sender=FAQItem)
def _invalidate_faq_cache(**kwargs):
    clear_cache()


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
        'faq_jsonld_str': render_faq_jsonld(items),
    })

