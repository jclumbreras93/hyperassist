import asyncio
from datetime import UTC, datetime, timedelta

from app.db import build_engine, metadata
from app.llmops import store
from app.llmops.router import choose_model
from tests.conftest import headers

MAIN, SMALL = "mistral-small-latest", "ministral-8b-latest"


# --- Router -------------------------------------------------------------------------

def test_router_preguntas_simples_al_modelo_pequeno():
    r = choose_model("¿Cuánto es la media dieta?", MAIN, SMALL)
    assert (r.model, r.name) == (SMALL, "simple")


def test_router_preguntas_complejas_al_modelo_principal():
    for q in ["Compara la electrificación básica y la elevada",
              "¿Por qué hacen falta dos diferenciales en una vivienda con aire acondicionado?",
              "¿Qué sección lleva el C3? ¿Y el C4?"]:
        assert choose_model(q, MAIN, SMALL).model == MAIN, q


def test_router_desactivado():
    assert choose_model("hola qué tal", MAIN, None).name == "desactivado"


# --- Caché semántica (vía API) ----------------------------------------------------------

def _ask(client, q, role):
    return client.post("/ask", json={"question": q}, headers=headers(role)).json()


def test_cache_semantica_por_rol_y_se_vacia_al_reindexar(client):
    q = "¿Qué grado IP necesita una luminaria en el volumen 1 del baño?"
    first = _ask(client, q, "jefe_obra")
    assert first["meta"]["cache_hit"] is False
    second = _ask(client, q, "jefe_obra")
    assert second["meta"]["cache_hit"] is True and second["meta"]["completion_tokens"] == 0
    assert second["answer"] == first["answer"]
    assert second["meta"]["request_id"] != first["meta"]["request_id"]

    # Otro rol no recibe la respuesta cacheada de jefe_obra (seguridad)
    assert _ask(client, q, "tecnico")["meta"]["cache_hit"] is False

    # Reindexar vacía la caché
    assert client.post("/admin/ingest", headers=headers("direccion")).json()["cache"] == "vaciada"
    assert _ask(client, q, "jefe_obra")["meta"]["cache_hit"] is False


def test_metricas_persistidas_incluyen_cache_y_rutas(client):
    m = client.get("/metrics", headers=headers("direccion")).json()
    assert m["peticiones"] >= 3 and m["tasa_cache"] > 0
    assert client.get("/metrics?endpoint=/agent/presupuesto", headers=headers("direccion")).status_code == 200
    assert client.get("/metrics/degradacion", headers=headers("tecnico")).status_code == 403


def test_prompts_activos(client):
    body = client.get("/admin/prompts", headers=headers("direccion")).json()
    assert body["activos"]["rag"] in body["disponibles"]


# --- Detección de degradación -----------------------------------------------------------

def _engine_with(history):
    engine = build_engine("sqlite:///:memory:")
    metadata.create_all(engine)
    now = datetime.now(UTC)
    for hours_ago, latency, cost, ok in history:
        store.record(engine, "/ask", "tecnico", model=MAIN, ok=ok, latency_ms=latency, cost_usd=cost,
                     creado=now - timedelta(hours=hours_ago))
    return engine, now


def test_sin_degradacion():
    engine, now = _engine_with([(h, 1000, 0.0002, True) for h in range(30, 150, 10)]
                               + [(h, 1100, 0.0002, True) for h in range(1, 7)])
    assert store.degradation(engine, ahora=now)["estado"] == "ok"


def test_detecta_latencia_coste_y_errores():
    engine, now = _engine_with([(h, 1000, 0.0002, True) for h in range(30, 150, 10)]
                               + [(h, 2500, 0.0006, h % 2 == 0) for h in range(1, 11)])
    rep = store.degradation(engine, ahora=now)
    assert rep["estado"] == "degradado"
    assert {a["metrica"] for a in rep["alertas"]} == {"latencia_p95", "coste_medio", "tasa_error"}


def test_pocos_datos_no_alerta():
    engine, now = _engine_with([(1, 9999, 1.0, True)])
    assert store.degradation(engine, ahora=now)["estado"] == "datos_insuficientes"


# --- Trazas OpenTelemetry ---------------------------------------------------------------

def test_spans_genai_con_tokens_y_coste():
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from app.llm.fake import FakeProvider
    from app.llmops.tracing import TracedProvider

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    llm = TracedProvider(FakeProvider())
    asyncio.run(llm.chat([{"role": "user", "content": "hola"}], model=SMALL))
    asyncio.run(llm.embed(["uno", "dos"]))
    spans = {s.name: s for s in exporter.get_finished_spans()}
    chat = spans[f"chat {SMALL}"]
    assert chat.attributes["gen_ai.request.model"] == SMALL
    assert chat.attributes["gen_ai.usage.input_tokens"] >= 1
    assert "hyperassist.cost_usd" in chat.attributes
    assert any(name.startswith("embeddings") for name in spans)


def test_alerta_si_baja_la_evaluacion_de_respuestas(tmp_path):
    import json as _json

    def run(fecha, version, fact):
        return {"fecha": fecha, "provider": "mistral", "model": MAIN, "prompt_version": version,
                "metrics": {"fact_recall": fact, "citation_accuracy": 0.9, "refusal_accuracy": 1.0,
                            "faithfulness": None, "leaks": 0}}

    (tmp_path / "1.json").write_text(_json.dumps(run("2026-11-30", "rag_answer_v2", 0.9)))
    (tmp_path / "2.json").write_text(_json.dumps(run("2026-12-01", "rag_answer_v3", 0.7)))
    trend = store.eval_trend(tmp_path)
    assert trend["alertas"] and "fact_recall" in trend["alertas"][0]
    engine, now = _engine_with([])
    rep = store.degradation(engine, ahora=now, results_dir=tmp_path)
    assert rep["estado"] == "degradado"
    assert rep["alertas"][0]["metrica"] == "evaluacion_respuestas"
