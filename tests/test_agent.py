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


def test_importes_salen_del_calculo_no_del_llm(client):
    body = client.post("/agent/presupuesto", json=REQUEST, headers=headers("administracion")).json()
    p = body["presupuesto"]
    assert round(sum(ln["importe"] for ln in p["lineas"]), 2) == p["subtotal"]
    assert round(p["base_imponible"] + p["iva"], 2) == p["total"]


def test_descuento_alto_marca_aprobacion(client):
    req = {"descripcion": "Piso de 70 m² sin climatización, el cliente pide un descuento del 10 %."}
    body = client.post("/agent/presupuesto", json=req, headers=headers("direccion")).json()
    assert body["presupuesto"]["requiere_aprobacion"] is True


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
