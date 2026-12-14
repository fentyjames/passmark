"""What a viewer can sit on /exams/practice/: exam -> subject -> year -> paper.

catalog(user) counts only **published**, auto-markable past-paper questions
in the viewer's scope (practice.student_scope_q: national rows + the
viewer's own organisation). Each subject also says whether practice/mock
questions exist (published AI-generated bank items, the built-in national
set, generated maths questions, school banks) through the existing
exam_simulator.available_subjects / question_pool_size, so a subject with no
past paper yet shows as `mock_only`. Empty entries are never listed.

Cached per viewer scope for CACHE_SECONDS (a publish shows up within that).
"""
from django.core.cache import cache
from django.db.models import Count

from ..models import EXAM_TYPE_CHOICES, ExamQuestion
from .practice import student_scope_q

CACHE_SECONDS = 60


def _cache_key(user):
    if user is not None and getattr(user, 'is_authenticated', False):
        return f'exambank:catalog:u:{user.pk}'
    return 'exambank:catalog:anon'


def _builtin_topics(exam_type, subject):
    """Topic names the built-in national set and the generators cover (they
    are what a topic filter on a practice/mock set can actually match)."""
    from .generators import get_generator_topics
    from .simulator import BUILTIN_NATIONAL_QUESTIONS
    names = {it['strand'] for it in BUILTIN_NATIONAL_QUESTIONS.get(exam_type, {}).get(subject, []) if it.get('strand')}
    try:
        names.update(get_generator_topics(exam_type, subject))
    except Exception:   # pragma: no cover - a broken topic bank must not hide the catalogue
        pass
    return names


def _build(user):
    from .simulator import available_subjects, question_pool_size
    rows = (ExamQuestion.objects.filter(student_scope_q(user), status=ExamQuestion.STATUS_PUBLISHED,
                                        question_type__in=ExamQuestion.AUTO_MARKED,
                                        origin__in=ExamQuestion.AUTHENTIC_ORIGINS)
            .values('exam_type', 'subject', 'year', 'paper_label', 'paper_id').annotate(n=Count('id')))
    topic_rows = (ExamQuestion.objects.filter(student_scope_q(user), status=ExamQuestion.STATUS_PUBLISHED,
                                              question_type__in=ExamQuestion.AUTO_MARKED)
                  .exclude(topic='').values_list('exam_type', 'subject', 'topic').distinct())
    bank_topics = {}
    for et, subj_name, topic in topic_rows[:5000]:
        bank_topics.setdefault((et, (subj_name or '').strip().lower()), set()).add(topic)
    tree = {}
    for r in rows:
        subjects = tree.setdefault(r['exam_type'], {})
        key = (r['subject'] or '').strip().lower()
        if not key:
            continue
        subj = subjects.setdefault(key, {'subject': r['subject'], 'published': 0, 'years': {}})
        subj['published'] += r['n']
        if r['year'] is None:
            continue
        year = subj['years'].setdefault(r['year'], {'year': r['year'], 'published': 0, 'papers': {}})
        year['published'] += r['n']
        pkey = (r['paper_label'] or '').strip().lower()
        paper = year['papers'].setdefault(pkey, {'paper_label': r['paper_label'] or '', 'published': 0,
                                                 'paper_ids': set()})
        paper['published'] += r['n']
        if r['paper_id']:
            paper['paper_ids'].add(str(r['paper_id']))

    out = []
    for exam_type, label in EXAM_TYPE_CHOICES:
        subjects = tree.get(exam_type, {})
        names = {k: v['subject'] for k, v in subjects.items()}
        for name in available_subjects(exam_type, user):
            names.setdefault(name.strip().lower(), name)
        subj_out = []
        for key in sorted(names, key=lambda k: names[k].lower()):
            found = subjects.get(key, {'subject': names[key], 'published': 0, 'years': {}})
            pool = question_pool_size(exam_type, found['subject'], user)
            mock = bool(pool['national'] or pool['generated'] or pool['school'] or pool['ai'])
            if not found['published'] and not mock:
                continue
            years = []
            for y in sorted(found['years'].values(), key=lambda v: -v['year']):
                papers = [{'paper_label': p['paper_label'], 'published': p['published'],
                           'paper_id': next(iter(p['paper_ids'])) if len(p['paper_ids']) == 1 else None}
                          for p in sorted(y['papers'].values(), key=lambda v: v['paper_label'].lower())]
                years.append({'year': y['year'], 'published': y['published'], 'papers': papers})
            topics = set(bank_topics.get((exam_type, key), ()))
            topics.update(_builtin_topics(exam_type, found['subject']))
            subj_out.append({'subject': found['subject'], 'published': found['published'],
                             'topics': sorted(topics, key=str.lower),
                             'ai_published': pool['ai'], 'mock': mock,
                             'mock_only': not found['published'], 'years': years})
        if subj_out:
            out.append({'exam_type': exam_type, 'label': label, 'subjects': subj_out})
    return out


def catalog(user):
    """[{exam_type, label, allowed, subjects: [{subject, published, ai_published, mock,
    mock_only, topics: [str], years: [{year, published, papers: [{paper_label, published, paper_id}]}]}]}]."""
    key = _cache_key(user)
    data = cache.get(key)
    if data is None:
        data = _build(user)
        cache.set(key, data, CACHE_SECONDS)
    allowed = None
    if user is not None and getattr(user, 'is_authenticated', False):
        from apps.accounts.levels import allowed_exam_types
        allowed = set(allowed_exam_types(user))
    return [dict(e, allowed=allowed is None or e['exam_type'] in allowed) for e in data]
