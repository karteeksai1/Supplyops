"""RQ/Redis connection helpers for queued report requests."""

from redis import Redis
from rq import Queue

from supplyops_api.settings import settings


QUEUE_NAME = "supplyops"


def enqueue_replenishment_report(job_id: str, organization_id: str, demand_days: int) -> None:
    connection = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    connection.ping()
    queue = Queue(QUEUE_NAME, connection=connection, default_timeout=600)
    queue.enqueue(
        "supplyops_api.job_worker.run_replenishment_report",
        job_id,
        organization_id,
        demand_days,
        job_id=job_id,
        job_timeout=600,
        result_ttl=86_400,
        failure_ttl=604_800,
    )
