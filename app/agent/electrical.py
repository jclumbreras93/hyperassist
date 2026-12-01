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
DIFERENCIALES_EN_CUADRO_BASICO = 1
DIFERENCIALES_EN_CUADRO_ELEVADO = 2
PIAS_EN_CUADRO_ELEVADO = 10


class ViviendaInput(BaseModel):
    superficie_m2: float = Field(gt=0, le=2000, description="Superficie útil de la vivienda en m²")
    banos: int = Field(default=1, ge=0, le=20, description="Número de baños o aseos")
    puntos_luz: int | None = Field(default=None, ge=1, le=500,
                                   description="Puntos de luz. Déjalo vacío si el cliente no lo indica: se estima")
    tomas_uso_general: int | None = Field(default=None, ge=1, le=500,
                                          description="Tomas de uso general (C2). Vacío si no se indica: se estima")
    tomas_bano_cocina: int | None = Field(default=None, ge=0, le=100,
                                          description="Tomas de baño y cocina (C5). Vacío si no se indica: se estima")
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


class PartidaSugerida(BaseModel):
    codigo: str
    cantidad: int
    motivo: str


class ResultadoCircuitos(BaseModel):
    estimaciones: list[str] = Field(default_factory=list,
                                    description="Datos estimados con los criterios PC-02 (úsalos como supuestos)")
    puntos_luz: int
    puntos_luz_conmutados_sugeridos: int
    tomas_uso_general: int
    tomas_bano_cocina: int
    grado: Literal["basica", "elevada"]
    motivos_elevada: list[str]
    potencia_minima_w: int
    iga_a: int
    circuitos: list[Circuito]
    num_circuitos: int
    diferenciales_minimos: int
    partidas_cuadro: list[PartidaSugerida] = Field(
        description="Partidas de cuadro y circuitos dedicados ya calculadas: úsalas tal cual en el presupuesto"
    )
    avisos: list[str] = Field(default_factory=list)
    norma: str = "ITC-BT-25 (REBT, RD 842/2002)"


def _split(total: int, maximo: int) -> list[int]:
    """Reparte `total` puntos en el mínimo número de circuitos de capacidad `maximo`."""
    n = max(1, math.ceil(total / maximo))
    base, resto = divmod(total, n)
    return [base + (1 if i < resto else 0) for i in range(n)]


def estimar(v: ViviendaInput) -> tuple[ViviendaInput, list[str]]:
    """Completa los datos que faltan con los criterios internos PC-02 (aritmética exacta, sin el LLM)."""
    notas = []
    datos = v.model_copy()
    if datos.puntos_luz is None:
        datos.puntos_luz = max(1, math.ceil(v.superficie_m2 / 6))
        notas.append(f"Puntos de luz estimados: {v.superficie_m2:g} m² / 6 = {datos.puntos_luz} (criterio PC-02).")
    if datos.tomas_uso_general is None:
        datos.tomas_uso_general = max(1, math.ceil(v.superficie_m2 / 5))
        notas.append(f"Tomas de uso general (C2) estimadas: {v.superficie_m2:g} m² / 5 = {datos.tomas_uso_general} "
                     "(criterio PC-02).")
    if datos.tomas_bano_cocina is None:
        datos.tomas_bano_cocina = 3 + v.banos
        notas.append(f"Tomas C5 estimadas: 3 en cocina + {v.banos} por baño = {datos.tomas_bano_cocina} "
                     "(criterio PC-02).")
    return datos, notas


def calcular_circuitos(entrada: ViviendaInput) -> ResultadoCircuitos:
    v, estimaciones = estimar(entrada)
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

    dif_min = math.ceil(len(circuitos) / CIRCUITOS_POR_DIFERENCIAL)
    incluidos = DIFERENCIALES_EN_CUADRO_ELEVADO if elevada else DIFERENCIALES_EN_CUADRO_BASICO
    codes = [c.codigo for c in circuitos]
    partidas = [PartidaSugerida(
        codigo="CGP-ELE" if elevada else "CGP-BAS", cantidad=1,
        motivo=f"Cuadro de electrificación {'elevada' if elevada else 'básica'} "
               f"(incluye {incluidos} diferencial{'es' if incluidos > 1 else ''})",
    )]
    if dif_min > incluidos:
        partidas.append(PartidaSugerida(codigo="DIF-A", cantidad=dif_min - incluidos,
                                        motivo=f"{len(circuitos)} circuitos requieren {dif_min} diferenciales"))
    clima = sum(c in ("C8", "C9") for c in codes)
    if clima:
        partidas.append(PartidaSugerida(codigo="CIR-CLIMA", cantidad=clima, motivo="Circuitos C8/C9"))
    aux = sum(c in ("C10", "C11") for c in codes)
    if aux:
        partidas.append(PartidaSugerida(codigo="CIR-AUX", cantidad=aux, motivo="Circuitos C10/C11"))
    avisos = []
    if elevada and len(circuitos) > PIAS_EN_CUADRO_ELEVADO:
        avisos.append(f"{len(circuitos)} circuitos superan los {PIAS_EN_CUADRO_ELEVADO} PIAs del cuadro elevado: "
                      "revisar ampliación del cuadro.")

    return ResultadoCircuitos(
        estimaciones=estimaciones,
        puntos_luz=v.puntos_luz,
        puntos_luz_conmutados_sugeridos=round(v.puntos_luz * 0.2),
        tomas_uso_general=v.tomas_uso_general,
        tomas_bano_cocina=v.tomas_bano_cocina,
        grado="elevada" if elevada else "basica",
        motivos_elevada=motivos,
        potencia_minima_w=POTENCIA_ELEVADA_W if elevada else POTENCIA_BASICA_W,
        iga_a=40 if elevada else 25,
        circuitos=circuitos,
        num_circuitos=len(circuitos),
        diferenciales_minimos=dif_min,
        partidas_cuadro=partidas,
        avisos=avisos,
    )
