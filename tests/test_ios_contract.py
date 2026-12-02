"""Contrato API ↔ app iOS.

Los structs Codable de ios/Hyperassist/Core/Models.swift deben poder decodificar las respuestas reales
de la API (con `.convertFromSnakeCase`). Si un cambio en el backend rompe la app, este test falla en CI
aunque nadie compile la app en Xcode.
"""

import json
import pathlib
import re

from tests.conftest import headers

ROOT = pathlib.Path(__file__).resolve().parent.parent
SWIFT_MODELS = (ROOT / "ios/Hyperassist/Core/Models.swift").read_text(encoding="utf-8")
FIXTURES = ROOT / "ios/HyperassistTests/Fixtures"
ENUMS = {"Role": {"tecnico", "jefe_obra", "administracion", "direccion"}}
PRIMITIVES = {"String": (str,), "Int": (int,), "Double": (int, float), "Bool": (bool,)}


def parse_structs(source: str) -> dict[str, list[tuple[str, str]]]:
    """Extrae `struct Nombre { let campo: Tipo }` (las propiedades calculadas se ignoran)."""
    structs = {}
    for match in re.finditer(r"struct (\w+)[^{]*\{(.*?)\n\}", source, re.S):
        props = re.findall(r"^\s+let (\w+): ([\w\[\]?]+)\s*$", match.group(2), re.M)
        structs[match.group(1)] = props
    return structs


STRUCTS = parse_structs(SWIFT_MODELS)


def camel(key: str) -> str:
    first, *rest = key.split("_")
    return first + "".join(p[:1].upper() + p[1:] for p in rest)


def check(value, swift_type: str, path: str, errors: list[str]) -> None:
    optional = swift_type.endswith("?")
    base = swift_type.rstrip("?")
    if value is None:
        if not optional:
            errors.append(f"{path}: null en un tipo no opcional ({swift_type})")
        return
    if base.startswith("["):
        if not isinstance(value, list):
            errors.append(f"{path}: se esperaba una lista")
            return
        for i, item in enumerate(value):
            check(item, base[1:-1], f"{path}[{i}]", errors)
        return
    if base in STRUCTS:
        if not isinstance(value, dict):
            errors.append(f"{path}: se esperaba un objeto")
            return
        keys = {camel(k): v for k, v in value.items()}
        for name, prop_type in STRUCTS[base]:
            if name in keys:
                check(keys[name], prop_type, f"{path}.{name}", errors)
            elif not prop_type.endswith("?"):
                errors.append(f"{path}.{name}: falta en el JSON ({base})")
        return
    if base in ENUMS:
        if value not in ENUMS[base]:
            errors.append(f"{path}: valor desconocido para {base}: {value!r}")
        return
    expected = PRIMITIVES[base]
    if isinstance(value, bool) and base != "Bool" or not isinstance(value, expected):
        errors.append(f"{path}: {value!r} no es {base}")


def errors_for(value, swift_type: str) -> list[str]:
    errors: list[str] = []
    check(value, swift_type, swift_type, errors)
    return errors


def test_se_parsean_los_modelos_swift():
    assert len(STRUCTS) >= 20
    assert ("docId", "String") in STRUCTS["Citation"]


def test_modelos_swift_casan_con_la_api(client):
    assert errors_for(client.get("/me", headers=headers("jefe_obra")).json(), "UserProfile") == []
    ask = client.post("/ask", json={"question": "Soy el cliente Pedro Gómez: ¿qué sección lleva el C3?"},
                      headers=headers("tecnico")).json()
    assert errors_for(ask, "AskResponse") == []
    budget = client.post("/agent/presupuesto", json={"descripcion": "Piso de 90 m² con 2 baños y aire acondicionado"},
                         headers=headers("jefe_obra")).json()
    assert errors_for(budget, "BudgetResponse") == []
    documents = client.get("/documentos", headers=headers("direccion")).json()
    assert errors_for(documents, "[DocumentSummary]") == []
    tasks = client.get("/tareas?estado=resuelta", headers=headers("direccion")).json()
    assert errors_for(tasks, "[ReviewTask]") == []
    pdf = (ROOT / "data/samples/01_albaran_ALB-7781_conforme.pdf").read_bytes()
    subida = client.post("/documentos", headers=headers("direccion"), files={
        "fichero": ("contrato.txt", "Albarán de prueba del contrato con la app".encode(), "text/plain"),
        "original": ("contrato.pdf", pdf, "application/pdf")})
    assert subida.status_code == 201, subida.text
    borrado = client.delete(f"/documentos/{subida.json()['documento_id']}", headers=headers("direccion")).json()
    assert errors_for(borrado, "DeleteDocumentResponse") == []


def test_fixtures_de_la_app_vigentes():
    cases = [("me", "UserProfile"), ("ask", "AskResponse"), ("budget", "BudgetResponse"),
             ("document", "DocumentResult"), ("tasks", "[ReviewTask]"), ("resolve", "ResolveTaskResponse"),
             ("documents", "[DocumentSummary]"), ("delete", "DeleteDocumentResponse")]
    for name, swift_type in cases:
        data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
        assert errors_for(data, swift_type) == [], name


def test_usuarios_demo_de_la_app_coinciden_con_el_backend():
    import yaml

    swift = (ROOT / "ios/Hyperassist/Core/DemoUsers.swift").read_text(encoding="utf-8")
    app_users = dict(re.findall(r'apiKey: "([\w-]+)",\s*name: "[^"]+",\s*role: \.(\w+)', swift))
    swift_roles = {"tecnico": "tecnico", "jefeObra": "jefe_obra", "administracion": "administracion",
                   "direccion": "direccion"}
    backend = yaml.safe_load((ROOT / "data/users.yaml").read_text(encoding="utf-8"))["users"]
    assert {k: swift_roles[r] for k, r in app_users.items()} == {u["api_key"]: u["role"] for u in backend}


def test_codigo_de_acceso_coincide_con_el_servidor():
    from app.guard import CABECERA_CODIGO, MENSAJE_CODIGO

    swift = (ROOT / "ios" / "Hyperassist" / "Core" / "APIClient.swift").read_text(encoding="utf-8")
    assert f'accessCodeHeader = "{CABECERA_CODIGO}"' in swift
    # la app distingue el 401 del código del 401 de la API key por el principio del mensaje
    prefijo = re.search(r'message\?\.hasPrefix\("([^"]+)"\)', swift).group(1)
    assert MENSAJE_CODIGO.startswith(prefijo)
