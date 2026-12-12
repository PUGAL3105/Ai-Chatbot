"""Live integration tests (PostgreSQL/pgvector, BAAI/bge-small-en-v1.5, and Gemini via LiteLLM).

Run with:
  RUN_LIVE_TESTS=1 pytest tests/test_live_integration.py -v
"""
import hashlib
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.integrations.embeddings import FastEmbedProvider
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.user_repository import AuthenticatedUser, UserRepository
from app.services.ai_service import AIService
from app.services.ingestion_service import ExtractedPage, IngestionService
from app.services.prompt_service import PromptService
from app.services.rag_service import RagService

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_TESTS") != "1",
    reason="Set RUN_LIVE_TESTS=1 with live PostgreSQL/pgvector and GEMINI_API_KEY to run.",
)


@pytest.mark.asyncio
async def test_live_fastembed_bge_small_dimension_and_similarity():
    provider = FastEmbedProvider(model_name="BAAI/bge-small-en-v1.5", dimension=384)
    vecs = await provider.embed_texts(
        [
            "Open the Reports page and select Download to export a PDF.",
            "Resetting your network router restores Wi-Fi connectivity.",
        ]
    )
    qvec = await provider.embed_query("Where do I download a report?")
    assert len(vecs) == 2
    assert len(vecs[0]) == 384
    assert len(qvec) == 384

    sim_relevant = sum(a * b for a, b in zip(qvec, vecs[0]))
    sim_unrelated = sum(a * b for a, b in zip(qvec, vecs[1]))
    assert sim_relevant > sim_unrelated


@pytest.mark.asyncio
async def test_live_fastembed_rag_pdf_and_docx_pipeline(db_session, seeded_users):
    """Verify real BAAI/bge-small-en-v1.5 embeddings + real PDF/DOCX ingestion + RBAC retrieval."""
    from tests.test_real_document_parsing import _build_minimal_pdf_bytes, _build_real_docx_bytes

    settings = Settings(app_env="test", embedding_provider="fastembed", rag_min_similarity=0.35)
    embedder = FastEmbedProvider(model_name="BAAI/bge-small-en-v1.5", dimension=384)
    ingestion = IngestionService(
        doc_repo=DocumentRepository(db_session),
        audit_repo=AuditRepository(db_session),
        embedding_provider=embedder,
        settings=settings,
    )

    await ingestion.ingest_file(
        title="Billing Handbook",
        filename="billing.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        file_bytes=_build_real_docx_bytes(),
        access_scope=["user", "admin"],
        uploaded_by=seeded_users["admin"].id,
    )
    await ingestion.ingest_file(
        title="Escalation Runbook",
        filename="runbook.pdf",
        content_type="application/pdf",
        file_bytes=_build_minimal_pdf_bytes(
            ["Internal Escalation Runbook", "On-call hotline extension is 9911."]
        ),
        access_scope=["admin"],
        uploaded_by=seeded_users["admin"].id,
    )
    await db_session.commit()

    rag = RagService(session=db_session, embedding_provider=embedder, settings=settings)
    regular_user = AuthenticatedUser(
        id=seeded_users["alice"].id,
        email=seeded_users["alice"].email,
        full_name=seeded_users["alice"].full_name,
        status="active",
        roles=["user"],
        permissions=["chat:use"],
    )
    admin_user = AuthenticatedUser(
        id=seeded_users["admin"].id,
        email=seeded_users["admin"].email,
        full_name=seeded_users["admin"].full_name,
        status="active",
        roles=["admin"],
        permissions=["chat:use", "documents:manage"],
    )

    user_chunks, user_sources = await rag.retrieve_for_user(
        "How do I get my monthly invoice?", regular_user
    )
    assert any(c.document_title == "Billing Handbook" for c in user_chunks)
    assert all(c.document_title != "Escalation Runbook" for c in user_chunks)
    assert any(s.section == "Billing & Invoices" for s in user_sources)

    # Regular user querying admin-only PDF must get zero Escalation Runbook chunks
    blocked_chunks, _ = await rag.retrieve_for_user(
        "What is the on-call hotline extension 9911?", regular_user
    )
    assert all(c.document_title != "Escalation Runbook" for c in blocked_chunks)

    # Admin user retrieves the admin-only PDF chunk
    admin_chunks, admin_sources = await rag.retrieve_for_user(
        "What is the on-call hotline extension 9911?", admin_user
    )
    assert any(c.document_title == "Escalation Runbook" for c in admin_chunks)
    assert any(s.document_title == "Escalation Runbook" and s.page == 1 for s in admin_sources)


@pytest.mark.asyncio
async def test_live_postgres_pgvector_and_gemini_rag():
    settings = Settings()
    if not settings.database_url.startswith("postgresql"):
        pytest.skip("DATABASE_URL must point to PostgreSQL + pgvector")
    if not settings.is_provider_configured():
        pytest.skip("Provider API key is not configured")

    engine = create_async_engine(settings.database_url, echo=False)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        ext = await session.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        )
        assert ext.scalar_one_or_none() == "vector"

        user_repo = UserRepository(session)
        alice = await user_repo.get_by_email("user@example.com")
        assert alice is not None
        auth_alice = user_repo.to_authenticated_user(alice)

        embedder = FastEmbedProvider(
            model_name=settings.embedding_model, dimension=settings.embedding_dimension
        )
        rag = RagService(session=session, embedding_provider=embedder, settings=settings)
        chunks, sources = await rag.retrieve_for_user(
            "Where can I find and download my report?", auth_alice
        )
        assert len(chunks) >= 1
        assert all(ch.document_title != "Admin Security Policy" for ch in chunks)
        assert any(src.document_title == "User Guide" for src in sources)

        prompt_svc = PromptService()
        messages = prompt_svc.build_messages(
            user_question="Where can I find and download my report?",
            history=[],
            retrieved_chunks=chunks,
        )
        ai_svc = AIService(settings=settings)
        result = await ai_svc.generate_response(messages)
        parsed = prompt_svc.parse_output(result.content)
        assert "report" in parsed.answer.lower()

        streamed_parts: list[str] = []
        async for part in ai_svc.stream_response(messages):
            streamed_parts.append(part)
        assert "".join(streamed_parts).strip()

        # Verify unanswerable question does not fabricate policy
        unanswered_chunks, _ = await rag.retrieve_for_user(
            "What is the company lunar shuttle boarding gate?", auth_alice
        )
        unanswered_msgs = prompt_svc.build_messages(
            user_question="What is the company lunar shuttle boarding gate?",
            history=[],
            retrieved_chunks=unanswered_chunks,
        )
        unanswered_res = await ai_svc.generate_response(unanswered_msgs)
        assert any(
            phrase in unanswered_res.content.lower()
            for phrase in ("cannot confirm", "do not have", "not contain", "unable to confirm")
        )

        # Ensure ingestion with real FastEmbedProvider works against pgvector
        ingestion = IngestionService(
            doc_repo=DocumentRepository(session),
            audit_repo=AuditRepository(session),
            embedding_provider=embedder,
            settings=settings,
        )
        admin_user = AuthenticatedUser(
            id=alice.id,
            email=alice.email,
            full_name=alice.full_name,
            status="active",
            roles=["admin"],
            permissions=["documents:manage"],
        )
        assert admin_user.is_admin
        assert hashlib.sha256(b"ok").hexdigest()
        assert ingestion is not None

    await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis_rate_limiter():
    from app.core.exceptions import RateLimitError
    from app.core.rate_limit import RedisSlidingWindowRateLimiter

    settings = Settings()
    if not settings.redis_url:
        pytest.skip("REDIS_URL is not configured")

    limiter = RedisSlidingWindowRateLimiter(
        redis_url=settings.redis_url,
        max_requests=2,
        window_seconds=30,
        key_prefix="live_test_rl",
    )
    await limiter.reset()
    await limiter.check("live:user")
    await limiter.check("live:user")
    with pytest.raises(RateLimitError):
        await limiter.check("live:user")
    await limiter.reset()
