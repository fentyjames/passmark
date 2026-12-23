"""The "how to use" video in the floating homepage box (GuideVideoConfig).

Managed on ``/admin-tools/hero-images/`` ("How-to video"): platform staff only,
POST only, audited, JSON errors in the API shape (same gate and helpers as
``hero_views``). Files stay under ``MEDIA_ROOT/guide_videos/`` and are streamed
with HTTP range support, so visitors can seek.
"""
import os

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.audit_chain import record_admin_action
from apps.core.branding import delete_files
from apps.core.hero_views import _error, platform_admin_page
from apps.core.models import GuideVideoConfig

MAX_BYTES = 100 * 1024 * 1024  # 100 MB


def validate_video(file_obj):
    """Extension, size and file signature (a renamed file of another type is refused)."""
    ext = os.path.splitext(file_obj.name or '')[1].lower()
    if ext not in ('.mp4', '.webm'):
        raise ValidationError(_("Use an MP4 or WEBM video."))
    if file_obj.size > MAX_BYTES:
        raise ValidationError(_("This video is larger than %(mb)s MB.") % {'mb': MAX_BYTES // (1024 * 1024)})
    file_obj.seek(0)
    head = file_obj.read(12)
    file_obj.seek(0)
    ok = head[4:8] == b'ftyp' if ext == '.mp4' else head[:4] == b'\x1a\x45\xdf\xa3'
    if not ok:
        raise ValidationError(_("This file is not a readable video."))


def payload(cfg):
    has = bool(cfg.video)
    return {
        'has_video': has,
        'url': cfg.video.url if has else '',
        'name': cfg.original_name,
        'file_size': cfg.file_size,
        'enabled': cfg.enabled,
        'start_open': cfg.start_open,
        'title': cfg.title,
        'description': cfg.description,
    }


def get_guide_video():
    """What the homepage box shows, or None when there is nothing to show."""
    cfg = GuideVideoConfig.objects.filter(pk=1, enabled=True).exclude(video='').first()
    if cfg is None or not cfg.video.storage.exists(cfg.video.name):
        return None
    return payload(cfg)


def _audit(request, action, before, cfg):
    record_admin_action(request.user, action, 'guide_video_config', '1',
                        before=before, after=payload(cfg), request=request)


@platform_admin_page
@require_POST
def guide_video_upload(request):
    f = request.FILES.get('video')
    if not f:
        return _error(_("Choose a video file."), field='video')
    try:
        validate_video(f)
    except ValidationError as err:
        return _error(' '.join(err.messages), field='video')
    cfg = GuideVideoConfig.get_solo()
    before, old = payload(cfg), cfg.video.name
    cfg.original_name = os.path.basename(f.name)[-150:]
    cfg.file_size = f.size
    cfg.video.save(f.name, f, save=False)
    cfg.save()
    if old:
        transaction.on_commit(lambda: delete_files([old]))
    _audit(request, 'GUIDE_VIDEO_UPLOAD', before, cfg)
    return JsonResponse({'video': payload(cfg)})


@platform_admin_page
@require_POST
def guide_video_settings(request):
    cfg = GuideVideoConfig.get_solo()
    before = payload(cfg)
    for field in ('enabled', 'start_open'):
        if field in request.POST:
            setattr(cfg, field, request.POST[field].lower() in ('true', '1', 'on'))
    for field in ('title', 'description'):
        if field in request.POST:
            value = ' '.join(request.POST[field].split())
            limit = GuideVideoConfig._meta.get_field(field).max_length
            if len(value) > limit:
                return _error(_("Use at most %(n)s characters.") % {'n': limit}, field=field)
            setattr(cfg, field, value)
    cfg.save()
    _audit(request, 'GUIDE_VIDEO_SETTINGS', before, cfg)
    return JsonResponse({'video': payload(cfg)})


@platform_admin_page
@require_POST
def guide_video_remove(request):
    cfg = GuideVideoConfig.get_solo()
    if cfg.video:
        before, old = payload(cfg), cfg.video.name
        cfg.video, cfg.original_name, cfg.file_size = '', '', 0
        cfg.save()
        transaction.on_commit(lambda: delete_files([old]))
        _audit(request, 'GUIDE_VIDEO_REMOVE', before, cfg)
    return JsonResponse({'video': payload(cfg)})
