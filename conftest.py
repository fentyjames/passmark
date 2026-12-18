"""Suite-wide pytest fixtures.

Every test gets its own empty MEDIA_ROOT. Without this, any test that saves
a FileField wrote into the project's real media/ folder: the files piled up
(thousands under media/lesson_variants and media/library), and a test that
asserts on a saved name failed as soon as an earlier run had left a file of
the same name behind (Django saves the second one as name_<random>.ext).
Modules that already set their own MEDIA_ROOT (e.g. test_library_manage.py)
keep doing so — their fixture runs after this one.
"""
import pytest


@pytest.fixture(autouse=True)
def _isolated_media_root(settings, tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    settings.MEDIA_ROOT = media
    billing_priv = tmp_path / "private_billing"
    billing_priv.mkdir()
    settings.BILLING_PRIVATE_ROOT = billing_priv
    exambank_priv = tmp_path / "private_exambank"
    exambank_priv.mkdir()
    settings.EXAMBANK_PRIVATE_ROOT = exambank_priv
    acct_priv = tmp_path / "private_accounts"
    acct_priv.mkdir()
    settings.REGISTRATION_PRIVATE_ROOT = acct_priv
    settings.EXAMBANK_JOB_RUNNER = "inline"


@pytest.fixture(autouse=True)
def _default_language():
    """Start and end every test in the default language. LocaleMiddleware
    activates the request's language on the test thread and never resets it,
    so one test's French request made later tests that compare English
    messages fail depending on run order."""
    from django.conf import settings
    from django.utils import translation
    translation.activate(settings.LANGUAGE_CODE)
    yield
    translation.activate(settings.LANGUAGE_CODE)


@pytest.fixture(autouse=True)
def _task_queue_up():
    """A test that fakes a down broker must not leave later tests skipping the queue."""
    from utils import task_queue
    task_queue.reset()
    yield
    task_queue.reset()


@pytest.fixture
def superadmin_client(db):
    """A Django test Client signed in (session) as a superadmin.

    Page shells are gated server-side (apps.accounts.permissions.page_gate /
    login_required): an anonymous request gets a login redirect with an empty
    body. Tests that render a gated page to inspect its markup use this."""
    from django.contrib.auth import get_user_model
    from django.test import Client
    user = get_user_model().objects.create_user(
        email="page-render-super@test.local", password="Page-Render-12345!",
        role="superadmin", is_superuser=True, is_staff=True)
    client = Client()
    client.force_login(user)
    return client
