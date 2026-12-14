"""Parser regressions found while importing the 2011–2013 WASSCE papers.

English Language 2011 Paper 1, question 6: a numbered question whose stem
starts with an instruction-like phrase ("Read the following passage…")
straight after a SECTION header was swallowed as section instructions, so
the comprehension question and its passage were lost.
"""
from apps.exambank.services.parser import parse_paper

ENGLISH_P1 = """WASSCE NOVEMBER 2011 ENGLISH LANGUAGE 1 (Essay)
SECTION A ESSAY (50 marks). Answer one question only from this section.
5. Write a story that illustrates the saying: "You reap what you sow."
SECTION B COMPREHENSION (40 marks). Answer all the questions in this section.
6. Read the following passage carefully and answer the questions on it.
A gorgeous man wearing a business suit popped into my office one morning.
(a) What rank does the writer have in the school?
(b) What was Aboki's real intention in visiting the school?
SECTION C SUMMARY (30 marks)
7. Read the following passage carefully and answer the questions on it.
Many young people today spend hours on their phones.
(a) In three sentences, one for each, summarize the effects.
"""


def test_english_p1_q6_read_the_following_after_section_header_is_a_question():
    qs = parse_paper([ENGLISH_P1])['questions']
    assert [q.number for q in qs] == [5, 6, 7]
    q6 = qs[1]
    assert q6.stem.startswith('Read the following passage carefully')
    assert 'gorgeous man' in q6.stem and "(b) What was Aboki's real intention" in q6.stem
    assert 'SECTION B COMPREHENSION' in q6.instructions
    # The question line itself is not repeated as an instruction.
    assert 'Read the following' not in q6.instructions
    assert qs[2].stem.startswith('Read the following passage') and 'SECTION C' in qs[2].instructions


def test_choose_the_stem_after_section_header_is_a_question():
    text = ("SECTION B\nIn each of questions 2 to 3, choose the option nearest in meaning.\n"
            "2. Choose the word that best completes the sentence: He ___ home.\n"
            "A. go B. goes C. going D. gone\n"
            "3. The man was very _candid_.\nA. frank B. rude C. shy D. calm\n")
    # Numbering continues from an earlier page, as in a real paper.
    pages = ['1. Last item of section A.\nA. a\nB. b\n', text]
    qs = parse_paper(pages)['questions']
    assert [q.number for q in qs] == [1, 2, 3]
    assert qs[1].stem.startswith('Choose the word') and len(qs[1].options) == 4
    assert 'choose the option nearest in meaning' in qs[2].instructions


def test_numbered_rubric_before_any_question_stays_an_instruction():
    """'1. Answer all questions' in a rubric list at the top of a paper is
    not question 1 — the guard that the old ordering provided is kept."""
    text = ("INSTRUCTIONS\n1. Answer all questions.\n2. Write your name on the answer sheet.\n"
            "SECTION A\n1. Simplify 2x + 3x.\nA. 5x B. 6x C. 5x² D. x\n")
    qs = parse_paper([text])['questions']
    assert len(qs) == 1 and qs[0].stem == 'Simplify 2x + 3x.'


def test_ocr_comma_after_option_letter():
    """Tesseract often reads 'A.' as 'A,' on scanned WASSCE pages."""
    # The first question of a paper must be numbered 1-5 (parse_paper's plausibility rule).
    text = ("1. A piece of land was offered for N2,100,000.00. Find the new price.\n"
            "A, N900,000.00\nB. N1,100,000.00\nC, N1,600,000.00\nD. N1,800,000.00\n")
    q = parse_paper([text])['questions'][0]
    assert [o['text'] for o in q.options] == ['N900,000.00', 'N1,100,000.00', 'N1,600,000.00', 'N1,800,000.00']


def test_bare_number_line_then_read_the_following():
    text = ("SECTION B\nAnswer all the questions in this section.\n6.\n"
            "Read the following passage and answer the questions.\nThe rain fell all night.\n")
    qs = parse_paper(['5. Earlier item.\nA. a\nB. b\n', text])['questions']
    assert [q.number for q in qs] == [5, 6] and 'The rain fell all night' in qs[1].stem
