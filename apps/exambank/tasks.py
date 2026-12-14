"""Background extraction of uploaded examination papers."""
import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

STALE_PROCESSING_MINUTES = 30


@shared_task(ignore_result=True)
def process_exam_paper_task(paper_id):
    from .models import ExamPaper
    from .services.pipeline import process_paper
    paper = ExamPaper.objects.filter(pk=paper_id).first()
    if paper is None or paper.status not in (ExamPaper.STATUS_QUEUED, ExamPaper.STATUS_PROCESSING):
        return
    process_paper(paper)


@shared_task(ignore_result=True)
def run_exambank_job(job_id):
    """services/jobs.py: reading a paper again, AI answers / second opinions."""
    from .services.jobs import run
    run(job_id)


@shared_task(ignore_result=True)
def sweep_queued_exam_papers():
    """Beat safety net: re-queue papers stuck queued, or processing for longer
    than STALE_PROCESSING_MINUTES (a worker that died mid-run), and close exam
    sessions whose time ran out (services/sessions.expire_due; reads also do
    this lazily, so the 15-minute beat is only a backstop)."""
    from .models import ExamPaper
    cutoff = timezone.now() - timezone.timedelta(minutes=STALE_PROCESSING_MINUTES)
    stuck = ExamPaper.objects.filter(status=ExamPaper.STATUS_QUEUED, created_at__lt=cutoff) | \
        ExamPaper.objects.filter(status=ExamPaper.STATUS_PROCESSING, updated_at__lt=cutoff)
    from .services.jobs import expire_stale
    expire_stale()   # a job whose runner died first gives its paper back
    try:
        from .services.sessions import expire_due
        expire_due()   # exams past deadline + grace are submitted (reason time_up)
    except Exception:
        logger.exception('Exam session sweep failed')
    for pid in stuck.values_list('pk', flat=True)[:20]:
        if ExamPaper.objects.filter(pk=pid, jobs__status__in=('queued', 'running')).exists():
            continue   # a reviewer's "read again" job owns it
        ExamPaper.objects.filter(pk=pid).update(status=ExamPaper.STATUS_QUEUED)
        process_exam_paper_task.delay(str(pid))


def dispatch_processing(paper):
    """Queue extraction. With no reachable broker (a plain runserver box) run
    it now when EXAMBANK_INLINE_FALLBACK is on, else leave it queued for
    `manage.py process_exam_papers` / the beat sweep."""
    try:
        process_exam_paper_task.delay(str(paper.pk))
        return 'queued'
    except Exception:
        logger.warning('Celery unavailable; exam paper %s not queued', paper.pk)
    if getattr(settings, 'EXAMBANK_INLINE_FALLBACK', False):
        from .services.pipeline import process_paper
        process_paper(paper)
        return 'inline'
    return 'pending'
