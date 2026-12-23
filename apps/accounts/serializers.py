"""
User Serializers for PassMark Online
8+ serializer classes
"""
from rest_framework import serializers
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from .models import (
    User, Organization, Group, GroupMember, Device, GuardianLink, AuditLog, UserPreference,
    OrganizationGroup, OrganizationGroupMembership, Campus, CampusMembership, CampusTransfer,
    InstitutionalRole, RolePermission, UserRoleAssignment, TemporaryPermission,
    PermissionEscalationRequest, ParentAbsenceExplanation, ParentTransferRequest,
    AcademicConsultation
)
from .phone import normalize_phone
from apps.core.policies import acceptance_metadata


def _phone_field(value):
    try:
        return normalize_phone(value)
    except ValidationError as e:
        raise serializers.ValidationError(list(e.messages))


class ContactFieldsMixin:
    """Phone + guardian contact fields shared by registration and profile
    updates. Changing a number clears its verified mark: verification is of
    a specific number (apps/registrations/phone_verification.py)."""

    def validate_phone(self, value):
        return _phone_field(value)

    def validate_guardian_phone(self, value):
        return _phone_field(value)

    def validate_contact(self, attrs):
        pref = attrs.get('preferred_contact')
        phone = attrs.get('phone', getattr(self.instance, 'phone', ''))
        g_phone = attrs.get('guardian_phone', getattr(self.instance, 'guardian_phone', ''))
        if pref == User.CONTACT_SELF and not phone:
            raise serializers.ValidationError({'preferred_contact': 'Add your phone number first.'})
        if pref == User.CONTACT_GUARDIAN and not g_phone:
            raise serializers.ValidationError(
                {'preferred_contact': 'Add the phone number of your parent or guardian first.'})
        if g_phone and phone and g_phone == phone:
            raise serializers.ValidationError({'guardian_phone': 'Enter a different number from your own.'})
        return attrs

    @staticmethod
    def clear_changed_verification(instance, validated_data):
        if 'phone' in validated_data and validated_data['phone'] != instance.phone:
            instance.phone_verified_at = None
        if 'guardian_phone' in validated_data and validated_data['guardian_phone'] != instance.guardian_phone:
            instance.guardian_phone_verified_at = None


class UserSerializer(serializers.ModelSerializer):
    """Base user serializer."""
    full_name = serializers.CharField(source='get_full_name', read_only=True)
    role_display = serializers.CharField(source='get_role_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True, default=None)
    id_document = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'email', 'username', 'pin_login', 'first_name', 'last_name', 'full_name',
            'certificate_name',
            'phone', 'avatar', 'bio', 'address',
            'national_id_number', 'id_document',
            'role', 'role_display',
            'status', 'status_display', 'organization', 'organization_name',
            'language', 'timezone', 'date_joined', 'updated_at',
            'last_sync_at', 'metadata',
            'guardian_phone', 'guardian_relationship', 'preferred_contact', 'sms_notifications',
            'phone_verified', 'guardian_phone_verified', 'identity_verified',
            'date_of_birth', 'class_level', 'age', 'level',
        ]
        read_only_fields = ['id', 'username', 'pin_login', 'date_joined', 'updated_at', 'last_sync_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if 'email' in data:  # output only; profile updates use UserUpdateSerializer (no email)
            data['email'] = instance.display_identifier
        return data

    age = serializers.SerializerMethodField()
    level = serializers.SerializerMethodField()

    def get_age(self, obj):
        from .levels import age_on
        return age_on(obj.date_of_birth)

    def get_level(self, obj):
        """The level actually used for exams/quizzes and where it came from."""
        from .levels import effective_level
        lv = effective_level(obj)
        return {'code': lv['code'], 'label': lv['label'], 'source': lv['source'],
                'restricted': lv['restricted']}

    phone_verified = serializers.SerializerMethodField()
    guardian_phone_verified = serializers.SerializerMethodField()
    identity_verified = serializers.SerializerMethodField()

    def get_phone_verified(self, obj):
        return bool(obj.phone and obj.phone_verified_at)

    def get_guardian_phone_verified(self, obj):
        return bool(obj.guardian_phone and obj.guardian_phone_verified_at)

    def get_identity_verified(self, obj):
        return obj.identity_verified_at is not None

    def get_id_document(self, obj):
        """The document is in private storage: point at the checked view."""
        if not obj.id_document:
            return None
        from django.urls import reverse
        return reverse('user-id-document', kwargs={'pk': obj.pk})


class RegisterSerializer(ContactFieldsMixin, serializers.Serializer):
    """Public registration — no password_confirm required.

    `intent` says what the person is registering for. Students, parents and
    guests get that role at once. 'teacher' and 'institution' get a *guest*
    account: teacher rights come only from an approved RegistrationRequest,
    institution-admin rights only from an approved InstitutionApplication
    (apps/registrations). `role` is still accepted for older clients and is
    still clamped to student/parent/guest.
    """
    INTENTS = ('student', 'parent', 'teacher', 'institution')
    email      = serializers.EmailField(required=True)
    password   = serializers.CharField(write_only=True, required=True, min_length=8, max_length=128)
    first_name = serializers.CharField(required=True, max_length=150)
    last_name  = serializers.CharField(required=True, max_length=150)
    role       = serializers.CharField(required=False, default='student')
    intent     = serializers.ChoiceField(choices=INTENTS, required=False)
    phone      = serializers.CharField(required=False, allow_blank=True, max_length=30)
    guardian_phone = serializers.CharField(required=False, allow_blank=True, max_length=30)
    guardian_relationship = serializers.ChoiceField(
        choices=['mother', 'father', 'guardian', 'grandparent', 'sibling', 'other'],
        required=False, allow_blank=True)
    preferred_contact = serializers.ChoiceField(choices=User.CONTACT_CHOICES, required=False, allow_blank=True)
    sms_notifications = serializers.BooleanField(required=False, default=False)
    accept_terms = serializers.BooleanField(required=True)

    def validate(self, attrs):
        return self.validate_contact(attrs)

    def validate_accept_terms(self, value):
        if not value:
            raise serializers.ValidationError(_('Please agree to the Terms of Use and Privacy Policy to continue.'))
        return value

    def validate_email(self, value):
        value = (value or '').strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate_password(self, value):
        try:
            validate_password(value)
        except ValidationError as e:
            raise serializers.ValidationError(list(e.messages))
        return value

    def validate_role(self, value):
        allowed = ['student', 'parent', 'guest']
        if value not in allowed:
            return 'student'
        return value

    def create(self, validated_data):
        password = validated_data.pop('password')
        intent = validated_data.get('intent')
        if intent in ('teacher', 'institution'):
            role = 'guest'
        elif intent in ('student', 'parent'):
            role = intent
        else:
            role = validated_data.get('role', 'student')
        user = User(
            email=validated_data['email'],
            first_name=(validated_data.get('first_name') or '').strip(),
            last_name=(validated_data.get('last_name') or '').strip(),
            role=role,
            status='active',
            is_active=True,
            phone=validated_data.get('phone', ''),
            guardian_phone=validated_data.get('guardian_phone', ''),
            guardian_relationship=validated_data.get('guardian_relationship', ''),
            preferred_contact=validated_data.get('preferred_contact', ''),
            sms_notifications=validated_data.get('sms_notifications', False),
            metadata={**({'registration_intent': intent} if intent else {}), **acceptance_metadata()},
        )
        user.set_password(password)
        user.save()
        return user


class UserCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating users."""
    password = serializers.CharField(write_only=True, required=True, min_length=8, max_length=128)
    password_confirm = serializers.CharField(write_only=True, required=True, max_length=128)

    class Meta:
        model = User
        fields = [
            'email', 'password', 'password_confirm',
            'first_name', 'last_name', 'phone',
            'role', 'organization',
        ]

    def validate(self, attrs):
        if attrs['password'] != attrs.pop('password_confirm'):
            raise serializers.ValidationError({"password": "Passwords do not match."})
        try:
            validate_password(attrs['password'])
        except ValidationError as e:
            raise serializers.ValidationError({"password": list(e.messages)})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop('password')
        user = User.objects.create(**validated_data)
        user.set_password(password)
        user.save()
        return user


class UserUpdateSerializer(ContactFieldsMixin, serializers.ModelSerializer):
    """Serializer for updating user profile."""
    class Meta:
        model = User
        fields = [
            'first_name', 'last_name', 'certificate_name', 'phone',
            'avatar', 'bio', 'address',
            'national_id_number', 'id_document',
            'language', 'timezone',
            'email_notifications', 'push_notifications',
            'guardian_phone', 'guardian_relationship', 'preferred_contact', 'sms_notifications',
            'date_of_birth', 'class_level',
        ]

    def validate(self, attrs):
        return self.validate_contact(attrs)

    def validate_date_of_birth(self, value):
        from .levels import MAX_AGE, MIN_AGE, age_on
        if value is None:
            return value
        age = age_on(value)
        if age is None or age < MIN_AGE or age > MAX_AGE:
            raise serializers.ValidationError(
                _('Enter a real date of birth (age %(min)s to %(max)s).') % {'min': MIN_AGE, 'max': MAX_AGE})
        return value

    def update(self, instance, validated_data):
        self.clear_changed_verification(instance, validated_data)
        return super().update(instance, validated_data)

    def validate_id_document(self, value):
        """ID upload must be a PDF or an image, max 10 MB."""
        if not value:
            return value
        max_bytes = 10 * 1024 * 1024
        if value.size > max_bytes:
            raise serializers.ValidationError("File too large (max 10 MB).")
        content_type = getattr(value, 'content_type', '') or ''
        name = (getattr(value, 'name', '') or '').lower()
        allowed_exts = ('.pdf', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.bmp')
        is_pdf = content_type == 'application/pdf'
        is_image = content_type.startswith('image/')
        if not (is_pdf or is_image or name.endswith(allowed_exts)):
            raise serializers.ValidationError("Upload a PDF or an image file.")
        return value


class UserListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for user lists."""
    full_name = serializers.CharField(source='get_full_name', read_only=True)

    class Meta:
        model = User
        fields = ['id', 'email', 'full_name', 'role', 'status', 'avatar']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['email'] = instance.display_identifier
        return data


class ChangePasswordSerializer(serializers.Serializer):
    """Serializer for password change."""
    old_password = serializers.CharField(required=True, write_only=True, max_length=128)
    new_password = serializers.CharField(required=True, write_only=True, min_length=8, max_length=128)
    new_password_confirm = serializers.CharField(required=True, write_only=True, max_length=128)

    def validate(self, attrs):
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError({"new_password": "Passwords do not match."})
        try:
            validate_password(attrs['new_password'])
        except ValidationError as e:
            raise serializers.ValidationError({"new_password": list(e.messages)})
        return attrs

    def validate_old_password(self, value):
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError("Old password is incorrect.")
        return value


class DeleteAccountSerializer(serializers.Serializer):
    """Serializer for self-service account deletion confirmation."""
    password = serializers.CharField(required=False, allow_blank=True, write_only=True, max_length=128)
    confirm_username = serializers.CharField(required=False, allow_blank=True)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)


class BulkUserCreateSerializer(serializers.Serializer):
    """Serializer for bulk user creation."""
    users = serializers.ListField(
        child=serializers.DictField(),
        allow_empty=False,
        max_length=100
    )
    # Required: there is no shared fallback password. Admins hand this to the
    # class and students change it from Settings after the first sign-in.
    default_password = serializers.CharField(required=True, write_only=True, min_length=8, max_length=128)
    default_role = serializers.ChoiceField(
        choices=User.ROLE_CHOICES,
        required=False,
        default='student'
    )

    def validate_default_password(self, value):
        try:
            validate_password(value)
        except ValidationError as e:
            raise serializers.ValidationError(list(e.messages))
        return value

    def validate_users(self, value):
        if len(value) > 100:
            raise serializers.ValidationError("Cannot create more than 100 users at once.")
        return value


class OrganizationSerializer(serializers.ModelSerializer):
    """Organization serializer."""
    member_count = serializers.IntegerField(source='members.count', read_only=True)
    campuses_count = serializers.IntegerField(source='campuses.count', read_only=True)
    courses_count = serializers.IntegerField(source='courses.count', read_only=True)
    days_until_purge = serializers.IntegerField(read_only=True)

    class Meta:
        model = Organization
        fields = [
            'id', 'name', 'slug', 'code', 'description', 'logo',
            'institution_type', 'district', 'city', 'country', 'address',
            'email', 'phone', 'website',
            'max_users', 'max_storage_gb', 'is_active',
            'is_deleted', 'deleted_at', 'retention_until', 'days_until_purge',
            'member_count', 'campuses_count', 'courses_count',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'created_at', 'updated_at', 'member_count', 'campuses_count',
            'courses_count', 'is_deleted', 'deleted_at', 'retention_until', 'days_until_purge',
            # Changes only through the suspend/reinstate actions (audited + notified).
            'is_active',
        ]
        extra_kwargs = {
            'slug': {'required': False, 'allow_blank': True},
        }


class GroupSerializer(serializers.ModelSerializer):
    """Group/Class serializer."""
    teacher_name = serializers.CharField(source='teacher.get_full_name', read_only=True)
    member_count = serializers.IntegerField(source='memberships.count', read_only=True)

    class Meta:
        model = Group
        fields = [
            'id', 'name', 'slug', 'description',
            'organization', 'teacher', 'teacher_name',
            'max_students', 'member_count', 'is_active',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class GroupMemberSerializer(serializers.ModelSerializer):
    """Group membership serializer."""
    user_name = serializers.CharField(source='user.get_full_name', read_only=True)
    user_email = serializers.CharField(source='user.display_identifier', read_only=True)

    class Meta:
        model = GroupMember
        fields = ['id', 'group', 'user', 'user_name', 'user_email', 'joined_at', 'is_active']
        read_only_fields = ['id', 'joined_at']


class DeviceSerializer(serializers.ModelSerializer):
    """Device serializer for offline sync."""
    class Meta:
        model = Device
        fields = [
            'id', 'device_id', 'device_name', 'device_type',
            'platform', 'last_sync_at', 'sync_token',
            'is_active', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'last_sync_at']


class DashboardSerializer(serializers.Serializer):
    """PassMark Online dashboard stats (see User.get_dashboard_stats)."""
    exam_attempts = serializers.IntegerField()
    total_quizzes = serializers.IntegerField()
    average_exam_score = serializers.FloatField()
    average_score = serializers.FloatField()
    active_grants = serializers.IntegerField()
    recent_activities = serializers.ListField(child=serializers.DictField(), required=False)
    upcoming_deadlines = serializers.ListField(child=serializers.DictField(), required=False)
    notifications_count = serializers.IntegerField(required=False)


class GuardianLinkSerializer(serializers.ModelSerializer):
    """Read view of a guardian↔student link, with both party names."""
    guardian_name = serializers.CharField(source='guardian.get_full_name', read_only=True)
    guardian_email = serializers.EmailField(source='guardian.email', read_only=True)
    student_name = serializers.CharField(source='student.get_full_name', read_only=True)
    student_email = serializers.CharField(source='student.display_identifier', read_only=True)

    class Meta:
        model = GuardianLink
        fields = [
            'id', 'guardian', 'guardian_name', 'guardian_email',
            'student', 'student_name', 'student_email',
            'relationship', 'status', 'approved_at', 'created_at', 'requested_hint',
        ]
        read_only_fields = ['id', 'guardian', 'student', 'status', 'approved_at', 'created_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        viewer = getattr(request, 'user', None)
        # Until approved, the guardian sees only the masked identifier they
        # typed -- never whether (or which) student it matched.
        if (viewer is not None and viewer.id == instance.guardian_id
                and instance.status != GuardianLink.STATUS_APPROVED):
            data.update(student=None, student_name=instance.requested_hint, student_email='')
        return data


class GuardianLinkRequestSerializer(serializers.Serializer):
    """Input for a parent requesting a link by the child's email or phone."""
    student_email = serializers.EmailField(required=False, allow_blank=True, default='')
    student_phone = serializers.CharField(max_length=30, required=False, allow_blank=True, default='')
    relationship = serializers.CharField(max_length=50, required=False, default='parent')

    def validate(self, attrs):
        email = attrs.get('student_email', '').strip().lower()
        raw_phone = attrs.get('student_phone', '').strip()
        if bool(email) == bool(raw_phone):
            raise serializers.ValidationError(
                {'student_email': "Enter the student's email or phone number (one of them)."})
        if raw_phone:
            try:
                attrs['student_phone'] = normalize_phone(raw_phone)
            except ValidationError as e:
                raise serializers.ValidationError({'student_phone': list(e.messages)})
        attrs['student_email'] = email
        return attrs


class AuditLogSerializer(serializers.ModelSerializer):
    """Read-only audit-trail row for the auditor dashboard feed."""
    user_email = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = [
            'id', 'user', 'user_email', 'action', 'resource_type', 'resource_id',
            'method', 'path', 'ip_address', 'status_code', 'response_time_ms', 'created_at',
        ]
        read_only_fields = fields

    def get_user_email(self, obj):
        return obj.user.email if obj.user_id else None


class UserPreferenceSerializer(serializers.ModelSerializer):
    """Read/write for a user's own accessibility & display preferences."""
    class Meta:
        model = UserPreference
        fields = [
            'font_size', 'width_mode', 'high_readability',
            'reading_assistance', 'senior_friendly', 'updated_at',
        ]
        read_only_fields = ['updated_at']

    def validate_font_size(self, value):
        from apps.accounts.models import ALLOWED_FONT_SIZES
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        if value not in ALLOWED_FONT_SIZES:
            raise serializers.ValidationError('Font size must be one of the supported steps.')
        defaults = get_accessibility_defaults()
        if not (defaults['min_font_size'] <= value <= defaults['max_font_size']):
            raise serializers.ValidationError('Font size is outside the configured range.')
        return value


# ── Multi-Campus & Institutional Roles Serializers ────────────────────

class OrganizationGroupSerializer(serializers.ModelSerializer):
    institutions_count = serializers.SerializerMethodField()
    slug = serializers.SlugField(required=False)

    class Meta:
        model = OrganizationGroup
        fields = [
            'id', 'name', 'slug', 'code', 'description', 'logo', 'website',
            'email', 'phone', 'headquarters_address', 'is_active',
            'institutions_count', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def create(self, validated_data):
        if not validated_data.get('slug'):
            from django.utils.text import slugify
            base_slug = slugify(validated_data.get('name') or 'group')
            slug = base_slug
            counter = 1
            while OrganizationGroup.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            validated_data['slug'] = slug
        return super().create(validated_data)

    def get_institutions_count(self, obj):
        return obj.member_institutions.count() if hasattr(obj, 'member_institutions') else 0


class CampusSerializer(serializers.ModelSerializer):
    organization_name = serializers.ReadOnlyField(source='organization.name')
    campus_head_name = serializers.SerializerMethodField()

    class Meta:
        model = Campus
        fields = [
            'id', 'organization', 'organization_name', 'name', 'code', 'slug',
            'address', 'city', 'district', 'phone', 'email', 'logo',
            'campus_head', 'campus_head_name', 'is_main', 'is_active',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_campus_head_name(self, obj):
        return obj.campus_head.get_full_name() if obj.campus_head else None


class CampusMembershipSerializer(serializers.ModelSerializer):
    user_name = serializers.ReadOnlyField(source='user.get_full_name')
    user_email = serializers.ReadOnlyField(source='user.email')
    campus_name = serializers.ReadOnlyField(source='campus.name')

    class Meta:
        model = CampusMembership
        fields = [
            'id', 'campus', 'campus_name', 'user', 'user_name', 'user_email',
            'role_in_campus', 'is_primary', 'is_active', 'enrolled_at',
        ]
        read_only_fields = ['id', 'enrolled_at']


class CampusTransferSerializer(serializers.ModelSerializer):
    student_name = serializers.ReadOnlyField(source='student.get_full_name')
    source_campus_name = serializers.ReadOnlyField(source='source_campus.name')
    destination_campus_name = serializers.ReadOnlyField(source='destination_campus.name')
    requested_by_name = serializers.ReadOnlyField(source='requested_by.get_full_name')
    approved_by_name = serializers.ReadOnlyField(source='approved_by.get_full_name')

    class Meta:
        model = CampusTransfer
        fields = [
            'id', 'student', 'student_name', 'source_campus', 'source_campus_name',
            'destination_campus', 'destination_campus_name', 'effective_date',
            'reason', 'status', 'requested_by', 'requested_by_name',
            'approved_by', 'approved_by_name', 'approval_notes', 'decision_date',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'status', 'requested_by', 'approved_by', 'approval_notes',
                            'decision_date', 'created_at', 'updated_at']


class UserRefField(serializers.Field):
    """A person named by id or by e-mail address.

    The admin forms take an e-mail address; API clients send the id. Someone
    who is not platform staff can only name people of their own institution,
    so the field cannot be used to test whether an address exists elsewhere."""
    default_error_messages = {
        'not_found': _('No one with that e-mail address or ID at your institution.'),
    }

    def to_representation(self, value):
        return str(value.pk)

    def to_internal_value(self, data):
        import uuid
        from .institution_access import is_platform_staff
        ident = str(data or '').strip()
        people = User.objects.filter(is_active=True)
        request = self.context.get('request')
        actor = getattr(request, 'user', None)
        if actor is not None and not is_platform_staff(actor):
            people = people.filter(organization_id=getattr(actor, 'organization_id', None),
                                   organization_id__isnull=False)
        try:
            found = people.filter(pk=uuid.UUID(ident)).first()
        except ValueError:
            found = people.filter(email__iexact=ident).first() if ident else None
        if found is None:
            self.fail('not_found')
        return found


class _BlankScopeMixin:
    """The forms send an empty string for "whole institution": that is NULL.

    ``scope_label`` names the campus or class a grant is limited to (one query
    per distinct place per response, cached on the serializer context)."""

    def get_scope_label(self, obj):
        if not obj.scope_id:
            return None
        cache = self.context.setdefault('_scope_labels', {}) if isinstance(self.context, dict) else {}
        key = (obj.scope_type, str(obj.scope_id))
        if key not in cache:
            cache[key] = scope_place_label(obj.scope_type, obj.scope_id)
        return cache[key]

    def to_internal_value(self, data):
        if hasattr(data, 'get') and data.get('scope_id') == '':
            data = data.copy()
            data['scope_id'] = None
        return super().to_internal_value(data)


class InstitutionalRoleSerializer(serializers.ModelSerializer):
    permissions_list = serializers.SerializerMethodField()

    class Meta:
        model = InstitutionalRole
        fields = [
            'id', 'organization', 'name', 'code', 'description',
            'is_system_template', 'is_active', 'permissions_list',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'organization', 'is_system_template', 'created_at', 'updated_at']

    def get_permissions_list(self, obj):
        # .all() so a prefetch on the viewset is used instead of a query per role.
        return [p.permission_codename for p in obj.permissions.all()]


def scope_place_label(scope_type, scope_id):
    """'Main campus' / 'SS3 Science Cohort' for a grant's place, or None."""
    from .models import Campus, Group
    if scope_type == 'campus':
        row = Campus.objects.filter(pk=scope_id).only('name').first()
        return row.name if row else None
    if scope_type in ('class_arm', 'group'):
        row = Group.objects.filter(pk=scope_id).only('name').first()
        return row.name if row else None
    return None


class UserRoleAssignmentSerializer(_BlankScopeMixin, serializers.ModelSerializer):
    user = UserRefField()
    scope_label = serializers.SerializerMethodField()
    user_name = serializers.ReadOnlyField(source='user.get_full_name')
    user_email = serializers.ReadOnlyField(source='user.display_identifier')
    role_name = serializers.ReadOnlyField(source='role.name')

    class Meta:
        model = UserRoleAssignment
        fields = [
            'id', 'user', 'user_name', 'user_email', 'role', 'role_name',
            'scope_type', 'scope_id', 'scope_label', 'effective_start', 'effective_end',
            'assigned_by', 'is_active', 'created_at',
        ]
        read_only_fields = ['id', 'assigned_by', 'created_at']


class TemporaryPermissionSerializer(_BlankScopeMixin, serializers.ModelSerializer):
    user = UserRefField()
    scope_label = serializers.SerializerMethodField()
    user_name = serializers.ReadOnlyField(source='user.get_full_name')
    user_email = serializers.ReadOnlyField(source='user.display_identifier')
    granted_by_name = serializers.ReadOnlyField(source='granted_by.get_full_name')

    class Meta:
        model = TemporaryPermission
        fields = [
            'id', 'user', 'user_name', 'user_email', 'permission_codename',
            'scope_type', 'scope_id', 'scope_label', 'justification', 'granted_by',
            'granted_by_name', 'starts_at', 'expires_at', 'is_revoked',
            'revoked_at', 'created_at',
        ]
        read_only_fields = ['id', 'granted_by', 'is_revoked', 'revoked_at', 'created_at']


class PermissionEscalationRequestSerializer(_BlankScopeMixin, serializers.ModelSerializer):
    user_name = serializers.ReadOnlyField(source='user.get_full_name')
    user_email = serializers.ReadOnlyField(source='user.display_identifier')
    requested_role_name = serializers.ReadOnlyField(source='requested_role.name')

    class Meta:
        model = PermissionEscalationRequest
        fields = [
            'id', 'user', 'user_name', 'user_email', 'requested_role', 'requested_role_name',
            'requested_permission', 'scope_type', 'scope_id', 'duration_hours',
            'justification', 'status', 'reviewed_by', 'review_notes',
            'decision_at', 'created_at',
        ]
        read_only_fields = ['id', 'user', 'status', 'reviewed_by', 'review_notes', 'decision_at', 'created_at']


class ParentAbsenceExplanationSerializer(serializers.ModelSerializer):
    guardian_name = serializers.ReadOnlyField(source='guardian.get_full_name')
    student_name = serializers.ReadOnlyField(source='student.get_full_name')

    class Meta:
        model = ParentAbsenceExplanation
        fields = [
            'id', 'guardian', 'guardian_name', 'student', 'student_name',
            'date_from', 'date_to', 'reason', 'attachment', 'status',
            'reviewed_by', 'review_notes', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'guardian', 'status', 'reviewed_by', 'review_notes',
                            'created_at', 'updated_at']


class ParentTransferRequestSerializer(serializers.ModelSerializer):
    guardian_name = serializers.ReadOnlyField(source='guardian.get_full_name')
    student_name = serializers.ReadOnlyField(source='student.get_full_name')
    source_campus_name = serializers.ReadOnlyField(source='source_campus.name')
    target_campus_name = serializers.ReadOnlyField(source='target_campus.name')

    class Meta:
        model = ParentTransferRequest
        fields = [
            'id', 'guardian', 'guardian_name', 'student', 'student_name',
            'source_campus', 'source_campus_name', 'target_institution',
            'target_campus', 'target_campus_name', 'target_class_level',
            'reason', 'supporting_document', 'status', 'reviewed_by',
            'review_notes', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'guardian', 'status', 'reviewed_by', 'review_notes',
                            'created_at', 'updated_at']


class AcademicConsultationSerializer(serializers.ModelSerializer):
    guardian_name = serializers.ReadOnlyField(source='guardian.get_full_name')
    student_name = serializers.ReadOnlyField(source='student.get_full_name')
    teacher_name = serializers.ReadOnlyField(source='teacher.get_full_name')

    class Meta:
        model = AcademicConsultation
        fields = [
            'id', 'guardian', 'guardian_name', 'student', 'student_name',
            'teacher', 'teacher_name', 'preferred_date', 'preferred_time_window',
            'mode', 'topic', 'status', 'teacher_notes', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'guardian', 'status', 'teacher_notes', 'created_at', 'updated_at']

