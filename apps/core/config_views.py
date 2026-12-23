"""System configuration API (/api/v1/platform-config/), behind
/admin-tools/system-config/. Superadmins, and platform-level admins granted
`analytics.systemconfig_manage` (apps.accounts.permissions.can_manage_platform_config).

* sections `sms`, `email`, `ai_providers`, `social_login`, ... -- runtime_config overrides, validated
  and hash-chain audited by `set_overrides()`;
* secrets -- write-only: PUT a value, DELETE it; responses carry only
  `secrets_store.status()` (set / source / last four of long keys);
* tests -- a test SMS, a test email, an AI provider's model list (a free
  call); results are short codes, never a provider's reply or exception text;
* storage, backup and integration status -- read-only, booleans and sizes,
  no filesystem paths and no secret values.
"""
import logging
import shutil
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import CanManagePlatformConfig, IsActiveUser

from . import mailer, runtime_config, secrets_store

logger = logging.getLogger(__name__)

BACKUP_STALE_DAYS = 7


def _drf_error(e):
    return ValidationError(e.message_dict if hasattr(e, 'error_dict') else {'detail': e.messages})


def _storage():
    media = Path(settings.MEDIA_ROOT) if settings.MEDIA_ROOT else None
    info = {
        'media_root_exists': bool(media and media.is_dir()),
        'max_upload_mb': round(getattr(settings, 'DATA_UPLOAD_MAX_MEMORY_SIZE', 0) / (1024 * 1024)),
        'x_accel_redirect': bool(getattr(settings, 'USE_X_ACCEL_REDIRECT', False)),
        'finance_private_root': bool(getattr(settings, 'FINANCE_PRIVATE_ROOT', None)),
        'registration_private_root': bool(getattr(settings, 'REGISTRATION_PRIVATE_ROOT', None)),
        'disk_total': None, 'disk_free': None,
    }
    if info['media_root_exists']:
        try:
            usage = shutil.disk_usage(media)
            info.update(disk_total=usage.total, disk_free=usage.free)
        except OSError:
            pass
    return info


def _backups():
    folder = Path(settings.BASE_DIR) / 'backups'
    files = []
    if folder.is_dir():
        for f in folder.glob('passmark_backup_*.tar.gz'):
            try:
                st = f.stat()
            except OSError:
                continue
            files.append({'name': f.name, 'size': st.st_size,
                          'created_at': datetime.fromtimestamp(st.st_mtime, tz=dt_timezone.utc)})
    files.sort(key=lambda r: r['created_at'], reverse=True)
    latest = files[0]['created_at'] if files else None
    return {
        'count': len(files),
        'recent': files[:5],
        'stale': latest is None or (timezone.now() - latest).days >= BACKUP_STALE_DAYS,
        'stale_after_days': BACKUP_STALE_DAYS,
    }


def _integrations():
    from . import scanning
    return {
        'debug': bool(settings.DEBUG),
        'secure_cookies': bool(getattr(settings, 'SESSION_COOKIE_SECURE', False)),
        'upload_scanning': scanning.effective_backend(),
        'audit_chain_secret_dedicated': bool(getattr(settings, 'AUDIT_CHAIN_SECRET', '')),
        'sentry': bool(getattr(settings, 'SENTRY_DSN', '') or ''),
        'jitsi_secret': bool(getattr(settings, 'JITSI_APP_SECRET', '')),
        'livestream_webhook_secret': bool(getattr(settings, 'LIVESTREAM_WEBHOOK_SECRET', '')),
        'mode': getattr(settings, 'PASSMARK_MODE', 'lan'),
    }


def _payload(user):
    from apps.accounts import social_auth
    effective_ai = runtime_config.ai_providers()
    return {
        'is_superadmin': bool(user.is_superuser or user.role == 'superadmin'),
        'online_ai_allowed': runtime_config.online_allowed(),
        'sections': {s: runtime_config.describe(s) for s in runtime_config.SYSTEM_CONFIG_SECTIONS},
        'effective_ai': {k: effective_ai[k] for k in ('default_provider', 'fallback_provider')},
        'secrets': secrets_store.all_status(),
        'dedicated_encryption_key': bool(getattr(settings, 'CONFIG_ENCRYPTION_KEY', '')),
        'storage': _storage(),
        'backups': _backups(),
        'integrations': _integrations(),
        'social_return_url': social_auth.return_url(),
    }


class PlatformConfigView(APIView):
    """GET everything the page shows."""
    permission_classes = [IsActiveUser, CanManagePlatformConfig]

    def get(self, request):
        return Response(_payload(request.user))


class PlatformConfigSectionView(APIView):
    """PUT a partial {field: value} for sms / email / ai_providers; null puts
    a field back to the server default."""
    permission_classes = [IsActiveUser, CanManagePlatformConfig]

    def put(self, request, section):
        if section not in runtime_config.SYSTEM_CONFIG_SECTIONS:
            raise NotFound()
        try:
            runtime_config.set_overrides(request.user, section, request.data, request=request)
        except DjangoValidationError as e:
            raise _drf_error(e)
        return Response(runtime_config.describe(section))


class PlatformSecretView(APIView):
    """PUT {"value": "..."} saves or rotates a secret; DELETE removes it.
    The value is never echoed back."""
    permission_classes = [IsActiveUser, CanManagePlatformConfig]

    def _name(self, name):
        if name not in secrets_store.SECRETS:
            raise NotFound()
        return name

    def put(self, request, name):
        name = self._name(name)
        value = request.data.get('value') if isinstance(request.data, dict) else None
        try:
            return Response(secrets_store.set_secret(request.user, name, value, request=request))
        except DjangoValidationError as e:
            raise ValidationError({'value': e.messages[0]})

    def delete(self, request, name):
        return Response(secrets_store.clear_secret(request.user, self._name(name), request=request))


class PlatformConfigTestView(APIView):
    """POST test/sms {phone} | test/email {to} | test/<openai|anthropic|gemini> | test/ollama
    | test/<google|apple>-signin (setup check of the saved values)."""
    permission_classes = [IsActiveUser, CanManagePlatformConfig]

    def post(self, request, target):
        data = request.data if isinstance(request.data, dict) else {}
        if target == 'sms':
            return self._sms(request, data)
        if target == 'email':
            return self._email(request, data)
        if target == 'ollama':
            return self._ollama()
        if target in ('google-signin', 'apple-signin'):
            return self._social(request, target.partition('-')[0])
        if target in runtime_config.ONLINE_PROVIDERS:
            return self._provider(request, target)
        raise NotFound()

    def _sms(self, request, data):
        from apps.accounts.phone import mask_phone, normalize_phone
        from apps.notifications import sms
        try:
            phone = normalize_phone(data.get('phone'))
        except DjangoValidationError:
            phone = ''
        if not phone:
            raise ValidationError({'phone': 'Enter a valid phone number.'})
        if not sms.is_enabled():
            return Response({'ok': False, 'error': 'sms_disabled'}, status=status.HTTP_409_CONFLICT)
        text = 'PassMark Online: this is a test message from System configuration.'
        msg = sms.queue_sms(phone, text, 'test', preview=text)
        if msg is not None and msg.status == msg.STATUS_QUEUED:
            msg = sms.deliver(msg.pk) or msg
        ok = msg is not None and msg.status in (msg.STATUS_SUBMITTED, msg.STATUS_ACCEPTED, msg.STATUS_DELIVERED)
        result = {'ok': ok, 'status': msg.status if msg else 'not_queued',
                  'error': (msg.last_error if msg else 'not_queued') if not ok else ''}
        record_admin_action(request.user, 'SMS_TEST_SENT', 'system_config', 'security.sms',
                            after={'to': mask_phone(phone), **result}, request=request)
        return Response(result)

    def _email(self, request, data):
        to = str(data.get('to') or '').strip()
        try:
            validate_email(to)
        except DjangoValidationError:
            raise ValidationError({'to': 'Enter a valid email address.'})
        if not mailer.is_enabled():
            return Response({'ok': False, 'error': 'email_disabled'}, status=status.HTTP_409_CONFLICT)
        try:
            mailer.send('PassMark Online test email',
                        'This is a test message from System configuration. Outgoing email works.',
                        [to], fail_silently=False)
            result = {'ok': True, 'error': ''}
        except Exception as e:
            result = {'ok': False, 'error': mailer.error_code(e)}
            logger.warning('Test email failed: %s', result['error'])
        record_admin_action(request.user, 'EMAIL_TEST_SENT', 'system_config', 'security.email',
                            after={'to_domain': to.rpartition('@')[2], **result}, request=request)
        return Response(result)

    def _ollama(self):
        from apps.core.ai.ollama_client import OllamaClient
        client = OllamaClient(timeout=5)
        try:
            client.running_models()      # raises when unreachable (list_models swallows errors)
            names = sorted(m['name'] for m in client.list_models() if m.get('name'))
        except Exception:
            return Response({'ok': False, 'error': 'unreachable'})
        names = [n for n in names if not runtime_config.is_cloud_model(n)]
        return Response({'ok': True, 'models': names})

    def _social(self, request, provider):
        """Codes only. Whether the provider accepts the ID shows at the first real
        sign-in: neither Google nor Apple offers a check for that."""
        from apps.accounts import social_auth
        site = urlsplit(social_auth.return_url())
        config = runtime_config.social_login()
        if not config[f'{provider}_enabled']:
            error = 'social_off'
        elif not config[social_auth.PROVIDERS[provider]['id_field']]:
            error = 'social_no_id'
        elif site.scheme != 'https' or not social_auth.is_public_domain(site.hostname):
            error = 'social_no_domain'
        elif not social_auth.keys_reachable(provider):
            error = 'network'
        else:
            error = ''
        result = {'ok': not error, 'error': error}
        record_admin_action(request.user, 'SOCIAL_LOGIN_CHECKED', 'system_config', 'security.social_login',
                            after={'provider': provider, **result}, request=request)
        return Response(result)

    def _provider(self, request, name):
        from apps.core.ai.providers import get_provider
        if not runtime_config.online_allowed():
            return Response({'ok': False, 'error': 'online_disabled'}, status=status.HTTP_409_CONFLICT)
        # the saved (not gated) settings: a provider can be tested before it is turned on
        result = get_provider(name, runtime_config.get('ai_providers')).test_connection()
        record_admin_action(request.user, 'AI_PROVIDER_TESTED', 'system_config', 'security.ai_providers',
                            after={'provider': name, 'ok': result['ok'], 'error': result.get('error', '')},
                            request=request)
        return Response(result)
