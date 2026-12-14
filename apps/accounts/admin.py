"""
Accounts App Admin Configuration
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.translation import gettext_lazy as _
from .models import (
    User,
    Organization,
    Group,
    GroupMember,
    Device,
    AuditLog,
    UserMFA,
    UserPreference,
    LoginAttempt,
    LoginSession,
    StudentVerification,
    VerificationShareToken,
    IdCardTemplateConfig,
)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ['email', 'get_full_name', 'role', 'status', 'organization', 'is_active', 'date_joined']
    list_filter = ['role', 'status', 'is_active', 'is_staff', 'date_joined']
    search_fields = ['email', 'first_name', 'last_name', 'phone', 'national_id_number']
    ordering = ['-date_joined']

    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        (_('Personal info'), {'fields': ('first_name', 'last_name', 'phone', 'avatar', 'bio', 'address')}),
        (_('Identity Verification'), {'fields': ('national_id_number', 'id_document_link')}),
        (_('Role & Status'), {'fields': ('role', 'status', 'organization')}),
        (_('Permissions'), {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        (_('Security'), {'fields': ('failed_login_attempts', 'locked_until', 'last_login_ip')}),
        (_('Preferences'), {'fields': ('language', 'timezone', 'email_notifications', 'push_notifications')}),
        (_('Offline Sync'), {'fields': ('last_sync_at', 'sync_token')}),
        (_('Important dates'), {'fields': ('last_login', 'date_joined', 'updated_at')}),
    )

    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'password1', 'password2', 'first_name', 'last_name', 'role'),
        }),
    )
    readonly_fields = ('id_document_link',)

    @admin.display(description=_('ID document'))
    def id_document_link(self, obj):
        if not obj or not obj.id_document:
            return '-'
        from django.urls import reverse
        from django.utils.html import format_html
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>',
                           reverse('user-id-document', kwargs={'pk': obj.pk}), _('Open'))


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'country', 'max_users', 'is_active', 'created_at']
    list_filter = ['is_active', 'country', 'created_at']
    search_fields = ['name', 'email', 'city']
    prepopulated_fields = {'slug': ('name',)}


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'teacher', 'organization', 'member_count', 'is_active']
    list_filter = ['is_active', 'organization', 'created_at']
    search_fields = ['name', 'description']
    prepopulated_fields = {'slug': ('name',)}

    def member_count(self, obj):
        return obj.memberships.filter(is_active=True).count()


@admin.register(GroupMember)
class GroupMemberAdmin(admin.ModelAdmin):
    list_display = ['user', 'group', 'joined_at', 'is_active']
    list_filter = ['is_active', 'joined_at']
    search_fields = ['user__email', 'group__name']


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ['device_name', 'user', 'device_type', 'platform', 'last_sync_at', 'is_active']
    list_filter = ['device_type', 'platform', 'is_active', 'created_at']
    search_fields = ['device_name', 'device_id', 'user__email']
    exclude = ('fingerprint_hash',)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ['action', 'user', 'resource_type', 'method', 'status_code', 'created_at']
    list_filter = ['action', 'resource_type', 'status_code', 'created_at']
    search_fields = ['user__email', 'path', 'ip_address']
    date_hierarchy = 'created_at'

    # Append-only: the audit trail is viewable here but never editable or
    # deletable, including by superusers (see AuditLog.save/delete).
    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(UserMFA)
class UserMFAAdmin(admin.ModelAdmin):
    list_display = ('user', 'is_enabled', 'confirmed_at', 'last_used_at',
                    'failure_count', 'locked_until')
    list_filter = ('is_enabled',)
    search_fields = ('user__email',)
    exclude = ('secret_enc',)
    readonly_fields = ('last_used_step', 'last_used_at', 'confirmed_at',
                       'created_at', 'updated_at')


@admin.register(UserPreference)
class UserPreferenceAdmin(admin.ModelAdmin):
    list_display = ('user', 'font_size', 'width_mode', 'high_readability',
                     'reading_assistance', 'senior_friendly', 'updated_at')
    list_filter = ('width_mode', 'high_readability', 'reading_assistance', 'senior_friendly')
    search_fields = ('user__email',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(LoginSession)
class LoginSessionAdmin(admin.ModelAdmin):
    list_display = ('user', 'status', 'browser', 'os', 'device_type', 'ip_address',
                    'created_at', 'last_activity_at')
    list_filter = ('status', 'device_type')
    search_fields = ('user__email',)
    exclude = ('refresh_jtis',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False   # end sessions through sessions.revoke (blacklist + cache + sockets)


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
    list_display = ('user', 'success', 'failure_reason', 'ip_address', 'created_at')
    list_filter = ('success', 'failure_reason')
    exclude = ('email_hash',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StudentVerification)
class StudentVerificationAdmin(admin.ModelAdmin):
    list_display = (
        'verification_reference',
        'student',
        'status',
        'decided_by',
        'requested_at',
        'decided_at',
        'expires_at',
    )
    list_filter = ('status', 'requested_at', 'decided_at')
    search_fields = (
        'verification_reference',
        'student__email',
        'student__first_name',
        'student__last_name',
    )
    readonly_fields = ('verification_reference', 'requested_at', 'created_at', 'updated_at')


@admin.register(VerificationShareToken)
class VerificationShareTokenAdmin(admin.ModelAdmin):
    list_display = (
        'token',
        'verification',
        'include_name',
        'created_by',
        'created_at',
        'expires_at',
        'revoked_at',
    )
    list_filter = ('include_name', 'created_at', 'revoked_at')
    search_fields = (
        'token',
        'verification__verification_reference',
        'verification__student__email',
    )
    readonly_fields = ('token', 'created_at')


@admin.register(IdCardTemplateConfig)
class IdCardTemplateConfigAdmin(admin.ModelAdmin):
    list_display = (
        'organization',
        'is_enabled',
        'theme_preset',
        'primary_color',
        'show_watermark',
        'watermark_source',
        'watermark_position',
        'watermark_opacity',
        'id_prefix',
        'validity_years',
        'updated_by',
        'updated_at',
    )
    list_filter = (
        'is_enabled',
        'theme_preset',
        'show_watermark',
        'watermark_source',
        'watermark_position',
        'show_national_tricolor',
        'show_institution_logo',
    )
    search_fields = ('organization__name', 'header_kicker', 'card_title', 'authorized_signatory_name')
    readonly_fields = ('created_at', 'updated_at')

