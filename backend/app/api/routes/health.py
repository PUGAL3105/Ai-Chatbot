from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_permission
from app.core.config import Settings, get_settings
from app.core.metrics import metrics
from app.db.session import get_db_session
from app.repositories.user_repository import AuthenticatedUser
from app.schemas.chat import ChatStatusResponse
from app.services.action_service import ActionService

router = APIRouter()


@router.get("/health", tags=["Health"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", tags=["Health"])
async def readiness(
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    db_status = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    redis_status = "disabled"
    if settings.redis_url:
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(
                settings.redis_url,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            try:
                await client.ping()
                redis_status = "ok"
            finally:
                await client.aclose()
        except Exception:
            redis_status = "degraded"

    overall = "ready" if db_status == "ok" else "not_ready"
    if db_status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": overall,
        "database": db_status,
        "redis": redis_status,
        "ai_provider_configured": settings.is_provider_configured(),
    }


@router.get("/api/v1/chat/status", response_model=ChatStatusResponse, tags=["Chat"])
async def chat_status(settings: Settings = Depends(get_settings)) -> ChatStatusResponse:
    configured = settings.is_provider_configured()
    return ChatStatusResponse(
        status="online" if configured else "degraded",
        provider_configured=configured,
        rag_enabled=True,
        allowed_routes=ActionService.get_allowed_routes(),
    )


from fastapi.responses import PlainTextResponse


@router.get("/api/v1/metrics", tags=["Observability"], response_model=None)
async def get_metrics(
    format: str = "json",
    _admin: AuthenticatedUser = Depends(require_permission("documents:manage")),
) -> dict | PlainTextResponse:
    if format.lower() == "prometheus":
        return PlainTextResponse(
            content=await metrics.to_prometheus_text(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )
    return await metrics.snapshot()
