"""El control de acceso es un requisito de seguridad: se prueba explícitamente."""

import pytest

from tests.conftest import headers

CONFIDENTIAL = {"administracion/tarifa-precios-2026", "administracion/condiciones-contratacion"}


def _docs(client, role: str, q: str) -> set[str]:
    r = client.get("/search", params={"q": q, "top_k": 20}, headers=headers(role))
    assert r.status_code == 200
    return {hit["doc_id"] for hit in r.json()}


@pytest.mark.parametrize("q", ["precio hora oficial electricista", "forma de pago particulares impagos"])
def test_tecnico_never_retrieves_confidential_docs(client, q):
    assert not (_docs(client, "tecnico", q) & CONFIDENTIAL)


def test_administracion_retrieves_pricing(client):
    assert "administracion/tarifa-precios-2026" in _docs(client, "administracion", "precio hora oficial")


def test_jefe_obra_sees_tariff_but_not_payment_conditions(client):
    docs = _docs(client, "jefe_obra", "precio punto de luz y forma de pago impagos")
    assert "administracion/tarifa-precios-2026" in docs
    assert "administracion/condiciones-contratacion" not in docs


def test_administracion_cannot_see_safety_procedures(client):
    assert "procedimientos/seguridad-trabajos-sin-tension" not in _docs(
        client, "administracion", "cinco reglas de oro trabajos sin tensión"
    )


def test_confidential_answer_has_no_leaked_citations(client):
    r = client.post("/ask", json={"question": "¿Cuánto cobramos la hora de oficial?"}, headers=headers("tecnico"))
    assert r.status_code == 200
    assert not {c["doc_id"] for c in r.json()["citations"]} & CONFIDENTIAL
