"""Standard import and export template definitions for the Exam Bank.

Provides schemas, sample records, validation guidelines, and binary
generators for CSV, Excel (.xlsx), and JSON question import templates.
Round-trip compatible with question exports and extraction parsers.
"""
import csv
import io
import json
from typing import Any, Dict, List, Tuple

from utils.csv_export import _escape_formula
from utils.xlsx_export import build_xlsx


# Field schema: (key, human_label, description, validation_notes)
TEMPLATE_FIELDS: List[Tuple[str, str, str, str]] = [
    ('exam_type', 'Exam Category', 'Official exam tier (WASSCE, BECE, NPSE)', 'Must be WASSCE, BECE, or NPSE (case-insensitive).'),
    ('year', 'Examination Year', 'Four-digit sitting year', 'Optional, 1990-2035 integer (e.g. 2024).'),
    ('subject', 'Subject Name', 'Curriculum subject name', 'Required. E.g. Mathematics, English Language, Integrated Science.'),
    ('paper_number', 'Paper Number / Label', 'Paper identifier (Paper 1, Paper 2, Section A)', 'Optional string up to 100 characters.'),
    ('question_type', 'Question Type', 'Item format: objective, theory, or practical', 'Supported: objective (or mcq), theory (or structured), practical (or short_answer). Defaults to objective.'),
    ('topic', 'Topic / Strand', 'Primary curriculum syllabus topic', 'Optional syllabus topic (e.g. Algebra, Living Things).'),
    ('subtopic', 'Subtopic', 'Curriculum sub-strand', 'Optional specific subtopic.'),
    ('question', 'Question Stem', 'Full question prompt or problem text', 'Required. Clear problem statement. Instructions may be included.'),
    ('option_a', 'Option A', 'First answer choice for objective questions', 'Required for objective/MCQ. Leave blank for theory/practical.'),
    ('option_b', 'Option B', 'Second answer choice for objective questions', 'Required for objective/MCQ. Leave blank for theory/practical.'),
    ('option_c', 'Option C', 'Third answer choice for objective questions', 'Required for objective/MCQ. Leave blank for theory/practical.'),
    ('option_d', 'Option D', 'Fourth answer choice for objective questions', 'Required for objective/MCQ. Leave blank for theory/practical.'),
    ('option_e', 'Option E', 'Fifth answer choice for objective questions', 'Optional 5th choice (leave blank if 4 options).'),
    ('correct_answer', 'Correct Answer / Key', 'Letter (A-E) for objective, or model answer for theory', 'For objective questions, enter A, B, C, D, or E. For theory, enter model answer / key points.'),
    ('explanation', 'Explanation / Solution', 'Step-by-step reasoning or marking scheme', 'Optional educational explanation shown to students in review mode.'),
    ('source', 'Source Attribution', 'Origin of paper (e.g. WAEC 2023 Sierra Leone)', 'Optional provenance text.'),
    ('batch_id', 'Batch Reference', 'Optional upload or curriculum batch ID', 'Optional tracking code.'),
]

# High-quality realistic sample records covering WASSCE, BECE, and NPSE
SAMPLE_RECORDS: List[Dict[str, Any]] = [
    {
        'exam_type': 'WASSCE',
        'year': 2023,
        'subject': 'Mathematics',
        'paper_number': 'Paper 1 (Objective)',
        'question_type': 'objective',
        'topic': 'Algebra',
        'subtopic': 'Linear Equations',
        'question': 'Solve for x: 3x - 9 = 12',
        'option_a': '3',
        'option_b': '5',
        'option_c': '7',
        'option_d': '9',
        'option_e': '',
        'correct_answer': 'C',
        'explanation': 'Add 9 to both sides: 3x = 21. Divide by 3: x = 7.',
        'source': 'WAEC May/June Past Paper',
        'batch_id': 'BATCH-2023-MATH-01',
    },
    {
        'exam_type': 'WASSCE',
        'year': 2023,
        'subject': 'English Language',
        'paper_number': 'Paper 1 (Objective)',
        'question_type': 'objective',
        'topic': 'Grammar and Structure',
        'subtopic': 'Subject-Verb Agreement',
        'question': 'Neither the teacher nor the students ______ in the classroom when the principal arrived.',
        'option_a': 'was',
        'option_b': 'were',
        'option_c': 'are',
        'option_d': 'is',
        'option_e': '',
        'correct_answer': 'B',
        'explanation': 'When subjects are connected by "neither... nor", the verb agrees with the closer subject ("students", plural -> "were").',
        'source': 'WAEC May/June Past Paper',
        'batch_id': 'BATCH-2023-ENG-01',
    },
    {
        'exam_type': 'BECE',
        'year': 2022,
        'subject': 'Integrated Science',
        'paper_number': 'Paper 2 (Theory)',
        'question_type': 'theory',
        'topic': 'Ecology and Environment',
        'subtopic': 'Soil and Water Conservation',
        'question': '(a) State three methods of preventing soil erosion on steep hillsides. (b) Explain why overgrazing leads to land degradation.',
        'option_a': '',
        'option_b': '',
        'option_c': '',
        'option_d': '',
        'option_e': '',
        'correct_answer': '(a) 1. Terracing 2. Contour plowing 3. Planting cover crops. (b) Overgrazing strips vegetative cover, exposing topsoil to wind and heavy rainfall erosion.',
        'explanation': 'Terracing breaks slope gradient; cover crops anchor soil particles and enhance moisture retention.',
        'source': 'BECE Official Examination',
        'batch_id': 'BATCH-2022-BECE-SCI',
    },
    {
        'exam_type': 'NPSE',
        'year': 2024,
        'subject': 'Quantitative Aptitude',
        'paper_number': 'Paper 1',
        'question_type': 'objective',
        'topic': 'Number Patterns',
        'subtopic': 'Arithmetic Sequences',
        'question': 'What is the missing number in the sequence: 4, 8, 16, 32, [ ? ]',
        'option_a': '48',
        'option_b': '56',
        'option_c': '64',
        'option_d': '72',
        'option_e': '',
        'correct_answer': 'C',
        'explanation': 'Each consecutive number doubles the previous number: 32 * 2 = 64.',
        'source': 'NPSE National Past Paper',
        'batch_id': 'BATCH-2024-NPSE-QA',
    },
]


def generate_csv_template() -> bytes:
    """Generate UTF-8 CSV template with BOM, header row, and realistic sample records."""
    buf = io.StringIO()
    field_keys = [f[0] for f in TEMPLATE_FIELDS]
    writer = csv.writer(buf, lineterminator='\n')
    writer.writerow(field_keys)
    for sample in SAMPLE_RECORDS:
        row = [_escape_formula(str(sample.get(k, ''))) for k in field_keys]
        writer.writerow(row)
    # UTF-8 BOM helps Excel open UTF-8 CSV without encoding issues
    return ('\ufeff' + buf.getvalue()).encode('utf-8')


def generate_xlsx_template() -> bytes:
    """Generate multi-sheet OpenXML workbook: Questions_Template and Field_Guide_and_Validation."""
    field_keys = [f[0] for f in TEMPLATE_FIELDS]
    template_rows = []
    for sample in SAMPLE_RECORDS:
        template_rows.append([sample.get(k, '') for k in field_keys])

    # Sheet 1: Questions Template
    sheet1 = ('Questions_Template', field_keys, template_rows)

    # Sheet 2: Field Guide & Validation
    guide_headers = ['Field Key', 'Human Label', 'Description', 'Validation Instructions']
    guide_rows = [[f[0], f[1], f[2], f[3]] for f in TEMPLATE_FIELDS]
    sheet2 = ('Field_Guide_and_Validation', guide_headers, guide_rows)

    return build_xlsx([sheet1, sheet2])


def generate_json_template() -> bytes:
    """Generate structured JSON schema template with field descriptions and sample items."""
    field_dict = {
        f[0]: {
            'label': f[1],
            'description': f[2],
            'validation': f[3],
        }
        for f in TEMPLATE_FIELDS
    }

    payload = {
        'metadata': {
            'schema_version': '1.0',
            'title': 'PassMark Online Exam Bank Question Template',
            'offline_ready': True,
            'supported_exam_categories': ['WASSCE', 'BECE', 'NPSE'],
            'supported_question_types': ['objective', 'theory', 'practical'],
        },
        'field_definitions': field_dict,
        'validation_rules': [
            'For objective questions, option_a through option_d are required and correct_answer must be A, B, C, D, or E.',
            'For theory/structured questions, options may be empty and correct_answer contains model answer text.',
            'All records must specify valid exam_type and subject.',
            'Files exported from the Overview page can be re-imported without modifications.',
        ],
        'sample_questions': SAMPLE_RECORDS,
    }

    return json.dumps(payload, indent=2, ensure_ascii=False).encode('utf-8')
