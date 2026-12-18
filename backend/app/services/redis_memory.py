from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import redis.asyncio as redis_async

from app.core.config import Settings, get_settings
from app.core.metrics import metrics

logger = logging.getLogger(__name__)

_ACTIVE_SESSIONS_ZSET = "roadrescue:agent:active_sessions"
_METRIC_EXPIRATIONS_KEY = "roadrescue:metrics:cache_expirations"
_METRIC_RESTORATIONS_KEY = "roadrescue:metrics:pg_restorations"
_METRIC_LAST_PERSIST_KEY = "roadrescue:metrics:last_persistence_at"
_FALLBACK_MAX_ENTRIES = 500

_shared_redis_clients: dict[str, redis_async.Redis] = {}


def get_shared_redis_client(settings: Settings | None = None) -> redis_async.Redis | None:
    """Return a shared, pooled async Redis client keyed by redis_url."""
    cfg = settings or get_settings()
    if not cfg.redis_url:
        return None
    client = _shared_redis_clients.get(cfg.redis_url)
    if client is None:
        client = redis_async.from_url(
            cfg.redis_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            max_connections=50,
        )
        _shared_redis_clients[cfg.redis_url] = client
    return client


async def close_shared_redis_clients() -> None:
    """Close all shared Redis connection pools cleanly during app shutdown."""
    clients = list(_shared_redis_clients.values())
    _shared_redis_clients.clear()
    for client in clients:
        try:
            await client.aclose()
        except Exception:
            pass


class RedisAgentMemory:
    """Short-term conversational & execution memory backed by Redis with safe in-memory fallback."""

    _fallback_store: dict[str, tuple[str, float]] = {}
    _session_locks: dict[str, asyncio.Lock] = {}

    def __init__(
        self,
        settings: Settings | None = None,
        redis_client: redis_async.Redis | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client: redis_async.Redis | None = (
            redis_client if redis_client is not None else get_shared_redis_client(self.settings)
        )

    @staticmethod
    def _key(user_id: str, session_id: str, suffix: str) -> str:
        return f"roadrescue:agent:{user_id}:{session_id}:{suffix}"

    @staticmethod
    def _session_member(user_id: str, session_id: str) -> str:
        return f"{user_id}:{session_id}"

    @classmethod
    def _get_session_lock(cls, user_id: str, session_id: str) -> asyncio.Lock:
        lock_key = f"{user_id}:{session_id}"
        lock = cls._session_locks.get(lock_key)
        if lock is None:
            if len(cls._session_locks) >= _FALLBACK_MAX_ENTRIES:
                # Evict unlocked entries to keep lock table bounded
                for k in list(cls._session_locks.keys())[:100]:
                    if not cls._session_locks[k].locked():
                        cls._session_locks.pop(k, None)
            lock = asyncio.Lock()
            cls._session_locks[lock_key] = lock
        return lock

    @classmethod
    def _prune_fallback_store(cls) -> None:
        now = time.time()
        expired = [k for k, (_, exp) in cls._fallback_store.items() if now > exp]
        for k in expired:
            cls._fallback_store.pop(k, None)
        while len(cls._fallback_store) >= _FALLBACK_MAX_ENTRIES:
            oldest_key = next(iter(cls._fallback_store))
            cls._fallback_store.pop(oldest_key, None)

    async def _get_raw(self, key: str, refresh_ttl: int | None = None) -> str | None:
        if self._client is not None:
            try:
                val = await self._client.get(key)
                if val is not None and refresh_ttl and refresh_ttl > 0:
                    await self._client.expire(key, refresh_ttl)
                return val
            except Exception as exc:
                logger.warning("redis_memory_get_fallback error_type=%s", type(exc).__name__)
        item = self._fallback_store.get(key)
        if not item:
            return None
        val, expires_at = item
        if time.time() > expires_at:
            self._fallback_store.pop(key, None)
            return None
        if refresh_ttl and refresh_ttl > 0:
            self._fallback_store[key] = (val, time.time() + refresh_ttl)
        return val

    async def _set_raw(self, key: str, value: str, ttl_seconds: int) -> None:
        ttl = max(1, int(ttl_seconds))
        if self._client is not None:
            try:
                await self._client.set(key, value, ex=ttl)
                return
            except Exception as exc:
                logger.warning("redis_memory_set_fallback error_type=%s", type(exc).__name__)
        self._prune_fallback_store()
        self._fallback_store[key] = (value, time.time() + ttl)

    async def _delete_raw(self, key: str) -> None:
        if self._client is not None:
            try:
                await self._client.delete(key)
            except Exception:
                pass
        self._fallback_store.pop(key, None)

    async def _touch_active_session(
        self, user_id: str, session_id: str, ttl_seconds: int
    ) -> None:
        member = self._session_member(user_id, session_id)
        expires_at = time.time() + max(1, int(ttl_seconds))
        if self._client is not None:
            try:
                await self._client.zadd(_ACTIVE_SESSIONS_ZSET, {member: expires_at})
                return
            except Exception:
                pass

    async def _remove_active_session(self, user_id: str, session_id: str) -> None:
        member = self._session_member(user_id, session_id)
        if self._client is not None:
            try:
                await self._client.zrem(_ACTIVE_SESSIONS_ZSET, member)
            except Exception:
                pass

    async def get_messages(
        self,
        user_id: str,
        session_id: str,
        *,
        refresh_ttl_seconds: int | None = None,
    ) -> list[dict[str, str]]:
        raw = await self._get_raw(
            self._key(user_id, session_id, "messages"),
            refresh_ttl=refresh_ttl_seconds,
        )
        if not raw:
            return []
        if refresh_ttl_seconds and refresh_ttl_seconds > 0:
            await self._touch_active_session(user_id, session_id, refresh_ttl_seconds)
        try:
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    async def append_turn(
        self,
        user_id: str,
        session_id: str,
        user_text: str,
        assistant_text: str,
        *,
        max_messages: int | None = None,
        ttl_seconds: int | None = None,
    ) -> list[dict[str, str]]:
        limit = max_messages or self.settings.agent_memory_max_messages
        ttl = ttl_seconds or self.settings.agent_session_ttl_seconds
        async with self._get_session_lock(user_id, session_id):
            messages = await self.get_messages(user_id, session_id)
            messages.append({"role": "user", "content": user_text})
            if assistant_text.strip():
                messages.append({"role": "assistant", "content": assistant_text})
            bounded = messages[-limit:]
            await self._set_raw(
                self._key(user_id, session_id, "messages"),
                json.dumps(bounded),
                ttl,
            )
            await self._touch_active_session(user_id, session_id, ttl)
            return bounded

    async def restore_messages(
        self,
        user_id: str,
        session_id: str,
        messages: list[dict[str, str]],
        *,
        max_messages: int | None = None,
        ttl_seconds: int | None = None,
    ) -> tuple[list[dict[str, str]], bool]:
        """Restore chronological messages into Redis if missing, guarding against races/duplicates."""
        limit = max_messages or self.settings.agent_memory_max_messages
        ttl = ttl_seconds or self.settings.agent_session_ttl_seconds
        msg_key = self._key(user_id, session_id, "messages")
        lock_key = self._key(user_id, session_id, "restore_lock")

        async with self._get_session_lock(user_id, session_id):
            existing = await self.get_messages(user_id, session_id, refresh_ttl_seconds=ttl)
            if existing:
                return existing, False

            acquired_dist_lock = False
            if self._client is not None:
                try:
                    acquired_dist_lock = bool(
                        await self._client.set(lock_key, "1", nx=True, ex=5)
                    )
                    if not acquired_dist_lock:
                        # Another worker is restoring; brief wait and re-check
                        await asyncio.sleep(0.05)
                        existing = await self.get_messages(
                            user_id, session_id, refresh_ttl_seconds=ttl
                        )
                        if existing:
                            return existing, False
                except Exception:
                    pass

            try:
                bounded = [
                    {"role": m["role"], "content": m["content"]}
                    for m in messages[-limit:]
                    if m.get("role") in {"user", "assistant"} and m.get("content")
                ]
                if not bounded:
                    return [], False
                await self._set_raw(msg_key, json.dumps(bounded), ttl)
                await self._touch_active_session(user_id, session_id, ttl)
                return bounded, True
            finally:
                if acquired_dist_lock and self._client is not None:
                    try:
                        await self._client.delete(lock_key)
                    except Exception:
                        pass

    async def get_summary(
        self,
        user_id: str,
        session_id: str,
        *,
        refresh_ttl_seconds: int | None = None,
    ) -> str | None:
        return await self._get_raw(
            self._key(user_id, session_id, "summary"),
            refresh_ttl=refresh_ttl_seconds,
        )

    async def set_summary(
        self,
        user_id: str,
        session_id: str,
        summary: str,
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        ttl = ttl_seconds or self.settings.agent_session_ttl_seconds
        await self._set_raw(
            self._key(user_id, session_id, "summary"),
            summary[:1000],
            ttl,
        )

    async def set_state(
        self,
        user_id: str,
        session_id: str,
        state: dict[str, Any],
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        ttl = ttl_seconds or self.settings.agent_session_ttl_seconds
        await self._set_raw(
            self._key(user_id, session_id, "state"),
            json.dumps(state),
            ttl,
        )

    async def get_state(
        self,
        user_id: str,
        session_id: str,
        *,
        refresh_ttl_seconds: int | None = None,
    ) -> dict[str, Any] | None:
        raw = await self._get_raw(
            self._key(user_id, session_id, "state"),
            refresh_ttl=refresh_ttl_seconds,
        )
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None

    async def set_pending_action(
        self,
        user_id: str,
        session_id: str,
        action: dict[str, Any],
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        ttl = ttl_seconds or self.settings.agent_pending_action_ttl_seconds
        await self._set_raw(
            self._key(user_id, session_id, "pending_action"),
            json.dumps(action),
            ttl,
        )

    async def get_pending_action(
        self, user_id: str, session_id: str
    ) -> dict[str, Any] | None:
        raw = await self._get_raw(self._key(user_id, session_id, "pending_action"))
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None

    async def clear_pending_action(self, user_id: str, session_id: str) -> None:
        await self._delete_raw(self._key(user_id, session_id, "pending_action"))

    async def clear_session(self, user_id: str, session_id: str) -> None:
        for suffix in ("messages", "summary", "state", "pending_action"):
            await self._delete_raw(self._key(user_id, session_id, suffix))
        await self._remove_active_session(user_id, session_id)

    async def record_cache_expiration(self) -> None:
        metrics.cache_expiration_events += 1
        if self._client is not None:
            try:
                await self._client.incr(_METRIC_EXPIRATIONS_KEY)
            except Exception:
                pass

    async def record_pg_restoration(self) -> None:
        metrics.pg_restoration_events += 1
        if self._client is not None:
            try:
                await self._client.incr(_METRIC_RESTORATIONS_KEY)
            except Exception:
                pass

    async def record_persistence_success(self, timestamp_iso: str) -> None:
        metrics.last_successful_persistence_at = timestamp_iso
        if self._client is not None:
            try:
                await self._client.set(_METRIC_LAST_PERSIST_KEY, timestamp_iso)
            except Exception:
                pass

    async def get_monitoring_stats(self) -> dict[str, Any]:
        """Return safe, O(log N) monitoring counters without scanning Redis keys."""
        redis_status = "disabled"
        active_cached = 0
        expirations = metrics.cache_expiration_events
        restorations = metrics.pg_restoration_events
        last_persist = metrics.last_successful_persistence_at

        if self._client is not None:
            try:
                await self._client.ping()
                redis_status = "ok"
                now = time.time()
                await self._client.zremrangebyscore(_ACTIVE_SESSIONS_ZSET, "-inf", now)
                active_cached = int(await self._client.zcard(_ACTIVE_SESSIONS_ZSET) or 0)
                exp_raw = await self._client.get(_METRIC_EXPIRATIONS_KEY)
                rest_raw = await self._client.get(_METRIC_RESTORATIONS_KEY)
                last_raw = await self._client.get(_METRIC_LAST_PERSIST_KEY)
                if exp_raw is not None:
                    expirations = int(exp_raw)
                if rest_raw is not None:
                    restorations = int(rest_raw)
                if last_raw is not None:
                    last_persist = last_raw
            except Exception:
                redis_status = "degraded"
        else:
            # Count active fallback message keys
            now = time.time()
            active_cached = sum(
                1
                for k, (_, exp) in self._fallback_store.items()
                if k.endswith(":messages") and exp > now
            )

        return {
            "redis_status": redis_status,
            "active_cached_conversations": active_cached,
            "cache_expiration_events": expirations,
            "pg_restoration_events": restorations,
            "last_successful_persistence_at": last_persist,
        }
