from tests.conftest import headers


def test_health_reports_indexed_chunks(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["indexed_chunks"] > 0


def test_requires_api_key(client):
    assert client.post("/ask", json={"question": "hola mundo"}).status_code == 401
    assert client.post("/ask", json={"question": "hola"}, headers={"X-API-Key": "nope"}).status_code == 401


def test_ask_returns_answer_with_valid_citations_and_meta(client):
    r = client.post("/ask", json={"question": "¿Qué sección necesita el circuito C3 de cocina y horno?"},
                    headers=headers("tecnico"))
    assert r.status_code == 200
    body = r.json()
    assert body["answer"]
    assert body["citations"], "la respuesta debe venir citada"
    assert body["citations"][0]["doc_id"] == "normativa/itc-bt-25-viviendas"
    meta = body["meta"]
    assert meta["prompt_version"] == "rag_answer_v2"
    assert meta["chunks_retrieved"] > 0
    assert meta["latency_ms"] >= 0


def test_question_validation(client):
    assert client.post("/ask", json={"question": ""}, headers=headers("tecnico")).status_code == 422


def test_admin_endpoints_require_direccion(client):
    assert client.get("/metrics", headers=headers("tecnico")).status_code == 403
    assert client.post("/admin/ingest", headers=headers("administracion")).status_code == 403
    r = client.get("/metrics", headers=headers("direccion"))
    assert r.status_code == 200
    assert "latencia_ms" in r.json() and r.json()["peticiones"] >= 1


def test_reingest_is_idempotent(client):
    before = client.get("/health").json()["indexed_chunks"]
    r = client.post("/admin/ingest", headers=headers("direccion"))
    assert r.status_code == 200
    assert client.get("/health").json()["indexed_chunks"] == before


def test_citations_include_revision_date(client):
    r = client.get("/search", params={"q": "diferencial tipo A tipo AC"}, headers=headers("tecnico"))
    hits = r.json()
    assert hits[0]["doc_id"] == "normativa/rebt-novedades-en-tramitacion"
    assert hits[0]["updated"] == "2026-12-01"
