"""Reglas de la ITC-BT-25 como código determinista.

Principio de diseño: **el LLM decide, el código calcula**. El modelo interpreta la petición
del cliente y elige qué herramienta usar, pero el grado de electrificación, los circuitos,
las secciones y el número de diferenciales salen de aquí, no de la "memoria" del modelo.
"""

import math
from typing import Literal

from pydantic import BaseModel, Field

POTENCIA_BASICA_W = 5750
POTENCIA_ELEVADA_W = 9200
MAX_PUNTOS_LUZ_POR_CIRCUITO = 30
MAX_TOMAS_USO_GENERAL_POR_CIRCUITO = 20
MAX_TOMAS_C5_POR_CIRCUITO = 6
CIRCUITOS_POR_DIFERENCIAL = 5
CIRCUITOS_EN_CUADRO_BASICO = 5  # PIAs incluidos en el cuadro de electrificación básica
DIFERENCIALES_EN_CUADRO_ELEVADO = 2


class ViviendaInput(BaseModel):
    superficie_m2: float = Field(gt=0, le=2000, description="Superficie útil de la vivienda en m²")
    puntos_luz: int = Field(ge=1, le=500, description="Número total de puntos de luz")
    tomas_uso_general: int = Field(ge=1, le=500, description="Tomas de uso general y frigorífico (circuito C2)")
    tomas_bano_cocina: int = Field(ge=0, le=100, description="Tomas de baño y auxiliares de cocina (circuito C5)")
    aire_acondicionado: bool = False
    calefaccion_electrica: bool = False
    secadora: bool = False
    domotica: bool = False


class Circuito(BaseModel):
    codigo: str
    uso: str
    seccion_mm2: float
    pia_a: int
    puntos: int | None = None


class ResultadoCircuitos(BaseModel):
    grado: Literal["basica", "elevada"]
    motivos_elevada: list[str]
    potencia_minima_w: int
    iga_a: int
    circuitos: list[Circuito]
    num_circuitos: int
    diferenciales_minimos: int
    norma: str = "ITC-BT-25 (REBT, RD 842/2002)"


def _split(total: int, maximo: int) -> list[int]:
    """Reparte `total` puntos en el mínimo número de circuitos de capacidad `maximo`."""
    n = max(1, math.ceil(total / maximo))
    base, resto = divmod(total, n)
    return [base + (1 if i < resto else 0) for i in range(n)]


def calcular_circuitos(v: ViviendaInput) -> ResultadoCircuitos:
    motivos = []
    if v.superficie_m2 > 160:
        motivos.append("superficie útil mayor de 160 m²")
    if v.calefaccion_electrica:
        motivos.append("previsión de calefacción eléctrica")
    if v.aire_acondicionado:
        motivos.append("previsión de aire acondicionado")
    if v.domotica:
        motivos.append("previsión de sistemas de automatización")
    if v.secadora:
        motivos.append("previsión de secadora independiente")
    if v.puntos_luz > MAX_PUNTOS_LUZ_POR_CIRCUITO:
        motivos.append(f"más de {MAX_PUNTOS_LUZ_POR_CIRCUITO} puntos de luz")
    if v.tomas_uso_general > MAX_TOMAS_USO_GENERAL_POR_CIRCUITO:
        motivos.append(f"más de {MAX_TOMAS_USO_GENERAL_POR_CIRCUITO} tomas de uso general")
    elevada = bool(motivos)

    circuitos: list[Circuito] = []
    luz = _split(v.puntos_luz, MAX_PUNTOS_LUZ_POR_CIRCUITO)
    circuitos.append(Circuito(codigo="C1", uso="Iluminación", seccion_mm2=1.5, pia_a=10, puntos=luz[0]))
    circuitos += [Circuito(codigo="C6", uso="Iluminación adicional", seccion_mm2=1.5, pia_a=10, puntos=p)
                  for p in luz[1:]]

    tomas = _split(v.tomas_uso_general, MAX_TOMAS_USO_GENERAL_POR_CIRCUITO)
    if v.superficie_m2 > 160 and len(tomas) == 1 and v.tomas_uso_general > 1:
        tomas = _split(v.tomas_uso_general, math.ceil(v.tomas_uso_general / 2))  # C7 obligatorio
    circuitos.append(Circuito(codigo="C2", uso="Tomas de uso general y frigorífico", seccion_mm2=2.5, pia_a=16,
                              puntos=tomas[0]))
    circuitos += [Circuito(codigo="C7", uso="Tomas de uso general adicionales", seccion_mm2=2.5, pia_a=16, puntos=p)
                  for p in tomas[1:]]

    circuitos.append(Circuito(codigo="C3", uso="Cocina y horno", seccion_mm2=6, pia_a=25, puntos=1))
    circuitos.append(Circuito(codigo="C4", uso="Lavadora, lavavajillas y termo", seccion_mm2=4, pia_a=20, puntos=3))

    if v.tomas_bano_cocina:
        c5 = _split(v.tomas_bano_cocina, MAX_TOMAS_C5_POR_CIRCUITO)
        circuitos.append(Circuito(codigo="C5", uso="Tomas de baño y auxiliares de cocina", seccion_mm2=2.5, pia_a=16,
                                  puntos=c5[0]))
        circuitos += [Circuito(codigo="C12", uso="Tomas de baño y cocina adicionales", seccion_mm2=2.5, pia_a=16,
                               puntos=p) for p in c5[1:]]

    if v.calefaccion_electrica:
        circuitos.append(Circuito(codigo="C8", uso="Calefacción eléctrica", seccion_mm2=6, pia_a=25))
    if v.aire_acondicionado:
        circuitos.append(Circuito(codigo="C9", uso="Aire acondicionado", seccion_mm2=6, pia_a=25))
    if v.secadora:
        circuitos.append(Circuito(codigo="C10", uso="Secadora", seccion_mm2=2.5, pia_a=16, puntos=1))
    if v.domotica:
        circuitos.append(Circuito(codigo="C11", uso="Automatización y seguridad", seccion_mm2=1.5, pia_a=10))

    return ResultadoCircuitos(
        grado="elevada" if elevada else "basica",
        motivos_elevada=motivos,
        potencia_minima_w=POTENCIA_ELEVADA_W if elevada else POTENCIA_BASICA_W,
        iga_a=40 if elevada else 25,
        circuitos=circuitos,
        num_circuitos=len(circuitos),
        diferenciales_minimos=math.ceil(len(circuitos) / CIRCUITOS_POR_DIFERENCIAL),
    )
