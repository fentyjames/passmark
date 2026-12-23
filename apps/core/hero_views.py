"""Platform-admin & superadmin management of the homepage hero background images.

Page: ``/admin-tools/hero-images/``. Every mutation is POST, gated to
``is_platform_staff`` (superadmins and platform-wide admins without an
institution), audited through ``record_admin_action`` and answers JSON in the
API error shape (``{detail, status_code, error_type}``) so ``AlDialog.apiError``
can show it. The public list cache is cleared by the model signals in
``hero_services``.
"""
import uuid
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.db import transaction
from django.db.models import Max
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import is_platform_staff, resolve_request_user
from apps.core import branding
from apps.core import hero_services as hs
from apps.core.models import CAPTION_MAX, GuideVideoConfig, HeroBackgroundImage, HeroCarouselConfig, PlatformBrandingConfig


def _error(detail, status=400, error_type='validation_error', **extra):
    return JsonResponse({'detail': detail, 'status_code': status, 'error_type': error_type, **extra},
                        status=status)


def platform_admin_page(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = resolve_request_user(request)
        if user is None or not getattr(user, 'is_authenticated', False):
            if request.method == 'GET':
                return redirect_to_login(request.get_full_path())
            return _error(_("Please sign in again."), 401, 'not_authenticated')
        if not is_platform_staff(user):
            if request.method == 'GET':
                from django.core.exceptions import PermissionDenied
                raise PermissionDenied
            return _error(_("Only a platform administrator or super administrator can manage homepage pictures."), 403,
                          'permission_denied')
        return view_func(request, *args, **kwargs)
    return _wrapped


superadmin_page = platform_admin_page


def _get_or_404(pk):
    return HeroBackgroundImage.objects.filter(pk=pk, is_deleted=False).first()


def _not_found():
    return _error(_("That picture no longer exists."), 404, 'not_found')


def _rows():
    return [hs.hero_payload(h) for h in
            HeroBackgroundImage.objects.filter(is_deleted=False).order_by('display_order', 'created_at')]


def _config_payload(cfg):
    return {
        'enabled': cfg.enabled,
        'interval_seconds': cfg.interval_seconds,
        'bg_mode': cfg.bg_mode,
        'solid_color': cfg.solid_color,
        'gradient_start': cfg.gradient_start,
        'gradient_end': cfg.gradient_end,
        'gradient_angle': cfg.gradient_angle,
        'gradient_animate': cfg.gradient_animate,
        'show_captions': cfg.show_captions,
    }


@superadmin_page
def hero_images_page(request):
    from apps.core import guide_video  # it imports this module's gate and error helpers
    cfg = HeroCarouselConfig.get_solo()
    return render(request, 'admin_tools/hero_images.html', {
        'hero_state': {
            'images': _rows(),
            'config': _config_payload(cfg),
            'intervals': list(HeroCarouselConfig.INTERVAL_CHOICES),
            'angles': list(HeroCarouselConfig.ANGLE_CHOICES),
            'min_contrast': hs.MIN_CONTRAST,
            'caption_max': CAPTION_MAX,
            'max_mb': hs.MAX_BYTES // (1024 * 1024),
            'min_width': hs.MIN_WIDTH,
            'max_files': hs.MAX_FILES_PER_UPLOAD,
            'logo': branding.payload(PlatformBrandingConfig.get_solo()),
            'logo_max_mb': branding.MAX_BYTES // (1024 * 1024),
            'logo_min_side': branding.MIN_SIDE,
            'video': guide_video.payload(GuideVideoConfig.get_solo()),
            'video_max_mb': guide_video.MAX_BYTES // (1024 * 1024),
        },
    })


@superadmin_page
@require_POST
def hero_images_upload(request):
    files = request.FILES.getlist('images')
    if not files:
        return _error(_("Choose at least one picture."))
    if len(files) > hs.MAX_FILES_PER_UPLOAD:
        return _error(_("Upload at most %(n)s pictures at a time.") % {'n': hs.MAX_FILES_PER_UPLOAD})

    created, errors, duplicates = [], [], []
    known = set(HeroBackgroundImage.objects.filter(is_deleted=False).values_list('checksum', flat=True))
    next_order = (HeroBackgroundImage.objects.filter(is_deleted=False)
                  .aggregate(m=Max('display_order'))['m'] or 0) + 1
    for f in files:
        try:
            meta = hs.validate_hero_image(f)
        except ValidationError as err:
            errors.append({'name': f.name, 'detail': ' '.join(err.messages)})
            continue
        if meta[3] in known:
            duplicates.append(f.name)
            continue
        hero = HeroBackgroundImage(display_order=next_order, created_by=request.user,
                                   title=f.name.rsplit('.', 1)[0][:150].replace('_', ' ').replace('-', ' '))
        hs.apply_upload(hero, f, meta)
        hero.save()
        known.add(meta[3])
        next_order += 1
        created.append(hero)
        record_admin_action(request.user, 'HERO_IMAGE_UPLOAD', 'hero_background_image', str(hero.id),
                            after={'title': hero.title, 'checksum': hero.checksum,
                                   'width': hero.width, 'height': hero.height}, request=request)

    status = 201 if created else 400
    body = {'created': [hs.hero_payload(h) for h in created], 'errors': errors, 'duplicates': duplicates}
    if not created:
        body.update({'detail': errors[0]['detail'] if errors else _("These pictures are already in the list."),
                     'status_code': 400, 'error_type': 'validation_error'})
    return JsonResponse(body, status=status)


@superadmin_page
@require_POST
def hero_image_update(request, pk):
    hero = _get_or_404(pk)
    if hero is None:
        return _not_found()
    before = {'title': hero.title, 'description': hero.description, 'caption': hero.caption,
              'checksum': hero.checksum}
    if 'title' in request.POST:
        hero.title = (request.POST.get('title') or '').strip()[:150]
    if 'description' in request.POST:
        hero.description = (request.POST.get('description') or '').strip()[:1000]
    if 'caption' in request.POST:
        caption = ' '.join((request.POST.get('caption') or '').split())  # one line, no stray whitespace
        if len(caption) > CAPTION_MAX:
            return _error(_("Keep the caption to %(n)s characters or fewer.") % {'n': CAPTION_MAX}, field='caption')
        hero.caption = caption
    old_files = []
    new_file = request.FILES.get('image')
    if new_file:
        try:
            meta = hs.validate_hero_image(new_file)
        except ValidationError as err:
            return _error(' '.join(err.messages))
        if HeroBackgroundImage.objects.filter(is_deleted=False, checksum=meta[3]).exclude(pk=hero.pk).exists():
            return _error(_("This picture is already in the list."))
        old_files = hs.apply_upload(hero, new_file, meta)
    hero.save()
    if old_files:
        transaction.on_commit(lambda: hs.delete_files(old_files))
    record_admin_action(request.user, 'HERO_IMAGE_UPDATE', 'hero_background_image', str(hero.id),
                        before=before,
                        after={'title': hero.title, 'description': hero.description, 'caption': hero.caption,
                               'checksum': hero.checksum},
                        request=request)
    return JsonResponse({'image': hs.hero_payload(hero)})


@superadmin_page
@require_POST
def hero_image_toggle(request, pk):
    hero = _get_or_404(pk)
    if hero is None:
        return _not_found()
    raw = request.POST.get('value')
    new_val = (str(raw).lower() in ('true', '1', 'on')) if raw is not None else not hero.is_active
    before = hero.is_active
    hero.is_active = new_val
    hero.save(update_fields=['is_active', 'updated_at'])
    record_admin_action(request.user, 'HERO_IMAGE_SHOW' if new_val else 'HERO_IMAGE_HIDE',
                        'hero_background_image', str(hero.id),
                        before={'is_active': before}, after={'is_active': new_val}, request=request)
    return JsonResponse({'image': hs.hero_payload(hero)})


@superadmin_page
@require_POST
def hero_image_delete(request, pk):
    hero = _get_or_404(pk)
    if hero is None:
        return _not_found()
    hero.is_deleted = True
    hero.is_active = False
    hero.save(update_fields=['is_deleted', 'is_active', 'updated_at'])
    record_admin_action(request.user, 'HERO_IMAGE_DELETE', 'hero_background_image', str(hero.id),
                        before={'is_deleted': False}, after={'is_deleted': True}, request=request)
    return JsonResponse({'deleted': str(hero.id)})


@superadmin_page
@require_POST
def hero_images_reorder(request):
    raw = request.POST.getlist('order[]') or (request.POST.get('order') or '').split(',')
    ids = []
    for s in raw:
        try:
            ids.append(uuid.UUID(s.strip()))
        except (ValueError, AttributeError):
            continue
    if not ids:
        return _error(_("No order was sent."))
    existing = set(HeroBackgroundImage.objects.filter(pk__in=ids, is_deleted=False).values_list('pk', flat=True))
    with transaction.atomic():
        for idx, pk in enumerate([i for i in ids if i in existing], start=1):
            HeroBackgroundImage.objects.filter(pk=pk).update(display_order=idx)
    hs.clear_cache()  # .update() sends no post_save
    record_admin_action(request.user, 'HERO_IMAGE_REORDER', 'hero_background_image', 'bulk',
                        extra={'order': [str(i) for i in ids if i in existing]}, request=request)
    return JsonResponse({'images': _rows()})


@superadmin_page
@require_POST
def hero_carousel_settings(request):
    cfg = HeroCarouselConfig.get_solo()
    before = _config_payload(cfg)
    if 'enabled' in request.POST:
        cfg.enabled = str(request.POST.get('enabled')).lower() in ('true', '1', 'on')
    if 'interval_seconds' in request.POST:
        try:
            interval = int(request.POST.get('interval_seconds'))
        except (TypeError, ValueError):
            interval = -1
        if interval not in HeroCarouselConfig.INTERVAL_CHOICES:
            return _error(_("Choose one of the listed speeds."))
        cfg.interval_seconds = interval
    if 'bg_mode' in request.POST:
        mode = request.POST.get('bg_mode')
        if mode not in dict(HeroCarouselConfig.BG_CHOICES):
            return _error(_("Choose one of the listed background styles."))
        cfg.bg_mode = mode
    if 'gradient_angle' in request.POST:
        try:
            angle = int(request.POST.get('gradient_angle'))
        except (TypeError, ValueError):
            angle = -1
        if angle not in HeroCarouselConfig.ANGLE_CHOICES:
            return _error(_("Choose one of the listed directions."))
        cfg.gradient_angle = angle
    if 'show_captions' in request.POST:
        cfg.show_captions = str(request.POST.get('show_captions')).lower() in ('true', '1', 'on')
    if 'gradient_animate' in request.POST:
        cfg.gradient_animate = str(request.POST.get('gradient_animate')).lower() in ('true', '1', 'on')
    for field in ('solid_color', 'gradient_start', 'gradient_end'):
        if field in request.POST:
            try:
                setattr(cfg, field, hs.require_readable(hs.clean_hex(request.POST.get(field))))
            except ValidationError as err:
                return _error(' '.join(err.messages), field=field)
    cfg.save()
    record_admin_action(request.user, 'HERO_CAROUSEL_SETTINGS', 'hero_carousel_config', '1',
                        before=before, after=_config_payload(cfg), request=request)
    return JsonResponse({'config': _config_payload(cfg)})


# ── Platform logo (shown across the app and on every PDF) ─────────────────

@superadmin_page
@require_POST
def platform_logo_upload(request):
    f = request.FILES.get('logo')
    if not f:
        return _error(_("Choose a logo file."), field='logo')
    try:
        meta = branding.validate_logo(f)
    except ValidationError as err:
        return _error(' '.join(err.messages), field='logo')
    cfg = PlatformBrandingConfig.get_solo()
    before = {'checksum': cfg.checksum, 'has_logo': bool(cfg.logo)}
    try:
        old_files = branding.apply_logo(cfg, f, meta)
    except Exception:
        return _error(_("This file is not a readable picture."), field='logo')
    cfg.save()
    if old_files:
        transaction.on_commit(lambda: branding.delete_files(old_files))
    record_admin_action(request.user, 'PLATFORM_LOGO_UPLOAD', 'platform_branding_config', '1',
                        before=before,
                        after={'checksum': cfg.checksum, 'width': cfg.width, 'height': cfg.height},
                        request=request)
    return JsonResponse({'logo': branding.payload(cfg)})


@superadmin_page
@require_POST
def platform_logo_remove(request):
    cfg = PlatformBrandingConfig.get_solo()
    if not cfg.logo:
        return JsonResponse({'logo': branding.payload(cfg)})
    old_files = [cfg.logo.name]
    before = {'checksum': cfg.checksum, 'has_logo': True}
    cfg.logo = None
    cfg.width = cfg.height = cfg.file_size = 0
    cfg.checksum = ''
    cfg.save()
    transaction.on_commit(lambda: branding.delete_files(old_files))
    record_admin_action(request.user, 'PLATFORM_LOGO_REMOVE', 'platform_branding_config', '1',
                        before=before, after={'has_logo': False}, request=request)
    return JsonResponse({'logo': branding.payload(cfg)})
