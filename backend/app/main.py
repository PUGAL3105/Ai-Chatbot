from contextlib import asynccontextmanager
import ipaddress
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes.agent import router as agent_router
from app.api.routes.auth import router as auth_router
from app.api.routes.chat import router as chat_router
from app.api.routes.documents import router as documents_router
from app.api.routes.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, RateLimitError
from app.core.logging import configure_logging, correlation_id_ctx
from app.core.metrics import metrics
from app.db.base import Base
from app.db.seed import seed_initial_data
from app.db.session import get_engine, get_session_factory

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = get_settings()
    configure_logging(settings.log_level)
    settings.validate_startup()

    if settings.app_env == "development":
        engine = get_engine()
        if engine.dialect.name == "sqlite":
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            factory = get_session_factory()
            async with factory() as session:
                await seed_initial_data(session)
        else:
            # In PostgreSQL dev mode, seed if tables already exist via Alembic
            try:
                factory = get_session_factory()
                async with factory() as session:
                    await seed_initial_data(session)
            except SQLAlchemyError as exc:
                logger.warning("startup_seed_skipped reason=%s", type(exc).__name__)
    try:
        yield
    finally:
        from app.services.redis_memory import close_shared_redis_clients

        await close_shared_redis_clients()


_TRUSTED_PROXY_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_trusted_proxy(host: str | None) -> bool:
    """Trust forwarded proto headers only from local/private Docker bridge proxies."""
    if not host:
        return False
    if host == "testclient":
        return True
    try:
        addr = ipaddress.ip_address(host)
        return any(addr in net for net in _TRUSTED_PROXY_NETS)
    except ValueError:
        return False


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    app = FastAPI(
        title=cfg.app_name,
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if cfg.app_env != "production" else None,
        redoc_url=None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def correlation_and_security_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = correlation_id_ctx.set(req_id)

        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit():
            if int(content_length) > cfg.max_request_body_bytes:
                correlation_id_ctx.reset(token)
                return JSONResponse(
                    status_code=413,
                    content={
                        "success": False,
                        "error_code": "payload_too_large",
                        "detail": "Request payload exceeds the maximum allowed size.",
                        "request_id": req_id,
                    },
                    headers={"X-Request-ID": req_id},
                )

        start_ts = time.monotonic()
        try:
            response = await call_next(request)
        finally:
            correlation_id_ctx.reset(token)

        latency_ms = round((time.monotonic() - start_ts) * 1000, 2)
        await metrics.record_request(response.status_code, latency_ms)
        if request.url.path != "/health":
            logger.info(
                "http_request method=%s path=%s status=%d latency_ms=%.2f",
                request.method,
                request.url.path,
                response.status_code,
                latency_ms,
            )

        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        forwarded_proto = request.headers.get("x-forwarded-proto", "").lower()
        client_host = request.client.host if request.client else None
        if cfg.app_env == "production" and (
            request.url.scheme == "https"
            or (forwarded_proto == "https" and _is_trusted_proxy(client_host))
        ):
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        headers = {"X-Request-ID": correlation_id_ctx.get()}
        if isinstance(exc, RateLimitError):
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "error_code": exc.error_code,
                "detail": exc.safe_message,
                "request_id": correlation_id_ctx.get(),
            },
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = [
            {
                "field": ".".join(str(p) for p in err.get("loc", [])),
                "message": err.get("msg", "Invalid value"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "error_code": "validation_error",
                "detail": "Invalid request payload.",
                "errors": safe_errors,
                "request_id": correlation_id_ctx.get(),
            },
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_db_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error("database_error type=%s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={
                "success": False,
                "error_code": "database_unavailable",
                "detail": "A temporary storage error occurred. Please try again.",
                "request_id": correlation_id_ctx.get(),
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_server_error type=%s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "error_code": "internal_error",
                "detail": "An unexpected error occurred.",
                "request_id": correlation_id_ctx.get(),
            },
        )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(documents_router)
    app.include_router(agent_router)
    return app


app = create_app()
