import hashlib
import io
import re
from dataclasses import dataclass
from typing import Sequence
from uuid import UUID

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.core.config import Settings, get_settings
from app.core.exceptions import InputValidationError
from app.integrations.embeddings import EmbeddingProvider, get_embedding_provider
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import DocumentRepository


@dataclass
class ExtractedPage:
    page: int
    section: str | None
    text: str


@dataclass
class IngestionResult:
    document_id: UUID
    title: str
    filename: str
    content_type: str
    version: int
    access_scope: list[str]
    status: str
    checksum: str
    chunks_created: int
    replaced_versions: int


def clean_text(raw: str) -> str:
    text = raw.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_text_chunks(
    text: str, chunk_size: int, chunk_overlap: int
) -> list[str]:
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    step = max(1, chunk_size - chunk_overlap)
    while start < len(text):
        end = min(len(text), start + chunk_size)
        slice_text = text[start:end]
        if end < len(text):
            # Prefer breaking on sentence or word boundary
            last_break = max(slice_text.rfind("\n"), slice_text.rfind(". "), slice_text.rfind(" "))
            if last_break > chunk_size // 2:
                end = start + last_break + 1
                slice_text = text[start:end]
        cleaned = slice_text.strip()
        if cleaned:
            chunks.append(cleaned)
        if end >= len(text):
            break
        start = max(start + 1, end - chunk_overlap)
        if start <= 0:
            start += step
    return chunks


class IngestionService:
    """Extracts, cleans, chunks, embeds, and versions approved PDF/DOCX documents."""

    ALLOWED_EXTENSIONS = {".pdf", ".docx"}

    def __init__(
        self,
        doc_repo: DocumentRepository,
        audit_repo: AuditRepository,
        embedding_provider: EmbeddingProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.doc_repo = doc_repo
        self.audit_repo = audit_repo
        self.settings = settings or get_settings()
        self.embedding_provider = embedding_provider or get_embedding_provider()

    @staticmethod
    def _extract_pdf_pages(file_bytes: bytes) -> list[ExtractedPage]:
        try:
            reader = PdfReader(io.BytesIO(file_bytes))
        except Exception as exc:
            raise InputValidationError("Unable to parse the uploaded PDF file.") from exc

        pages: list[ExtractedPage] = []
        for idx, page in enumerate(reader.pages, start=1):
            raw = page.extract_text() or ""
            cleaned = clean_text(raw)
            if cleaned:
                first_line = cleaned.splitlines()[0].strip()[:120]
                section = first_line if len(first_line) <= 80 else None
                pages.append(ExtractedPage(page=idx, section=section, text=cleaned))
        return pages

    @staticmethod
    def _extract_docx_pages(file_bytes: bytes) -> list[ExtractedPage]:
        try:
            doc = DocxDocument(io.BytesIO(file_bytes))
        except Exception as exc:
            raise InputValidationError("Unable to parse the uploaded DOCX file.") from exc

        pages: list[ExtractedPage] = []
        current_section: str | None = None
        buffer: list[str] = []
        virtual_page = 1

        for para in doc.paragraphs:
            text = clean_text(para.text)
            if not text:
                continue
            style_name = (para.style.name or "").lower() if para.style else ""
            if "heading" in style_name:
                if buffer:
                    pages.append(
                        ExtractedPage(
                            page=virtual_page,
                            section=current_section,
                            text="\n".join(buffer),
                        )
                    )
                    buffer.clear()
                    virtual_page += 1
                current_section = text[:120]
            else:
                buffer.append(text)

        if buffer:
            pages.append(
                ExtractedPage(
                    page=virtual_page,
                    section=current_section,
                    text="\n".join(buffer),
                )
            )
        return pages

    async def ingest_file(
        self,
        title: str,
        filename: str,
        content_type: str,
        file_bytes: bytes,
        access_scope: Sequence[str],
        uploaded_by: UUID | None,
    ) -> IngestionResult:
        lower_name = filename.lower().strip()
        if not any(lower_name.endswith(ext) for ext in self.ALLOWED_EXTENSIONS):
            raise InputValidationError(
                "Only approved PDF (.pdf) and Word (.docx) documents are supported."
            )
        if not file_bytes or len(file_bytes) > self.settings.max_request_body_bytes:
            raise InputValidationError("Uploaded file is empty or exceeds size limit.")

        if lower_name.endswith(".pdf"):
            if not file_bytes.startswith(b"%PDF"):
                raise InputValidationError("Invalid PDF file signature.")
            pages = self._extract_pdf_pages(file_bytes)
        else:
            if not file_bytes.startswith(b"PK"):
                raise InputValidationError("Invalid DOCX file signature.")
            pages = self._extract_docx_pages(file_bytes)

        if not pages:
            raise InputValidationError("No readable text could be extracted from document.")

        checksum = hashlib.sha256(file_bytes).hexdigest()
        return await self.ingest_pages(
            title=title,
            filename=filename,
            content_type=content_type,
            pages=pages,
            access_scope=list(access_scope),
            checksum=checksum,
            uploaded_by=uploaded_by,
        )

    async def ingest_pages(
        self,
        title: str,
        filename: str,
        content_type: str,
        pages: list[ExtractedPage],
        access_scope: list[str],
        checksum: str,
        uploaded_by: UUID | None,
    ) -> IngestionResult:
        clean_title = title.strip()[:255]
        if not clean_title:
            raise InputValidationError("Document title is required.")
        normalized_scope = sorted({r.strip().lower() for r in access_scope if r.strip()})
        if not normalized_scope:
            normalized_scope = ["user", "admin"]

        chunk_records: list[dict] = []
        chunk_texts: list[str] = []
        for page_item in pages:
            split_chunks = split_text_chunks(
                page_item.text,
                chunk_size=self.settings.rag_chunk_size,
                chunk_overlap=self.settings.rag_chunk_overlap,
            )
            for piece in split_chunks:
                chunk_texts.append(piece)
                chunk_records.append(
                    {
                        "page": page_item.page,
                        "section": page_item.section,
                        "chunk_text": piece,
                        "metadata": {
                            "title": clean_title,
                            "page": page_item.page,
                            "section": page_item.section,
                        },
                    }
                )

        embeddings = await self.embedding_provider.embed_texts(chunk_texts)
        for rec, vec in zip(chunk_records, embeddings):
            rec["embedding"] = vec

        existing_active = await self.doc_repo.get_active_by_title(clean_title)
        replaced = 0
        if existing_active:
            replaced = await self.doc_repo.mark_obsolete(existing_active)
        next_version = (await self.doc_repo.get_max_version_by_title(clean_title)) + 1

        doc = await self.doc_repo.create_document_with_chunks(
            title=clean_title,
            filename=filename,
            content_type=content_type,
            version=next_version,
            access_scope=normalized_scope,
            checksum=checksum,
            uploaded_by=uploaded_by,
            chunks=chunk_records,
        )

        await self.audit_repo.record(
            event_type="document_ingested",
            resource_type="document",
            resource_id=str(doc.id),
            outcome="success",
            user_id=uploaded_by,
            metadata={
                "title": doc.title,
                "version": doc.version,
                "chunks_created": len(chunk_records),
                "replaced_versions": replaced,
            },
        )

        return IngestionResult(
            document_id=doc.id,
            title=doc.title,
            filename=doc.filename,
            content_type=doc.content_type,
            version=doc.version,
            access_scope=doc.access_scope,
            status=doc.status,
            checksum=doc.checksum,
            chunks_created=len(chunk_records),
            replaced_versions=replaced,
        )
