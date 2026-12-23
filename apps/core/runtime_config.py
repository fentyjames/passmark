"""Service settings a super admin can change from /admin-tools/security/
without editing .env: the AI tutor's model and generation limits, the Jitsi
server browsers load meetings from, and the MediaMTX playback/ingest URLs.

Each section is one SystemConfig row under `security.` (hidden from the
admin-level /api/v1/system-config/ and read-only in Django admin, like
`security.upload_scanning`). A row holds only the fields someone overrode;
everything else follows settings/.env. Values are cached briefly per process,
and every change goes through set_overrides() so it lands in the hash-chained
audit log.

Addresses the *server* connects to (OLLAMA_BASE_URL, clamd) stay env-only:
letting the UI point the server at an arbitrary host would be an SSRF hole.
Everything here is either a model name, a number, or a URL that *browsers*
open (Jitsi, HLS, RTMP for OBS) -- except the System configuration sections
(`sms`, `email`, `ai_providers`, /admin-tools/system-config/), whose gateway
and API base URLs go through apps.core.outbound (public HTTPS only, checked
again on every use). Their API keys and passwords are not here at all: they
live encrypted in apps.core.secrets_store."""
import ipaddress
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError

CACHE_PREFIX = 'runtime_config:'
_TTL = 15

_MODEL_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/\-]{0,99}$')
_HOST_RE = re.compile(r'^(?=.{1,253}(:\d{1,5})?$)[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?(:\d{1,5})?$')
_PATH_RE = re.compile(r'^/[A-Za-z0-9._~/\-]*$')
_CGNAT = ipaddress.ip_network('100.64.0.0/10')


def is_cloud_model(name):
    """Ollama 'cloud' models (e.g. kimi-k2.6:cloud) run on ollama.com, not
    this server: using one would send students' questions to the internet."""
    return bool(name) and (name.endswith(':cloud') or name.endswith('-cloud'))


def _local_model(value):
    value = _text(_MODEL_RE, 'Use an Ollama model name such as llama3.1:8b.')(value)
    if is_cloud_model(value):
        raise ValidationError('Cloud models send questions to the internet; choose a model installed on this server.')
    return value


def _text(pattern, message):
    def check(value):
        if not isinstance(value, str) or not pattern.match(value.strip()):
            raise ValidationError(message)
        return value.strip()
    return check


def _number(kind, lo, hi):
    def check(value):
        if isinstance(value, bool):
            raise ValidationError(f'Enter a number between {lo} and {hi}.')
        try:
            value = kind(value)
        except (TypeError, ValueError):
            raise ValidationError(f'Enter a number between {lo} and {hi}.')
        if not lo <= value <= hi:
            raise ValidationError(f'Enter a number between {lo} and {hi}.')
        return value
    return check


def _boolean(value):
    if not isinstance(value, bool):
        raise ValidationError('Send true or false.')
    return value


def _url(schemes, allow_path=False):
    def check(value):
        if not isinstance(value, str) or not value.strip():
            raise ValidationError('Enter a URL.')
        value = value.strip().rstrip('/')
        if allow_path and value.startswith('/'):
            if not _PATH_RE.match(value):
                raise ValidationError('Use a path such as /hls.')
            return value
        parts = urlsplit(value)
        if parts.scheme not in schemes or not parts.hostname or parts.query or parts.fragment \
                or parts.username or parts.password:
            raise ValidationError(f'Use a {" or ".join(s + "://" for s in schemes)} address.')
        if parts.path and not _PATH_RE.match(parts.path):
            raise ValidationError('The path may only contain letters, numbers and / . _ -')
        try:
            parts.port
        except ValueError:
            raise ValidationError('The port must be a number.')
        return value
    return check


def _social_url(value):
    if value is None:
        return ''
    if not isinstance(value, str):
        raise ValidationError('Enter a valid URL.')
    val = value.strip()
    if not val:
        return ''
    parts = urlsplit(val)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        raise ValidationError('Enter a valid web URL starting with https:// or http://.')
    return val


def _social_media_defaults():
    return {
        'facebook': '',
        'x': '',
        'linkedin': '',
        'telegram': '',
        'whatsapp': '',
    }


def _jitsi_domain(value):
    if not isinstance(value, str):
        raise ValidationError('Enter a host name.')
    value = value.strip().rstrip('/')
    for prefix in ('https://', 'http://'):
        if value.lower().startswith(prefix):
            value = value[len(prefix):]
    if not _HOST_RE.match(value):
        raise ValidationError('Enter a host name with an optional port, e.g. 192.168.1.10:8443.')
    return value


def _model_list(value):
    if not isinstance(value, list) or len(value) > 50:
        raise ValidationError('Send a list of model names.')
    out = []
    for name in value:
        name = _local_model(name)
        if name not in out:
            out.append(name)
    return out


def _jwt_enabled(value):
    value = _boolean(value)
    if value and not getattr(settings, 'JITSI_APP_SECRET', ''):
        raise ValidationError('Set JITSI_APP_SECRET in the server .env (the same value as the '
                              "Jitsi server's JWT_APP_SECRET) before turning room tokens on.")
    return value


def _ai_defaults():
    cfg = getattr(settings, 'AI_TUTOR_CONFIG', {})
    return {
        'enabled': bool(getattr(settings, 'AI_TUTOR_ENABLED', True)),
        'allowed_models': [],
        'chat_model': settings.OLLAMA_DEFAULT_MODEL,
        'temperature': float(cfg.get('temperature', 0.7)),
        'max_tokens': int(cfg.get('max_tokens', 2048)),
        'max_history_messages': int(cfg.get('max_history_messages', 20)),
    }


def _network_enabled():
    # read the stored row directly: network() -> get() -> defaults would recurse
    # if the network section ever looked at meetings
    return bool(_stored('network').get('enabled', False))


def _meeting_defaults():
    domain = getattr(settings, 'JITSI_DOMAIN', 'meet.jit.si')
    if _network_enabled():
        domain = 'passmark.internal:8443'   # Jitsi PUBLIC_URL follows (lan_watch)
    return {
        'jitsi_domain': domain,
        'public_fallback': bool(getattr(settings, 'JITSI_PUBLIC_FALLBACK', False)),
        'jwt_enabled': bool(getattr(settings, 'JITSI_JWT_ENABLED', False)),
    }


def _livestream_defaults():
    return {
        'hls_base': getattr(settings, 'LIVESTREAM_HLS_BASE', 'http://passmark.local/hls'),
        'rtmp_base': getattr(settings, 'LIVESTREAM_RTMP_BASE', 'rtmp://passmark.local:1935'),
    }


_SESSION_LIMIT_DEFAULTS = {'guest': 1, 'student': 3, 'parent': 3, 'auditor': 3,
                           'teacher': 5, 'admin': 3, 'superadmin': 2}


def _session_defaults():
    values = {f'limit_{role}': n for role, n in _SESSION_LIMIT_DEFAULTS.items()}
    values.update(idle_timeout_hours=168, max_lifetime_days=30,
                  new_device_stepup=True, suspicious_alerts=True)
    return values


APPROVAL_LEVELS = ('none', 'institution_admin', 'platform')


def _course_defaults():
    return {'approval_public': 'platform', 'approval_professional': 'platform',
            'approval_paid': 'platform', 'teacher_pricing': True,
            'independent_classes': True, 'school_fees': True}


def _choice(*options):
    def check(value):
        if isinstance(value, bool) or value not in options:
            raise ValidationError(f'Choose one of: {", ".join(map(str, options))}.')
        return value
    return check



# ── Community network name (apps/core/lan_network.py, Security settings) ──
def _network_defaults():
    return {'enabled': False, 'name': 'passmark.internal', 'address_mode': 'auto',
            'fixed_address': '', 'welcome_popup': True, 'welcome_grace_hours': 12}


def _local_address(value):
    """A fixed address must be one of this machine's own private addresses, so
    the setting can never point the network's name anywhere else."""
    from . import lan_network
    value = str(value or '').strip()
    if value == '':
        return ''
    if value not in lan_network.lan_ipv4s():
        raise ValidationError("Choose one of this server's own network addresses.")
    return value

# ── Exams (apps/exambank sessions + access; System configuration) ─────────
_WARN_RE = re.compile(r'^\s*\d{1,3}(\s*,\s*\d{1,3}){0,5}\s*$')
_CURRENCY_RE = re.compile(r'^[A-Z]{3}$')


def _exam_defaults():
    return {
        'visitor_free_exams': 1,
        'visitor_verification': 'phone_or_email',
        'registered_free_exams': 1,
        'institution_default': 'unlimited',
        'warn_minutes': '30,10,5',
        # today's constants in apps/curriculum/services/exam_simulator.SECONDS_PER_QUESTION
        'seconds_per_question_wassce': 72,
        'seconds_per_question_bece': 60,
        'seconds_per_question_npse': 60,
        'seconds_per_question_jamb': 45,
        'seconds_per_question_neco': 60,
        'seconds_per_question_custom': 60,
        'min_minutes': 5,
        'exam_price': '0.00',
        'exam_currency': 'SLE',
        'exams_per_purchase': 5,
        'purchase_valid_days': 90,
        'grace_seconds': 20,
        # Referrals (apps/billing/promos.py): friend's discount on a first
        # purchase, and the referrer's unlimited-access reward in days.
        'referral_enabled': True,
        'referral_discount_percent': 10,
        'referral_reward_days': 7,
    }


def _warn_minutes(value):
    if not isinstance(value, str) or not _WARN_RE.match(value):
        raise ValidationError('Enter up to six minute marks separated by commas, e.g. 30,10,5.')
    marks = sorted({int(p) for p in value.split(',') if 0 < int(p) <= 600}, reverse=True)
    if not marks:
        raise ValidationError('Enter up to six minute marks separated by commas, e.g. 30,10,5.')
    return ','.join(str(m) for m in marks)


def _price(value):
    from decimal import Decimal, InvalidOperation
    message = 'Enter a price between 0 and 1000000 with at most two decimals (0 = not for sale).'
    if isinstance(value, bool):
        raise ValidationError(message)
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(message)
    if not d.is_finite() or d < 0 or d > 1000000 or d.as_tuple().exponent < -2:
        raise ValidationError(message)
    return f'{d.quantize(Decimal("0.01"))}'


def _currency(value):
    if not isinstance(value, str) or not _CURRENCY_RE.match(value.strip().upper()):
        raise ValidationError('Use a three-letter currency code such as SLE.')
    return value.strip().upper()


_SENDER_RE = re.compile(r'^(?:[A-Za-z0-9][A-Za-z0-9 ]{0,10}|\+?\d{3,15})$')
_HEADER_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9\-]{0,63}$')
_SMTP_HOST_RE = re.compile(r'^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?$')
_ONLINE_MODEL_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/@\-]{0,99}$')
_SMTP_USER_RE = re.compile(r'^[^\s\x00-\x1f]{1,254}$')

ONLINE_PROVIDERS = ('openai', 'anthropic', 'gemini')
PROVIDERS = ('ollama',) + ONLINE_PROVIDERS
EMAIL_BACKENDS = {
    'smtp': 'django.core.mail.backends.smtp.EmailBackend',
    'console': 'django.core.mail.backends.console.EmailBackend',
    'disabled': 'django.core.mail.backends.dummy.EmailBackend',
}


def online_allowed():
    return bool(getattr(settings, 'AI_ONLINE_PROVIDERS_ALLOWED', False))


_ONLINE_REFUSED = ('Online AI providers are switched off on this server. A server administrator '
                   'must set AI_ONLINE_PROVIDERS_ALLOWED=true in the .env first.')


def _online_switch(value):
    value = _boolean(value)
    if value and not online_allowed():
        raise ValidationError(_ONLINE_REFUSED)
    return value


def _provider(allow_none=False):
    options = PROVIDERS + (('none',) if allow_none else ())

    def check(value):
        value = _choice(*options)(value)
        if value in ONLINE_PROVIDERS and not online_allowed():
            raise ValidationError(_ONLINE_REFUSED)
        return value
    return check


def _server_url(value):
    from .outbound import validate_server_url
    return validate_server_url(value)


def _email_address(value):
    from email.utils import parseaddr
    from django.core.validators import validate_email
    message = 'Enter an email address such as noreply@school.edu.'
    if not isinstance(value, str) or not value.strip() or len(value) > 254 or '\n' in value or '\r' in value:
        raise ValidationError(message)
    try:
        validate_email(parseaddr(value.strip())[1])
    except ValidationError:
        raise ValidationError(message)
    return value.strip()


def _sms_defaults():
    return {
        'backend': getattr(settings, 'SMS_BACKEND', 'disabled'),
        'http_url': getattr(settings, 'SMS_HTTP_URL', ''),
        'auth_header': getattr(settings, 'SMS_HTTP_AUTH_HEADER', 'Authorization'),
        'sender_id': getattr(settings, 'SMS_SENDER_ID', 'PassMark'),
        'timeout': int(getattr(settings, 'SMS_HTTP_TIMEOUT', 15)),
        'max_attempts': int(getattr(settings, 'SMS_MAX_ATTEMPTS', 5)),
        'per_recipient_per_hour': int(getattr(settings, 'SMS_PER_RECIPIENT_PER_HOUR', 5)),
        'global_per_hour': int(getattr(settings, 'SMS_GLOBAL_PER_HOUR', 500)),
        'require_verified': bool(getattr(settings, 'SMS_REQUIRE_VERIFIED', True)),
    }


def _email_backend_name(path):
    for name, cls in EMAIL_BACKENDS.items():
        if cls == path:
            return name
    return 'server'     # e.g. locmem in tests: whatever the server configured


def _as_bool(v):
    return v if isinstance(v, bool) else str(v).lower() in ('1', 'true', 'yes', 'on')


def _email_defaults():
    try:
        port = int(getattr(settings, 'EMAIL_PORT', 587))
    except (TypeError, ValueError):
        port = 587
    return {
        'backend': _email_backend_name(getattr(settings, 'EMAIL_BACKEND', '')),
        'host': getattr(settings, 'EMAIL_HOST', 'localhost'),
        'port': port,
        'use_tls': _as_bool(getattr(settings, 'EMAIL_USE_TLS', True)),
        'use_ssl': _as_bool(getattr(settings, 'EMAIL_USE_SSL', False)),
        'username': getattr(settings, 'EMAIL_HOST_USER', ''),
        'from_email': getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@passmark.online'),
        'timeout': int(getattr(settings, 'EMAIL_TIMEOUT', None) or 20),
    }


_PROVIDER_DEFAULTS = {
    'openai': ('gpt-4o-mini', 'https://api.openai.com/v1'),
    'anthropic': ('claude-haiku-5-5', 'https://api.anthropic.com'),
    'gemini': ('gemini-2.5-flash', 'https://generativelanguage.googleapis.com'),
}


def _ai_provider_defaults():
    values = {'default_provider': 'ollama', 'fallback_provider': 'ollama', 'online_timeout': 30}
    for p, (model, base) in _PROVIDER_DEFAULTS.items():
        values.update({f'{p}_enabled': False, f'{p}_model': model, f'{p}_base_url': base})
    return values


def _check_email(values):
    if values['use_tls'] and values['use_ssl']:
        raise ValidationError({'use_ssl': 'Use either STARTTLS or SSL/TLS, not both.'})


def _check_ai_providers(values):
    errors = {}
    for field in ('default_provider', 'fallback_provider'):
        p = values[field]
        if p in ONLINE_PROVIDERS and not values[f'{p}_enabled']:
            errors[field] = 'Turn this provider on first.'
    if errors:
        raise ValidationError(errors)


# ── Social sign-in (apps/accounts/social_auth.py, System configuration) ──
# Public identifiers only. Neither provider needs a secret for sign-in; an
# Apple private key must never be stored here.
_GOOGLE_CLIENT_RE = re.compile(r'^\d{4,30}(-[A-Za-z0-9_]{1,80})?\.apps\.googleusercontent\.com$')
_APPLE_SERVICES_RE = re.compile(r'^(?=.{3,255}$)[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$')


def _public_id(pattern, message):
    """A public identifier, or '' to use the server's .env value."""
    def check(value):
        if not isinstance(value, str):
            raise ValidationError(message)
        value = value.strip()
        if value and not pattern.match(value):
            raise ValidationError(message)
        return value
    return check


def _social_login_defaults():
    # On by default: a provider starts working as soon as its ID is entered.
    return {
        'google_enabled': True,
        'google_client_id': (getattr(settings, 'GOOGLE_OAUTH_CLIENT_ID', '') or '').strip(),
        'apple_enabled': True,
        'apple_services_id': (getattr(settings, 'APPLE_SERVICES_ID', '') or '').strip(),
    }


SECTIONS = {
    'ai_tutor': {
        'key': 'security.ai_tutor',
        'description': 'AI tutor on/off, models and limits (Security settings).',
        'defaults': _ai_defaults,
        'fields': {
            'enabled': _boolean,
            # models users may pick in the AI panel; [] = every installed model
            'allowed_models': _model_list,
            'chat_model': _local_model,
            'temperature': _number(float, 0.0, 2.0),
            'max_tokens': _number(int, 64, 8192),
            'max_history_messages': _number(int, 0, 100),
        },
    },
    'meetings': {
        'key': 'security.meetings',
        'description': 'Jitsi server for meetings (Security settings).',
        'defaults': _meeting_defaults,
        'fields': {
            'jitsi_domain': _jitsi_domain,
            'public_fallback': _boolean,
            # signed per-user room tokens; the secret itself stays env-only
            'jwt_enabled': _jwt_enabled,
        },
    },
    'network': {
        'key': 'security.network',
        'description': 'Community network name, server address and welcome pop-up (Security settings).',
        'defaults': _network_defaults,
        'fields': {
            'enabled': _boolean,
            'name': _choice('passmark.internal'),   # must be in the LAN certificate
            'address_mode': _choice('auto', 'fixed'),
            'fixed_address': _local_address,
            'welcome_popup': _boolean,
            'welcome_grace_hours': _number(int, 1, 72),
        },
    },
    'livestreams': {
        'key': 'security.livestreams',
        'description': 'MediaMTX playback and ingest URLs (Security settings).',
        'defaults': _livestream_defaults,
        'fields': {
            'hls_base': _url(('http', 'https'), allow_path=True),
            'rtmp_base': _url(('rtmp', 'rtmps')),
        },
    },
    'sessions': {
        'key': 'security.sessions',
        'description': 'Sign-in session limits, expiry and new-device policy (Security settings).',
        'defaults': _session_defaults,
        'fields': {
            **{f'limit_{role}': _number(int, 0, 50) for role in _SESSION_LIMIT_DEFAULTS},
            'idle_timeout_hours': _number(int, 1, 720),
            'max_lifetime_days': _number(int, 1, 90),
            'new_device_stepup': _boolean,
            'suspicious_alerts': _boolean,
        },
    },
    'sms': {
        'key': 'security.sms',
        'description': 'SMS gateway and limits (System configuration). The API key is a SystemSecret.',
        'defaults': _sms_defaults,
        'fields': {
            'backend': _choice('disabled', 'console', 'http', 'smsgate'),
            'http_url': _server_url,
            'auth_header': _text(_HEADER_RE, 'Use a header name such as Authorization or X-API-Key.'),
            'sender_id': _text(_SENDER_RE, 'Use up to 11 letters or digits, or a phone number.'),
            'timeout': _number(int, 1, 60),
            'max_attempts': _number(int, 1, 10),
            'per_recipient_per_hour': _number(int, 1, 100),
            'global_per_hour': _number(int, 1, 100000),
            'require_verified': _boolean,
        },
    },
    'email': {
        'key': 'security.email',
        'description': 'Outgoing email / SMTP (System configuration). The password is a SystemSecret.',
        'defaults': _email_defaults,
        'check': _check_email,
        'fields': {
            'backend': _choice(*EMAIL_BACKENDS),
            'host': _text(_SMTP_HOST_RE, 'Enter a mail server host name such as smtp.school.edu.'),
            'port': _choice(25, 465, 587, 2525),
            'use_tls': _boolean,
            'use_ssl': _boolean,
            'username': _text(_SMTP_USER_RE, 'Enter the SMTP user name without spaces.'),
            'from_email': _email_address,
            'timeout': _number(int, 5, 120),
        },
    },
    'ai_providers': {
        'key': 'security.ai_providers',
        'description': 'Online AI providers, default and fallback (System configuration). Keys are SystemSecrets.',
        'defaults': _ai_provider_defaults,
        'check': _check_ai_providers,
        'fields': {
            'default_provider': _provider(),
            'fallback_provider': _provider(allow_none=True),
            'online_timeout': _number(int, 5, 120),
            **{f: v for p in ONLINE_PROVIDERS for f, v in (
                (f'{p}_enabled', _online_switch),
                (f'{p}_model', _text(_ONLINE_MODEL_RE, 'Enter the model name the provider documents.')),
                (f'{p}_base_url', _server_url),
            )},
        },
    },
    'courses': {
        'key': 'platform.courses',
        'description': 'Course approval policy: who approves public, professional and paid courses (System configuration).',
        'defaults': _course_defaults,
        'fields': {
            'approval_public': _choice(*APPROVAL_LEVELS),
            'approval_professional': _choice(*APPROVAL_LEVELS),
            'approval_paid': _choice(*APPROVAL_LEVELS),
            'teacher_pricing': _boolean,
            'independent_classes': _boolean,
            'school_fees': _boolean,
        },
    },
    'exams': {
        # `security.` prefix on purpose: the admin-level /api/v1/system-config/
        # (any admin, incl. institution admins) hides and refuses those keys,
        # and these values decide free exams and the exam price.
        'key': 'security.exams',
        'description': 'Exam simulator: free exams, timing, warnings and exam access price (System configuration).',
        'defaults': _exam_defaults,
        'fields': {
            'visitor_free_exams': _number(int, 0, 20),
            'visitor_verification': _choice('phone_or_email', 'phone', 'email'),
            'registered_free_exams': _number(int, 0, 20),
            'institution_default': _choice('unlimited', 'none'),
            'warn_minutes': _warn_minutes,
            'seconds_per_question_wassce': _number(int, 10, 600),
            'seconds_per_question_bece': _number(int, 10, 600),
            'seconds_per_question_npse': _number(int, 10, 600),
            'seconds_per_question_jamb': _number(int, 10, 600),
            'seconds_per_question_neco': _number(int, 10, 600),
            'seconds_per_question_custom': _number(int, 10, 600),
            'min_minutes': _number(int, 1, 120),
            'exam_price': _price,
            'exam_currency': _currency,
            'exams_per_purchase': _number(int, 1, 100),
            'purchase_valid_days': _number(int, 1, 730),
            'grace_seconds': _number(int, 0, 120),
            'referral_enabled': _boolean,
            'referral_discount_percent': _number(int, 0, 50),
            'referral_reward_days': _number(int, 0, 90),
        },
    },
    'social_login': {
        'key': 'security.social_login',
        'description': 'Google and Apple sign-in: on/off and public client IDs (System configuration).',
        'defaults': _social_login_defaults,
        'fields': {
            'google_enabled': _boolean,
            'google_client_id': _public_id(
                _GOOGLE_CLIENT_RE, 'Paste the Client ID, which ends in .apps.googleusercontent.com '
                                   '(not the client secret).'),
            'apple_enabled': _boolean,
            'apple_services_id': _public_id(
                _APPLE_SERVICES_RE, 'Paste the Services ID, such as online.passmark.signin '
                                    '(not the Team ID or Key ID).'),
        },
    },
    'social_media': {
        'key': 'platform.social_media',
        'description': 'Social media profile links shown in the public footer.',
        'defaults': _social_media_defaults,
        'fields': {
            'facebook': _social_url,
            'x': _social_url,
            'linkedin': _social_url,
            'telegram': _social_url,
            'whatsapp': _social_url,
        },
    },
}

# Sections managed from System configuration (/admin-tools/system-config/,
# apps.core.config_views) rather than Security settings.
SYSTEM_CONFIG_SECTIONS = ('sms', 'email', 'ai_providers', 'courses', 'exams', 'social_media', 'social_login')


def _stored(section):
    """The overridden fields for a section ({} when none). Cached briefly."""
    cache_key = CACHE_PREFIX + section
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    from django.db import DatabaseError
    from apps.analytics.models import SystemConfig
    try:
        value = (SystemConfig.objects.filter(key=SECTIONS[section]['key'], is_active=True)
                 .values_list('value', flat=True).first())
    except DatabaseError:   # e.g. before migrations have run
        value = None
    fields = SECTIONS[section]['fields']
    stored = {}
    if isinstance(value, dict):
        for name, raw in value.items():
            if name not in fields:
                continue
            try:
                stored[name] = fields[name](raw)
            except ValidationError:
                continue    # a hand-edited bad value falls back to the default
    cache.set(cache_key, stored, _TTL)
    return stored


def get(section):
    """Effective values for a section: overrides on top of settings/.env."""
    values = SECTIONS[section]['defaults']()
    values.update(_stored(section))
    return values


def describe(section):
    """{field: {value, default, overridden}} for the settings page."""
    defaults = SECTIONS[section]['defaults']()
    stored = _stored(section)
    return {name: {'value': stored.get(name, defaults[name]), 'default': defaults[name],
                   'overridden': name in stored}
            for name in SECTIONS[section]['fields']}


def validate(section, data):
    """Clean a partial update. A null value means "back to the server default".
    Raises ValidationError({field: message}) for unknown or bad fields."""
    if not isinstance(data, dict):
        raise ValidationError({'detail': 'Send a JSON object.'})
    fields = SECTIONS[section]['fields']
    cleaned, errors = {}, {}
    for name, raw in data.items():
        if name not in fields:
            errors[name] = 'Unknown setting.'
            continue
        if raw is None:
            cleaned[name] = None
            continue
        try:
            cleaned[name] = fields[name](raw)
        except ValidationError as e:
            errors[name] = e.messages[0]
    if errors:
        raise ValidationError(errors)
    return cleaned


def set_overrides(actor, section, data, request=None):
    """Apply a validated partial update and record it in the chained audit log."""
    from apps.accounts.audit_chain import record_admin_action
    from apps.analytics.models import SystemConfig
    cleaned = validate(section, data)
    before = get(section)
    stored = dict(_stored(section))
    for name, value in cleaned.items():
        if value is None:
            stored.pop(name, None)
        else:
            stored[name] = value
    meta = SECTIONS[section]
    if meta.get('check'):
        merged = meta['defaults']()
        merged.update(stored)
        meta['check'](merged)
    SystemConfig.objects.update_or_create(
        key=meta['key'],
        defaults={'value': stored, 'is_active': True, 'description': meta['description']})
    cache.delete(CACHE_PREFIX + section)
    after = get(section)
    changed = {k for k in after if after[k] != before[k]}
    if changed:
        record_admin_action(actor, 'SERVICE_SETTINGS_CHANGED', 'system_config', meta['key'],
                            before={k: before[k] for k in sorted(changed)},
                            after={k: after[k] for k in sorted(changed)}, request=request)
    return after


# ── Read helpers for the code that uses these values ──────────────────────

def ai_tutor():
    return get('ai_tutor')


def ai_enabled():
    return bool(ai_tutor()['enabled'])


def allowed_model(requested):
    """A user-requested model if the super admin allows it, else None (the
    caller then uses the default chat model)."""
    if not requested or is_cloud_model(requested):
        return None
    cfg = ai_tutor()
    allowed = cfg['allowed_models']
    if not allowed or requested in allowed or requested == cfg['chat_model']:
        return requested
    return None


def meetings():
    return get('meetings')


def livestreams():
    return get('livestreams')


def network():
    return get('network')


def sessions():
    return get('sessions')


def sms():
    return get('sms')


def email():
    return get('email')


def courses():
    return get('courses')


def social_media():
    return get('social_media')


def social_login():
    """Effective values; an empty ID falls back to the server's .env value."""
    values, defaults = get('social_login'), _social_login_defaults()
    for name in ('google_client_id', 'apple_services_id'):
        values[name] = values[name] or defaults[name]
    return values


def exams():
    """Effective exam settings, plus two parsed conveniences:
    `warn_minutes_list` ([30, 10, 5]) and `recommended_seconds_per_question`
    ({'WASSCE': 72, 'BECE': 60, 'NPSE': 60})."""
    values = get('exams')
    values['warn_minutes_list'] = [int(m) for m in str(values['warn_minutes']).split(',') if m.strip()]
    values['recommended_seconds_per_question'] = {
        t: int(values.get(f'seconds_per_question_{t.lower()}', 60))
        for t in ('WASSCE', 'BECE', 'NPSE', 'JAMB', 'NECO', 'CUSTOM')}
    return values


def ai_providers():
    """Effective provider settings. While AI_ONLINE_PROVIDERS_ALLOWED is off,
    every online provider reads as disabled and Ollama as the default, whatever
    was saved earlier -- the server switch always wins."""
    values = get('ai_providers')
    if not online_allowed():
        for p in ONLINE_PROVIDERS:
            values[f'{p}_enabled'] = False
        values['default_provider'] = 'ollama'
        if values['fallback_provider'] in ONLINE_PROVIDERS:
            values['fallback_provider'] = 'ollama'
    return values


def is_overridden(section, field):
    return field in _stored(section)


# ── Reachability from phones ──────────────────────────────────────────────

def host_kind(host):
    """Classify a host for "can a phone on the Wi-Fi reach this?":
    'loopback' (only the server itself), 'mdns' (*.local: Android often can't
    resolve it), 'private' (a LAN address), 'public' (needs internet or a
    public DNS name), or '' when there is no host (a same-origin path)."""
    if not host:
        return ''
    host = host.strip('[]').lower()
    if host in ('localhost', '0.0.0.0') or host.endswith('.localhost'):
        return 'loopback'
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if host.endswith('.local'):
            return 'mdns'
        if '.' not in host or host.endswith(('.lan', '.home.arpa', '.internal')):
            return 'private'
        return 'public'
    if ip.is_loopback or ip.is_unspecified:
        return 'loopback'
    if ip.is_private or ip.is_link_local or ip in _CGNAT:   # 100.64/10: Tailscale
        return 'private'
    return 'public'


def url_host(value):
    """Host of a URL or host[:port] string ('' for a same-origin path)."""
    if not value or value.startswith('/'):
        return ''
    if '://' not in value:
        value = '//' + value
    try:
        return urlsplit(value).hostname or ''
    except ValueError:
        return ''
