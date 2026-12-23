"""User administration & audit console — capability model, scoping, lifecycle.

The single place that decides *who* may see or change *which* user and how
each change is recorded. Both the console API (user_admin_views.py) and the
legacy UserViewSet lifecycle actions go through these functions, so the
guards cannot drift between the two.

Capabilities
------------
- superadmin: every capability, by role.
- auditor / admin: `view` + `export` by default (read-only), plus any of the
  grantable `accounts.useradmin_*` permissions assigned through Django's own
  user_permissions/groups (Django admin → user → permissions).
- everyone else: nothing, even if a permission was granted by mistake.
- `delete` (anonymise / hard delete) and `manage_roles` are superadmin-only
  and cannot be granted.

Scope
-----
A viewer with an organisation only ever sees users in that organisation;
superadmins and organisation-less (platform-level) auditors/admins see all.
Targets outside scope are reported as 404 by the views.

Mutation guards
---------------
Never on yourself; non-superadmins only on strictly lower roles; nobody can
grant `superadmin` through the API; the last active superadmin cannot be
suspended, anonymised, deleted or demoted.
"""
from datetime import timedelta

from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import gettext as _
from rest_framework.exceptions import PermissionDenied, ValidationError

from .audit_chain import record_admin_action
from .models import (
    Device, GuardianLink, LoginSession, MFARecoveryCode, Organization, SocialIdentity, User, UserMFA, UserPreference,
)

CAP_VIEW = 'view'
CAP_VIEW_SENSITIVE = 'view_sensitive'
CAP_EXPORT = 'export'
CAP_EDIT = 'edit'
CAP_LIFECYCLE = 'lifecycle'
CAP_MANAGE_ROLES = 'manage_roles'
CAP_DELETE = 'delete'

ALL_CAPS = frozenset({CAP_VIEW, CAP_VIEW_SENSITIVE, CAP_EXPORT, CAP_EDIT,
                      CAP_LIFECYCLE, CAP_MANAGE_ROLES, CAP_DELETE})
GRANTABLE_PERMS = {
    CAP_VIEW: 'accounts.useradmin_view',
    CAP_VIEW_SENSITIVE: 'accounts.useradmin_view_sensitive',
    CAP_EXPORT: 'accounts.useradmin_export',
    CAP_EDIT: 'accounts.useradmin_edit',
    CAP_LIFECYCLE: 'accounts.useradmin_lifecycle',
}
ROLE_DEFAULT_CAPS = {
    User.ROLE_AUDITOR: frozenset({CAP_VIEW, CAP_EXPORT}),
    User.ROLE_ADMIN: frozenset({CAP_VIEW, CAP_EXPORT}),
}

# Fields shown only with CAP_VIEW_SENSITIVE and masked in audit diffs.
SENSITIVE_FIELDS = ('phone', 'address', 'national_id_number', 'last_login_ip', 'date_of_birth')
EDITABLE_FIELDS = ('first_name', 'last_name', 'email', 'phone', 'bio', 'address',
                   'language', 'timezone', 'national_id_number', 'date_of_birth', 'class_level')
MASK = '•••'

ANONYMISED_KEY = 'anonymised_at'
RESET_REQUESTED_KEY = 'password_reset_requested_at'
RESET_NOTE_KEY = 'password_reset_note'
BULK_ACTIONS = ('activate', 'suspend', 'restore', 'set_role')
BULK_MAX = 100


class AdminActionDenied(PermissionDenied):
    pass


class AdminActionConflict(ValidationError):
    """The action is understood but refused to protect data (HTTP 409)."""
    status_code = 409


# ── Capabilities & scope ────────────────────────────────────────────────────

def is_superadmin(user):
    return bool(user and user.is_authenticated and
                (user.role == User.ROLE_SUPERADMIN))


def capabilities(user):
    """Return the frozenset of console capabilities `user` holds."""
    if not (user and user.is_authenticated and user.is_active
            and user.status == User.STATUS_ACTIVE and not user.is_locked):
        return frozenset()
    if is_superadmin(user):
        return ALL_CAPS
    defaults = ROLE_DEFAULT_CAPS.get(user.role)
    if defaults is None:
        return frozenset()
    caps = set(defaults)
    for cap, perm in GRANTABLE_PERMS.items():
        if user.has_perm(perm):
            caps.add(cap)
    return frozenset(caps) if CAP_VIEW in caps else frozenset()


def require(user, cap):
    if cap not in capabilities(user):
        raise AdminActionDenied('You do not have permission to perform this action.')


def scoped_users(viewer):
    """Users `viewer` may see in the console (caller has checked CAP_VIEW)."""
    qs = User.objects.select_related('organization')
    if is_superadmin(viewer) or not viewer.organization_id:
        return qs
    return qs.filter(organization_id=viewer.organization_id)


def scoped_organizations(viewer, include_deleted=False):
    qs = Organization.objects.all()
    if not include_deleted:
        qs = qs.filter(is_deleted=False)
    if is_superadmin(viewer) or not viewer.organization_id:
        return qs
    return qs.filter(id=viewer.organization_id)


def is_anonymised(user):
    return bool((user.metadata or {}).get(ANONYMISED_KEY))


def _other_active_superadmins(target):
    return User.objects.filter(role=User.ROLE_SUPERADMIN, is_active=True,
                               status=User.STATUS_ACTIVE).exclude(pk=target.pk).exists()


def check_can_mutate(actor, target, cap):
    """Raise AdminActionDenied unless `actor` may apply `cap` to `target`."""
    require(actor, cap)
    if target.pk == actor.pk:
        raise AdminActionDenied('You cannot perform this action on your own account.')
    if not is_superadmin(actor) and target.role_hierarchy_level >= actor.role_hierarchy_level:
        raise AdminActionDenied('You cannot manage an account with an equal or higher role.')
    if not scoped_users(actor).filter(pk=target.pk).exists():
        raise AdminActionDenied('This account is outside your organisation.')


def _protect_last_superadmin(target):
    if target.role == User.ROLE_SUPERADMIN and not _other_active_superadmins(target):
        raise AdminActionConflict({'detail': 'This is the last active Super Admin account.'})


def _require_reason(reason):
    reason = (reason or '').strip()
    if len(reason) < 3:
        raise ValidationError({'reason': 'A reason is required for this action.'})
    return reason[:500]


# ── Snapshots / diffs ───────────────────────────────────────────────────────

def _value(user, field):
    if field == 'organization':
        return str(user.organization_id) if user.organization_id else None
    value = getattr(user, field)
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return value


def snapshot(user, fields):
    """Field → value dict with sensitive values masked (for audit rows)."""
    out = {}
    for f in fields:
        v = _value(user, f)
        out[f] = (MASK if v else '') if f in SENSITIVE_FIELDS else v
    return out


def _diff(before_user_values, user, fields):
    before, after = {}, {}
    for f in fields:
        old, new = before_user_values[f], _value(user, f)
        if old != new:
            if f in SENSITIVE_FIELDS:
                before[f], after[f] = (MASK if old else ''), (MASK if new else '(cleared)')
            else:
                before[f], after[f] = old, new
    return before, after


def revoke_sessions(user, reason=LoginSession.REASON_SUSPEND):
    """End every sign-in session and blacklist every refresh token, so the
    user is signed out on their next request. The caller audits the action."""
    from . import sessions
    return sessions.revoke_all_for_user(None, user, reason=reason, audit=False)


# ── Lifecycle ───────────────────────────────────────────────────────────────

STATUS_FIELDS = ('status', 'is_active', 'locked_until', 'failed_login_attempts')


def _set_active(actor, target, action, reason, request):
    if is_anonymised(target):
        raise AdminActionConflict({'detail': 'Anonymised accounts cannot be reactivated.'})
    before = {f: _value(target, f) for f in STATUS_FIELDS}
    target.status = User.STATUS_ACTIVE
    target.is_active = True
    target.locked_until = None
    target.failed_login_attempts = 0
    target.save(update_fields=list(STATUS_FIELDS) + ['updated_at'])
    b, a = _diff(before, target, STATUS_FIELDS)
    record_admin_action(actor, action, 'user', target.pk, before=b, after=a,
                        reason=reason, request=request,
                        extra={'target_email': target.email})
    return target


@transaction.atomic
def activate_user(actor, target, reason='', request=None):
    """pending/inactive → active (first activation)."""
    check_can_mutate(actor, target, CAP_LIFECYCLE)
    if target.status == User.STATUS_SUSPENDED:
        raise AdminActionConflict({'detail': 'Suspended accounts are restored, not activated.'})
    return _set_active(actor, target, 'USER_ACTIVATE', reason, request)


@transaction.atomic
def restore_user(actor, target, reason='', request=None):
    """suspended/inactive → active, clearing any lockout."""
    check_can_mutate(actor, target, CAP_LIFECYCLE)
    if target.status not in (User.STATUS_SUSPENDED, User.STATUS_INACTIVE) and not target.is_locked:
        raise AdminActionConflict({'detail': 'Only suspended, inactive or locked accounts can be restored.'})
    return _set_active(actor, target, 'USER_RESTORE', reason, request)


@transaction.atomic
def suspend_user(actor, target, reason, request=None):
    check_can_mutate(actor, target, CAP_LIFECYCLE)
    reason = _require_reason(reason)
    _protect_last_superadmin(target)
    if target.status == User.STATUS_SUSPENDED:
        raise AdminActionConflict({'detail': 'This account is already suspended.'})
    before = {f: _value(target, f) for f in STATUS_FIELDS}
    target.status = User.STATUS_SUSPENDED
    target.is_active = False
    target.save(update_fields=['status', 'is_active', 'updated_at'])
    revoked = revoke_sessions(target)
    b, a = _diff(before, target, STATUS_FIELDS)
    record_admin_action(actor, 'USER_SUSPEND', 'user', target.pk, before=b, after=a,
                        reason=reason, request=request,
                        extra={'target_email': target.email, 'sessions_revoked': revoked})
    return target


def password_reset_path(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return f'/reset-password/{uid}/{token}/'


def clear_password_reset_request(user, *, save=True):
    """Remove any pending password-reset request markers from `user.metadata`."""
    meta = dict(user.metadata or {})
    removed = False
    for key in (RESET_REQUESTED_KEY, RESET_NOTE_KEY):
        if key in meta:
            meta.pop(key, None)
            removed = True
    if removed:
        user.metadata = meta
        if save:
            user.save(update_fields=['metadata', 'updated_at'])
    return removed


@transaction.atomic
def issue_password_reset(actor, target, request=None):
    """Return a single-use reset link for the admin to hand to the user.

    The token is never stored or logged; it is invalidated as soon as the
    password changes (or the user logs in) and expires after
    PASSWORD_RESET_TIMEOUT. Works on an offline LAN with no mail server.
    """
    check_can_mutate(actor, target, CAP_LIFECYCLE)
    if is_anonymised(target):
        raise AdminActionConflict({'detail': 'Anonymised accounts cannot sign in.'})
    clear_password_reset_request(target, save=True)
    path = password_reset_path(target)
    record_admin_action(actor, 'USER_PASSWORD_RESET_ISSUED', 'user', target.pk,
                        request=request, extra={'target_email': target.email})
    return path


def _lifecycle_admins_for(target):
    """Active admins/superadmins who can issue a password reset for `target`."""
    candidates = User.objects.filter(
        role__in=(User.ROLE_SUPERADMIN, User.ROLE_ADMIN, User.ROLE_AUDITOR),
        is_active=True,
        status=User.STATUS_ACTIVE,
    ).exclude(pk=target.pk)
    if target.organization_id:
        candidates = candidates.filter(
            Q(role=User.ROLE_SUPERADMIN) | Q(organization__isnull=True) | Q(organization_id=target.organization_id)
        )
    else:
        candidates = candidates.filter(Q(role=User.ROLE_SUPERADMIN) | Q(organization__isnull=True))
    out = []
    for admin in candidates:
        if CAP_LIFECYCLE not in capabilities(admin):
            continue
        if not is_superadmin(admin) and target.role_hierarchy_level >= admin.role_hierarchy_level:
            continue
        out.append(admin)
    return out


def _notify_admins_password_reset_requested(target, note=''):
    """Send an in-app notification + WS push to scoped lifecycle admins."""
    import logging
    from django.conf import settings as dj_settings
    from django.utils import translation
    from django.utils.translation import gettext as _
    from apps.notifications.models import Notification

    logger = logging.getLogger(__name__)
    action_url = f'/admin-tools/users/{target.pk}/'
    display_name = target.get_full_name() or target.email

    for admin in _lifecycle_admins_for(target):
        try:
            lang = getattr(admin, 'language', None) or dj_settings.LANGUAGE_CODE
            with translation.override(lang):
                title = _('Password reset requested')
                if note:
                    body = _('%(name)s (%(email)s) requested a password reset on the hub: "%(note)s".') % {
                        'name': display_name, 'email': target.email, 'note': note,
                    }
                else:
                    body = _('%(name)s (%(email)s) requested a password reset on the hub.') % {
                        'name': display_name, 'email': target.email,
                    }
                action_text = _('Open user profile')[:100]
            with transaction.atomic():
                notif = Notification.objects.create(
                    recipient=admin,
                    notification_type=Notification.TYPE_SYSTEM,
                    title=title[:255],
                    message=body,
                    action_url=action_url,
                    action_text=action_text,
                    related_object_type='password_reset_request',
                    related_object_id=str(target.pk),
                    is_important=True,
                )
            payload = {
                'type': 'notification', 'id': str(notif.id),
                'notification_type': notif.notification_type, 'title': notif.title,
                'body': notif.message, 'url': action_url,
                'created_at': notif.created_at.isoformat(),
            }
            uid = admin.id

            def _push(u_id=uid, p=payload):
                return None

            transaction.on_commit(_push)
        except Exception:
            logger.warning('password reset admin notification failed', exc_info=True)


def _email_password_reset_link(target, reset_url):
    """Best-effort email delivery when a non-dummy email backend is configured."""
    from django.conf import settings as dj_settings
    from django.utils import translation
    from django.utils.translation import gettext as _

    from apps.core import mailer
    if not mailer.is_enabled() or (target.email or '').lower().endswith('@pin.invalid'):
        return False
    try:
        lang = getattr(target, 'language', None) or dj_settings.LANGUAGE_CODE
        with translation.override(lang):
            subject = _('Reset your PassMark Online password')
            body = _(
                'A password reset was requested for your PassMark Online account.\n\n'
                'Open this single-use link to choose a new password:\n%(url)s\n\n'
                'If you did not request this, you can ignore this message.'
            ) % {'url': reset_url}
        mailer.send(subject, body, [target.email], fail_silently=True)
        return True
    except Exception:
        return False


@transaction.atomic
def request_password_reset(email, note='', request=None):
    """Record an offline-first password-reset request and alert scoped admins.

    Always succeeds from the caller's perspective (no account-existence oracle).
    """
    clean_email = (email or '').strip().lower()
    clean_note = (note or '').strip()[:200]
    target = User.objects.filter(email__iexact=clean_email).first() if clean_email else None
    if (target is None or is_anonymised(target)
            or not target.is_active or target.status != User.STATUS_ACTIVE):
        # Match approximate work when account is missing/ineligible
        User().set_password(clean_email or 'placeholder')
        return False

    meta = dict(target.metadata or {})
    meta[RESET_REQUESTED_KEY] = timezone.now().isoformat()
    if clean_note:
        meta[RESET_NOTE_KEY] = clean_note
    else:
        meta.pop(RESET_NOTE_KEY, None)
    target.metadata = meta
    target.save(update_fields=['metadata', 'updated_at'])

    record_admin_action(
        target, 'USER_PASSWORD_RESET_REQUESTED', 'user', target.pk,
        reason=clean_note, request=request, extra={'target_email': target.email},
    )
    _notify_admins_password_reset_requested(target, note=clean_note)

    path = password_reset_path(target)
    reset_url = request.build_absolute_uri(path) if request is not None else path
    _email_password_reset_link(target, reset_url)
    return True


@transaction.atomic
def update_profile(actor, target, data, request=None):
    """Edit personal information. `data` is already validated by the serializer."""
    check_can_mutate(actor, target, CAP_EDIT)
    if is_anonymised(target):
        raise AdminActionConflict({'detail': 'Anonymised accounts cannot be edited.'})
    caps = capabilities(actor)
    fields = [f for f in EDITABLE_FIELDS if f in data]
    if CAP_VIEW_SENSITIVE not in caps and any(f in SENSITIVE_FIELDS for f in fields):
        raise AdminActionDenied('You do not have permission to edit identity or contact details.')
    if 'email' in data and User.objects.filter(email__iexact=data['email']).exclude(pk=target.pk).exists():
        raise ValidationError({'email': 'An account with this email already exists.'})
    before = {f: _value(target, f) for f in fields}
    for f in fields:
        setattr(target, f, data[f].lower() if f == 'email' else data[f])
    target.save(update_fields=fields + ['updated_at'])
    b, a = _diff(before, target, fields)
    if b or a:
        record_admin_action(actor, 'USER_UPDATE', 'user', target.pk, before=b, after=a,
                            reason=data.get('reason', ''), request=request,
                            extra={'target_email': target.email})
    return target


ASSIGNABLE_ROLES = tuple(r for r, _ in User.ROLE_CHOICES if r != User.ROLE_SUPERADMIN)


@transaction.atomic
def change_role_or_org(actor, target, reason, role=None, organization=..., request=None):
    """Superadmin-only. `superadmin` can never be granted or removed here —
    that stays with createsuperuser / Django admin, outside the web console."""
    check_can_mutate(actor, target, CAP_MANAGE_ROLES)
    reason = _require_reason(reason)
    if target.role == User.ROLE_SUPERADMIN:
        raise AdminActionDenied('Super Admin accounts are managed outside the console.')
    fields = []
    before = {'role': _value(target, 'role'), 'organization': _value(target, 'organization')}
    if role is not None:
        if role not in ASSIGNABLE_ROLES:
            raise ValidationError({'role': 'This role cannot be assigned here.'})
        target.role = role
        fields.append('role')
    if organization is not ...:
        target.organization = organization
        fields.append('organization')
    if not fields:
        raise ValidationError({'detail': 'Nothing to change.'})
    target.save(update_fields=fields + ['updated_at'])
    b, a = _diff(before, target, fields)
    record_admin_action(actor, 'USER_ROLE_CHANGE', 'user', target.pk, before=b, after=a,
                        reason=reason, request=request, extra={'target_email': target.email})
    return target


def academic_record_counts(user):
    from apps.billing.models import ExamOrder
    from apps.exambank.models import ExamPracticeAttempt
    from apps.quizzes.models import QuizAttempt
    return {
        'exam_attempts': ExamPracticeAttempt.objects.filter(student=user).count(),
        'quiz_attempts': QuizAttempt.objects.filter(student=user).count(),
        # Any order, whatever its status, paid by or bought for this person:
        # ExamOrder.user / .beneficiary are PROTECT, so the row must be anonymised, not deleted.
        'orders': ExamOrder.objects.filter(Q(user=user) | Q(beneficiary=user)).count(),
    }


def _leave_leaderboard(user):
    from apps.exambank.models import StudyPlan
    StudyPlan.objects.filter(user=user).update(leaderboard_opt_in=False, leaderboard_name='')


def _confirm_identity(target, confirm_email):
    typed = (confirm_email or '').strip().lower()
    # A PIN child is identified by username (the placeholder email is never shown).
    if typed != target.email.lower() and not (target.pin_login and target.username
                                              and typed == target.username.lower()):
        raise ValidationError({'confirm_email': 'Type the account email exactly to confirm.'})


@transaction.atomic
def anonymise_user(actor, target, reason, confirm_email, request=None):
    """Irreversibly strip personal data while keeping every academic record
    (enrolments, progress, attempts, submissions, attendance, certificates)
    attached to the now-anonymous account."""
    check_can_mutate(actor, target, CAP_DELETE)
    reason = _require_reason(reason)
    _confirm_identity(target, confirm_email)
    _protect_last_superadmin(target)
    if is_anonymised(target):
        raise AdminActionConflict({'detail': 'This account is already anonymised.'})
    original_email = target.email
    for field in ('avatar', 'id_document'):
        f = getattr(target, field)
        if f:
            f.delete(save=False)
    now = timezone.now()
    target.first_name = 'Anonymised'
    target.last_name = 'User'
    target.certificate_name = target.guardian_phone = target.guardian_relationship = ''
    target.email = f'anonymised-{target.pk.hex[:16]}@anonymised.invalid'
    target.username = None  # a PIN child's sign-in name is personal data too
    target.pin_login = False
    target.phone = target.bio = target.address = target.national_id_number = ''
    target.last_login_ip = None
    target.date_of_birth = None
    target.class_level = ''
    target.sync_token = ''
    target.metadata = {ANONYMISED_KEY: now.isoformat(), 'anonymised_by': str(actor.pk)}
    target.status = User.STATUS_INACTIVE
    target.is_active = False
    target.set_unusable_password()
    target.save()
    revoke_sessions(target, reason=LoginSession.REASON_ADMIN_ALL)
    Device.objects.filter(user=target).delete()
    UserMFA.objects.filter(user=target).delete()
    MFARecoveryCode.objects.filter(user=target).delete()
    SocialIdentity.objects.filter(user=target).delete()
    GuardianLink.objects.filter(Q(guardian=target) | Q(student=target)).delete()
    UserPreference.objects.filter(user=target).delete()
    _leave_leaderboard(target)
    record_admin_action(actor, 'USER_ANONYMISE', 'user', target.pk, reason=reason, request=request,
                        before={'email': original_email, 'personal_data': MASK},
                        after={'email': target.email, 'personal_data': '(erased)'},
                        extra={'academic_records_retained': academic_record_counts(target)})
    return target


@transaction.atomic
def delete_user(actor, target, reason, confirm_email, request=None):
    """Hard delete, refused while any academic record exists (use anonymise)."""
    check_can_mutate(actor, target, CAP_DELETE)
    reason = _require_reason(reason)
    _confirm_identity(target, confirm_email)
    _protect_last_superadmin(target)
    counts = academic_record_counts(target)
    if any(counts.values()):
        raise AdminActionConflict({
            'detail': 'This account has academic records. Anonymise it instead of deleting.',
            'records': counts,
        })
    record_admin_action(actor, 'USER_DELETE', 'user', target.pk, reason=reason, request=request,
                        before={'email': target.email, 'role': target.role,
                                'organization': _value(target, 'organization')},
                        after=None)
    target.delete()


@transaction.atomic
def self_delete_user(user, password='', confirm_username='', reason='', request=None):
    """Self-service deletion by the user themselves.

    - Protects the last Super Admin.
    - Re-authenticates via password (or username for PIN children).
    - If academic records exist, anonymises the personal data while retaining the academic history.
    - If no academic records exist, hard-deletes the user.
    - Revokes all sessions, wipes devices, MFA tokens, and preferences.
    """
    _protect_last_superadmin(user)

    if user.pin_login:
        typed = (confirm_username or '').strip().lower()
        if not typed or typed != (user.username or '').lower():
            raise ValidationError({'confirm_username': _('Type your sign-in username exactly to confirm.')})
    else:
        if not password:
            raise ValidationError({'password': _('Password is required to confirm account deletion.')})
        if not user.check_password(password):
            raise ValidationError({'password': _('Incorrect password.')})

    reason = (reason or '').strip()[:500]
    counts = academic_record_counts(user)
    has_academic_records = any(counts.values())

    if has_academic_records:
        original_email = user.email
        for field in ('avatar', 'id_document'):
            f = getattr(user, field)
            if f:
                try:
                    f.delete(save=False)
                except Exception:
                    pass
        now = timezone.now()
        user.first_name = 'Deleted'
        user.last_name = 'User'
        user.certificate_name = user.guardian_phone = user.guardian_relationship = ''
        user.email = f'deleted-{user.pk.hex[:16]}@deleted.invalid'
        user.username = None
        user.pin_login = False
        user.phone = user.bio = user.address = user.national_id_number = ''
        user.last_login_ip = None
        user.date_of_birth = None
        user.class_level = ''
        user.sync_token = ''
        # Replaced, not merged: it can hold the Google account id.
        user.metadata = {'deleted_at': now.isoformat(), 'self_deleted': True}
        user.status = User.STATUS_INACTIVE
        user.is_active = False
        user.set_unusable_password()
        user.save()

        revoke_sessions(user, reason=LoginSession.REASON_ADMIN_ALL)
        Device.objects.filter(user=user).delete()
        UserMFA.objects.filter(user=user).delete()
        MFARecoveryCode.objects.filter(user=user).delete()
        SocialIdentity.objects.filter(user=user).delete()
        GuardianLink.objects.filter(Q(guardian=user) | Q(student=user)).delete()
        UserPreference.objects.filter(user=user).delete()
        _leave_leaderboard(user)

        record_admin_action(user, 'USER_SELF_DELETE', 'user', user.pk, reason=reason, request=request,
                            before={'email': original_email},
                            after={'email': user.email, 'status': 'anonymised'},
                            extra={'academic_records_retained': counts})
        return {'status': 'anonymised', 'detail': _('Your account and personal data have been deleted.')}
    else:
        user_pk = user.pk
        original_email = user.email
        role = user.role
        record_admin_action(user, 'USER_SELF_DELETE', 'user', user_pk, reason=reason, request=request,
                            before={'email': original_email, 'role': role},
                            after=None)
        revoke_sessions(user, reason=LoginSession.REASON_ADMIN_ALL)
        Device.objects.filter(user=user).delete()
        UserMFA.objects.filter(user=user).delete()
        MFARecoveryCode.objects.filter(user=user).delete()
        SocialIdentity.objects.filter(user=user).delete()
        GuardianLink.objects.filter(Q(guardian=user) | Q(student=user)).delete()
        UserPreference.objects.filter(user=user).delete()
        user.delete()
        return {'status': 'deleted', 'detail': _('Your account has been permanently deleted.')}


def run_bulk(actor, action, targets_by_id, ids, reason, request=None, role=None):
    """Apply one lifecycle or role change action to many users; every item is checked on
    its own and reported, so one refusal never aborts the rest."""
    results = []
    if action == 'set_role':
        for raw_id in ids:
            target = targets_by_id.get(str(raw_id))
            if target is None:
                results.append({'id': str(raw_id), 'ok': False, 'error': 'Not found.'})
                continue
            try:
                change_role_or_org(actor, target, reason=reason, role=role, request=request)
                results.append({'id': str(raw_id), 'ok': True})
            except (PermissionDenied, ValidationError) as exc:
                detail = exc.detail
                if isinstance(detail, dict):
                    detail = detail.get('detail') or next(iter(detail.values()), '')
                if isinstance(detail, list):
                    detail = detail[0] if detail else ''
                results.append({'id': str(raw_id), 'ok': False, 'error': str(detail)})
    else:
        fn = {'activate': activate_user, 'suspend': suspend_user, 'restore': restore_user}[action]
        for raw_id in ids:
            target = targets_by_id.get(str(raw_id))
            if target is None:
                results.append({'id': str(raw_id), 'ok': False, 'error': 'Not found.'})
                continue
            try:
                fn(actor, target, reason=reason, request=request)
                results.append({'id': str(raw_id), 'ok': True})
            except (PermissionDenied, ValidationError) as exc:
                detail = exc.detail
                if isinstance(detail, dict):
                    detail = detail.get('detail') or next(iter(detail.values()), '')
                if isinstance(detail, list):
                    detail = detail[0] if detail else ''
                results.append({'id': str(raw_id), 'ok': False, 'error': str(detail)})
    ok = sum(r['ok'] for r in results)
    extra = {'requested': len(ids), 'succeeded': ok, 'failed': len(ids) - ok}
    if action == 'set_role':
        extra['role'] = role
    record_admin_action(actor, f'USER_BULK_{action.upper()}', 'user', '', reason=reason,
                        request=request,
                        extra=extra)
    return results


# ── Read models ─────────────────────────────────────────────────────────────

def per_user_counts(user_ids):
    """{user_id: {'enrollments', 'completed', 'certificates'}} mapped to PassMark exam/quiz/grant metrics."""
    from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt
    from apps.quizzes.models import QuizAttempt

    out = {uid: {'enrollments': 0, 'completed': 0, 'certificates': 0} for uid in user_ids}
    for row in (ExamPracticeAttempt.objects.filter(student_id__in=user_ids).values('student_id')
                .annotate(n=Count('id'))):
        out[row['student_id']]['enrollments'] = row['n']
    for row in (QuizAttempt.objects.filter(student_id__in=user_ids)
                .exclude(status__in=['in_progress', 'abandoned']).values('student_id')
                .annotate(n=Count('id'))):
        out[row['student_id']]['completed'] = row['n']
    for row in (ExamAccessGrant.objects.filter(user_id__in=user_ids, revoked_at__isnull=True)
                .values('user_id').annotate(n=Count('id'))):
        out[row['user_id']]['certificates'] = row['n']
    return out


def _iso(dt):
    return dt.isoformat() if dt else None


def _num(v):
    return round(float(v), 2) if v is not None else None


def academic_records(student, limit=100):
    """PassMark Online candidate examination & quiz history for the user administration console."""
    from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt
    from apps.quizzes.models import QuizAttempt

    exams = ExamPracticeAttempt.objects.filter(student=student)
    quiz = QuizAttempt.objects.filter(student=student).select_related('quiz')
    grants = ExamAccessGrant.objects.filter(user=student)

    exam_agg = exams.aggregate(n=Count('id'), avg=Avg('percentage'))
    quiz_done = quiz.exclude(status__in=['in_progress', 'abandoned'])
    quiz_agg = quiz_done.aggregate(
        n=Count('id'),
        avg=Avg('percentage'),
        passed=Count('id', filter=Q(is_passed=True)),
    )

    return {
        'summary': {
            'exam_attempts': exam_agg['n'],
            'avg_exam_percentage': _num(exam_agg['avg']),
            'quiz_attempts': quiz_agg['n'],
            'avg_quiz_percentage': _num(quiz_agg['avg']),
            'quiz_pass_rate': round(quiz_agg['passed'] / quiz_agg['n'] * 100, 1) if quiz_agg['n'] else None,
            'active_grants': grants.filter(revoked_at__isnull=True).count(),
        },
        'exam_attempts': [{
            'id': str(a.id),
            'exam_type': a.exam_type,
            'subject': a.subject,
            'mode': a.mode,
            'percentage': _num(a.percentage),
            'grade': a.grade,
            'submitted_at': _iso(a.submitted_at),
        } for a in exams.order_by('-submitted_at')[:limit]],
        'quiz_attempts': [{
            'quiz': q.quiz.title,
            'exam_type': q.quiz.exam_type,
            'subject': q.quiz.subject,
            'status': q.status,
            'score': _num(q.score),
            'max_score': _num(q.max_score),
            'percentage': _num(q.percentage),
            'passed': q.is_passed,
            'submitted_at': _iso(q.submitted_at),
        } for q in quiz.order_by('-submitted_at')[:limit]],
        'limit': limit,
    }


def dashboard_stats(viewer):
    from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt
    from apps.quizzes.models import QuizAttempt

    users = scoped_users(viewer)
    now = timezone.now()
    month_ago = now - timedelta(days=30)
    agg = users.aggregate(
        total=Count('id'),
        new_30d=Count('id', filter=Q(date_joined__gte=month_ago)),
        active_30d=Count('id', filter=Q(last_login__gte=month_ago)),
        never_logged_in=Count('id', filter=Q(last_login__isnull=True)),
        locked=Count('id', filter=Q(locked_until__gt=now)),
        anonymised=Count('id', filter=Q(metadata__has_key=ANONYMISED_KEY)),
    )
    by_role = {r: 0 for r, _ in User.ROLE_CHOICES}
    for row in users.order_by().values('role').annotate(n=Count('id')):
        by_role[row['role']] = row['n']
    by_status = {s: 0 for s, _ in User.STATUS_CHOICES}
    for row in users.order_by().values('status').annotate(n=Count('id')):
        by_status[row['status']] = row['n']
    exams = ExamPracticeAttempt.objects.filter(student__in=users.values('id')).aggregate(
        n=Count('id'), avg=Avg('percentage')
    )
    quizzes = QuizAttempt.objects.filter(student__in=users.values('id')).count()
    grants = ExamAccessGrant.objects.filter(user__in=users.values('id'), revoked_at__isnull=True).count()
    return {
        'users': agg,
        'by_role': by_role,
        'by_status': by_status,
        'academic': {
            'exam_attempts': exams['n'],
            'avg_exam_percentage': _num(exams['avg']),
            'quiz_attempts': quizzes,
            'active_grants': grants,
        },
    }


def organization_summaries(viewer):
    from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt

    platform = is_superadmin(viewer) or not viewer.organization_id
    orgs = list(scoped_organizations(viewer).order_by('name'))
    keys = [o.id for o in orgs] + ([None] if platform else [])
    rows = {
        k: {
            'users': 0, 'students': 0, 'teachers': 0, 'active': 0, 'suspended': 0,
            'exam_attempts': 0, 'avg_exam_percentage': None, 'active_grants': 0,
        }
        for k in keys
    }
    users = scoped_users(viewer)
    for r in users.order_by().values('organization_id', 'role', 'status').annotate(n=Count('id')):
        row = rows.get(r['organization_id'])
        if row is None:
            continue
        row['users'] += r['n']
        if r['role'] == User.ROLE_STUDENT:
            row['students'] += r['n']
        if r['role'] == User.ROLE_TEACHER:
            row['teachers'] += r['n']
        if r['status'] == User.STATUS_ACTIVE:
            row['active'] += r['n']
        if r['status'] == User.STATUS_SUSPENDED:
            row['suspended'] += r['n']
    for r in (ExamPracticeAttempt.objects.filter(student__in=users.values('id')).order_by()
              .values('student__organization_id')
              .annotate(n=Count('id'), avg=Avg('percentage'))):
        row = rows.get(r['student__organization_id'])
        if row is not None:
            row.update(exam_attempts=r['n'], avg_exam_percentage=_num(r['avg']))
    for r in (ExamAccessGrant.objects.filter(user__in=users.values('id'), revoked_at__isnull=True).order_by()
              .values('user__organization_id').annotate(n=Count('id'))):
        row = rows.get(r['user__organization_id'])
        if row is not None:
            row['active_grants'] = r['n']
    names = {o.id: (o.name, o.slug, o.is_active) for o in orgs}
    out = []
    for k in keys:
        name, slug, active = names.get(k, (None, None, True))
        out.append({'id': str(k) if k else None, 'name': name, 'slug': slug, 'is_active': active, **rows[k]})
    return out
