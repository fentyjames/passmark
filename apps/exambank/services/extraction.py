"""Text and image extraction from uploaded examination papers.

PDF    PyMuPDF text per page; a page with almost no text is a scan and goes
       to OCR. Embedded images (diagrams) are returned per page.
DOCX   stdlib zip + XML (no python-docx dependency): paragraphs in order,
       page breaks honoured, embedded media returned as page-1 images.
Images OCR only.

OCR runs the `tesseract` binary (settings.TESSERACT_BIN, else found on PATH)
as an argv list with a timeout — no shell, no user-controlled arguments.
Without it, scanned pages are reported in `needs_ocr` and the reviewer pastes
the text on the review page instead.
"""
import csv
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree

from django.conf import settings

logger = logging.getLogger(__name__)

MIN_TEXT_CHARS = 40          # less than this on a PDF page => treat as scanned
MIN_DIAGRAM_SIDE = 60        # ignore logos/bullets smaller than this (px)
MAX_IMAGES_PER_PAGE = 6
MAX_DIAGRAM_SIDE = 900       # stored diagrams are downscaled to this
OCR_TIMEOUT = 120
FULL_PAGE_SHARE = 0.6        # an image covering this much of a page is the page scan

_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


@dataclass
class ExtractedImage:
    page: int
    data: bytes
    ext: str = 'png'
    full_page: bool = False   # a scanned page, not a diagram


@dataclass
class Extraction:
    pages: List[str] = field(default_factory=list)
    images: List[ExtractedImage] = field(default_factory=list)
    needs_ocr: List[int] = field(default_factory=list)   # page numbers left without text
    ocr_pages: List[int] = field(default_factory=list)   # page numbers read by OCR
    error: str = ''
    structured_items: List[Dict] = field(default_factory=list)


class ExtractionError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def tesseract_path() -> Optional[str]:
    configured = (getattr(settings, 'TESSERACT_BIN', '') or '').strip()
    if configured:
        return configured if os.path.isfile(configured) else None
    found = shutil.which('tesseract')
    if found:
        return found
    for candidate in (r'C:\Program Files\Tesseract-OCR\tesseract.exe',
                      r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe'):
        if os.path.isfile(candidate):
            return candidate
    return None


def ocr_available() -> bool:
    return tesseract_path() is not None


def ocr_image_bytes(data: bytes) -> Optional[str]:
    """Text from one image via tesseract, or None if OCR isn't possible."""
    binary = tesseract_path()
    if not binary:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'page.png')
        with open(src, 'wb') as fh:
            fh.write(data)
        try:
            proc = subprocess.run([binary, src, 'stdout', '-l', 'eng', '--psm', '4'],
                                  capture_output=True, timeout=OCR_TIMEOUT, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning('OCR failed: %s', type(exc).__name__)
            return None
        if proc.returncode != 0:
            logger.warning('tesseract exited %s', proc.returncode)
            return None
        return proc.stdout.decode('utf-8', errors='replace')


def _to_png(data: bytes) -> Tuple[bytes, int, int]:
    """Downscale an image for storage; returns (png bytes, width, height)."""
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        if im.mode not in ('RGB', 'L', 'RGBA'):
            im = im.convert('RGB')
        im.thumbnail((MAX_DIAGRAM_SIDE, MAX_DIAGRAM_SIDE))
        out = io.BytesIO()
        im.save(out, format='PNG', optimize=True)
        return out.getvalue(), im.width, im.height


def normalize_image(data: bytes) -> Optional[Tuple[bytes, int, int]]:
    try:
        png, w, h = _to_png(data)
    except Exception:
        return None
    if min(w, h) < MIN_DIAGRAM_SIDE:
        return None
    return png, w, h


_URL_LINE = re.compile(r'^\s*(?:https?://)?(?:www\.)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?\s*$', re.I)


def strip_url_lines(text: str) -> str:
    """Drop lines that are only a web address. Scanned papers from download
    sites carry a text-layer watermark ("www.example.com") on every page; it
    is not part of the paper and must not count as the page having text."""
    return '\n'.join(line for line in (text or '').splitlines() if not _URL_LINE.match(line))


def extract_pdf(path: str, max_pages: int, on_page=None) -> Extraction:
    """on_page(number, total, ocr) is called after each page (progress + cancel)."""
    import fitz  # PyMuPDF
    out = Extraction()
    try:
        doc = fitz.open(path)
    except Exception:
        raise ExtractionError('unreadable_pdf')
    with doc:
        if doc.needs_pass:
            raise ExtractionError('encrypted_pdf')
        if doc.page_count > max_pages:
            raise ExtractionError('too_many_pages')
        for idx, page in enumerate(doc, start=1):
            text = strip_url_lines(page.get_text('text') or '')
            used_ocr = len(text.strip()) < MIN_TEXT_CHARS
            if used_ocr:
                if on_page:
                    on_page(idx - 1, doc.page_count, True)   # announce the slow step first
                pix = page.get_pixmap(dpi=200)
                ocr = ocr_image_bytes(pix.tobytes('png'))
                if ocr and ocr.strip():
                    text = strip_url_lines(ocr)
                    out.ocr_pages.append(idx)
                else:
                    out.needs_ocr.append(idx)
            out.pages.append(text)
            for n, info in enumerate(page.get_images(full=True)):
                if n >= MAX_IMAGES_PER_PAGE:
                    break
                try:
                    img = doc.extract_image(info[0])
                except Exception:
                    continue
                if img and img.get('image'):
                    out.images.append(ExtractedImage(page=idx, data=img['image'], ext=img.get('ext', 'png'),
                                                     full_page=_covers_page(page, info[0])))
            if on_page:
                on_page(idx, doc.page_count, used_ocr)
    return out


def _covers_page(page, xref) -> bool:
    try:
        area = abs(page.rect)
        return bool(area) and any(abs(r) / area >= FULL_PAGE_SHARE for r in page.get_image_rects(xref))
    except Exception:
        return False


def extract_docx(path: str) -> Extraction:
    out = Extraction()
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ExtractionError('unreadable_docx')
    with zf:
        names = set(zf.namelist())
        if 'word/document.xml' not in names:
            raise ExtractionError('unreadable_docx')
        info = zf.getinfo('word/document.xml')
        if info.file_size > 30 * 1024 * 1024:  # zip-bomb guard
            raise ExtractionError('too_large')
        root = ElementTree.fromstring(zf.read('word/document.xml'))
        pages, current = [], []
        for para in root.iter(_W + 'p'):
            parts = []
            for node in para.iter():
                if node.tag == _W + 't' and node.text:
                    parts.append(node.text)
                elif node.tag == _W + 'tab':
                    parts.append('\t')
                elif node.tag == _W + 'br' and node.get(_W + 'type') == 'page':
                    current.append(''.join(parts))
                    pages.append('\n'.join(current))
                    current, parts = [], []
            current.append(''.join(parts))
        pages.append('\n'.join(current))
        out.pages = [p for p in pages if p.strip()] or ['']
        media = [n for n in sorted(names) if n.startswith('word/media/')]
        for name in media[:40]:
            if zf.getinfo(name).file_size > 10 * 1024 * 1024:
                continue
            ext = name.rsplit('.', 1)[-1].lower()
            if ext in ('png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp'):
                out.images.append(ExtractedImage(page=1, data=zf.read(name), ext=ext))
    return out


def extract_image(path: str, on_page=None) -> Extraction:
    out = Extraction()
    with open(path, 'rb') as fh:
        data = fh.read()
    try:
        png, _, _ = _to_png(data)
    except Exception:
        raise ExtractionError('unreadable_image')
    if on_page:
        on_page(0, 1, True)
    text = ocr_image_bytes(png)
    if text and text.strip():
        out.pages = [text]
        out.ocr_pages = [1]
    else:
        out.pages = ['']
        out.needs_ocr = [1]
    if on_page:
        on_page(1, 1, True)
    return out


def _to_bytes(path_or_bytes) -> bytes:
    if isinstance(path_or_bytes, bytes):
        return path_or_bytes
    if hasattr(path_or_bytes, 'read'):
        pos = getattr(path_or_bytes, 'tell', lambda: None)()
        data = path_or_bytes.read()
        if isinstance(data, str):
            data = data.encode('utf-8')
        if pos is not None and hasattr(path_or_bytes, 'seek'):
            try:
                path_or_bytes.seek(pos)
            except Exception:
                pass
        return data
    with open(path_or_bytes, 'rb') as fh:
        return fh.read()


def _to_text(path_or_bytes) -> str:
    if isinstance(path_or_bytes, str):
        if '\n' in path_or_bytes or '\t' in path_or_bytes or (not os.path.exists(path_or_bytes) and ',' in path_or_bytes):
            return path_or_bytes
        if os.path.isfile(path_or_bytes):
            with open(path_or_bytes, 'rb') as fh:
                raw = fh.read()
        else:
            raw = path_or_bytes.encode('utf-8')
    else:
        raw = _to_bytes(path_or_bytes)
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return raw.decode('latin-1', errors='replace')


_HEADER_MAP = {
    'stem': {'question', 'stem', 'prompt', 'question_text', 'question text', 'item', 'q', 'question title'},
    'a': {'option_a', 'option a', 'opt_a', 'opt a', 'a', 'choice_a', 'choice a'},
    'b': {'option_b', 'option b', 'opt_b', 'opt b', 'b', 'choice_b', 'choice b'},
    'c': {'option_c', 'option c', 'opt_c', 'opt c', 'c', 'choice_c', 'choice c'},
    'd': {'option_d', 'option d', 'opt_d', 'opt d', 'd', 'choice_d', 'choice d'},
    'e': {'option_e', 'option e', 'opt_e', 'opt e', 'e', 'choice_e', 'choice e'},
    'answer': {'answer', 'correct_answer', 'correct answer', 'correct', 'key', 'ans', 'correct option'},
    'explanation': {'explanation', 'reason', 'rationale', 'explain'},
    'topic': {'topic', 'strand'},
    'subtopic': {'subtopic', 'sub-topic', 'sub strand', 'substrand'},
    'year': {'year'},
    'exam_type': {'exam_type', 'exam type', 'exam', 'category', 'examination category'},
    'subject': {'subject', 'course'},
    'paper_number': {'paper_number', 'paper number', 'paper', 'paper_label', 'paper label'},
    'question_type': {'question_type', 'question type', 'type'},
    'source': {'source', 'source_attribution', 'source attribution', 'attribution'},
    'batch_id': {'batch_id', 'batch id', 'batch', 'upload_batch', 'batch reference'},
}


def _map_headers(headers: List[str]) -> dict:
    mapping = {}
    used_headers = set()
    for role, aliases in _HEADER_MAP.items():
        for idx, h in enumerate(headers):
            if idx in used_headers:
                continue
            cleaned = re.sub(r'[\s_-]+', ' ', str(h).strip().lower())
            cleaned_underscore = cleaned.replace(' ', '_')
            if cleaned in aliases or cleaned_underscore in aliases:
                mapping[role] = idx
                used_headers.add(idx)
                break
    return mapping


def _format_question_item(idx: int, stem: str, options: dict, answer: str, explanation: str = '') -> str:
    lines = [f"{idx}. {stem}"]
    for letter in ('A', 'B', 'C', 'D', 'E'):
        val = options.get(letter)
        if val:
            lines.append(f"{letter}. {val}")
    if answer:
        ans_clean = str(answer).strip()
        ans_letter = None
        if ans_clean.upper() in ('A', 'B', 'C', 'D', 'E'):
            ans_letter = ans_clean.upper()
        else:
            m = re.match(r'^(?:option\s+)?\(?([A-Ea-e])\)?\.?$', ans_clean)
            if m:
                ans_letter = m.group(1).upper()
            else:
                for ltr, text in options.items():
                    if text and ans_clean.lower() == text.strip().lower():
                        ans_letter = ltr
                        break
        if ans_letter:
            lines.append(f"Answer: {ans_letter}")
        else:
            lines.append(f"Answer: {ans_clean}")
    if explanation:
        lines.append(f"Explanation: {str(explanation).strip()}")
    return '\n'.join(lines)


def extract_csv(path_or_bytes) -> Extraction:
    try:
        text = _to_text(path_or_bytes)
    except Exception as exc:
        raise ExtractionError('unreadable_csv') from exc

    if not text.strip():
        return Extraction(pages=[''])

    first_lines = '\n'.join(text.splitlines()[:10])
    delimiter = ','
    try:
        sniffer = csv.Sniffer()
        dialect = sniffer.sniff(first_lines, delimiters=',;\t')
        delimiter = dialect.delimiter
    except Exception:
        counts = {',': first_lines.count(','), ';': first_lines.count(';'), '\t': first_lines.count('\t')}
        best = max(counts, key=counts.get)
        if counts[best] > 0:
            delimiter = best

    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        rows = [r for r in reader if any(field.strip() for field in r)]
    except Exception as exc:
        raise ExtractionError('unreadable_csv') from exc

    if not rows:
        return Extraction(pages=[''])

    headers = rows[0]
    mapping = _map_headers(headers)
    if 'stem' not in mapping:
        mapping['stem'] = 0

    items_text = []
    structured_items = []
    first_meta = {}
    q_num = 1
    for row in rows[1:]:
        stem_idx = mapping.get('stem')
        stem = str(row[stem_idx]).strip() if stem_idx is not None and stem_idx < len(row) else ''
        if not stem:
            continue

        opts = {}
        for ltr in ('A', 'B', 'C', 'D', 'E'):
            c_idx = mapping.get(ltr.lower())
            if c_idx is not None and c_idx < len(row):
                opts[ltr] = str(row[c_idx]).strip()

        ans_idx = mapping.get('answer')
        ans = str(row[ans_idx]).strip() if ans_idx is not None and ans_idx < len(row) else ''

        exp_idx = mapping.get('explanation')
        exp = str(row[exp_idx]).strip() if exp_idx is not None and exp_idx < len(row) else ''

        def _get_val(k):
            idx = mapping.get(k)
            return str(row[idx]).strip() if idx is not None and idx < len(row) else ''

        top = _get_val('topic')
        subtop = _get_val('subtopic')
        yr = _get_val('year')
        et = _get_val('exam_type')
        subj = _get_val('subject')
        p_num = _get_val('paper_number')
        q_type = _get_val('question_type')
        src = _get_val('source')
        bid = _get_val('batch_id')

        if not first_meta and (et or subj or yr or p_num):
            first_meta = {'exam_type': et, 'subject': subj, 'year': yr, 'paper_number': p_num}

        options_list = []
        ans_upper = ans.upper()
        for ltr, text in opts.items():
            if text:
                options_list.append({
                    'text': text,
                    'is_correct': (ans_upper == ltr or ans.strip().lower() == text.strip().lower())
                })

        structured_items.append({
            'question_number': q_num,
            'stem': stem,
            'options': options_list,
            'correct_answer': ans,
            'explanation': exp,
            'topic': top,
            'subtopic': subtop,
            'year': yr,
            'exam_type': et,
            'subject': subj,
            'paper_number': p_num,
            'question_type': q_type or ('theory' if not options_list else 'objective'),
            'source': src,
            'batch_id': bid,
        })

        items_text.append(_format_question_item(q_num, stem, opts, ans, exp))
        q_num += 1

    header_banner = ''
    if first_meta:
        banner_parts = [first_meta.get('exam_type'), first_meta.get('subject'), first_meta.get('year'), first_meta.get('paper_number')]
        header_banner = ' '.join(p for p in banner_parts if p) + '\n\n'

    formatted = header_banner + '\n\n'.join(items_text)
    return Extraction(pages=[formatted] if formatted else [''], structured_items=structured_items)


def extract_xlsx(path_or_bytes) -> Extraction:
    raw = _to_bytes(path_or_bytes)
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception as exc:
        raise ExtractionError('unreadable_xlsx') from exc

    with zf:
        names = set(zf.namelist())
        shared_strings = []
        if 'xl/sharedStrings.xml' in names:
            try:
                sst_root = ElementTree.fromstring(zf.read('xl/sharedStrings.xml'))
                for node in sst_root.iter():
                    if node.tag.endswith('}si') or node.tag == 'si':
                        text_parts = [t.text for t in node.iter()
                                      if t.text and (t.tag.endswith('}t') or t.tag == 't')]
                        shared_strings.append(''.join(text_parts))
            except Exception:
                shared_strings = []

        sheet_path = 'xl/worksheets/sheet1.xml'
        if sheet_path not in names:
            candidates = [n for n in names if n.startswith('xl/worksheets/sheet') and n.endswith('.xml')]
            if not candidates:
                raise ExtractionError('unreadable_xlsx')
            sheet_path = candidates[0]

        try:
            ws_root = ElementTree.fromstring(zf.read(sheet_path))
        except Exception as exc:
            raise ExtractionError('unreadable_xlsx') from exc

        def col_letters_to_idx(col_str: str) -> int:
            idx = 0
            for char in col_str.upper():
                idx = idx * 26 + (ord(char) - ord('A') + 1)
            return idx - 1

        rows_dict = {}
        for row_elem in ws_root.iter():
            if not (row_elem.tag.endswith('}row') or row_elem.tag == 'row'):
                continue
            r_attr = row_elem.get('r')
            row_idx = int(r_attr) if r_attr and r_attr.isdigit() else len(rows_dict) + 1
            col_dict = {}
            for c in row_elem.iter():
                if not (c.tag.endswith('}c') or c.tag == 'c'):
                    continue
                cell_ref = c.get('r', '')
                t_type = c.get('t', '')
                m = re.match(r'^([A-Z]+)', cell_ref, re.I)
                c_idx = col_letters_to_idx(m.group(1)) if m else len(col_dict)

                v_elem = None
                for child in c:
                    if child.tag.endswith('}v') or child.tag == 'v' or child.tag.endswith('}is') or child.tag == 'is':
                        v_elem = child
                        break

                val = ''
                if t_type == 's' and v_elem is not None and v_elem.text:
                    if v_elem.text.isdigit():
                        s_idx = int(v_elem.text)
                        if 0 <= s_idx < len(shared_strings):
                            val = shared_strings[s_idx]
                elif t_type == 'inlineStr' and v_elem is not None:
                    text_parts = [t.text for t in v_elem.iter()
                                  if t.text and (t.tag.endswith('}t') or t.tag == 't')]
                    val = ''.join(text_parts)
                elif v_elem is not None and v_elem.text:
                    val = v_elem.text

                col_dict[c_idx] = val

            if col_dict:
                max_c = max(col_dict.keys())
                rows_dict[row_idx] = [col_dict.get(i, '') for i in range(max_c + 1)]

    if not rows_dict:
        return Extraction(pages=[''])

    sorted_indices = sorted(rows_dict.keys())
    matrix = [rows_dict[i] for i in sorted_indices]
    matrix = [r for r in matrix if any(str(c).strip() for c in r)]
    if not matrix:
        return Extraction(pages=[''])

    headers = matrix[0]
    mapping = _map_headers(headers)
    if 'stem' not in mapping:
        mapping['stem'] = 0

    items_text = []
    structured_items = []
    first_meta = {}
    q_num = 1
    for row in matrix[1:]:
        stem_idx = mapping.get('stem')
        stem = str(row[stem_idx]).strip() if stem_idx is not None and stem_idx < len(row) else ''
        if not stem:
            continue

        opts = {}
        for ltr in ('A', 'B', 'C', 'D', 'E'):
            c_idx = mapping.get(ltr.lower())
            if c_idx is not None and c_idx < len(row):
                opts[ltr] = str(row[c_idx]).strip()

        ans_idx = mapping.get('answer')
        ans = str(row[ans_idx]).strip() if ans_idx is not None and ans_idx < len(row) else ''

        exp_idx = mapping.get('explanation')
        exp = str(row[exp_idx]).strip() if exp_idx is not None and exp_idx < len(row) else ''

        def _get_val(k):
            idx = mapping.get(k)
            return str(row[idx]).strip() if idx is not None and idx < len(row) else ''

        top = _get_val('topic')
        subtop = _get_val('subtopic')
        yr = _get_val('year')
        et = _get_val('exam_type')
        subj = _get_val('subject')
        p_num = _get_val('paper_number')
        q_type = _get_val('question_type')
        src = _get_val('source')
        bid = _get_val('batch_id')

        if not first_meta and (et or subj or yr or p_num):
            first_meta = {'exam_type': et, 'subject': subj, 'year': yr, 'paper_number': p_num}

        options_list = []
        ans_upper = ans.upper()
        for ltr, text in opts.items():
            if text:
                options_list.append({
                    'text': text,
                    'is_correct': (ans_upper == ltr or ans.strip().lower() == text.strip().lower())
                })

        structured_items.append({
            'question_number': q_num,
            'stem': stem,
            'options': options_list,
            'correct_answer': ans,
            'explanation': exp,
            'topic': top,
            'subtopic': subtop,
            'year': yr,
            'exam_type': et,
            'subject': subj,
            'paper_number': p_num,
            'question_type': q_type or ('theory' if not options_list else 'objective'),
            'source': src,
            'batch_id': bid,
        })

        items_text.append(_format_question_item(q_num, stem, opts, ans, exp))
        q_num += 1

    header_banner = ''
    if first_meta:
        banner_parts = [first_meta.get('exam_type'), first_meta.get('subject'), first_meta.get('year'), first_meta.get('paper_number')]
        header_banner = ' '.join(p for p in banner_parts if p) + '\n\n'

    formatted = header_banner + '\n\n'.join(items_text)
    return Extraction(pages=[formatted] if formatted else [''], structured_items=structured_items)


def extract_txt(path_or_bytes) -> Extraction:
    try:
        text = _to_text(path_or_bytes)
    except Exception as exc:
        raise ExtractionError('unreadable_txt') from exc

    if '\f' in text:
        pages = [clean_text(p) for p in text.split('\f')]
    else:
        pages = [clean_text(text)]

    pages = [p for p in pages if p.strip()] or ['']
    return Extraction(pages=pages)


def extract_json(path_or_bytes) -> Extraction:
    try:
        text = _to_text(path_or_bytes)
        data = json.loads(text)
    except Exception as exc:
        raise ExtractionError('unreadable_json') from exc

    questions_list = []

    def extract_from_list(lst):
        return [item for item in lst if isinstance(item, dict)]

    if isinstance(data, list):
        questions_list = extract_from_list(data)
    elif isinstance(data, dict):
        if 'sample_questions' in data and isinstance(data['sample_questions'], list):
            questions_list = extract_from_list(data['sample_questions'])
        elif 'questions' in data and isinstance(data['questions'], list):
            questions_list = extract_from_list(data['questions'])
        elif 'items' in data and isinstance(data['items'], list):
            questions_list = extract_from_list(data['items'])
        else:
            for key, val in data.items():
                if isinstance(val, list):
                    questions_list = extract_from_list(val)
                    break
                elif isinstance(val, dict):
                    if 'sample_questions' in val and isinstance(val['sample_questions'], list):
                        questions_list = extract_from_list(val['sample_questions'])
                        break
                    elif 'questions' in val and isinstance(val['questions'], list):
                        questions_list = extract_from_list(val['questions'])
                        break

    items_text = []
    structured_items = []
    first_meta = {}
    q_num = 1
    for item in questions_list:
        stem = str(item.get('question') or item.get('stem') or item.get('prompt') or
                   item.get('question_text') or '').strip()
        if not stem:
            continue

        opts = {}
        raw_options = item.get('options')
        ans_from_opts = None
        if isinstance(raw_options, list):
            for i, opt in enumerate(raw_options[:5]):
                letter = 'ABCDE'[i]
                if isinstance(opt, dict):
                    opts[letter] = str(opt.get('text', '')).strip()
                    if opt.get('is_correct'):
                        ans_from_opts = letter
                else:
                    opts[letter] = str(opt).strip()
        else:
            for ltr in ('A', 'B', 'C', 'D', 'E'):
                val = (item.get(f'option_{ltr.lower()}') or item.get(ltr.lower()) or
                       item.get(f'opt_{ltr.lower()}') or item.get(ltr))
                if val is not None:
                    opts[ltr] = str(val).strip()

        ans = str(item.get('answer') or item.get('correct_answer') or item.get('correct') or
                  item.get('key') or ans_from_opts or '').strip()
        exp = str(item.get('explanation') or item.get('reason') or item.get('rationale') or '').strip()

        top = str(item.get('topic') or item.get('strand') or '').strip()
        subtop = str(item.get('subtopic') or item.get('sub_strand') or '').strip()
        yr = str(item.get('year') or '').strip()
        et = str(item.get('exam_type') or item.get('category') or '').strip()
        subj = str(item.get('subject') or item.get('course') or '').strip()
        p_num = str(item.get('paper_number') or item.get('paper_label') or '').strip()
        q_type = str(item.get('question_type') or item.get('type') or '').strip()
        src = str(item.get('source') or item.get('source_attribution') or '').strip()
        bid = str(item.get('batch_id') or item.get('upload_batch') or '').strip()

        if not first_meta and (et or subj or yr or p_num):
            first_meta = {'exam_type': et, 'subject': subj, 'year': yr, 'paper_number': p_num}

        options_list = []
        ans_upper = ans.upper()
        for ltr, text in opts.items():
            if text:
                options_list.append({
                    'text': text,
                    'is_correct': (ans_upper == ltr or ans.strip().lower() == text.strip().lower())
                })

        structured_items.append({
            'question_number': q_num,
            'stem': stem,
            'options': options_list,
            'correct_answer': ans,
            'explanation': exp,
            'topic': top,
            'subtopic': subtop,
            'year': yr,
            'exam_type': et,
            'subject': subj,
            'paper_number': p_num,
            'question_type': q_type or ('theory' if not options_list else 'objective'),
            'source': src,
            'batch_id': bid,
        })

        items_text.append(_format_question_item(q_num, stem, opts, ans, exp))
        q_num += 1

    header_banner = ''
    if first_meta:
        banner_parts = [first_meta.get('exam_type'), first_meta.get('subject'), first_meta.get('year'), first_meta.get('paper_number')]
        header_banner = ' '.join(p for p in banner_parts if p) + '\n\n'

    formatted = header_banner + '\n\n'.join(items_text)
    return Extraction(pages=[formatted] if formatted else [''], structured_items=structured_items)


def extract(path: str, ext: str, on_page=None) -> Extraction:
    ext = (ext or '').lower().lstrip('.')
    max_pages = getattr(settings, 'EXAMBANK_MAX_PAGES', 120)
    if ext == 'pdf':
        return extract_pdf(path, max_pages, on_page)
    if ext == 'docx':
        out = extract_docx(path)
        if on_page:
            on_page(len(out.pages), len(out.pages), False)
        return out
    if ext in ('png', 'jpg', 'jpeg', 'webp'):
        return extract_image(path, on_page)
    if ext == 'csv':
        out = extract_csv(path)
        if on_page:
            on_page(len(out.pages), len(out.pages), False)
        return out
    if ext in ('xlsx', 'xls'):
        out = extract_xlsx(path)
        if on_page:
            on_page(len(out.pages), len(out.pages), False)
        return out
    if ext == 'txt':
        out = extract_txt(path)
        if on_page:
            on_page(len(out.pages), len(out.pages), False)
        return out
    if ext == 'json':
        out = extract_json(path)
        if on_page:
            on_page(len(out.pages), len(out.pages), False)
        return out
    raise ExtractionError('unsupported_type')


_SIGNATURES = {
    'pdf': (b'%PDF',),
    'docx': (b'PK\x03\x04',),
    'xlsx': (b'PK\x03\x04',),
    'zip': (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08'),
    'png': (b'\x89PNG',),
    'jpg': (b'\xff\xd8\xff',),
    'jpeg': (b'\xff\xd8\xff',),
    'webp': (b'RIFF',),
}


def sniff_matches(head: bytes, ext: str) -> bool:
    """The file's first bytes agree with its extension."""
    if not head:
        return False
    ext = (ext or '').lower().lstrip('.')
    if ext in ('txt', 'csv', 'json'):
        if b'\x00' in head:
            return False
        try:
            decoded = head.decode('utf-8')
        except UnicodeDecodeError:
            try:
                decoded = head.decode('ascii')
            except UnicodeDecodeError:
                return False
        if ext == 'json':
            stripped = decoded.lstrip('\ufeff').strip()
            return stripped.startswith('{') or stripped.startswith('[')
        return True
    sigs = _SIGNATURES.get(ext)
    return bool(sigs) and any(head.startswith(s) for s in sigs)


def clean_text(text: str) -> str:
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return re.sub(r'[ \t]+\n', '\n', text)
