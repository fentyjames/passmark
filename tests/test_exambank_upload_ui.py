"""Tests for Exam Bank Frontend Upload Workstation UI & Telemetry."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from tests.exambank_helpers import org

User = get_user_model()


@pytest.fixture
def admin_client(db):
    school = org('Test Academy')
    user = User.objects.create_user(
        email='admin@testacademy.test',
        password='test-password-123',
        first_name='Admin',
        last_name='User',
        role='admin',
        organization=school,
    )
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.django_db
def test_admin_tools_exam_bank_renders_upload_workstation(admin_client):
    """Test that /admin-tools/exam-bank/ renders the modern drag-drop upload workstation."""
    resp = admin_client.get('/admin-tools/exam-bank/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')

    # Upload workstation script loaded
    assert '/static/js/exambank/upload_station.js?v=1' in html

    # Hero Drag-and-Drop dropzone elements
    assert 'Drag and drop examination papers' in html
    assert 'folders' in html
    assert 'or click to browse from your device' in html

    # Drag active bindings
    assert 'dragActive' in html
    assert '@dragover' in html or 'x-on:dragover' in html
    assert '@drop' in html or 'x-on:drop' in html

    # Format badges/tags
    for tag in ['FOLDERS', 'PDF', 'DOCX', 'TXT', 'JSON', 'CSV', 'XLSX', 'ZIP']:
        assert tag in html


@pytest.mark.django_db
def test_accepted_formats_and_inputs(admin_client):
    """Test that accepted format extensions and file inputs exist."""
    resp = admin_client.get('/admin-tools/exam-bank/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')

    # Accepted types in file input
    assert '.pdf' in html
    assert '.docx' in html
    assert '.txt' in html
    assert '.json' in html
    assert '.csv' in html
    assert '.xlsx' in html
    assert '.zip' in html

    # Folder, File, and ZIP upload triggers
    assert 'Choose Files' in html or 'Browse Files' in html
    assert 'Choose Folder' in html
    assert 'Upload ZIP Archive' in html or 'Upload ZIP' in html
    assert 'webkitdirectory' in html
    assert 'directory' in html


@pytest.mark.django_db
def test_upload_queue_and_telemetry_markup(admin_client):
    """Test that queue cards, telemetry, and action buttons are present."""
    resp = admin_client.get('/admin-tools/exam-bank/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')

    # Queue bindings and telemetry
    assert 'queue' in html
    assert 'speed' in html
    assert 'eta' in html
    assert 'progress' in html
    assert 'xbj-bar' in html or 'progress-bar' in html

    # Action triggers: Preview Extraction, Retry, Remove
    assert 'Preview Extraction' in html or 'previewStaged' in html or 'previewPending' in html
    assert 'removeFile' in html or 'removePending' in html
    assert 'Retry' in html or 'retryFile' in html


@pytest.mark.django_db
def test_metadata_panel_and_sample_download_triggers(admin_client):
    """Test that common metadata panel fields and sample download triggers exist."""
    resp = admin_client.get('/admin-tools/exam-bank/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')

    # Common metadata fields
    assert 'name="exam_type"' in html
    assert 'name="subject"' in html
    assert 'name="year"' in html
    assert 'name="paper_label"' in html
    assert 'name="source_attribution"' in html
    assert 'name="national"' in html
    assert 'name="rights_note"' in html or 'Permission note' in html or 'rights' in html

    # Sample download triggers
    assert 'downloadSample' in html or 'Download sample' in html
    assert 'sample' in html.lower()


@pytest.mark.django_db
def test_recent_upload_history_markup(admin_client):
    """Test that recent upload history section is rendered with history bindings."""
    resp = admin_client.get('/admin-tools/exam-bank/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')

    # History section
    assert 'Recent Upload' in html or 'Upload History' in html
    assert 'history' in html
    assert '/api/v1/exam-bank/papers/history/' in html or 'loadHistory' in html
