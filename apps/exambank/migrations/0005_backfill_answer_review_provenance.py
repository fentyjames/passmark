"""Backfill the fields added in 0004. Only the new columns are written;
question text, options, answers and diagram links are left as they are.

* answer_status/answer_source from what each row already holds:
  published/approved rows with a key stay publishable ('verified'); other
  rows with a key are 'unverified' (publishing records who checked them).
* provenance snapshot from the paper, and the printed number for theory
  items transcribed as "[Paper 2 No. 3] …" / "[Part II No. 1] …".
* assets that are a whole scanned page (portrait, downscaled to the stored
  maximum) become kind='page_scan' so they are not shown to students as a
  diagram.
"""
import re

from django.db import migrations

_LABEL = re.compile(r'^\[((?:Paper(?:\s+\d+)?|Part\s+[IVX]+)\s+No\.\s*\d+[^\]]*)\]')
MAX_SIDE = 900


def _has_answer(q):
    if q.question_type in ('mcq', 'true_false'):
        return any(o.get('is_correct') for o in (q.options or []))
    return bool((q.correct_answer or '').strip())


def forwards(apps, schema_editor):
    Q = apps.get_model('exambank', 'ExamQuestion')
    A = apps.get_model('exambank', 'ExamPaperAsset')

    for a in A.objects.all().iterator():
        w, h = a.width or 0, a.height or 0
        if h and max(w, h) >= MAX_SIDE and 0.55 <= w / h <= 0.85:
            a.kind = 'page_scan'
            a.save(update_fields=['kind'])

    for q in Q.objects.select_related('paper').iterator():
        fields = []
        if _has_answer(q):
            q.answer_status = 'verified' if q.status in ('published', 'approved') else 'unverified'
            q.answer_source = {'ai_generated': 'ai_generated', 'teacher': 'teacher'}.get(q.origin, 'paper_key')
            fields += ['answer_status', 'answer_source']
        p = q.paper
        if p is not None:
            q.sitting = p.sitting or ''
            q.paper_label = (p.paper_label or '')[:100]
            q.source_paper_sha256 = p.file_sha256 or ''
            fields += ['sitting', 'paper_label', 'source_paper_sha256']
        m = _LABEL.match(q.stem or '')
        if m:
            q.original_label = m.group(1)[:60]
            fields.append('original_label')
        if fields:
            q.save(update_fields=fields)


def backwards(apps, schema_editor):
    pass  # the 0004 columns are dropped on reverse; nothing else was changed


class Migration(migrations.Migration):
    dependencies = [('exambank', '0004_answer_review_provenance')]
    operations = [migrations.RunPython(forwards, backwards)]
