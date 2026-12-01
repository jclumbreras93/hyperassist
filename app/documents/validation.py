"""Validaciones deterministas de lo que ha extraído el LLM.

Si la aritmética de una factura no cuadra NO se le pide al modelo que la "arregle": puede
ser un error de lectura, pero también un error real del proveedor, que es justo lo que la
empresa quiere detectar. El documento pasa a revisión manual.
"""

import re
from datetime import date

from app.documents.schemas import DocumentoExtraido, Incidencia

TOLERANCIA = 0.02  # céntimos de redondeo entre líneas y totales
IVA_VALIDOS = {0.0, 4.0, 10.0, 21.0}
_DNI_LETRAS = "TRWAGMYFPDXBNJZSQVHLCKE"


def nif_valido(nif: str | None) -> bool:
    """Valida CIF (empresas), DNI y NIE (autónomos) con su dígito o letra de control."""
    if not nif:
        return False
    nif = nif.upper()
    if re.fullmatch(r"\d{8}[A-Z]", nif):  # DNI
        return _DNI_LETRAS[int(nif[:8]) % 23] == nif[8]
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", nif):  # NIE
        num = "XYZ".index(nif[0])
        return _DNI_LETRAS[int(f"{num}{nif[1:8]}") % 23] == nif[8]
    if re.fullmatch(r"[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]", nif):  # CIF
        digits = nif[1:8]
        pares = sum(int(d) for d in digits[1::2])
        impares = sum(sum(divmod(int(d) * 2, 10)) for d in digits[0::2])
        control = (10 - (pares + impares) % 10) % 10
        letra = "JABCDEFGHI"[control]
        if nif[0] in "PQRSNW":
            return nif[8] == letra
        if nif[0] in "ABEH":
            return nif[8] == str(control)
        return nif[8] in (str(control), letra)
    return False


def validar(doc: DocumentoExtraido, hoy: date | None = None) -> list[Incidencia]:
    hoy = hoy or date.today()
    errores: list[Incidencia] = []

    def err(tipo: str, detalle: str, referencia: str | None = None) -> None:
        errores.append(Incidencia(tipo=tipo, detalle=detalle, referencia=referencia))

    if doc.tipo == "otro":
        return [Incidencia(tipo="tipo_no_soportado", detalle="El documento no es una factura ni un albarán.")]

    if not doc.numero:
        err("numero_ausente", f"No se ha encontrado el número de {doc.tipo}.")
    if not nif_valido(doc.proveedor_cif):
        err("cif_invalido", f"CIF/NIF del proveedor ausente o con dígito de control incorrecto: {doc.proveedor_cif!r}.")
    if not doc.pedido:
        err("pedido_ausente", "El documento no indica el número de pedido.")
    try:
        fecha = date.fromisoformat(doc.fecha or "")
        if fecha > hoy:
            err("fecha_futura", f"La fecha {doc.fecha} es posterior a hoy.")
    except ValueError:
        err("fecha_invalida", f"Fecha ausente o no válida: {doc.fecha!r}.")
    if not doc.lineas:
        err("sin_lineas", "No se han encontrado líneas de detalle.")

    if doc.tipo != "factura":
        return errores

    # --- Aritmética de la factura -------------------------------------------------
    for ln in doc.lineas:
        if ln.precio_unitario is None or ln.importe is None:
            err("linea_incompleta", f"Línea sin precio o importe: {ln.descripcion}", ln.referencia)
            continue
        esperado = round(ln.cantidad * ln.precio_unitario * (1 - ln.descuento_pct / 100), 2)
        if abs(esperado - ln.importe) > TOLERANCIA:
            err("importe_linea", f"{ln.referencia or ln.descripcion}: {ln.cantidad:g} × {ln.precio_unitario:.2f} "
                f"(dto. {ln.descuento_pct:g} %) = {esperado:.2f}, pero la factura dice {ln.importe:.2f}.",
                ln.referencia)
    if None in (doc.base_imponible, doc.iva_pct, doc.iva, doc.total):
        err("totales_incompletos", "Faltan base imponible, tipo de IVA, cuota de IVA o total.")
        return errores
    suma = round(sum(ln.importe or 0 for ln in doc.lineas), 2)
    if abs(suma - doc.base_imponible) > TOLERANCIA:
        err("base_imponible", f"La suma de líneas es {suma:.2f} y la base imponible indicada es "
            f"{doc.base_imponible:.2f}.")
    if doc.iva_pct not in IVA_VALIDOS:
        err("tipo_iva", f"Tipo de IVA no válido en España: {doc.iva_pct:g} %.")
    cuota = round(doc.base_imponible * doc.iva_pct / 100, 2)
    if abs(cuota - doc.iva) > TOLERANCIA:
        err("cuota_iva", f"{doc.base_imponible:.2f} × {doc.iva_pct:g} % = {cuota:.2f}, la factura dice {doc.iva:.2f}.")
    if abs(doc.base_imponible + doc.iva - doc.total) > TOLERANCIA:
        err("total", f"Base {doc.base_imponible:.2f} + IVA {doc.iva:.2f} ≠ total {doc.total:.2f}.")
    return errores
