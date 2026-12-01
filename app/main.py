"""API de Hyperassist."""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.llm.base import LLMError
from app.llm.factory import build_provider
from app.observability import Metrics, setup_logging
from app.rag.ingest import ingest_documents, load_documents
from app.rag.pipeline import RAGPipeline, load_prompt
from app.rag.store import VectorStore
from app.schemas import AskRequest, AskResponse, SearchHit, User
from app.security import all_roles, get_current_user, require_role

log = logging.getLogger("hyperassist")


async def run_ingest(app: FastAPI) -> dict:
    s = get_settings()
    docs = load_documents(s.docs_dir, all_roles())
    return await ingest_documents(docs, app.state.llm, app.state.store, s.chunk_size, s.chunk_overlap)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    app.state.llm = build_provider(s)
    app.state.store = VectorStore(s.qdrant_url, s.qdrant_api_key, s.collection, s.embedding_dim)
    await app.state.store.ensure_collection()
    app.state.pipeline = RAGPipeline(
        app.state.llm, app.state.store, load_prompt(s.prompts_dir, s.prompt_version), s.top_k, s.prefetch_k
    )
    app.state.metrics = Metrics()
    if s.auto_ingest and await app.state.store.count() == 0:
        log.info("Colección vacía: indexando documentos de ejemplo", extra={"extra_fields": await run_ingest(app)})
    yield
    await app.state.llm.aclose()
    await app.state.store.close()


app = FastAPI(
    title="Hyperassist",
    version="0.1.0",
    description="Asistente RAG con control de acceso para Instalaciones Eléctricas Tajo S.L.",
    lifespan=lifespan,
)


@app.exception_handler(LLMError)
async def llm_error_handler(_: Request, exc: LLMError) -> JSONResponse:
    log.error("Error del proveedor LLM: %s", exc)
    return JSONResponse(status_code=502, content={"detail": "El proveedor de IA no está disponible. Reinténtalo."})


@app.get("/health")
async def health(request: Request) -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "provider": s.llm_provider,
        "chat_model": s.chat_model,
        "indexed_chunks": await request.app.state.store.count(),
    }


@app.get("/me", response_model=User)
async def me(user: User = Depends(get_current_user)) -> User:
    return user


@app.post("/ask", response_model=AskResponse)
async def ask(body: AskRequest, request: Request, user: User = Depends(get_current_user)) -> AskResponse:
    response = await request.app.state.pipeline.ask(body.question, user, body.top_k)
    request.app.state.metrics.record(response.meta)
    log.info(
        "ask",
        extra={"extra_fields": {"user": user.name, "role": user.role, **response.meta.model_dump()}},
    )
    return response


@app.get("/search", response_model=list[SearchHit])
async def search(
    request: Request,
    q: str = Query(min_length=2),
    top_k: int = Query(5, ge=1, le=20),
    user: User = Depends(get_current_user),
) -> list[SearchHit]:
    """Solo recuperación (sin LLM): útil para depurar el RAG sin coste de generación."""
    chunks, _ = await request.app.state.pipeline.retrieve(q, user.role, top_k)
    return [
        SearchHit(doc_id=c.doc_id, title=c.title, section=c.section, updated=c.updated, score=c.score, text=c.text)
        for c in chunks
    ]


@app.post("/admin/ingest")
async def admin_ingest(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    try:
        return await run_ingest(request.app)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/metrics")
async def metrics(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    return request.app.state.metrics.snapshot()
