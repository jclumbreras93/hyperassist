"""Esquemas de la automatización documental."""

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def parse_number(v):
    """Acepta números y cadenas en formato español ("1.234,56", "21 %", "38,50 €")."""
    if v is None or isinstance(v, int | float):
        return v
    if isinstance(v, str):
        s = re.sub(r"[^\d,.\-]", "", v)
        if not s:
            return None
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        return float(s)
    return v


class LineaDoc(BaseModel):
    referencia: str | None = None
    descripcion: str
    cantidad: float
    precio_unitario: float | None = None
    descuento_pct: float = 0
    importe: float | None = None

    _nums = field_validator("cantidad", "precio_unitario", "descuento_pct", "importe", mode="before")(
        lambda v: parse_number(v) if v is not None else v
    )

    @field_validator("descuento_pct", mode="before")
    @classmethod
    def _dto(cls, v):
        return 0 if v is None else v


class DocumentoExtraido(BaseModel):
    """Salida estructurada que se exige al LLM."""

    tipo: Literal["factura", "albaran", "otro"]
    numero: str | None = None
    fecha: str | None = Field(default=None, description="AAAA-MM-DD")
    proveedor_nombre: str | None = None
    proveedor_cif: str | None = None
    pedido: str | None = None
    albaranes: list[str] = Field(default_factory=list)
    lineas: list[LineaDoc] = Field(default_factory=list)
    base_imponible: float | None = None
    iva_pct: float | None = None
    iva: float | None = None
    total: float | None = None

    _nums = field_validator("base_imponible", "iva_pct", "iva", "total", mode="before")(
        lambda v: parse_number(v) if v is not None else v
    )

    @field_validator("proveedor_cif", mode="before")
    @classmethod
    def _cif(cls, v):
        return re.sub(r"[\s\-.]", "", v).upper() if isinstance(v, str) else v


class Incidencia(BaseModel):
    tipo: str
    detalle: str
    referencia: str | None = None


class ResultadoDocumento(BaseModel):
    documento_id: int
    tipo: str
    estado: str
    proveedor: str | None
    numero: str | None
    pedido: str | None
    total: float | None
    vencimiento: str | None = None
    errores_validacion: list[Incidencia]
    discrepancias: list[Incidencia]
    avisos: list[Incidencia] = Field(default_factory=list)
    tarea_id: int | None = None
    datos: DocumentoExtraido
    meta: dict
