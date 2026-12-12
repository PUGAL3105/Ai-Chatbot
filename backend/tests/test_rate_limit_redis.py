import pytest

from app.core.exceptions import RateLimitError
from app.core.rate_limit import RedisSlidingWindowRateLimiter


class _FakePipeline:
    def __init__(self, store: dict[str, dict[str, float]], ttl: dict[str, int]):
        self.store = store
        self.ttl = ttl
        self.ops: list = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def zremrangebyscore(self, key: str, _min: str, cutoff: float):
        def _run():
            bucket = self.store.setdefault(key, {})
            to_del = [m for m, sc in bucket.items() if sc <= cutoff]
            for m in to_del:
                del bucket[m]
            return len(to_del)

        self.ops.append(_run)

    def zcard(self, key: str):
        self.ops.append(lambda: len(self.store.get(key, {})))

    def zrange(self, key: str, start: int, end: int, withscores: bool = False):
        def _run():
            items = sorted(self.store.get(key, {}).items(), key=lambda x: x[1])
            sliced = items[start : (None if end == -1 else end + 1)]
            return sliced if withscores else [m for m, _ in sliced]

        self.ops.append(_run)

    def zadd(self, key: str, mapping: dict[str, float]):
        def _run():
            bucket = self.store.setdefault(key, {})
            bucket.update(mapping)
            return len(mapping)

        self.ops.append(_run)

    def expire(self, key: str, seconds: int):
        def _run():
            self.ttl[key] = seconds
            return True

        self.ops.append(_run)

    async def execute(self):
        return [op() for op in self.ops]


class FakeAsyncRedis:
    def __init__(self):
        self.store: dict[str, dict[str, float]] = {}
        self.ttl: dict[str, int] = {}

    def pipeline(self, transaction: bool = True):
        return _FakePipeline(self.store, self.ttl)

    async def keys(self, pattern: str):
        prefix = pattern.rstrip("*")
        return [k for k in self.store if k.startswith(prefix)]

    async def delete(self, *keys: str):
        for k in keys:
            self.store.pop(k, None)


class FailingRedis:
    def pipeline(self, transaction: bool = True):
        raise ConnectionError("Redis unavailable")


@pytest.mark.asyncio
async def test_redis_rate_limiter_shares_state_across_workers_and_sets_ttl():
    shared_redis = FakeAsyncRedis()
    worker_1 = RedisSlidingWindowRateLimiter(
        redis_url="redis://localhost:6379/0",
        max_requests=2,
        window_seconds=60,
        redis_client=shared_redis,
    )
    worker_2 = RedisSlidingWindowRateLimiter(
        redis_url="redis://localhost:6379/0",
        max_requests=2,
        window_seconds=60,
        redis_client=shared_redis,
    )

    await worker_1.check("user:alice")
    await worker_2.check("user:alice")
    assert shared_redis.ttl["ratelimit:user:alice"] == 61

    with pytest.raises(RateLimitError) as exc_info:
        await worker_1.check("user:alice")
    assert exc_info.value.retry_after >= 1

    await worker_1.reset()
    await worker_2.check("user:alice")


@pytest.mark.asyncio
async def test_redis_rate_limiter_falls_back_gracefully_on_connection_failure():
    limiter = RedisSlidingWindowRateLimiter(
        redis_url="redis://localhost:6379/0",
        max_requests=2,
        window_seconds=60,
        redis_client=FailingRedis(),
    )

    await limiter.check("user:bob")
    await limiter.check("user:bob")
    with pytest.raises(RateLimitError):
        await limiter.check("user:bob")


@pytest.mark.asyncio
async def test_redis_rate_limiter_recovers_after_redis_reconnects():
    class RecoveringRedis:
        def __init__(self):
            self.healthy = False
            self.backing = FakeAsyncRedis()

        def pipeline(self, transaction: bool = True):
            if not self.healthy:
                raise ConnectionError("Temporary Redis outage")
            return self.backing.pipeline(transaction=transaction)

    client = RecoveringRedis()
    limiter = RedisSlidingWindowRateLimiter(
        redis_url="redis://localhost:6379/0",
        max_requests=2,
        window_seconds=60,
        redis_client=client,
    )

    # During outage, falls back to local in-memory limiter
    await limiter.check("user:carol")
    assert len(client.backing.store) == 0

    # Once Redis reconnects, distributed Redis store is used again
    client.healthy = True
    await limiter.check("user:carol")
    assert "ratelimit:user:carol" in client.backing.store
