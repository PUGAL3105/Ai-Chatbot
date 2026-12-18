import asyncio
import hashlib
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


_LUA_ACQUIRE_ATTEMPT = """
local cutoff = ARGV[1]
local now = ARGV[2]
local member = ARGV[3]
local limits = {tonumber(ARGV[4]), tonumber(ARGV[5]), tonumber(ARGV[6])}
local ttl = tonumber(ARGV[7])

for i = 1, 3 do
    redis.call('ZREMRANGEBYSCORE', KEYS[i], '-inf', cutoff)
end

for i = 1, 3 do
    local count = redis.call('ZCARD', KEYS[i])
    if tonumber(count) >= limits[i] then
        local oldest = redis.call('ZRANGE', KEYS[i], 0, 0, 'WITHSCORES')
        local oldest_ts = (#oldest >= 2) and tostring(oldest[2]) or tostring(now)
        return {0, oldest_ts}
    end
end

for i = 1, 3 do
    redis.call('ZADD', KEYS[i], now, member)
    redis.call('EXPIRE', KEYS[i], ttl)
end

return {1, member}
"""

_LUA_RELEASE_ATTEMPT = """
redis.call('DEL', KEYS[1], KEYS[2])
redis.call('ZREM', KEYS[3], ARGV[1])
return 1
"""


class LoginBruteForceGuard:
    """Atomic Redis sliding-window login reservation guard with per-worker fallback."""

    def __init__(
        self,
        redis_url: str | None = None,
        max_attempts_per_ip: int = 5,
        max_attempts_per_account: int = 10,
        window_seconds: int = 60,
        redis_client: Any = None,
        key_prefix: str = "auth:login",
    ) -> None:
        self.redis_url = redis_url
        self.max_attempts_per_ip = max_attempts_per_ip
        self.max_attempts_per_account = max_attempts_per_account
        self.window_seconds = window_seconds
        self.key_prefix = key_prefix
        # Per-worker in-memory fallback (used only when Redis is unavailable)
        self._fallback_hits: dict[str, deque[tuple[float, str]]] = defaultdict(deque)
        self._fallback_lock = asyncio.Lock()

        if redis_client is not None:
            self._redis = redis_client
        elif redis_url:
            import redis.asyncio as aioredis

            self._redis = aioredis.from_url(
                redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
        else:
            self._redis = None

    @staticmethod
    def _email_hash(email: str) -> str:
        normalized = (email or "").strip().lower().encode("utf-8")
        return hashlib.sha256(normalized).hexdigest()[:24]

    def _keys(self, client_ip: str, email: str) -> tuple[str, str, str]:
        ehash = self._email_hash(email)
        ip_clean = (client_ip or "unknown").strip() or "unknown"
        return (
            f"{self.key_prefix}:ip:{ip_clean}",
            f"{self.key_prefix}:ip_acct:{ip_clean}:{ehash}",
            f"{self.key_prefix}:acct:{ehash}",
        )

    async def _fallback_acquire(
        self, keys: tuple[str, str, str], limits: tuple[int, int, int], now: float, member: str
    ) -> str:
        cutoff = now - self.window_seconds
        async with self._fallback_lock:
            for key, limit in zip(keys, limits):
                bucket = self._fallback_hits[key]
                while bucket and bucket[0][0] <= cutoff:
                    bucket.popleft()
                if len(bucket) >= limit:
                    oldest_ts = bucket[0][0] if bucket else now
                    retry_after = max(1, int(self.window_seconds - (now - oldest_ts)) + 1)
                    raise RateLimitError(retry_after=retry_after)
            for key in keys:
                self._fallback_hits[key].append((now, member))
        return member

    async def acquire_attempt(self, client_ip: str, email: str) -> str:
        """Atomically check limits and reserve an attempt slot before credential verification."""
        now = time.time()
        cutoff = now - self.window_seconds
        ttl = self.window_seconds + 1
        member = f"{now:.6f}:{uuid.uuid4().hex[:12]}"
        keys = self._keys(client_ip, email)
        limits = (
            self.max_attempts_per_ip,
            self.max_attempts_per_ip,
            self.max_attempts_per_account,
        )

        if self._redis is not None:
            try:
                res = await self._redis.eval(
                    _LUA_ACQUIRE_ATTEMPT,
                    3,
                    keys[0],
                    keys[1],
                    keys[2],
                    str(cutoff),
                    str(now),
                    member,
                    str(limits[0]),
                    str(limits[1]),
                    str(limits[2]),
                    str(ttl),
                )
                allowed = int(res[0]) if res else 0
                if allowed != 1:
                    oldest_ts = float(res[1]) if res and len(res) > 1 else now
                    retry_after = max(1, int(self.window_seconds - (now - oldest_ts)) + 1)
                    raise RateLimitError(retry_after=retry_after)
                return str(res[1]) if res and len(res) > 1 else member
            except RateLimitError:
                raise
            except Exception as exc:
                logger.warning(
                    "login_guard_redis_acquire_fallback error_type=%s",
                    type(exc).__name__,
                )

        return await self._fallback_acquire(keys, limits, now, member)

    async def release_attempt(
        self, client_ip: str, email: str, reservation_id: str
    ) -> None:
        """Release the exact attempt reservation after successful authentication."""
        ip_key, ip_acct_key, acct_key = self._keys(client_ip, email)
        async with self._fallback_lock:
            self._fallback_hits.pop(ip_key, None)
            self._fallback_hits.pop(ip_acct_key, None)
            acct_bucket = self._fallback_hits.get(acct_key)
            if acct_bucket:
                filtered = deque(
                    item for item in acct_bucket if item[1] != reservation_id
                )
                if filtered:
                    self._fallback_hits[acct_key] = filtered
                else:
                    self._fallback_hits.pop(acct_key, None)

        if self._redis is not None:
            try:
                await self._redis.eval(
                    _LUA_RELEASE_ATTEMPT, 3, ip_key, ip_acct_key, acct_key, reservation_id
                )
            except Exception as exc:
                logger.warning(
                    "login_guard_redis_release_fallback error_type=%s",
                    type(exc).__name__,
                )

    async def reset(self) -> None:
        async with self._fallback_lock:
            self._fallback_hits.clear()
        if self._redis is not None:
            try:
                keys = await self._redis.keys(f"{self.key_prefix}:*")
                if keys:
                    await self._redis.delete(*keys)
            except Exception:
                pass
