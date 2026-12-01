"""Bucle del agente de presupuestos con function calling (implementación propia).

Se ha preferido un bucle propio de ~80 líneas frente a LangChain/CrewAI: es transparente,
fácil de testear y no añade dependencias. El patrón (razonar → herramienta → observar →
repetir) es el mismo que implementan esos frameworks y se podría migrar a LangGraph si el
flujo crece (ramas, aprobaciones humanas, persistencia del estado).
"""

import json
import logging
import re
import time
import uuid

from pydantic import BaseModel, Field, ValidationError

from app.agent.budget import Presupuesto
from app.agent.electrical import ResultadoCircuitos
from app.agent.review import Revision
from app.agent.tools import TOOLS, ToolContext, execute_tool
from app.llm.base import LLMProvider, Usage

log = logging.getLogger(__name__)


EXCLUSIONES = [
    "Ayudas de albañilería (apertura y tapado de rozas, remates y pintura).",
    "Luminarias, lámparas y aparatos receptores, salvo que se indique lo contrario.",
    "Tasas de la compañía distribuidora y derechos de acometida.",
]

NUDGE = ("Ya tienes el cálculo de circuitos. Llama ahora a calcular_presupuesto con los códigos del catálogo "
         "y las cantidades (corrigiendo los errores de la revisión técnica, si los hay), y después responde "
         "con el JSON final.")


class AgentFinal(BaseModel):
    resumen: str
    supuestos: list[str] = Field(default_factory=list)
    advertencias: list[str] = Field(default_factory=list)


class TraceStep(BaseModel):
    paso: int
    herramienta: str
    argumentos: dict | str
    ok: bool
    ms: int


class AgentMeta(BaseModel):
    request_id: str
    model: str
    prompt_version: str
    pasos: int
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class BudgetResponse(BaseModel):
    estado: str  # "completo" | "con_errores" | "incompleto"
    resumen: str
    supuestos: list[str]
    exclusiones: list[str] = Field(default_factory=lambda: list(EXCLUSIONES))
    advertencias: list[str]
    circuitos: ResultadoCircuitos | None
    presupuesto: Presupuesto | None
    revision: Revision | None = None
    presupuesto_id: int | None = None
    fuentes: list[dict]
    traza: list[TraceStep]
    meta: AgentMeta
    aviso_ia: str | None = None
    privacidad: dict | None = None


class BudgetAgent:
    def __init__(self, llm: LLMProvider, prompt: dict, catalog: dict | None = None, max_steps: int = 10) -> None:
        self.llm = llm
        self.prompt = prompt
        codes = "\n".join(f"  - {i['codigo']}: {i['descripcion']} ({i['unidad']})"
                          for i in (catalog or {}).get("precios", []))
        self.system = prompt["system"].replace("{catalogo}", codes.strip() or "(usa consultar_precios)")
        self.max_steps = max_steps
        self.tool_schemas = [t.schema() for t in TOOLS.values()]

    async def run(self, request: str, ctx: ToolContext) -> BudgetResponse:
        t0 = time.perf_counter()
        usage = Usage(model=getattr(self.llm, "chat_model", "unknown"))
        messages: list[dict] = [
            {"role": "system", "content": self.system},
            {"role": "user", "content": request},
        ]
        trace: list[TraceStep] = []
        final: AgentFinal | None = None

        for step in range(1, self.max_steps + 1):
            if step >= self.max_steps - 1 and ctx.state.circuitos and not (
                ctx.state.presupuesto and ctx.state.revision and ctx.state.revision.ok
            ):
                # Red de seguridad: si el agente se entretiene, se le pide cerrar el presupuesto.
                messages.append({"role": "user", "content": NUDGE})
            result = await self.llm.chat(messages, tools=self.tool_schemas, temperature=0)
            usage.prompt_tokens += result.usage.prompt_tokens
            usage.completion_tokens += result.usage.completion_tokens
            usage.cost_usd += result.usage.cost_usd

            if not result.tool_calls:
                final = self._parse_final(result.content)
                break

            messages.append(result.assistant_message())
            for call in result.tool_calls:
                ts = time.perf_counter()
                output, ok = await execute_tool(call.name, call.arguments, ctx)
                trace.append(TraceStep(paso=step, herramienta=call.name, argumentos=_safe_json(call.arguments),
                                       ok=ok, ms=round((time.perf_counter() - ts) * 1000)))
                messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                                 "content": json.dumps(output, ensure_ascii=False, default=str)})
        else:
            log.warning("El agente agotó %d pasos sin respuesta final", self.max_steps,
                        extra={"extra_fields": {"traza": [t.model_dump() for t in trace]}})

        state = ctx.state
        if final is None:
            final = AgentFinal(resumen="El agente no terminó dentro del número máximo de pasos.")
        advertencias = list(final.advertencias)
        if state.presupuesto:
            # Los avisos de descuento e IVA los genera el código: se descartan las versiones del modelo.
            advertencias = [a for a in advertencias if not re.search(r"descuento|IVA", a, re.I)]
            advertencias += state.presupuesto.avisos
        if state.circuitos:
            advertencias += [a for a in state.circuitos.avisos if a not in advertencias]
        if state.revision and not state.revision.ok:
            advertencias += [f"Revisión técnica: {c.detalle}" for c in state.revision.errores]
        advertencias.append("Borrador generado con IA: debe revisarlo un jefe de obra antes de enviarlo al cliente.")

        return BudgetResponse(
            estado=("completo" if state.revision and state.revision.ok else "con_errores")
            if state.presupuesto else "incompleto",
            resumen=final.resumen,
            supuestos=_merge_supuestos(state.circuitos.estimaciones if state.circuitos else [], final.supuestos),
            advertencias=advertencias,
            circuitos=state.circuitos,
            presupuesto=state.presupuesto,
            revision=state.revision,
            fuentes=state.fuentes,
            traza=trace,
            meta=AgentMeta(
                request_id=uuid.uuid4().hex[:12],
                model=usage.model,
                prompt_version=self.prompt["version"],
                pasos=len({t.paso for t in trace}) + 1,
                latency_ms=round((time.perf_counter() - t0) * 1000),
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                cost_usd=round(usage.cost_usd, 8),
            ),
        )

    @staticmethod
    def _parse_final(content: str) -> AgentFinal:
        try:
            return AgentFinal.model_validate(json.loads(_strip_fences(content)))
        except (json.JSONDecodeError, ValidationError, TypeError):
            return AgentFinal(resumen=content.strip()[:2000])


def _merge_supuestos(calculados: list[str], del_modelo: list[str]) -> list[str]:
    """Las estimaciones calculadas por código van primero; se descartan las del modelo que hablen de lo mismo."""
    temas = ("puntos de luz:", "puntos de luz estimados", "tomas de uso general", "tomas c5", "tomas de baño")
    if not calculados:
        return del_modelo
    propios = [s for s in del_modelo if not any(t in s.lower() for t in temas)]
    return calculados + propios


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text


def _safe_json(raw: str) -> dict | str:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw
