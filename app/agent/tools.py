"""Herramientas del agente: esquemas JSON (generados desde Pydantic) + implementación.

Cada herramienta valida sus argumentos con Pydantic. Si el modelo se equivoca (un código
que no existe, un IVA no permitido...), recibe el error como resultado de la herramienta
y puede corregirse en el siguiente paso, en lugar de romper la petición.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.engine import Engine

from app import db
from app.agent.budget import CodigoDesconocido, Presupuesto, PresupuestoIn, calcular_presupuesto
from app.agent.electrical import ResultadoCircuitos, ViviendaInput, calcular_circuitos
from app.agent.review import Revision, revisar
from app.rag.pipeline import RAGPipeline
from app.schemas import User

Categoria = Literal["mano_obra", "desplazamiento", "puntos", "tomas", "circuitos", "cuadros", "tierra", "tramites",
                    "sueltos"]


class ConsultaPreciosIn(BaseModel):
    texto: str | None = Field(default=None, description="Texto a buscar en la descripción o el código")
    categoria: Categoria | None = Field(default=None, description="Filtrar por categoría")


class BusquedaIn(BaseModel):
    consulta: str = Field(min_length=3, description="Qué buscar en la normativa y los procedimientos internos")


@dataclass
class AgentState:
    """Resultados deterministas que la API devuelve tal cual (el LLM no puede alterarlos)."""

    circuitos: ResultadoCircuitos | None = None
    presupuesto: Presupuesto | None = None
    revision: Revision | None = None
    fuentes: list[dict] = field(default_factory=list)


@dataclass
class ToolContext:
    engine: Engine
    pipeline: RAGPipeline
    user: User
    descuento_max_pct: float
    state: AgentState = field(default_factory=AgentState)


@dataclass
class Tool:
    name: str
    description: str
    model: type[BaseModel]
    run: Callable[[BaseModel, ToolContext], Awaitable[Any]]

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description,
                         "parameters": _inline_refs(self.model.model_json_schema())},
        }


def _inline_refs(schema: dict) -> dict:
    """Sustituye los $ref de Pydantic por su definición: algunos proveedores no admiten $defs."""
    defs = schema.pop("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(dict(defs[node["$ref"].split("/")[-1]]))
            return {k: resolve(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [resolve(x) for x in node]
        return node

    return resolve(schema)


# --- Implementaciones ------------------------------------------------------------

async def _circuitos(args: ViviendaInput, ctx: ToolContext) -> dict:
    ctx.state.circuitos = calcular_circuitos(args)
    return ctx.state.circuitos.model_dump()


async def _precios(args: ConsultaPreciosIn, ctx: ToolContext) -> dict:
    items = db.search_prices(ctx.engine, args.texto, args.categoria)
    return {"precios": items, "iva_incluido": False}


async def _documentacion(args: BusquedaIn, ctx: ToolContext) -> dict:
    chunks, _ = await ctx.pipeline.retrieve(args.consulta, ctx.user.role, top_k=4)
    for c in chunks:
        ref = {"doc_id": c.doc_id, "title": c.title, "section": c.section, "updated": c.updated}
        if ref not in ctx.state.fuentes:
            ctx.state.fuentes.append(ref)
    return {"fragmentos": [{"titulo": c.title, "seccion": c.section, "revisado": c.updated, "texto": c.text}
                           for c in chunks]}


async def _presupuesto(args: PresupuestoIn, ctx: ToolContext) -> dict:
    catalogo = db.prices_by_code(ctx.engine, [ln.codigo for ln in args.lineas])
    presupuesto = calcular_presupuesto(args, catalogo, ctx.descuento_max_pct)
    revision = revisar(presupuesto, ctx.state.circuitos)
    ctx.state.presupuesto, ctx.state.revision = presupuesto, revision
    out = presupuesto.model_dump()
    out["revision_tecnica"] = {
        "ok": revision.ok,
        "errores": [c.detalle for c in revision.errores],
        "instruccion": "Presupuesto revisado sin errores: responde con el JSON final." if revision.ok
        else "Corrige las líneas indicadas y vuelve a llamar a calcular_presupuesto.",
    }
    return out


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool("calcular_circuitos",
             "Aplica la ITC-BT-25: grado de electrificación, circuitos, secciones, PIAs y diferenciales mínimos "
             "de una vivienda. Úsala siempre antes de presupuestar una instalación de vivienda.",
             ViviendaInput, _circuitos),
        Tool("consultar_precios",
             "Consulta el catálogo de precios vigente de la empresa (sin IVA). Devuelve códigos, unidades y precios.",
             ConsultaPreciosIn, _precios),
        Tool("buscar_documentacion",
             "Busca en la normativa y en los procedimientos internos (criterios de estimación, IVA, descuentos...).",
             BusquedaIn, _documentacion),
        Tool("calcular_presupuesto",
             "Calcula el presupuesto final a partir de códigos del catálogo y cantidades. Aplica descuento e IVA, "
             "comprueba si el descuento necesita aprobación y hace una revisión técnica contra los circuitos "
             "calculados. Es la ÚNICA forma válida de obtener importes.",
             PresupuestoIn, _presupuesto),
    ]
}


async def execute_tool(name: str, raw_arguments: str, ctx: ToolContext) -> tuple[dict, bool]:
    """Ejecuta una herramienta. Devuelve (resultado, ok). Los errores vuelven al modelo como datos."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"error": f"Herramienta desconocida: {name}. Disponibles: {', '.join(TOOLS)}"}, False
    try:
        args = tool.model.model_validate(json.loads(raw_arguments or "{}"))
    except (json.JSONDecodeError, ValidationError) as exc:
        return {"error": f"Argumentos no válidos para {name}: {exc}"}, False
    try:
        return await tool.run(args, ctx), True
    except CodigoDesconocido as exc:
        return {"error": str(exc), "sugerencia": "Usa consultar_precios para ver los códigos válidos."}, False
