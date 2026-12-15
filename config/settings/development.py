"""
Development settings for PassMark Online.
"""
import sys

from .base import *

DEBUG = True
ALLOWED_HOSTS = ['*']

# Detect test runs (pytest or manage.py test) so we can skip dev-only tooling
# like Debug Toolbar, whose middleware reverses 'djdt:' URLs during rendering.
TESTING = ('pytest' in sys.modules) or ('test' in sys.argv)

# Opt-in: run Celery tasks synchronously in this process instead of queueing
# to Redis. Off by default (matches production-like async behavior for
# every other Celery consumer, e.g. ai_tutor). Flip to true for a manual,
# zero-extra-infra test of the video-variant pipeline without running
# `redis-server` + a `celery -A config worker` process.
CELERY_TASK_ALWAYS_EAGER = env.bool('CELERY_TASK_ALWAYS_EAGER', default=False)
# No ClamAV on dev machines / CI: uploads pass unscanned (logged once per process).
UPLOAD_SCAN_BACKEND = env('UPLOAD_SCAN_BACKEND', default='disabled')

if not TESTING:
    INSTALLED_APPS += [
        'debug_toolbar',
    ]

    MIDDLEWARE += [
        'debug_toolbar.middleware.DebugToolbarMiddleware',
    ]

INTERNAL_IPS = [
    '127.0.0.1',
    'localhost',
]

# Only show Debug Toolbar on API and admin paths, not on template pages
def show_toolbar(request):
    if not DEBUG:
        return False
    # Never on uploads: the toolbar re-reads a multipart body the upload
    # handler already refused, turning the real 403/400/503 into a 500
    # (audit F-21).
    if request.content_type == 'multipart/form-data':
        return False
    api_paths = ('/api/', '/__debug__/', '/admin/')
    return any(request.path.startswith(p) for p in api_paths)

DEBUG_TOOLBAR_CONFIG = {
    'SHOW_TOOLBAR_CALLBACK': 'config.settings.development.show_toolbar',
}

# Database - use SQLite for quick dev if PostgreSQL unavailable
# The test DB lives in .pytest_cache/, which a fresh checkout (e.g. CI) doesn't
# have, and SQLite won't create a missing folder ("unable to open database file").
_TEST_DB_DIR = BASE_DIR / '.pytest_cache'
_TEST_DB_DIR.mkdir(exist_ok=True)

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
        'OPTIONS': SQLITE_OPTIONS,
        'TEST': {
            'NAME': _TEST_DB_DIR / 'test_db.sqlite3',
        },
    }
}

if TESTING:
    PASSWORD_HASHERS = [
        'django.contrib.auth.hashers.MD5PasswordHasher',
        'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    ]

# Email backend for development
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# Disable SSL in development
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

CSRF_TRUSTED_ORIGINS = [
    'http://localhost:8000',
    'http://127.0.0.1:8000',
    'https://localhost:8001',
    *env.list('CSRF_TRUSTED_ORIGINS', default=[]),
]
WHITENOISE_USE_FINDERS = True

# Logging
LOGGING['loggers']['django']['level'] = 'INFO'
LOGGING['loggers']['apps']['level'] = 'DEBUG'

# Windows: runserver's autoreloader runs TWO processes (watcher + worker) that
# both open the log file, so the stock RotatingFileHandler's rename fails
# with PermissionError [WinError 32]. This used to be a plain FileHandler,
# which let logs/django.log grow without limit (67 MB on 2026-11-13).
# Rotating, but Windows-safe (utils/log_handlers.py): when another process
# holds django.log open the rename is retried later instead of raising on
# every record. 20 MB x 5 files caps the folder at ~120 MB.
LOGGING['handlers']['file'] = {
    'class': 'utils.log_handlers.SafeRotatingFileHandler',
    'filename': BASE_DIR / 'logs' / 'django.log',
    'maxBytes': 20 * 1024 * 1024,
    'backupCount': 5,
    'encoding': 'utf-8',
    'formatter': 'verbose',
    'level': 'INFO',
    'delay': True,
}

# Suppress per-query SQL noise — use django-debug-toolbar in the browser instead
LOGGING['loggers']['django.db.backends'] = {
    'handlers': ['console'],
    'level': 'WARNING',
    'propagate': False,
}

# CORS: pages are same-origin, so CORS only matters for a separate local dev
# client. Never reflect any origin with credentials (audit F-13).
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGIN_REGEXES = [r'^https?://(localhost|127\.0\.0\.1)(:\d+)?$']

# Disable all throttling in development
REST_FRAMEWORK['DEFAULT_THROTTLE_CLASSES'] = []
REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = {}

# Remove rate-limit + audit-log middleware in dev (avoid 429 during active use)
MIDDLEWARE = [m for m in MIDDLEWARE if 'RateLimitMiddleware' not in m and 'AuditLogMiddleware' not in m]

# Static files - no manifest/compression in dev (avoids needing collectstatic)
STORAGES['staticfiles'] = {
    'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
}
