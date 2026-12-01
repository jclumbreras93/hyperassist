"""API de Hyperassist."""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse

from app import db
from app.agent.loop import BudgetAgent, BudgetResponse
from app.agent.tools import ToolContext
from app.config import get_settings
from app.documents.extraction import DocumentoIlegible, Extractor
from app.documents.schemas import ResultadoDocumento
from app.documents.service import DocumentoDuplicado, TareaNoValida, listar, procesar_documento, resolver_tarea
from app.llm.base import LLMError
from app.llm.factory import build_provider
from app.llmops import store as llmops
from app.llmops.cache import SemanticCache
from app.llmops.tracing import TracedProvider, setup_tracing, tracer
from app.observability import setup_logging
from app.rag.ingest import ingest_documents, load_documents
from app.rag.pipeline import RAGPipeline, load_prompt
from app.rag.store import VectorStore
from app.schemas import AskRequest, AskResponse, BudgetRequest, ResolverTarea, SearchHit, User
from app.security import all_roles, get_current_user, require_role

log = logging.getLogger("hyperassist")


async def run_ingest(app: FastAPI) -> dict:
    s = get_settings()
    docs = load_documents(s.docs_dir, all_roles())
    result = await ingest_documents(docs, app.state.llm, app.state.store, s.chunk_size, s.chunk_overlap)
    if app.state.cache:  # la documentación ha cambiado: las respuestas guardadas ya no son fiables
        await app.state.cache.clear()
        result["cache"] = "vaciada"
    return result


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    app.state.tracing = setup_tracing()
    app.state.llm = TracedProvider(build_provider(s))
    app.state.store = VectorStore(s.qdrant_url, s.qdrant_api_key, s.collection, s.embedding_dim)
    await app.state.store.ensure_collection()
    app.state.cache = None
    if s.cache_enabled:
        app.state.cache = SemanticCache(app.state.store.client, f"{s.collection}_cache", s.embedding_dim,
                                        s.cache_threshold, s.cache_ttl_hours * 3600, local=app.state.store.local)
        await app.state.cache.ensure()
    app.state.pipeline = RAGPipeline(
        app.state.llm, app.state.store, load_prompt(s.prompts_dir, s.prompt_version), s.top_k, s.prefetch_k,
        cache=app.state.cache, small_model=s.small_model or None,
    )
    app.state.engine = db.build_engine(s.resolved_database_url)
    app.state.catalog = db.load_catalog(s.catalog_file)
    db.init_db(app.state.engine, app.state.catalog)
    db.seed_purchases(app.state.engine, db.load_catalog(s.purchases_file))
    app.state.extractor = Extractor(app.state.llm, load_prompt(s.prompts_dir, s.extraction_prompt_version))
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
async def llm_error_handler(request: Request, exc: LLMError) -> JSONResponse:
    log.error("Error del proveedor LLM: %s", exc)
    llmops.record(request.app.state.engine, request.url.path, None, ok=False)
    return JSONResponse(status_code=502, content={"detail": "El proveedor de IA no está disponible. Reinténtalo."})


@app.get("/health")
async def health(request: Request) -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "provider": s.llm_provider,
        "chat_model": s.chat_model,
        "indexed_chunks": await request.app.state.store.count(),
        "cache_entries": await request.app.state.cache.size() if request.app.state.cache else None,
        "router_small_model": s.small_model or None,
        "tracing": request.app.state.tracing,
    }


@app.get("/me", response_model=User)
async def me(user: User = Depends(get_current_user)) -> User:
    return user


@app.post("/ask", response_model=AskResponse)
async def ask(body: AskRequest, request: Request, user: User = Depends(get_current_user)) -> AskResponse:
    response = await request.app.state.pipeline.ask(body.question, user, body.top_k)
    m = response.meta
    llmops.record(request.app.state.engine, "/ask", user.role, model=m.model, prompt_version=m.prompt_version,
                  cache_hit=m.cache_hit, route=m.route, prompt_tokens=m.prompt_tokens,
                  completion_tokens=m.completion_tokens, cost_usd=m.cost_usd, latency_ms=m.latency_ms,
                  sin_contexto=m.chunks_retrieved == 0)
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
    with tracer.start_as_current_span("agent.presupuesto") as span:
        span.set_attribute("hyperassist.role", user.role)
        response = await state.agent.run(body.descripcion, ctx)
        span.set_attribute("hyperassist.estado", response.estado)
        span.set_attribute("hyperassist.herramientas", ",".join(t.herramienta for t in response.traza))
    m = response.meta
    llmops.record(state.engine, "/agent/presupuesto", user.role, model=m.model, prompt_version=m.prompt_version,
                  ok=response.estado == "completo", prompt_tokens=m.prompt_tokens,
                  completion_tokens=m.completion_tokens, cost_usd=m.cost_usd, latency_ms=m.latency_ms)
    if response.presupuesto:
        detalle = {**response.presupuesto.model_dump(), "circuitos": response.circuitos.model_dump()
                   if response.circuitos else None, "supuestos": response.supuestos,
                   "revision": response.revision.model_dump() if response.revision else None}
        response.presupuesto_id = db.save_budget(state.engine, user.name, user.role, body.descripcion, detalle)
    log.info("agent", extra={"extra_fields": {"user": user.name, "role": user.role, "estado": response.estado,
                                              "pasos": response.meta.pasos, "cost_usd": response.meta.cost_usd,
                                              "latency_ms": response.meta.latency_ms}})
    return response


DOC_ROLES = ("jefe_obra", "administracion", "direccion")
TASK_ROLES = ("jefe_obra", "administracion", "direccion")


@app.post("/documentos", response_model=ResultadoDocumento, status_code=201)
async def upload_document(
    request: Request, fichero: UploadFile = File(...), user: User = Depends(require_role(*DOC_ROLES))
) -> ResultadoDocumento:
    """Sube una factura o un albarán de proveedor (PDF o .txt): extracción, validación y conciliación."""
    state = request.app.state
    content = await fichero.read()
    try:
        result = await procesar_documento(state.engine, state.llm, state.extractor, content,
                                          fichero.filename or "documento", user, get_settings().ocr_enabled)
    except DocumentoDuplicado as exc:
        raise HTTPException(409, {"detail": str(exc), "documento_id": exc.documento_id}) from exc
    except DocumentoIlegible as exc:
        raise HTTPException(422, str(exc)) from exc
    m = result.meta
    llmops.record(state.engine, "/documentos", user.role, model=m["model"], prompt_version=m["prompt_version"],
                  prompt_tokens=m["prompt_tokens"], completion_tokens=m["completion_tokens"],
                  cost_usd=m["cost_usd"], latency_ms=m["latency_ms"])
    log.info("documento", extra={"extra_fields": {"user": user.name, "id": result.documento_id,
                                                  "tipo": result.tipo, "estado": result.estado, **result.meta}})
    return result


@app.get("/documentos")
async def list_documents(
    request: Request, estado: str | None = None, tipo: str | None = None,
    _: User = Depends(require_role(*DOC_ROLES)),
) -> list[dict]:
    rows = listar(request.app.state.engine, db.documentos, estado=estado, tipo=tipo)
    return [{k: v for k, v in r.items() if k not in ("datos", "sha256")} for r in rows]


@app.get("/documentos/{documento_id}")
async def get_document(documento_id: int, request: Request, _: User = Depends(require_role(*DOC_ROLES))) -> dict:
    rows = listar(request.app.state.engine, db.documentos, id=documento_id)
    if not rows:
        raise HTTPException(404, "Documento no encontrado")
    return rows[0]


@app.get("/pedidos")
async def list_orders(request: Request, _: User = Depends(require_role(*DOC_ROLES))) -> list[dict]:
    engine = request.app.state.engine
    pedidos = listar(engine, db.pedidos)
    for p in pedidos:
        p["lineas"] = listar(engine, db.lineas_pedido, pedido=p["numero"])
    return pedidos


@app.get("/tareas")
async def list_tasks(
    request: Request, estado: str | None = "abierta", user: User = Depends(require_role(*TASK_ROLES))
) -> list[dict]:
    """Bandeja de tareas de revisión. Dirección ve todas; el resto, las de su rol."""
    rol = None if user.role == "direccion" else user.role
    return listar(request.app.state.engine, db.tareas, estado=estado, asignado_rol=rol)


@app.post("/tareas/{tarea_id}/resolver")
async def resolve_task(
    tarea_id: int, body: ResolverTarea, request: Request, user: User = Depends(require_role(*TASK_ROLES))
) -> dict:
    try:
        return resolver_tarea(request.app.state.engine, tarea_id, body.aprobar, body.comentario, user)
    except TareaNoValida as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/admin/ingest")
async def admin_ingest(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    try:
        return await run_ingest(request.app)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/metrics")
async def metrics(
    request: Request, horas: int = Query(24, ge=1, le=24 * 90), endpoint: str | None = None,
    _: User = Depends(require_role("direccion")),
) -> dict:
    """Peticiones, errores, caché, tokens, coste y latencia por ventana de tiempo (persistido en BD)."""
    return llmops.metrics(request.app.state.engine, horas, endpoint)


@app.get("/metrics/degradacion")
async def degradation(
    request: Request, endpoint: str | None = None, _: User = Depends(require_role("direccion"))
) -> dict:
    """Compara las últimas 24 h con los 7 días anteriores y devuelve alertas (latencia, coste, errores, RAG)."""
    results = get_settings().prompts_dir.parent / "evals" / "results"
    return llmops.degradation(request.app.state.engine, endpoint=endpoint, results_dir=results)


@app.get("/admin/prompts")
async def prompts(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    """Versiones de prompt activas (el versionado vive en prompts/*.yaml y se registra en cada petición)."""
    s = get_settings()
    disponibles = sorted(p.stem for p in s.prompts_dir.glob("*.yaml"))
    return {"activos": {"rag": s.prompt_version, "agente": s.agent_prompt_version,
                        "extraccion": s.extraction_prompt_version}, "disponibles": disponibles}
