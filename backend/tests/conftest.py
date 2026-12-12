import hashlib
from collections.abc import AsyncGenerator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.deps import get_ai_service, get_ingestion_service, get_rate_limiter
from app.core.config import Settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.models import User, UserRole
from app.db.session import get_db_session
from app.integrations.embeddings import DeterministicBowEmbeddingProvider
from app.main import create_app
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.user_repository import UserRepository
from app.services.ai_service import AIResult
from app.services.ingestion_service import ExtractedPage, IngestionService


class FakeAIService:
    """Controllable AI service double for API and workflow tests."""

    def __init__(self, reply: str = "You can download reports from the Reports page.") -> None:
        self.reply = reply
        self.calls: list[list[dict[str, str]]] = []
        self.model_alias = "gemini/gemini-2.5-flash"

    async def generate_response(self, messages: list[dict[str, str]]) -> AIResult:
        self.calls.append(messages)
        return AIResult(
            content=self.reply,
            model_alias=self.model_alias,
            latency_ms=42,
            token_usage={"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
        )


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        app_env="test",
        database_url="sqlite+aiosqlite:///:memory:",
        sync_database_url="sqlite:///:memory:",
        jwt_secret_key="test-secret-key-at-least-32-bytes-long",
        ai_model="gemini/gemini-2.5-flash",
        gemini_api_key="test-gemini-key-placeholder",
        embedding_provider="mock",
        rag_min_similarity=0.1,
        rate_limit_requests=20,
        rate_limit_window_seconds=60,
    )


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def seeded_users(db_session: AsyncSession) -> dict[str, User]:
    user_repo = UserRepository(db_session)
    user_role = await user_repo.ensure_role("user", ["chat:use", "create_ticket"])
    admin_role = await user_repo.ensure_role(
        "admin", ["chat:use", "create_ticket", "documents:manage", "conversations:manage"]
    )

    alice = User(
        email="alice@example.com",
        full_name="Alice User",
        hashed_password=hash_password("Secret123!"),
        status="active",
    )
    bob = User(
        email="bob@example.com",
        full_name="Bob User",
        hashed_password=hash_password("Secret123!"),
        status="active",
    )
    admin = User(
        email="admin@example.com",
        full_name="Admin User",
        hashed_password=hash_password("AdminSecret123!"),
        status="active",
    )
    disabled = User(
        email="disabled@example.com",
        full_name="Disabled User",
        hashed_password=hash_password("Secret123!"),
        status="inactive",
    )
    db_session.add_all([alice, bob, admin, disabled])
    await db_session.flush()

    db_session.add_all(
        [
            UserRole(user_id=alice.id, role_id=user_role.id),
            UserRole(user_id=bob.id, role_id=user_role.id),
            UserRole(user_id=admin.id, role_id=admin_role.id),
            UserRole(user_id=disabled.id, role_id=user_role.id),
        ]
    )
    await db_session.commit()
    return {"alice": alice, "bob": bob, "admin": admin, "disabled": disabled}


@pytest_asyncio.fixture
async def seeded_docs(
    db_session: AsyncSession, seeded_users: dict[str, User], test_settings: Settings
) -> dict[str, Any]:
    embedder = DeterministicBowEmbeddingProvider(dimension=384)
    ingestion = IngestionService(
        doc_repo=DocumentRepository(db_session),
        audit_repo=AuditRepository(db_session),
        embedding_provider=embedder,
        settings=test_settings,
    )
    user_doc = await ingestion.ingest_pages(
        title="User Guide",
        filename="user_guide.pdf",
        content_type="application/pdf",
        pages=[
            ExtractedPage(
                page=4,
                section="Reports",
                text=(
                    "To download a report, open the Reports page, select the report "
                    "from the table, and click Download."
                ),
            ),
            ExtractedPage(
                page=7,
                section="Service Requests",
                text=(
                    "To submit a service request, navigate to My Requests and click "
                    "New Request."
                ),
            ),
        ],
        access_scope=["user", "admin"],
        checksum=hashlib.sha256(b"user-guide-test").hexdigest(),
        uploaded_by=seeded_users["admin"].id,
    )
    admin_doc = await ingestion.ingest_pages(
        title="Admin Security Policy",
        filename="admin_policy.pdf",
        content_type="application/pdf",
        pages=[
            ExtractedPage(
                page=1,
                section="Secret Rotation",
                text=(
                    "Confidential admin vault key rotation procedure: rotate the master "
                    "HSM signing key every 90 days."
                ),
            )
        ],
        access_scope=["admin"],
        checksum=hashlib.sha256(b"admin-policy-test").hexdigest(),
        uploaded_by=seeded_users["admin"].id,
    )
    await db_session.commit()
    return {"user_doc": user_doc, "admin_doc": admin_doc}


@pytest.fixture
def fake_ai() -> FakeAIService:
    return FakeAIService()


@pytest_asyncio.fixture
async def client(
    db_session: AsyncSession,
    test_settings: Settings,
    fake_ai: FakeAIService,
) -> AsyncGenerator[AsyncClient, None]:
    app = create_app(settings=test_settings)
    limiter = SlidingWindowRateLimiter(
        max_requests=test_settings.rate_limit_requests,
        window_seconds=test_settings.rate_limit_window_seconds,
    )
    embedder = DeterministicBowEmbeddingProvider(dimension=384)

    async def override_db():
        yield db_session

    def override_settings():
        return test_settings

    def override_ai():
        return fake_ai

    def override_limiter():
        return limiter

    def override_ingestion():
        return IngestionService(
            doc_repo=DocumentRepository(db_session),
            audit_repo=AuditRepository(db_session),
            embedding_provider=embedder,
            settings=test_settings,
        )

    from app.api.deps import get_conversation_service
    from app.repositories.conversation_repository import ConversationRepository
    from app.services.action_service import ActionService
    from app.services.conversation_service import ConversationService
    from app.services.prompt_service import PromptService
    from app.services.rag_service import RagService

    def override_convo_service():
        convo_repo = ConversationRepository(db_session)
        audit_repo = AuditRepository(db_session)
        return ConversationService(
            convo_repo=convo_repo,
            audit_repo=audit_repo,
            rag_service=RagService(
                session=db_session, embedding_provider=embedder, settings=test_settings
            ),
            ai_service=fake_ai,  # type: ignore[arg-type]
            prompt_service=PromptService(),
            action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
            settings=test_settings,
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_ai_service] = override_ai
    app.dependency_overrides[get_rate_limiter] = override_limiter
    app.dependency_overrides[get_ingestion_service] = override_ingestion
    app.dependency_overrides[get_conversation_service] = override_convo_service

    # Override get_settings across FastAPI dependencies
    from app.core.config import get_settings

    app.dependency_overrides[get_settings] = override_settings

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


def auth_headers_for(user: User, roles: list[str], settings: Settings) -> dict[str, str]:
    token = create_access_token(subject=str(user.id), roles=roles, settings=settings)
    return {"Authorization": f"Bearer {token}"}
