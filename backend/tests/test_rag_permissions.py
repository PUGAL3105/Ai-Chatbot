import hashlib

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import User
from app.integrations.embeddings import DeterministicBowEmbeddingProvider
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.user_repository import AuthenticatedUser
from app.services.ingestion_service import ExtractedPage, IngestionService
from app.services.rag_service import RagService
from tests.conftest import auth_headers_for


@pytest.mark.asyncio
async def test_rag_permission_filtering_blocks_admin_docs_for_regular_user(
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
):
    embedder = DeterministicBowEmbeddingProvider(dimension=384)
    rag = RagService(session=db_session, embedding_provider=embedder, settings=test_settings)

    alice = AuthenticatedUser(
        id=seeded_users["alice"].id,
        email=seeded_users["alice"].email,
        full_name=seeded_users["alice"].full_name,
        status="active",
        roles=["user"],
        permissions=["chat:use"],
    )
    admin = AuthenticatedUser(
        id=seeded_users["admin"].id,
        email=seeded_users["admin"].email,
        full_name=seeded_users["admin"].full_name,
        status="active",
        roles=["admin"],
        permissions=["chat:use", "documents:manage"],
    )

    # Regular user querying exact admin secret rotation terms must get ZERO admin chunks
    user_chunks, _ = await rag.retrieve_for_user(
        "Confidential admin vault key rotation HSM signing key", alice
    )
    assert all(ch.document_title != "Admin Security Policy" for ch in user_chunks)

    # Admin user querying same terms receives the Admin Security Policy chunk
    admin_chunks, admin_sources = await rag.retrieve_for_user(
        "Confidential admin vault key rotation HSM signing key", admin
    )
    assert any(ch.document_title == "Admin Security Policy" for ch in admin_chunks)
    assert any(src.document_title == "Admin Security Policy" and src.page == 1 for src in admin_sources)


@pytest.mark.asyncio
async def test_rag_retrieves_user_guide_with_page_citations(
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
):
    embedder = DeterministicBowEmbeddingProvider(dimension=384)
    rag = RagService(session=db_session, embedding_provider=embedder, settings=test_settings)
    alice = AuthenticatedUser(
        id=seeded_users["alice"].id,
        email=seeded_users["alice"].email,
        full_name=seeded_users["alice"].full_name,
        status="active",
        roles=["user"],
        permissions=["chat:use"],
    )
    chunks, sources = await rag.retrieve_for_user("How do I download a report?", alice)
    assert len(chunks) >= 1
    assert sources[0].document_title == "User Guide"
    assert sources[0].page == 4
    assert sources[0].section == "Reports"


@pytest.mark.asyncio
async def test_document_versioning_replaces_obsolete_chunks(
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
):
    embedder = DeterministicBowEmbeddingProvider(dimension=384)
    ingestion = IngestionService(
        doc_repo=DocumentRepository(db_session),
        audit_repo=AuditRepository(db_session),
        embedding_provider=embedder,
        settings=test_settings,
    )
    v2 = await ingestion.ingest_pages(
        title="User Guide",
        filename="user_guide_v2.pdf",
        content_type="application/pdf",
        pages=[
            ExtractedPage(
                page=9,
                section="Reports v2",
                text="Version 2 report export: click Export CSV on the Reports toolbar.",
            )
        ],
        access_scope=["user", "admin"],
        checksum=hashlib.sha256(b"user-guide-v2").hexdigest(),
        uploaded_by=seeded_users["admin"].id,
    )
    await db_session.commit()
    assert v2.version == 2
    assert v2.replaced_versions == 1

    rag = RagService(session=db_session, embedding_provider=embedder, settings=test_settings)
    alice = AuthenticatedUser(
        id=seeded_users["alice"].id,
        email=seeded_users["alice"].email,
        full_name=seeded_users["alice"].full_name,
        status="active",
        roles=["user"],
        permissions=["chat:use"],
    )
    chunks, sources = await rag.retrieve_for_user("Export CSV on the Reports toolbar", alice)
    assert len(chunks) == 1
    assert sources[0].page == 9
    assert "Version 2" in chunks[0].chunk_text


@pytest.mark.asyncio
async def test_document_ingest_endpoint_requires_admin_and_validates_file(
    client: AsyncClient, seeded_users: dict[str, User], test_settings: Settings
):
    user_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    resp_forbidden = await client.post(
        "/api/v1/documents/ingest",
        headers=user_headers,
        data={"title": "Test Doc", "access_scope": "user"},
        files={"file": ("test.pdf", b"%PDF-1.4 dummy", "application/pdf")},
    )
    assert resp_forbidden.status_code == 403

    admin_headers = auth_headers_for(seeded_users["admin"], ["admin"], test_settings)
    resp_bad_ext = await client.post(
        "/api/v1/documents/ingest",
        headers=admin_headers,
        data={"title": "Bad File", "access_scope": "user"},
        files={"file": ("script.exe", b"MZ...", "application/octet-stream")},
    )
    assert resp_bad_ext.status_code == 422
