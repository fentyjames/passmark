from celery import shared_task


@shared_task
def rollup_daily_analytics_task(days: int = 2):
    """Nightly: roll up yesterday and re-check the day before (late webhooks,
    slip approvals land after midnight). Idempotent upserts."""
    from .rollup import rollup_range
    return [str(r.date) for r in rollup_range(days)]
