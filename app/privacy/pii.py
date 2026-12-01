"""Detección y seudonimización de datos personales antes de enviarlos al LLM (RGPD, art. 5.1.c y 25).

Principio de minimización: el modelo no necesita saber que el cliente se llama "Juan Pérez" ni su
DNI para calcular los circuitos de su vivienda. Antes de cada llamada se sustituyen los datos
personales por marcadores ([DNI_1], [TELEFONO_1]...), y se restauran en la respuesta al usuario
autorizado. La correspondencia solo vive en memoria durante la petición: no se guarda en ningún sitio.

Detector determinista (regex + validación de dígitos de control): rápido, sin coste y auditable.
No es infalible con nombres propios; por eso la política "local" (modelo en la propia máquina)
existe para los casos más sensibles.
"""

import re
from dataclasses import dataclass, field

from app.documents.validation import nif_valido


@dataclass
class PIIResult:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)  # marcador -> valor original

    @property
    def tipos(self) -> list[str]:
        return sorted({m.strip("[]").rsplit("_", 1)[0].lower() for m in self.mapping})

    @property
    def detectado(self) -> bool:
        return bool(self.mapping)


def _iban_valido(iban: str) -> bool:
    s = re.sub(r"\s", "", iban).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", s):
        return False
    num = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(num) % 97 == 1


def _luhn(number: str) -> bool:
    digits = [int(d) for d in re.sub(r"\D", "", number)][::-1]
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d * 2 > 9 else d * 2) for i, d in enumerate(digits))
    return len(digits) >= 13 and total % 10 == 0


# (tipo, patrón, validador opcional). El orden importa: lo más específico primero.
_PATTERNS: list[tuple[str, re.Pattern, object]] = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), None),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){4,7}(?:[ ]?[A-Z0-9]{1,4})?\b"), _iban_valido),
    ("TARJETA", re.compile(r"\b(?:\d[ -]?){13,19}\b"), _luhn),
    ("DNI", re.compile(r"\b(?:\d{8}|[XYZ]\d{7})[ -]?[A-Z]\b", re.I),
     lambda v: nif_valido(re.sub(r"[ -]", "", v).upper())),
    ("TELEFONO", re.compile(r"(?<![\w+])(?:(?:\+34|0034)[ ]?)?[6789](?:[ .-]?\d){8}\b"), None),
    ("DIRECCION", re.compile(
        r"\b(?:c/|calle|avda\.?|avenida|plaza|pza\.?|paseo|camino|ctra\.?|carretera|urb\.?|urbanización)\s+"
        r"[A-ZÁÉÍÓÚÑa-záéíóúñ0-9ºª.'\- ]{2,60}?,?\s*(?:n\.?º|nº|núm\.?|número|no\.?)?\s*\d{1,4}[A-Za-z]?"
        r"(?:,?\s*\d{1,2}º?\s*[A-Za-z]?)?", re.I), None),
    ("NOMBRE", re.compile(
        r"(?i:\b(?:el |la )?(?:cliente|clienta|propietari[oa]|señor|señora|sr\.|sra\.|don|doña|d\.|dña\.)"
        r"[: ]+)([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?: (?:de |del |de la )?[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){1,3})"), None),
]


def pseudonymize(text: str) -> PIIResult:
    mapping: dict[str, str] = {}
    reverse: dict[tuple[str, str], str] = {}
    counters: dict[str, int] = {}

    def token(tipo: str, value: str) -> str:
        key = (tipo, value)
        if key not in reverse:
            counters[tipo] = counters.get(tipo, 0) + 1
            marker = f"[{tipo}_{counters[tipo]}]"
            reverse[key] = marker
            mapping[marker] = value
        return reverse[key]

    for tipo, pattern, validator in _PATTERNS:
        def repl(m: re.Match, tipo=tipo, validator=validator) -> str:
            # Para NOMBRE solo se sustituye el grupo del nombre, no la palabra "cliente".
            if tipo == "NOMBRE":
                start, end = m.span(1)
                whole = m.group(0)
                rel_s, rel_e = start - m.start(), end - m.start()
                return whole[:rel_s] + token(tipo, m.group(1)) + whole[rel_e:]
            value = m.group(0)
            if validator and not validator(value):
                return value
            return token(tipo, value)

        text = pattern.sub(repl, text)
    return PIIResult(text=text, mapping=mapping)


def restore(text: str, mapping: dict[str, str]) -> str:
    for marker, value in mapping.items():
        text = text.replace(marker, value)
    return text
