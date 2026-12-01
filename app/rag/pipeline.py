"""Pipeline de pregunta-respuesta: recuperar -> construir prompt -> LLM -> validar -> citar."""

import json
import logging
import re
import time
import uuid
from html import escape
from pathlib import Path

import yaml
from pydantic import ValidationError

from app.llm.base import LLMProvider, Usage
from app.llmops.cache import SemanticCache
from app.llmops.router import choose_model
from app.llmops.tracing import tracer
from app.rag.store import RetrievedChunk, VectorStore
from app.schemas import AskResponse, Citation, LLMAnswer, Meta, User

log = logging.getLogger(__name__)

CITATION_RE = re.compile(r"\[(S\d+)\]")
NO_CONTEXT_ANSWER = (
    "No he encontrado documentación accesible para tu rol que responda a esta pregunta. "
    "Si crees que debería existir, consulta con tu responsable."
)


def load_prompt(prompts_dir: Path, version: str) -> dict:
    return yaml.safe_load((prompts_dir / f"{version}.yaml").read_text(encoding="utf-8"))


def format_sources(chunks: list[RetrievedChunk]) -> str:
    return "\n".join(
        f'<source id="S{i}" title="{escape(c.title)}" section="{escape(c.section)}" '
        f'updated="{escape(c.updated)}">\n{c.text}\n</source>'
        for i, c in enumerate(chunks, start=1)
    )


def parse_llm_json_raw(raw: str) -> str:
    """Quita los bloques ```json que algunos modelos ponen alrededor del JSON."""
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())


def parse_llm_json(raw: str) -> LLMAnswer:
    """Valida la salida del modelo; tolera bloques ```json alrededor."""
    return LLMAnswer.model_validate(json.loads(parse_llm_json_raw(raw)))


class RAGPipeline:
    def __init__(self, llm: LLMProvider, store: VectorStore, prompt: dict, top_k: int, prefetch_k: int,
                 cache: SemanticCache | None = None, small_model: str | None = None):
        self.llm = llm
        self.store = store
        self.prompt = prompt
        self.top_k = top_k
        self.prefetch_k = prefetch_k
        self.cache = cache
        self.small_model = small_model

    async def retrieve(self, question: str, role: str, top_k: int | None = None,
                       vector: list[float] | None = None) -> tuple[list[RetrievedChunk], Usage]:
        usage = Usage(model="embeddings")
        if vector is None:
            emb = await self.llm.embed([question])
            vector, usage = emb.vectors[0], emb.usage
        with tracer.start_as_current_span("rag.retrieve") as span:
            chunks = await self.store.hybrid_search(vector, question, role, top_k or self.top_k, self.prefetch_k)
            span.set_attribute("hyperassist.role", role)
            span.set_attribute("hyperassist.chunks", len(chunks))
            span.set_attribute("hyperassist.docs", ",".join(sorted({c.doc_id for c in chunks})))
        return chunks, usage

    async def _generate(self, messages: list[dict], model: str | None = None) -> tuple[LLMAnswer, Usage]:
        """Llama al LLM en modo JSON. Si la salida no valida, reintenta una vez explicando el error."""
        total = Usage(model=model or getattr(self.llm, "chat_model", "unknown"))
        for attempt in (1, 2):
            result = await self.llm.chat(messages, json_mode=True, model=model)
            total.prompt_tokens += result.usage.prompt_tokens
            total.completion_tokens += result.usage.completion_tokens
            total.cost_usd += result.usage.cost_usd
            try:
                return parse_llm_json(result.content), total
            except (json.JSONDecodeError, ValidationError) as exc:
                log.warning("Salida no válida del LLM (intento %d): %s", attempt, exc)
                messages = messages + [
                    {"role": "assistant", "content": result.content},
                    {"role": "user", "content": f"Tu respuesta no es JSON válido según el formato pedido ({exc}). "
                                                "Devuelve solo el objeto JSON."},
                ]
        return LLMAnswer(answer=result.content.strip(), confidence="baja"), total

    async def ask(self, question: str, user: User, top_k: int | None = None) -> AskResponse:
        with tracer.start_as_current_span("rag.ask") as span:
            span.set_attribute("hyperassist.role", user.role)
            span.set_attribute("hyperassist.prompt_version", self.prompt["version"])
            response = await self._ask(question, user, top_k)
            span.set_attribute("hyperassist.cache_hit", response.meta.cache_hit)
            span.set_attribute("hyperassist.route", response.meta.route or "")
            return response

    async def _ask(self, question: str, user: User, top_k: int | None) -> AskResponse:
        request_id = uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        emb = await self.llm.embed([question])
        vector, emb_usage = emb.vectors[0], emb.usage

        # 1) Caché semántica (por rol y versión de prompt): reutiliza el embedding ya calculado
        if self.cache and top_k is None:
            hit = await self.cache.lookup(vector, user.role, self.prompt["version"])
            if hit:
                cached, similarity = hit
                resp = AskResponse.model_validate(cached)
                resp.meta = resp.meta.model_copy(update={
                    "request_id": request_id, "latency_ms": round((time.perf_counter() - t0) * 1000),
                    "retrieval_ms": 0, "llm_ms": 0, "prompt_tokens": emb_usage.prompt_tokens,
                    "completion_tokens": 0, "cost_usd": round(emb_usage.cost_usd, 8), "cache_hit": True,
                    "cache_similarity": round(similarity, 4),
                })
                return resp

        chunks, _ = await self.retrieve(question, user.role, top_k, vector=vector)
        t1 = time.perf_counter()
        route = choose_model(question, getattr(self.llm, "chat_model", "unknown"), self.small_model)

        if not chunks:  # sin contexto no se llama al LLM: ni coste ni riesgo de alucinación
            answer, usage = LLMAnswer(answer=NO_CONTEXT_ANSWER, confidence="baja"), Usage(model="none")
        else:
            user_msg = (
                self.prompt["user"]
                .replace("{sources}", format_sources(chunks))
                .replace("{role}", user.role)
                .replace("{question}", question)
            )
            messages = [{"role": "system", "content": self.prompt["system"]}, {"role": "user", "content": user_msg}]
            answer, usage = await self._generate(messages, model=route.model)
        t2 = time.perf_counter()

        # Solo se aceptan citas a fuentes que realmente se pasaron al modelo.
        valid = {f"S{i}": c for i, c in enumerate(chunks, start=1)}
        cited = [s for s in dict.fromkeys(answer.cited_sources + CITATION_RE.findall(answer.answer)) if s in valid]
        citations = [
            Citation(
                id=s, doc_id=valid[s].doc_id, title=valid[s].title, section=valid[s].section,
                source=valid[s].source, updated=valid[s].updated, snippet=valid[s].text[:280],
            )
            for s in cited
        ]
        meta = Meta(
            request_id=request_id,
            model=usage.model,
            prompt_version=self.prompt["version"],
            latency_ms=round((t2 - t0) * 1000),
            retrieval_ms=round((t1 - t0) * 1000),
            llm_ms=round((t2 - t1) * 1000),
            prompt_tokens=usage.prompt_tokens + emb_usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            cost_usd=round(usage.cost_usd + emb_usage.cost_usd, 8),
            chunks_retrieved=len(chunks),
            route=route.name if chunks else None,
        )
        response = AskResponse(answer=answer.answer, confidence=answer.confidence, citations=citations, meta=meta)
        if self.cache and chunks and top_k is None:
            await self.cache.store(vector, user.role, self.prompt["version"], question, response.model_dump())
        return response
