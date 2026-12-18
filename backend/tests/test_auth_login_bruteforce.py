import asyncio

import pytest
from httpx import AsyncClient

from app.api.deps import get_login_guard
from app.core.exceptions import RateLimitError
from app.core.rate_limit import (
    _LUA_ACQUIRE_ATTEMPT,
    _LUA_RELEASE_ATTEMPT,
    LoginBruteForceGuard,
)


class FakeAtomicRedis:
    """In-memory simulation of Redis atomic Lua EVAL execution across workers."""

    def __init__(self) -> None:
        self.zsets: dict[str, list[tuple[float, str]]] = {}
        self.ttls: dict[str, int] = {}
        self.eval_calls: int = 0

    async def eval(self, script: str, numkeys: int, *args):
        self.eval_calls += 1
        keys = list(args[:numkeys])
        argv = list(args[numkeys:])

        if script == _LUA_ACQUIRE_ATTEMPT:
            cutoff = float(argv[0])
            now = float(argv[1])
            member = str(argv[2])
            limits = [int(argv[3]), int(argv[4]), int(argv[5])]
            ttl = int(argv[6])

            for k in keys:
                self.zsets[k] = [(s, m) for s, m in self.zsets.get(k, []) if s > cutoff]

            for k, lim in zip(keys, limits):
                items = self.zsets.get(k, [])
                if len(items) >= lim:
                    oldest_ts = str(items[0][0]) if items else str(now)
                    return [0, oldest_ts]

            for k in keys:
                self.zsets.setdefault(k, []).append((now, member))
                self.ttls[k] = ttl
            return [1, member]

        if script == _LUA_RELEASE_ATTEMPT:
            self.zsets.pop(keys[0], None)
            self.zsets.pop(keys[1], None)
            acct_key = keys[2]
            member = str(argv[0])
            if acct_key in self.zsets:
                self.zsets[acct_key] = [
                    (s, m) for s, m in self.zsets[acct_key] if m != member
                ]
            return 1

        raise AssertionError("Unexpected Lua script")

    async def keys(self, pattern: str):
        prefix = pattern.rstrip("*")
        return [k for k in self.zsets if k.startswith(prefix)]

    async def delete(self, *keys):
        for k in keys:
            self.zsets.pop(k, None)


@pytest.fixture
def isolated_guard(client, seeded_users):
    fastapi_app = client._transport.app
    fake_redis = FakeAtomicRedis()
    guard = LoginBruteForceGuard(
        redis_url="redis://fake:6379/0",
        max_attempts_per_ip=5,
        max_attempts_per_account=10,
        window_seconds=60,
        redis_client=fake_redis,
    )
    fastapi_app.dependency_overrides[get_login_guard] = lambda: guard
    yield guard, fake_redis
    fastapi_app.dependency_overrides.pop(get_login_guard, None)


@pytest.mark.asyncio
async def test_concurrent_15_failed_logins_enforce_exact_limit_5_of_15(
    client: AsyncClient, db_session, isolated_guard
) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.db.session import get_db_session

    guard, fake_redis = isolated_guard
    fastapi_app = client._transport.app
    orig_db_override = fastapi_app.dependency_overrides.get(get_db_session)

    async def per_request_session():
        async with AsyncSession(bind=db_session.bind, expire_on_commit=False) as s:
            yield s

    fastapi_app.dependency_overrides[get_db_session] = per_request_session
    try:
        responses = await asyncio.gather(
            *(
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "alice@example.com", "password": "WrongPassword1!"},
                    headers={"X-Forwarded-For": "198.51.100.99"},
                )
                for _ in range(15)
            )
        )
    finally:
        if orig_db_override is not None:
            fastapi_app.dependency_overrides[get_db_session] = orig_db_override
    codes = [r.status_code for r in responses]
    assert codes.count(401) == 5
    assert codes.count(429) == 10
    for r in responses:
        if r.status_code == 429:
            assert int(r.headers["retry-after"]) >= 1
            assert r.json()["error_code"] == "rate_limit_exceeded"

    # Exactly 5 reservations retained in IP & account keys with 61s TTL
    ip_key, ip_acct_key, acct_key = guard._keys("198.51.100.99", "alice@example.com")
    assert len(fake_redis.zsets[ip_key]) == 5
    assert len(fake_redis.zsets[ip_acct_key]) == 5
    assert len(fake_redis.zsets[acct_key]) == 5
    assert fake_redis.ttls[ip_key] == 61


@pytest.mark.asyncio
async def test_nonexistent_account_has_identical_responses_no_enumeration(
    client: AsyncClient, isolated_guard
) -> None:
    for _ in range(5):
        res = await client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword1!"},
            headers={"X-Forwarded-For": "198.51.100.11"},
        )
        assert res.status_code == 401
        assert res.json()["detail"] == "Invalid email or password."

    blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "WrongPassword1!"},
        headers={"X-Forwarded-For": "198.51.100.11"},
    )
    assert blocked.status_code == 429


@pytest.mark.asyncio
async def test_multiple_ips_multiple_accounts_and_distributed_account_limit(
    client: AsyncClient, isolated_guard
) -> None:
    # Exhaust IP 1 on alice@example.com
    for _ in range(5):
        await client.post(
            "/api/v1/auth/login",
            json={"email": "alice@example.com", "password": "WrongPassword1!"},
            headers={"X-Forwarded-For": "198.51.100.21"},
        )
    # IP 2 can still log in cleanly as alice@example.com
    ok = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "Secret123!"},
        headers={"X-Forwarded-For": "198.51.100.22"},
    )
    assert ok.status_code == 200

    # Distributed attack from 3 IPs against bob@example.com (4 + 4 + 2 = 10 failures)
    for ip, count in [("198.51.100.31", 4), ("198.51.100.32", 4), ("198.51.100.33", 2)]:
        for _ in range(count):
            r = await client.post(
                "/api/v1/auth/login",
                json={"email": "bob@example.com", "password": "WrongPassword1!"},
                headers={"X-Forwarded-For": ip},
            )
            assert r.status_code == 401

    # 11th attempt from a fresh IP hits temporary account-based protection
    acct_blocked = await client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": "Secret123!"},
        headers={"X-Forwarded-For": "198.51.100.34"},
    )
    assert acct_blocked.status_code == 429


@pytest.mark.asyncio
async def test_successful_login_releases_exact_reservation(
    client: AsyncClient, isolated_guard
) -> None:
    guard, fake_redis = isolated_guard
    for _ in range(4):
        r = await client.post(
            "/api/v1/auth/login",
            json={"email": "alice@example.com", "password": "WrongPassword1!"},
            headers={"X-Forwarded-For": "198.51.100.40"},
        )
        assert r.status_code == 401

    _, _, acct_key = guard._keys("198.51.100.40", "alice@example.com")
    assert len(fake_redis.zsets[acct_key]) == 4

    ok = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "Secret123!"},
        headers={"X-Forwarded-For": "198.51.100.40"},
    )
    assert ok.status_code == 200
    # Exact reservation from the successful login was released (still 4 prior failures, not 5)
    assert len(fake_redis.zsets[acct_key]) == 4


@pytest.mark.asyncio
async def test_rate_limit_expiry() -> None:
    guard = LoginBruteForceGuard(
        redis_url=None,
        max_attempts_per_ip=2,
        max_attempts_per_account=5,
        window_seconds=1,
    )
    await guard.acquire_attempt("198.51.100.50", "alice@example.com")
    await guard.acquire_attempt("198.51.100.50", "alice@example.com")
    with pytest.raises(RateLimitError):
        await guard.acquire_attempt("198.51.100.50", "alice@example.com")

    await asyncio.sleep(1.1)
    res_id = await guard.acquire_attempt("198.51.100.50", "alice@example.com")
    assert res_id


@pytest.mark.asyncio
async def test_redis_outage_falls_back_safely_without_disabling_protection() -> None:
    class BrokenRedis:
        async def eval(self, *args, **kwargs):
            raise ConnectionError("Redis unavailable")

    guard = LoginBruteForceGuard(
        redis_url="redis://broken:6379/0",
        max_attempts_per_ip=5,
        max_attempts_per_account=10,
        window_seconds=60,
        redis_client=BrokenRedis(),
    )

    async def attempt():
        try:
            await guard.acquire_attempt("198.51.100.60", "alice@example.com")
            return 401
        except RateLimitError:
            return 429

    results = await asyncio.gather(*(attempt() for _ in range(15)))
    assert results.count(401) == 5
    assert results.count(429) == 10


@pytest.mark.asyncio
async def test_concurrent_multi_worker_shared_redis_enforcement() -> None:
    shared_redis = FakeAtomicRedis()
    worker_a = LoginBruteForceGuard(
        redis_url="redis://shared:6379/0",
        max_attempts_per_ip=5,
        max_attempts_per_account=10,
        window_seconds=60,
        redis_client=shared_redis,
    )
    worker_b = LoginBruteForceGuard(
        redis_url="redis://shared:6379/0",
        max_attempts_per_ip=5,
        max_attempts_per_account=10,
        window_seconds=60,
        redis_client=shared_redis,
    )

    async def try_worker(g: LoginBruteForceGuard, ip: str):
        try:
            await g.acquire_attempt(ip, "alice@example.com")
            return 401
        except RateLimitError:
            return 429

    # 15 concurrent attempts split across 2 workers from different IPs against same account (limit=10)
    results = await asyncio.gather(
        *(
            try_worker(worker_a if i % 2 == 0 else worker_b, f"198.51.100.{70 + i}")
            for i in range(15)
        )
    )
    assert results.count(401) == 10
    assert results.count(429) == 5
