"""Conciliación de documentos de proveedor con el pedido de compra ("three-way match").

Factura ↔ albarán ↔ pedido: cada línea facturada debe estar pedida, al precio pactado, y
recibida (albarán registrado). Lo que no cuadra bloquea el pago hasta que alguien lo revise,
como establece el documento de condiciones de contratación (CF-01).
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.engine import Engine

from app import db
from app.documents.schemas import DocumentoExtraido, Incidencia

TOL_PRECIO = 0.005
ESTADOS_ALBARAN_RECIBIDO = ("registrado",)
ESTADOS_FACTURA_ACEPTADA = ("pendiente_pago",)


def _sumar_lineas(engine: Engine, pedido: str, tipo: str, estados: tuple[str, ...]) -> dict[str, float]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(db.documentos.c.datos).where(
                db.documentos.c.pedido == pedido, db.documentos.c.tipo == tipo, db.documentos.c.estado.in_(estados)
            )
        ).scalars()
        total: dict[str, float] = defaultdict(float)
        for datos in rows:
            for ln in datos.get("lineas", []):
                if ln.get("referencia"):
                    total[ln["referencia"]] += float(ln["cantidad"])
        return total


def conciliar(engine: Engine, doc: DocumentoExtraido) -> tuple[list[Incidencia], dict | None]:
    """Devuelve (discrepancias, pedido)."""
    incidencias: list[Incidencia] = []
    with engine.connect() as conn:
        pedido = conn.execute(select(db.pedidos).where(db.pedidos.c.numero == doc.pedido)).mappings().first()
        if pedido is None:
            return [Incidencia(tipo="pedido_inexistente", detalle=f"No existe el pedido {doc.pedido!r}.")], None
        lineas = {
            r["referencia"]: r
            for r in conn.execute(select(db.lineas_pedido).where(db.lineas_pedido.c.pedido == doc.pedido)).mappings()
        }

    if doc.proveedor_cif != pedido["proveedor_cif"]:
        incidencias.append(Incidencia(tipo="proveedor_distinto",
                                      detalle=f"El pedido {doc.pedido} es del proveedor {pedido['proveedor_cif']}, "
                                              f"pero el documento viene de {doc.proveedor_cif}."))

    recibido = _sumar_lineas(engine, doc.pedido, "albaran", ESTADOS_ALBARAN_RECIBIDO)
    facturado = _sumar_lineas(engine, doc.pedido, "factura", ESTADOS_FACTURA_ACEPTADA)

    for ln in doc.lineas:
        ref = ln.referencia
        pedida = lineas.get(ref or "")
        if pedida is None:
            incidencias.append(Incidencia(tipo="linea_no_pedida", referencia=ref,
                                          detalle=f"{ref or ln.descripcion} no figura en el pedido {doc.pedido}."))
            continue
        cant_pedida = float(pedida["cantidad"])
        if doc.tipo == "albaran":
            if recibido[ref] + ln.cantidad > cant_pedida + 1e-9:
                incidencias.append(Incidencia(
                    tipo="exceso_entrega", referencia=ref,
                    detalle=f"{ref}: se entregan {ln.cantidad:g} y ya se habían recibido {recibido[ref]:g}, "
                            f"pero el pedido es de {cant_pedida:g}."))
            continue

        # Factura
        precio_pactado = float(pedida["precio_unitario"])
        if ln.precio_unitario is not None and abs(ln.precio_unitario - precio_pactado) > TOL_PRECIO:
            dif = (ln.precio_unitario - precio_pactado) * ln.cantidad
            incidencias.append(Incidencia(
                tipo="precio_distinto", referencia=ref,
                detalle=f"{ref}: facturado a {ln.precio_unitario:.2f} €, pactado a {precio_pactado:.2f} € "
                        f"(diferencia {dif:+.2f} € en {ln.cantidad:g} uds)."))
        if facturado[ref] + ln.cantidad > cant_pedida + 1e-9:
            incidencias.append(Incidencia(
                tipo="exceso_facturado", referencia=ref,
                detalle=f"{ref}: se facturan {ln.cantidad:g} (ya facturadas {facturado[ref]:g}) de "
                        f"{cant_pedida:g} pedidas."))
        if facturado[ref] + ln.cantidad > recibido[ref] + 1e-9:
            incidencias.append(Incidencia(
                tipo="no_recibido", referencia=ref,
                detalle=f"{ref}: se facturan {ln.cantidad:g} pero solo constan {recibido[ref]:g} recibidas "
                        "en albaranes registrados."))
    return incidencias, dict(pedido)
