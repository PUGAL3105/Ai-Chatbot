import asyncio
import logging
import time
import uuid
from collections import defaultdict, deque
from typing import Any, Protocol

from app.core.exceptions import RateLimitError

logger = logging.getLogger(__name__)


class RateLimiter(Protocol):
    max_requests: int
    window_seconds: int

    async def check(self, key: str) -> None: ...

    async def reset(self) -> None: ...


class SlidingWindowRateLimiter:
    """Thread/async-safe per-key sliding-window rate limiter (in-memory)."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        async with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
                raise RateLimitError(retry_after=retry_after)
            bucket.append(now)

    async def reset(self) -> None:
        async with self._lock:
            self._hits.clear()


class RedisSlidingWindowRateLimiter:
    """Distributed sliding-window rate limiter backed by Redis sorted sets with in-memory fallback."""

    def __init__(
        self,
        redis_url: str,
        max_requests: int,
        window_seconds: int,
        redis_client: Any = None,
        key_prefix: str = "ratelimit",
    ) -> None:
        self.redis_url = redis_url
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.key_prefix = key_prefix
        self._fallback = SlidingWindowRateLimiter(max_requests, window_seconds)

        if redis_client is not None:
            self._redis = redis_client
        else:
            import redis.asyncio as aioredis

            self._redis = aioredis.from_url(
                redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )

    def _redis_key(self, key: str) -> str:
        return f"{self.key_prefix}:{key}"

    async def check(self, key: str) -> None:
        now = time.time()
        cutoff = now - self.window_seconds
        rkey = self._redis_key(key)
        member = f"{now:.6f}:{uuid.uuid4().hex[:8]}"

        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.zremrangebyscore(rkey, "-inf", cutoff)
                pipe.zcard(rkey)
                pipe.zrange(rkey, 0, 0, withscores=True)
                _, current_count, oldest = await pipe.execute()

            if int(current_count) >= self.max_requests:
                oldest_ts = float(oldest[0][1]) if oldest else now
                retry_after = max(1, int(self.window_seconds - (now - oldest_ts)) + 1)
                raise RateLimitError(retry_after=retry_after)

            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.zadd(rkey, {member: now})
                pipe.expire(rkey, self.window_seconds + 1)
                await pipe.execute()

        except RateLimitError:
            raise
        except Exception as exc:
            logger.warning(
                "redis_rate_limiter_fallback error_type=%s", type(exc).__name__
            )
            self._fallback.max_requests = self.max_requests
            self._fallback.window_seconds = self.window_seconds
            await self._fallback.check(key)

    async def reset(self) -> None:
        await self._fallback.reset()
        try:
            keys = await self._redis.keys(f"{self.key_prefix}:*")
            if keys:
                await self._redis.delete(*keys)
        except Exception:
            pass
