"""Protecciones para exponer la demo en internet sin arriesgar la cuenta del proveedor de IA.

Los usuarios de demostración son públicos (están en el repositorio), así que cualquiera podría
usar la API. Tres frenos, todos configurables por variables de entorno:

- Límite de peticiones por IP y minuto en los endpoints que llaman al modelo.
- Tope de gasto diario en USD, calculado con el coste real registrado en `llm_requests`.
- Modo demo pública: desactiva los endpoints de administración que borran o reindexan datos.
"""

import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from app import db

BLOQUEADOS_EN_DEMO = ("/admin/purgar", "/admin/ingest")


class RateLimiter:
    """Ventana deslizante de 60 s por clave (IP). En memoria: suficiente para una única instancia."""

    def __init__(self, por_minuto: int):
        self.por_minuto = por_minuto
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def permitir(self, clave: str, ahora: float | None = None) -> bool:
        if self.por_minuto <= 0:
            return True
        ahora = time.monotonic() if ahora is None else ahora
        hits = self._hits[clave]
        while hits and ahora - hits[0] >= 60:
            hits.popleft()
        if len(hits) >= self.por_minuto:
            return False
        hits.append(ahora)
        return True


def gasto_hoy_usd(engine: Engine) -> float:
    inicio = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with engine.connect() as conn:
        total = conn.execute(
            select(func.coalesce(func.sum(db.llm_requests.c.cost_usd), 0)).where(db.llm_requests.c.creado >= inicio)
        ).scalar_one()
    return float(total)


def ip_cliente(headers, client_host: str | None) -> str:
    """Detrás del proxy del hosting, la IP real llega en X-Forwarded-For (la primera de la lista)."""
    reenviada = headers.get("x-forwarded-for", "")
    return reenviada.split(",")[0].strip() or client_host or "desconocida"
