"""Orquestación: leer → extraer → validar → conciliar → decidir estado → persistir → crear tarea."""

import hashlib
import time
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.engine import Engine

from app import db
from app.documents.extraction import Extractor, extract_text
from app.documents.matching import conciliar
from app.documents.schemas import DocumentoExtraido, Incidencia, ResultadoDocumento
from app.documents.validation import validar
from app.llm.base import LLMProvider
from app.schemas import User

# Formatos de original que se guardan y se vuelven a servir. Se comprueba la firma del fichero,
# no solo la extensión, porque luego se entrega al navegador o al visor del iPhone.
FIRMAS = {"application/pdf": (b"%PDF",), "image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG",),
          "text/plain": ()}
EXTENSIONES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
               ".txt": "text/plain"}


class OriginalNoValido(ValueError):
    pass


def tipo_original(contenido: bytes, fichero: str) -> str:
    """Devuelve el MIME del original o lanza OriginalNoValido si no es un formato admitido."""
    ext = "." + fichero.rsplit(".", 1)[-1].lower() if "." in fichero else ""
    mime = EXTENSIONES.get(ext)
    if mime is None:
        raise OriginalNoValido("Formato no admitido: usa PDF, JPG, PNG o TXT.")
    firmas = FIRMAS[mime]
    if firmas and not contenido.startswith(firmas):
        raise OriginalNoValido("El contenido del fichero no corresponde a su extensión.")
    if mime == "text/plain":
        try:
            contenido.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise OriginalNoValido("El fichero de texto no está en UTF-8.") from exc
    return mime


def leer_original(engine: Engine, documento_id: int) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(select(db.documentos_originales).where(
            db.documentos_originales.c.documento_id == documento_id)).mappings().first()
    return dict(row) if row else None


def eliminar_documento(engine: Engine, documento_id: int) -> dict | None:
    """Borra el documento, su original y sus tareas. Devuelve lo borrado (para la auditoría) o None si no existía.

    Registrar un documento no modifica pedidos ni otros documentos, así que no hay nada más que deshacer.
    """
    with engine.begin() as conn:
        doc = conn.execute(select(db.documentos.c.tipo, db.documentos.c.numero, db.documentos.c.fichero)
                           .where(db.documentos.c.id == documento_id)).mappings().first()
        if doc is None:
            return None
        tareas = conn.execute(delete(db.tareas).where(db.tareas.c.documento_id == documento_id)).rowcount
        conn.execute(delete(db.documentos_originales).where(db.documentos_originales.c.documento_id == documento_id))
        conn.execute(delete(db.documentos).where(db.documentos.c.id == documento_id))
    return {**doc, "tareas_borradas": tareas}


def ids_con_original(engine: Engine) -> set[int]:
    with engine.connect() as conn:
        return set(conn.execute(select(db.documentos_originales.c.documento_id)).scalars())


class DocumentoDuplicado(ValueError):
    def __init__(self, documento_id: int, motivo: str):
        super().__init__(motivo)
        self.documento_id = documento_id


class TareaNoValida(ValueError):
    pass


def _duplicado(engine: Engine, sha: str, doc: DocumentoExtraido | None) -> tuple[int, str] | None:
    with engine.connect() as conn:
        row = conn.execute(select(db.documentos.c.id).where(db.documentos.c.sha256 == sha)).first()
        if row:
            return row[0], "Este fichero ya se había procesado."
        if doc and doc.numero and doc.proveedor_cif:
            row = conn.execute(select(db.documentos.c.id).where(and_(
                db.documentos.c.tipo == doc.tipo, db.documentos.c.numero == doc.numero,
                db.documentos.c.proveedor_cif == doc.proveedor_cif, db.documentos.c.estado != "rechazado",
            ))).first()
            if row:
                return row[0], f"Ya existe {doc.tipo} {doc.numero} de {doc.proveedor_cif} (posible duplicado)."
    return None


def _vencimiento(fecha: str | None, dias: int) -> str | None:
    try:
        return (date.fromisoformat(fecha or "") + timedelta(days=dias)).isoformat()
    except ValueError:
        return None


def _condiciones_pago(conn, cif: str | None) -> int:
    dias = conn.execute(select(db.proveedores.c.condiciones_pago_dias).where(db.proveedores.c.cif == cif)).scalar()
    return dias or 60


async def procesar_documento(
    engine: Engine, llm: LLMProvider, extractor: Extractor, content: bytes, filename: str, user: User,
    ocr_enabled: bool = False, original: tuple[bytes, str] | None = None,
) -> ResultadoDocumento:
    """`original` = (bytes, nombre) del fichero a conservar cuando no es el mismo que se lee: p. ej. el PDF
    de las fotos de un escaneo, cuyo texto ya se ha reconocido en el iPhone. Sin él se conserva `content`."""
    t0 = time.perf_counter()
    orig_bytes, orig_nombre = original or (content, filename)
    orig_mime = tipo_original(orig_bytes, orig_nombre)  # antes de gastar en la IA
    sha = hashlib.sha256(content).hexdigest()
    if dup := _duplicado(engine, sha, None):
        raise DocumentoDuplicado(*dup)

    text, metodo = await extract_text(content, filename, llm, ocr_enabled)
    doc, usage = await extractor.extract(text, filename)
    if dup := _duplicado(engine, sha, doc):
        raise DocumentoDuplicado(*dup)

    errores = validar(doc)
    discrepancias: list[Incidencia] = []
    avisos: list[Incidencia] = []
    pedido = None
    if doc.tipo != "otro" and doc.pedido:
        discrepancias, pedido, avisos = conciliar(engine, doc)

    vencimiento = None
    if doc.tipo == "otro":
        estado, tarea = "no_procesable", None
    elif errores:
        estado, tarea = "revision_manual", ("validacion", "administracion")
    elif discrepancias:
        estado = "bloqueada" if doc.tipo == "factura" else "con_incidencias"
        tarea = ("discrepancia", "administracion") if doc.tipo == "factura" else ("incidencia_albaran", "jefe_obra")
    else:
        estado, tarea = ("pendiente_pago", None) if doc.tipo == "factura" else ("registrado", None)
        if doc.tipo == "factura":
            with engine.connect() as conn:
                vencimiento = _vencimiento(doc.fecha, _condiciones_pago(conn, doc.proveedor_cif))

    meta = {
        "metodo_lectura": metodo,
        "caracteres": len(text),
        "model": usage.model,
        "prompt_version": extractor.prompt["version"],
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "cost_usd": round(usage.cost_usd, 8),
        "latency_ms": round((time.perf_counter() - t0) * 1000),
    }
    resultado = {"errores_validacion": [e.model_dump() for e in errores],
                 "discrepancias": [d.model_dump() for d in discrepancias],
                 "avisos": [a.model_dump() for a in avisos], "meta": meta}

    with engine.begin() as conn:
        doc_id = conn.execute(insert(db.documentos).values(
            creado=datetime.now(UTC), usuario=user.name, fichero=filename[:255], sha256=sha, tipo=doc.tipo,
            proveedor_cif=doc.proveedor_cif, numero=doc.numero, pedido=doc.pedido, total=doc.total, estado=estado,
            vencimiento=vencimiento, datos=doc.model_dump(), resultado=resultado,
        )).inserted_primary_key[0]
        conn.execute(insert(db.documentos_originales).values(
            documento_id=doc_id, fichero=orig_nombre[:255], mime=orig_mime, contenido=orig_bytes))
        tarea_id = None
        if tarea:
            problemas = errores or discrepancias
            descripcion = f"{doc.tipo.capitalize()} {doc.numero or '(sin número)'} — " + " | ".join(
                p.detalle for p in problemas)
            tarea_id = conn.execute(insert(db.tareas).values(
                creado=datetime.now(UTC), documento_id=doc_id, tipo=tarea[0], descripcion=descripcion[:2000],
                asignado_rol=tarea[1], estado="abierta",
            )).inserted_primary_key[0]

    return ResultadoDocumento(
        documento_id=doc_id, tipo=doc.tipo, estado=estado, proveedor=doc.proveedor_nombre, numero=doc.numero,
        pedido=doc.pedido, total=doc.total, vencimiento=vencimiento, errores_validacion=errores,
        discrepancias=discrepancias, avisos=avisos, tarea_id=tarea_id, datos=doc,
        meta={**meta, "pedido_obra": pedido["obra"] if pedido else None},
    )


def resolver_tarea(engine: Engine, tarea_id: int, aprobar: bool, comentario: str, user: User) -> dict:
    """Aprobar libera el documento (factura → pendiente de pago, albarán → registrado). Rechazar lo descarta."""
    with engine.begin() as conn:
        tarea = conn.execute(select(db.tareas).where(db.tareas.c.id == tarea_id)).mappings().first()
        if tarea is None:
            raise TareaNoValida("La tarea no existe.")
        if tarea["estado"] != "abierta":
            raise TareaNoValida("La tarea ya está resuelta.")
        if user.role not in (tarea["asignado_rol"], "direccion"):
            raise TareaNoValida(f"Esta tarea corresponde al rol {tarea['asignado_rol']}.")
        doc = conn.execute(select(db.documentos).where(db.documentos.c.id == tarea["documento_id"])).mappings().one()
        if aprobar:
            nuevo = "pendiente_pago" if doc["tipo"] == "factura" else "registrado"
            venc = (_vencimiento(doc["datos"].get("fecha"), _condiciones_pago(conn, doc["proveedor_cif"]))
                    if doc["tipo"] == "factura" else None)
        else:
            nuevo, venc = "rechazado", None
        conn.execute(update(db.documentos).where(db.documentos.c.id == doc["id"])
                     .values(estado=nuevo, vencimiento=venc))
        conn.execute(update(db.tareas).where(db.tareas.c.id == tarea_id).values(
            estado="resuelta", resuelto_por=user.name, resolucion="aprobada" if aprobar else "rechazada",
            comentario=comentario[:1000], resuelto=datetime.now(UTC)))
    return {"tarea_id": tarea_id, "documento_id": doc["id"], "estado_documento": nuevo, "vencimiento": venc}


def listar(engine: Engine, tabla, **filtros) -> list[dict]:
    query = select(tabla).order_by(tabla.c.id.desc()).limit(200)
    for k, v in filtros.items():
        if v is not None:
            query = query.where(getattr(tabla.c, k) == v)
    with engine.connect() as conn:
        return [{k: (float(v) if hasattr(v, "as_tuple") else v) for k, v in r.items()}
                for r in conn.execute(query).mappings()]
