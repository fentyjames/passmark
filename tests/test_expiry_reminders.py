"""Exam access expiry reminders: 3 days and 1 day before a grant ends, to the
student and their approved guardians, once per window, never for access that
is already renewed, revoked, or a used-up pack."""
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import GuardianLink
from apps.exambank.models import ExamAccessGrant
from apps.notifications.expiry_reminders import send_expiry_reminders
from apps.notifications.models import Notification

from .exambank_helpers import user


@pytest.fixture
def people(db):
    return {
        'student': user('kid@a.test', 'student', None, first_name='Ibrahim'),
        'parent': user('mum@home.test', 'parent', None, first_name='Mariama'),
    }


def _grant(u, *, days, attempts=None, used=0, types=('WASSCE',), subjects=(), starts_ago=10, **kw):
    now = timezone.now()
    return ExamAccessGrant.objects.create(
        user=u, source=ExamAccessGrant.SOURCE_PAYMENT, attempts_allowed=attempts, attempts_used=used,
        exam_types=list(types), subjects=list(subjects),
        starts_at=now - timedelta(days=starts_ago), expires_at=now + timedelta(days=days), **kw)


def _notes(u):
    return list(Notification.objects.filter(recipient=u, notification_type=Notification.TYPE_REMINDER))


def test_three_day_then_one_day_reminder_each_sent_once(people):
    g = _grant(people['student'], days=2.5)
    assert send_expiry_reminders() == 1
    assert send_expiry_reminders() == 0                       # same window: idempotent
    [n] = _notes(people['student'])
    assert n.related_object_id == str(g.pk) and n.action_url == '/pricing/'
    assert 'WASSCE' in n.message

    later = timezone.now() + timedelta(days=2)                # now inside the 1-day window
    assert send_expiry_reminders(now=later) == 1
    assert len(_notes(people['student'])) == 2


def test_first_seen_inside_one_day_window_sends_only_one(people):
    _grant(people['student'], days=0.5)
    assert send_expiry_reminders() == 1
    assert len(_notes(people['student'])) == 1


def test_no_reminder_outside_window_or_after_expiry(people):
    _grant(people['student'], days=5)
    _grant(people['student'], days=-1, types=('BECE',))
    assert send_expiry_reminders() == 0


def test_renewed_access_is_not_nagged(people):
    g = _grant(people['student'], days=2)
    # A stacked renewal with the same scope starts where the first ends.
    ExamAccessGrant.objects.create(
        user=people['student'], source=ExamAccessGrant.SOURCE_PAYMENT, attempts_allowed=None,
        exam_types=['WASSCE'], subjects=[], starts_at=g.expires_at, expires_at=g.expires_at + timedelta(days=30))
    assert send_expiry_reminders() == 0


def test_other_scope_does_not_count_as_renewal(people):
    g = _grant(people['student'], days=2)
    ExamAccessGrant.objects.create(
        user=people['student'], source=ExamAccessGrant.SOURCE_PAYMENT, attempts_allowed=None,
        exam_types=['JAMB'], subjects=[], starts_at=g.expires_at, expires_at=g.expires_at + timedelta(days=30))
    assert send_expiry_reminders() == 1


def test_revoked_and_used_up_packs_are_skipped(people):
    _grant(people['student'], days=2, revoked_at=timezone.now())
    _grant(people['student'], days=2, attempts=3, used=3, types=('BECE',))
    assert send_expiry_reminders() == 0


def test_pack_reminder_mentions_sittings_left(people):
    _grant(people['student'], days=2, attempts=5, used=3)
    assert send_expiry_reminders() == 1
    assert '2' in _notes(people['student'])[0].message


def test_approved_guardian_gets_a_reminder_naming_the_child(people):
    GuardianLink.objects.create(guardian=people['parent'], student=people['student'],
                                status=GuardianLink.STATUS_APPROVED)
    other = user('dad@else.test', 'parent', None)
    GuardianLink.objects.create(guardian=other, student=people['student'], status=GuardianLink.STATUS_PENDING)
    _grant(people['student'], days=2)
    assert send_expiry_reminders() == 2
    [n] = _notes(people['parent'])
    assert 'Ibrahim' in n.title + n.message
    assert n.action_url == f'/pricing/?for={people["student"].pk}'
    assert _notes(other) == []


def test_inactive_student_gets_nothing(people):
    people['student'].is_active = False
    people['student'].save(update_fields=['is_active'])
    _grant(people['student'], days=2)
    assert send_expiry_reminders() == 0


def test_hourly_sweep_includes_expiry_reminders(people):
    from apps.notifications.tasks import sweep_assessment_alerts_task
    _grant(people['student'], days=2)
    result = sweep_assessment_alerts_task()
    assert result['expiry_reminders'] == 1


def test_management_command_dry_run_sends_nothing(people):
    _grant(people['student'], days=2)
    out = StringIO()
    call_command('send_expiry_reminders', '--dry-run', stdout=out)
    assert '1' in out.getvalue()
    assert _notes(people['student']) == []
    call_command('send_expiry_reminders', stdout=StringIO())
    assert len(_notes(people['student'])) == 1
