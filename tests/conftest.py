import os

# Los tests nunca llaman a un proveedor real: sin red, sin coste, deterministas.
os.environ["LLM_PROVIDER"] = "fake"
os.environ["QDRANT_URL"] = ""
os.environ["EMBEDDING_DIM"] = "256"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

KEYS = {
    "tecnico": "demo-tecnico",
    "jefe_obra": "demo-jefe-obra",
    "administracion": "demo-administracion",
    "direccion": "demo-direccion",
}


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def headers(role: str) -> dict:
    return {"X-API-Key": KEYS[role]}
