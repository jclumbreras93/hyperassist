"""Revisión técnica automática del presupuesto, como la haría un jefe de obra.

Contrasta las líneas del presupuesto con el cálculo de circuitos (ITC-BT-25). El resultado
se devuelve al agente dentro de la respuesta de `calcular_presupuesto`: si hay errores, el
modelo los ve y corrige las líneas en el siguiente paso. También se incluye en la respuesta
de la API para que el jefe de obra vea qué se ha comprobado.
"""

from pydantic import BaseModel

from app.agent.budget import Presupuesto
from app.agent.electrical import ResultadoCircuitos


class Comprobacion(BaseModel):
    regla: str
    ok: bool
    gravedad: str  # "error" | "aviso"
    detalle: str


class Revision(BaseModel):
    ok: bool
    comprobaciones: list[Comprobacion]

    @property
    def errores(self) -> list[Comprobacion]:
        return [c for c in self.comprobaciones if not c.ok and c.gravedad == "error"]


def _qty(p: Presupuesto, *codes: str) -> float:
    return sum(ln.cantidad for ln in p.lineas if ln.codigo in codes)


def _points(c: ResultadoCircuitos, *codes: str) -> int:
    return sum(x.puntos or 0 for x in c.circuitos if x.codigo in codes)


def revisar(presupuesto: Presupuesto, circuitos: ResultadoCircuitos | None) -> Revision:
    checks: list[Comprobacion] = []

    def check(regla: str, ok: bool, detalle: str, gravedad: str = "error", correcto: str = "Correcto.") -> None:
        checks.append(Comprobacion(regla=regla, ok=ok, gravedad=gravedad, detalle=correcto if ok else detalle))

    if circuitos is None:
        check("circuitos_calculados", False, "No se ha llamado a calcular_circuitos antes de presupuestar.")
        return Revision(ok=False, comprobaciones=checks)

    # Partidas de cuadro: deben coincidir exactamente con las calculadas por el código.
    esperadas = {p.codigo: p.cantidad for p in circuitos.partidas_cuadro}
    for codigo in ("CGP-BAS", "CGP-ELE", "DIF-A", "CIR-CLIMA", "CIR-AUX"):
        esperado, actual = esperadas.get(codigo, 0), _qty(presupuesto, codigo)
        check(
            f"partida_{codigo}",
            actual == esperado,
            f"{codigo}: esperado {esperado}, presupuestado {actual:g}."
            + (" Recuerda: los diferenciales protegen circuitos, no son circuitos." if codigo == "DIF-A" else ""),
            correcto=f"{codigo}: {esperado} (correcto).",
        )

    luz = _points(circuitos, "C1", "C6")
    check(
        "puntos_de_luz",
        _qty(presupuesto, "PL-SEN", "PL-CON") == luz,
        correcto=f"{luz} puntos de luz (correcto).",
        detalle=f"Los circuitos C1/C6 suman {luz} puntos de luz; el presupuesto tiene "
        f"{_qty(presupuesto, 'PL-SEN', 'PL-CON'):g} (PL-SEN + PL-CON).",
    )

    tomas = _points(circuitos, "C2", "C7", "C5", "C12")
    check(
        "tomas_16A",
        _qty(presupuesto, "TC-16") == tomas,
        correcto=f"{tomas} tomas de 16 A (correcto).",
        detalle=f"Los circuitos C2/C7 y C5/C12 suman {tomas} tomas de 16 A; "
        f"el presupuesto tiene {_qty(presupuesto, 'TC-16'):g}.",
    )

    check(
        "toma_cocina_C3",
        _qty(presupuesto, "TC-25") >= 1,
        "Falta la toma de 25 A de cocina y horno (C3).",
        correcto="Toma de cocina y horno C3 incluida.",
    )
    c4 = _points(circuitos, "C4")
    check(
        "tomas_C4",
        _qty(presupuesto, "TC-C4") == c4,
        correcto=f"{c4} tomas C4 (correcto).",
        detalle=f"El circuito C4 tiene {c4} tomas; el presupuesto tiene {_qty(presupuesto, 'TC-C4'):g}.",
    )

    check("cie", _qty(presupuesto, "CIE") >= 1, "Falta la emisión y tramitación del CIE.", correcto="CIE incluido.")
    check(
        "toma_tierra",
        _qty(presupuesto, "TT-PICA") >= 1,
        "No se incluye toma de tierra: correcto solo si el edificio ya tiene una tierra verificada.",
        gravedad="aviso",
        correcto="Toma de tierra incluida.",
    )

    # Un jefe de obra no cobra dos veces: las unidades de obra ya incluyen mano de obra y desplazamientos.
    mo = [ln for ln in presupuesto.lineas if ln.codigo in ("MO-OF", "MO-AY")]
    sin_justificar = [ln for ln in mo if not (ln.nota or "").lower().startswith("no incluido:")]
    check(
        "mano_obra_no_duplicada",
        not sin_justificar,
        "Las unidades de obra ya incluyen la mano de obra: quita las horas de oficial/ayudante o, si son para un "
        "trabajo fuera de catálogo, pon en la nota 'No incluido: <trabajo>'.",
    )
    check(
        "desplazamiento_incluido",
        _qty(presupuesto, "DESP-COM", "DESP-KM") == 0,
        "En una obra presupuestada por unidades el desplazamiento ya está incluido: quita DESP-COM/DESP-KM.",
    )

    return Revision(ok=not any(not c.ok and c.gravedad == "error" for c in checks), comprobaciones=checks)
