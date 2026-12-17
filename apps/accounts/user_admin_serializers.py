"""Serializers for the user administration console (user_admin_views.py).

Sensitive fields (user_admin.SENSITIVE_FIELDS) are emitted only when the
view passes `include_sensitive=True` in the serializer context, which it does
only for viewers holding CAP_VIEW_SENSITIVE. Identity documents are never
linked — only their presence is reported.
"""
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from . import user_admin
from .levels import CLASS_LEVELS
from .models import Organization, User, UserMFA


class _OrgMixin:
    def get_organization(self, obj):
        org = obj.organization
        return {'id': str(org.id), 'name': org.name} if org else None


class AdminUserListSerializer(_OrgMixin, serializers.ModelSerializer):
    full_name = serializers.CharField(source='get_full_name', read_only=True)
    organization = serializers.SerializerMethodField()
    is_locked = serializers.BooleanField(read_only=True)
    anonymised = serializers.SerializerMethodField()
    password_reset_requested_at = serializers.SerializerMethodField()
    avatar = serializers.SerializerMethodField()
    enrollments = serializers.SerializerMethodField()
    completed = serializers.SerializerMethodField()
    certificates = serializers.SerializerMethodField()
    can_reset_pin = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'email', 'username', 'pin_login', 'can_reset_pin', 'full_name', 'first_name', 'last_name', 'role', 'status',
            'organization', 'date_joined', 'last_login', 'is_locked', 'anonymised',
            'password_reset_requested_at',
            'avatar', 'enrollments', 'completed', 'certificates',
        ]
        read_only_fields = fields

    def get_anonymised(self, obj):
        return user_admin.is_anonymised(obj)

    def get_can_reset_pin(self, obj):
        actor = self.context.get('actor')
        if not obj.pin_login or actor is None or not getattr(actor, 'is_authenticated', False):
            return False
        if user_admin.is_superadmin(actor) or (actor.has_role_or_above('admin') and not actor.organization_id):
            return True
        return bool(actor.has_role_or_above('teacher') and actor.organization_id
                    and actor.organization_id == obj.organization_id)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # A PIN child has no real email: show the username wherever the console
        # shows an identifier, so the placeholder address never leaves the server.
        from .pin_accounts import is_placeholder_email
        if is_placeholder_email(data.get('email')):
            data['email'] = instance.username or ''
        return data

    def get_password_reset_requested_at(self, obj):
        return (obj.metadata or {}).get(user_admin.RESET_REQUESTED_KEY) or None

    def get_avatar(self, obj):
        return obj.avatar.url if obj.avatar else None

    def _count(self, obj, key):
        return self.context.get('counts', {}).get(obj.id, {}).get(key, 0)

    def get_enrollments(self, obj):
        return self._count(obj, 'enrollments')

    def get_completed(self, obj):
        return self._count(obj, 'completed')

    def get_certificates(self, obj):
        return self._count(obj, 'certificates')


class AdminUserDetailSerializer(AdminUserListSerializer):
    mfa_enabled = serializers.SerializerMethodField()
    has_id_document = serializers.SerializerMethodField()
    password_reset_note = serializers.SerializerMethodField()

    class Meta(AdminUserListSerializer.Meta):
        fields = AdminUserListSerializer.Meta.fields + [
            'bio', 'language', 'timezone', 'updated_at', 'locked_until',
            'failed_login_attempts', 'last_sync_at', 'mfa_enabled', 'has_id_document',
            'password_reset_note',
            'phone', 'address', 'national_id_number', 'last_login_ip',
            'date_of_birth', 'class_level', 'level',
        ]
        read_only_fields = fields

    level = serializers.SerializerMethodField()

    def get_level(self, obj):
        from .levels import effective_level
        lv = effective_level(obj)
        return {'code': lv['code'], 'label': lv['label'], 'source': lv['source'], 'age': lv['age']}

    def get_password_reset_note(self, obj):
        return (obj.metadata or {}).get(user_admin.RESET_NOTE_KEY) or ''

    def get_mfa_enabled(self, obj):
        try:
            return bool(obj.mfa.is_enabled)
        except UserMFA.DoesNotExist:
            return False

    def get_has_id_document(self, obj):
        return bool(obj.id_document)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context.get('include_sensitive'):
            for f in user_admin.SENSITIVE_FIELDS:
                data.pop(f, None)
            data.pop('has_id_document', None)
            if isinstance(data.get('level'), dict):
                data['level'].pop('age', None)  # derived from date_of_birth
        return data


class AdminUserUpdateSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, required=False)
    last_name = serializers.CharField(max_length=150, required=False)
    email = serializers.EmailField(required=False)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    bio = serializers.CharField(required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    language = serializers.ChoiceField(choices=['en', 'kri', 'fr'], required=False)
    timezone = serializers.CharField(max_length=50, required=False)
    national_id_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    class_level = serializers.ChoiceField(choices=[''] + CLASS_LEVELS, required=False, allow_blank=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)

    def validate_phone(self, value):
        if value:
            User._meta.get_field('phone').run_validators(value)
        return value

    def validate_date_of_birth(self, value):
        from .levels import MAX_AGE, MIN_AGE, age_on
        age = age_on(value)
        if value is not None and (age < MIN_AGE or age > MAX_AGE):
            raise serializers.ValidationError('Enter a real date of birth.')
        return value

    def validate_timezone(self, value):
        import zoneinfo
        if value not in zoneinfo.available_timezones():
            raise serializers.ValidationError('Unknown time zone.')
        return value


class RoleChangeSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=user_admin.ASSIGNABLE_ROLES, required=False)
    organization = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    reason = serializers.CharField(max_length=500)

    def validate_organization(self, value):
        if value in (None, ''):
            return None
        org = Organization.objects.filter(id=value).first() if _is_uuid(value) else None
        if org is None:
            raise serializers.ValidationError('Unknown organisation.')
        return org


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class ConfirmedReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)
    confirm_email = serializers.CharField(max_length=254)


class BulkActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=user_admin.BULK_ACTIONS)
    role = serializers.CharField(max_length=50, required=False, allow_blank=True, allow_null=True)
    ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False,
                                max_length=user_admin.BULK_MAX)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')
    confirm = serializers.BooleanField()

    def validate(self, attrs):
        if attrs.get('action') == 'set_role':
            role = attrs.get('role')
            if not role:
                raise serializers.ValidationError({'role': 'Choose a role to assign.'})
            if role not in user_admin.ASSIGNABLE_ROLES:
                raise serializers.ValidationError({'role': 'This role cannot be assigned.'})
        return attrs

    def validate_confirm(self, value):
        if value is not True:
            raise serializers.ValidationError('Bulk actions must be explicitly confirmed.')
        return value

    def validate_ids(self, value):
        return list(dict.fromkeys(value))  # de-duplicate, keep order


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    new_password_confirm = serializers.CharField(write_only=True, max_length=128)

    def validate(self, attrs):
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError({'new_password': 'Passwords do not match.'})
        return attrs

    def validate_password_for(self, user, password):
        try:
            validate_password(password, user)
        except DjangoValidationError as e:
            raise serializers.ValidationError({'new_password': list(e.messages)})


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')


class PasswordResetMFASerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(required=False, allow_blank=True, default='', max_length=16)
    recovery_code = serializers.CharField(required=False, allow_blank=True, default='', max_length=32)
    new_password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    new_password_confirm = serializers.CharField(write_only=True, max_length=128)

    def validate(self, attrs):
        otp = (attrs.get('otp') or '').strip()
        rec = (attrs.get('recovery_code') or '').strip()
        if bool(otp) == bool(rec):
            raise serializers.ValidationError(
                {'detail': 'Provide either a 6-digit authentication code or a recovery code.'}
            )
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError({'new_password': 'Passwords do not match.'})
        attrs['otp'] = otp
        attrs['recovery_code'] = rec
        return attrs

    def validate_password_for(self, user, password):
        try:
            validate_password(password, user)
        except DjangoValidationError as e:
            raise serializers.ValidationError({'new_password': list(e.messages)})


def _is_uuid(value):
    import uuid
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False
