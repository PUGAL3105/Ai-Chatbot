from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class DocumentOut(BaseModel):
    id: UUID
    title: str
    filename: str
    content_type: str
    version: int
    access_scope: list[str]
    status: str
    checksum: str
    chunk_count: int = 0
    uploaded_by: UUID | None = None
    uploaded_by_email: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentIngestResponse(BaseModel):
    success: bool = True
    document: DocumentOut
    chunks_created: int
    replaced_versions: int = 0


class DocumentDeleteResponse(BaseModel):
    success: bool = True
    document_id: UUID
    status: str = Field(default="obsolete")
