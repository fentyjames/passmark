import pytest
from apps.accounts.models import User
from apps.exambank.models import ExamAccessCode
from apps.exambank.services import access_codes, code_exports


@pytest.fixture
def superuser(db):
    user, _ = User.objects.get_or_create(
        email='superadmin5@passmark.online',
        defaults={
            'username': 'superadmin_test5',
            'role': 'superadmin',
            'is_superuser': True,
            'is_staff': True,
            'is_active': True,
        }
    )
    return user


@pytest.mark.django_db
def test_code_exports_generate_valid_files(superuser):
    access_codes.create(superuser, label="Test Exam Code", code_category="exam", code_type="unlimited_shared")
    access_codes.create(superuser, label="Test Course Code", code_category="course_scholarship", code_type="limited")
    qs = ExamAccessCode.objects.all()

    # 1. CSV
    csv_data = code_exports.codes_to_csv(qs)
    assert "Test Exam Code" in csv_data
    assert "Test Course Code" in csv_data

    # 2. XLSX
    xlsx_bytes = code_exports.codes_to_xlsx(qs)
    assert len(xlsx_bytes) > 0
    # XLSX files start with zip file magic bytes PK\x03\x04
    assert xlsx_bytes.startswith(b'PK')

    # 3. PDF Report
    pdf_report = code_exports.codes_to_pdf(qs, superuser, mode='report')
    assert pdf_report.startswith(b'%PDF-')

    # 4. PDF Vouchers
    pdf_vouchers = code_exports.codes_to_pdf(qs, superuser, mode='vouchers')
    assert pdf_vouchers.startswith(b'%PDF-')
