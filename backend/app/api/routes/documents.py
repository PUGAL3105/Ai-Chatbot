from pathlib import Path
import re
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_ingestion_service, require_permission
from app.core.config import Settings, get_settings
from app.core.exceptions import AuthorizationError, InputValidationError, NotFoundError
from app.db.models import Document
from app.db.session import get_db_session
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.user_repository import AuthenticatedUser
from app.schemas.documents import (
    DocumentDeleteResponse,
    DocumentIngestResponse,
    DocumentOut,
)
from app.services.ingestion_service import IngestionService

router = APIRouter(prefix="/api/v1/documents", tags=["Documents"])


def _serialize_document(
    doc: Document, chunk_count: int, uploaded_by_email: str | None = None
) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        title=doc.title,
        filename=doc.filename,
        content_type=doc.content_type,
        version=doc.version,
        access_scope=doc.access_scope,
        status=doc.status,
        checksum=doc.checksum,
        chunk_count=chunk_count,
        uploaded_by=doc.uploaded_by,
        uploaded_by_email=uploaded_by_email,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def _sanitize_filename(raw_name: str | None) -> str:
    candidate = (raw_name or "document.pdf").replace("\\", "/")
    basename = Path(candidate).name
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", basename).strip()
    return cleaned or "document.pdf"


async def _read_bounded_upload(file: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    chunk_size = 64 * 1024
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise InputValidationError(
                "Uploaded file exceeds the maximum allowed size."
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/ingest", response_model=DocumentIngestResponse)
async def ingest_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    access_scope: str = Form(default="user,admin"),
    current_user: AuthenticatedUser = Depends(require_permission("documents:manage")),
    service: IngestionService = Depends(get_ingestion_service),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> DocumentIngestResponse:
    file_bytes = await _read_bounded_upload(file, settings.max_request_body_bytes)
    safe_filename = _sanitize_filename(file.filename)
    roles = [r.strip().lower() for r in access_scope.split(",") if r.strip()]
    result = await service.ingest_file(
        title=title,
        filename=safe_filename,
        content_type=file.content_type or "application/octet-stream",
        file_bytes=file_bytes,
        access_scope=roles,
        uploaded_by=current_user.id,
    )
    doc = await DocumentRepository(session).get_document(result.document_id)
    await session.commit()
    assert doc is not None
    return DocumentIngestResponse(
        success=True,
        document=_serialize_document(
            doc, result.chunks_created, uploaded_by_email=current_user.email
        ),
        chunks_created=result.chunks_created,
        replaced_versions=result.replaced_versions,
    )


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    include_obsolete: bool = False,
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[DocumentOut]:
    if include_obsolete and not current_user.is_admin:
        raise AuthorizationError("Only administrators can view obsolete document history.")
    repo = DocumentRepository(session)
    rows = await repo.list_documents(include_obsolete=include_obsolete)
    user_roles = set(current_user.roles)
    output: list[DocumentOut] = []
    for doc, chunk_count, uploader_email in rows:
        if not current_user.is_admin and not (set(doc.access_scope) & user_roles):
            continue
        output.append(_serialize_document(doc, chunk_count, uploader_email))
    return output


@router.get("/{document_id}/versions", response_model=list[DocumentOut])
async def get_document_versions(
    document_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("documents:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> list[DocumentOut]:
    repo = DocumentRepository(session)
    doc = await repo.get_document(document_id)
    if doc is None:
        raise NotFoundError("Document not found.")

    rows = await repo.list_versions_by_title(doc.title)
    return [
        _serialize_document(ver_doc, chunk_count, uploader_email)
        for ver_doc, chunk_count, uploader_email in rows
    ]


@router.delete("/{document_id}", response_model=DocumentDeleteResponse)
async def deactivate_document(
    document_id: UUID,
    current_user: AuthenticatedUser = Depends(require_permission("documents:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> DocumentDeleteResponse:
    repo = DocumentRepository(session)
    doc = await repo.get_document(document_id)
    if doc is None:
        raise NotFoundError("Document not found.")
    await repo.mark_obsolete([doc])
    await AuditRepository(session).record(
        event_type="document_deactivated",
        resource_type="document",
        resource_id=str(doc.id),
        outcome="success",
        user_id=current_user.id,
        metadata={"title": doc.title, "version": doc.version},
    )
    await session.commit()
    return DocumentDeleteResponse(
        success=True,
        document_id=doc.id,
        status=doc.status,
    )
