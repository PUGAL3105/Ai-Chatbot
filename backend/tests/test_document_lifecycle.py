import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import AuditEvent, DocumentStatus, User
from tests.conftest import FakeAIService, auth_headers_for
from tests.test_real_document_parsing import _build_minimal_pdf_bytes, _build_real_docx_bytes


@pytest.mark.asyncio
async def test_non_admin_blocked_from_document_lifecycle_endpoints(
    client: AsyncClient,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
):
    user_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    doc_id = seeded_docs["user_doc"].document_id

    resp_obsolete = await client.get(
        "/api/v1/documents?include_obsolete=true", headers=user_headers
    )
    assert resp_obsolete.status_code == 403

    resp_versions = await client.get(
        f"/api/v1/documents/{doc_id}/versions", headers=user_headers
    )
    assert resp_versions.status_code == 403

    resp_delete = await client.delete(
        f"/api/v1/documents/{doc_id}", headers=user_headers
    )
    assert resp_delete.status_code == 403


@pytest.mark.asyncio
async def test_admin_document_version_history_and_deactivation_excludes_rag(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    test_settings: Settings,
    fake_ai: FakeAIService,
):
    admin_headers = auth_headers_for(seeded_users["admin"], ["admin"], test_settings)
    user_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)

    # 1. Ingest v1 (DOCX)
    v1_resp = await client.post(
        "/api/v1/documents/ingest",
        headers=admin_headers,
        data={"title": "Travel Policy", "access_scope": "user,admin"},
        files={
            "file": (
                "travel_v1.docx",
                _build_real_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert v1_resp.status_code == 200
    v1_doc = v1_resp.json()["document"]
    assert v1_doc["version"] == 1
    assert v1_doc["status"] == DocumentStatus.ACTIVE.value
    assert v1_doc["uploaded_by_email"] == "admin@example.com"

    # 2. Ingest v2 (PDF) -> v1 becomes obsolete, v2 becomes active
    v2_resp = await client.post(
        "/api/v1/documents/ingest",
        headers=admin_headers,
        data={"title": "Travel Policy", "access_scope": "user,admin"},
        files={
            "file": (
                "travel_v2.pdf",
                _build_minimal_pdf_bytes(
                    [
                        "Travel Policy Version 2",
                        "International flights require director approval 14 days ahead.",
                    ]
                ),
                "application/pdf",
            )
        },
    )
    assert v2_resp.status_code == 200
    v2_doc = v2_resp.json()["document"]
    assert v2_doc["version"] == 2
    assert v2_resp.json()["replaced_versions"] == 1

    # 3. Admin checks version history
    hist_resp = await client.get(
        f"/api/v1/documents/{v2_doc['id']}/versions", headers=admin_headers
    )
    assert hist_resp.status_code == 200
    versions = hist_resp.json()
    assert len(versions) == 2
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["status"] == DocumentStatus.ACTIVE.value
    assert versions[1]["status"] == DocumentStatus.OBSOLETE.value

    # 4. RAG retrieves v2 before deactivation
    chat_before = await client.post(
        "/api/v1/chat/messages",
        headers=user_headers,
        json={"message": "Do international flights require director approval?"},
    )
    assert chat_before.status_code == 200
    assert any(
        s["document_title"] == "Travel Policy" for s in chat_before.json()["sources"]
    )

    # 5. Admin deactivates v2
    deact_resp = await client.delete(
        f"/api/v1/documents/{v2_doc['id']}", headers=admin_headers
    )
    assert deact_resp.status_code == 200
    assert deact_resp.json()["status"] == DocumentStatus.OBSOLETE.value

    # 6. Subsequent RAG query immediately excludes the deactivated document
    chat_after = await client.post(
        "/api/v1/chat/messages",
        headers=user_headers,
        json={"message": "Do international flights require director approval?"},
    )
    assert chat_after.status_code == 200
    assert all(
        s["document_title"] != "Travel Policy" for s in chat_after.json()["sources"]
    )

    # 7. Audit record preserved
    audit_res = await db_session.execute(
        select(AuditEvent).where(
            AuditEvent.event_type == "document_deactivated",
            AuditEvent.resource_id == v2_doc["id"],
        )
    )
    audit_event = audit_res.scalar_one_or_none()
    assert audit_event is not None
    assert audit_event.metadata_json["title"] == "Travel Policy"
    assert audit_event.metadata_json["version"] == 2
