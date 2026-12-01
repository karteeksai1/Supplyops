"""Start one local RQ worker for the Supplyops queue."""

from redis import Redis
from rq import Queue, Worker

from supplyops_api.job_queue import QUEUE_NAME
from supplyops_api.settings import settings


def main() -> None:
    connection = Redis.from_url(settings.redis_url)
    connection.ping()
    Worker([Queue(QUEUE_NAME, connection=connection)], connection=connection).work()


if __name__ == "__main__":
    main()
