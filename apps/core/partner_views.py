import json
import uuid
from functools import wraps
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.utils.translation import gettext as _

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import resolve_request_user, _is_superadmin
from apps.core.models import PartnerOrganization
from apps.core.partner_services import (
    validate_partner_logo,
    clean_partner_url,
    invalidate_partner_caches,
)


def superadmin_required(view_func):
    """View decorator restricting access exclusively to platform superusers / superadmins."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = resolve_request_user(request)
        if user is None or not getattr(user, 'is_authenticated', False):
            return redirect_to_login(request.get_full_path())
        if not _is_superadmin(user):
            raise PermissionDenied(_("Only superadministrators may manage trusted partners."))
        return view_func(request, *args, **kwargs)
    return _wrapped


def _wants_json(request):
    return (
        request.headers.get('x-requested-with') == 'XMLHttpRequest' or
        'application/json' in request.headers.get('accept', '') or
        request.content_type == 'application/json'
    )


@superadmin_required
def admin_partners_list(request):
    """Superadmin workspace for managing trusted partner and affiliate organizations."""
    partners = list(PartnerOrganization.objects.filter(is_deleted=False).order_by('display_order', '-created_at'))
    
    total_count = len(partners)
    active_count = sum(1 for p in partners if p.is_active)
    homepage_count = sum(1 for p in partners if p.is_active and p.show_on_homepage)

    context = {
        'partners': partners,
        'total_count': total_count,
        'active_count': active_count,
        'homepage_count': homepage_count,
    }
    return render(request, 'admin_tools/partners.html', context)


@superadmin_required
@require_POST
def admin_partner_create(request):
    """Create a new partner organization with validated logo and sanitized URL."""
    name = (request.POST.get('name') or '').strip()
    website_url_raw = request.POST.get('website_url', '')
    description = (request.POST.get('description') or '').strip()
    display_order_raw = request.POST.get('display_order', '0')
    is_active_val = request.POST.get('is_active', 'true').lower() in ('true', '1', 'on')
    show_on_homepage_val = request.POST.get('show_on_homepage', 'true').lower() in ('true', '1', 'on')

    if not name:
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': _("Partner name is required.")}, status=400)
        messages.error(request, _("Partner name is required."))
        return redirect('admin-partners')

    try:
        website_url = clean_partner_url(website_url_raw)
    except ValidationError as err:
        msg = '; '.join(err.messages) if hasattr(err, 'messages') else str(err)
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('admin-partners')

    try:
        display_order = max(0, min(int(display_order_raw), 100000))
    except (ValueError, TypeError):
        display_order = 0

    logo_file = request.FILES.get('logo')
    if not logo_file:
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': _("A partner logo image is required.")}, status=400)
        messages.error(request, _("A partner logo image is required."))
        return redirect('admin-partners')

    try:
        file_size, width, height, checksum = validate_partner_logo(logo_file)
    except ValidationError as err:
        msg = '; '.join(err.messages) if hasattr(err, 'messages') else str(err)
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('admin-partners')

    partner = PartnerOrganization.objects.create(
        name=name,
        logo=logo_file,
        website_url=website_url,
        description=description,
        display_order=display_order,
        is_active=is_active_val,
        show_on_homepage=show_on_homepage_val,
        file_size=file_size,
        width=width,
        height=height,
        checksum=checksum,
        created_by=request.user
    )

    invalidate_partner_caches()

    record_admin_action(
        request.user,
        'PARTNER_ORGANIZATION_CREATED',
        'partner_organization',
        str(partner.id),
        after={
            'name': partner.name,
            'website_url': partner.website_url,
            'is_active': partner.is_active,
            'show_on_homepage': partner.show_on_homepage,
            'checksum': partner.checksum,
        },
        request=request
    )

    if _wants_json(request):
        return JsonResponse({
            'status': 'ok',
            'message': _("Partner '%(name)s' created successfully.") % {'name': partner.name},
            'partner': {
                'id': str(partner.id),
                'name': partner.name,
                'logo_url': partner.logo_url,
                'website_url': partner.website_url,
                'is_active': partner.is_active,
                'show_on_homepage': partner.show_on_homepage,
            }
        })

    messages.success(request, _("Partner '%(name)s' created successfully.") % {'name': partner.name})
    return redirect('admin-partners')


@superadmin_required
@require_POST
def admin_partner_update(request, pk):
    """Update details for an existing partner, optionally replacing their logo."""
    partner = get_object_or_404(PartnerOrganization, pk=pk, is_deleted=False)

    name = (request.POST.get('name') or '').strip()
    website_url_raw = request.POST.get('website_url', partner.website_url)
    description = (request.POST.get('description') or '').strip()

    if not name:
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': _("Partner name is required.")}, status=400)
        messages.error(request, _("Partner name is required."))
        return redirect('admin-partners')

    try:
        website_url = clean_partner_url(website_url_raw)
    except ValidationError as err:
        msg = '; '.join(err.messages) if hasattr(err, 'messages') else str(err)
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('admin-partners')

    before_state = {
        'name': partner.name,
        'website_url': partner.website_url,
        'description': partner.description,
    }

    partner.name = name
    partner.website_url = website_url
    partner.description = description

    # Optional logo replacement
    new_logo = request.FILES.get('logo')
    if new_logo:
        try:
            file_size, width, height, checksum = validate_partner_logo(new_logo)
            partner.logo = new_logo
            partner.file_size = file_size
            partner.width = width
            partner.height = height
            partner.checksum = checksum
        except ValidationError as err:
            msg = '; '.join(err.messages) if hasattr(err, 'messages') else str(err)
            if _wants_json(request):
                return JsonResponse({'status': 'error', 'message': msg}, status=400)
            messages.error(request, msg)
            return redirect('admin-partners')

    partner.save()
    invalidate_partner_caches()

    record_admin_action(
        request.user,
        'PARTNER_ORGANIZATION_UPDATED',
        'partner_organization',
        str(partner.id),
        before=before_state,
        after={
            'name': partner.name,
            'website_url': partner.website_url,
            'description': partner.description,
        },
        request=request
    )

    if _wants_json(request):
        return JsonResponse({
            'status': 'ok',
            'message': _("Partner '%(name)s' updated successfully.") % {'name': partner.name},
            'partner': {
                'id': str(partner.id),
                'name': partner.name,
                'logo_url': partner.logo_url,
                'website_url': partner.website_url,
            }
        })

    messages.success(request, _("Partner '%(name)s' updated successfully.") % {'name': partner.name})
    return redirect('admin-partners')


@superadmin_required
@require_POST
def admin_partner_toggle(request, pk):
    """Toggle is_active or show_on_homepage for a partner."""
    partner = get_object_or_404(PartnerOrganization, pk=pk, is_deleted=False)

    field = request.POST.get('field', '')
    if field not in ('is_active', 'show_on_homepage'):
        return JsonResponse({'status': 'error', 'message': _("Invalid toggle field.")}, status=400)

    val_raw = request.POST.get('value')
    if val_raw is not None:
        new_val = str(val_raw).lower() in ('true', '1', 'on')
    else:
        new_val = not getattr(partner, field)

    before_val = getattr(partner, field)
    setattr(partner, field, new_val)
    partner.save(update_fields=[field, 'updated_at'])

    invalidate_partner_caches()

    record_admin_action(
        request.user,
        'PARTNER_ORGANIZATION_TOGGLED',
        'partner_organization',
        str(partner.id),
        before={field: before_val},
        after={field: new_val},
        request=request
    )

    return JsonResponse({
        'status': 'ok',
        'field': field,
        'value': new_val,
        'message': _("Field '%(field)s' updated.") % {'field': field}
    })


@superadmin_required
@require_POST
def admin_partner_delete(request, pk):
    """Soft-delete a partner organization."""
    partner = get_object_or_404(PartnerOrganization, pk=pk, is_deleted=False)
    partner.soft_delete()

    invalidate_partner_caches()

    record_admin_action(
        request.user,
        'PARTNER_ORGANIZATION_DELETED',
        'partner_organization',
        str(partner.id),
        before={'is_deleted': False},
        after={'is_deleted': True},
        request=request
    )

    if _wants_json(request):
        return JsonResponse({
            'status': 'ok',
            'message': _("Partner '%(name)s' deleted.") % {'name': partner.name}
        })

    messages.success(request, _("Partner '%(name)s' deleted.") % {'name': partner.name})
    return redirect('admin-partners')


@superadmin_required
@require_POST
def admin_partners_reorder(request):
    """Persist new display order for partners."""
    order_str = request.POST.get('order', '')
    if not order_str:
        return JsonResponse({'status': 'error', 'message': _("Order specification is required.")}, status=400)

    order_ids = [s.strip() for s in order_str.split(',') if s.strip()]
    for idx, partner_id in enumerate(order_ids):
        try:
            PartnerOrganization.objects.filter(pk=uuid.UUID(partner_id), is_deleted=False).update(display_order=idx)
        except (ValueError, TypeError):
            continue

    invalidate_partner_caches()

    record_admin_action(
        request.user,
        'PARTNER_ORGANIZATIONS_REORDERED',
        'partner_organization',
        'bulk',
        extra={'order': order_ids},
        request=request
    )

    return JsonResponse({'status': 'ok', 'message': _("Partner display order updated.")})


def partners_directory_view(request):
    """Public directory of all active trusted partners and affiliates."""
    from apps.core.partner_services import get_all_active_partners
    partners = get_all_active_partners()
    return render(request, 'partners/index.html', {
        'partners': partners,
        'partners_count': len(partners),
    })
