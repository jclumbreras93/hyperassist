import asyncio
import json

from tests.conftest import headers

REQUEST = {"descripcion": "Reforma integral de un piso de 90 m² con 2 baños y aire acondicionado en el salón."}


def test_agente_genera_presupuesto_completo(client):
    r = client.post("/agent/presupuesto", json=REQUEST, headers=headers("jefe_obra"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["estado"] == "completo"
    assert body["presupuesto_id"] is not None
    assert body["circuitos"]["grado"] == "elevada"
    codigos = {ln["codigo"] for ln in body["presupuesto"]["lineas"]}
    assert {"CGP-ELE", "CIR-CLIMA", "CIE"} <= codigos
    assert [t["herramienta"] for t in body["traza"]] == ["calcular_circuitos", "calcular_presupuesto"]
    assert all(t["ok"] for t in body["traza"])
    assert any("jefe de obra" in a for a in body["advertencias"])
    assert "DIF-A" not in codigos  # 6 circuitos: los 2 diferenciales ya van en el cuadro elevado


def test_importes_salen_del_calculo_no_del_llm(client):
    body = client.post("/agent/presupuesto", json=REQUEST, headers=headers("administracion")).json()
    p = body["presupuesto"]
    assert round(sum(ln["importe"] for ln in p["lineas"]), 2) == p["subtotal"]
    assert round(p["base_imponible"] + p["iva"], 2) == p["total"]


def test_descuento_alto_marca_aprobacion(client):
    req = {"descripcion": "Piso de 70 m² sin climatización, el cliente pide un descuento del 10 %."}
    body = client.post("/agent/presupuesto", json=req, headers=headers("direccion")).json()
    assert body["presupuesto"]["requiere_aprobacion"] is True
    assert sum("descuento" in a.lower() for a in body["advertencias"]) == 1  # sin duplicados


def test_tecnico_no_puede_presupuestar_ni_ver_precios(client):
    assert client.post("/agent/presupuesto", json=REQUEST, headers=headers("tecnico")).status_code == 403
    assert client.get("/precios", headers=headers("tecnico")).status_code == 403
    assert client.get("/precios", headers=headers("jefe_obra")).status_code == 200


def test_herramienta_devuelve_error_al_modelo_en_vez_de_fallar():
    asyncio.run(_tool_errors())


async def _tool_errors():
    from app.agent.tools import AgentState, ToolContext, execute_tool
    from app.db import build_engine, init_db, load_catalog
    from app.schemas import User
    from tests.test_budget import ROOT

    engine = build_engine("sqlite:///:memory:")
    init_db(engine, load_catalog(ROOT / "data" / "catalog" / "precios_2026.yaml"))
    ctx = ToolContext(engine=engine, pipeline=None, user=User(name="t", role="jefe_obra"), descuento_max_pct=5,
                      state=AgentState())
    out, ok = await execute_tool("calcular_presupuesto", json.dumps({"lineas": [{"codigo": "XX", "cantidad": 1}]}),
                                 ctx)
    assert not ok and "XX" in out["error"]
    out, ok = await execute_tool("no_existe", "{}", ctx)
    assert not ok


def test_prompt_incluye_codigos_del_catalogo(client):
    agent = client.app.state.agent
    assert "PL-SEN" in agent.system and "CIR-CLIMA" in agent.system
    assert "{catalogo}" not in agent.system


def test_agente_distraido_recibe_aviso_y_cierra_presupuesto():
    """Si el modelo se entretiene consultando precios, el bucle le pide cerrar antes de agotar pasos."""
    asyncio.run(_distracted())


async def _distracted():
    from app.agent.loop import NUDGE, BudgetAgent
    from app.agent.tools import AgentState, ToolContext
    from app.db import build_engine, init_db, load_catalog
    from app.llm.base import ChatResult, ToolCall, Usage
    from app.schemas import User
    from tests.test_budget import ROOT

    class DistractedLLM:
        chat_model = "stub"

        def __init__(self):
            self.n = 0

        async def chat(self, messages, **_):
            self.n += 1
            usage = Usage("stub", 10, 5)
            if self.n == 1:
                args = {"superficie_m2": 80, "puntos_luz": 14, "tomas_uso_general": 16, "tomas_bano_cocina": 4}
                return ChatResult("", usage, [ToolCall("c1", "calcular_circuitos", json.dumps(args))])
            if messages[-1]["content"] == NUDGE:
                lineas = [{"codigo": "CGP-BAS", "cantidad": 1}, {"codigo": "CIE", "cantidad": 1}]
                return ChatResult("", usage, [ToolCall(f"c{self.n}", "calcular_presupuesto",
                                                       json.dumps({"lineas": lineas}))])
            if messages[-1].get("name") == "calcular_presupuesto":
                return ChatResult('{"resumen": "ok"}', usage)
            return ChatResult("", usage, [ToolCall(f"c{self.n}", "consultar_precios", "{}")])

    catalog = load_catalog(ROOT / "data" / "catalog" / "precios_2026.yaml")
    engine = build_engine("sqlite:///:memory:")
    init_db(engine, catalog)
    agent = BudgetAgent(DistractedLLM(), {"system": "{catalogo}", "version": "t"}, catalog, max_steps=6)
    ctx = ToolContext(engine=engine, pipeline=None, user=User(name="t", role="jefe_obra"), descuento_max_pct=5,
                      state=AgentState())
    res = await agent.run("piso de 80 m²", ctx)
    assert res.estado == "completo"
    assert res.presupuesto.total == round((320 + 150) * 1.21, 2)
