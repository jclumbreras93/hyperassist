"""Vectores dispersos para la parte léxica de la búsqueda híbrida.

Calculamos el TF de cada término (con hashing estable) y dejamos que Qdrant aplique
el IDF (`Modifier.IDF`), lo que equivale a un BM25 simplificado sin mantener un
índice aparte. Ayuda mucho con términos exactos: "ITC-BT-25", "C3", "30 mA", "2,5 mm²".
"""

import math
import zlib
from collections import Counter

from qdrant_client import models

from app.rag.text import tokenize


def _term_id(token: str) -> int:
    return zlib.crc32(token.encode()) & 0x7FFFFFFF


def sparse_vector(text: str) -> models.SparseVector:
    counts = Counter(_term_id(t) for t in tokenize(text))
    if not counts:
        return models.SparseVector(indices=[], values=[])
    indices = sorted(counts)
    return models.SparseVector(indices=indices, values=[1.0 + math.log(counts[i]) for i in indices])
