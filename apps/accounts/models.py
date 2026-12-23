"""
Custom User Model with Role-Based Access Control
PassMark Online - Accounts App
"""
import os
import uuid
from datetime import timedelta
from io import BytesIO

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.core.files.base import ContentFile
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .levels import CLASS_LEVEL_CHOICES
from django.core.validators import RegexValidator, MinValueValidator, MaxValueValidator

from apps.accounts.storage import private_account_storage

from .managers import UserManager

# Avatars are only ever shown small (16-24px in nav, 64px on the profile page),
# so we downscale uploads to this max edge and re-encode as JPEG. A full-res
# upload was being served on every authenticated page (top LCP/network cost).
AVATAR_MAX_EDGE = 256
AVATAR_JPEG_QUALITY = 82


def resize_avatar_file(image_field):
    """Resize an ImageField's pending file in place to a small JPEG thumbnail.

    Mutates the field (reassigns its file via ``.save(..., save=False)``) but does
    NOT persist the model. Returns True if it replaced the file, False if it left
    the field untouched (no avatar, or the image could not be read).
    """
    from PIL import Image, ImageOps  # local import: Pillow is only needed here

    if not image_field:
        return False
    try:
        image_field.open()
        img = Image.open(image_field)
        img = ImageOps.exif_transpose(img)  # honour camera orientation
        if img.mode != 'RGB':
            img = img.convert('RGB')
        img.thumbnail((AVATAR_MAX_EDGE, AVATAR_MAX_EDGE), Image.LANCZOS)
        buf = BytesIO()
        img.save(buf, format='JPEG', quality=AVATAR_JPEG_QUALITY, optimize=True)
    except Exception:
        # Corrupt/unsupported upload — leave the original in place rather than crash.
        return False
    buf.seek(0)
    base = os.path.splitext(os.path.basename(image_field.name))[0]
    image_field.save(f'{base}.jpg', ContentFile(buf.read()), save=False)
    return True


class User(AbstractBaseUser, PermissionsMixin):
    """
    Custom User model with role-based access control.
    Supports offline sync with device tracking.
    """

    # Role Choices
    ROLE_GUEST = 'guest'
    ROLE_STUDENT = 'student'
    ROLE_PARENT = 'parent'
    ROLE_AUDITOR = 'auditor'
    ROLE_SALES = 'sales'
    ROLE_TEACHER = 'teacher'
    ROLE_EXAM_REVIEWER = 'exam_reviewer'
    ROLE_ADMIN = 'admin'
    ROLE_SUPERADMIN = 'superadmin'

    ROLE_CHOICES = [
        (ROLE_GUEST, _('Guest')),
        (ROLE_STUDENT, _('Student')),
        (ROLE_PARENT, _('Parent')),
        (ROLE_AUDITOR, _('Auditor')),
        (ROLE_SALES, _('Sales')),
        (ROLE_TEACHER, _('Teacher')),
        (ROLE_EXAM_REVIEWER, _('Exam Reviewer')),
        (ROLE_ADMIN, _('Admin')),
        (ROLE_SUPERADMIN, _('Super Admin')),
    ]

    # Status Choices
    STATUS_PENDING = 'pending'
    STATUS_ACTIVE = 'active'
    STATUS_SUSPENDED = 'suspended'
    STATUS_INACTIVE = 'inactive'

    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending')),
        (STATUS_ACTIVE, _('Active')),
        (STATUS_SUSPENDED, _('Suspended')),
        (STATUS_INACTIVE, _('Inactive')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(_('email address'), unique=True)
    # Sign-in name for children without an email (see pin_accounts.py).
    username = models.CharField(max_length=30, unique=True, null=True, blank=True)
    pin_login = models.BooleanField(default=False)
    # When a teacher first placed this PIN child in a class (add, accept, roster,
    # promote). Null = still waiting (pin_gate). Kept when class rows are deleted.
    pin_accepted_at = models.DateTimeField(null=True, blank=True)

    # Personal Info
    first_name = models.CharField(_('first name'), max_length=150)
    last_name = models.CharField(_('last name'), max_length=150)
    certificate_name = models.CharField(
        _('certificate full name'), max_length=150, blank=True,
        help_text=_('Official full name for certificates (e.g. Fenty James Conteh).')
    )
    phone = models.CharField(
        _('phone number'), 
        max_length=20, 
        blank=True,
        validators=[RegexValidator(r'^\+?[0-9\s\-\(\)]+$', _('Enter a valid phone number.'))]
    )
    avatar = models.ImageField(_('avatar'), upload_to='avatars/', blank=True, null=True)
    bio = models.TextField(_('bio'), blank=True)
    address = models.TextField(_('address'), blank=True)

    # Age and class level (apps/accounts/levels.py): decide which national exam
    # papers and level-restricted quizzes a student is offered. A school roster
    # placement (curriculum.ClassArmStudent) overrides class_level.
    date_of_birth = models.DateField(_('date of birth'), null=True, blank=True)
    class_level = models.CharField(_('class level'), max_length=8, blank=True,
                                   choices=CLASS_LEVEL_CHOICES)

    # Identity Verification
    national_id_number = models.CharField(
        _('national ID / passport number'), max_length=100, blank=True
    )
    # Private storage (outside MEDIA_ROOT, which nginx serves to anyone);
    # leaves only through IdDocumentView (owner or view_sensitive admin).
    id_document = models.FileField(
        _('ID document'), upload_to='id_documents/', blank=True, null=True,
        storage=private_account_storage,
        help_text=_('Upload National ID, passport, or ID card (PDF or image).')
    )
    # Set only by a reviewer (apps/registrations/admissions) after checking
    # evidence -- never from a request body.
    identity_verified_at = models.DateTimeField(null=True, blank=True)
    identity_verified_by = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    # Contact (apps/accounts/phone.py normalises to E.164). "Provided" and
    # "verified" are separate: *_verified_at is set only by an SMS code check.
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    guardian_phone = models.CharField(_('parent/guardian phone'), max_length=20, blank=True)
    guardian_phone_verified_at = models.DateTimeField(null=True, blank=True)
    guardian_relationship = models.CharField(_('parent/guardian relationship'), max_length=30, blank=True)
    CONTACT_SELF = 'self'
    CONTACT_GUARDIAN = 'guardian'
    CONTACT_NONE = 'none'
    CONTACT_CHOICES = [
        (CONTACT_SELF, _('My own phone')),
        (CONTACT_GUARDIAN, _('My parent/guardian\'s phone')),
        (CONTACT_NONE, _('No phone (contact through my school)')),
    ]
    preferred_contact = models.CharField(max_length=10, choices=CONTACT_CHOICES, blank=True)
    # SMS consent for non-essential messages (a code the user asked for is sent regardless).
    sms_notifications = models.BooleanField(default=False)

    # Role & Status
    role = models.CharField(_('role'), max_length=20, choices=ROLE_CHOICES, default=ROLE_STUDENT)
    status = models.CharField(_('status'), max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)

    # Organization
    organization = models.ForeignKey(
        'Organization', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='members'
    )

    # Security
    is_staff = models.BooleanField(_('staff status'), default=False)
    is_active = models.BooleanField(_('active'), default=True)
    is_superuser = models.BooleanField(_('superuser status'), default=False)

    # Login Security
    failed_login_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)

    # Timestamps
    date_joined = models.DateTimeField(_('date joined'), default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    # Offline Sync
    last_sync_at = models.DateTimeField(null=True, blank=True)
    sync_token = models.CharField(max_length=255, blank=True)

    # Preferences
    language = models.CharField(max_length=10, default='en')
    timezone = models.CharField(max_length=50, default='Africa/Freetown')
    email_notifications = models.BooleanField(default=True)
    push_notifications = models.BooleanField(default=True)

    # Metadata
    metadata = models.JSONField(default=dict, blank=True)

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'last_name']

    class Meta:
        db_table = 'users'
        ordering = ['-date_joined']
        verbose_name = _('user')
        verbose_name_plural = _('users')
        indexes = [
            models.Index(fields=['email']),
            models.Index(fields=['role']),
            models.Index(fields=['status']),
            models.Index(fields=['organization']),
        ]
        # Grantable capabilities for the user-administration console
        # (apps/accounts/user_admin.py). Superadmins hold all of them by role;
        # auditors/admins get view+export by default and the rest only when
        # granted through Django's user_permissions / groups.
        permissions = [
            ('useradmin_view', 'Can view the user administration console'),
            ('useradmin_view_sensitive', 'Can view identity documents and contact details'),
            ('useradmin_export', 'Can export user data and academic reports'),
            ('useradmin_edit', 'Can edit users\' personal information'),
            ('useradmin_lifecycle', 'Can activate, suspend, restore and reset passwords'),
            ('sessionadmin_revoke', 'Can revoke sign-in sessions and deactivate devices'),
        ]

    def __str__(self):
        return f"{self.get_full_name()} ({self.email})"

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def get_certificate_name(self):
        return (self.certificate_name or '').strip() or self.get_full_name() or self.display_identifier

    def get_short_name(self):
        return self.first_name

    @property
    def display_identifier(self):
        """What screens and exports show to identify the account: a PIN child's
        username (their email is the unusable `<username>@pin.invalid`
        placeholder), everyone else's email."""
        if self.pin_login and self.username:
            return self.username
        return self.email

    def save(self, *args, **kwargs):
        # Downscale a freshly uploaded avatar before it is written to storage.
        # ``_committed`` is False only for a newly assigned, not-yet-saved file,
        # so this runs once per upload and never re-processes the stored thumbnail.
        if self.avatar and not self.avatar._committed:
            update_fields = kwargs.get('update_fields')
            if resize_avatar_file(self.avatar) and update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'avatar'}
        super().save(*args, **kwargs)

    @property
    def is_locked(self):
        if self.locked_until and self.locked_until > timezone.now():
            return True
        return False

    def lock_account(self, minutes=30):
        self.locked_until = timezone.now() + timedelta(minutes=minutes)
        self.save(update_fields=['locked_until'])

    def unlock_account(self):
        self.failed_login_attempts = 0
        self.locked_until = None
        self.save(update_fields=['failed_login_attempts', 'locked_until'])

    def record_failed_login(self):
        # Atomic: parallel wrong guesses must each count (no stale read-modify-write).
        type(self).objects.filter(pk=self.pk).update(
            failed_login_attempts=models.F('failed_login_attempts') + 1)
        self.refresh_from_db(fields=['failed_login_attempts', 'locked_until'])
        if self.failed_login_attempts >= 5:
            self.lock_account(15 if self.pin_login else 30)

    @property
    def role_hierarchy_level(self):
        hierarchy = {
            self.ROLE_GUEST: 0,
            self.ROLE_STUDENT: 1,
            self.ROLE_PARENT: 2,
            self.ROLE_AUDITOR: 2,
            self.ROLE_SALES: 2,
            self.ROLE_TEACHER: 3,
            self.ROLE_EXAM_REVIEWER: 3,
            self.ROLE_ADMIN: 4,
            self.ROLE_SUPERADMIN: 5,
        }
        return hierarchy.get(self.role, 0)

    def has_role_or_above(self, role):
        target_level = {
            self.ROLE_GUEST: 0,
            self.ROLE_STUDENT: 1,
            self.ROLE_PARENT: 2,
            self.ROLE_AUDITOR: 2,
            self.ROLE_SALES: 2,
            self.ROLE_TEACHER: 3,
            self.ROLE_EXAM_REVIEWER: 3,
            self.ROLE_ADMIN: 4,
            self.ROLE_SUPERADMIN: 5,
        }.get(role, 0)
        return self.role_hierarchy_level >= target_level

    def has_institutional_permission(self, permission_codename, org=None, campus=None, class_arm=None):
        from apps.accounts.institutional_permissions import has_institutional_permission
        return has_institutional_permission(self, permission_codename, org=org, campus=campus, class_arm=class_arm)

    def get_primary_campus(self):
        membership = self.campus_memberships.filter(is_active=True, is_primary=True).select_related('campus').first()
        if membership:
            return membership.campus
        fallback = self.campus_memberships.filter(is_active=True).select_related('campus').first()
        return fallback.campus if fallback else None

    def get_dashboard_stats(self):
        """Return aggregated PassMark Online exam & quiz stats for the user's dashboard."""
        from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt
        from apps.quizzes.models import QuizAttempt

        exam_attempts = ExamPracticeAttempt.objects.filter(student=self).count()
        total_quizzes = QuizAttempt.objects.filter(student=self).count()
        avg_exam = ExamPracticeAttempt.objects.filter(student=self).aggregate(
            avg=models.Avg('percentage')
        )['avg'] or 0
        avg_quiz = QuizAttempt.objects.filter(
            student=self, percentage__isnull=False
        ).aggregate(avg=models.Avg('percentage'))['avg'] or 0
        active_grants = ExamAccessGrant.objects.filter(user=self, revoked_at__isnull=True).count()

        return {
            'exam_attempts': exam_attempts,
            'total_quizzes': total_quizzes,
            'average_exam_score': round(float(avg_exam), 2),
            'average_score': round(float(avg_quiz or avg_exam), 2),
            'active_grants': active_grants,
        }


class Organization(models.Model):
    """Multi-tenant organization support."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to='org_logos/', blank=True, null=True)

    # Contact
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    country = models.CharField(max_length=100, default='Sierra Leone')
    city = models.CharField(max_length=100, blank=True)

    # Registration profile (apps/registrations). Organisations created before
    # institution registration existed keep blank values.
    TYPE_CHOICES = [
        ('primary', _('Primary school')),
        ('secondary', _('Secondary school')),
        ('university', _('University / college')),
        ('vocational', _('Technical / vocational institute')),
        ('ngo', _('NGO / training provider')),
        ('government', _('Government body')),
        ('other', _('Other')),
        # A teacher's personal workspace (apps/curriculum/workspace.py)
        ('independent', _('Independent teacher')),
    ]
    TYPE_INDEPENDENT = 'independent'
    # What an institution may register as (never a personal workspace)
    APPLICATION_TYPE_CHOICES = [c for c in TYPE_CHOICES if c[0] != 'independent']
    institution_type = models.CharField(max_length=20, choices=TYPE_CHOICES, blank=True)
    district = models.CharField(max_length=100, blank=True)
    # Short public code teachers use to find their institution (not a secret).
    code = models.CharField(max_length=12, unique=True, null=True, blank=True)
    website = models.URLField(blank=True)

    # Settings
    max_users = models.PositiveIntegerField(default=1000)
    max_storage_gb = models.PositiveIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    # Soft deletion & Retention
    is_deleted = models.BooleanField(default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True, default=None)
    retention_until = models.DateTimeField(null=True, blank=True, default=None)

    # School Group / Trust Federation
    organization_group = models.ForeignKey(
        'OrganizationGroup',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='member_institutions'
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organizations'
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def days_until_purge(self):
        if not self.retention_until:
            return None
        diff = (self.retention_until - timezone.now()).total_seconds()
        return max(0, int(diff // 86400))

    def soft_delete(self, retention_days=30):
        """Soft delete institution with a retention period before permanent purge."""
        now = timezone.now()
        self.is_deleted = True
        self.is_active = False
        self.deleted_at = now
        self.retention_until = now + timedelta(days=retention_days)
        self.save(update_fields=['is_deleted', 'is_active', 'deleted_at', 'retention_until', 'updated_at'])

    def restore(self):
        """Restore a soft-deleted institution from recycle bin."""
        self.is_deleted = False
        self.is_active = True
        self.deleted_at = None
        self.retention_until = None
        self.save(update_fields=['is_deleted', 'is_active', 'deleted_at', 'retention_until', 'updated_at'])

    # Roles that gain platform-wide reach when their organisation becomes NULL
    # (permissions.is_platform_staff: an admin with no organisation is platform
    # staff; an org-less auditor reads every institution).
    _ORG_LESS_ESCALATING_ROLES = ('admin', 'auditor')

    def hard_delete(self):
        """Permanently delete the institution and everything that cascades from it."""
        from django.db import transaction

        with transaction.atomic():
            staff = list(User.objects.filter(
                organization=self, role__in=self._ORG_LESS_ESCALATING_ROLES))
            User.objects.filter(pk__in=[u.pk for u in staff]).update(
                role=User.ROLE_GUEST, status=User.STATUS_SUSPENDED)
            result = self.delete()

        from .sessions import revoke_all_for_user
        for user in staff:
            revoke_all_for_user(None, user, reason=LoginSession.REASON_SUSPEND, audit=False)
        return result

    @property
    def id_card_config(self):
        return self.id_card_configs.filter(card_type="student").first()

    @property
    def staff_id_card_config(self):
        return self.id_card_configs.filter(card_type="staff").first()


class Group(models.Model):
    """Class/study group management."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)

    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name='groups'
    )
    teacher = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name='teaching_groups'
    )

    max_students = models.PositiveIntegerField(default=50)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'groups'
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class GroupMember(models.Model):
    """Group membership tracking."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='group_memberships')
    joined_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'group_members'
        unique_together = ['group', 'user']

    def __str__(self):
        return f"{self.user} in {self.group}"


class Device(models.Model):
    """Track and manage registered devices for offline sync."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='devices')

    device_id = models.CharField(max_length=255)
    device_name = models.CharField(max_length=255, blank=True)
    device_type = models.CharField(max_length=50, blank=True)  # mobile, tablet, desktop
    platform = models.CharField(max_length=50, blank=True)  # android, ios, web, desktop

    # Sync
    last_sync_at = models.DateTimeField(null=True, blank=True)
    sync_token = models.CharField(max_length=255, blank=True)

    # Security
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    # Sign-in device (apps.accounts.sessions): HMAC of the browser's random
    # `al-device-id`, never the raw value. Blank for offline-sync-only rows.
    fingerprint_hash = models.CharField(max_length=64, blank=True, db_index=True)
    is_trusted = models.BooleanField(default=True)
    first_seen_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivated_by = models.ForeignKey(
        'User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    deactivate_reason = models.CharField(max_length=500, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'devices'
        ordering = ['-last_sync_at']
        unique_together = ['user', 'device_id']

    def __str__(self):
        return f"{self.device_name or self.device_id} ({self.user})"


class LoginSession(models.Model):
    """One sign-in. Its id is the `sid` claim in that sign-in's JWTs, so
    ending the row ends the tokens (apps.accounts.sessions)."""
    STATUS_ACTIVE = 'active'
    STATUS_REVOKED = 'revoked'
    STATUS_EXPIRED = 'expired'
    STATUS_LOGGED_OUT = 'logged_out'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, _('Active')),
        (STATUS_REVOKED, _('Revoked')),
        (STATUS_EXPIRED, _('Expired')),
        (STATUS_LOGGED_OUT, _('Signed out')),
    ]
    REASON_ADMIN = 'admin'
    REASON_ADMIN_ALL = 'admin_all'
    REASON_DEVICE = 'device_deactivated'
    REASON_LIMIT = 'concurrent_limit'
    REASON_LOGOUT = 'user_logout'
    REASON_OTHER_DEVICES = 'user_other_devices'
    REASON_PASSWORD = 'password_change'
    REASON_SUSPEND = 'suspend'
    REASON_TOKEN_REUSE = 'refresh_reuse'
    REASON_CHOICES = [
        (REASON_ADMIN, _('Revoked by an administrator')),
        (REASON_ADMIN_ALL, _('Signed out everywhere by an administrator')),
        (REASON_DEVICE, _('Device deactivated')),
        (REASON_LIMIT, _('Too many active sessions')),
        (REASON_LOGOUT, _('Signed out')),
        (REASON_OTHER_DEVICES, _('Signed out from another device')),
        (REASON_PASSWORD, _('Password changed')),
        (REASON_SUSPEND, _('Account suspended')),
        (REASON_TOKEN_REUSE, _('Signed out: a stale sign-in token was reused')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='login_sessions')
    device = models.ForeignKey(Device, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='login_sessions')
    user_agent = models.CharField(max_length=500, blank=True)
    browser = models.CharField(max_length=40, blank=True)
    os = models.CharField(max_length=40, blank=True)
    device_type = models.CharField(max_length=20, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    geo_country = models.CharField(max_length=2, blank=True)
    geo_city = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_activity_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    revoke_reason = models.CharField(max_length=30, choices=REASON_CHOICES, blank=True)
    revoke_note = models.CharField(max_length=500, blank=True)
    is_new_device = models.BooleanField(default=False)
    mfa_used = models.BooleanField(default=False)
    # Server-only: jtis of this session's refresh tokens, so a revoke blacklists
    # exactly those. Never serialise.
    refresh_jtis = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = 'login_sessions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['ip_address']),
            # session_reports rule 3 (first sign-in from a country): per-row
            # EXISTS on (user, geo_country, created_at <) for earlier sessions.
            models.Index(fields=['user', 'geo_country', 'created_at']),
        ]

    def __str__(self):
        return f'{self.user} · {self.browser or "?"} · {self.status}'


class LoginAttemptImmutable(Exception):
    """Raised on any attempt to edit or delete a LoginAttempt row."""


class LoginAttemptQuerySet(models.QuerySet):
    """Rows are insert-only: no bulk edits. Queryset delete stays available
    because the retention purge (sessions.purge_old_records) uses it."""
    def update(self, **kwargs):
        raise LoginAttemptImmutable('Login attempts are insert-only.')

    def bulk_update(self, objs, fields, batch_size=None):
        raise LoginAttemptImmutable('Login attempts are insert-only.')


class LoginAttempt(models.Model):
    """Insert-only record of one sign-in attempt. The typed email is kept
    only as an HMAC so unknown addresses are not stored as PII. The retention
    purge (sessions.purge_old_records) is the only bulk deletion."""
    REASON_BAD_CREDENTIALS = 'bad_credentials'
    REASON_LOCKED = 'locked'
    REASON_INACTIVE = 'inactive'
    REASON_MFA_FAILED = 'mfa_failed'
    REASON_CHOICES = [
        (REASON_BAD_CREDENTIALS, _('Wrong email or password')),
        (REASON_LOCKED, _('Account locked')),
        (REASON_INACTIVE, _('Account inactive')),
        (REASON_MFA_FAILED, _('Wrong verification code')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='login_attempts')
    email_hash = models.CharField(max_length=64, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True)
    success = models.BooleanField()
    failure_reason = models.CharField(max_length=20, choices=REASON_CHOICES, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = LoginAttemptQuerySet.as_manager()

    class Meta:
        db_table = 'login_attempts'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['ip_address', 'created_at'])]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise LoginAttemptImmutable('Login attempts are insert-only.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LoginAttemptImmutable('Login attempts are insert-only.')


class AuditLogImmutable(Exception):
    """Raised on any attempt to change or remove a written audit row."""


class AuditLogQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AuditLogImmutable('Audit log rows are append-only.')

    def delete(self):
        raise AuditLogImmutable('Audit log rows are append-only.')


class AuditLog(models.Model):
    """Append-only audit trail for API requests and administrative actions.

    Rows can be inserted but never updated or deleted through the ORM.
    Sensitive admin actions (apps/accounts/audit_chain.py) are additionally
    HMAC hash-chained via chain_seq/prev_hash/integrity_hash so a modified or
    removed row is detectable; per-request middleware rows are not chained.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    action = models.CharField(max_length=50)  # CREATE, READ, UPDATE, DELETE, LOGIN, etc.
    resource_type = models.CharField(max_length=100)
    resource_id = models.CharField(max_length=255, blank=True)

    # Request details
    method = models.CharField(max_length=10, blank=True)
    path = models.CharField(max_length=500, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)

    # Response
    status_code = models.PositiveIntegerField(null=True, blank=True)
    response_time_ms = models.PositiveIntegerField(null=True, blank=True)

    # Data
    request_data = models.JSONField(default=dict, blank=True)
    response_data = models.JSONField(default=dict, blank=True)

    # default= rather than auto_now_add so the timestamp is known before the
    # insert and can be covered by integrity_hash.
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    # Tamper-evidence chain (admin actions only; blank on middleware rows).
    chain_seq = models.PositiveBigIntegerField(null=True, blank=True, unique=True, editable=False)
    prev_hash = models.CharField(max_length=64, blank=True, editable=False)
    integrity_hash = models.CharField(max_length=64, blank=True, editable=False)

    objects = AuditLogQuerySet.as_manager()

    class Meta:
        db_table = 'audit_logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['action', '-created_at']),
            models.Index(fields=['resource_type', '-created_at']),
            models.Index(fields=['ip_address', '-created_at']),
        ]

    def __str__(self):
        return f"{self.action} by {self.user} at {self.created_at}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AuditLogImmutable('Audit log rows are append-only.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AuditLogImmutable('Audit log rows are append-only.')


class GuardianLink(models.Model):
    """Consent-based link between a parent/guardian and a student.

    A guardian requests the link by the child's email; the student (or an admin)
    approves it. Once approved, the guardian gets read-only visibility into that
    child's learning data via the parent dashboard.
    """

    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'

    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending')),
        (STATUS_APPROVED, _('Approved')),
        (STATUS_REJECTED, _('Rejected')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    guardian = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='guardian_links',
        help_text=_('The parent/guardian account.'),
    )
    # NULL for a request whose details matched no student: it is kept (and
    # shown to the guardian exactly like a matched one) so the response never
    # reveals whether a student exists. Only rows with a student can be approved.
    student = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='student_guardians',
        null=True, blank=True,
        help_text=_('The child/student account.'),
    )
    relationship = models.CharField(max_length=50, blank=True, default='parent')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)

    requested_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='guardian_requests_made',
    )
    approved_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='guardian_requests_approved',
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    # How the guardian identified the child, and evidence for the reviewer.
    # A match is never approval by itself (apps/registrations/guardians.py).
    METHOD_EMAIL = 'email'
    METHOD_STUDENT_NUMBER = 'student_number'
    METHOD_PHONE = 'phone'
    METHOD_CHOICES = [
        (METHOD_EMAIL, _('Student email')),
        (METHOD_STUDENT_NUMBER, _('School-issued student number')),
        (METHOD_PHONE, _('Phone number')),
    ]
    match_method = models.CharField(max_length=20, choices=METHOD_CHOICES, default=METHOD_EMAIL)
    # True when the guardian's verified phone equals the student's verified guardian phone.
    phone_match = models.BooleanField(default=False)
    decision_reason = models.CharField(max_length=500, blank=True)
    # What the guardian typed, masked ("j•••@school.sl"), and an HMAC of it
    # to de-duplicate repeats -- the identifier itself is never stored.
    requested_hint = models.CharField(max_length=120, blank=True)
    identifier_digest = models.CharField(max_length=64, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'guardian_links'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['guardian', 'student'], name='uniq_guardian_student'),
        ]
        indexes = [
            models.Index(fields=['guardian', 'status']),
            models.Index(fields=['student', 'status']),
        ]

    def __str__(self):
        return f"{self.guardian} → {self.student} ({self.status})"

    def approve(self, by_user):
        self.status = self.STATUS_APPROVED
        self.approved_by = by_user
        self.approved_at = timezone.now()
        self.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])

    def reject(self, by_user):
        self.status = self.STATUS_REJECTED
        self.approved_by = by_user
        self.save(update_fields=['status', 'approved_by', 'updated_at'])


class UserMFA(models.Model):
    """Per-user TOTP multi-factor state. Secret is Fernet-encrypted at rest."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mfa'
    )
    is_enabled = models.BooleanField(default=False)
    secret_enc = models.BinaryField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    last_used_step = models.BigIntegerField(default=0)
    failure_count = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_mfa'
        verbose_name = _('user MFA')
        verbose_name_plural = _('user MFA')

    def __str__(self):
        return f"MFA<{self.user_id} enabled={self.is_enabled}>"

    @property
    def is_locked(self):
        return bool(self.locked_until and self.locked_until > timezone.now())


class SocialIdentity(models.Model):
    """A Google or Apple account that may sign in to this account.
    `subject` is the provider's permanent ID for the person; `email` is only
    what the provider reported when the link was made."""
    PROVIDER_CHOICES = [('google', 'Google'), ('apple', 'Apple')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='social_identities'
    )
    provider = models.CharField(max_length=10, choices=PROVIDER_CHOICES)
    subject = models.CharField(max_length=255)
    email = models.EmailField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'social_identities'
        ordering = ['provider']
        constraints = [
            models.UniqueConstraint(fields=['provider', 'subject'], name='social_identity_subject_uniq'),
            models.UniqueConstraint(fields=['user', 'provider'], name='social_identity_user_uniq'),
        ]

    def __str__(self):
        return f"SocialIdentity<{self.provider} {self.user_id}>"


class MFARecoveryCode(models.Model):
    """Single-use recovery code. Stored as sha256 hash only; shown once at generation."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mfa_recovery_codes'
    )
    code_hash = models.CharField(max_length=64)
    batch_id = models.UUIDField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mfa_recovery_codes'
        indexes = [models.Index(fields=['user', 'used_at'])]

    def __str__(self):
        return f"RecoveryCode<{self.user_id} used={bool(self.used_at)}>"


ALLOWED_FONT_SIZES = [12, 14, 16, 18, 20, 22, 24, 28]


class UserPreference(models.Model):
    """Per-user display/accessibility preferences (font size, width, reading modes)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='preferences'
    )
    font_size = models.PositiveSmallIntegerField(default=16)
    width_mode = models.CharField(
        max_length=20,
        choices=[('standard', 'Standard'), ('wide', 'Wide')],
        default='standard',
    )
    high_readability = models.BooleanField(default=False)
    reading_assistance = models.BooleanField(default=False)
    senior_friendly = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_preferences'
        verbose_name = _('user preference')
        verbose_name_plural = _('user preferences')

    def __str__(self):
        return f"UserPreference<{self.user_id} font={self.font_size} width={self.width_mode}>"
# ── Digital Student ID Card & Verification (id.md) ──────────────────────────
import secrets as _secrets

# Crockford-style base32 without ambiguous letters (no I, L, O, U)
_REFERENCE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_REFERENCE_BODY_LEN = 8
_REFERENCE_PREFIX = "SL-VER-"


def generate_verification_reference() -> str:
    """Generates a random `SL-VER-XXXXXXXX` reference string."""
    body = "".join(_secrets.choice(_REFERENCE_ALPHABET) for _ in range(_REFERENCE_BODY_LEN))
    return f"{_REFERENCE_PREFIX}{body}"


def _generate_share_token() -> str:
    """Generates a 10-character revocable token for QR codes and short links."""
    return "".join(_secrets.choice(_REFERENCE_ALPHABET) for _ in range(10))


class VerificationStatus(models.TextChoices):
    PENDING = "PENDING", _("Pending")
    VERIFIED = "VERIFIED", _("Verified")
    REJECTED = "REJECTED", _("Rejected")
    EXPIRED = "EXPIRED", _("Expired")
    SUSPENDED = "SUSPENDED", _("Suspended")


class VerificationSource(models.TextChoices):
    REGISTRAR_APPROVAL = "REGISTRAR_APPROVAL", _("Registrar approval")
    INSTITUTION_API = "INSTITUTION_API", _("Institution API")
    INSTITUTION_CSV = "INSTITUTION_CSV", _("Institution-approved CSV")
    GOVVERIFY = "GOVVERIFY", _("GovVerify")


class StudentVerification(models.Model):
    """Academic student verification record for the Digital Student ID Card."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="student_verifications",
    )
    status = models.CharField(
        max_length=16,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    verification_reference = models.CharField(
        max_length=32,
        unique=True,
        editable=False,
        default=generate_verification_reference,
    )
    source = models.CharField(
        max_length=32,
        choices=VerificationSource.choices,
        default=VerificationSource.REGISTRAR_APPROVAL,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "student_verifications"
        ordering = ["-requested_at"]

    def __str__(self):
        return f"{self.verification_reference} ({self.student_id} - {self.status})"

    @property
    def institution(self):
        return self.student.organization


class VerificationShareToken(models.Model):
    """
    A revocable handle minted for QR codes and public verification links (/v/<token>/).
    Revoking it invalidates a printed/digital QR code without altering the underlying
    StudentVerification record.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    verification = models.ForeignKey(
        StudentVerification,
        on_delete=models.CASCADE,
        related_name="share_tokens",
    )
    token = models.CharField(max_length=16, unique=True, default=_generate_share_token, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    include_name = models.BooleanField(
        default=False,
        help_text=_("Student opt-in: reveal the student's full name in the shared result."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "verification_share_tokens"
        ordering = ["-created_at"]

    def __str__(self):
        return f"ShareToken<{self.token} valid={self.is_valid}>"

    @property
    def is_valid(self) -> bool:
        if self.revoked_at is not None:
            return False
        if self.expires_at is not None and timezone.now() >= self.expires_at:
            return False
        return self.verification.status == VerificationStatus.VERIFIED


_ID_CARD_HEX_COLOR_VALIDATOR = RegexValidator(
    r"^#[0-9a-fA-F]{6}$", _("Enter a valid 6-digit hex color such as #047857.")
)


class IdCardTemplateConfig(models.Model):
    """
    Template & policy configuration for the Digital Student ID Card.
    - `organization=None`: Platform-wide default configuration (managed by Superadmin).
    - `organization=<Organization>`: School-specific configuration (managed by that
      school's Admin or by Superadmin).
    """

    THEME_EMERALD = "emerald"
    THEME_ROYAL = "royal"
    THEME_CRIMSON = "crimson"
    THEME_GOLD = "gold"
    THEME_PURPLE = "purple"
    THEME_CUSTOM = "custom"

    THEME_CHOICES = [
        (THEME_EMERALD, _("Civic Emerald (Default)")),
        (THEME_ROYAL, _("Royal Academic Blue")),
        (THEME_CRIMSON, _("Academy Crimson")),
        (THEME_GOLD, _("Heritage Gold & Slate")),
        (THEME_PURPLE, _("Regal Violet")),
        (THEME_CUSTOM, _("Custom Brand Colors")),
    ]

    WATERMARK_POS_CENTER = "center"
    WATERMARK_POS_RIGHT = "right"

    WATERMARK_POSITION_CHOICES = [
        (WATERMARK_POS_CENTER, _("Center")),
        (WATERMARK_POS_RIGHT, _("Right (Close Margin)")),
    ]

    WATERMARK_SOURCE_INSTITUTION = "institution"
    WATERMARK_SOURCE_CUSTOM = "custom"

    WATERMARK_SOURCE_CHOICES = [
        (WATERMARK_SOURCE_INSTITUTION, _("Organization / Institution Logo")),
        (WATERMARK_SOURCE_CUSTOM, _("Custom Uploaded Image")),
    ]

    CARD_TYPE_STUDENT = "student"
    CARD_TYPE_STAFF = "staff"

    CARD_TYPE_CHOICES = [
        (CARD_TYPE_STUDENT, _("Student Digital ID Card")),
        (CARD_TYPE_STAFF, _("Official / Staff Digital ID Card")),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    card_type = models.CharField(
        max_length=16,
        choices=CARD_TYPE_CHOICES,
        default=CARD_TYPE_STUDENT,
        db_index=True,
        help_text=_("Card type: student or official/staff configuration."),
    )
    organization = models.ForeignKey(
        Organization,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="id_card_configs",
        help_text=_("Null for the platform-wide default configuration; otherwise the school."),
    )

    # ── Issuance & Policy Settings ──
    is_enabled = models.BooleanField(
        default=True,
        help_text=_("Enable Digital Student ID cards for eligible academic students in this scope."),
    )
    id_prefix = models.CharField(
        max_length=16,
        default="SL",
        help_text=_("Prefix used in the student reference code, e.g. SL-NU-STU001."),
    )
    validity_years = models.PositiveSmallIntegerField(
        default=4,
        help_text=_("Number of years from enrollment year that the card remains valid (1–10)."),
    )
    validity_month_label = models.CharField(
        max_length=12,
        default="DEC",
        help_text=_("Expiry month label shown on the card, e.g. DEC or JUN."),
    )
    require_approval_for_verified = models.BooleanField(
        default=False,
        help_text=_(
            "When enabled, students show as VERIFIED only after explicit registrar approval or identity verification."
        ),
    )
    default_include_name_on_qr = models.BooleanField(
        default=True,
        help_text=_("Reveal the student's full name on public QR scans by default."),
    )
    allow_student_token_rotation = models.BooleanField(
        default=True,
        help_text=_("Allow students to rotate their own QR link and toggle name disclosure."),
    )

    # ── Theme & Visual Styling ──
    theme_preset = models.CharField(
        max_length=20,
        choices=THEME_CHOICES,
        default=THEME_EMERALD,
    )
    primary_color = models.CharField(
        max_length=7,
        default="#047857",
        validators=[_ID_CARD_HEX_COLOR_VALIDATOR],
    )
    secondary_color = models.CharField(
        max_length=7,
        default="#0f172a",
        validators=[_ID_CARD_HEX_COLOR_VALIDATOR],
    )
    accent_color = models.CharField(
        max_length=7,
        default="#10b981",
        validators=[_ID_CARD_HEX_COLOR_VALIDATOR],
    )
    card_logo = models.ImageField(
        upload_to="id_card_logos/",
        blank=True,
        null=True,
        help_text=_("Optional custom crest/emblem image for the ID card header."),
    )
    crest_text = models.CharField(
        max_length=8,
        default="SL",
        help_text=_("Short crest monogram used when no logo image is displayed."),
    )
    show_institution_logo = models.BooleanField(default=True)
    show_national_tricolor = models.BooleanField(default=True)
    show_guilloche = models.BooleanField(default=True)
    show_hologram_seal = models.BooleanField(default=True)

    # ── Optional Background Watermark ──
    show_watermark = models.BooleanField(
        default=False,
        help_text=_("Display an optional background watermark image on the ID card."),
    )
    watermark_source = models.CharField(
        max_length=20,
        choices=WATERMARK_SOURCE_CHOICES,
        default=WATERMARK_SOURCE_INSTITUTION,
        help_text=_(
            "Source for the watermark image: Organization / Institution logo, or custom image."
        ),
    )
    watermark_image = models.ImageField(
        upload_to="id_card_watermarks/",
        blank=True,
        null=True,
        help_text=_(
            "Optional custom background watermark image. Used when watermark source is set to custom."
        ),
    )
    watermark_position = models.CharField(
        max_length=16,
        choices=WATERMARK_POSITION_CHOICES,
        default=WATERMARK_POS_RIGHT,
        help_text=_("Position of the background watermark image: center or right (close margin)."),
    )
    watermark_opacity = models.PositiveSmallIntegerField(
        default=12,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text=_("Watermark opacity percentage (1–100%)."),
    )

    # ── Front Face Text & Field Visibility ──
    header_kicker = models.CharField(
        max_length=80,
        default="REPUBLIC OF SIERRA LEONE • ACADEMIC ID",
    )
    card_title = models.CharField(
        max_length=80,
        default="STUDENT IDENTITY CARD",
    )
    institution_subtitle = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text=_("Optional display name override for the institution on the card header."),
    )
    photo_badge_text = models.CharField(
        max_length=32,
        default="MTHE AUTHENTIC",
    )
    show_nsid = models.BooleanField(default=True)
    show_level = models.BooleanField(default=True)
    show_program = models.BooleanField(default=True)
    show_department = models.BooleanField(default=True)

    # ── Back Face Text, Contacts & Signatory ──
    back_header_text = models.CharField(
        max_length=80,
        default="PASSMARK • ACADEMIC VERIFICATION CREDENTIAL",
    )
    back_badge_text = models.CharField(
        max_length=60,
        default="Instant Cryptographic Verification",
    )
    back_instructions = models.CharField(
        max_length=240,
        default="Scan this QR code with any smartphone camera to verify live academic student status on the PassMark Registry.",
    )
    conditions_line_1 = models.CharField(
        max_length=120,
        default="This card remains the property of the issuing institution.",
    )
    conditions_line_2 = models.CharField(
        max_length=120,
        default="Valid for identification, academic facilities, and transit.",
    )
    conditions_line_3 = models.CharField(
        max_length=120,
        default="Loss or theft must be reported to the Registrar promptly.",
    )
    property_notice = models.CharField(
        max_length=180,
        default="Property of the issuing school & PassMark Online. Not valid for professional-only course enrollments.",
    )
    registry_authority_label = models.CharField(
        max_length=60,
        default="MTHE REGISTRY",
    )
    contact_email = models.EmailField(blank=True, default="")
    contact_phone = models.CharField(max_length=40, blank=True, default="")
    authorized_signatory_name = models.CharField(max_length=100, blank=True, default="")
    authorized_signatory_title = models.CharField(
        max_length=100, blank=True, default="Registrar"
    )
    show_barcode = models.BooleanField(default=True)

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "id_card_template_configs"
        ordering = ["card_type", "organization__name"]
        verbose_name = _("ID card template configuration")
        verbose_name_plural = _("ID card template configurations")
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "card_type"],
                condition=models.Q(organization__isnull=False),
                name="unique_org_card_type_id_config",
            ),
            models.UniqueConstraint(
                fields=["card_type"],
                condition=models.Q(organization__isnull=True),
                name="unique_platform_card_type_id_config",
            ),
        ]

    def __str__(self):
        scope_label = self.organization.name if self.organization else "Platform Default"
        return f"IdCardTemplateConfig<{self.card_type}: {scope_label}>"


# ==============================================================================
# Multi-Campus and School-Group Management (Stage 2)
# ==============================================================================

class OrganizationGroup(models.Model):
    """Parent organization managing multiple independent institutions/schools."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    code = models.CharField(max_length=20, unique=True, null=True, blank=True)
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to='org_group_logos/', blank=True, null=True)
    website = models.URLField(blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    headquarters_address = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            from django.utils.text import slugify
            base_slug = slugify(self.name) or 'group'
            slug = base_slug
            counter = 1
            while OrganizationGroup.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    class Meta:
        db_table = 'organization_groups'
        ordering = ['name']
        verbose_name = _('organization group')
        verbose_name_plural = _('organization groups')

    def __str__(self):
        return self.name


class OrganizationGroupMembership(models.Model):
    """Centralized governance: Group-level administrators and coordinators."""
    ROLE_GROUP_ADMIN = 'group_admin'
    ROLE_GROUP_AUDITOR = 'group_auditor'
    ROLE_GROUP_COORDINATOR = 'group_coordinator'
    ROLE_CHOICES = [
        (ROLE_GROUP_ADMIN, _('Group Administrator')),
        (ROLE_GROUP_AUDITOR, _('Group Auditor / Inspector')),
        (ROLE_GROUP_COORDINATOR, _('Academic Coordinator')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group = models.ForeignKey(OrganizationGroup, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='group_supervisions')
    role = models.CharField(max_length=30, choices=ROLE_CHOICES, default=ROLE_GROUP_ADMIN)
    can_view_financials = models.BooleanField(
        default=False,
        help_text=_("A group administrator must not automatically access sensitive institutional financials without explicit grant.")
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'organization_group_memberships'
        unique_together = ['group', 'user']

    def __str__(self):
        return f"{self.user} ({self.get_role_display()}) @ {self.group}"


class Campus(models.Model):
    """Individual campus or branch under an institution."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='campuses')
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=20, blank=True)
    slug = models.SlugField()
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    logo = models.ImageField(upload_to='campus_logos/', blank=True, null=True)
    campus_head = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='headed_campuses'
    )
    is_main = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'campuses'
        ordering = ['organization__name', 'name']
        unique_together = ['organization', 'slug']
        verbose_name = _('campus')
        verbose_name_plural = _('campuses')

    def __str__(self):
        return f"{self.name} ({self.organization.name})"


class CampusMembership(models.Model):
    """Scoped membership of teachers, students, and staff to a specific campus."""
    ROLE_ADMIN = 'campus_admin'
    ROLE_TEACHER = 'teacher'
    ROLE_STUDENT = 'student'
    ROLE_STAFF = 'staff'
    ROLE_CHOICES = [
        (ROLE_ADMIN, _('Campus Administrator')),
        (ROLE_TEACHER, _('Teacher / Instructor')),
        (ROLE_STUDENT, _('Student')),
        (ROLE_STAFF, _('Support Staff')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campus = models.ForeignKey(Campus, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='campus_memberships')
    role_in_campus = models.CharField(max_length=30, choices=ROLE_CHOICES, default=ROLE_STUDENT)
    is_primary = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'campus_memberships'
        unique_together = ['campus', 'user']

    def __str__(self):
        return f"{self.user} ({self.role_in_campus}) @ {self.campus.name}"


class CampusTransfer(models.Model):
    """Formal audit trail for student transfers between campuses."""
    STATUS_PENDING = 'pending'
    STATUS_SOURCE_APPROVED = 'source_approved'
    STATUS_DEST_APPROVED = 'dest_approved'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_COMPLETED = 'completed'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Transfer Requested')),
        (STATUS_SOURCE_APPROVED, _('Source Campus Review Approved')),
        (STATUS_DEST_APPROVED, _('Destination Campus Review Approved')),
        (STATUS_APPROVED, _('Institutional Approval Granted')),
        (STATUS_REJECTED, _('Transfer Rejected')),
        (STATUS_COMPLETED, _('Transfer Completed')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='campus_transfers')
    source_campus = models.ForeignKey(Campus, on_delete=models.CASCADE, related_name='outbound_transfers')
    destination_campus = models.ForeignKey(Campus, on_delete=models.CASCADE, related_name='inbound_transfers')
    effective_date = models.DateField(default=timezone.localdate)
    reason = models.TextField()
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default=STATUS_PENDING)
    requested_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='transfers_requested')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='transfers_approved')
    approval_notes = models.TextField(blank=True)
    decision_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'campus_transfers'
        ordering = ['-created_at']

    def __str__(self):
        return f"Transfer of {self.student}: {self.source_campus.name} -> {self.destination_campus.name} ({self.status})"


# ==============================================================================
# Advanced Institutional Role and Permission Management (Stage 3)
# ==============================================================================

class PermissionGroup(models.Model):
    """Reusable categories of institutional granular permissions."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'permission_groups'
        ordering = ['name']

    def __str__(self):
        return self.name


class InstitutionalRole(models.Model):
    """Custom institution roles (Principal, Bursar, Registrar, HOD, etc.)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, null=True, blank=True, related_name='institutional_roles',
        help_text=_("Null denotes a global system role template.")
    )
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=50)
    description = models.TextField(blank=True)
    is_system_template = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'institutional_roles'
        ordering = ['name']
        unique_together = ['organization', 'code']

    def __str__(self):
        org_prefix = self.organization.name if self.organization else "Template"
        return f"{self.name} [{org_prefix}]"


class RolePermission(models.Model):
    """Granular permission grant associated with an institutional role."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role = models.ForeignKey(InstitutionalRole, on_delete=models.CASCADE, related_name='permissions')
    permission_codename = models.CharField(max_length=100, db_index=True)
    permission_group = models.ForeignKey(
        PermissionGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='role_permissions'
    )

    class Meta:
        db_table = 'role_permissions'
        unique_together = ['role', 'permission_codename']

    def __str__(self):
        return f"{self.role.name} -> {self.permission_codename}"


class UserRoleAssignment(models.Model):
    """Attribute-Based (ABAC) and Role-Based (RBAC) scoped assignment of roles to users."""
    SCOPE_INSTITUTION = 'institution'
    SCOPE_CAMPUS = 'campus'
    SCOPE_DEPARTMENT = 'department'
    SCOPE_CLASS_ARM = 'class_arm'
    SCOPE_CHOICES = [
        (SCOPE_INSTITUTION, _('Entire Institution')),
        (SCOPE_CAMPUS, _('Specific Campus')),
        (SCOPE_DEPARTMENT, _('Specific Department')),
        (SCOPE_CLASS_ARM, _('Specific Class Arm')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='institutional_role_assignments')
    role = models.ForeignKey(InstitutionalRole, on_delete=models.CASCADE, related_name='user_assignments')
    scope_type = models.CharField(max_length=20, choices=SCOPE_CHOICES, default=SCOPE_INSTITUTION)
    scope_id = models.UUIDField(null=True, blank=True, help_text=_("UUID of Campus, Department, or ClassArm when scoped."))
    effective_start = models.DateTimeField(null=True, blank=True)
    effective_end = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'user_role_assignments'
        ordering = ['-created_at']

    def is_valid_now(self):
        if not self.is_active or not self.role.is_active:
            return False
        now = timezone.now()
        if self.effective_start and now < self.effective_start:
            return False
        if self.effective_end and now > self.effective_end:
            return False
        return True


class TemporaryPermission(models.Model):
    """Direct time-bounded permission assignment with mandatory justification and automatic expiration."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='temporary_permissions')
    permission_codename = models.CharField(max_length=100)
    scope_type = models.CharField(max_length=20, choices=UserRoleAssignment.SCOPE_CHOICES, default=UserRoleAssignment.SCOPE_INSTITUTION)
    scope_id = models.UUIDField(null=True, blank=True)
    justification = models.TextField()
    granted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='+')
    starts_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    is_revoked = models.BooleanField(default=False)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'temporary_permissions'
        ordering = ['-created_at']

    def is_valid_now(self):
        if self.is_revoked:
            return False
        now = timezone.now()
        return self.starts_at <= now <= self.expires_at


class PermissionEscalationRequest(models.Model):
    """Controlled escalation workflow where users request temporary elevated permissions."""
    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_EXPIRED = 'expired'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending Review')),
        (STATUS_APPROVED, _('Approved')),
        (STATUS_REJECTED, _('Rejected')),
        (STATUS_EXPIRED, _('Expired')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='escalation_requests')
    requested_role = models.ForeignKey(InstitutionalRole, on_delete=models.SET_NULL, null=True, blank=True)
    requested_permission = models.CharField(max_length=100, blank=True)
    scope_type = models.CharField(max_length=20, choices=UserRoleAssignment.SCOPE_CHOICES, default=UserRoleAssignment.SCOPE_INSTITUTION)
    scope_id = models.UUIDField(null=True, blank=True)
    duration_hours = models.PositiveIntegerField(default=24)
    justification = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    reviewed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    review_notes = models.TextField(blank=True)
    decision_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'permission_escalation_requests'
        ordering = ['-created_at']


class RolePermissionDenial(models.Model):
    """Explicit permission denial taking precedence over inherited grants."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='explicit_permission_denials')
    permission_codename = models.CharField(max_length=100, db_index=True)
    scope_type = models.CharField(max_length=20, choices=UserRoleAssignment.SCOPE_CHOICES, default=UserRoleAssignment.SCOPE_INSTITUTION)
    scope_id = models.UUIDField(null=True, blank=True)
    reason = models.TextField(blank=True)
    denied_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'role_permission_denials'


# ==============================================================================
# Parent & Guardian Portal Models (Stage 7)
# ==============================================================================

class ParentAbsenceExplanation(models.Model):
    """Parent-submitted absence note and medical evidence for review by school attendance staff."""
    STATUS_SUBMITTED = 'submitted'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_SUBMITTED, _('Submitted for Review')),
        (STATUS_APPROVED, _('Approved / Excused')),
        (STATUS_REJECTED, _('Rejected')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    guardian = models.ForeignKey(User, on_delete=models.CASCADE, related_name='submitted_absence_explanations')
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='absence_explanations')
    date_from = models.DateField()
    date_to = models.DateField()
    reason = models.TextField()
    attachment = models.FileField(upload_to='absence_evidence/', blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_SUBMITTED)
    reviewed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    review_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'parent_absence_explanations'
        ordering = ['-created_at']


class ParentTransferRequest(models.Model):
    """Parent-initiated request for student campus transfer or institution relocation."""
    STATUS_PENDING = 'pending'
    STATUS_UNDER_REVIEW = 'under_review'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_COMPLETED = 'completed'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending Initial Review')),
        (STATUS_UNDER_REVIEW, _('Under Administrative Review')),
        (STATUS_APPROVED, _('Transfer Approved')),
        (STATUS_REJECTED, _('Transfer Rejected')),
        (STATUS_COMPLETED, _('Transfer Completed')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    guardian = models.ForeignKey(User, on_delete=models.CASCADE, related_name='initiated_transfer_requests')
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='parent_transfer_requests')
    source_campus = models.ForeignKey(Campus, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    target_institution = models.ForeignKey(Organization, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    target_campus = models.ForeignKey(Campus, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    target_class_level = models.CharField(max_length=20, blank=True)
    reason = models.TextField()
    supporting_document = models.FileField(upload_to='transfer_requests/', blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    reviewed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    review_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'parent_transfer_requests'
        ordering = ['-created_at']


class AcademicConsultation(models.Model):
    """Parent/Guardian consultation request with a course teacher or class educator."""
    STATUS_PENDING = 'pending'
    STATUS_CONFIRMED = 'confirmed'
    STATUS_COMPLETED = 'completed'
    STATUS_DECLINED = 'declined'
    STATUS_CHOICES = [
        (STATUS_PENDING, _('Pending Confirmation')),
        (STATUS_CONFIRMED, _('Confirmed / Scheduled')),
        (STATUS_COMPLETED, _('Completed')),
        (STATUS_DECLINED, _('Declined / Rescheduled')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    guardian = models.ForeignKey(User, on_delete=models.CASCADE, related_name='booked_consultations')
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='academic_consultations')
    teacher = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_consultations')
    preferred_date = models.DateField()
    preferred_time_window = models.CharField(max_length=50, default="After School (15:00 - 17:00)")
    mode = models.CharField(max_length=50, default="In-platform Secure Chat")
    topic = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    teacher_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'academic_consultations'
        ordering = ['-created_at']



