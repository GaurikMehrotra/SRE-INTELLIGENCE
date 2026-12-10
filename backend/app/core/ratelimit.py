"""Fixed-window rate limiting backed by Redis. Fails open (logged) if Redis is unavailable."""

from __future__ import annotations

import time

import structlog
from redis.exceptions import RedisError

from app.core.errors import RateLimited
from app.core.redis import get_redis

log = structlog.get_logger(__name__)


async def hit(key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
    """Count one hit. Returns (allowed, remaining, retry_after_seconds)."""
    if limit <= 0:
        return True, 0, 0
    bucket = int(time.time() // window_seconds)
    rkey = f"rl:{key}:{bucket}"
    try:
        r = get_redis()
        pipe = r.pipeline()
        pipe.incr(rkey)
        pipe.expire(rkey, window_seconds + 5)
        count, _ = await pipe.execute()
    except RedisError as exc:  # pragma: no cover - availability path
        log.warning("rate_limit_unavailable", error=str(exc))
        return True, limit, 0
    retry_after = window_seconds - int(time.time() % window_seconds)
    return count <= limit, max(0, limit - count), retry_after


async def enforce(key: str, limit: int, window_seconds: int = 60, what: str = "requests") -> None:
    allowed, _, retry_after = await hit(key, limit, window_seconds)
    if not allowed:
        raise RateLimited(
            f"Too many {what}; try again in {retry_after}s", details={"retry_after": retry_after}
        )
