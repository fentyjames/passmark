"""
Accounts App Tests for PassMark Online
"""
import pytest
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework import status
from apps.accounts.models import User


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def admin_user():
    return User.objects.create_superuser(
        email='admin@passmark.online',
        password='admin123',
        first_name='Admin',
        last_name='User',
        role='superadmin'
    )


@pytest.fixture
def teacher_user():
    return User.objects.create_user(
        email='teacher@passmark.online',
        password='teacher123',
        first_name='Teacher',
        last_name='User',
        role='teacher'
    )


@pytest.fixture
def student_user():
    return User.objects.create_user(
        email='student@passmark.online',
        password='student123',
        first_name='Student',
        last_name='User',
        role='student'
    )


@pytest.fixture
def auditor_user():
    return User.objects.create_user(
        email='auditor@passmark.online',
        password='auditor123',
        first_name='Auditor',
        last_name='User',
        role='auditor'
    )


@pytest.mark.django_db
class TestUserAuthentication:
    def test_user_login(self, api_client, student_user):
        url = reverse('token_obtain_pair')
        response = api_client.post(url, {
            'email': 'student@passmark.online',
            'password': 'student123'
        })
        assert response.status_code == status.HTTP_200_OK
        assert 'access' in response.data
        assert 'refresh' in response.data

    def test_user_me(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-me')
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert response.data['email'] == 'student@passmark.online'

    def test_user_dashboard(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-dashboard')
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert {'exam_attempts', 'total_quizzes', 'average_score', 'active_grants'} <= set(response.data)


@pytest.mark.django_db
class TestUserPermissions:
    def test_admin_can_list_users(self, api_client, admin_user):
        api_client.force_authenticate(user=admin_user)
        url = reverse('user-list')
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK

    def test_student_cannot_list_users(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-list')
        response = api_client.get(url)
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestAiTtsPrefs:
    def test_requires_authentication(self, api_client):
        url = reverse('user-ai-tts-prefs')
        assert api_client.get(url).status_code in (
            status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_empty_by_default(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        response = api_client.get(reverse('user-ai-tts-prefs'))
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {}

    def test_save_and_read_back(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-ai-tts-prefs')
        put = api_client.put(url, {
            'profileId': 'child-female', 'rate': 1.1, 'pitch': 1.3, 'volume': 0.8,
        }, format='json')
        assert put.status_code == status.HTTP_200_OK
        assert put.data['profileId'] == 'child-female'
        got = api_client.get(url)
        assert got.data == {
            'profileId': 'child-female', 'rate': 1.1, 'pitch': 1.3, 'volume': 0.8,
        }

    def test_merge_preserves_other_metadata_and_strips_unknown(self, api_client, student_user):
        student_user.metadata = {'demo': {'is_demo': True}}
        student_user.save(update_fields=['metadata'])
        api_client.force_authenticate(user=student_user)
        url = reverse('user-ai-tts-prefs')
        api_client.put(url, {'profileId': 'adult-male', 'evil': 'x'}, format='json')
        student_user.refresh_from_db()
        # other metadata keys survive; unknown payload keys are not stored
        assert student_user.metadata['demo'] == {'is_demo': True}
        assert student_user.metadata['ai_tts']['profileId'] == 'adult-male'
        assert 'evil' not in student_user.metadata['ai_tts']


def _png_upload(name, size, color=(10, 120, 200)):
    """Build an in-memory PNG upload of the given square pixel size."""
    from io import BytesIO
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile

    buf = BytesIO()
    Image.new('RGB', (size, size), color).save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


@pytest.mark.django_db
class TestAvatarResize:
    @pytest.fixture(autouse=True)
    def _isolated_media(self, settings, tmp_path):
        # Keep avatar writes out of the real media/ directory.
        settings.MEDIA_ROOT = str(tmp_path)

    def _open(self, user):
        from PIL import Image
        user.refresh_from_db()
        user.avatar.open()
        return Image.open(user.avatar)

    def test_large_upload_is_downscaled_to_jpeg(self, student_user):
        from apps.accounts.models import AVATAR_MAX_EDGE

        student_user.avatar = _png_upload('big.png', 800)
        student_user.save()

        assert student_user.avatar.name.lower().endswith('.jpg')
        img = self._open(student_user)
        assert max(img.size) <= AVATAR_MAX_EDGE
        # A 800x800 PNG is far larger than the re-encoded thumbnail.
        assert student_user.avatar.size < 30 * 1024

    def test_small_upload_not_upscaled(self, student_user):
        student_user.avatar = _png_upload('small.png', 64)
        student_user.save()
        img = self._open(student_user)
        assert max(img.size) == 64  # thumbnail() never enlarges

    def test_resaving_user_does_not_reprocess_stored_avatar(self, student_user):
        student_user.avatar = _png_upload('big.png', 800)
        student_user.save()
        stored_name = student_user.avatar.name

        # A subsequent unrelated save must not re-encode or rename the avatar.
        student_user.bio = 'updated'
        student_user.save()
        student_user.refresh_from_db()
        assert student_user.avatar.name == stored_name


@pytest.mark.django_db
class TestAuditLogExport:
    def test_student_cannot_export(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        response = api_client.get('/api/v1/audit-logs/export/')
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_auditor_can_export_csv(self, api_client, auditor_user):
        from apps.accounts.models import AuditLog

        AuditLog.objects.create(
            user=auditor_user, action='READ', resource_type='course',
            resource_id='abc', method='GET', path='/api/v1/courses/',
            status_code=200,
        )
        api_client.force_authenticate(user=auditor_user)
        response = api_client.get('/api/v1/audit-logs/export/')
        assert response.status_code == status.HTTP_200_OK
        assert response['Content-Type'].startswith('text/csv')
        body = b''.join(response.streaming_content).decode('utf-8-sig')
        assert 'When,User,Action,Resource Type' in body
        assert 'auditor@passmark.online' in body

        # the export itself is now the newest audit-trail row
        latest = AuditLog.objects.order_by('-created_at').first()
        assert latest.action == 'EXPORT'
        assert latest.resource_type == 'audit_log'


@pytest.mark.django_db
class TestUserPreferenceModel:
    def test_defaults_on_creation(self, student_user):
        from apps.accounts.models import UserPreference
        pref = UserPreference.objects.create(user=student_user)
        assert pref.font_size == 16
        assert pref.width_mode == 'standard'
        assert pref.high_readability is False
        assert pref.reading_assistance is False
        assert pref.senior_friendly is False

    def test_one_to_one_with_user(self, student_user):
        from apps.accounts.models import UserPreference
        UserPreference.objects.create(user=student_user)
        assert student_user.preferences.font_size == 16

    def test_str(self, student_user):
        from apps.accounts.models import UserPreference
        pref = UserPreference.objects.create(user=student_user, font_size=20, width_mode='wide')
        assert str(student_user.id) in str(pref)
        assert '20' in str(pref)


@pytest.mark.django_db
class TestUserPreferences:
    def test_requires_authentication(self, api_client):
        url = reverse('user-preferences')
        assert api_client.get(url).status_code in (
            status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_get_creates_row_with_defaults(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        response = api_client.get(reverse('user-preferences'))
        assert response.status_code == status.HTTP_200_OK
        assert response.data['font_size'] == 16
        assert response.data['width_mode'] == 'standard'
        from apps.accounts.models import UserPreference
        assert UserPreference.objects.filter(user=student_user).exists()

    def test_patch_updates_and_partial_update_preserves_other_fields(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-preferences')
        r1 = api_client.patch(url, {'font_size': 20}, format='json')
        assert r1.status_code == status.HTTP_200_OK
        assert r1.data['font_size'] == 20
        r2 = api_client.patch(url, {'high_readability': True}, format='json')
        assert r2.status_code == status.HTTP_200_OK
        assert r2.data['high_readability'] is True
        assert r2.data['font_size'] == 20  # untouched by the second PATCH

    def test_patch_rejects_font_size_not_in_allowed_steps(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        response = api_client.patch(reverse('user-preferences'), {'font_size': 15}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        # This API's global exception handler (utils.exceptions.custom_exception_handler,
        # see CLAUDE.md §7) wraps validation errors as {detail, status_code, error_type,
        # field_errors}, not a bare field-keyed dict.
        assert 'font_size' in response.data['field_errors']

    def test_patch_rejects_font_size_outside_configured_range(self, api_client, student_user):
        from apps.analytics.models import SystemConfig
        SystemConfig.objects.create(key='accessibility.max_font_size', value=20)
        api_client.force_authenticate(user=student_user)
        response = api_client.patch(reverse('user-preferences'), {'font_size': 24}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_noop_patch_does_not_bump_updated_at(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-preferences')
        api_client.patch(url, {'font_size': 20}, format='json')
        from apps.accounts.models import UserPreference
        before = UserPreference.objects.get(user=student_user).updated_at
        api_client.patch(url, {'font_size': 20}, format='json')
        after = UserPreference.objects.get(user=student_user).updated_at
        assert before == after

    def test_one_users_preferences_never_leak_to_another(self, api_client, student_user, teacher_user):
        api_client.force_authenticate(user=student_user)
        api_client.patch(reverse('user-preferences'), {'font_size': 28}, format='json')
        api_client.force_authenticate(user=teacher_user)
        response = api_client.get(reverse('user-preferences'))
        assert response.data['font_size'] == 16  # teacher's own row, untouched
