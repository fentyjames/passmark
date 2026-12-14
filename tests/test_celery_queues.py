"""Every queue a task can land on must be consumed by the compose workers.

local_server once had no CELERY_TASK_DEFAULT_QUEUE, so un-routed tasks (SMS
dispatch, login-record purge, finance reminders, early warnings) went to a
queue named 'celery' that docker-compose.local.yml's worker never read.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = (ROOT / 'config' / 'settings' / 'local_server.py').read_text(encoding='utf-8')


def _queues_in_settings():
    default = re.search(r"^CELERY_TASK_DEFAULT_QUEUE\s*=\s*'([^']+)'", SETTINGS, re.M)
    assert default, 'local_server must set CELERY_TASK_DEFAULT_QUEUE'
    routed = set(re.findall(r"'queue':\s*'([^']+)'", SETTINGS))
    return {default.group(1)} | routed


def _worker_queues(compose_file):
    text = (ROOT / compose_file).read_text(encoding='utf-8')
    m = re.search(r'-Q[", ]+([a-z,]+)', text)
    assert m, f'no -Q in {compose_file}'
    return set(m.group(1).split(','))


def test_local_stack_worker_consumes_every_queue():
    assert _queues_in_settings() <= _worker_queues('docker-compose.local.yml')


def test_cloud_stack_worker_consumes_every_queue():
    assert _queues_in_settings() <= _worker_queues('docker-compose.yml')
