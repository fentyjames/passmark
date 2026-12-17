"""Retake a failed timed exam (docs/paper_viewer.md sibling; tests/test_exam_retake.py).

A closed timed exam graded F9 (WAEC "Fail") may be retaken when the
candidate's access for it comes from a usable grant: a subscription or
payment, a redeemed code, a school seat or a referral reward. The free
trial, a school policy allowance and staff access never offer a retake.

A retake is a *fresh* sitting with the same settings (exam, subject, year,
topic, difficulty, source, question count; a whole past paper stays that
paper). It goes through sessions.start like any start, so entitlements are
decided and consumed again: a pack loses one attempt.
"""
from dataclasses import replace
from typing import Dict, Optional

from ..models import ExamSession
from . import entitlements

FAIL_GRADE = 'F9'


def spec_for(s: ExamSession):
    """The settings a retake of `s` starts with, or None (mocks, review)."""
    from .sessions import SessionSpec
    if s.kind == ExamSession.KIND_PAPER:
        return SessionSpec(exam_type=s.exam_type, subject=s.subject, kind=s.kind, year=s.year,
                           paper_label=s.paper_label or '',
                           paper_id=str(s.paper_id) if s.paper_id else None)
    if s.kind != ExamSession.KIND_SET:
        return None
    f = s.filters or {}
    try:
        year = int(f.get('year')) if f.get('year') not in (None, '') else None
    except (TypeError, ValueError):
        year = None
    return SessionSpec(exam_type=s.exam_type, subject=s.subject, kind=s.kind, count=max(1, s.total or 1),
                       topic=str(f.get('topic') or ''), year=year, difficulty=str(f.get('difficulty') or ''),
                       source=str(f.get('source') or 'all'), seed=None)


def offer(s: ExamSession) -> Optional[Dict]:
    """{'attempts_left': int|None, 'expires_at': datetime|None} when `s` may be
    retaken now, else None."""
    if (s.status == ExamSession.STATUS_ACTIVE or s.mode != ExamSession.MODE_EXAM or not s.user_id
            or s.grade != FAIL_GRADE or s.full_exam_attempt_id):   # full exams: no per-paper retake
        return None
    spec = spec_for(s)
    if spec is None:
        return None
    decision = entitlements.decide(s.user, None, spec, ExamSession.MODE_EXAM)
    grant = decision.grant if decision.allowed else None
    if grant is None:
        return None
    left = None if grant.attempts_allowed is None else max(0, grant.attempts_allowed - grant.attempts_used)
    return {'attempts_left': left, 'expires_at': grant.expires_at}


def start(user, s: ExamSession, request=None):
    """Start the retake of the caller's own closed, failed sitting."""
    from . import sessions
    if offer(s) is None:
        raise sessions.SessionError('retake_not_allowed', 403)
    return sessions.start(user, replace(spec_for(s)), ExamSession.MODE_EXAM, request=request)
