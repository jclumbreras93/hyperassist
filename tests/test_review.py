from app.agent.budget import LineaIn, PresupuestoIn, calcular_presupuesto
from app.agent.electrical import ViviendaInput, calcular_circuitos
from app.agent.review import revisar
from tests.test_budget import PRICES

CIRC = calcular_circuitos(ViviendaInput(superficie_m2=90, puntos_luz=15, tomas_uso_general=18, tomas_bano_cocina=5,
                                        aire_acondicionado=True))
OK = [("PL-SEN", 12), ("PL-CON", 3), ("TC-16", 23), ("TC-25", 1), ("TC-C4", 3), ("CGP-ELE", 1), ("CIR-CLIMA", 1),
      ("TT-PICA", 1), ("CIE", 1)]


def _rev(lines):
    p = calcular_presupuesto(PresupuestoIn(lineas=[LineaIn(codigo=c, cantidad=q) for c, q in lines]), PRICES, 5)
    return revisar(p, CIRC)


def test_presupuesto_correcto_pasa_la_revision():
    assert _rev(OK).ok


def test_diferencial_de_mas_es_error():
    rev = _rev(OK + [("DIF-A", 1)])
    assert not rev.ok
    assert any("DIF-A" in c.detalle and "no son circuitos" in c.detalle for c in rev.errores)


def test_cuadro_basico_en_vivienda_elevada_es_error():
    lines = [(c, q) for c, q in OK if c != "CGP-ELE"] + [("CGP-BAS", 1)]
    assert {c.regla for c in _rev(lines).errores} >= {"partida_CGP-BAS", "partida_CGP-ELE"}


def test_falta_circuito_de_aire_y_cie():
    lines = [(c, q) for c, q in OK if c not in ("CIR-CLIMA", "CIE")]
    assert {c.regla for c in _rev(lines).errores} >= {"partida_CIR-CLIMA", "cie"}


def test_puntos_que_no_cuadran_con_los_circuitos():
    lines = [(c, 10 if c == "TC-16" else q) for c, q in OK]
    assert "tomas_16A" in {c.regla for c in _rev(lines).errores}


def test_sin_toma_de_tierra_es_solo_aviso():
    rev = _rev([(c, q) for c, q in OK if c != "TT-PICA"])
    assert rev.ok
    assert any(c.regla == "toma_tierra" and not c.ok for c in rev.comprobaciones)


def test_mano_de_obra_y_desplazamiento_duplicados_son_error():
    """Caso real con Mistral: añadió 20 h de oficial, 15 h de ayudante y desplazamiento a una obra por unidades."""
    rev = _rev(OK + [("MO-OF", 20), ("MO-AY", 15), ("DESP-COM", 1)])
    assert {c.regla for c in rev.errores} == {"mano_obra_no_duplicada", "desplazamiento_incluido"}


def test_horas_justificadas_fuera_de_catalogo_se_permiten():
    p = calcular_presupuesto(PresupuestoIn(lineas=[LineaIn(codigo=c, cantidad=q) for c, q in OK]
                                           + [LineaIn(codigo="MO-OF", cantidad=3,
                                                      nota="No incluido: montaje de luminarias del cliente")]),
                             PRICES, 5)
    assert revisar(p, CIRC).ok


def test_mensajes_de_comprobaciones_correctas_no_dicen_falta():
    rev = _rev(OK)
    assert not any("Falta" in c.detalle for c in rev.comprobaciones if c.ok)
