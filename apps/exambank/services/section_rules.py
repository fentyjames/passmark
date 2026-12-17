"""Choice rules for written papers, e.g. "answer any 2 of questions 1-4".

A rule is ``{"label": str, "questions": [int], "answer": int | None}``;
``answer`` None (or "all") means every listed question must be answered.
"""


def validate(rules, question_numbers):
    """Return the normalised rules, or raise ``ValueError(code)``."""
    if rules in (None, ''):
        return []
    if not isinstance(rules, list):
        raise ValueError('rules_not_list')
    known = set(question_numbers)
    seen = set()
    out = []
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError('rule_not_object')
        qs = rule.get('questions')
        if not isinstance(qs, list) or not qs:
            raise ValueError('rule_needs_questions')
        try:
            qs = [int(n) for n in qs]
        except (TypeError, ValueError):
            raise ValueError('rule_needs_questions')
        for n in qs:
            if n not in known:
                raise ValueError('unknown_question')
            if n in seen:
                raise ValueError('question_in_two_sections')
            seen.add(n)
        answer = rule.get('answer')
        if answer in (None, 'all'):
            answer = None
        else:
            if isinstance(answer, bool):
                raise ValueError('bad_answer_count')
            try:
                answer = int(answer)
            except (TypeError, ValueError):
                raise ValueError('bad_answer_count')
            if answer < 1:
                raise ValueError('bad_answer_count')
            if answer > len(qs):
                raise ValueError('answer_exceeds_questions')
        out.append({'label': str(rule.get('label') or '').strip(), 'questions': qs, 'answer': answer})
    return out


def limit_for(rules, question_number):
    """(section label, max questions to answer or None = all) for a question."""
    for rule in rules or []:
        if question_number in rule.get('questions', ()):
            return rule.get('label', ''), rule.get('answer')
    return '', None
