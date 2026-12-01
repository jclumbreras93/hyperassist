"""Auditoría, conservación de datos y transparencia (RGPD y Reglamento de IA)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert
from sqlalchemy.engine import Engine

from app import db
from app.config import Settings

AVISO_IA = ("Respuesta generada por un sistema de IA a partir de la documentación interna. "
            "Verifica los datos críticos antes de usarlos.")


def audit(engine: Engine, *, usuario: str, rol: str, accion: str, proveedor: str, modelo: str | None,
          ubicacion: str, pii_tipos: list[str] | None = None, politica: str | None = None,
          referencia: str | None = None, resultado: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(insert(db.auditoria).values(
            creado=datetime.now(UTC), usuario=usuario, rol=rol, accion=accion, proveedor=proveedor,
            modelo=modelo, ubicacion_datos=ubicacion[:80],
            datos_personales=",".join(pii_tipos or []) or None, politica_privacidad=politica,
            referencia=(str(referencia) if referencia is not None else None), resultado=resultado,
        ))


def purge(engine: Engine, settings: Settings, ahora: datetime | None = None) -> dict:
    """Aplica los plazos de conservación (RGPD art. 5.1.e: limitación del plazo de conservación)."""
    ahora = ahora or datetime.now(UTC)
    with engine.begin() as conn:
        metricas = conn.execute(delete(db.llm_requests).where(
            db.llm_requests.c.creado < ahora - timedelta(days=settings.retention_days_metrics))).rowcount
        auditoria = conn.execute(delete(db.auditoria).where(
            db.auditoria.c.creado < ahora - timedelta(days=settings.retention_days_audit))).rowcount
    return {"llm_requests_borradas": metricas, "auditoria_borrada": auditoria,
            "plazos_dias": {"metricas": settings.retention_days_metrics, "auditoria": settings.retention_days_audit}}


def transparency(settings: Settings, ubicacion: str) -> dict:
    """Información pública del sistema (Reglamento de IA, art. 50; RGPD, arts. 13-14)."""
    return {
        "sistema": "Hyperassist — asistente de IA interno de Instalaciones Eléctricas Tajo S.L.",
        "es_ia": True,
        "finalidades": [
            "Responder consultas sobre normativa y procedimientos internos, con cita de la fuente.",
            "Preparar BORRADORES de presupuesto que revisa un jefe de obra antes de enviarse.",
            "Extraer datos de facturas y albaranes de proveedores y conciliarlos con los pedidos.",
        ],
        "decisiones_automatizadas": "Ninguna con efectos jurídicos sobre personas: presupuestos y facturas "
                                    "bloqueadas siempre pasan por revisión humana.",
        "clasificacion_reglamento_ia": "Riesgo limitado (no figura en los usos de alto riesgo del anexo III). "
                                       "Aplican las obligaciones de transparencia del artículo 50.",
        "proveedor_modelo": settings.llm_provider,
        "modelos": {"principal": settings.chat_model, "consultas_simples": settings.small_model or None,
                    "embeddings": settings.embedding_model},
        "ubicacion_tratamiento": ubicacion,
        "datos_personales": {
            "politica": settings.pii_policy,
            "detalle": "Antes de enviar texto al modelo se detectan DNI/NIE, teléfonos, emails, IBAN, tarjetas, "
                       "direcciones y nombres, y se sustituyen por marcadores. Los valores no se guardan.",
        },
        "conservacion": {"metricas_dias": settings.retention_days_metrics,
                         "auditoria_dias": settings.retention_days_audit,
                         "cache_respuestas_horas": settings.cache_ttl_hours},
        "limitaciones": [
            "Puede equivocarse: las respuestas incluyen las fuentes para poder verificarlas.",
            "Solo conoce la documentación indexada; no sustituye al texto oficial del REBT.",
        ],
        "contacto_privacidad": settings.responsable_contacto,
    }
