"""Report missing/incomplete questions per paper; optionally recover lost ones.

    manage.py exambank_audit                     # dry run, summary table
    manage.py exambank_audit --json report.json  # full structured report
    manage.py exambank_audit --apply             # add recoverable questions as drafts

--apply never edits, replaces or deletes an existing question
(services/recovery.py); new rows are drafts and exact duplicates are skipped.
"""
import json

from django.core.management.base import BaseCommand

from apps.exambank.models import ExamPaper
from apps.exambank.services import recovery


class Command(BaseCommand):
    help = 'Audit exam papers for lost or incomplete questions (dry run unless --apply).'

    def add_arguments(self, parser):
        parser.add_argument('--paper', help='Only this paper id')
        parser.add_argument('--apply', action='store_true', help='Add recoverable questions as drafts')
        parser.add_argument('--json', dest='json_path', help='Write the full report to this file')

    def handle(self, *args, **opts):
        papers = ExamPaper.objects.order_by('exam_type', 'subject', 'year')
        if opts['paper']:
            papers = papers.filter(pk=opts['paper'])
        reports, created = [], 0
        for paper in papers:
            if opts['apply']:
                res = recovery.recover_paper(paper)
                created += res['created']
                rep = recovery.audit_paper(paper)
                rep['recovered_now'] = res['created']
            else:
                rep = recovery.audit_paper(paper)
            reports.append(rep)
            self.stdout.write(
                f"{rep['title'][:48]:48} filed={rep['filed']:3} recoverable={len(rep['recoverable'])} "
                f"changed={len(rep['changed_text'])} gaps={rep['number_gaps'][:10]} "
                f"incomplete={len(rep['incomplete'])} notes={len(rep['notes'])}")
        summary = {
            'papers': len(reports),
            'recoverable': sum(len(r['recoverable']) for r in reports),
            'changed_text': sum(len(r['changed_text']) for r in reports),
            'number_gaps': sum(len(r['number_gaps']) for r in reports),
            'incomplete': sum(len(r['incomplete']) for r in reports),
            'recovered': created,
            'mode': 'apply' if opts['apply'] else 'dry-run',
        }
        if opts['json_path']:
            with open(opts['json_path'], 'w', encoding='utf-8') as fh:
                json.dump({'summary': summary, 'papers': reports}, fh, indent=1, ensure_ascii=False)
        self.stdout.write(self.style.SUCCESS(json.dumps(summary)))
