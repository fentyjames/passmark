"""Queue Celery tasks without stalling a request when the broker is down.

A refused or unreachable broker used to cost about 4 s per ``.delay()`` call
(connect timeouts plus kombu's publish retries), and one exam submit can queue
several tasks, so a submit took 13 s. ``enqueue`` tries the broker once; when
that fails it raises ``QueueUnavailable`` and, for ``RETRY_AFTER_SECONDS``,
raises it again straight away without touching the broker. Every caller
already has a fallback for a failed queue (send now, or let a sweep retry), so
the fallback runs at once instead of after the timeouts.

The state is per process: each web worker finds out for itself, at the cost
of one short connect attempt (CELERY_BROKER_CONNECTION_TIMEOUT).
"""
import logging
import threading
import time

logger = logging.getLogger(__name__)

RETRY_AFTER_SECONDS = 30.0

_lock = threading.Lock()
_down_until = 0.0


class QueueUnavailable(Exception):
    """The task was not queued: the broker is down or was found down just now."""


def enqueue(task, *args, **kwargs):
    """``task.delay(*args, **kwargs)``, or ``QueueUnavailable`` fast."""
    global _down_until
    if time.monotonic() < _down_until:
        raise QueueUnavailable(f'{getattr(task, "name", task)}: task queue marked down')
    try:
        return task.delay(*args, **kwargs)
    except Exception as exc:
        with _lock:
            _down_until = time.monotonic() + RETRY_AFTER_SECONDS
        logger.warning('Task queue unreachable (%s); skipping queueing for %ss', exc, int(RETRY_AFTER_SECONDS))
        raise QueueUnavailable(str(exc)) from exc


def reset() -> None:
    """Forget a down broker (tests, or after starting the broker)."""
    global _down_until
    with _lock:
        _down_until = 0.0


def run_soon(fn, *args) -> None:
    """Run ``fn(*args)`` in a background thread once the current transaction
    commits: the fallback for work that could not be queued (an email over
    SMTP, a web push) so the request does not wait for it. Inline under tests.
    Errors are logged, never raised."""
    from django.conf import settings
    from django.db import transaction

    if getattr(settings, 'TESTING', False):
        fn(*args)
        return

    def _job():
        from django.db import connections
        try:
            fn(*args)
        except Exception:
            logger.exception('Background fallback %s failed', getattr(fn, '__name__', fn))
        finally:
            connections.close_all()

    def _start():
        threading.Thread(target=_job, daemon=True, name=f'fallback-{getattr(fn, "__name__", "job")}').start()

    transaction.on_commit(_start)
