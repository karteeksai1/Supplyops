"""Structured request logs, metrics, request IDs, and API rate limiting."""

import hashlib
import json
import logging
import time
from contextvars import ContextVar

from prometheus_client import Counter, Histogram, CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis

from supplyops_api.settings import settings


request_id_context: ContextVar[str] = ContextVar("supplyops_request_id", default="-")

HTTP_REQUESTS = Counter(
    "supplyops_http_requests_total", "HTTP requests handled by Supplyops", ("method", "route", "status")
)
HTTP_FAILURES = Counter("supplyops_http_failures_total", "HTTP server failures")
HTTP_DURATION = Histogram(
    "supplyops_http_request_duration_seconds", "HTTP request latency", ("method", "route")
)
MCP_CALLS = Counter(
    "supplyops_mcp_tool_calls_total", "MCP tool calls", ("tool_name", "result")
)
MCP_DURATION = Histogram(
    "supplyops_mcp_tool_call_duration_seconds", "MCP tool call latency", ("tool_name",)
)
MODEL_REQUESTS = Counter(
    "supplyops_model_requests_total", "Model API requests", ("provider", "model", "result")
)
MODEL_DURATION = Histogram(
    "supplyops_model_request_duration_seconds", "Model request latency", ("provider", "model")
)
MODEL_TOKENS = Counter(
    "supplyops_model_tokens_total", "Model token usage", ("provider", "model", "kind")
)


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event_data = getattr(record, "event_data", {})
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "request_id": request_id_context.get(),
            "event": record.getMessage(),
        }
        if isinstance(event_data, dict):
            payload.update(event_data)
        return json.dumps(payload, default=str, separators=(",", ":"))


logger = logging.getLogger("supplyops")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    logger.addHandler(handler)


_redis_limiter: Redis | None = None
_local_windows: dict[str, tuple[int, int]] = {}
_redis_warning_emitted = False
_RATE_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


async def check_rate_limit(identity: str) -> tuple[bool, int, int]:
    """Use Redis fixed windows, with an in-process fallback for local availability."""
    global _redis_limiter, _redis_warning_emitted
    now = int(time.time())
    bucket = now // 60
    remaining_seconds = max(1, 60 - now % 60)
    key_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    redis_key = f"supplyops:rate:{key_hash}:{bucket}"
    count: int
    try:
        if _redis_limiter is None:
            _redis_limiter = Redis.from_url(
                settings.redis_url, socket_connect_timeout=0.25, socket_timeout=0.25
            )
        count = int(await _redis_limiter.eval(_RATE_SCRIPT, 1, redis_key, remaining_seconds))
        _redis_warning_emitted = False
    except Exception:
        if not _redis_warning_emitted:
            logger.warning("rate_limit_redis_unavailable_using_local_fallback")
            _redis_warning_emitted = True
        previous_bucket, previous_count = _local_windows.get(key_hash, (bucket, 0))
        count = previous_count + 1 if previous_bucket == bucket else 1
        _local_windows[key_hash] = (bucket, count)
        if len(_local_windows) > 10_000:
            for stale_key, (stale_bucket, _) in list(_local_windows.items()):
                if stale_bucket != bucket:
                    _local_windows.pop(stale_key, None)
    remaining = max(0, settings.rate_limit_per_minute - count)
    return count <= settings.rate_limit_per_minute, remaining, remaining_seconds


async def close_rate_limit_client() -> None:
    if _redis_limiter is not None:
        await _redis_limiter.aclose()


def metrics_payload() -> bytes:
    return generate_latest()

