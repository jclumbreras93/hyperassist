"""Router de modelos: preguntas sencillas a un modelo pequeño, el resto al modelo principal.

Es un router heurístico (coste 0, latencia 0, determinista y explicable). Se podría
sustituir por un clasificador con un modelo pequeño, pero para este dominio las reglas
cubren la mayoría de los casos y son fáciles de auditar. Cada respuesta indica la ruta
elegida (`meta.route`) para poder medir calidad y coste por ruta.
"""

import re
from dataclasses import dataclass

COMPLEJAS = re.compile(
    r"\b(calcula|calcular|compara|comparar|diferencia|por qué|porque|explica|justifica|ventajas|"
    r"inconvenientes|cuánto costaría|presupuesto|paso a paso|y además|recomienda|qué pasa si)\b",
    re.I,
)
MAX_PALABRAS_SIMPLE = 18


@dataclass
class Route:
    model: str
    name: str  # "simple" | "compleja" | "desactivado"
    motivo: str


def choose_model(question: str, main_model: str, small_model: str | None) -> Route:
    if not small_model:
        return Route(main_model, "desactivado", "Router desactivado: se usa siempre el modelo principal.")
    palabras = len(question.split())
    preguntas = question.count("?")
    if COMPLEJAS.search(question):
        return Route(main_model, "compleja", "Pide razonar, comparar o calcular.")
    if palabras > MAX_PALABRAS_SIMPLE or preguntas > 1:
        return Route(main_model, "compleja", f"Pregunta larga o múltiple ({palabras} palabras, {preguntas} '?').")
    return Route(small_model, "simple", "Consulta directa de un dato.")
