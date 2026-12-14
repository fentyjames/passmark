"""Tests for multi-format exam paper extraction (CSV, XLSX, TXT, JSON).

Follows TDD to verify extractors, format sniffing, and extraction routing.
"""
import io
import json
import zipfile
from xml.etree import ElementTree as ET

import pytest
from django.conf import settings

from apps.exambank.services import extraction
from apps.exambank.services.extraction import ExtractionError, sniff_matches
from apps.exambank.services.parser import parse_paper


def _make_xlsx(rows):
    """Build a valid minimal XLSX file in memory containing the given row data."""
    # Deduplicate string table
    shared_strings = []
    str_to_idx = {}

    def get_str_idx(s):
        s_val = str(s)
        if s_val not in str_to_idx:
            str_to_idx[s_val] = len(shared_strings)
            shared_strings.append(s_val)
        return str_to_idx[s_val]

    # Pre-populate shared strings
    for row in rows:
        for val in row:
            if val is not None:
                get_str_idx(val)

    # Build xl/sharedStrings.xml
    sst_root = ET.Element('sst', xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main',
                          count=str(len(shared_strings)), uniqueCount=str(len(shared_strings)))
    for s in shared_strings:
        si = ET.SubElement(sst_root, 'si')
        t = ET.SubElement(si, 't')
        t.text = s
    sst_xml = ET.tostring(sst_root, encoding='utf-8', xml_declaration=True)

    # Build xl/worksheets/sheet1.xml
    ws_root = ET.Element('worksheet', xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main')
    sheet_data = ET.SubElement(ws_root, 'sheetData')

    def col_name(n):
        res = ''
        n += 1
        while n > 0:
            n, rem = divmod(n - 1, 26)
            res = chr(65 + rem) + res
        return res

    for row_idx, row in enumerate(rows, start=1):
        row_elem = ET.SubElement(sheet_data, 'row', r=str(row_idx))
        for col_idx, val in enumerate(row):
            if val is not None:
                cell_ref = f'{col_name(col_idx)}{row_idx}'
                c = ET.SubElement(row_elem, 'c', r=cell_ref, t='s')
                v = ET.SubElement(c, 'v')
                v.text = str(get_str_idx(val))
    ws_xml = ET.tostring(ws_root, encoding='utf-8', xml_declaration=True)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('xl/sharedStrings.xml', sst_xml)
        zf.writestr('xl/worksheets/sheet1.xml', ws_xml)
    return buf.getvalue()


# ── Format Sniffing ────────────────────────────────────────────────────────────

def test_sniff_matches_signatures():
    # PDF
    assert sniff_matches(b'%PDF-1.4\n...', 'pdf')
    assert not sniff_matches(b'NOTAPDF', 'pdf')

    # DOCX
    assert sniff_matches(b'PK\x03\x04\x14\x00', 'docx')
    assert not sniff_matches(b'RIFF....', 'docx')

    # XLSX
    assert sniff_matches(b'PK\x03\x04\x14\x00', 'xlsx')
    assert not sniff_matches(b'%PDF-1.5', 'xlsx')

    # ZIP
    assert sniff_matches(b'PK\x03\x04', 'zip')
    assert sniff_matches(b'PK\x05\x06', 'zip')
    assert sniff_matches(b'PK\x07\x08', 'zip')
    assert not sniff_matches(b'RIFF', 'zip')

    # Images
    assert sniff_matches(b'\x89PNG\r\n\x1a\n', 'png')
    assert sniff_matches(b'\xff\xd8\xff\xe0', 'jpg')
    assert sniff_matches(b'\xff\xd8\xff\xe0', 'jpeg')
    assert sniff_matches(b'RIFF\x00\x00\x00\x00WEBP', 'webp')

    # Plain text / CSV
    assert sniff_matches(b'question,a,b,c,d,answer\n', 'csv')
    assert sniff_matches(b'1. What is science?\nA. Study of nature\n', 'txt')
    # Binary garbage rejected for txt/csv
    assert not sniff_matches(b'\x00\x01\x02\x03binary\x00', 'csv')
    assert not sniff_matches(b'\x00\x01\x02\x03binary\x00', 'txt')

    # JSON
    assert sniff_matches(b'{"WASSCE": [{"question": "test"}]}', 'json')
    assert sniff_matches(b'   [{"question": "test"}]', 'json')
    assert not sniff_matches(b'Hello world is not JSON', 'json')
    assert not sniff_matches(b'\x00\x01\x02{"not": "valid"}', 'json')


# ── CSV Extraction ─────────────────────────────────────────────────────────────

def test_extract_csv_standard_comma():
    csv_data = (
        "question,option_a,option_b,option_c,option_d,answer,explanation\n"
        '"What is the chemical formula for water?","CO2","H2O","O2","NaCl","B","H2O is water"\n'
        '"Which planet is known as the Red Planet?","Earth","Mars","Jupiter","Venus","B","Mars is red"\n'
    )
    res = extraction.extract_csv(csv_data.encode('utf-8'))
    assert len(res.pages) == 1
    page_text = res.pages[0]
    assert '1. What is the chemical formula for water?' in page_text
    assert 'B. H2O' in page_text
    assert 'Answer: B' in page_text

    parsed = parse_paper(res.pages)
    questions = parsed['questions']
    assert len(questions) == 2
    assert questions[0].stem == 'What is the chemical formula for water?'
    assert questions[0].answer_letter == 'B'
    assert questions[0].options[1]['is_correct'] is True
    assert questions[1].stem == 'Which planet is known as the Red Planet?'
    assert questions[1].answer_letter == 'B'
    assert questions[1].options[1]['is_correct'] is True


def test_extract_csv_semicolon_and_alternative_headers():
    csv_data = (
        "prompt;opt_a;opt_b;opt_c;opt_d;correct_answer\n"
        "Simplify 2x + 3x;5x;6x;5x^2;x;5x\n"
        "Which of these is a mammal?;Shark;Whale;Lizard;Eagle;Whale\n"
    )
    res = extraction.extract_csv(csv_data.encode('utf-8'))
    parsed = parse_paper(res.pages)
    questions = parsed['questions']
    assert len(questions) == 2
    assert questions[0].stem == 'Simplify 2x + 3x'
    assert questions[0].answer_letter == 'A'
    assert questions[0].options[0]['is_correct'] is True
    assert questions[1].stem == 'Which of these is a mammal?'
    assert questions[1].answer_letter == 'B'
    assert questions[1].options[1]['is_correct'] is True


def test_extract_csv_tab_delimited():
    csv_data = (
        "stem\tA\tB\tC\tD\tkey\n"
        "What is 10 / 2?\t2\t5\t10\t20\tB\n"
    )
    res = extraction.extract_csv(csv_data)
    parsed = parse_paper(res.pages)
    assert len(parsed['questions']) == 1
    assert parsed['questions'][0].stem == 'What is 10 / 2?'
    assert parsed['questions'][0].answer_letter == 'B'


# ── XLSX Extraction ────────────────────────────────────────────────────────────

def test_extract_xlsx():
    rows = [
        ['question', 'option_a', 'option_b', 'option_c', 'option_d', 'answer', 'explanation'],
        ['What is the capital of Ghana?', 'Accra', 'Kumasi', 'Tamale', 'Cape Coast', 'A', 'Accra is capital'],
        ['Solve 5 + 7', '10', '11', '12', '13', 'C', '5+7=12'],
    ]
    xlsx_bytes = _make_xlsx(rows)
    res = extraction.extract_xlsx(xlsx_bytes)
    assert len(res.pages) == 1
    parsed = parse_paper(res.pages)
    questions = parsed['questions']
    assert len(questions) == 2
    assert questions[0].stem == 'What is the capital of Ghana?'
    assert questions[0].answer_letter == 'A'
    assert questions[0].options[0]['is_correct'] is True
    assert questions[1].stem == 'Solve 5 + 7'
    assert questions[1].answer_letter == 'C'
    assert questions[1].options[2]['is_correct'] is True


# ── TXT Extraction ─────────────────────────────────────────────────────────────

def test_extract_txt_with_form_feed():
    txt = (
        "1. First question on page 1.\nA. Option 1\nB. Option 2\nAnswer: A\n"
        "\f"
        "2. Second question on page 2.\nA. Option A\nB. Option B\nAnswer: B\n"
    )
    res = extraction.extract_txt(txt.encode('utf-8'))
    assert len(res.pages) == 2
    parsed = parse_paper(res.pages)
    assert len(parsed['questions']) == 2
    assert parsed['questions'][0].stem == 'First question on page 1.'
    assert parsed['questions'][0].page == 1
    assert parsed['questions'][1].stem == 'Second question on page 2.'
    assert parsed['questions'][1].page == 2


# ── JSON Extraction ────────────────────────────────────────────────────────────

def test_extract_json_flat_list():
    data = [
        {
            "question": "Evaluate log10(100)",
            "options": ["1", "2", "3", "10"],
            "answer": "B",
            "explanation": "10^2 = 100"
        },
        {
            "question": "What is the square root of 64?",
            "option_a": "6",
            "option_b": "7",
            "option_c": "8",
            "option_d": "9",
            "answer": "C"
        }
    ]
    raw = json.dumps(data).encode('utf-8')
    res = extraction.extract_json(raw)
    parsed = parse_paper(res.pages)
    questions = parsed['questions']
    assert len(questions) == 2
    assert questions[0].stem == 'Evaluate log10(100)'
    assert questions[0].answer_letter == 'B'
    assert questions[1].stem == 'What is the square root of 64?'
    assert questions[1].answer_letter == 'C'


def test_extract_json_national_format():
    data = {
        "WASSCE": [
            {
                "stem": "Which element has symbol Fe?",
                "a": "Gold",
                "b": "Iron",
                "c": "Lead",
                "d": "Silver",
                "answer": "B"
            }
        ]
    }
    raw = json.dumps(data).encode('utf-8')
    res = extraction.extract_json(raw)
    parsed = parse_paper(res.pages)
    assert len(parsed['questions']) == 1
    assert parsed['questions'][0].stem == 'Which element has symbol Fe?'
    assert parsed['questions'][0].answer_letter == 'B'


# ── Extract Router ─────────────────────────────────────────────────────────────

def test_extract_router(tmp_path):
    csv_file = tmp_path / 'test.csv'
    csv_file.write_text('question,a,b,answer\nIs grass green?,Yes,No,A\n', encoding='utf-8')
    res = extraction.extract(str(csv_file), 'csv')
    assert len(res.pages) == 1
    assert 'Is grass green?' in res.pages[0]

    txt_file = tmp_path / 'test.txt'
    txt_file.write_text('1. Text item.\nA. Yes\nB. No\nAnswer: A\n', encoding='utf-8')
    res = extraction.extract(str(txt_file), 'txt')
    assert len(res.pages) == 1
    assert '1. Text item.' in res.pages[0]

    json_file = tmp_path / 'test.json'
    json_file.write_text('[{"question": "JSON item?", "a": "1", "b": "2", "answer": "A"}]', encoding='utf-8')
    res = extraction.extract(str(json_file), 'json')
    assert len(res.pages) == 1
    assert 'JSON item?' in res.pages[0]

    xlsx_bytes = _make_xlsx([['question', 'a', 'b', 'answer'], ['Excel item?', 'X', 'Y', 'A']])
    xlsx_file = tmp_path / 'test.xlsx'
    xlsx_file.write_bytes(xlsx_bytes)
    res = extraction.extract(str(xlsx_file), 'xlsx')
    assert len(res.pages) == 1
    assert 'Excel item?' in res.pages[0]

    with pytest.raises(ExtractionError) as exc_info:
        extraction.extract(str(csv_file), 'unsupported_ext')
    assert exc_info.value.code == 'unsupported_type'


def test_settings_upload_extensions():
    expected = ['pdf', 'docx', 'doc', 'txt', 'json', 'csv', 'xlsx', 'xls', 'zip', 'png', 'jpg', 'jpeg', 'webp']
    for ext in expected:
        assert ext in settings.EXAMBANK_UPLOAD_EXTENSIONS, f"Extension {ext} missing from EXAMBANK_UPLOAD_EXTENSIONS"
