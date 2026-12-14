"""Put review flags on exam bank items whose answer can't be trusted yet.

    manage.py exambank_quality_flags            # dry run: lists what would change
    manage.py exambank_quality_flags --apply

Rules (docs/exam_bank.md "Review flags"):

* needs_diagram -- the items named in DIAGRAM_ITEMS (the answer depends on
  a graph/diagram that was never cut out of the scan), while the question
  has no real diagram attached. Attaching one clears the flag.
* needs_transcription -- TRANSCRIPTION_ITEMS: the stored text or options
  don't match the printed paper (e.g. Physics 2011 Q48: no option fits the
  transitions as transcribed).
* missing_map -- Geography items whose stem describes a map ("[Map: ...")
  with no map image attached.
* uncertain_answer -- Literature in English items whose suggested answer is
  marked low confidence (add --all-low-confidence for every subject).

Flags only block: nothing is published, verified, deleted or edited. Each
change is written to the question's review_history. Existing flags stay.
"""
from django.core.management.base import BaseCommand
from django.db.models import Q

from apps.exambank.models import ExamPaperAsset, ExamQuestion
from apps.exambank.services import answers

# (subject, year, paper label contains, question numbers)
DIAGRAM_ITEMS = [
    ('Mathematics', 2013, 'Paper 1', (31, 32, 42, 43)),
    ('Physics', 2011, '', (25, 48)),
]
TRANSCRIPTION_ITEMS = [
    ('Physics', 2011, '', (48,)),
]
NOTE = 'Quality review: answer depends on material that is missing or doubtful.'


def _has_real_diagram(q):
    return bool(q.diagram_id and q.diagram and q.diagram.kind == ExamPaperAsset.KIND_DIAGRAM)


def _items(spec):
    for subject, year, label, numbers in spec:
        qs = ExamQuestion.objects.filter(subject=subject, year=year, question_number__in=numbers)
        if label:
            qs = qs.filter(paper_label__icontains=label)
        yield from qs.select_related('diagram')


class Command(BaseCommand):
    help = 'Flag exam bank items that need a diagram, a transcription check, a map, or a specialist.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Write the flags (default: dry run).')
        parser.add_argument('--all-low-confidence', action='store_true',
                            help='Flag every low-confidence suggestion, not just Literature in English.')

    def handle(self, *args, **opts):
        plan = {}   # pk -> (question, [flags])

        def want(q, flag):
            if flag in (q.review_flags or []):
                return
            plan.setdefault(q.pk, (q, []))[1].append(flag)

        for q in _items(DIAGRAM_ITEMS):
            if not _has_real_diagram(q):
                want(q, ExamQuestion.FLAG_NEEDS_DIAGRAM)
        for q in _items(TRANSCRIPTION_ITEMS):
            want(q, ExamQuestion.FLAG_NEEDS_TRANSCRIPTION)
        for q in ExamQuestion.objects.filter(subject='Geography', stem__istartswith='[Map').select_related('diagram'):
            if not _has_real_diagram(q):
                want(q, ExamQuestion.FLAG_MISSING_MAP)
        low = ExamQuestion.objects.filter(suggested_answer__icontains='"confidence": "low"') \
            .exclude(answer_status=ExamQuestion.ANSWER_VERIFIED)
        if not opts['all_low_confidence']:
            low = low.filter(Q(subject='Literature in English'))
        for q in low:
            want(q, ExamQuestion.FLAG_UNCERTAIN_ANSWER)

        for q, flags in plan.values():
            self.stdout.write(f'{q.subject} {q.year or ""} {q.paper_label} Q{q.question_number}: + {", ".join(flags)}')
            if opts['apply']:
                answers.set_flags(q, None, add=flags, note=NOTE)
        verb = 'Flagged' if opts['apply'] else 'Would flag (dry run; add --apply)'
        self.stdout.write(self.style.SUCCESS(f'{verb}: {len(plan)} questions.'))
