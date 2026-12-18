"""Public health check: ``GET /api/v1/health/``.

For uptime monitors, load balancers and container health checks. It needs no
sign-in and says only whether this server can reach its database and cache:
no versions, host names, settings or error text.

200 ``{"status": "ok", "checks": {"database": "ok", "cache": "ok"}}``
503 ``{"status": "unavailable", "checks": {"database": "error", ...}}``
"""
import logging
import uuid

from django.core.cache import cache
from django.db import connection
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from utils.throttling import HealthThrottle

logger = logging.getLogger(__name__)


def _database():
    with connection.cursor() as cur:
        cur.execute('SELECT 1')
        return cur.fetchone()[0] == 1


def _cache():
    key = f'health:{uuid.uuid4().hex}'
    cache.set(key, '1', 10)
    ok = cache.get(key) == '1'
    cache.delete(key)
    return ok


CHECKS = (('database', _database), ('cache', _cache))


def run_checks():
    """{name: 'ok' | 'error'} for every check; never raises."""
    out = {}
    for name, check in CHECKS:
        try:
            out[name] = 'ok' if check() else 'error'
        except Exception:  # noqa: BLE001 — a failing dependency is the answer, not a crash
            logger.warning('Health check %s failed', name, exc_info=True)
            out[name] = 'error'
    return out


class HealthView(APIView):
    authentication_classes = []          # no cookie/JWT work, no CSRF: monitors carry no session
    permission_classes = [AllowAny]
    throttle_classes = [HealthThrottle]

    def get(self, request):
        checks = run_checks()
        ok = all(v == 'ok' for v in checks.values())
        resp = Response({'status': 'ok' if ok else 'unavailable', 'checks': checks}, status=200 if ok else 503)
        resp['Cache-Control'] = 'no-store'
        return resp
