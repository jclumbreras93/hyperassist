"""Normalización y tokenización en español (sin dependencias pesadas)."""

import re
import unicodedata

STOPWORDS = frozenset(
    """a al algo algun alguna algunas alguno algunos ante antes como con contra cual cuales cuando de del
    desde donde dos el ella ellas ellos en entre era es esa esas ese eso esos esta estas este esto estos
    fue ha hay la las le les lo los mas me mi mucho muy nada ni no nos o os otra otro para pero poco por
    porque que quien se ser si sin sobre su sus tambien te tiene tu un una uno unos y ya debe deben puede
    pueden cada son esta estan hace hacer""".split()
)

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)?")


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def tokenize(text: str) -> list[str]:
    """Minúsculas, sin tildes, sin stopwords. Conserva números con decimales ("2,5", "1.5")."""
    norm = strip_accents(text.lower())
    return [t.replace(",", ".") for t in _TOKEN_RE.findall(norm) if t not in STOPWORDS and len(t) > 1]
