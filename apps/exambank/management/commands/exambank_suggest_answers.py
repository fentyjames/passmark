"""Fill in suggested answers with the local model (Ollama), for review.

    manage.py exambank_suggest_answers --paper <id>       # one paper
    manage.py exambank_suggest_answers --subject Biology --limit 50
    manage.py exambank_suggest_answers --all              # every draft without an answer

Suggestions are stored in ExamQuestion.suggested_answer only — never as the
key. A reviewer accepts or corrects each one on /admin-tools/exam-bank/
before it can be published. Resumable: questions that already have a
suggestion or a verified key are skipped (--redo replaces suggestions).
On a CPU-only host expect roughly 20–60 s per question.
"""
import time

from django.core.management.base import BaseCommand, CommandError

from apps.exambank.models import ExamQuestion
from apps.exambank.services import answers


class Command(BaseCommand):
    help = 'Generate AI-suggested answers (local model only) for review. Never publishes or verifies.'

    def add_arguments(self, parser):
        parser.add_argument('--paper')
        parser.add_argument('--subject')
        parser.add_argument('--all', action='store_true')
        parser.add_argument('--limit', type=int, default=0)
        parser.add_argument('--model', help='Ollama model name (default: Security settings → AI tutor)')
        parser.add_argument('--redo', action='store_true', help='Replace existing suggestions')

    def handle(self, *args, **opts):
        if not (opts['paper'] or opts['subject'] or opts['all']):
            raise CommandError('Pick --paper, --subject or --all.')
        qs = ExamQuestion.objects.exclude(status=ExamQuestion.STATUS_REJECTED).exclude(
            answer_status=ExamQuestion.ANSWER_VERIFIED)
        if opts['paper']:
            qs = qs.filter(paper_id=opts['paper'])
        if opts['subject']:
            qs = qs.filter(subject__iexact=opts['subject'])
        if not opts['redo']:
            qs = qs.filter(suggested_answer={})
        qs = qs.order_by('paper_id', 'question_number')
        if opts['limit']:
            qs = qs[:opts['limit']]
        done = failed = 0
        for q in qs:
            if q.has_answer and not opts['redo']:
                continue
            t0 = time.monotonic()
            r = answers.suggest_with_local_model(q, model=opts['model'])
            took = time.monotonic() - t0
            if r['ok']:
                done += 1
                s = r['suggestion']
                self.stdout.write(f"{q.source_label} #{q.question_number}: {s.get('letter') or 'theory'} "
                                  f"({s.get('confidence') or '?'}) {took:.0f}s")
            else:
                failed += 1
                self.stdout.write(f"{q.source_label} #{q.question_number}: {r['code']} {took:.0f}s")
                if r['code'] == 'ai_unavailable' and failed >= 3 and not done:
                    raise CommandError('The local model is not reachable.')
        self.stdout.write(self.style.SUCCESS(f'{done} suggested, {failed} failed.'))
