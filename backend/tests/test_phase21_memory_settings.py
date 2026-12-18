import asyncio
import json
import uuid
from typing import Any

import pytest

from app.core.config import Settings
from app.core.security import create_access_token
from app.db.models import Conversation, Message
from app.services.action_service import ActionService
from app.services.agent_orchestrator import AgentOrchestrator
from app.services.memory_settings_service import MemorySettingsService
from app.services.redis_memory import RedisAgentMemory


class FakeAsyncRedis:
    """In-memory fake async Redis supporting get/set/expire/delete/zset/incr/ping."""

    def __init__(self, *, fail_all: bool = False) -> None:
        self.fail_all = fail_all
        self.kv: dict[str, tuple[str, float | None]] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.now = 1000.0

    def advance(self, seconds: float) -> None:
        self.now += seconds
        expired = [k for k, (_, exp) in self.kv.items() if exp is not None and self.now >= exp]
        for k in expired:
            self.kv.pop(k, None)

    def _check(self) -> None:
        if self.fail_all:
            raise ConnectionError("Redis unavailable")

    async def ping(self) -> bool:
        self._check()
        return True

    async def get(self, key: str) -> str | None:
        self._check()
        item = self.kv.get(key)
        if not item:
            return None
        val, exp = item
        if exp is not None and self.now >= exp:
            self.kv.pop(key, None)
            return None
        return val

    async def set(self, key: str, value: Any, ex: int | None = None, nx: bool = False) -> bool:
        self._check()
        if nx and await self.get(key) is not None:
            return False
        exp = (self.now + ex) if ex is not None else None
        self.kv[key] = (str(value), exp)
        return True

    async def expire(self, key: str, seconds: int) -> bool:
        self._check()
        val = await self.get(key)
        if val is None:
            return False
        self.kv[key] = (val, self.now + seconds)
        return True

    async def delete(self, *keys: str) -> int:
        self._check()
        removed = 0
        for k in keys:
            if k in self.kv:
                self.kv.pop(k, None)
                removed += 1
        return removed

    async def incr(self, key: str) -> int:
        self._check()
        cur = int(await self.get(key) or 0) + 1
        self.kv[key] = (str(cur), None)
        return cur

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        self._check()
        zs = self.zsets.setdefault(key, {})
        zs.update(mapping)
        return len(mapping)

    async def zrem(self, key: str, *members: str) -> int:
        self._check()
        zs = self.zsets.get(key, {})
        removed = 0
        for m in members:
            if m in zs:
                zs.pop(m, None)
                removed += 1
        return removed

    async def zremrangebyscore(self, key: str, _min: Any, max_score: float) -> int:
        self._check()
        zs = self.zsets.get(key, {})
        to_del = [m for m, s in zs.items() if s <= float(max_score)]
        for m in to_del:
            zs.pop(m, None)
        return len(to_del)

    async def zcard(self, key: str) -> int:
        self._check()
        return len(self.zsets.get(key, {}))


class SequenceAgentAI:
    def __init__(self, answers: list[str]) -> None:
        self._answers = list(answers)
        self.calls: list[list[dict[str, Any]]] = []

    async def generate_agent_step(self, messages, tools):
        self.calls.append(messages)
        ans = self._answers.pop(0) if self._answers else "Done."
        return {"content": ans, "tool_calls": []}


@pytest.mark.asyncio
async def test_redis_ttl_refresh_expiry_and_pg_restoration(db_session, seeded_users):
    fake_redis = FakeAsyncRedis()
    settings = Settings(database_url="sqlite+aiosqlite:///:memory:", redis_url=None)
    memory = RedisAgentMemory(settings=settings, redis_client=fake_redis)
    user = seeded_users["alice"]

    # Admin configures 2-minute Redis inactivity timeout, max 4 cached messages
    mem_svc = MemorySettingsService(db_session, settings, redis_client=fake_redis)
    await mem_svc.update_settings(
        payload={
            "redis_memory_enabled": True,
            "redis_inactivity_timeout_minutes": 2,
            "max_cached_messages": 4,
            "pg_restoration_enabled": True,
        },
        updated_by=seeded_users["admin"].id,
    )
    await db_session.commit()

    convo = Conversation(user_id=user.id, title="Battery Help")
    db_session.add(convo)
    await db_session.flush()
    db_session.add_all(
        [
            Message(conversation_id=convo.id, role="user", content="My battery died.", status="completed"),
            Message(conversation_id=convo.id, role="assistant", content="I can help with battery jumpstart.", status="completed"),
        ]
    )
    await db_session.commit()

    # 1. Cold Redis cache -> restores chronological messages from PostgreSQL
    ai = SequenceAgentAI(["Here are nearby battery technicians.", "Technician is on the way."])
    from app.repositories.audit_repository import AuditRepository

    orch = AgentOrchestrator(
        session=db_session,
        ai_service=ai,
        audit_repo=AuditRepository(db_session),
        action_service=None,
        memory=memory,
        settings=settings,
    )
    events = [ev async for ev in orch.stream_execute(command="Find battery help", current_user=user, session_id=str(convo.id))]
    assert any(e[0] == "task.completed" for e in events)
    # First AI call received the restored 2 PG messages + current user command
    first_call_contents = [m["content"] for m in ai.calls[0] if m["role"] in {"user", "assistant"}]
    assert first_call_contents == [
        "My battery died.",
        "I can help with battery jumpstart.",
        "Find battery help",
    ]
    stats = await memory.get_monitoring_stats()
    assert stats["pg_restoration_events"] == 1
    assert stats["active_cached_conversations"] == 1

    # 2. Advance 90s (< 120s timeout): sliding TTL refreshes on activity
    fake_redis.advance(90)
    cached_before = await memory.get_messages(str(user.id), str(convo.id), refresh_ttl_seconds=120)
    assert len(cached_before) == 4  # bounded to max_cached_messages=4
    fake_redis.advance(90)  # 180s total, but only 90s since refresh -> still valid!
    assert len(await memory.get_messages(str(user.id), str(convo.id))) == 4

    # 3. Advance 130s (> 120s): Redis expires, PostgreSQL remains intact, restoration runs again
    fake_redis.advance(130)
    assert await memory.get_messages(str(user.id), str(convo.id)) == []
    # Persist the turn in PG as ConversationService does, then run another turn
    db_session.add_all(
        [
            Message(conversation_id=convo.id, role="user", content="Find battery help", status="completed"),
            Message(conversation_id=convo.id, role="assistant", content="Here are nearby battery technicians.", status="completed"),
        ]
    )
    await db_session.commit()

    events2 = [ev async for ev in orch.stream_execute(command="Any ETA?", current_user=user, session_id=str(convo.id))]
    assert any(e[0] == "task.completed" for e in events2)
    stats2 = await memory.get_monitoring_stats()
    assert stats2["pg_restoration_events"] == 2
    assert stats2["cache_expiration_events"] == 2


@pytest.mark.asyncio
async def test_concurrent_restoration_prevents_duplicates_and_isolates_users(db_session, seeded_users):
    fake_redis = FakeAsyncRedis()
    settings = Settings(database_url="sqlite+aiosqlite:///:memory:", redis_url=None)
    memory = RedisAgentMemory(settings=settings, redis_client=fake_redis)
    user = seeded_users["alice"]
    admin = seeded_users["admin"]

    pg_msgs = [
        {"role": "user", "content": "Msg 1"},
        {"role": "assistant", "content": "Reply 1"},
    ]
    res1, res2 = await asyncio.gather(
        memory.restore_messages(str(user.id), "sess-concurrent", pg_msgs, max_messages=20, ttl_seconds=600),
        memory.restore_messages(str(user.id), "sess-concurrent", pg_msgs, max_messages=20, ttl_seconds=600),
    )
    # Exactly one worker restores, zero duplicates
    assert [res1[1], res2[1]].count(True) == 1
    assert len(res1[0]) == 2
    assert len(res2[0]) == 2
    # Different user cannot see user's session
    assert await memory.get_messages(str(admin.id), "sess-concurrent") == []


@pytest.mark.asyncio
async def test_redis_outage_fallback_preserves_pg_restoration(db_session, seeded_users):
    failing_redis = FakeAsyncRedis(fail_all=True)
    settings = Settings(database_url="sqlite+aiosqlite:///:memory:", redis_url=None)
    memory = RedisAgentMemory(settings=settings, redis_client=failing_redis)
    user = seeded_users["alice"]

    convo = Conversation(user_id=user.id, title="Outage Test")
    db_session.add(convo)
    await db_session.flush()
    db_session.add(Message(conversation_id=convo.id, role="user", content="Prior question", status="completed"))
    await db_session.commit()

    from app.repositories.audit_repository import AuditRepository

    ai = SequenceAgentAI(["Recovered response."])
    orch = AgentOrchestrator(
        session=db_session,
        ai_service=ai,
        audit_repo=AuditRepository(db_session),
        action_service=None,
        memory=memory,
        settings=settings,
    )
    events = [ev async for ev in orch.stream_execute(command="Follow-up", current_user=user, session_id=str(convo.id))]
    assert any(e[0] == "task.completed" for e in events)
    stats = await memory.get_monitoring_stats()
    assert stats["redis_status"] == "degraded"


@pytest.mark.asyncio
async def test_admin_only_memory_settings_api_and_worker_cache_consistency(client, db_session, seeded_users, test_settings):
    # Standard user -> 403 Forbidden
    user_token = create_access_token(str(seeded_users["alice"].id), ["user"], test_settings)
    user_hdr = {"Authorization": f"Bearer {user_token}"}
    res_user_get = await client.get("/api/v1/agent/memory-settings", headers=user_hdr)
    assert res_user_get.status_code == 403
    res_user_put = await client.put(
        "/api/v1/agent/memory-settings",
        json={"redis_inactivity_timeout_minutes": 45},
        headers=user_hdr,
    )
    assert res_user_put.status_code == 403

    # Authenticated user can read non-sensitive UX policy
    res_policy = await client.get("/api/v1/agent/memory-policy", headers=user_hdr)
    assert res_policy.status_code == 200
    assert "redis_url" not in json.dumps(res_policy.json()).lower()

    # Admin -> 200 OK, persists & updates settings without exposing credentials
    admin_token = create_access_token(str(seeded_users["admin"].id), ["admin", "user"], test_settings)
    admin_hdr = {"Authorization": f"Bearer {admin_token}"}
    res_admin_get = await client.get("/api/v1/agent/memory-settings", headers=admin_hdr)
    assert res_admin_get.status_code == 200
    body = res_admin_get.json()
    assert body["settings"]["redis_inactivity_timeout_minutes"] == 30
    assert body["settings"]["pg_retention_days"] is None
    assert "monitoring" in body

    res_admin_put = await client.put(
        "/api/v1/agent/memory-settings",
        json={
            "redis_memory_enabled": True,
            "redis_inactivity_timeout_minutes": 45,
            "max_cached_messages": 25,
            "summary_ttl_minutes": 90,
            "task_state_ttl_minutes": 45,
            "pending_action_ttl_minutes": 15,
            "pg_permanent_history_enabled": True,
            "pg_auto_persistence_enabled": True,
            "pg_restoration_enabled": True,
            "pg_retention_days": None,
            "restore_previous_conversation": True,
            "show_previous_conversations": True,
            "max_conversations_displayed": 15,
            "allow_new_conversation": True,
        },
        headers=admin_hdr,
    )
    assert res_admin_put.status_code == 200
    updated = res_admin_put.json()["settings"]
    assert updated["redis_inactivity_timeout_minutes"] == 45
    assert updated["max_cached_messages"] == 25
    assert updated["version"] == 1 or updated["version"] >= 1
    assert "redis://" not in json.dumps(res_admin_put.json()).lower()
