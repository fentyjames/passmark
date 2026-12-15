"""Production cloud settings for PassMark Online."""
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured

from .base import *

DEBUG = False

SECRET_KEY = env('SECRET_KEY', default='')
if not SECRET_KEY or SECRET_KEY.startswith('django-insecure'):
    raise ImproperlyConfigured('SECRET_KEY must be set to a real secret in production.')
SIMPLE_JWT['SIGNING_KEY'] = SECRET_KEY

PASSMARK_DOMAIN = env('PASSMARK_DOMAIN', default='passmark.online')
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=[PASSMARK_DOMAIN, f'www.{PASSMARK_DOMAIN}'])
CSRF_TRUSTED_ORIGINS = env.list(
    'CSRF_TRUSTED_ORIGINS',
    default=[f'https://{PASSMARK_DOMAIN}', f'https://www.{PASSMARK_DOMAIN}'],
)

# HTTPS & HSTS Security
SECURE_SSL_REDIRECT = env.bool('SECURE_SSL_REDIRECT', default=True)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True

# TLS terminates at the reverse proxy (nginx/cloud.conf sets X-Forwarded-Proto).
# Without this, request.is_secure() is always False behind the proxy and
# SECURE_SSL_REDIRECT loops forever. Only safe while the proxy is the sole
# ingress (it overwrites any client-supplied X-Forwarded-Proto); set
# TRUST_PROXY_SSL_HEADER=false if Django is ever exposed directly.
if env.bool('TRUST_PROXY_SSL_HEADER', default=True):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

DATABASES['default']['CONN_MAX_AGE'] = 60

CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': env('REDIS_URL', default='redis://redis:6379/0'),
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            'CONNECTION_POOL_CLASS': 'redis.connection.BlockingConnectionPool',
            'CONNECTION_POOL_CLASS_KWARGS': {'max_connections': 50, 'timeout': 20},
        },
        'KEY_PREFIX': 'passmark',
    }
}

# Multi-worker ASGI: the in-memory layer from base.py only reaches sockets in
# the same process, so revoking a session (accounts/sessions._close_sockets ->
# group_send) would leave its WebSockets open in the other workers.
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {
            'hosts': [env('CHANNEL_REDIS_URL', default=env('REDIS_URL', default='redis://redis:6379/0'))],
            'capacity': 1500,
            'expiry': 60,
        },
    }
}

CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BEAT_SCHEDULE = {
    'sweep-queued-exam-papers': {
        'task': 'apps.exambank.tasks.sweep_queued_exam_papers',
        'schedule': 900.0,
    },
    'purge-login-records': {
        'task': 'apps.accounts.tasks.purge_login_records_task',
        'schedule': 3600.0,
    },
    'purge-deleted-organizations': {
        'task': 'apps.accounts.tasks.purge_deleted_organizations',
        'schedule': crontab(hour=3, minute=45),
    },
    'purge-request-audit-rows': {
        'task': 'apps.accounts.tasks.purge_request_audit_rows_task',
        'schedule': crontab(hour=3, minute=15),
    },
    'dispatch-sms-queue': {
        'task': 'apps.notifications.tasks.dispatch_sms_queue_task',
        'schedule': 30.0,
    },
    'sweep-assessment-alerts': {
        'task': 'apps.notifications.tasks.sweep_assessment_alerts_task',
        'schedule': 3600.0,
    },
}

LOGGING['handlers']['file']['filename'] = env('DJANGO_LOG_FILE', default='/var/log/passmark/django.log')

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration

SENTRY_DSN = env('SENTRY_DSN', default=None)
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration()],
        traces_sample_rate=0.1,
        send_default_pii=False,
    )
