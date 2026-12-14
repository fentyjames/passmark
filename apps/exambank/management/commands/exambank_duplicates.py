"""Re-check "possible duplicate" flags with the option-aware rule.

    manage.py exambank_duplicates                 # dry run: classify every open flag
    manage.py exambank_duplicates --json out.json # full pair report
    manage.py exambank_duplicates --apply         # clear flags the new rule disproves

A flag is cleared only when both questions have options and they share less
than half of them (dedupe.options_differ) — the same stem reused for a run of
different items. Nothing is deleted, rejected or merged; every remaining
flag stays for a person to decide on the review page. Flags a person has
already reviewed are never touched.
"""
import json

from django.core.management.base import BaseCommand

from apps.accounts.audit_chain import record_admin_action
from apps.exambank.models import ExamQuestion
from apps.exambank.services import dedupe


def classify(q, d):
    if dedupe.options_differ(q.options, d.options):
        return 'different_options'
    if dedupe.normalize(q.stem) == dedupe.normalize(d.stem):
        return 'same_text' if q.paper_id != d.paper_id else 'same_text_same_paper'
    return 'similar_text'


class Command(BaseCommand):
    help = 'Re-check possible-duplicate flags (dry run unless --apply). Never deletes questions.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--json', dest='json_path')

    def handle(self, *args, **opts):
        rows = (ExamQuestion.objects.filter(duplicate_of__isnull=False, duplicate_review='')
                .select_related('duplicate_of', 'paper', 'duplicate_of__paper'))
        pairs, counts, cleared = [], {}, []
        for q in rows:
            d = q.duplicate_of
            kind = classify(q, d)
            counts[kind] = counts.get(kind, 0) + 1
            pairs.append({'kind': kind, 'id': str(q.pk), 'number': q.question_number, 'source': q.source_label,
                          'stem': q.stem[:200], 'options': [o.get('text', '') for o in q.options],
                          'duplicate_of': {'id': str(d.pk), 'number': d.question_number, 'source': d.source_label,
                                           'stem': d.stem[:200], 'options': [o.get('text', '') for o in d.options]}})
            if opts['apply'] and kind == 'different_options':
                cleared.append(str(q.pk))
        if cleared:
            ExamQuestion.objects.filter(pk__in=cleared).update(duplicate_of=None)
            record_admin_action(None, 'EXAMBANK_DUPLICATE_RECHECK', 'exam_question', '',
                                extra={'cleared': len(cleared), 'question_ids': cleared[:500],
                                       'rule': 'options share < 50%'})
        summary = {'open_flags': len(pairs), 'by_kind': counts, 'cleared': len(cleared),
                   'mode': 'apply' if opts['apply'] else 'dry-run'}
        if opts['json_path']:
            with open(opts['json_path'], 'w', encoding='utf-8') as fh:
                json.dump({'summary': summary, 'pairs': pairs}, fh, indent=1, ensure_ascii=False)
        self.stdout.write(json.dumps(summary))
