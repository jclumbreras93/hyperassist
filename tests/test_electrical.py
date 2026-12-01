"""Reglas ITC-BT-25: casos que cualquier instalador comprobaría a mano."""

from app.agent.electrical import ViviendaInput, calcular_circuitos


def _codes(res):
    return [c.codigo for c in res.circuitos]


def test_piso_basico():
    res = calcular_circuitos(ViviendaInput(superficie_m2=80, puntos_luz=14, tomas_uso_general=16, tomas_bano_cocina=4))
    assert res.grado == "basica"
    assert res.iga_a == 25 and res.potencia_minima_w == 5750
    assert _codes(res) == ["C1", "C2", "C3", "C4", "C5"]
    assert res.diferenciales_minimos == 1


def test_aire_acondicionado_implica_elevada():
    res = calcular_circuitos(ViviendaInput(superficie_m2=90, puntos_luz=15, tomas_uso_general=18, tomas_bano_cocina=4,
                                           aire_acondicionado=True))
    assert res.grado == "elevada"
    assert "previsión de aire acondicionado" in res.motivos_elevada
    assert res.iga_a == 40 and res.potencia_minima_w == 9200
    assert "C9" in _codes(res)
    assert res.num_circuitos == 6 and res.diferenciales_minimos == 2


def test_secciones_y_protecciones():
    res = calcular_circuitos(ViviendaInput(superficie_m2=80, puntos_luz=10, tomas_uso_general=10, tomas_bano_cocina=3))
    by_code = {c.codigo: c for c in res.circuitos}
    assert (by_code["C1"].seccion_mm2, by_code["C1"].pia_a) == (1.5, 10)
    assert (by_code["C2"].seccion_mm2, by_code["C2"].pia_a) == (2.5, 16)
    assert (by_code["C3"].seccion_mm2, by_code["C3"].pia_a) == (6, 25)
    assert (by_code["C4"].seccion_mm2, by_code["C4"].pia_a) == (4, 20)


def test_circuitos_adicionales_por_numero_de_puntos():
    res = calcular_circuitos(ViviendaInput(superficie_m2=150, puntos_luz=45, tomas_uso_general=30, tomas_bano_cocina=9))
    codes = _codes(res)
    assert res.grado == "elevada"
    assert codes.count("C6") == 1 and codes.count("C7") == 1 and codes.count("C12") == 1
    assert all(c.puntos <= 30 for c in res.circuitos if c.codigo in ("C1", "C6"))
    assert all(c.puntos <= 20 for c in res.circuitos if c.codigo in ("C2", "C7"))
    assert all(c.puntos <= 6 for c in res.circuitos if c.codigo in ("C5", "C12"))


def test_mas_de_160_m2_obliga_c7():
    res = calcular_circuitos(ViviendaInput(superficie_m2=180, puntos_luz=25, tomas_uso_general=18, tomas_bano_cocina=5))
    assert res.grado == "elevada"
    assert "C7" in _codes(res)


def _partidas(res):
    return {p.codigo: p.cantidad for p in res.partidas_cuadro}


def test_partidas_cuadro_elevado_6_circuitos_sin_diferencial_extra():
    """Caso real detectado con Mistral: 6 circuitos → 2 diferenciales, ya incluidos en el cuadro elevado."""
    res = calcular_circuitos(ViviendaInput(superficie_m2=90, puntos_luz=15, tomas_uso_general=18, tomas_bano_cocina=5,
                                           aire_acondicionado=True))
    assert res.num_circuitos == 6 and res.diferenciales_minimos == 2
    assert _partidas(res) == {"CGP-ELE": 1, "CIR-CLIMA": 1}


def test_partidas_con_diferencial_adicional():
    res = calcular_circuitos(ViviendaInput(superficie_m2=150, puntos_luz=45, tomas_uso_general=30, tomas_bano_cocina=9,
                                           aire_acondicionado=True, secadora=True, domotica=True))
    assert res.num_circuitos == 11 and res.diferenciales_minimos == 3
    assert _partidas(res) == {"CGP-ELE": 1, "DIF-A": 1, "CIR-CLIMA": 1, "CIR-AUX": 2}
    assert any("10 PIAs" in a for a in res.avisos)


def test_partidas_basica():
    res = calcular_circuitos(ViviendaInput(superficie_m2=60, puntos_luz=10, tomas_uso_general=12, tomas_bano_cocina=4))
    assert _partidas(res) == {"CGP-BAS": 1}


def test_estimacion_exacta_sin_redondeos_de_mas():
    """Caso real con Mistral: 90 m² / 6 = 15 puntos exactos, el modelo puso 16."""
    res = calcular_circuitos(ViviendaInput(superficie_m2=90, banos=2, aire_acondicionado=True))
    assert (res.puntos_luz, res.tomas_uso_general, res.tomas_bano_cocina) == (15, 18, 5)
    assert res.puntos_luz_conmutados_sugeridos == 3
    assert len(res.estimaciones) == 3 and "90 m² / 6 = 15" in res.estimaciones[0]


def test_redondeo_hacia_arriba_cuando_no_es_exacto():
    res = calcular_circuitos(ViviendaInput(superficie_m2=91, banos=1))
    assert (res.puntos_luz, res.tomas_uso_general, res.tomas_bano_cocina) == (16, 19, 4)


def test_datos_del_cliente_no_se_estiman():
    res = calcular_circuitos(ViviendaInput(superficie_m2=90, puntos_luz=20, tomas_uso_general=25, tomas_bano_cocina=6))
    assert res.estimaciones == [] and res.puntos_luz == 20
