from app.config import get_settings
from app.guard import RateLimiter, ip_cliente
from app.llmops import store as llmops
from tests.conftest import headers


def test_rate_limiter_ventana_deslizante():
    rl = RateLimiter(2)
    assert rl.permitir("ip", 0) and rl.permitir("ip", 1)
    assert not rl.permitir("ip", 2)
    assert rl.permitir("otra", 2)  # cada IP cuenta por separado
    assert rl.permitir("ip", 61)   # pasado el minuto vuelve a dejar


def test_rate_limiter_desactivado():
    rl = RateLimiter(0)
    assert all(rl.permitir("ip", t) for t in range(100))


def test_ip_cliente_detras_de_proxy():
    assert ip_cliente({"x-forwarded-for": "203.0.113.7, 10.0.0.1"}, "10.0.0.1") == "203.0.113.7"
    assert ip_cliente({}, "127.0.0.1") == "127.0.0.1"


def test_limite_por_ip_devuelve_429(client, monkeypatch):
    monkeypatch.setattr(client.app.state, "limiter", RateLimiter(1))
    h = {**headers("tecnico"), "X-Forwarded-For": "198.51.100.1"}
    assert client.post("/ask", json={"question": "¿Qué IP lleva el volumen 1 del baño?"}, headers=h).status_code == 200
    r = client.post("/ask", json={"question": "¿Y el volumen 2?"}, headers=h)
    assert r.status_code == 429 and r.headers["Retry-After"] == "60"


def test_tope_de_gasto_diario(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_budget_usd", 0.01)
    llmops.record(client.app.state.engine, "/ask", "tecnico", cost_usd=0.02)
    r = client.post("/ask", json={"question": "¿Qué IP lleva el volumen 1?"}, headers=headers("tecnico"))
    assert r.status_code == 429 and "gasto máximo" in r.json()["detail"]
    # los endpoints que no usan el modelo siguen funcionando
    assert client.get("/me", headers=headers("tecnico")).status_code == 200


def test_demo_publica_bloquea_administracion(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "public_demo", True)
    for path in ("/admin/purgar", "/admin/ingest"):
        assert client.post(path, headers=headers("direccion")).status_code == 403


def test_fichero_demasiado_grande(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    r = client.post("/documentos", files={"fichero": ("f.txt", b"x" * 10, "text/plain")},
                    headers=headers("administracion"))
    assert r.status_code == 413


def test_codigo_de_acceso_obligatorio(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "access_code", "codigo-de-prueba")
    # sin código no se entra, aunque el usuario de demo sea válido
    r = client.get("/me", headers=headers("tecnico"))
    assert r.status_code == 401 and r.json()["detail"] == "Código de acceso no válido."
    assert client.get("/me", headers={**headers("tecnico"), "X-Access-Code": "otro"}).status_code == 401
    assert client.get("/docs").status_code == 401
    assert client.get("/transparencia").status_code == 401
    # con el código correcto, todo igual que antes
    assert client.get("/me", headers={**headers("tecnico"), "X-Access-Code": "codigo-de-prueba"}).status_code == 200
    # /health queda abierta para el hosting
    assert client.get("/health").status_code == 200


def test_sin_codigo_configurado_no_se_exige(client):
    assert client.get("/me", headers=headers("tecnico")).status_code == 200
