"""API de Hyperassist."""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from app import db
from app.agent.loop import BudgetAgent, BudgetResponse
from app.agent.tools import ToolContext
from app.config import get_settings
from app.documents.extraction import DocumentoIlegible, Extractor
from app.documents.schemas import ResultadoDocumento
from app.documents.service import (
    DocumentoDuplicado,
    OriginalNoValido,
    TareaNoValida,
    eliminar_documento,
    ids_con_original,
    leer_original,
    listar,
    procesar_documento,
    resolver_tarea,
)
from app.guard import (
    BLOQUEADOS_EN_DEMO,
    CABECERA_CODIGO,
    MENSAJE_CODIGO,
    RUTAS_SIN_CODIGO,
    RateLimiter,
    codigo_valido,
    gasto_hoy_usd,
    ip_cliente,
)
from app.llm.base import LLMError
from app.llm.factory import build_provider, provider_location
from app.llmops import store as llmops
from app.llmops.cache import SemanticCache
from app.llmops.tracing import TracedProvider, setup_tracing, tracer
from app.observability import setup_logging
from app.privacy.compliance import AVISO_IA, audit, purge, transparency
from app.privacy.pii import pseudonymize, restore
from app.rag.ingest import ingest_documents, load_documents
from app.rag.pipeline import RAGPipeline, load_prompt
from app.rag.store import VectorStore
from app.schemas import AskRequest, AskResponse, BudgetRequest, Privacidad, ResolverTarea, SearchHit, User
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
    app.state.location = provider_location(s)
    app.state.store = VectorStore(s.qdrant_url, s.qdrant_api_key, s.collection, s.embedding_dim)
    await app.state.store.ensure_collection()
    app.state.limiter = RateLimiter(s.rate_limit_per_minute)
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


AI_PATHS = ("/ask", "/agent/", "/documentos")


@app.middleware("http")
async def public_exposure_guard(request: Request, call_next):
    """Código de acceso privado y frenos de gasto: endpoints bloqueados, límite por IP y tope diario."""
    s = get_settings()
    path = request.url.path
    if s.access_code and path not in RUTAS_SIN_CODIGO and not codigo_valido(
            s.access_code, request.headers.get(CABECERA_CODIGO)):
        return JSONResponse(status_code=401, content={"detail": MENSAJE_CODIGO})
    if s.public_demo and path.startswith(BLOQUEADOS_EN_DEMO):
        return JSONResponse(status_code=403, content={"detail": "Desactivado en la demo pública."})
    if request.method == "POST" and path.startswith(AI_PATHS):
        limiter = getattr(request.app.state, "limiter", None)
        if limiter and not limiter.permitir(ip_cliente(request.headers, request.client and request.client.host)):
            return JSONResponse(status_code=429, headers={"Retry-After": "60"},
                                content={"detail": "Demasiadas peticiones. Espera un minuto."})
        if s.daily_budget_usd > 0 and gasto_hoy_usd(request.app.state.engine) >= s.daily_budget_usd:
            return JSONResponse(status_code=429, content={
                "detail": "La demo ha alcanzado el gasto máximo de hoy. Vuelve a probar mañana."})
    return await call_next(request)


@app.middleware("http")
async def ai_transparency_header(request: Request, call_next):
    """Reglamento de IA, art. 50: las respuestas generadas por IA se marcan de forma legible por máquina."""
    response = await call_next(request)
    if request.method == "POST" and request.url.path.startswith(AI_PATHS):
        response.headers["X-AI-Generated"] = "true"
        response.headers["X-AI-Provider"] = get_settings().llm_provider
    return response


def apply_pii_policy(text: str):
    """Seudonimiza (o rechaza) los datos personales antes de que el texto llegue al modelo."""
    policy = get_settings().pii_policy
    if policy == "off":
        return text, {}, []
    result = pseudonymize(text)
    if result.detectado and policy == "block":
        raise HTTPException(422, {"detail": "El texto contiene datos personales. Elimínalos antes de enviarlo.",
                                  "tipos": result.tipos})
    return result.text, result.mapping, result.tipos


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
    question, mapping, pii = apply_pii_policy(body.question)
    response = await request.app.state.pipeline.ask(question, user, body.top_k)
    response.answer = restore(response.answer, mapping)
    response.aviso_ia = AVISO_IA
    response.privacidad = Privacidad(politica=get_settings().pii_policy, datos_personales_detectados=pii)
    m = response.meta
    audit(request.app.state.engine, usuario=user.name, rol=user.role, accion="consulta_rag",
          proveedor=get_settings().llm_provider, modelo=m.model, ubicacion=request.app.state.location,
          pii_tipos=pii, politica=get_settings().pii_policy, referencia=m.request_id,
          resultado="cache" if m.cache_hit else "ok")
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
    descripcion, mapping, pii = apply_pii_policy(body.descripcion)
    with tracer.start_as_current_span("agent.presupuesto") as span:
        span.set_attribute("hyperassist.role", user.role)
        span.set_attribute("hyperassist.pii_types", ",".join(pii))
        response = await state.agent.run(descripcion, ctx)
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
        # Minimización: en la BD se guarda la solicitud SIN datos personales
        response.presupuesto_id = db.save_budget(state.engine, user.name, user.role, descripcion, detalle)
    response.resumen = restore(response.resumen, mapping)
    response.supuestos = [restore(x, mapping) for x in response.supuestos]
    response.aviso_ia = AVISO_IA
    response.privacidad = {"politica": get_settings().pii_policy, "datos_personales_detectados": pii}
    audit(state.engine, usuario=user.name, rol=user.role, accion="presupuesto_agente",
          proveedor=get_settings().llm_provider, modelo=m.model, ubicacion=state.location, pii_tipos=pii,
          politica=get_settings().pii_policy, referencia=response.presupuesto_id, resultado=response.estado)
    log.info("agent", extra={"extra_fields": {"user": user.name, "role": user.role, "estado": response.estado,
                                              "pasos": response.meta.pasos, "cost_usd": response.meta.cost_usd,
                                              "latency_ms": response.meta.latency_ms}})
    return response


DOC_ROLES = ("jefe_obra", "administracion", "direccion")
TASK_ROLES = ("jefe_obra", "administracion", "direccion")


@app.post("/documentos", response_model=ResultadoDocumento, status_code=201)
async def upload_document(
    request: Request, fichero: UploadFile = File(...), original: UploadFile | None = File(None),
    user: User = Depends(require_role(*DOC_ROLES)),
) -> ResultadoDocumento:
    """Sube una factura o un albarán de proveedor (PDF o .txt): extracción, validación y conciliación.

    `original` (opcional): el fichero que se conserva para consultarlo después cuando no es el que se lee,
    p. ej. el PDF con las fotos de un escaneo cuyo texto ya se reconoció en el iPhone.
    """
    state = request.app.state
    content = await _leer_limitado(fichero)
    orig = (await _leer_limitado(original), original.filename or "original.pdf") if original else None
    try:
        result = await procesar_documento(state.engine, state.llm, state.extractor, content,
                                          fichero.filename or "documento", user, get_settings().ocr_enabled,
                                          original=orig)
    except OriginalNoValido as exc:
        raise HTTPException(422, str(exc)) from exc
    except DocumentoDuplicado as exc:
        raise HTTPException(409, {"detail": str(exc), "documento_id": exc.documento_id}) from exc
    except DocumentoIlegible as exc:
        raise HTTPException(422, str(exc)) from exc
    m = result.meta
    audit(state.engine, usuario=user.name, rol=user.role, accion=f"extraccion_{result.tipo}",
          proveedor=get_settings().llm_provider, modelo=m["model"], ubicacion=state.location,
          referencia=result.documento_id, resultado=result.estado)
    llmops.record(state.engine, "/documentos", user.role, model=m["model"], prompt_version=m["prompt_version"],
                  prompt_tokens=m["prompt_tokens"], completion_tokens=m["completion_tokens"],
                  cost_usd=m["cost_usd"], latency_ms=m["latency_ms"])
    log.info("documento", extra={"extra_fields": {"user": user.name, "id": result.documento_id,
                                                  "tipo": result.tipo, "estado": result.estado, **result.meta}})
    return result


async def _leer_limitado(fichero: UploadFile) -> bytes:
    limite = get_settings().max_upload_mb * 1024 * 1024
    content = await fichero.read(limite + 1)
    if len(content) > limite:
        raise HTTPException(413, f"El fichero supera {get_settings().max_upload_mb} MB.")
    return content


@app.get("/documentos")
async def list_documents(
    request: Request, estado: str | None = None, tipo: str | None = None,
    _: User = Depends(require_role(*DOC_ROLES)),
) -> list[dict]:
    engine = request.app.state.engine
    rows = listar(engine, db.documentos, estado=estado, tipo=tipo)
    con_original = ids_con_original(engine)
    return [{**{k: v for k, v in r.items() if k not in ("datos", "sha256")}, "tiene_original": r["id"] in con_original}
            for r in rows]


@app.get("/documentos/{documento_id}")
async def get_document(documento_id: int, request: Request, _: User = Depends(require_role(*DOC_ROLES))) -> dict:
    rows = listar(request.app.state.engine, db.documentos, id=documento_id)
    if not rows:
        raise HTTPException(404, "Documento no encontrado")
    return rows[0]


@app.get("/documentos/{documento_id}/original")
async def get_document_original(
    documento_id: int, request: Request, user: User = Depends(require_role(*DOC_ROLES))
) -> Response:
    """El fichero tal como se subió (PDF, imagen o texto), para abrirlo en el visor del dispositivo."""
    original = leer_original(request.app.state.engine, documento_id)
    if original is None:
        raise HTTPException(404, "Este documento no tiene el original guardado.")
    audit(request.app.state.engine, usuario=user.name, rol=user.role, accion="ver_original",
          proveedor="ninguno", modelo=None, ubicacion="servidor", referencia=str(documento_id), resultado="ok")
    nombre = "".join(c for c in original["fichero"] if c.isascii() and (c.isalnum() or c in "._-")) or "documento"
    media = original["mime"] + ("; charset=utf-8" if original["mime"] == "text/plain" else "")
    return Response(content=original["contenido"], media_type=media, headers={
        "Content-Disposition": f'inline; filename="{nombre}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    })


DELETE_ROLES = ("administracion", "direccion")


@app.delete("/documentos/{documento_id}")
async def delete_document(documento_id: int, request: Request, user: User = Depends(require_role(*DOC_ROLES))) -> dict:
    """Borra un documento subido por error, con su original y sus tareas.

    Administración y dirección pueden borrar cualquiera; el jefe de obra, solo los que ha subido él.
    El borrado queda en la auditoría (quién, cuándo y qué documento).
    """
    engine = request.app.state.engine
    rows = listar(engine, db.documentos, id=documento_id)
    if not rows:
        raise HTTPException(404, "Documento no encontrado")
    if user.role not in DELETE_ROLES and rows[0]["usuario"] != user.name:
        raise HTTPException(403, "Solo puedes borrar los documentos que has subido tú.")
    borrado = eliminar_documento(engine, documento_id)
    audit(engine, usuario=user.name, rol=user.role, accion="borrar_documento", proveedor="ninguno", modelo=None,
          ubicacion="servidor", resultado="borrado",
          referencia=f"{documento_id} {borrado['tipo']} {borrado['numero'] or 'sin número'}"[:60])
    return {"borrado": documento_id, "tareas_borradas": borrado["tareas_borradas"]}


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


@app.get("/transparencia")
async def transparency_info(request: Request) -> dict:
    """Información pública sobre el sistema de IA (sin autenticación)."""
    return transparency(get_settings(), request.app.state.location)


@app.get("/admin/auditoria")
async def audit_log(
    request: Request, usuario: str | None = None, accion: str | None = None,
    _: User = Depends(require_role("direccion")),
) -> list[dict]:
    """Registro de uso de la IA: quién, cuándo, para qué, qué proveedor y qué tipos de datos personales."""
    return listar(request.app.state.engine, db.auditoria, usuario=usuario, accion=accion)


@app.post("/admin/purgar")
async def purge_data(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    """Aplica los plazos de conservación configurados (también ejecutable como tarea programada)."""
    return purge(request.app.state.engine, get_settings())


@app.get("/admin/prompts")
async def prompts(request: Request, _: User = Depends(require_role("direccion"))) -> dict:
    """Versiones de prompt activas (el versionado vive en prompts/*.yaml y se registra en cada petición)."""
    s = get_settings()
    disponibles = sorted(p.stem for p in s.prompts_dir.glob("*.yaml"))
    return {"activos": {"rag": s.prompt_version, "agente": s.agent_prompt_version,
                        "extraccion": s.extraction_prompt_version}, "disponibles": disponibles}
