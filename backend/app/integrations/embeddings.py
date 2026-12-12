import asyncio
import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from app.core.config import Settings, get_settings


class EmbeddingProvider(Protocol):
    dimension: int

    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, query: str) -> list[float]: ...


class FastEmbedProvider:
    """Local BAAI/bge-small-en-v1.5 embedding provider via fastembed (ONNX)."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", dimension: int = 384) -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        self.dimension = dimension
        self._model = TextEmbedding(model_name=model_name)

    def _embed_sync(self, texts: list[str]) -> list[list[float]]:
        vectors = list(self._model.embed(texts))
        return [[float(x) for x in vec] for vec in vectors]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await asyncio.to_thread(self._embed_sync, texts)

    async def embed_query(self, query: str) -> list[float]:
        res = await self.embed_texts([query])
        return res[0]


class DeterministicBowEmbeddingProvider:
    """Offline deterministic 384-dim normalized BOW/trigram embedding for unit/CI tests."""

    _TOKEN_RE = re.compile(r"[a-z0-9]+")

    def __init__(self, dimension: int = 384) -> None:
        self.dimension = dimension

    def _encode_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        tokens = self._TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        features: list[str] = list(tokens)
        for tok in tokens:
            if len(tok) >= 4:
                for i in range(len(tok) - 2):
                    features.append(tok[i : i + 3])

        for feat in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._encode_one(t) for t in texts]

    async def embed_query(self, query: str) -> list[float]:
        return self._encode_one(query)


@lru_cache
def get_embedding_provider(
    provider_name: str | None = None,
    model_name: str | None = None,
    dimension: int | None = None,
) -> EmbeddingProvider:
    settings: Settings = get_settings()
    provider = provider_name or settings.embedding_provider
    dim = dimension or settings.embedding_dimension
    model = model_name or settings.embedding_model

    if provider == "mock":
        return DeterministicBowEmbeddingProvider(dimension=dim)
    return FastEmbedProvider(model_name=model, dimension=dim)
