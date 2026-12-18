"""Background jobs for the exam bank (ExamBankJob).

A request that starts slow work -- reading a paper again, asking an AI model
for answers -- creates a job and returns its id at once; the page polls
`GET jobs/<id>/` for status and progress. Nothing slow runs inside the HTTP
request, so there is no nginx-timeout workaround to maintain.

Where a job runs (`dispatch`):
  * Celery, when a broker answers (the LAN server: worker + Redis);
  * otherwise a daemon thread in this process (a plain runserver/daphne dev
    box with no Redis) -- same code, same progress rows;
  * inline when EXAMBANK_JOB_RUNNER='inline' or CELERY_TASK_ALWAYS_EAGER
    (tests).

Retries: AI items are retried per question (ITEM_TRIES) inside one run; a
job that failed or was cancelled can be retried as a whole (`retry`), up to
max_attempts, and then picks up only the questions not finished yet.
Cancellation is cooperative: `cancel` sets a flag the runner checks between
pages / questions. A run whose heartbeat stops (worker or server restarted)
is marked failed with `worker_lost` by `expire_stale`, so it can be retried.
"""
import logging
import socket
import threading
import time
from urllib.parse import urlparse

from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone

from apps.core import runtime_config

from ..models import ExamBankJob, ExamPaper, ExamQuestion

logger = logging.getLogger(__name__)

ITEM_TRIES = 2
HEARTBEAT_EVERY = 1.0          # seconds between progress writes
STALE_AFTER = 10 * 60          # seconds without a heartbeat = the runner died
MAX_IDS = 500


class JobCancelled(Exception):
    pass


class JobError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


# ── Creating and dispatching ───────────────────────────────────────────

def active_for_paper(paper):
    return ExamBankJob.objects.filter(paper=paper, kind=ExamBankJob.KIND_READ_PAPER,
                                      status__in=ExamBankJob.ACTIVE).first()


def create(kind, *, user, organization=None, paper=None, params=None) -> ExamBankJob:
    job = ExamBankJob.objects.create(kind=kind, created_by=user, organization=organization, paper=paper,
                                     params=params or {}, total=len((params or {}).get('ids') or []))
    dispatch(job)
    job.refresh_from_db()
    return job


def _runner_choice():
    choice = getattr(settings, 'EXAMBANK_JOB_RUNNER', 'auto')
    if choice != 'auto':
        return choice
    if getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
        return 'inline'
    return 'celery' if broker_reachable() else 'thread'


_broker_cache = {'at': 0.0, 'ok': False}


def broker_reachable() -> bool:
    """A quick TCP probe (cached 30 s). Celery's own publish retries for
    several seconds against a missing broker, which would stall the request."""
    now = time.monotonic()
    if now - _broker_cache['at'] < 30:
        return _broker_cache['ok']
    url = urlparse(getattr(settings, 'CELERY_BROKER_URL', '') or '')
    ok = False
    if url.scheme in ('redis', 'rediss', 'amqp') and url.hostname:
        try:
            with socket.create_connection((url.hostname, url.port or (6379 if url.scheme.startswith('redis')
                                                                      else 5672)), timeout=0.5):
                ok = True
        except OSError:
            ok = False
    _broker_cache.update(at=now, ok=ok)
    return ok


def dispatch(job: ExamBankJob) -> str:
    how = _runner_choice()
    if how == 'celery':
        try:
            from utils.task_queue import enqueue

            from ..tasks import run_exambank_job
            enqueue(run_exambank_job, str(job.pk))
        except Exception:
            logger.warning('Celery unavailable; exam bank job %s runs in a thread', job.pk)
            how = 'thread'
    ExamBankJob.objects.filter(pk=job.pk).update(runner=how)
    if how == 'thread':
        threading.Thread(target=_thread_main, args=(str(job.pk),), daemon=True,
                         name=f'exambank-job-{job.pk}').start()
    elif how == 'inline':
        run(str(job.pk))
    return how


def _thread_main(job_id):
    close_old_connections()
    try:
        run(job_id)
    finally:
        close_old_connections()


# ── Controls ───────────────────────────────────────────────────────────

def cancel(job: ExamBankJob) -> ExamBankJob:
    with transaction.atomic():
        job = ExamBankJob.objects.select_for_update().get(pk=job.pk)
        if job.status == ExamBankJob.STATUS_QUEUED:
            job.status = ExamBankJob.STATUS_CANCELLED
            job.finished_at = timezone.now()
            if job.paper_id and job.kind == ExamBankJob.KIND_READ_PAPER:
                _restore_paper_status(job)
        elif job.status == ExamBankJob.STATUS_RUNNING:
            job.cancel_requested = True
        job.save()
    return job


def retry(job: ExamBankJob, user) -> ExamBankJob:
    if job.status not in (ExamBankJob.STATUS_FAILED, ExamBankJob.STATUS_CANCELLED):
        raise JobError('not_retryable')
    if job.attempt >= job.max_attempts:
        raise JobError('too_many_attempts')
    if job.kind == ExamBankJob.KIND_READ_PAPER and job.paper_id and active_for_paper(job.paper):
        raise JobError('already_running')
    ExamBankJob.objects.filter(pk=job.pk).update(
        status=ExamBankJob.STATUS_QUEUED, cancel_requested=False, error_code='', finished_at=None,
        phase='', heartbeat_at=None)
    job.refresh_from_db()
    dispatch(job)
    job.refresh_from_db()
    return job


def expire_stale(qs=None) -> int:
    """Mark runs with a stopped heartbeat as failed (worker_lost)."""
    cutoff = timezone.now() - timezone.timedelta(seconds=STALE_AFTER)
    qs = qs if qs is not None else ExamBankJob.objects.all()
    stale = qs.filter(status=ExamBankJob.STATUS_RUNNING, heartbeat_at__lt=cutoff) | \
        qs.filter(status=ExamBankJob.STATUS_QUEUED, created_at__lt=cutoff, runner='thread')
    n = 0
    for job in list(stale[:50]):
        job.status = ExamBankJob.STATUS_FAILED
        job.error_code = 'worker_lost'
        job.finished_at = timezone.now()
        job.save(update_fields=['status', 'error_code', 'finished_at'])
        if job.paper_id and job.kind == ExamBankJob.KIND_READ_PAPER:
            _restore_paper_status(job)
        n += 1
    return n


def _restore_paper_status(job):
    """A read that never finished leaves the paper as it was before."""
    prev = (job.params or {}).get('paper_status_before') or ExamPaper.STATUS_EXTRACTED
    ExamPaper.objects.filter(pk=job.paper_id, status__in=(ExamPaper.STATUS_QUEUED, ExamPaper.STATUS_PROCESSING)) \
        .update(status=prev)


# ── Running ────────────────────────────────────────────────────────────

class Progress:
    """Throttled progress writes + cooperative cancel check."""

    def __init__(self, job):
        self.job = job
        self._last = 0.0

    def __call__(self, done=None, total=None, phase=None, force=False):
        fields = {}
        if done is not None:
            self.job.done = fields['done'] = done
        if total is not None:
            self.job.total = fields['total'] = total
        if phase is not None and phase != self.job.phase:
            self.job.phase = fields['phase'] = phase
            force = True
        now = time.monotonic()
        if self.job.total and self.job.done >= self.job.total:
            force = True    # always show the last page
        if not force and now - self._last < HEARTBEAT_EVERY:
            return
        self._last = now
        fields['heartbeat_at'] = timezone.now()
        ExamBankJob.objects.filter(pk=self.job.pk).update(**fields)
        if ExamBankJob.objects.filter(pk=self.job.pk, cancel_requested=True).exists():
            raise JobCancelled()


def run(job_id) -> None:
    """Run one job to an end state. Never raises."""
    with transaction.atomic():
        job = ExamBankJob.objects.select_for_update().filter(pk=job_id).first()
        if job is None or job.status != ExamBankJob.STATUS_QUEUED:
            return
        job.status = ExamBankJob.STATUS_RUNNING
        job.attempt += 1
        job.started_at = job.heartbeat_at = timezone.now()
        job.save(update_fields=['status', 'attempt', 'started_at', 'heartbeat_at'])
    progress = Progress(job)
    try:
        if job.kind == ExamBankJob.KIND_READ_PAPER:
            result = _run_read_paper(job, progress)
        elif job.kind in ExamBankJob.AI_KINDS:
            result = _run_answers(job, progress)
        else:
            raise JobError('unknown_kind')
        end, code = ExamBankJob.STATUS_SUCCEEDED, ''
    except JobCancelled:
        result, end, code = None, ExamBankJob.STATUS_CANCELLED, ''
    except JobError as exc:
        result, end, code = None, ExamBankJob.STATUS_FAILED, exc.code
    except Exception:
        logger.exception('Exam bank job %s crashed', job.pk)
        result, end, code = None, ExamBankJob.STATUS_FAILED, 'internal_error'
    done, total = progress.job.done, progress.job.total   # the last throttled update may not be written
    job.refresh_from_db()
    job.done, job.total = done, total
    job.status, job.error_code = end, code
    if result is not None:
        job.result = result
    job.finished_at = timezone.now()
    job.phase = 'done' if end == ExamBankJob.STATUS_SUCCEEDED else job.phase
    job.save(update_fields=['status', 'error_code', 'result', 'finished_at', 'phase', 'done', 'total'])
    if end != ExamBankJob.STATUS_SUCCEEDED and job.kind == ExamBankJob.KIND_READ_PAPER:
        _restore_paper_status(job)


def _run_read_paper(job, progress):
    from .pipeline import process_paper
    paper = ExamPaper.objects.filter(pk=job.paper_id).first()
    if paper is None or not paper.file:
        raise JobError('no_file')
    progress(done=0, total=0, phase='opening', force=True)
    process_paper(paper, progress=progress, raise_cancel=True)
    paper.refresh_from_db()
    if paper.status == ExamPaper.STATUS_FAILED:
        raise JobError(paper.error_code or 'internal_error')
    stats = paper.stats or {}
    return {'paper_status': paper.status, 'found': stats.get('found', 0), 'created': stats.get('created', 0),
            'duplicates': stats.get('duplicates', 0), 'pages': paper.page_count,
            'ocr_pages': len(stats.get('ocr_pages') or []), 'needs_ocr_pages': len(stats.get('needs_ocr_pages') or [])}


def _run_answers(job, progress):
    from . import answers, ai_review
    if not runtime_config.ai_enabled():
        raise JobError('ai_disabled')
    p = job.params or {}
    ids = [str(i) for i in (p.get('ids') or [])][:MAX_IDS]
    prior = job.result or {}
    finished = set(prior.get('finished') or [])
    is_review = job.kind == ExamBankJob.KIND_AI_REVIEW
    audit = job.kind == ExamBankJob.KIND_AUDIT

    if is_review:
        counts = dict({'reviewed': 0, 'approved': 0, 'needs_correction': 0,
                       'needs_human_review': 0, 'rejected': 0, 'skipped': 0, 'failed': 0},
                      **(prior.get('counts') or {}))
    else:
        counts = dict({'stored': 0, 'agree': 0, 'disagree': 0, 'skipped': 0, 'failed': 0},
                      **(prior.get('counts') or {}))
    counts['failed'] = 0                       # those are tried again now
    skipped = dict(prior.get('skipped') or {})
    models = dict(prior.get('models') or {})
    rows = {str(q.pk): q for q in ExamQuestion.objects.filter(pk__in=ids)}
    progress(done=len(finished), total=len(ids), phase='reviewing' if is_review else 'asking', force=True)
    consecutive_down = 0
    for qid in ids:
        if qid in finished:
            continue
        q = rows.get(qid)
        res = {'ok': False, 'code': 'not_found'} if q is None else None
        for _ in range(ITEM_TRIES if q is not None else 0):
            if is_review:
                res = ai_review.review_question(
                    q, provider=p.get('provider') or answers.PROVIDER_AUTO, user=job.created_by)
            elif audit:
                res = answers.audit_answer(
                    q, provider=p.get('provider') or answers.PROVIDER_AUTO, user=job.created_by)
            else:
                res = answers.suggest(
                    q, provider=p.get('provider') or answers.PROVIDER_AUTO, user=job.created_by)
            if res['ok'] or res['code'] not in ('ai_unavailable', 'unusable_reply'):
                break
        if res['ok']:
            consecutive_down = 0
            model = (res.get('review') or res.get('audit') or res.get('suggestion') or {}).get('model', '')
            models[model] = models.get(model, 0) + 1
            if is_review:
                v = res.get('review', {}).get('verdict', 'needs_human_review')
                counts['reviewed'] = counts.get('reviewed', 0) + 1
                counts[v] = counts.get(v, 0) + 1
            elif audit:
                counts['agree' if res['agrees'] else 'disagree' if res['agrees'] is False else 'stored'] += 1
            else:
                counts['stored'] += 1
        elif res['code'] in ('ai_unavailable', 'provider_unavailable'):
            counts['failed'] += 1
            consecutive_down += 1
            if consecutive_down >= 3:
                _save_partial(job, finished, counts, skipped, models)
                raise JobError('ai_unavailable')   # every model is down: stop, retry later
            continue                                # not finished: a retry picks it up
        else:
            counts['skipped'] += 1
            skipped[res['code']] = skipped.get(res['code'], 0) + 1
        finished.add(qid)
        _save_partial(job, finished, counts, skipped, models)
        progress(done=len(finished))
    _save_partial(job, finished, counts, skipped, models)
    if counts['failed']:
        raise JobError('ai_unavailable')   # some questions got no answer: "Try again" asks only for those
    return {'finished': sorted(finished), 'counts': counts, 'skipped': skipped, 'models': models}


def _save_partial(job, finished, counts, skipped, models):
    job.result = {'finished': sorted(finished), 'counts': counts, 'skipped': skipped, 'models': models}
    ExamBankJob.objects.filter(pk=job.pk).update(result=job.result)
