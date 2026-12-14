"""Turn the text of an examination paper into question records.

Handles the layouts WAEC/BECE/NPSE objective papers use:

    SECTION A  Answer all questions.          -> instructions for what follows
    1. Simplify 2x + 3x.                      -> a question
       A. 5x   B. 6x   C. 5x²  D. x           -> options (inline or one per line)
    2. Which of these ...
       (A) ...                                -> "(A)", "A.", "A)" option styles
    ANSWERS / ANSWER KEY / MARKING SCHEME     -> "1. A  2. C", "1-A", "1) A"
    Answer: C  (inside an item)               -> per-question answer

Structured items keep their "(a) … (b) …" parts in the stem. The parser
never guesses an answer: an MCQ without a key stays unanswered and the
review page asks for one.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

_Q_START = re.compile(r'^\s*(?:q(?:uestion)?\.?\s*)?(\d{1,3})\s*[.)]\s+(\S.*)$', re.I)
_Q_START_BARE = re.compile(r'^\s*(?:q(?:uestion)?\.?\s*)?(\d{1,3})\s*[.)]\s*$', re.I)
# "A," is accepted for "A." — a common OCR misread; the letter must still be
# the next expected one, so a sentence starting "A, …" mid-stem is not split.
_OPT_LINE = re.compile(r'^\s*(?:\(([A-Ea-e])\)|([A-E])\s*[.),]|([a-e])\s*[.)])\s*(.*)$')
_INLINE_OPT = re.compile(r'(?:(?<=\s)|^)(?:\(([A-E])\)|([A-E])[.)])\s+')
_SECTION = re.compile(r'^\s*(section|part)\s+[A-Z0-9IVX]{1,4}\b.*$', re.I)
_INSTRUCTION = re.compile(r'\b(answer (all|any|only)|instructions?|each question is followed by|'
                          r'choose the (correct|best)|read the (following|passage)|time allowed)\b', re.I)
# A numbered line before any question that reads like a rubric item
# ("1. Answer all questions", "2. Write your name …") is an instruction, not
# question 1/2. Once questions have started, a numbered line is a question
# even when its stem sounds like an instruction ("6. Read the following
# passage…", "21. Choose the word…") — see test_exambank_parser_regressions.
_RUBRIC_START = re.compile(r'^\s*(answer\s+(all|any|only|one|two|three|four|five|\w+\s+questions?)\b|'
                           r'write\s+(your|on|in)\b|do\s+not\b|time\s+allowed|all\s+questions\b|'
                           r'each\s+question\b|you\s+are\s+(advised|required)|candidates?\b|instructions?\b|'
                           r'use\s+(a|an|the|only)\b|show\s+all\b|credit\s+will)', re.I)
_KEY_HEADING = re.compile(r'^\s*(answers?|answer\s*key|key\s*to\s*questions|marking\s*scheme|'
                          r'objective\s*answers|solutions?)\s*[:.]?\s*$', re.I)
_KEY_PAIR = re.compile(r'(\d{1,3})\s*[.):\-–]?\s*\(?([A-Ea-e])\)?(?![\w])')
_INLINE_ANSWER = re.compile(r'^\s*(?:ans(?:wer)?|correct answer)\s*[:\-]\s*\(?([A-Ea-e])\)?\s*\.?\s*$', re.I)
_PAGE_FURNITURE = re.compile(r'^\s*(page\s*\d+(\s*of\s*\d+)?|\d{1,3}|turn over|-+\s*\d+\s*-+)\s*$', re.I)

LETTERS = 'ABCDE'


@dataclass
class ParsedQuestion:
    number: int
    stem: str
    page: int
    options: List[Dict] = field(default_factory=list)
    instructions: str = ''
    answer_letter: str = ''
    explanation: str = ''
    correct_answer: str = ''

    def as_dict(self):
        return {'number': self.number, 'stem': self.stem, 'page': self.page,
                'options': self.options, 'instructions': self.instructions,
                'answer_letter': self.answer_letter, 'explanation': self.explanation,
                'correct_answer': self.correct_answer}


def _split_key_section(lines):
    """(body_lines, key_lines): the key starts at the last answer-key heading
    that is followed by at least three "n letter" pairs."""
    for i in range(len(lines) - 1, -1, -1):
        if _KEY_HEADING.match(lines[i][1]):
            tail = ' '.join(t for _, t in lines[i + 1:])
            if len(_KEY_PAIR.findall(tail)) >= 3:
                return lines[:i], lines[i + 1:]
    return lines, []


def parse_answer_key(text: str) -> Dict[int, str]:
    return {int(n): letter.upper() for n, letter in _KEY_PAIR.findall(text or '')}


def _split_inline_options(text: str):
    """'What is 2+2? A. 3 B. 4 C. 5' -> ('What is 2+2?', ['3', '4', '5']) when
    the letters appear in order starting at A; else (text, [])."""
    marks = list(_INLINE_OPT.finditer(text))
    seq, expected = [], 0
    for m in marks:
        letter = m.group(1) or m.group(2)
        if expected < len(LETTERS) and letter == LETTERS[expected]:
            seq.append(m)
            expected += 1
    if len(seq) < 2:
        return text, []
    stem = text[:seq[0].start()].strip()
    opts = []
    for i, m in enumerate(seq):
        end = seq[i + 1].start() if i + 1 < len(seq) else len(text)
        opts.append(text[m.end():end].strip())
    return stem, opts


def parse_paper(pages: List[str]) -> Dict:
    """pages -> {'questions': [ParsedQuestion…], 'answer_key': {n: letter},
    'instructions': [str…]}"""
    lines = []
    for pno, page in enumerate(pages, start=1):
        for raw in (page or '').splitlines():
            t = raw.replace(' ', ' ').rstrip()
            if t.strip() and not _PAGE_FURNITURE.match(t):
                lines.append((pno, t))

    body, key_lines = _split_key_section(lines)
    answer_key = parse_answer_key(' '.join(t for _, t in key_lines))

    questions: List[ParsedQuestion] = []
    cur: Optional[ParsedQuestion] = None
    section_instr: List[str] = []
    all_instr: List[str] = []
    collecting_instr = False
    pending_number = None  # "12." alone on a line; the stem follows

    def close():
        nonlocal cur
        if cur is not None:
            cur.stem = re.sub(r'\s+', ' ', cur.stem).strip()
            for o in cur.options:
                o['text'] = re.sub(r'\s+', ' ', o['text']).strip()
            cur.options = [o for o in cur.options if o['text']]
            if cur.stem:
                questions.append(cur)
        cur = None

    for pno, text in body:
        stripped = text.strip()

        if _SECTION.match(stripped):
            close()
            section_instr = [stripped]
            all_instr.append(stripped)
            collecting_instr = True
            continue
        last_no = questions[-1].number if questions else (cur.number if cur else 0)
        if cur is not None:
            last_no = cur.number

        def plausible(n):
            return (last_no == 0 and n <= 5) or last_no < n <= last_no + 3

        m = _Q_START.match(stripped)
        is_rubric_item = bool(m and last_no == 0 and _RUBRIC_START.match(m.group(2)))
        starts_question = bool(m and plausible(int(m.group(1))) and not is_rubric_item)

        if is_rubric_item or (cur is None and pending_number is None and not starts_question
                              and _INSTRUCTION.search(stripped)):
            if not collecting_instr:
                section_instr = []
            section_instr.append(stripped)
            all_instr.append(stripped)
            collecting_instr = True
            continue

        m_bare = _Q_START_BARE.match(stripped)
        if m_bare and plausible(int(m_bare.group(1))):
            close()
            pending_number = int(m_bare.group(1))
            collecting_instr = False
            continue

        if starts_question:
            close()
            collecting_instr = False
            number, rest = int(m.group(1)), m.group(2)
            stem, inline = _split_inline_options(rest)
            cur = ParsedQuestion(number=number, stem=stem, page=pno, instructions=' '.join(section_instr))
            cur.options = [{'text': o, 'is_correct': False} for o in inline]
            continue

        if pending_number is not None:
            stem, inline = _split_inline_options(stripped)
            cur = ParsedQuestion(number=pending_number, stem=stem, page=pno,
                                 instructions=' '.join(section_instr))
            cur.options = [{'text': o, 'is_correct': False} for o in inline]
            pending_number = None
            continue

        if cur is None:
            if collecting_instr:
                section_instr.append(stripped)
                all_instr.append(stripped)
            continue

        exp_m = re.match(r'^\s*(?:exp(?:lanation)?|reason|rationale)\s*[:\-]\s*(.*)$', stripped, re.I)
        if exp_m:
            cur.explanation = exp_m.group(1).strip()
            continue

        a = _INLINE_ANSWER.match(stripped)
        if a:
            cur.answer_letter = a.group(1).upper()
            cur.correct_answer = a.group(1).upper()
            continue

        ans_m = re.match(r'^\s*(?:ans(?:wer)?|correct answer)\s*[:\-]\s*(.*)$', stripped, re.I)
        if ans_m:
            ans_val = ans_m.group(1).strip().strip('.')
            if len(ans_val) == 1 and ans_val.upper() in LETTERS:
                cur.answer_letter = ans_val.upper()
                cur.correct_answer = ans_val.upper()
            else:
                cur.correct_answer = ans_val
            continue

        o = _OPT_LINE.match(stripped)
        if o:
            paren_lower = o.group(1) and o.group(1).islower()
            letter = (o.group(1) or o.group(2) or o.group(3) or '').upper()
            expected = LETTERS[len(cur.options)] if len(cur.options) < len(LETTERS) else None
            # "(a)" with a lowercase letter is a structured sub-part, not an option.
            if not paren_lower and letter == expected:
                first, inline = _split_inline_options(f'{letter}. {o.group(4)}')
                if inline:
                    cur.options.extend({'text': t, 'is_correct': False} for t in inline)
                else:
                    cur.options.append({'text': o.group(4), 'is_correct': False})
                continue

        if cur.options:
            cur.options[-1]['text'] += ' ' + stripped
        else:
            stem_more, inline = _split_inline_options(stripped)
            cur.stem += ' ' + stem_more
            if inline:
                cur.options = [{'text': t, 'is_correct': False} for t in inline]
    close()

    for q in questions:
        letter = q.answer_letter or answer_key.get(q.number, '')
        idx = LETTERS.find(letter) if letter else -1
        if 0 <= idx < len(q.options):
            q.options[idx]['is_correct'] = True
            q.answer_letter = letter
            if not q.correct_answer:
                q.correct_answer = letter
        else:
            q.answer_letter = ''

    return {'questions': questions, 'answer_key': answer_key, 'instructions': all_instr}
