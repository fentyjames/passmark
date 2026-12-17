"""
Hardened HTTPS settings for running PassMark on this machine / the school LAN.

Started by:  .\\deploy\\serve-lan-https.ps1 -Hardened [-Port 8447]
             (sets DJANGO_SETTINGS_MODULE=config.settings.lan_https)

daphne terminates TLS itself with the LAN certificate (deploy/certs/lan.crt,
signed by deploy/certs/lan-root-ca.crt). With -Hardened the launcher also turns
the port's plain-HTTP side into a 308 redirect to https://, so nothing is ever
served unencrypted.

Compared with `development` (what the launcher runs without -Hardened):
- DEBUG off: no tracebacks or settings shown to visitors.
- Every cookie is Secure: the session, CSRF and sign-in cookies
  (apps/accounts/auth_cookies.py) are never sent over plain HTTP.
- Rate limits, throttles and the audit log stay on (development drops them).
- ALLOWED_HOSTS / CSRF origins are the LAN names + this PC's current addresses,
  not '*'.

Built from `base`, not `development`: development mutates base's MIDDLEWARE
and REST_FRAMEWORK in place, so deriving from it would inherit the removals.

Needs a real SECRET_KEY in .env. Check with:
    manage.py check --deploy --settings=config.settings.lan_https
"""
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403

DEBUG = False

if not SECRET_KEY or SECRET_KEY.startswith('django-insecure'):  # noqa: F405
    raise ImproperlyConfigured('lan_https needs a real SECRET_KEY in .env '
                               '(python deploy/make_env.py writes one).')

from apps.core.lan_hosts import NAMES as _LAN_NAMES, LanAllowedHosts, trusted_origins  # noqa: E402

# The LAN names plus whatever private address this PC has right now (re-read
# every 10 s, apps/core/lan_hosts.py), plus any extra hosts from .env.
_LAN_HOSTS = [*_LAN_NAMES, 'localhost', '127.0.0.1']
ALLOWED_HOSTS = LanAllowedHosts(dict.fromkeys(
    h for h in [*_LAN_HOSTS, *env.list('ALLOWED_HOSTS', default=[])] if h not in ('*', '')))  # noqa: F405

# The port the launcher serves on (-Port), so form posts from
# https://<host>:<port>/ pass the CSRF origin check by name as well as by IP.
_HTTPS_PORT = env.int('PASSMARK_HTTPS_PORT', default=8001)  # noqa: F405
CSRF_TRUSTED_ORIGINS = trusted_origins(list(ALLOWED_HOSTS)) + [
    f'https://{h}:{_HTTPS_PORT}' for h in _LAN_HOSTS] + env.list('CSRF_TRUSTED_ORIGINS', default=[])  # noqa: F405

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',  # noqa: F405
        # Several daphne/celery writers on one file: wait instead of failing.
        'OPTIONS': SQLITE_OPTIONS,  # noqa: F405
    }
}

# HTTPS only. daphne's dual endpoint does the http -> https redirect
# (redirectHttp=1), so Django need not. No HSTS: the LAN CA is private and can
# be reissued, and a year-long HSTS pin would lock phones out when it is.
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_REFERRER_POLICY = 'same-origin'

CORS_ALLOW_ALL_ORIGINS = False

# No nginx in this shape: WhiteNoise serves /static/ from the source dirs (no
# collectstatic step) and Django serves /media/ itself (config/urls.py,
# config/ranged_media.py: Range support, active content sent as a download).
WHITENOISE_USE_FINDERS = True
STORAGES['staticfiles'] = {  # noqa: F405
    'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
}
SERVE_MEDIA = True

# Rotating but Windows-safe log file (utils/log_handlers.py): another process
# holding django.log open makes the rename retry later instead of failing.
LOGGING['handlers']['file'] = {  # noqa: F405
    'class': 'utils.log_handlers.SafeRotatingFileHandler',
    'filename': BASE_DIR / 'logs' / 'django.log',  # noqa: F405
    'maxBytes': 20 * 1024 * 1024,
    'backupCount': 5,
    'encoding': 'utf-8',
    'formatter': 'verbose',
    'level': 'INFO',
    'delay': True,
}
LOGGING['loggers']['django.db.backends'] = {  # noqa: F405
    'handlers': ['console'],
    'level': 'WARNING',
    'propagate': False,
}

# Deliberate for this shape (see above): no HSTS with a private, reissuable CA
# (W004), daphne redirects plain HTTP itself so Django's SSL redirect is off
# (W008), and SAMEORIGIN framing is needed for same-origin PDF previews (W019).
SILENCED_SYSTEM_CHECKS = ['security.W004', 'security.W008', 'security.W019']
