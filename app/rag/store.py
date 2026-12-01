"""Acceso a Qdrant: colección con vector denso + disperso y filtrado por rol."""

import uuid
from dataclasses import dataclass

from qdrant_client import AsyncQdrantClient, models

from app.rag.sparse import sparse_vector

DENSE = "dense"
SPARSE = "sparse"


@dataclass
class RetrievedChunk:
    id: str
    doc_id: str
    title: str
    section: str
    text: str
    source: str
    updated: str
    score: float


class VectorStore:
    def __init__(self, url: str, api_key: str, collection: str, dim: int) -> None:
        self.client = AsyncQdrantClient(url=url, api_key=api_key or None) if url else AsyncQdrantClient(":memory:")
        self.collection = collection
        self.dim = dim
        self.local = not url

    async def ensure_collection(self) -> None:
        if await self.client.collection_exists(self.collection):
            return
        await self.client.create_collection(
            self.collection,
            vectors_config={DENSE: models.VectorParams(size=self.dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        # Índices de payload: el filtro por rol se evalúa dentro del motor, no en Python.
        if self.local:
            return
        for field in ("roles", "doc_id"):
            await self.client.create_payload_index(self.collection, field, models.PayloadSchemaType.KEYWORD)

    async def count(self) -> int:
        return (await self.client.count(self.collection)).count

    async def replace_document(self, doc_id: str, points: list[dict]) -> None:
        """Sustituye todos los fragmentos de un documento (reindexado idempotente)."""
        await self.client.delete(
            self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])
            ),
        )
        await self.client.upsert(
            self.collection,
            points=[
                models.PointStruct(
                    id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}#{p['payload']['chunk_index']}")),
                    vector={DENSE: p["dense"], SPARSE: sparse_vector(p["sparse_text"])},
                    payload=p["payload"],
                )
                for p in points
            ],
        )

    async def hybrid_search(
        self, dense: list[float], query_text: str, role: str, top_k: int, prefetch_k: int
    ) -> list[RetrievedChunk]:
        """Búsqueda semántica + léxica fusionadas con Reciprocal Rank Fusion.

        El control de acceso se aplica como filtro en *ambas* búsquedas: un fragmento
        que el rol no puede ver nunca llega al LLM.
        """
        acl = models.Filter(must=[models.FieldCondition(key="roles", match=models.MatchAny(any=[role]))])
        prefetch = [models.Prefetch(query=dense, using=DENSE, filter=acl, limit=prefetch_k)]
        sparse = sparse_vector(query_text)
        if sparse.indices:
            prefetch.append(models.Prefetch(query=sparse, using=SPARSE, filter=acl, limit=prefetch_k))
        result = await self.client.query_points(
            self.collection,
            prefetch=prefetch,
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=acl,
            limit=top_k,
            with_payload=True,
        )
        return [
            RetrievedChunk(
                id=str(p.id),
                doc_id=p.payload["doc_id"],
                title=p.payload["title"],
                section=p.payload.get("section", ""),
                text=p.payload["text"],
                source=p.payload.get("source", ""),
                updated=p.payload.get("updated", ""),
                score=round(p.score, 4),
            )
            for p in result.points
        ]

    async def close(self) -> None:
        await self.client.close()
