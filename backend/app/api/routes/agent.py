from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_permission
from app.core.config import Settings, get_settings
from app.db.models import AgentExecutionRecord
from app.db.session import get_db_session
from app.repositories.audit_repository import AuditRepository
from app.repositories.user_repository import AuthenticatedUser
from app.services.prompt_config_service import PromptConfigService
from app.services.road_rescue_service import RoadRescueService
from app.services.tool_registry import ToolRegistry

router = APIRouter(prefix="/api/v1/agent", tags=["Agent"])


class PromptConfigUpdateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    identity: str = Field(min_length=10, max_length=2000)
    personality: str = Field(min_length=5, max_length=500)
    capabilities: list[str] = Field(min_length=1, max_length=20)
    execution_policy: str = Field(min_length=10, max_length=3000)
    security_policy: str = Field(min_length=10, max_length=3000)
    response_format: str = Field(min_length=5, max_length=1000)
    max_iterations: int = Field(default=6, ge=1, le=12)


@router.get("/tools")
async def list_agent_tools(
    _user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    audit_repo = AuditRepository(session)
    rescue = RoadRescueService(session, audit_repo)
    registry = ToolRegistry(rescue)
    return [
        {
            "name": t.name,
            "description": t.description,
            "required_permission": t.required_permission,
            "requires_confirmation": t.requires_confirmation,
        }
        for t in registry.list_tools()
    ]


@router.get("/prompt")
async def get_active_system_prompt(
    _admin: AuthenticatedUser = Depends(require_permission("documents:manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    svc = PromptConfigService(session, settings)
    return await svc.get_active_config()


@router.put("/prompt")
async def update_active_system_prompt(
    payload: PromptConfigUpdateRequest,
    admin_user: AuthenticatedUser = Depends(require_permission("documents:manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    svc = PromptConfigService(session, settings)
    updated = await svc.update_config(
        name=payload.name,
        identity=payload.identity,
        personality=payload.personality,
        capabilities=payload.capabilities,
        execution_policy=payload.execution_policy,
        security_policy=payload.security_policy,
        response_format=payload.response_format,
        max_iterations=payload.max_iterations,
        updated_by=admin_user.id,
    )
    await AuditRepository(session).record(
        event_type="system_prompt_updated",
        resource_type="system_prompt",
        resource_id=str(updated["version"]),
        outcome="success",
        user_id=admin_user.id,
    )
    await session.commit()
    return updated


@router.get("/bookings")
async def list_user_bookings(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rescue = RoadRescueService(session, AuditRepository(session))
    return await rescue.get_booking_history(current_user)


@router.get("/vehicles")
async def list_user_vehicles(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rescue = RoadRescueService(session, AuditRepository(session))
    return await rescue.get_user_vehicles(current_user)


@router.get("/executions")
async def list_user_agent_executions(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    res = await session.execute(
        select(AgentExecutionRecord)
        .where(AgentExecutionRecord.user_id == current_user.id)
        .order_by(AgentExecutionRecord.created_at.desc())
        .limit(20)
    )
    return [
        {
            "id": str(r.id),
            "session_id": r.session_id,
            "command_text": r.command_text,
            "status": r.status,
            "tool_calls_count": r.tool_calls_count,
            "steps": r.steps,
            "created_at": r.created_at.isoformat(),
        }
        for r in res.scalars().all()
    ]
