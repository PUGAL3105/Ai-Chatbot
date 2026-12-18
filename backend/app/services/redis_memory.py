from __future__ import annotations

import json
import logging
import time
from typing import Any

import redis.asyncio as redis_async

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class RedisAgentMemory:
    """Short-term conversational & execution memory backed by Redis with safe in-memory fallback."""

    _fallback_store: dict[str, tuple[str, float]] = {}

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client: redis_async.Redis | None = None
        if self.settings.redis_url:
            self._client = redis_async.from_url(
                self.settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )

    @staticmethod
    def _key(user_id: str, session_id: str, suffix: str) -> str:
        return f"roadrescue:agent:{user_id}:{session_id}:{suffix}"

    async def _get_raw(self, key: str) -> str | None:
        if self._client is not None:
            try:
                return await self._client.get(key)
            except Exception as exc:
                logger.warning("redis_memory_get_fallback error_type=%s", type(exc).__name__)
        item = self._fallback_store.get(key)
        if not item:
            return None
        val, expires_at = item
        if time.time() > expires_at:
            self._fallback_store.pop(key, None)
            return None
        return val

    async def _set_raw(self, key: str, value: str, ttl_seconds: int) -> None:
        if self._client is not None:
            try:
                await self._client.set(key, value, ex=ttl_seconds)
                return
            except Exception as exc:
                logger.warning("redis_memory_set_fallback error_type=%s", type(exc).__name__)
        self._fallback_store[key] = (value, time.time() + ttl_seconds)

    async def _delete_raw(self, key: str) -> None:
        if self._client is not None:
            try:
                await self._client.delete(key)
            except Exception:
                pass
        self._fallback_store.pop(key, None)

    async def get_messages(self, user_id: str, session_id: str) -> list[dict[str, str]]:
        raw = await self._get_raw(self._key(user_id, session_id, "messages"))
        if not raw:
            return []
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
    ) -> list[dict[str, str]]:
        messages = await self.get_messages(user_id, session_id)
        messages.append({"role": "user", "content": user_text})
        if assistant_text.strip():
            messages.append({"role": "assistant", "content": assistant_text})
        bounded = messages[-self.settings.agent_memory_max_messages :]
        await self._set_raw(
            self._key(user_id, session_id, "messages"),
            json.dumps(bounded),
            self.settings.agent_session_ttl_seconds,
        )
        return bounded

    async def get_summary(self, user_id: str, session_id: str) -> str | None:
        return await self._get_raw(self._key(user_id, session_id, "summary"))

    async def set_summary(self, user_id: str, session_id: str, summary: str) -> None:
        await self._set_raw(
            self._key(user_id, session_id, "summary"),
            summary[:1000],
            self.settings.agent_session_ttl_seconds,
        )

    async def set_state(
        self, user_id: str, session_id: str, state: dict[str, Any]
    ) -> None:
        await self._set_raw(
            self._key(user_id, session_id, "state"),
            json.dumps(state),
            self.settings.agent_session_ttl_seconds,
        )

    async def get_state(self, user_id: str, session_id: str) -> dict[str, Any] | None:
        raw = await self._get_raw(self._key(user_id, session_id, "state"))
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None

    async def set_pending_action(
        self, user_id: str, session_id: str, action: dict[str, Any]
    ) -> None:
        await self._set_raw(
            self._key(user_id, session_id, "pending_action"),
            json.dumps(action),
            self.settings.agent_pending_action_ttl_seconds,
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
