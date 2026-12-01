"""Cálculo del presupuesto con aritmética decimal y reglas de negocio.

Los importes nunca los calcula el LLM: recibe códigos y cantidades, se validan contra
el catálogo de la base de datos y se calcula aquí con `Decimal` (sin errores de coma flotante).
"""

from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field, field_validator

CENT = Decimal("0.01")


class LineaIn(BaseModel):
    codigo: str = Field(description="Código del catálogo de precios, p. ej. PL-SEN")
    cantidad: float = Field(gt=0, le=10000)
    nota: str | None = Field(default=None, description="Aclaración opcional, p. ej. 'dormitorios y pasillo'")


class PresupuestoIn(BaseModel):
    lineas: list[LineaIn] = Field(min_length=1, max_length=60)
    descuento_pct: float = Field(default=0, ge=0, le=30)
    iva_pct: int = Field(
        default=21, description="21 (general) o 10 (renovación de vivienda de particular con requisitos)"
    )

    @field_validator("iva_pct")
    @classmethod
    def iva_valido(cls, v: int) -> int:
        if v not in (10, 21):
            raise ValueError("iva_pct debe ser 10 o 21")
        return v


class LineaOut(BaseModel):
    codigo: str
    descripcion: str
    unidad: str
    cantidad: float
    precio_unitario: float
    importe: float
    nota: str | None = None


class Presupuesto(BaseModel):
    lineas: list[LineaOut]
    subtotal: float
    descuento_pct: float
    descuento: float
    base_imponible: float
    iva_pct: int
    iva: float
    total: float
    requiere_aprobacion: bool
    avisos: list[str]


class CodigoDesconocido(ValueError):
    pass


def _money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def calcular_presupuesto(data: PresupuestoIn, catalogo: dict[str, dict], descuento_max_pct: float) -> Presupuesto:
    desconocidos = sorted({ln.codigo for ln in data.lineas} - catalogo.keys())
    if desconocidos:
        raise CodigoDesconocido(f"Códigos que no existen en el catálogo: {', '.join(desconocidos)}")

    lineas: list[LineaOut] = []
    subtotal = Decimal(0)
    for ln in data.lineas:
        item = catalogo[ln.codigo]
        precio = Decimal(str(item["precio"]))
        importe = _money(precio * Decimal(str(ln.cantidad)))
        subtotal += importe
        lineas.append(LineaOut(codigo=ln.codigo, descripcion=item["descripcion"], unidad=item["unidad"],
                               cantidad=ln.cantidad, precio_unitario=float(precio), importe=float(importe),
                               nota=ln.nota))

    descuento = _money(subtotal * Decimal(str(data.descuento_pct)) / 100)
    base = subtotal - descuento
    iva = _money(base * data.iva_pct / 100)
    avisos = []
    requiere_aprobacion = data.descuento_pct > descuento_max_pct
    if requiere_aprobacion:
        avisos.append(f"El descuento del {data.descuento_pct:g} % supera el {descuento_max_pct:g} % permitido "
                      "sin aprobación: requiere aprobación de dirección.")
    if data.iva_pct == 10:
        avisos.append("IVA reducido del 10 %: comprobar que se cumplen los requisitos legales "
                      "(vivienda de particular, materiales ≤ 40 % de la base imponible).")

    return Presupuesto(
        lineas=lineas,
        subtotal=float(subtotal),
        descuento_pct=data.descuento_pct,
        descuento=float(descuento),
        base_imponible=float(base),
        iva_pct=data.iva_pct,
        iva=float(iva),
        total=float(base + iva),
        requiere_aprobacion=requiere_aprobacion,
        avisos=avisos,
    )
