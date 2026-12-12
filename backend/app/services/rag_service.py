import logging
import time

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.integrations.embeddings import EmbeddingProvider, get_embedding_provider
from app.integrations.vector_store import PgVectorStore, RetrievedChunk
from app.repositories.user_repository import AuthenticatedUser
from app.schemas.chat import SourceReference

logger = logging.getLogger(__name__)


class RagService:
    """Permission-filtered RAG retrieval service."""

    def __init__(
        self,
        session: AsyncSession,
        embedding_provider: EmbeddingProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.embedding_provider = embedding_provider or get_embedding_provider()
        self.vector_store = PgVectorStore(session)

    async def retrieve_for_user(
        self,
        query: str,
        current_user: AuthenticatedUser,
        top_k: int | None = None,
        min_similarity: float | None = None,
    ) -> tuple[list[RetrievedChunk], list[SourceReference]]:
        start = time.monotonic()
        query_vec = await self.embedding_provider.embed_query(query)
        chunks = await self.vector_store.search_permitted_chunks(
            query_embedding=query_vec,
            user_roles=current_user.roles,
            top_k=top_k or self.settings.rag_top_k,
            min_similarity=(
                self.settings.rag_min_similarity
                if min_similarity is None
                else min_similarity
            ),
        )
        duration_ms = int((time.monotonic() - start) * 1000)
        logger.info(
            "rag_retrieval_completed roles=%s results=%d duration_ms=%d",
            current_user.roles,
            len(chunks),
            duration_ms,
        )

        sources: list[SourceReference] = []
        seen_keys: set[tuple[str, int, str | None]] = set()
        for ch in chunks:
            dedup_key = (str(ch.document_id), ch.page, ch.section)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            sources.append(
                SourceReference(
                    document_id=ch.document_id,
                    document_title=ch.document_title,
                    page=ch.page,
                    section=ch.section,
                    chunk_id=ch.chunk_id,
                    score=round(ch.score, 4),
                )
            )
        return chunks, sources
