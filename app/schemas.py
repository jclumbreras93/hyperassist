from typing import Literal

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=15)


class LLMAnswer(BaseModel):
    """Salida estructurada que se exige al modelo (validada con Pydantic)."""

    answer: str
    cited_sources: list[str] = Field(default_factory=list)
    confidence: Literal["alta", "media", "baja"] = "media"


class Citation(BaseModel):
    id: str
    doc_id: str
    title: str
    section: str
    source: str
    updated: str = ""
    snippet: str


class Meta(BaseModel):
    request_id: str
    model: str
    prompt_version: str
    latency_ms: int
    retrieval_ms: int
    llm_ms: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    chunks_retrieved: int
    route: str | None = None
    cache_hit: bool = False
    cache_similarity: float | None = None


class Privacidad(BaseModel):
    politica: str
    datos_personales_detectados: list[str] = Field(default_factory=list)


class AskResponse(BaseModel):
    answer: str
    confidence: Literal["alta", "media", "baja"]
    citations: list[Citation]
    meta: Meta
    aviso_ia: str | None = None
    privacidad: Privacidad | None = None


class SearchHit(BaseModel):
    doc_id: str
    title: str
    section: str
    updated: str = ""
    score: float
    text: str


class User(BaseModel):
    name: str
    role: str


class BudgetRequest(BaseModel):
    descripcion: str = Field(min_length=10, max_length=3000,
                             description="Descripción de la obra en lenguaje natural")


class ResolverTarea(BaseModel):
    aprobar: bool
    comentario: str = Field(min_length=3, max_length=1000, description="Motivo de la decisión (queda registrado)")
