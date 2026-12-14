from django import forms
from django.contrib import admin
from .models import DailyAnalytics, SystemConfig


class SystemConfigForm(forms.ModelForm):
    class Meta:
        model = SystemConfig
        fields = '__all__'

    def clean_key(self):
        key = self.cleaned_data['key']
        if key.startswith('security.'):
            raise forms.ValidationError('Security settings are changed from the Security settings page.')
        return key


@admin.register(DailyAnalytics)
class DailyAnalyticsAdmin(admin.ModelAdmin):
    list_display = ['date', 'total_users', 'active_users', 'new_enrollments', 'total_logins']
    list_filter = ['date']
    date_hierarchy = 'date'

@admin.register(SystemConfig)
class SystemConfigAdmin(admin.ModelAdmin):
    form = SystemConfigForm
    list_display = ['key', 'is_active', 'updated_at']
    list_filter = ['is_active']
    search_fields = ['key', 'description']

    def get_queryset(self, request):
        # security.* rows (upload virus scanning) are super-admin only and
        # changed from /admin-tools/security/, which writes a chained audit row.
        qs = super().get_queryset(request)
        if getattr(request.user, 'role', None) != 'superadmin':
            qs = qs.exclude(key__startswith='security.')
        return qs

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.key.startswith('security.'):
            return False   # read-only here even for super admins: use the Security settings page
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.key.startswith('security.'):
            return False
        return super().has_delete_permission(request, obj)
