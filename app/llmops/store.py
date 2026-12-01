"""Registro persistente de peticiones de IA, métricas y detección de degradación.

Cada petición que usa el LLM deja una fila en `llm_requests` (endpoint, modelo, versión de
prompt, tokens, coste, latencia, caché, errores). Con eso se calculan métricas por ventana
de tiempo y se compara la última ventana con la referencia para detectar degradaciones.
"""

import json
import statistics
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from app import db

# Umbrales de alerta (ventana reciente frente a la referencia)
UMBRAL_LATENCIA_P95 = 1.5     # +50 %
UMBRAL_COSTE_MEDIO = 1.5      # +50 %
UMBRAL_TASA_ERROR = 0.05      # 5 % absoluto
UMBRAL_SIN_CONTEXTO = 0.15    # +15 puntos: el RAG deja de encontrar documentación
UMBRAL_CAIDA_EVAL = 0.05      # -5 puntos en una métrica de evaluación de respuestas
EVAL_METRICS = ("fact_recall", "citation_accuracy", "refusal_accuracy", "faithfulness")
MIN_PETICIONES = 5            # por debajo no hay datos suficientes para alertar


def record(engine: Engine, endpoint: str, rol: str | None, *, model: str | None = None,
           prompt_version: str | None = None, ok: bool = True, cache_hit: bool = False, route: str | None = None,
           prompt_tokens: int = 0, completion_tokens: int = 0, cost_usd: float = 0.0, latency_ms: int = 0,
           sin_contexto: bool = False, creado: datetime | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(insert(db.llm_requests).values(
            creado=creado or datetime.now(UTC), endpoint=endpoint, rol=rol, model=model,
            prompt_version=prompt_version, ok=int(ok), cache_hit=int(cache_hit), route=route,
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            cost_usd=Decimal(str(round(cost_usd, 8))), latency_ms=latency_ms, sin_contexto=int(sin_contexto),
        ))


def _rows(engine: Engine, desde: datetime, hasta: datetime, endpoint: str | None) -> list[dict]:
    q = select(db.llm_requests).where(db.llm_requests.c.creado >= desde, db.llm_requests.c.creado < hasta)
    if endpoint:
        q = q.where(db.llm_requests.c.endpoint == endpoint)
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(q).mappings()]


def _pct(values: list[int], p: float) -> int | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(p * len(s)))]


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    ok = [r for r in rows if r["ok"]]
    lat = [r["latency_ms"] for r in ok]
    cost = sum(float(r["cost_usd"]) for r in rows)
    hits = sum(r["cache_hit"] for r in rows)
    por_modelo: dict[str, int] = {}
    for r in rows:
        if r["model"]:
            por_modelo[r["model"]] = por_modelo.get(r["model"], 0) + 1
    return {
        "peticiones": n,
        "errores": n - len(ok),
        "tasa_error": round((n - len(ok)) / n, 4) if n else 0,
        "tasa_cache": round(hits / n, 4) if n else 0,
        "tasa_sin_contexto": round(sum(r["sin_contexto"] for r in rows) / n, 4) if n else 0,
        "prompt_tokens": sum(r["prompt_tokens"] for r in rows),
        "completion_tokens": sum(r["completion_tokens"] for r in rows),
        "coste_total_usd": round(cost, 6),
        "coste_medio_usd": round(cost / n, 8) if n else 0,
        "latencia_ms": {"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95),
                        "media": round(statistics.fmean(lat)) if lat else None},
        "por_modelo": por_modelo,
    }


def metrics(engine: Engine, horas: int = 24, endpoint: str | None = None) -> dict:
    hasta = datetime.now(UTC)
    rows = _rows(engine, hasta - timedelta(hours=horas), hasta, endpoint)
    return {"ventana_horas": horas, "endpoint": endpoint or "todos", **summarize(rows)}


def eval_trend(results_dir: Path) -> dict | None:
    """Última evaluación de respuestas frente a la anterior (mismo proveedor y modelo, sin el proveedor fake)."""
    if not results_dir.exists():
        return None
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(results_dir.glob("*.json"))]
    runs = [r for r in runs if r.get("provider") != "fake"]
    if not runs:
        return None
    last = runs[-1]
    prev = next((r for r in reversed(runs[:-1]) if r.get("model") == last.get("model")), None)
    alertas = []
    if last["metrics"].get("leaks"):
        alertas.append(f"{last['metrics']['leaks']} fuga(s) de información en la última evaluación.")
    if prev:
        for k in EVAL_METRICS:
            old, new = prev["metrics"].get(k), last["metrics"].get(k)
            if old is not None and new is not None and new < old - UMBRAL_CAIDA_EVAL:
                alertas.append(f"{k} ha bajado de {old} a {new} ({last['prompt_version']}).")
    return {"ultima": {"fecha": last["fecha"], "model": last["model"], "prompt_version": last["prompt_version"],
                       "metrics": last["metrics"]},
            "anterior": prev and {"fecha": prev["fecha"], "prompt_version": prev["prompt_version"],
                                  "metrics": prev["metrics"]},
            "alertas": alertas}


def degradation(engine: Engine, reciente_h: int = 24, referencia_dias: int = 7, endpoint: str | None = None,
                ahora: datetime | None = None, results_dir: Path | None = None) -> dict:
    """Compara la ventana reciente con la de referencia (los días anteriores) y genera alertas."""
    ahora = ahora or datetime.now(UTC)
    corte = ahora - timedelta(hours=reciente_h)
    reciente = summarize(_rows(engine, corte, ahora, endpoint))
    referencia = summarize(_rows(engine, corte - timedelta(days=referencia_dias), corte, endpoint))
    alertas: list[dict] = []

    def alerta(metrica: str, detalle: str, gravedad: str = "alta") -> None:
        alertas.append({"metrica": metrica, "gravedad": gravedad, "detalle": detalle})

    suficiente = reciente["peticiones"] >= MIN_PETICIONES and referencia["peticiones"] >= MIN_PETICIONES
    if suficiente:
        p95_r, p95_ref = reciente["latencia_ms"]["p95"], referencia["latencia_ms"]["p95"]
        if p95_r and p95_ref and p95_r > p95_ref * UMBRAL_LATENCIA_P95:
            alerta("latencia_p95", f"p95 {p95_r} ms frente a {p95_ref} ms de referencia (+{p95_r / p95_ref - 1:.0%}).")
        c_r, c_ref = reciente["coste_medio_usd"], referencia["coste_medio_usd"]
        if c_ref and c_r > c_ref * UMBRAL_COSTE_MEDIO:
            alerta("coste_medio", f"Coste medio {c_r:.6f} $ frente a {c_ref:.6f} $ (+{c_r / c_ref - 1:.0%}).", "media")
        if reciente["tasa_sin_contexto"] - referencia["tasa_sin_contexto"] > UMBRAL_SIN_CONTEXTO:
            alerta("sin_contexto", f"El {reciente['tasa_sin_contexto']:.0%} de las preguntas no encuentra "
                   f"documentación (antes {referencia['tasa_sin_contexto']:.0%}): "
                   "¿documentos borrados o mal indexados?")
    if reciente["peticiones"] >= MIN_PETICIONES and reciente["tasa_error"] > UMBRAL_TASA_ERROR:
        alerta("tasa_error", f"{reciente['tasa_error']:.1%} de errores en las últimas {reciente_h} h.")

    evals = eval_trend(results_dir) if results_dir else None
    for a in (evals or {}).get("alertas", []):
        alerta("evaluacion_respuestas", a)

    return {
        "estado": "degradado" if alertas else ("ok" if suficiente else "datos_insuficientes"),
        "alertas": alertas,
        "evaluaciones": evals,
        "reciente": reciente,
        "referencia": referencia,
        "umbrales": {"latencia_p95": UMBRAL_LATENCIA_P95, "coste_medio": UMBRAL_COSTE_MEDIO,
                     "tasa_error": UMBRAL_TASA_ERROR, "sin_contexto": UMBRAL_SIN_CONTEXTO,
                     "min_peticiones": MIN_PETICIONES},
    }
