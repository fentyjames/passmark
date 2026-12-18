import json
import uuid
from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import _is_superadmin, resolve_request_user
from apps.core.models import AboutUsConfig, StaffMember
from apps.core.staff_services import (
    clean_staff_url,
    get_about_config,
    get_all_active_staff,
    get_homepage_staff,
    clean_staff_photo,
    invalidate_staff_caches,
)


def superadmin_required(view_func):
    """View decorator restricting access exclusively to platform superusers / superadmins."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = resolve_request_user(request)
        if user is None or not getattr(user, 'is_authenticated', False):
            return redirect_to_login(request.get_full_path())
        if not _is_superadmin(user):
            raise PermissionDenied(_("Only superadministrators may manage staff and About Us settings."))
        return view_func(request, *args, **kwargs)
    return _wrapped


def _wants_json(request):
    return (
        request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('accept', '')
        or request.content_type == 'application/json'
    )


def _get_payload(request):
    """Extract request body as dict when JSON is sent, otherwise return request.POST."""
    if request.content_type == 'application/json':
        try:
            data = json.loads(request.body.decode('utf-8') or '{}')
            return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}
    return request.POST


def _parse_bool(value, default=True):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ('true', '1', 'on', 'yes')


def _error_response(request, message, status=400, redirect_name='admin-staff'):
    if _wants_json(request):
        return JsonResponse({'status': 'error', 'message': message}, status=status)
    messages.error(request, message)
    return redirect(redirect_name)


def _format_validation_error(err):
    return '; '.join(err.messages) if hasattr(err, 'messages') else str(err)


def _validate_contact_fields(email, linkedin_raw, twitter_raw):
    """Validate optional staff email and social profile URLs."""
    if email:
        validate_email(email)
    linkedin_url = clean_staff_url(linkedin_raw)
    twitter_url = clean_staff_url(twitter_raw)
    return email, linkedin_url, twitter_url


def _serialize_staff(staff):
    return {
        'id': str(staff.id),
        'name': staff.name,
        'role': staff.role,
        'photo_url': staff.photo_url,
        'email': staff.email,
        'linkedin_url': staff.linkedin_url,
        'twitter_url': staff.twitter_url,
        'display_order': staff.display_order,
        'is_active': staff.is_active,
        'show_on_homepage': staff.show_on_homepage,
    }


@superadmin_required
def admin_staff_list(request):
    """Superadmin workspace for managing staff members and About Us configuration."""
    staff_members = list(
        StaffMember.objects.filter(is_deleted=False).order_by('display_order', '-created_at')
    )

    total_count = len(staff_members)
    active_count = sum(1 for s in staff_members if s.is_active)
    homepage_count = sum(1 for s in staff_members if s.is_active and s.show_on_homepage)
    about_config = AboutUsConfig.get_solo()

    context = {
        'staff_members': staff_members,
        'total_count': total_count,
        'active_count': active_count,
        'homepage_count': homepage_count,
        'about_config': about_config,
    }
    return render(request, 'admin_tools/staff.html', context)


@superadmin_required
@require_POST
def admin_staff_create(request):
    """Create a new staff member with optional validated photo and social links."""
    name = (request.POST.get('name') or '').strip()
    role = (request.POST.get('role') or '').strip()
    bio = (request.POST.get('bio') or '').strip()
    email_raw = (request.POST.get('email') or '').strip()
    linkedin_raw = request.POST.get('linkedin_url', '')
    twitter_raw = request.POST.get('twitter_url', '')
    display_order_raw = request.POST.get('display_order', '0')
    is_active_val = _parse_bool(request.POST.get('is_active', 'true'), default=True)
    show_on_homepage_val = _parse_bool(request.POST.get('show_on_homepage', 'true'), default=True)

    if not name:
        return _error_response(request, _("Staff member name is required."))
    if not role:
        return _error_response(request, _("Staff member role is required."))

    try:
        email, linkedin_url, twitter_url = _validate_contact_fields(
            email_raw, linkedin_raw, twitter_raw
        )
    except ValidationError as err:
        return _error_response(request, _format_validation_error(err))

    try:
        display_order = max(0, min(int(display_order_raw), 100000))
    except (ValueError, TypeError):
        display_order = 0

    photo_file = request.FILES.get('photo')
    file_size, width, height, checksum = 0, 0, 0, ''
    if photo_file:
        try:
            photo_file, file_size, width, height, checksum = clean_staff_photo(photo_file)
        except ValidationError as err:
            return _error_response(request, _format_validation_error(err))

    staff = StaffMember.objects.create(
        name=name,
        role=role,
        photo=photo_file if photo_file else '',
        bio=bio,
        email=email,
        linkedin_url=linkedin_url,
        twitter_url=twitter_url,
        display_order=display_order,
        is_active=is_active_val,
        show_on_homepage=show_on_homepage_val,
        file_size=file_size,
        width=width,
        height=height,
        checksum=checksum,
        created_by=request.user,
    )

    invalidate_staff_caches()

    record_admin_action(
        request.user,
        'STAFF_MEMBER_CREATED',
        'staff_member',
        str(staff.id),
        after={
            'name': staff.name,
            'role': staff.role,
            'display_order': staff.display_order,
            'is_active': staff.is_active,
            'show_on_homepage': staff.show_on_homepage,
            'checksum': staff.checksum,
        },
        request=request,
    )

    msg = _("Staff member '%(name)s' created successfully.") % {'name': staff.name}
    if _wants_json(request):
        return JsonResponse({'status': 'ok', 'message': msg, 'staff': _serialize_staff(staff)})

    messages.success(request, msg)
    return redirect('admin-staff')


@superadmin_required
@require_POST
def admin_staff_update(request, pk):
    """Update fields and optional replacement photo for an existing staff member."""
    staff = get_object_or_404(StaffMember, pk=pk, is_deleted=False)

    name = (request.POST.get('name') or '').strip()
    role = (request.POST.get('role') if 'role' in request.POST else staff.role or '').strip()
    bio = (request.POST.get('bio') if 'bio' in request.POST else staff.bio or '').strip()
    email_raw = (request.POST.get('email') if 'email' in request.POST else staff.email or '').strip()
    linkedin_raw = request.POST.get('linkedin_url', staff.linkedin_url)
    twitter_raw = request.POST.get('twitter_url', staff.twitter_url)

    if not name:
        return _error_response(request, _("Staff member name is required."))
    if not role:
        return _error_response(request, _("Staff member role is required."))

    try:
        email, linkedin_url, twitter_url = _validate_contact_fields(
            email_raw, linkedin_raw, twitter_raw
        )
    except ValidationError as err:
        return _error_response(request, _format_validation_error(err))

    before_state = {
        'name': staff.name,
        'role': staff.role,
        'bio': staff.bio,
        'email': staff.email,
        'linkedin_url': staff.linkedin_url,
        'twitter_url': staff.twitter_url,
        'display_order': staff.display_order,
        'is_active': staff.is_active,
        'show_on_homepage': staff.show_on_homepage,
        'checksum': staff.checksum,
    }

    staff.name = name
    staff.role = role
    staff.bio = bio
    staff.email = email
    staff.linkedin_url = linkedin_url
    staff.twitter_url = twitter_url

    if 'display_order' in request.POST:
        try:
            # Clamp: a huge value overflows the integer column (DB error -> 500).
            staff.display_order = max(0, min(int(request.POST.get('display_order')), 100000))
        except (ValueError, TypeError):
            pass
    if 'is_active' in request.POST:
        staff.is_active = _parse_bool(request.POST.get('is_active'), default=staff.is_active)
    if 'show_on_homepage' in request.POST:
        staff.show_on_homepage = _parse_bool(
            request.POST.get('show_on_homepage'), default=staff.show_on_homepage
        )

    new_photo = request.FILES.get('photo')
    if new_photo:
        try:
            new_photo, file_size, width, height, checksum = clean_staff_photo(new_photo)
            staff.photo = new_photo
            staff.file_size = file_size
            staff.width = width
            staff.height = height
            staff.checksum = checksum
        except ValidationError as err:
            return _error_response(request, _format_validation_error(err))

    staff.save()
    invalidate_staff_caches()

    record_admin_action(
        request.user,
        'STAFF_MEMBER_UPDATED',
        'staff_member',
        str(staff.id),
        before=before_state,
        after={
            'name': staff.name,
            'role': staff.role,
            'bio': staff.bio,
            'email': staff.email,
            'linkedin_url': staff.linkedin_url,
            'twitter_url': staff.twitter_url,
            'display_order': staff.display_order,
            'is_active': staff.is_active,
            'show_on_homepage': staff.show_on_homepage,
            'checksum': staff.checksum,
        },
        request=request,
    )

    msg = _("Staff member '%(name)s' updated successfully.") % {'name': staff.name}
    if _wants_json(request):
        return JsonResponse({'status': 'ok', 'message': msg, 'staff': _serialize_staff(staff)})

    messages.success(request, msg)
    return redirect('admin-staff')


@superadmin_required
@require_POST
def admin_staff_toggle(request, pk):
    """Toggle is_active or show_on_homepage for a staff member (JSON or form POST)."""
    staff = get_object_or_404(StaffMember, pk=pk, is_deleted=False)
    payload = _get_payload(request)

    field = payload.get('field', '')
    if field not in ('is_active', 'show_on_homepage'):
        return JsonResponse({'status': 'error', 'message': _("Invalid toggle field.")}, status=400)

    val_raw = payload.get('value')
    if val_raw is not None:
        new_val = _parse_bool(val_raw)
    else:
        new_val = not getattr(staff, field)

    before_val = getattr(staff, field)
    setattr(staff, field, new_val)
    staff.save(update_fields=[field, 'updated_at'])

    invalidate_staff_caches()

    record_admin_action(
        request.user,
        'STAFF_MEMBER_TOGGLED',
        'staff_member',
        str(staff.id),
        before={field: before_val},
        after={field: new_val},
        request=request,
    )

    return JsonResponse({
        'status': 'ok',
        'field': field,
        'value': new_val,
        'message': _("Field '%(field)s' updated.") % {'field': field},
    })


@superadmin_required
@require_POST
def admin_staff_delete(request, pk):
    """Soft-delete a staff member."""
    staff = get_object_or_404(StaffMember, pk=pk, is_deleted=False)
    staff.soft_delete()

    invalidate_staff_caches()

    record_admin_action(
        request.user,
        'STAFF_MEMBER_DELETED',
        'staff_member',
        str(staff.id),
        before={'is_deleted': False},
        after={'is_deleted': True},
        request=request,
    )

    msg = _("Staff member '%(name)s' deleted.") % {'name': staff.name}
    if _wants_json(request):
        return JsonResponse({'status': 'ok', 'message': msg})

    messages.success(request, msg)
    return redirect('admin-staff')


@superadmin_required
@require_POST
def admin_staff_reorder(request):
    """Persist new display order for staff members."""
    payload = _get_payload(request)
    order_raw = payload.get('order', '')

    if isinstance(order_raw, list):
        order_ids = [str(item).strip() for item in order_raw if str(item).strip()]
    else:
        order_ids = [s.strip() for s in str(order_raw).split(',') if s.strip()]

    if not order_ids:
        return JsonResponse(
            {'status': 'error', 'message': _("Order specification is required.")},
            status=400,
        )

    for idx, staff_id in enumerate(order_ids):
        try:
            StaffMember.objects.filter(pk=uuid.UUID(staff_id), is_deleted=False).update(display_order=idx)
        except (ValueError, TypeError):
            continue

    invalidate_staff_caches()

    record_admin_action(
        request.user,
        'STAFF_MEMBERS_REORDERED',
        'staff_member',
        'bulk',
        extra={'order': order_ids},
        request=request,
    )

    return JsonResponse({'status': 'ok', 'message': _("Staff display order updated.")})


# Pages the About Us form may send you back to (never a URL from the request).
ABOUT_RETURN_PAGES = ('admin-about', 'admin-staff')


@superadmin_required
def admin_about_page(request):
    """Superadmin page for the public /about/ page content (Website & outreach)."""
    return render(request, 'admin_tools/about.html', {'about_config': AboutUsConfig.get_solo()})


@superadmin_required
@require_POST
def admin_about_update(request):
    """Update the singleton AboutUsConfig fields and optional banner image."""
    config = AboutUsConfig.get_solo()
    back = request.POST.get('return_to')
    back = back if back in ABOUT_RETURN_PAGES else 'admin-staff'

    title = (request.POST.get('title') if 'title' in request.POST else config.title or '').strip()
    headline = (request.POST.get('headline') if 'headline' in request.POST else config.headline or '').strip()
    story = (request.POST.get('story') if 'story' in request.POST else config.story or '').strip()
    mission = (request.POST.get('mission') if 'mission' in request.POST else config.mission or '').strip()
    vision = (request.POST.get('vision') if 'vision' in request.POST else config.vision or '').strip()

    if not title:
        return _error_response(request, _("About Us title is required."), redirect_name=back)
    if not headline:
        return _error_response(request, _("About Us headline is required."), redirect_name=back)

    banner_image = request.FILES.get('banner_image')
    if banner_image:
        try:
            banner_image = clean_staff_photo(banner_image)[0]
        except ValidationError as err:
            return _error_response(request, _format_validation_error(err), redirect_name=back)

    before_state = {
        'title': config.title,
        'headline': config.headline,
        'story': config.story,
        'mission': config.mission,
        'vision': config.vision,
        'banner_url': config.banner_url,
    }

    config.title = title
    config.headline = headline
    config.story = story
    config.mission = mission
    config.vision = vision
    if banner_image:
        config.banner_image = banner_image

    config.save()
    invalidate_staff_caches()

    record_admin_action(
        request.user,
        'ABOUT_US_CONFIG_UPDATED',
        'about_us_config',
        str(config.pk),
        before=before_state,
        after={
            'title': config.title,
            'headline': config.headline,
            'story': config.story,
            'mission': config.mission,
            'vision': config.vision,
            'banner_url': config.banner_url,
        },
        request=request,
    )

    msg = _("About Us configuration updated successfully.")
    if _wants_json(request):
        return JsonResponse({
            'status': 'ok',
            'message': msg,
            'about': {
                'title': config.title,
                'headline': config.headline,
                'story': config.story,
                'mission': config.mission,
                'vision': config.vision,
                'banner_url': config.banner_url,
            },
        })

    messages.success(request, msg)
    return redirect(back)


def staff_directory_view(request):
    """Public directory of all active staff and leadership members."""
    staff_members = get_all_active_staff()
    return render(request, 'staff/index.html', {'staff_members': staff_members})


def about_us_view(request):
    """Public /about/ page: the editable AboutUsConfig text (built-in PassMark
    copy where a field is left empty), live usage numbers and the featured
    team (StaffMember with show_on_homepage)."""
    from apps.core.views import _home_usage
    from apps.exambank.models import ExamQuestion

    about_config = get_about_config()
    try:
        questions = ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).count()
    except Exception:
        questions = 0
    return render(request, 'about/index.html', {
        'about': about_config,
        'featured_staff': get_homepage_staff(),
        'usage': _home_usage(),
        'total_questions': questions,
    })
