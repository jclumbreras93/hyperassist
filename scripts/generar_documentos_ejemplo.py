"""Genera PDFs de ejemplo (albaranes y facturas de proveedores FICTICIOS) en data/samples/.

    python scripts/generar_documentos_ejemplo.py

Casos incluidos para la demo:
  01 albarán del pedido PED-2026-031 (todo correcto)
  02 factura del mismo pedido (correcta → pendiente de pago a 60 días)
  03 factura con un precio distinto del pactado y una línea no pedida (→ bloqueada)
  04 factura con un error de suma en la base imponible (→ revisión manual)
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parent.parent / "data" / "samples"

PROVEEDOR = ("Suministros Eléctricos Vettonia S.L.", "B10293843", "Polígono Industrial Las Arenas, nave 7 — Cáceres")
CLIENTE = ("Instalaciones Eléctricas Tajo S.L.", "B06987655")

LINEAS_031 = [
    ("CAB-H07Z1-15", "Cable H07Z1-K 1,5 mm2 libre halogenos (rollo 100 m)", 3, 38.50),
    ("CAB-H07Z1-25", "Cable H07Z1-K 2,5 mm2 libre halogenos (rollo 100 m)", 4, 61.20),
    ("CAB-H07Z1-60", "Cable H07Z1-K 6 mm2 libre halogenos (rollo 100 m)", 1, 142.00),
    ("DIF-A-40-30", "Interruptor diferencial tipo A 2P 40 A 30 mA", 2, 48.90),
    ("PIA-1P+N-16", "Interruptor automatico 1P+N 16 A curva C", 6, 9.75),
    ("TUB-FLEX-20", "Tubo corrugado flexible 20 mm (rollo 100 m)", 3, 21.40),
]


def eur(x: float) -> str:
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def documento(nombre: str, tipo: str, numero: str, fecha: str, lineas, con_precios: bool,
              base_override: float | None = None, albaranes: str | None = None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(OUT / nombre), pagesize=A4)
    y = 800

    def line(text: str, size: int = 10, dy: int = 15, x: int = 40) -> None:
        nonlocal y
        c.setFont("Helvetica", size)
        c.drawString(x, y, text)
        y -= dy

    line(PROVEEDOR[0], 14, 18)
    line(f"CIF: {PROVEEDOR[1]}  -  {PROVEEDOR[2]}", 9, 25)
    line(f"{tipo} N.º: {numero}", 12, 16)
    line(f"Fecha: {fecha}")
    line(f"Cliente: {CLIENTE[0]}  -  CIF cliente: {CLIENTE[1]}")
    line("Su pedido: PED-2026-031", dy=15)
    if albaranes:
        line(f"Albaranes: {albaranes}")
    y -= 10
    # Tabla con columnas alineadas (como una factura real): sin separadores "|",
    # que el OCR de una foto confunde con el dígito 1.
    cols = [(40, "left"), (135, "left"), (395, "right"), (445, "right"), (480, "right"), (555, "right")]
    headers = ["REFERENCIA", "DESCRIPCION", "CANT.", "PRECIO", "DTO %", "IMPORTE"] if con_precios \
        else ["REFERENCIA", "DESCRIPCION", "CANT."]

    def row(values: list[str], size: int = 8) -> None:
        nonlocal y
        c.setFont("Helvetica-Bold" if values == headers else "Helvetica", size)
        for (x, align), value in zip(cols, values, strict=False):
            if align == "left":
                c.drawString(x, y, value)
            else:
                c.drawRightString(x, y, value)
        y -= 14

    row(headers)
    c.line(40, y + 10, 555, y + 10)
    base = 0.0
    for ref, desc, cant, precio in lineas:
        importe = round(cant * precio, 2)
        base += importe
        if con_precios:
            row([ref, desc, str(cant), eur(precio), "0", eur(importe)])
        else:
            row([ref, desc, str(cant)])
    y -= 10
    if con_precios:
        base = round(base, 2) if base_override is None else base_override
        iva = round(base * 0.21, 2)
        line(f"Base imponible: {eur(base)} EUR")
        line(f"IVA 21 %: {eur(iva)} EUR")
        line(f"TOTAL FACTURA: {eur(base + iva)} EUR", 12)
        line("Forma de pago: transferencia a 60 dias fecha factura", 8)
    else:
        line("Recibido conforme (firma y sello del cliente)", 9)
    c.showPage()
    c.save()


def main() -> None:
    documento("01_albaran_ALB-7781_conforme.pdf", "ALBARÁN", "ALB-7781", "2026-11-20", LINEAS_031, False)
    documento("02_factura_F-2026-1184_conforme.pdf", "FACTURA", "F-2026-1184", "2026-11-25", LINEAS_031, True,
              albaranes="ALB-7781")
    con_error_precio = [(r, d, q, 52.30 if r == "DIF-A-40-30" else p) for r, d, q, p in LINEAS_031[3:5]]
    con_error_precio.append(("PORTES", "Portes y embalaje", 1, 18.00))
    documento("03_factura_F-2026-1203_precio_distinto.pdf", "FACTURA", "F-2026-1203", "2026-11-28",
              con_error_precio, True, albaranes="ALB-7781")
    documento("04_factura_F-2026-1210_error_suma.pdf", "FACTURA", "F-2026-1210", "2026-11-29",
              LINEAS_031[:2], True, base_override=365.30, albaranes="ALB-7781")
    print(f"PDFs generados en {OUT}")


if __name__ == "__main__":
    main()
