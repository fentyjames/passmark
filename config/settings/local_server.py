"""
PassMark Online — Local Server Settings
Runs on a physical server broadcasting Wi-Fi to students. No internet required.
Inherits base.py; does NOT inherit production.py to avoid SSL/cloud assumptions.
"""
from .base import *

# ─────────────────────────────────────────────────────────────
# SECURITY
# ─────────────────────────────────────────────────────────────
DEBUG = False
SECRET_KEY = env('SECRET_KEY')
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=[
    'passmark.internal', 'passmark.local', '10.0.0.1', '192.168.1.1', 'localhost',
])

# ─────────────────────────────────────────────────────────────
# DATABASE — PostgreSQL container
# ─────────────────────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env('DB_NAME', default='passmark_db'),
        'USER': env('DB_USER', default='passmark'),
        # Required: no repo-published fallback password (deploy/setup_local_server.sh writes it).
        'PASSWORD': env('DB_PASSWORD'),
        'HOST': env('DB_HOST', default='postgres'),
        'PORT': env('DB_PORT', default='5432'),
        'OPTIONS': {
            'connect_timeout': 10,
        },
        'CONN_MAX_AGE': 60,
    }
}

# Upload virus scanning: clamd from docker-compose.local.yml (fail closed; docs/clamav.md).
UPLOAD_SCAN_CLAMD_HOST = env('UPLOAD_SCAN_CLAMD_HOST', default='clamav')

# ─────────────────────────────────────────────────────────────
# CACHE — Redis
# ─────────────────────────────────────────────────────────────
CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': env('REDIS_URL', default='redis://redis:6379/0'),
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            'CONNECTION_POOL_KWARGS': {'max_connections': 50},
        },
        'KEY_PREFIX': 'passmark',
    }
}

SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
SESSION_CACHE_ALIAS = 'default'

# ─────────────────────────────────────────────────────────────
# CHANNELS — Redis channel layer for WebSocket
# ─────────────────────────────────────────────────────────────
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {
            'hosts': [env('REDIS_URL', default='redis://redis:6379/0')],
            'capacity': 1500,
            'expiry': 60,
        },
    }
}

# ─────────────────────────────────────────────────────────────
# CELERY — async task queue
# ─────────────────────────────────────────────────────────────
CELERY_BROKER_URL = env('CELERY_BROKER_URL', default='redis://redis:6379/1')
CELERY_RESULT_BACKEND = env('CELERY_RESULT_BACKEND', default='redis://redis:6379/2')
# Un-routed tasks (SMS dispatch, purges, reminders, early warnings) go here.
# Without this Celery uses a queue literally named 'celery', which the LAN
# stack's worker (-Q default,ai,sync) never consumed.
CELERY_TASK_DEFAULT_QUEUE = 'default'
# Slide/PDF page rendering runs on the 'ai' worker, not in a web-process thread.
SLIDES_CONVERT_IN_CELERY = env.bool('SLIDES_CONVERT_IN_CELERY', default=True)

CELERY_TASK_ROUTES = {}

from celery.schedules import crontab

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
    'nightly-platform-backup': {
        'task': 'apps.core.tasks.nightly_platform_backup_task',
        'schedule': crontab(hour=1, minute=30),
    },
}

# ─────────────────────────────────────────────────────────────
# AI TUTOR — Ollama local inference
# ─────────────────────────────────────────────────────────────
OLLAMA_BASE_URL = env('OLLAMA_BASE_URL', default='http://ollama:11434')
OLLAMA_DEFAULT_MODEL = env('OLLAMA_DEFAULT_MODEL', default='llama3.1:8b')
OLLAMA_EMBEDDING_MODEL = env('OLLAMA_EMBEDDING_MODEL', default='nomic-embed-text')
OLLAMA_TIMEOUT = int(env('OLLAMA_TIMEOUT', default='300'))

# ─────────────────────────────────────────────────────────────
# VECTOR STORE — ChromaDB container
# ─────────────────────────────────────────────────────────────
CHROMA_CONFIG = {
    'persist_directory': '/app/chroma_data',
    'collection_name': 'passmark_knowledge',
}
VECTOR_STORE_BACKEND = 'chroma'

RAG_CONFIG = {
    'chunk_size': 512,
    'chunk_overlap': 128,
    'top_k': 5,
    'similarity_threshold': 0.7,
    'max_context_length': 4096,
}

AI_TUTOR_CONFIG = {
    'system_prompt': (
        'You are PassMark AI Tutor, an educational assistant for students in Sierra Leone. '
        'Explain concepts clearly and encourage learning. All responses are offline.'
    ),
    'max_history_messages': 20,
    'temperature': 0.7,
    'max_tokens': 2048,
}

# ─────────────────────────────────────────────────────────────
# MEDIA / STORAGE — local volume (MinIO optional)
# ─────────────────────────────────────────────────────────────
MEDIA_ROOT = '/app/media'
MEDIA_URL = '/media/'

# Uncomment to switch to MinIO S3-compatible storage:
# DEFAULT_FILE_STORAGE = 'storages.backends.s3boto3.S3Boto3Storage'
# AWS_ACCESS_KEY_ID = env('AWS_ACCESS_KEY_ID')
# AWS_SECRET_ACCESS_KEY = env('AWS_SECRET_ACCESS_KEY')
# AWS_STORAGE_BUCKET_NAME = env('AWS_STORAGE_BUCKET_NAME', default='passmark-media')
# AWS_S3_ENDPOINT_URL = env('AWS_S3_ENDPOINT_URL', default='http://minio:9000')
# AWS_S3_ADDRESSING_STYLE = 'path'
# AWS_DEFAULT_ACL = 'private'

# ─────────────────────────────────────────────────────────────
# STATIC FILES
# ─────────────────────────────────────────────────────────────
STATIC_ROOT = '/app/staticfiles'
STATIC_URL = '/static/'

# ─────────────────────────────────────────────────────────────
# VIDEO STREAMING — X-Accel-Redirect (Nginx handles bytes)
# ─────────────────────────────────────────────────────────────
USE_X_ACCEL_REDIRECT = True
# MediaMTX recordings volume, mounted read-only into the django container.
LIVESTREAM_RECORDINGS_ROOT = env('LIVESTREAM_RECORDINGS_ROOT', default='/recordings')
X_ACCEL_REDIRECT_PREFIX = '/protected-media'

# ─────────────────────────────────────────────────────────────
# CORS — allow all LAN devices
# ─────────────────────────────────────────────────────────────
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = env.list('CORS_ALLOWED_ORIGINS', default=[
    'http://passmark.internal',
    'http://passmark.local',
    'http://10.0.0.1',
])
CORS_ALLOW_CREDENTIALS = True

# ─────────────────────────────────────────────────────────────
# SECURITY HEADERS (no HTTPS on LAN — keep SSL off)
# ─────────────────────────────────────────────────────────────
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

# nginx sits in front of daphne and appends the real client to X-Forwarded-For.
TRUSTED_PROXY_COUNT = env.int('TRUSTED_PROXY_COUNT', default=1)
REST_FRAMEWORK['NUM_PROXIES'] = TRUSTED_PROXY_COUNT

# ─────────────────────────────────────────────────────────────
# EMAIL — console output for local
# ─────────────────────────────────────────────────────────────
EMAIL_BACKEND = env('EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend')

# ─────────────────────────────────────────────────────────────
# LOGGING — file + console
# ─────────────────────────────────────────────────────────────
LOGGING['handlers']['file']['filename'] = '/app/logs/django.log'
