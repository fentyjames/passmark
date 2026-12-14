"""Import suggested answers from a JSON file, for review.

    manage.py exambank_import_suggestions answers.json --model "Marking scheme (St. Edward's)"

File: [{"id": "<question uuid>", "letter": "B", "explanation": "...",
        "confidence": "high"}, {"id": ..., "answer": "...", "marking_scheme": "..."}]

Everything is stored as a *suggestion* (ExamQuestion.suggested_answer),
labelled with --model, and must be accepted by a reviewer before it becomes
the key. Verified keys are never touched; existing suggestions are kept
unless --overwrite.
"""
import json

from django.core.management.base import BaseCommand, CommandError

from apps.exambank.services import answers


class Command(BaseCommand):
    help = 'Import suggested answers (stored for review, never applied as the key).'

    def add_arguments(self, parser):
        parser.add_argument('path')
        parser.add_argument('--model', required=True, help='Where the suggestions came from (shown to reviewers)')
        parser.add_argument('--source', default='import')
        parser.add_argument('--overwrite', action='store_true')

    def handle(self, *args, **opts):
        try:
            with open(opts['path'], encoding='utf-8') as fh:
                rows = json.load(fh)
        except (OSError, ValueError) as exc:
            raise CommandError(f'Cannot read {opts["path"]}: {exc}')
        if not isinstance(rows, list):
            raise CommandError('Expected a JSON list.')
        stats = answers.import_suggestions(rows, model=opts['model'][:100], source=opts['source'][:20],
                                           overwrite=opts['overwrite'])
        self.stdout.write(json.dumps(stats))
