from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.rate_limit import (
    LoginBruteForceGuard,
    RateLimiter,
    RedisSlidingWindowRateLimiter,
    SlidingWindowRateLimiter,
)
from app.core.security import decode_access_token
from app.db.session import get_db_session
from app.repositories.audit_repository import AuditRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.user_repository import AuthenticatedUser, UserRepository
from app.services.action_service import ActionService
from app.services.ai_service import AIService
from app.services.conversation_service import ConversationService
from app.services.ingestion_service import IngestionService
from app.services.prompt_service import PromptService
from app.services.rag_service import RagService

_bearer_scheme = HTTPBearer(auto_error=False)
_rate_limiter: RateLimiter | None = None
_login_guard: LoginBruteForceGuard | None = None


def get_login_guard(settings: Settings = Depends(get_settings)) -> LoginBruteForceGuard:
    global _login_guard
    if _login_guard is None:
        _login_guard = LoginBruteForceGuard(
            redis_url=settings.redis_url,
            max_attempts_per_ip=settings.auth_login_max_attempts_per_ip,
            max_attempts_per_account=settings.auth_login_max_attempts_per_account,
            window_seconds=settings.auth_login_window_seconds,
        )
    return _login_guard


def get_rate_limiter(settings: Settings = Depends(get_settings)) -> RateLimiter:
    global _rate_limiter
    if _rate_limiter is None:
        if settings.redis_url:
            _rate_limiter = RedisSlidingWindowRateLimiter(
                redis_url=settings.redis_url,
                max_requests=settings.rate_limit_requests,
                window_seconds=settings.rate_limit_window_seconds,
            )
        else:
            _rate_limiter = SlidingWindowRateLimiter(
                max_requests=settings.rate_limit_requests,
                window_seconds=settings.rate_limit_window_seconds,
            )
    return _rate_limiter


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Missing bearer authentication token.")

    payload = decode_access_token(credentials.credentials, settings)
    try:
        user_id = UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AuthenticationError("Invalid user identifier in token.") from exc

    repo = UserRepository(session)
    user = await repo.get_by_id(user_id)
    if user is None:
        raise AuthenticationError("User account no longer exists.")
    if user.status != "active":
        raise AuthorizationError("User account is inactive.")

    return repo.to_authenticated_user(user)


async def enforce_chat_rate_limit(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> None:
    client_host = request.client.host if request.client else "unknown"
    await limiter.check(f"user:{current_user.id}:{client_host}")


def require_permission(permission: str):
    async def _check(
        current_user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if not current_user.has_permission(permission):
            raise AuthorizationError(f"Missing required permission: {permission}")
        return current_user

    return _check


def get_ai_service(settings: Settings = Depends(get_settings)) -> AIService:
    return AIService(settings=settings)


def get_action_service(
    session: AsyncSession = Depends(get_db_session),
) -> ActionService:
    return ActionService(
        convo_repo=ConversationRepository(session),
        audit_repo=AuditRepository(session),
    )


def get_conversation_service(
    session: AsyncSession = Depends(get_db_session),
    ai_service: AIService = Depends(get_ai_service),
    settings: Settings = Depends(get_settings),
) -> ConversationService:
    convo_repo = ConversationRepository(session)
    audit_repo = AuditRepository(session)
    return ConversationService(
        convo_repo=convo_repo,
        audit_repo=audit_repo,
        rag_service=RagService(session=session, settings=settings),
        ai_service=ai_service,
        prompt_service=PromptService(),
        action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
        settings=settings,
    )


def get_ingestion_service(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IngestionService:
    return IngestionService(
        doc_repo=DocumentRepository(session),
        audit_repo=AuditRepository(session),
        settings=settings,
    )
