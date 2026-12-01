"""RGPD y Reglamento de IA: seudonimización, minimización, auditoría, transparencia y conservación."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import db
from app.config import get_settings
from app.privacy.pii import pseudonymize, restore
from tests.conftest import headers

TEXTO = ("Reforma para el cliente Juan Pérez García, DNI 12345678Z, tel. 612 345 678, email juan@correo.es, "
         "en Calle Mayor, 12, 3º B. IBAN ES91 2100 0418 4502 0005 1332. Doña María López llamará al +34 927 123 456.")


def test_detecta_y_restaura_datos_personales():
    r = pseudonymize(TEXTO)
    assert set(r.tipos) == {"nombre", "dni", "telefono", "email", "direccion", "iban"}
    for valor in ("Juan Pérez García", "12345678Z", "612 345 678", "juan@correo.es", "ES91", "María López"):
        assert valor not in r.text
    assert restore(r.text, r.mapping) == TEXTO


@pytest.mark.parametrize("tecnico", [
    "Circuito C3 de 6 mm², 25 A, 9200 W, 5750 W y 30 mA",
    "Pedido PED-2026-031 del proveedor B10293843 con fecha 2026-11-25",
    "Resistencia de tierra 37 Ω y aislamiento 0,5 MΩ en 230/400 V",
    "Factura F-2026-1184 por 874,59 euros",
])
def test_no_toca_datos_tecnicos(tecnico):
    assert not pseudonymize(tecnico).detectado


def test_valida_digitos_de_control():
    assert not pseudonymize("DNI 12345678A e IBAN ES00 2100 0418 4502 0005 1332").detectado


def test_ask_seudonimiza_y_audita_sin_guardar_valores(client):
    r = client.post("/ask", json={"question": "Soy el cliente Pedro Gómez, DNI 12345678Z: ¿qué IP lleva el volumen 1?"},
                    headers=headers("tecnico"))
    body = r.json()
    assert r.headers["X-AI-Generated"] == "true"
    assert body["aviso_ia"] and set(body["privacidad"]["datos_personales_detectados"]) == {"dni", "nombre"}
    registros = client.get("/admin/auditoria?accion=consulta_rag", headers=headers("direccion")).json()
    ultimo = registros[0]
    assert ultimo["datos_personales"] in ("dni,nombre", "nombre,dni")
    assert "12345678Z" not in str(registros) and "Pedro" not in str(registros)


def test_presupuesto_guarda_solicitud_sin_datos_personales(client):
    req = {"descripcion": "Reforma integral de un piso de 80 m² con 1 baño para el cliente Juan Pérez, "
                          "teléfono 612 345 678, en Calle Mayor, 12."}
    body = client.post("/agent/presupuesto", json=req, headers=headers("jefe_obra")).json()
    assert body["estado"] == "completo"
    assert set(body["privacidad"]["datos_personales_detectados"]) == {"nombre", "telefono", "direccion"}
    engine = client.app.state.engine
    with engine.connect() as conn:
        solicitud = conn.execute(select(db.presupuestos.c.solicitud)
                                 .where(db.presupuestos.c.id == body["presupuesto_id"])).scalar()
    assert "Juan Pérez" not in solicitud and "612 345 678" not in solicitud and "[NOMBRE_1]" in solicitud


def test_politica_block_rechaza(client):
    settings = get_settings()
    settings.pii_policy = "block"
    try:
        r = client.post("/ask", json={"question": "Mi DNI es 12345678Z, ¿qué sección lleva el C3?"},
                        headers=headers("tecnico"))
        assert r.status_code == 422 and r.json()["detail"]["tipos"] == ["dni"]
    finally:
        settings.pii_policy = "mask"


def test_transparencia_publica(client):
    body = client.get("/transparencia").json()
    assert body["es_ia"] is True and "artículo 50" in body["clasificacion_reglamento_ia"]
    assert body["ubicacion_tratamiento"].startswith("local")  # proveedor fake en tests
    assert body["datos_personales"]["politica"] == "mask"


def test_purga_por_plazos_de_conservacion(client):
    from app.llmops import store
    from app.privacy.compliance import purge

    engine = client.app.state.engine
    viejo = datetime.now(UTC) - timedelta(days=400)
    store.record(engine, "/ask", "tecnico", creado=viejo)
    res = purge(engine, get_settings())
    assert res["llm_requests_borradas"] >= 1
    assert client.post("/admin/purgar", headers=headers("tecnico")).status_code == 403


def test_endpoint_regional_mistral_cuesta_un_10_mas():
    from app.llm.openai_compat import OpenAICompatibleProvider, data_location

    eu = OpenAICompatibleProvider("mistral", "k", "m", "e", base_url="https://api.eu.mistral.ai/v1")
    glob = OpenAICompatibleProvider("mistral", "k", "m", "e")
    assert eu.price_multiplier == 1.1 and glob.price_multiplier == 1.0
    assert data_location("mistral", eu.base_url).startswith("UE")
    assert "sin ubicación garantizada" in data_location("mistral", glob.base_url)
