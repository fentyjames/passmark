"""Daily practice allowance for guests on /exams/practice/.

A *guest* is a signed-out visitor or an account whose role is still `guest`.
Each may start GUEST_DAILY_LIMIT practice papers per day (local time,
settings.TIME_ZONE); after that the page is locked until the next midnight.

* Guest accounts: every new ExamSession started today counts (a resumed
  sitting does not). Checked in services/sessions.start().
* Signed-out visitors: the untracked study paper is served by
  curriculum.views.visitor_practice_paper only after claim_visitor_paper()
  allows it. A paper is counted once per day by its id, so reloading or
  retaking the same paper is free. Visitors are told apart by the `al_xpg`
  cookie; the client IP (hashed) is a looser backstop (IP_BACKSTOP_FACTOR x
  the limit) so clearing cookies doesn't give unlimited papers, while a
  school behind one public address isn't locked out after five papers.

Nothing here stores a raw IP or cookie value: cache keys use HMACs.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, time, timedelta
from typing import Dict, Optional

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from apps.core.keys import data_key

COOKIE = 'al_xpg'
_COOKIE_RE = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
IP_BACKSTOP_FACTOR = 4


def limit() -> int:
    return max(1, int(getattr(settings, 'EXAM_GUEST_DAILY_PRACTICE_LIMIT', 5)))


def applies_to(user) -> bool:
    """True for signed-out visitors and accounts with role 'guest'."""
    if user is None or not getattr(user, 'is_authenticated', False):
        return True
    return getattr(user, 'role', '') == 'guest' and not (user.is_staff or user.is_superuser)


def _day_start():
    today = timezone.localdate()
    return timezone.make_aware(datetime.combine(today, time.min), timezone.get_current_timezone())


def resets_at():
    return _day_start() + timedelta(days=1)


def _ttl() -> int:
    return max(60, int((resets_at() - timezone.now()).total_seconds()) + 60)


def _status(used: int, locked: Optional[bool] = None) -> Dict:
    lim = limit()
    used = min(used, lim) if locked is None else used
    is_locked = used >= lim if locked is None else locked
    return {'applies': True, 'limit': lim, 'used': min(used, lim),
            'remaining': 0 if is_locked else max(0, lim - used),
            'locked': is_locked, 'resets_at': resets_at().isoformat()}


NOT_APPLICABLE = {'applies': False}


# ── Guest accounts ───────────────────────────────────────────────────────

def used_for_user(user) -> int:
    from apps.exambank.models import ExamSession
    return ExamSession.objects.filter(user=user, started_at__gte=_day_start()).count()


def user_status(user) -> Dict:
    if not applies_to(user) or not getattr(user, 'is_authenticated', False):
        return dict(NOT_APPLICABLE)
    return _status(used_for_user(user))


def user_may_start(user) -> bool:
    return not user_status(user).get('locked', False)


# ── Signed-out visitors ──────────────────────────────────────────────────

def visitor_cookie(request) -> str:
    raw = request.COOKIES.get(COOKIE, '')
    return raw if _COOKIE_RE.match(raw or '') else ''


def new_cookie_value() -> str:
    return secrets.token_urlsafe(24)


def set_cookie(response, value: str) -> None:
    response.set_cookie(COOKIE, value, max_age=400 * 24 * 3600, httponly=True, samesite='Lax',
                        secure=bool(getattr(settings, 'SESSION_COOKIE_SECURE', False)))


def _hmac(kind: str, value: str) -> str:
    key = (data_key() + ':exam-guest-quota').encode()
    return hmac.new(key, f'{kind}:{value}'.encode(), hashlib.sha256).hexdigest()[:32]


def _keys(request, cookie: str):
    from apps.accounts.net import client_ip
    day = timezone.localdate().isoformat()
    ck = f'xp-guest:{day}:c:{_hmac("c", cookie)}' if cookie else ''
    ip = client_ip(request) if request is not None else ''
    ik = f'xp-guest:{day}:i:{_hmac("i", ip)}' if ip else ''
    return ck, ik


def _papers(key: str):
    return list(cache.get(key) or []) if key else []


def visitor_status(request, cookie: Optional[str] = None) -> Dict:
    cookie = visitor_cookie(request) if cookie is None else cookie
    ck, ik = _keys(request, cookie)
    used = len(_papers(ck))
    ip_locked = len(_papers(ik)) >= limit() * IP_BACKSTOP_FACTOR
    return _status(used, locked=(used >= limit() or ip_locked))


def claim_visitor_paper(request, cookie: str, paper: str) -> Dict:
    """Count `paper` against this visitor's allowance. Returns the status with
    `allowed` set. A paper already counted today is always allowed."""
    ck, ik = _keys(request, cookie)
    mine, by_ip = _papers(ck), _papers(ik)
    if paper in mine:
        st = visitor_status(request, cookie)
        st['allowed'] = True
        return st
    if len(mine) >= limit() or len(by_ip) >= limit() * IP_BACKSTOP_FACTOR:
        st = visitor_status(request, cookie)
        st.update(locked=True, remaining=0, allowed=False)
        return st
    mine.append(paper)
    ttl = _ttl()
    cache.set(ck, mine, ttl)
    if ik and paper not in by_ip:
        by_ip.append(paper)
        cache.set(ik, by_ip, ttl)
    st = _status(len(mine))
    st['allowed'] = True
    return st
