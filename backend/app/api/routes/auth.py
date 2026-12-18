from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_login_guard
from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.rate_limit import LoginBruteForceGuard
from app.core.security import create_access_token, verify_password
from app.db.session import get_db_session
from app.repositories.audit_repository import AuditRepository
from app.repositories.user_repository import AuthenticatedUser, UserRepository
from app.schemas.auth import LoginRequest, TokenResponse, UserProfile

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


def _extract_client_ip(request: Request) -> str:
    from app.main import _is_trusted_proxy

    peer_ip = request.client.host if request.client else ""
    if _is_trusted_proxy(peer_ip):
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip()
        xri = request.headers.get("x-real-ip", "").strip()
        if xri:
            return xri
    return peer_ip or "unknown"


@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    payload: LoginRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    login_guard: LoginBruteForceGuard = Depends(get_login_guard),
) -> TokenResponse:
    client_ip = _extract_client_ip(request)
    reservation_id = await login_guard.acquire_attempt(client_ip, payload.email)

    user_repo = UserRepository(session)
    audit_repo = AuditRepository(session)
    user = await user_repo.get_by_email(payload.email)
    if user is None or not verify_password(payload.password, user.hashed_password):
        await audit_repo.record(
            event_type="auth_login_failed",
            resource_type="user",
            outcome="failed",
            metadata={"email": payload.email.lower()},
        )
        await session.commit()
        raise AuthenticationError("Invalid email or password.")

    if user.status != "active":
        raise AuthorizationError("User account is disabled.")

    await login_guard.release_attempt(client_ip, payload.email, reservation_id)

    auth_user = user_repo.to_authenticated_user(user)
    token = create_access_token(
        subject=str(auth_user.id),
        roles=auth_user.roles,
        settings=settings,
    )
    await audit_repo.record(
        event_type="auth_login_success",
        resource_type="user",
        resource_id=str(auth_user.id),
        outcome="success",
        user_id=auth_user.id,
    )
    await session.commit()

    return TokenResponse(
        access_token=token,
        expires_in=settings.jwt_expire_minutes * 60,
        user=UserProfile(
            id=auth_user.id,
            email=auth_user.email,
            full_name=auth_user.full_name,
            status=auth_user.status,
            roles=auth_user.roles,
            permissions=auth_user.permissions,
            created_at=user.created_at,
        ),
    )


@router.get("/me", response_model=UserProfile)
async def me(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserProfile:
    user = await UserRepository(session).get_by_id(current_user.id)
    if user is None:
        raise AuthenticationError("User not found.")
    return UserProfile(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        status=current_user.status,
        roles=current_user.roles,
        permissions=current_user.permissions,
        created_at=user.created_at,
    )
