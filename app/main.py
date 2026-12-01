"""API de Hyperassist."""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app import db
from app.agent.loop import BudgetAgent, BudgetResponse
from app.agent.tools import ToolContext
from app.config import get_settings
from app.llm.base import LLMError
from app.llm.factory import build_provider
from app.observability import Metrics, setup_logging
from app.rag.ingest import ingest_documents, load_documents
from app.rag.pipeline import RAGPipeline, load_prompt
from app.rag.store import VectorStore
from app.schemas import AskRequest, AskResponse, BudgetRequest, SearchHit, User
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
    app.state.engine = db.build_engine(s.resolved_database_url)
    app.state.catalog = db.load_catalog(s.catalog_file)
    db.init_db(app.state.engine, app.state.catalog)
    app.state.agent = BudgetAgent(
        app.state.llm, load_prompt(s.prompts_dir, s.agent_prompt_version), app.state.catalog,
        max_steps=s.agent_max_steps,
    )
    if s.auto_ingest and await app.state.store.count() == 0:
        log.info("Colección vacía: indexando documentos de ejemplo", extra={"extra_fields": await run_ingest(app)})
    yield
    await app.state.llm.aclose()
    await app.state.store.close()
    app.state.engine.dispose()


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


PRICE_ROLES = ("jefe_obra", "administracion", "direccion")


@app.get("/precios")
async def list_prices(
    request: Request, texto: str | None = None, _: User = Depends(require_role(*PRICE_ROLES))
) -> list[dict]:
    return db.search_prices(request.app.state.engine, texto)


@app.post("/agent/presupuesto", response_model=BudgetResponse)
async def budget_agent(
    body: BudgetRequest, request: Request, user: User = Depends(require_role(*PRICE_ROLES))
) -> BudgetResponse:
    """Agente de presupuestos: RAG + SQL + reglas ITC-BT-25 mediante function calling."""
    state = request.app.state
    ctx = ToolContext(
        engine=state.engine,
        pipeline=state.pipeline,
        user=user,
        descuento_max_pct=state.catalog["reglas"]["descuento_max_sin_aprobacion_pct"],
    )
    response = await state.agent.run(body.descripcion, ctx)
    if response.presupuesto:
        detalle = {**response.presupuesto.model_dump(), "circuitos": response.circuitos.model_dump()
                   if response.circuitos else None, "supuestos": response.supuestos,
                   "revision": response.revision.model_dump() if response.revision else None}
        response.presupuesto_id = db.save_budget(state.engine, user.name, user.role, body.descripcion, detalle)
    log.info("agent", extra={"extra_fields": {"user": user.name, "role": user.role, "estado": response.estado,
                                              "pasos": response.meta.pasos, "cost_usd": response.meta.cost_usd,
                                              "latency_ms": response.meta.latency_ms}})
    return response


@app.post("/admin/ingest")
async def admin_ingest(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    try:
        return await run_ingest(request.app)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/metrics")
async def metrics(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    return request.app.state.metrics.snapshot()
