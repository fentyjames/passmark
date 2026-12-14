import io
import json
import zipfile
from xml.etree import ElementTree
import pytest

from apps.exambank.services import template_specs


def test_template_fields_definition():
    field_names = [f[0] for f in template_specs.TEMPLATE_FIELDS]
    required = [
        'exam_type', 'year', 'subject', 'paper_number', 'question_type',
        'topic', 'subtopic', 'question', 'option_a', 'option_b', 'option_c',
        'option_d', 'option_e', 'correct_answer', 'explanation', 'source', 'batch_id'
    ]
    for r in required:
        assert r in field_names, f"Missing required field {r}"


def test_generate_csv_template():
    csv_bytes = template_specs.generate_csv_template()
    assert isinstance(csv_bytes, (bytes, bytearray))
    text = csv_bytes.decode('utf-8-sig')
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    header = lines[0].split(',')
    assert 'exam_type' in header
    assert 'question' in header
    assert 'correct_answer' in header
    # At least 4 sample rows + 1 header
    assert len(lines) >= 5


def test_generate_xlsx_template():
    xlsx_bytes = template_specs.generate_xlsx_template()
    assert isinstance(xlsx_bytes, (bytes, bytearray))
    zf = zipfile.ZipFile(io.BytesIO(xlsx_bytes))
    with zf:
        names = zf.namelist()
        assert 'xl/workbook.xml' in names
        assert 'xl/worksheets/sheet1.xml' in names
        assert 'xl/worksheets/sheet2.xml' in names


def test_generate_json_template():
    json_bytes = template_specs.generate_json_template()
    assert isinstance(json_bytes, (bytes, bytearray))
    data = json.loads(json_bytes.decode('utf-8'))
    assert 'metadata' in data
    assert 'field_definitions' in data
    assert 'validation_rules' in data
    assert 'sample_questions' in data
    assert len(data['sample_questions']) >= 3
