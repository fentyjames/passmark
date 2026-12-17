"""Parent / guardian ↔ student links: the one place that answers
"is this person an approved guardian of that child?".

Report visibility (apps/exambank/services/reports.py), the dashboard
"My children" card, the /family/ page and paying for a child's access
(apps/billing/services.py) all ask here, so the rule cannot drift:
only an APPROVED link to an ACTIVE student counts.
"""
from typing import List

from django.utils.crypto import salted_hmac

from apps.core.keys import data_key

GUARDIAN_ROLES = ('parent', 'guardian')
_DIGEST_SALT = 'passmark.accounts.guardian_link_identifier'


def is_guardian_role(user) -> bool:
    return bool(user and getattr(user, 'is_authenticated', False)
                and getattr(user, 'role', '') in GUARDIAN_ROLES)


def _approved(guardian):
    from .models import GuardianLink
    return GuardianLink.objects.filter(
        guardian=guardian, status=GuardianLink.STATUS_APPROVED,
        student__isnull=False, student__is_active=True,
    )


def children_of(guardian) -> List:
    """Active students with an approved link to `guardian`, in name order."""
    if not (guardian and getattr(guardian, 'is_authenticated', False)):
        return []
    links = _approved(guardian).select_related('student').order_by(
        'student__first_name', 'student__last_name', 'student__email')
    return [lnk.student for lnk in links]


def child_ids_of(guardian):
    """Queryset of approved child ids (for use inside Q(...) filters)."""
    return _approved(guardian).values('student_id')


def is_guardian_of(guardian, student) -> bool:
    if not (guardian and student and getattr(guardian, 'is_authenticated', False)):
        return False
    return _approved(guardian).filter(student=student).exists()


def mask_identifier(value: str) -> str:
    """'kid@school.sl' -> 'k•••@school.sl'; '+23276123456' -> '•••••••3456'."""
    value = (value or '').strip()
    if '@' in value:
        local, _, domain = value.partition('@')
        return f'{local[:1]}•••@{domain}'[:120]
    return ('•' * max(len(value) - 4, 3) + value[-4:])[:120]


def identifier_digest(value: str) -> str:
    """Keyed digest of what the guardian typed, to de-duplicate repeats
    without storing the identifier itself."""
    return salted_hmac(_DIGEST_SALT, (value or '').strip().lower(), secret=data_key()).hexdigest()
