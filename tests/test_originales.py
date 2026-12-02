"""Ver el documento original y borrar documentos subidos por error."""

from io import BytesIO

from pypdf import PdfReader

from tests.conftest import headers
from tests.test_documents import SAMPLES, _upload

MUESTRA = "04_factura_F-2026-1210_error_suma.pdf"


def _id_de(r) -> int:
    """La muestra puede estar ya subida por otros tests: el 409 también trae el id."""
    assert r.status_code in (201, 409), r.text
    return r.json()["documento_id"] if r.status_code == 201 else r.json()["detail"]["documento_id"]


def _tareas_de(client, documento_id: int) -> list:
    tareas = client.get("/tareas", params={"estado": "abierta"}, headers=headers("direccion")).json()
    return [t for t in tareas if t["documento_id"] == documento_id]


def test_ver_original_y_borrar(client):
    doc_id = _id_de(_upload(client, MUESTRA))

    r = client.get(f"/documentos/{doc_id}/original", headers=headers("administracion"))
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["x-content-type-options"] == "nosniff"
    listado = client.get("/documentos", headers=headers("administracion")).json()
    assert next(d for d in listado if d["id"] == doc_id)["tiene_original"] is True

    # la técnica no ve documentos; el jefe de obra no borra lo que no ha subido él
    assert client.get(f"/documentos/{doc_id}/original", headers=headers("tecnico")).status_code == 403
    assert client.delete(f"/documentos/{doc_id}", headers=headers("jefe_obra")).status_code == 403

    r = client.delete(f"/documentos/{doc_id}", headers=headers("administracion"))
    assert r.status_code == 200 and r.json()["borrado"] == doc_id
    assert client.get(f"/documentos/{doc_id}", headers=headers("administracion")).status_code == 404
    assert client.get(f"/documentos/{doc_id}/original", headers=headers("administracion")).status_code == 404
    assert _tareas_de(client, doc_id) == []
    auditoria = client.get("/admin/auditoria", headers=headers("direccion")).json()
    assert any(a["accion"] == "borrar_documento" for a in auditoria)

    # borrado, se puede volver a subir (ya no es un duplicado)
    assert _upload(client, MUESTRA).status_code == 201


def test_escaneo_guarda_el_pdf_de_las_fotos(client):
    pdf = (SAMPLES / MUESTRA).read_bytes()
    texto = "\n".join(p.extract_text(extraction_mode="layout") for p in PdfReader(BytesIO(pdf)).pages)
    doc_id = _id_de(_upload(client, MUESTRA))
    client.delete(f"/documentos/{doc_id}", headers=headers("administracion"))

    # como el iPhone: el texto reconocido para leer + el PDF de las fotos para conservar
    r = client.post("/documentos", headers=headers("jefe_obra"), files={
        "fichero": ("escaneo_1.txt", texto.encode(), "text/plain"),
        "original": ("escaneo_1.pdf", pdf, "application/pdf"),
    })
    assert r.status_code == 201, r.text
    doc_id = r.json()["documento_id"]
    original = client.get(f"/documentos/{doc_id}/original", headers=headers("jefe_obra"))
    assert original.content == pdf and original.headers["content-type"] == "application/pdf"

    # quien lo subió puede borrarlo aunque no sea de administración
    assert client.delete(f"/documentos/{doc_id}", headers=headers("jefe_obra")).status_code == 200
    assert _upload(client, MUESTRA).status_code == 201  # deja la muestra como estaba


def test_original_que_no_es_lo_que_dice(client):
    r = client.post("/documentos", headers=headers("administracion"), files={
        "fichero": ("escaneo_2.txt", b"Factura de prueba", "text/plain"),
        "original": ("escaneo_2.pdf", b"esto no es un pdf", "application/pdf"),
    })
    assert r.status_code == 422 and "no corresponde" in r.json()["detail"]


def test_borrar_inexistente(client):
    assert client.delete("/documentos/999999", headers=headers("direccion")).status_code == 404
