from pathlib import Path

import pytest

from app.documents.schemas import DocumentoExtraido, LineaDoc, parse_number
from app.documents.validation import nif_valido, validar
from tests.conftest import headers

SAMPLES = Path(__file__).resolve().parent.parent / "data" / "samples"


def _upload(client, name: str, role: str = "administracion"):
    path = SAMPLES / name
    return client.post("/documentos", files={"fichero": (path.name, path.read_bytes(), "application/pdf")},
                       headers=headers(role))


# --- Unitarios -------------------------------------------------------------------

@pytest.mark.parametrize("nif,ok", [
    ("B10293843", True), ("A06481238", True), ("B10293844", False),   # CIF
    ("12345678Z", True), ("12345678A", False),                       # DNI
    ("X1234567L", True), ("X1234567A", False),                       # NIE
    ("", False), (None, False), ("HOLA", False),
])
def test_nif_cif(nif, ok):
    assert nif_valido(nif) is ok


def test_parse_number_formato_espanol():
    assert parse_number("1.234,56 €") == 1234.56
    assert parse_number("21 %") == 21.0
    assert parse_number(38.5) == 38.5


def _factura(**kw) -> DocumentoExtraido:
    base = {"tipo": "factura", "numero": "F-1", "fecha": "2026-11-20", "proveedor_cif": "B10293843",
            "pedido": "PED-2026-031",
            "lineas": [LineaDoc(referencia="X", descripcion="x", cantidad=2, precio_unitario=10, importe=20)],
            "base_imponible": 20, "iva_pct": 21, "iva": 4.2, "total": 24.2}
    return DocumentoExtraido(**(base | kw))


def test_factura_correcta_sin_errores():
    assert validar(_factura()) == []


def test_errores_aritmeticos_detectados():
    tipos = {e.tipo for e in validar(_factura(base_imponible=25, iva=4.2, total=29.2, iva_pct=18))}
    assert {"base_imponible", "tipo_iva", "cuota_iva"} <= tipos


def test_cif_y_fecha_invalidos():
    tipos = {e.tipo for e in validar(_factura(proveedor_cif="B00000001", fecha="2030-01-01"))}
    assert {"cif_invalido", "fecha_futura"} <= tipos


# --- Flujo completo con los PDFs de ejemplo ---------------------------------------------

def test_flujo_completo_conciliacion_y_tareas(client):
    # 1. Albarán correcto → registrado
    r = _upload(client, "01_albaran_ALB-7781_conforme.pdf", role="jefe_obra")
    assert r.status_code == 201, r.text
    assert r.json()["estado"] == "registrado"
    assert r.json()["meta"]["metodo_lectura"] == "pdf_texto"

    # 2. Factura correcta → pendiente de pago a 60 días
    r = _upload(client, "02_factura_F-2026-1184_conforme.pdf")
    body = r.json()
    assert body["estado"] == "pendiente_pago", body
    assert body["vencimiento"] == "2027-01-24"
    assert body["total"] == 874.59 and body["tarea_id"] is None

    # 3. El mismo fichero otra vez → duplicado
    assert _upload(client, "02_factura_F-2026-1184_conforme.pdf").status_code == 409

    # 4. Precio distinto, línea no pedida y material ya facturado → bloqueada con tarea
    body = _upload(client, "03_factura_F-2026-1203_precio_distinto.pdf").json()
    assert body["estado"] == "bloqueada"
    tipos = {d["tipo"] for d in body["discrepancias"]}
    assert {"precio_distinto", "linea_no_pedida", "exceso_facturado"} <= tipos
    precio = next(d for d in body["discrepancias"] if d["tipo"] == "precio_distinto")
    assert "52.30" in precio["detalle"] and "48.90" in precio["detalle"]
    tarea_bloqueo = body["tarea_id"]

    # 5. Error de suma → revisión manual (no se "corrige" con el LLM)
    body = _upload(client, "04_factura_F-2026-1210_error_suma.pdf").json()
    assert body["estado"] == "revision_manual"
    assert "base_imponible" in {e["tipo"] for e in body["errores_validacion"]}

    # 6. Bandeja de tareas de administración
    tareas = client.get("/tareas", headers=headers("administracion")).json()
    assert {t["documento_id"] for t in tareas} >= {body["documento_id"]}
    assert client.get("/tareas", headers=headers("jefe_obra")).json() == []

    # 7. Resolver: rechazar la factura bloqueada
    r = client.post(f"/tareas/{tarea_bloqueo}/resolver", json={"aprobar": False, "comentario": "Precio no pactado"},
                    headers=headers("administracion"))
    assert r.status_code == 200 and r.json()["estado_documento"] == "rechazado"
    assert client.post(f"/tareas/{tarea_bloqueo}/resolver", json={"aprobar": True, "comentario": "otra vez"},
                       headers=headers("administracion")).status_code == 409

    # 8. Listado y permisos
    estados = {d["numero"]: d["estado"] for d in client.get("/documentos", headers=headers("direccion")).json()}
    assert estados["F-2026-1184"] == "pendiente_pago" and estados["F-2026-1203"] == "rechazado"
    assert client.get("/documentos", headers=headers("tecnico")).status_code == 403


def test_fichero_no_soportado(client):
    r = client.post("/documentos", files={"fichero": ("foto.jpg", b"\xff\xd8", "image/jpeg")},
                    headers=headers("administracion"))
    assert r.status_code == 422


# --- Texto procedente del OCR del iPhone (columnas con tabuladores y confusiones típicas) -------

def test_match_reference_tolera_confusiones_ocr():
    from app.documents.matching import match_reference

    pedido = ["CAB-H07Z1-15", "CAB-H07Z1-25", "PIA-1P+N-16", "MEC-BASE-16"]
    assert match_reference("CAB-H0721-15", pedido) == "CAB-H07Z1-15"  # Z leída como 2
    assert match_reference("MEC-8A5E-16", pedido) == "MEC-BASE-16"    # B→8, S→5
    assert match_reference("XXX-1", pedido) is None
    assert match_reference("CAB-H07Z1-35", pedido) is None             # no inventa coincidencias


def _ocr_upload(client, name: str, text: str):
    return client.post("/documentos", files={"fichero": (name, text.encode(), "text/plain")},
                       headers=headers("administracion"))


ALBARAN_OCR = """Material Eléctrico Guadiana S.A.
CIF: A06481238
ALBARÁN N.º: ALB-9001
Fecha: 2026-11-26
Su pedido: PED-2026-034
REFERENCIA\tDESCRIPCION\tCANT.
MEC-8A5E-16\tBase de enchufe Schuko 16 A\t30
P1CA-2M\tPica de tierra 2 m\t2
"""

FACTURA_OCR = """Material Eléctrico Guadiana S.A.
CIF: A06481238
FACTURA N.º: F-2026-2001
Fecha: 2026-11-27
Su pedido: PED-2026-034
REFERENCIA\tDESCRIPCION\tCANT.\tPRECIO\tDTO %\tIMPORTE
MEC-8A5E-16\tBase de enchufe Schuko 16 A\t30\t3,85\t0\t115,50
P1CA-2M\tPica de tierra 2 m\t2\t14,90\t0\t29,80
Base imponible: 145,30 EUR
IVA 21 %: 30,51 EUR
TOTAL FACTURA: 175,81 EUR
"""


def test_escaneo_ocr_con_referencias_mal_leidas_se_concilia_con_aviso(client):
    alb = _ocr_upload(client, "escaneo_1.txt", ALBARAN_OCR).json()
    assert alb["estado"] == "registrado", alb
    assert {a["tipo"] for a in alb["avisos"]} == {"referencia_corregida"}

    fac = _ocr_upload(client, "escaneo_2.txt", FACTURA_OCR).json()
    assert fac["estado"] == "pendiente_pago", fac  # las referencias corregidas cuentan como recibidas
    assert len(fac["avisos"]) == 2 and fac["discrepancias"] == []
    assert {ln["referencia"] for ln in fac["datos"]["lineas"]} == {"MEC-BASE-16", "PICA-2M"}


def test_ocr_no_corrige_importes(client):
    mala = FACTURA_OCR.replace("F-2026-2001", "F-2026-2002").replace("\t3,85\t", "\t13,85\t")
    fac = _ocr_upload(client, "escaneo_3.txt", mala).json()
    assert fac["estado"] == "revision_manual"
    assert "importe_linea" in {e["tipo"] for e in fac["errores_validacion"]}
