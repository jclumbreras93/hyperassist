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
    ForeignKey,
    Integer,
    LargeBinary,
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


# --- Compras y automatización documental (fase 3) ---------------------------------

proveedores = Table(
    "proveedores",
    metadata,
    Column("cif", String(9), primary_key=True),
    Column("nombre", String(200), nullable=False),
    Column("condiciones_pago_dias", Integer, nullable=False),
)

pedidos = Table(
    "pedidos",
    metadata,
    Column("numero", String(30), primary_key=True),
    Column("proveedor_cif", String(9), nullable=False, index=True),
    Column("fecha", String(10), nullable=False),
    Column("obra", String(200), nullable=False),
)

lineas_pedido = Table(
    "lineas_pedido",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("pedido", String(30), nullable=False, index=True),
    Column("referencia", String(40), nullable=False),
    Column("descripcion", String(200), nullable=False),
    Column("cantidad", Numeric(12, 3), nullable=False),
    Column("precio_unitario", Numeric(12, 4), nullable=False),
)

documentos = Table(
    "documentos",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("creado", DateTime(timezone=True), nullable=False),
    Column("usuario", String(100), nullable=False),
    Column("fichero", String(255), nullable=False),
    Column("sha256", String(64), nullable=False, index=True),
    Column("tipo", String(20), nullable=False),
    Column("proveedor_cif", String(20)),
    Column("numero", String(40)),
    Column("pedido", String(30), index=True),
    Column("total", Numeric(12, 2)),
    Column("estado", String(30), nullable=False, index=True),
    Column("vencimiento", String(10)),
    Column("datos", JSON, nullable=False),
    Column("resultado", JSON, nullable=False),
)

# El fichero original (PDF importado o PDF generado desde las fotos del escáner), aparte para que
# los listados no carguen los bytes. Se sirve tal cual en GET /documentos/{id}/original.
documentos_originales = Table(
    "documentos_originales",
    metadata,
    Column("documento_id", Integer, ForeignKey("documentos.id", ondelete="CASCADE"), primary_key=True),
    Column("fichero", String(255), nullable=False),
    Column("mime", String(50), nullable=False),
    Column("contenido", LargeBinary, nullable=False),
)

tareas = Table(
    "tareas",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("creado", DateTime(timezone=True), nullable=False),
    Column("documento_id", Integer, nullable=False, index=True),
    Column("tipo", String(30), nullable=False),
    Column("descripcion", String(2000), nullable=False),
    Column("asignado_rol", String(30), nullable=False),
    Column("estado", String(20), nullable=False, index=True),
    Column("resuelto_por", String(100)),
    Column("resolucion", String(20)),
    Column("comentario", String(1000)),
    Column("resuelto", DateTime(timezone=True)),
)


# --- LLMOps (fase 4): una fila por petición a la API que usa IA --------------------

llm_requests = Table(
    "llm_requests",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("creado", DateTime(timezone=True), nullable=False, index=True),
    Column("endpoint", String(50), nullable=False, index=True),
    Column("rol", String(30)),
    Column("model", String(60)),
    Column("prompt_version", String(60)),
    Column("ok", Integer, nullable=False),
    Column("cache_hit", Integer, nullable=False, default=0),
    Column("route", String(40)),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("cost_usd", Numeric(14, 8), nullable=False, default=0),
    Column("latency_ms", Integer, nullable=False, default=0),
    Column("sin_contexto", Integer, nullable=False, default=0),
)


# --- Auditoría (fase 5): quién usó la IA, para qué y qué datos salieron. Nunca el contenido. ---

auditoria = Table(
    "auditoria",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("creado", DateTime(timezone=True), nullable=False, index=True),
    Column("usuario", String(100), nullable=False),
    Column("rol", String(30), nullable=False),
    Column("accion", String(50), nullable=False),
    Column("proveedor", String(30), nullable=False),
    Column("modelo", String(60)),
    Column("ubicacion_datos", String(80), nullable=False),
    Column("datos_personales", String(200)),  # tipos detectados (dni, telefono...), nunca los valores
    Column("politica_privacidad", String(10)),
    Column("referencia", String(60)),  # request_id, presupuesto_id, documento_id
    Column("resultado", String(30)),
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


def seed_purchases(engine: Engine, data: dict) -> None:
    """Carga proveedores y pedidos de ejemplo (idempotente: solo si no existen)."""
    metadata.create_all(engine)
    with engine.begin() as conn:
        for p in data["proveedores"]:
            if not conn.execute(select(proveedores.c.cif).where(proveedores.c.cif == p["cif"])).first():
                conn.execute(insert(proveedores).values(**p))
        for ped in data["pedidos"]:
            if conn.execute(select(pedidos.c.numero).where(pedidos.c.numero == ped["numero"])).first():
                continue
            conn.execute(insert(pedidos).values(numero=ped["numero"], proveedor_cif=ped["proveedor_cif"],
                                                fecha=str(ped["fecha"]), obra=ped["obra"]))
            conn.execute(insert(lineas_pedido), [
                {**ln, "pedido": ped["numero"], "cantidad": Decimal(str(ln["cantidad"])),
                 "precio_unitario": Decimal(str(ln["precio_unitario"]))}
                for ln in ped["lineas"]
            ])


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
