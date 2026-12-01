import re
from pathlib import Path

import pytest

from app.agent.budget import CodigoDesconocido, LineaIn, PresupuestoIn, calcular_presupuesto
from app.db import load_catalog

ROOT = Path(__file__).resolve().parent.parent
CATALOG = load_catalog(ROOT / "data" / "catalog" / "precios_2026.yaml")
PRICES = {i["codigo"]: i for i in CATALOG["precios"]}


def test_importes_con_descuento_e_iva():
    p = calcular_presupuesto(
        PresupuestoIn(lineas=[LineaIn(codigo="PL-SEN", cantidad=10), LineaIn(codigo="CIE", cantidad=1)],
                      descuento_pct=5, iva_pct=21),
        PRICES, descuento_max_pct=5,
    )
    assert p.subtotal == 570.00          # 10 × 42 + 150
    assert p.descuento == 28.50
    assert p.base_imponible == 541.50
    assert p.iva == 113.72               # 541,50 × 21 % = 113,715 → 113,72
    assert p.total == 655.22
    assert not p.requiere_aprobacion


def test_descuento_superior_requiere_aprobacion():
    p = calcular_presupuesto(PresupuestoIn(lineas=[LineaIn(codigo="CIE", cantidad=1)], descuento_pct=8),
                             PRICES, descuento_max_pct=5)
    assert p.requiere_aprobacion
    assert any("aprobación" in a for a in p.avisos)


def test_codigo_inexistente():
    with pytest.raises(CodigoDesconocido):
        calcular_presupuesto(PresupuestoIn(lineas=[LineaIn(codigo="INVENTADO", cantidad=1)]), PRICES, 5)


def test_iva_no_permitido():
    with pytest.raises(ValueError):
        PresupuestoIn(lineas=[LineaIn(codigo="CIE", cantidad=1)], iva_pct=4)


def test_catalogo_y_tarifa_del_rag_coinciden():
    """El catálogo (SQL) y el documento de tarifa (RAG) no pueden contradecirse."""
    tarifa = (ROOT / "data" / "docs" / "administracion" / "tarifa-precios-2026.md").read_text(encoding="utf-8")
    for item in CATALOG["precios"]:
        precio = f"{item['precio']:.2f}".replace(".", ",").removesuffix(",00")
        assert re.search(rf"{re.escape(precio)} €", tarifa), f"{item['codigo']}: {precio} € no está en la tarifa"
