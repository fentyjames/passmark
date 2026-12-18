"""utils.task_queue.enqueue: a down broker costs one short try, not seconds per task."""
import time

import pytest

from utils import task_queue


class _Task:
    name = 'demo.task'

    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def delay(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.fail:
            raise ConnectionError('no broker')
        return 'queued'


def test_enqueue_passes_through_when_broker_is_up():
    t = _Task()
    assert task_queue.enqueue(t, 'a', b=1) == 'queued'
    assert t.calls == [(('a',), {'b': 1})]


def test_first_failure_raises_and_opens_the_breaker():
    down = _Task(fail=True)
    with pytest.raises(task_queue.QueueUnavailable):
        task_queue.enqueue(down, 'x')
    assert len(down.calls) == 1
    other = _Task()
    with pytest.raises(task_queue.QueueUnavailable):
        task_queue.enqueue(other, 'y')     # skipped: the broker was just found down
    assert other.calls == []


def test_skipping_is_instant():
    with pytest.raises(task_queue.QueueUnavailable):
        task_queue.enqueue(_Task(fail=True))
    t0 = time.monotonic()
    for _ in range(50):
        with pytest.raises(task_queue.QueueUnavailable):
            task_queue.enqueue(_Task())
    assert time.monotonic() - t0 < 0.05


def test_breaker_closes_after_the_retry_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(task_queue.time, 'monotonic', lambda: now[0])
    with pytest.raises(task_queue.QueueUnavailable):
        task_queue.enqueue(_Task(fail=True))
    now[0] += task_queue.RETRY_AFTER_SECONDS + 1
    t = _Task()
    assert task_queue.enqueue(t) == 'queued'
    assert len(t.calls) == 1


def test_queue_unavailable_is_an_exception_callers_already_catch():
    assert issubclass(task_queue.QueueUnavailable, Exception)


def test_broker_timeouts_are_short():
    from django.conf import settings
    assert settings.CELERY_BROKER_CONNECTION_TIMEOUT <= 2
    assert settings.CELERY_BROKER_TRANSPORT_OPTIONS['socket_connect_timeout'] <= 2
    assert settings.CELERY_TASK_PUBLISH_RETRY_POLICY['max_retries'] <= 1


# ── run_soon: the no-broker fallback runs off the request thread ──

def test_run_soon_runs_inline_under_tests():
    seen = []
    task_queue.run_soon(seen.append, 'x')
    assert seen == ['x']


@pytest.mark.django_db(transaction=True)
def test_run_soon_uses_a_thread_outside_tests(settings):
    import threading
    settings.TESTING = False
    done, where = threading.Event(), []

    def job(v):
        where.append((v, threading.current_thread() is threading.main_thread()))
        done.set()
    task_queue.run_soon(job, 'y')
    assert done.wait(5)
    assert where == [('y', False)]


@pytest.mark.django_db(transaction=True)
def test_run_soon_survives_a_failing_job(settings, caplog):
    import threading
    settings.TESTING = False
    done = threading.Event()

    def boom():
        try:
            raise RuntimeError('smtp down')
        finally:
            done.set()
    task_queue.run_soon(boom)
    assert done.wait(5)


@pytest.mark.django_db
def test_notification_email_fallback_does_not_send_on_the_request(monkeypatch, settings):
    """No broker and a real SMTP backend: the email goes out via run_soon, not inline."""
    from apps.notifications import services
    settings.TESTING = False
    settings.CELERY_TASK_ALWAYS_EAGER = False
    monkeypatch.setattr(services.mailer, 'backend_path', lambda: 'django.core.mail.backends.smtp.EmailBackend')

    def down(*a, **k):
        raise task_queue.QueueUnavailable('down')
    monkeypatch.setattr(services, 'enqueue', down, raising=False)
    import utils.task_queue as tq
    monkeypatch.setattr(tq, 'enqueue', down)
    soon = []
    monkeypatch.setattr(tq, 'run_soon', lambda fn, *a: soon.append((fn.__name__, a)))
    sent = []
    monkeypatch.setattr(services, '_deliver_email_now', lambda *a: sent.append(a))
    services._queue_or_send_email(None, 'a@b.test', 'Subject', 'Body')
    assert sent == []
    assert soon and soon[0][1] == ('', 'a@b.test', 'Subject', 'Body')
