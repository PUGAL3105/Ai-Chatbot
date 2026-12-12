from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document, DocumentChunk, DocumentStatus, User


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_active_by_title(self, title: str) -> list[Document]:
        stmt = select(Document).where(
            Document.title == title, Document.status == DocumentStatus.ACTIVE.value
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_max_version_by_title(self, title: str) -> int:
        stmt = select(func.coalesce(func.max(Document.version), 0)).where(
            Document.title == title
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def mark_obsolete(self, documents: list[Document]) -> int:
        now = datetime.now(timezone.utc)
        for doc in documents:
            doc.status = DocumentStatus.OBSOLETE.value
            doc.updated_at = now
        await self.session.flush()
        return len(documents)

    async def mark_failed(self, doc: Document) -> None:
        doc.status = DocumentStatus.FAILED.value
        doc.updated_at = datetime.now(timezone.utc)
        await self.session.flush()

    async def create_document_with_chunks(
        self,
        title: str,
        filename: str,
        content_type: str,
        version: int,
        access_scope: list[str],
        checksum: str,
        uploaded_by: UUID | None,
        chunks: list[dict[str, Any]],
    ) -> Document:
        doc = Document(
            title=title,
            filename=filename,
            content_type=content_type,
            version=version,
            access_scope=access_scope,
            status=DocumentStatus.PROCESSING.value,
            checksum=checksum,
            uploaded_by=uploaded_by,
        )
        self.session.add(doc)
        await self.session.flush()

        for idx, ch in enumerate(chunks):
            chunk = DocumentChunk(
                document_id=doc.id,
                chunk_index=idx,
                page=ch["page"],
                section=ch.get("section"),
                chunk_text=ch["chunk_text"],
                metadata_json=ch.get("metadata", {}),
                embedding=ch["embedding"],
            )
            self.session.add(chunk)

        doc.status = DocumentStatus.ACTIVE.value
        doc.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return doc

    async def list_documents(
        self, include_obsolete: bool = False
    ) -> list[tuple[Document, int, str | None]]:
        count_subq = (
            select(
                DocumentChunk.document_id,
                func.count(DocumentChunk.id).label("chunk_count"),
            )
            .group_by(DocumentChunk.document_id)
            .subquery()
        )
        stmt = (
            select(
                Document,
                func.coalesce(count_subq.c.chunk_count, 0).label("chunk_count"),
                User.email.label("uploaded_by_email"),
            )
            .outerjoin(count_subq, Document.id == count_subq.c.document_id)
            .outerjoin(User, Document.uploaded_by == User.id)
            .order_by(Document.updated_at.desc())
        )
        if not include_obsolete:
            stmt = stmt.where(Document.status == DocumentStatus.ACTIVE.value)
        result = await self.session.execute(stmt)
        return [(row[0], int(row[1]), row[2]) for row in result.all()]

    async def list_versions_by_title(
        self, title: str
    ) -> list[tuple[Document, int, str | None]]:
        count_subq = (
            select(
                DocumentChunk.document_id,
                func.count(DocumentChunk.id).label("chunk_count"),
            )
            .group_by(DocumentChunk.document_id)
            .subquery()
        )
        stmt = (
            select(
                Document,
                func.coalesce(count_subq.c.chunk_count, 0).label("chunk_count"),
                User.email.label("uploaded_by_email"),
            )
            .outerjoin(count_subq, Document.id == count_subq.c.document_id)
            .outerjoin(User, Document.uploaded_by == User.id)
            .where(Document.title == title)
            .order_by(Document.version.desc())
        )
        result = await self.session.execute(stmt)
        return [(row[0], int(row[1]), row[2]) for row in result.all()]

    async def get_document(self, document_id: UUID) -> Document | None:
        stmt = select(Document).where(Document.id == document_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
