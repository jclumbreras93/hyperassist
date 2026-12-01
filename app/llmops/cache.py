"""Caché semántica de respuestas del RAG.

Reutiliza el embedding de la pregunta (que ya se calcula para la búsqueda), así que
consultar la caché no cuesta nada extra. Si una pregunta anterior es casi idéntica
(similitud coseno ≥ umbral) se devuelve su respuesta sin llamar al LLM.

Seguridad: la caché está separada por ROL y por VERSIÓN DE PROMPT. Una respuesta generada
para dirección (con tarifas confidenciales) nunca se sirve a un técnico. Se vacía al
reindexar documentos para no servir respuestas basadas en documentación antigua.
"""

import time
import uuid

from qdrant_client import AsyncQdrantClient, models


class SemanticCache:
    def __init__(self, client: AsyncQdrantClient, collection: str, dim: int, threshold: float = 0.95,
                 ttl_s: int = 7 * 24 * 3600, local: bool = False) -> None:
        self.client = client
        self.collection = collection
        self.dim = dim
        self.threshold = threshold
        self.ttl_s = ttl_s
        self.local = local

    async def ensure(self) -> None:
        if not await self.client.collection_exists(self.collection):
            await self.client.create_collection(
                self.collection, vectors_config=models.VectorParams(size=self.dim, distance=models.Distance.COSINE)
            )
            if not self.local:
                for field, schema in (("role", models.PayloadSchemaType.KEYWORD),
                                      ("prompt_version", models.PayloadSchemaType.KEYWORD),
                                      ("created", models.PayloadSchemaType.FLOAT)):
                    await self.client.create_payload_index(self.collection, field, schema)

    def _filter(self, role: str, prompt_version: str) -> models.Filter:
        return models.Filter(must=[
            models.FieldCondition(key="role", match=models.MatchValue(value=role)),
            models.FieldCondition(key="prompt_version", match=models.MatchValue(value=prompt_version)),
            models.FieldCondition(key="created", range=models.Range(gte=time.time() - self.ttl_s)),
        ])

    async def lookup(self, vector: list[float], role: str, prompt_version: str) -> tuple[dict, float] | None:
        res = await self.client.query_points(
            self.collection, query=vector, query_filter=self._filter(role, prompt_version),
            limit=1, with_payload=True, score_threshold=self.threshold,
        )
        if not res.points:
            return None
        p = res.points[0]
        return p.payload["response"], p.score

    async def store(self, vector: list[float], role: str, prompt_version: str, question: str, response: dict) -> None:
        await self.client.upsert(self.collection, points=[models.PointStruct(
            id=str(uuid.uuid4()), vector=vector,
            payload={"role": role, "prompt_version": prompt_version, "question": question,
                     "response": response, "created": time.time()},
        )])

    async def clear(self) -> None:
        if await self.client.collection_exists(self.collection):
            await self.client.delete_collection(self.collection)
        await self.ensure()

    async def size(self) -> int:
        return (await self.client.count(self.collection)).count
