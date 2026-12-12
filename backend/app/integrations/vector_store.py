import math
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import String, bindparam, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document, DocumentChunk


@dataclass
class RetrievedChunk:
    document_id: UUID
    document_title: str
    page: int
    section: str | None
    chunk_id: UUID
    chunk_text: str
    score: float


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class PgVectorStore:
    """Permission-filtered semantic retrieval over PostgreSQL + pgvector."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def search_permitted_chunks(
        self,
        query_embedding: list[float],
        user_roles: list[str],
        top_k: int = 5,
        min_similarity: float = 0.35,
    ) -> list[RetrievedChunk]:
        if not user_roles:
            return []

        dialect_name = self.session.bind.dialect.name if self.session.bind else "sqlite"
        if dialect_name == "postgresql":
            return await self._search_postgres(
                query_embedding=query_embedding,
                user_roles=user_roles,
                top_k=top_k,
                min_similarity=min_similarity,
            )
        return await self._search_fallback(
            query_embedding=query_embedding,
            user_roles=user_roles,
            top_k=top_k,
            min_similarity=min_similarity,
        )

    async def _search_postgres(
        self,
        query_embedding: list[float],
        user_roles: list[str],
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]:
        vector_literal = "[" + ",".join(f"{v:.8f}" for v in query_embedding) + "]"
        sql = text(
            """
            SELECT
                d.id AS document_id,
                d.title AS document_title,
                c.page AS page,
                c.section AS section,
                c.id AS chunk_id,
                c.chunk_text AS chunk_text,
                1 - (c.embedding <=> CAST(:qvec AS vector)) AS score
            FROM document_chunks c
            INNER JOIN documents d ON d.id = c.document_id
            WHERE d.status = 'active'
              AND jsonb_exists_any(d.access_scope, :roles)
              AND (1 - (c.embedding <=> CAST(:qvec AS vector))) >= :min_sim
            ORDER BY c.embedding <=> CAST(:qvec AS vector) ASC
            LIMIT :top_k
            """
        ).bindparams(bindparam("roles", type_=ARRAY(String)))
        result = await self.session.execute(
            sql,
            {
                "qvec": vector_literal,
                "roles": user_roles,
                "min_sim": min_similarity,
                "top_k": top_k,
            },
        )
        rows = result.mappings().all()
        return [
            RetrievedChunk(
                document_id=row["document_id"],
                document_title=row["document_title"],
                page=int(row["page"]),
                section=row["section"],
                chunk_id=row["chunk_id"],
                chunk_text=row["chunk_text"],
                score=float(row["score"]),
            )
            for row in rows
        ]

    async def _search_fallback(
        self,
        query_embedding: list[float],
        user_roles: list[str],
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]:
        stmt = (
            select(DocumentChunk, Document)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.status == "active")
        )
        result = await self.session.execute(stmt)
        user_role_set = set(user_roles)

        scored: list[RetrievedChunk] = []
        for chunk, doc in result.all():
            scope = set(doc.access_scope or [])
            if not (scope & user_role_set):
                # Enforce document-level permissions before ranking/returning chunks.
                continue
            score = _cosine_similarity(query_embedding, chunk.embedding)
            if score >= min_similarity:
                scored.append(
                    RetrievedChunk(
                        document_id=doc.id,
                        document_title=doc.title,
                        page=chunk.page,
                        section=chunk.section,
                        chunk_id=chunk.id,
                        chunk_text=chunk.chunk_text,
                        score=score,
                    )
                )

        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]
