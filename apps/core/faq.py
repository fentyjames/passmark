"""Frequently Asked Questions: cached public queries, JSON-LD builder, public page,
and admin CRUD console (/admin-tools/faq/)."""
import json
import logging

from django.contrib.auth.views import redirect_to_login
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import _json_script_escapes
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


def _require_faq_admin(request):
    user = resolve_request_user(request)
    if user is None or not getattr(user, 'is_authenticated', False):
        return None, redirect_to_login(request.get_full_path())
    if not (user.is_superuser or getattr(user, 'role', '') in ADMIN_ROLES):
        raise PermissionDenied
    return user, None


def _valid_categories():
    return {k for k, _label in FAQItem.CATEGORY_CHOICES}


def _admin_context(request, *, form=None, errors=None, status_msg=''):
    active_cat = (request.GET.get('category') or '').strip()
    if active_cat not in _valid_categories():
        active_cat = ''
    qs = FAQItem.objects.all().order_by('display_order', 'created_at')
    active_count = qs.filter(is_active=True).count()
    pinned_count = qs.filter(is_active=True, show_on_homepage=True).count()
    if active_cat:
        qs = qs.filter(category=active_cat)

    if form is None:
        edit_id = (request.GET.get('edit') or '').strip()
        editing = None
        if edit_id:
            try:
                editing = FAQItem.objects.filter(pk=edit_id).first()
            except Exception:
                editing = None
        if editing is not None:
            form = {
                'id': str(editing.id),
                'category': editing.category,
                'question': editing.question,
                'answer': editing.answer,
                'display_order': str(editing.display_order),
                'is_active': editing.is_active,
                'show_on_homepage': editing.show_on_homepage,
            }
        else:
            form = {
                'id': '',
                'category': active_cat or FAQItem.CATEGORY_EXAMS,
                'question': '',
                'answer': '',
                'display_order': '100',
                'is_active': True,
                'show_on_homepage': False,
            }

    return {
        'items': list(qs),
        'active_count': active_count,
        'pinned_count': pinned_count,
        'active_cat': active_cat,
        'category_choices': FAQItem.CATEGORY_CHOICES,
        'form': form,
        'errors': errors or {},
        'status_msg': status_msg,
    }


def admin_faq_page(request):
    """Admin FAQ management console (/admin-tools/faq/)."""
    _user, redir = _require_faq_admin(request)
    if redir is not None:
        return redir
    status_map = {
        'saved': _('FAQ item saved. Public /faq/ and homepage cache updated.'),
        'toggled': _('FAQ item updated.'),
        'deleted': _('FAQ item deleted.'),
    }
    status_msg = status_map.get(request.GET.get('status', ''), '')
    return render(request, 'admin_tools/faq.html', _admin_context(request, status_msg=status_msg))


@require_POST
def admin_faq_save(request):
    """Create or update an FAQItem with validation and tamper-evident audit logging."""
    user, redir = _require_faq_admin(request)
    if redir is not None:
        return redir

    raw_id = (request.POST.get('id') or '').strip()
    category = (request.POST.get('category') or '').strip()
    question = ' '.join((request.POST.get('question') or '').split())
    answer = (request.POST.get('answer') or '').strip()
    raw_order = (request.POST.get('display_order') or '0').strip()
    is_active = request.POST.get('is_active') == 'on'
    show_on_homepage = request.POST.get('show_on_homepage') == 'on'

    errors = {}
    if category not in _valid_categories():
        errors['category'] = _('Please choose a valid category.')
    if not question:
        errors['question'] = _('Please enter a question.')
    elif len(question) > 255:
        errors['question'] = _('Question must be 255 characters or fewer.')
    if not answer:
        errors['answer'] = _('Please enter an answer.')

    display_order = 0
    try:
        display_order = int(raw_order)
        if display_order < 0 or display_order > 9999:
            raise ValueError
    except ValueError:
        errors['display_order'] = _('Display order must be a whole number between 0 and 9999.')

    if errors:
        form = {
            'id': raw_id,
            'category': category,
            'question': question,
            'answer': answer,
            'display_order': raw_order,
            'is_active': is_active,
            'show_on_homepage': show_on_homepage,
        }
        return render(request, 'admin_tools/faq.html', _admin_context(request, form=form, errors=errors))

    before = None
    if raw_id:
        item = get_object_or_404(FAQItem, pk=raw_id)
        before = _serialize_item(item) | {'is_active': item.is_active}
    else:
        item = FAQItem(created_by=user)

    item.category = category
    item.question = question
    item.answer = answer
    item.display_order = display_order
    item.is_active = is_active
    item.show_on_homepage = show_on_homepage
    item.updated_by = user
    item.save()

    record_admin_action(
        actor=user,
        action='FAQ_ITEM_SAVED',
        resource_type='FAQItem',
        resource_id=str(item.id),
        before=before,
        after=_serialize_item(item) | {'is_active': item.is_active},
        request=request,
        status_code=302,
    )
    return redirect(f"{reverse('admin-faq')}?status=saved")


@require_POST
def admin_faq_toggle(request, pk):
    """Toggle is_active or show_on_homepage on an FAQItem."""
    user, redir = _require_faq_admin(request)
    if redir is not None:
        return redir

    field = (request.POST.get('field') or '').strip()
    if field not in ('is_active', 'show_on_homepage'):
        return redirect(reverse('admin-faq'))

    item = get_object_or_404(FAQItem, pk=pk)
    before = {field: getattr(item, field)}
    setattr(item, field, not getattr(item, field))
    item.updated_by = user
    item.save(update_fields=[field, 'updated_by', 'updated_at'])

    record_admin_action(
        actor=user,
        action='FAQ_ITEM_TOGGLED',
        resource_type='FAQItem',
        resource_id=str(item.id),
        before=before,
        after={field: getattr(item, field)},
        request=request,
        status_code=302,
    )
    return redirect(f"{reverse('admin-faq')}?status=toggled")


@require_POST
def admin_faq_delete(request, pk):
    """Delete an FAQItem and record the deletion in the audit chain."""
    user, redir = _require_faq_admin(request)
    if redir is not None:
        return redir

    item = get_object_or_404(FAQItem, pk=pk)
    before = _serialize_item(item) | {'is_active': item.is_active}
    item_id = str(item.id)
    item.delete()

    record_admin_action(
        actor=user,
        action='FAQ_ITEM_DELETED',
        resource_type='FAQItem',
        resource_id=item_id,
        before=before,
        request=request,
        status_code=302,
    )
    return redirect(f"{reverse('admin-faq')}?status=deleted")


