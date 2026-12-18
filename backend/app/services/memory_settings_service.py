from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models import ChatMemorySettings
from app.services.redis_memory import get_shared_redis_client

logger = logging.getLogger(__name__)

_SETTINGS_CACHE_KEY = "roadrescue:config:chat_memory_settings"
_SETTINGS_CACHE_TTL_SECONDS = 30


def default_memory_settings_dict() -> dict[str, Any]:
    return {
        "version": 1,
        "redis_memory_enabled": True,
        "redis_inactivity_timeout_minutes": 30,
        "max_cached_messages": 20,
        "summary_ttl_minutes": 60,
        "task_state_ttl_minutes": 30,
        "pending_action_ttl_minutes": 10,
        "pg_permanent_history_enabled": True,
        "pg_auto_persistence_enabled": True,
        "pg_restoration_enabled": True,
        "pg_retention_days": None,
        "restore_previous_conversation": True,
        "show_previous_conversations": True,
        "max_conversations_displayed": 20,
        "allow_new_conversation": True,
        "updated_at": None,
        "restart_required_settings": ["REDIS_URL (environment variable)"],
    }


def _serialize_settings(row: ChatMemorySettings) -> dict[str, Any]:
    return {
        "version": row.version,
        "redis_memory_enabled": row.redis_memory_enabled,
        "redis_inactivity_timeout_minutes": row.redis_inactivity_timeout_minutes,
        "max_cached_messages": row.max_cached_messages,
        "summary_ttl_minutes": row.summary_ttl_minutes,
        "task_state_ttl_minutes": row.task_state_ttl_minutes,
        "pending_action_ttl_minutes": row.pending_action_ttl_minutes,
        "pg_permanent_history_enabled": row.pg_permanent_history_enabled,
        "pg_auto_persistence_enabled": row.pg_auto_persistence_enabled,
        "pg_restoration_enabled": row.pg_restoration_enabled,
        "pg_retention_days": row.pg_retention_days,
        "restore_previous_conversation": row.restore_previous_conversation,
        "show_previous_conversations": row.show_previous_conversations,
        "max_conversations_displayed": row.max_conversations_displayed,
        "allow_new_conversation": row.allow_new_conversation,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "restart_required_settings": ["REDIS_URL (environment variable)"],
    }


class MemorySettingsService:
    """Manages admin-configurable Redis/PostgreSQL chat memory settings across workers."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        redis_client: Any = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self._redis = (
            redis_client if redis_client is not None else get_shared_redis_client(self.settings)
        )

    async def get_settings(self, *, bypass_cache: bool = False) -> dict[str, Any]:
        if not bypass_cache and self._redis is not None:
            try:
                cached = await self._redis.get(_SETTINGS_CACHE_KEY)
                if cached:
                    parsed = json.loads(cached)
                    if isinstance(parsed, dict):
                        return parsed
            except Exception:
                pass

        res = await self.session.execute(
            select(ChatMemorySettings).order_by(ChatMemorySettings.version.desc()).limit(1)
        )
        row = res.scalar_one_or_none()
        data = _serialize_settings(row) if row is not None else default_memory_settings_dict()

        if self._redis is not None:
            try:
                await self._redis.set(
                    _SETTINGS_CACHE_KEY,
                    json.dumps(data),
                    ex=_SETTINGS_CACHE_TTL_SECONDS,
                )
            except Exception:
                pass
        return data

    async def update_settings(
        self, *, payload: dict[str, Any], updated_by: UUID
    ) -> dict[str, Any]:
        res = await self.session.execute(
            select(ChatMemorySettings).order_by(ChatMemorySettings.version.desc()).limit(1)
        )
        row = res.scalar_one_or_none()
        if row is None:
            row = ChatMemorySettings(version=1, updated_by=updated_by)
            self.session.add(row)
        else:
            row.version = int(row.version) + 1
            row.updated_by = updated_by

        for field in (
            "redis_memory_enabled",
            "redis_inactivity_timeout_minutes",
            "max_cached_messages",
            "summary_ttl_minutes",
            "task_state_ttl_minutes",
            "pending_action_ttl_minutes",
            "pg_permanent_history_enabled",
            "pg_auto_persistence_enabled",
            "pg_restoration_enabled",
            "pg_retention_days",
            "restore_previous_conversation",
            "show_previous_conversations",
            "max_conversations_displayed",
            "allow_new_conversation",
        ):
            if field in payload:
                setattr(row, field, payload[field])

        await self.session.flush()
        await self.session.refresh(row)
        data = _serialize_settings(row)

        if self._redis is not None:
            try:
                await self._redis.set(
                    _SETTINGS_CACHE_KEY,
                    json.dumps(data),
                    ex=_SETTINGS_CACHE_TTL_SECONDS,
                )
            except Exception as exc:
                logger.warning("memory_settings_cache_update_failed type=%s", type(exc).__name__)
        return data
