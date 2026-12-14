"""
Celery application for PassMark Online.
"""
import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local_server')

app = Celery('passmark')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()
