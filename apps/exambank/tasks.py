"""Background extraction of uploaded examination papers."""
import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

STALE_PROCESSING_MINUTES = 30


HEARTBEAT_SECONDS = 60


@shared_task(ignore_result=True)
def process_exam_paper_task(paper_id):
    import time

    from .models import ExamPaper
    from .services.pipeline import process_paper

    # Atomic claim: only one worker moves QUEUED -> PROCESSING. A duplicate
    # delivery, or a sweep re-queue racing a live run, finds nothing to claim.
    # (A paper left PROCESSING by a dead worker is handed back by the sweep.)
    claimed = ExamPaper.objects.filter(pk=paper_id, status=ExamPaper.STATUS_QUEUED).update(
        status=ExamPaper.STATUS_PROCESSING, updated_at=timezone.now(),
    )
    if not claimed:
        return
    paper = ExamPaper.objects.get(pk=paper_id)

    last_beat = [time.monotonic()]

    def heartbeat(**_kw):
        # Keep updated_at fresh during long OCR so the sweep's stale-PROCESSING
        # rule doesn't hand a live job to a second worker.
        now = time.monotonic()
        if now - last_beat[0] >= HEARTBEAT_SECONDS:
            last_beat[0] = now
            ExamPaper.objects.filter(pk=paper_id, status=ExamPaper.STATUS_PROCESSING).update(
                updated_at=timezone.now(),
            )

    process_paper(paper, progress=heartbeat)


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
    from utils.task_queue import enqueue
    try:
        enqueue(process_exam_paper_task, str(paper.pk))
        return 'queued'
    except Exception:
        logger.warning('Celery unavailable; exam paper %s not queued', paper.pk)
    if getattr(settings, 'EXAMBANK_INLINE_FALLBACK', False):
        from .services.pipeline import process_paper
        process_paper(paper)
        return 'inline'
    return 'pending'


@shared_task(ignore_result=True)
def send_study_reminders_task():
    """Evening streak / review nudges by web push (services/study.py)."""
    from .services.study import send_study_reminders
    return send_study_reminders()


@shared_task(ignore_result=True)
def mark_written_session_task(session_id):
    """AI pass over a submitted written sitting (services/written_marking.py),
    queued on commit by services/written.submit_written."""
    from .services.written_marking import mark_session
    mark_session(session_id)


@shared_task(ignore_result=True)
def sweep_full_exams_task():
    """Beat (every 15 minutes): end full exam attempts whose window has
    passed (services/full_exams.expire_windows; the attempt page and the
    candidate's next start also do this lazily), and run the AI pass again
    on written sittings still waiting for it 10 minutes after submit
    (services/written_marking.sweep_stuck_ai)."""
    from .services.full_exams import expire_windows
    from .services.written_marking import sweep_stuck_ai
    ended = expire_windows()
    try:
        sweep_stuck_ai()
    except Exception:
        logger.exception('Written AI marking sweep failed')
    return ended
