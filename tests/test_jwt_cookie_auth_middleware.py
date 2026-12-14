"""
Tests for JWTCookieAuthenticationMiddleware: bridging SPA/JWT tokens to Django SSR views.
"""
import pytest
from rest_framework import status
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Organization, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return Organization.objects.create(name="St. Edwards Secondary", slug="st-edwards-jwt-test")


@pytest.fixture
def auditor_user(org):
    return User.objects.create_user(
        email="auditor_jwt@mbsse.sl",
        password="ValidPassword123!",
        role="auditor",  # ministry inspector: no organisation (district console is platform-only)
    )


@pytest.fixture
def teacher_user(org):
    return User.objects.create_user(
        email="teacher_jwt@stedwards.sl",
        password="ValidPassword123!",
        role="teacher",
        organization=org,
    )


@pytest.fixture
def student_user(org):
    return User.objects.create_user(
        email="student_jwt@stedwards.sl",
        password="ValidPassword123!",
        role="student",
        organization=org,
    )


def test_jwt_cookie_authenticates_ssr_views(client, auditor_user, teacher_user):
    """Ensure that setting al_access cookie allows seamless access to protected SSR views without session login."""
    # 1. Without cookie -> 302 redirect to login
    r_anon = client.get("/audit/")
    assert r_anon.status_code == status.HTTP_302_FOUND
    assert "/login/?next=/audit/" in r_anon.url

    # 2. With auditor JWT cookie -> 200 OK directly
    auditor_token = str(RefreshToken.for_user(auditor_user).access_token)
    client.cookies["al_access"] = auditor_token
    r_auditor = client.get("/audit/")
    assert r_auditor.status_code == status.HTTP_200_OK
    assert "Audit log" in r_auditor.content.decode("utf-8")

    # 3. With teacher JWT cookie -> 200 OK directly on /teach/quizzes/
    from django.test import Client
    teacher_client = Client()
    teacher_client.cookies["al_access"] = str(RefreshToken.for_user(teacher_user).access_token)
    r_teacher = teacher_client.get("/teach/quizzes/")
    assert r_teacher.status_code == status.HTTP_200_OK


def test_jwt_login_endpoint_sets_session_and_cookie(client, auditor_user):
    """Ensure /api/v1/auth/login/ sets both al_access cookie and django session."""
    resp = client.post(
        "/api/v1/auth/login/",
        data={"email": "auditor_jwt@mbsse.sl", "password": "ValidPassword123!"},
        content_type="application/json",
    )
    assert resp.status_code == status.HTTP_200_OK
    assert "al_access" in resp.cookies
    assert "sessionid" in resp.cookies
