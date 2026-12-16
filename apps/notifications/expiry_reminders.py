"""Exam access expiry reminders (subscriptions and attempt packs).

Each active ExamAccessGrant gets at most one reminder per window
(REMINDER_DAYS before it ends) for the student and for every approved
parent/guardian -- who are often the ones paying. A grant first noticed
inside a later window gets only that window's reminder, never a burst.

Nothing is sent for access that is already covered past its end (a stacked
renewal or any later grant with the same exam/subject scope), for revoked
grants, or for packs with no sittings left.

Runs from the hourly notifications sweep
(apps.notifications.tasks.sweep_assessment_alerts_task) and from
`manage.py send_expiry_reminders`. Delivery (in-app, email, SMS) follows each
recipient's exam-alert preferences via services.dispatch_alert, and the
idempotency key makes repeated sweeps safe.
"""
import math
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

REMINDER_DAYS = (3, 1)


def _scope(g):
    return (frozenset(str(t).upper() for t in (g.exam_types or [])),
            frozenset(str(s).strip().lower() for s in (g.subjects or [])))


def _window(grant, now):
    """The smallest reminder window the grant is inside, or None."""
    days_left = math.ceil((grant.expires_at - now).total_seconds() / 86400)
    inside = [w for w in REMINDER_DAYS if days_left <= w]
    return min(inside) if inside else None


def _covered_after(grant, now):
    """True if another live grant with the same scope continues past this one's end."""
    from apps.exambank.models import ExamAccessGrant

    later = (ExamAccessGrant.objects
             .filter(user_id=grant.user_id, revoked_at__isnull=True, starts_at__lte=grant.expires_at)
             .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=grant.expires_at))
             .exclude(pk=grant.pk))
    scope = _scope(grant)
    for g in later:
        if g.attempts_left is not None and g.attempts_left <= 0:
            continue
        if _scope(g) == scope:
            return True
    return False


def _describe(grant):
    scope = ', '.join(str(t).upper() for t in (grant.exam_types or [])) or _('all exams')
    if grant.subjects:
        scope = f"{scope} ({', '.join(grant.subjects)})"
    return scope


def due_reminders(now=None):
    """(grant, window) pairs that need a reminder right now."""
    from apps.exambank.models import ExamAccessGrant

    now = now or timezone.now()
    horizon = now + timedelta(days=max(REMINDER_DAYS))
    grants = (ExamAccessGrant.objects
              .filter(user__isnull=False, user__is_active=True, revoked_at__isnull=True,
                      starts_at__lte=now, expires_at__gt=now, expires_at__lte=horizon)
              .select_related('user').order_by('expires_at'))
    out = []
    for g in grants:
        if g.attempts_left is not None and g.attempts_left <= 0:
            continue
        window = _window(g, now)
        if window is None or _covered_after(g, now):
            continue
        out.append((g, window))
    return out


def pending_count(now=None) -> int:
    """How many reminders send_expiry_reminders would create (dry run)."""
    from .models import Notification
    from .services import approved_guardians_for

    total = 0
    for grant, window in due_reminders(now):
        for r in [grant.user, *approved_guardians_for(grant.user)]:
            if not Notification.objects.filter(idempotency_key=f'expiry:{grant.pk}:{window}d:user:{r.pk}').exists():
                total += 1
    return total


def send_expiry_reminders(now=None) -> int:
    """Send every due reminder; returns how many notifications were created."""
    from .models import Notification
    from .services import _lang, approved_guardians_for, dispatch_alert

    now = now or timezone.now()
    sent = 0
    for grant, window in due_reminders(now):
        student = grant.user
        when = timezone.localtime(grant.expires_at).strftime('%d %b %Y')
        scope = _describe(grant)
        child_name = student.get_full_name() or student.display_identifier
        recipients = [(student, False)] + [(g, True) for g in approved_guardians_for(student)]
        for recipient, is_guardian in recipients:
            key = f'expiry:{grant.pk}:{window}d:user:{recipient.pk}'
            if Notification.objects.filter(idempotency_key=key).exists():
                continue
            with _lang(recipient):
                if grant.attempts_allowed is None:
                    detail = _('%(scope)s exam access ends on %(when)s.') % {'scope': scope, 'when': when}
                else:
                    detail = _('%(scope)s exam pack ends on %(when)s with %(left)s of %(total)s timed '
                               'sittings unused.') % {'scope': scope, 'when': when,
                                                      'left': grant.attempts_left,
                                                      'total': grant.attempts_allowed}
                if is_guardian:
                    title = _("%(name)s's exam access ends in %(n)s day(s)") % {'name': child_name, 'n': window}
                    message = _('%(name)s: %(detail)s Renew to keep their timed exams and premium quizzes open.') % {
                        'name': child_name, 'detail': detail}
                    action_url = f'/pricing/?for={student.pk}'
                    action_text = _('Renew for %(name)s') % {'name': child_name}
                else:
                    title = _('Your exam access ends in %(n)s day(s)') % {'n': window}
                    message = _('%(detail)s Renew to keep sitting timed exams and premium quizzes.') % {'detail': detail}
                    action_url = '/pricing/'
                    action_text = _('Renew now')
                note = dispatch_alert(
                    recipient,
                    notification_type=Notification.TYPE_REMINDER,
                    title=title,
                    message=message,
                    action_url=action_url,
                    action_text=action_text,
                    related_object_type='exam_access_grant',
                    related_object_id=str(grant.pk),
                    idempotency_key=key,
                    metadata={'expires_at': grant.expires_at.isoformat(), 'window_days': window,
                              'student_id': str(student.pk)},
                    is_important=window == min(REMINDER_DAYS),
                    category='exam',
                    sms_text=f'PassMark: {title}. {when}. Renew at passmark.online{action_url}',
                )
                if note is not None:
                    sent += 1
    return sent
