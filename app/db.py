"""Base de datos relacional: catálogo de precios y registro de presupuestos.

SQLite por defecto (cero configuración) y PostgreSQL en Docker/producción, con el mismo
código gracias a SQLAlchemy Core. Las consultas son siempre parametrizadas: el LLM nunca
escribe SQL, solo elige herramientas con argumentos validados.
"""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import yaml
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    delete,
    insert,
    or_,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

metadata = MetaData()

precios = Table(
    "precios",
    metadata,
    Column("codigo", String(20), primary_key=True),
    Column("categoria", String(30), nullable=False, index=True),
    Column("descripcion", String(200), nullable=False),
    Column("unidad", String(20), nullable=False),
    Column("precio", Numeric(10, 2), nullable=False),
    Column("vigencia", String(10), nullable=False),
)

presupuestos = Table(
    "presupuestos",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("creado", DateTime(timezone=True), nullable=False),
    Column("usuario", String(100), nullable=False),
    Column("rol", String(30), nullable=False),
    Column("solicitud", String(4000), nullable=False),
    Column("total", Numeric(12, 2), nullable=False),
    Column("requiere_aprobacion", Integer, nullable=False),
    Column("detalle", JSON, nullable=False),
)


def build_engine(url: str) -> Engine:
    if url.startswith("sqlite") and ":memory:" in url:
        # Una única conexión compartida para que la BD en memoria sobreviva entre peticiones.
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


def load_catalog(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def init_db(engine: Engine, catalog: dict) -> int:
    """Crea las tablas y sincroniza el catálogo de precios (idempotente)."""
    metadata.create_all(engine)
    rows = [
        {**item, "precio": Decimal(str(item["precio"])), "vigencia": str(catalog["vigencia"])}
        for item in catalog["precios"]
    ]
    with engine.begin() as conn:
        conn.execute(delete(precios))
        conn.execute(insert(precios), rows)
    return len(rows)


def search_prices(engine: Engine, texto: str | None = None, categoria: str | None = None) -> list[dict]:
    query = select(precios).order_by(precios.c.categoria, precios.c.codigo)
    if categoria:
        query = query.where(precios.c.categoria == categoria)
    if texto:
        like = f"%{texto.lower()}%"
        query = query.where(or_(precios.c.descripcion.ilike(like), precios.c.codigo.ilike(like)))
    with engine.connect() as conn:
        return [_row(r) for r in conn.execute(query).mappings()]


def prices_by_code(engine: Engine, codigos: list[str]) -> dict[str, dict]:
    with engine.connect() as conn:
        result = conn.execute(select(precios).where(precios.c.codigo.in_(codigos))).mappings()
        return {r["codigo"]: _row(r) for r in result}


def save_budget(engine: Engine, usuario: str, rol: str, solicitud: str, detalle: dict) -> int:
    with engine.begin() as conn:
        result = conn.execute(
            insert(presupuestos).values(
                creado=datetime.now(UTC),
                usuario=usuario,
                rol=rol,
                solicitud=solicitud[:4000],
                total=Decimal(str(detalle["total"])),
                requiere_aprobacion=int(detalle["requiere_aprobacion"]),
                detalle=json.loads(json.dumps(detalle, default=str)),
            )
        )
        return int(result.inserted_primary_key[0])


def _row(r) -> dict:
    return {
        "codigo": r["codigo"],
        "categoria": r["categoria"],
        "descripcion": r["descripcion"],
        "unidad": r["unidad"],
        "precio": float(r["precio"]),
    }
