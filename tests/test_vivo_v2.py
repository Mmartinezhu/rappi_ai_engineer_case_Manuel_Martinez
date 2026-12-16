import datetime as dt

import pytest

from balance_mty import motor as M
from balance_mty import reglas_v2 as R
from balance_mty import vivo as V
from balance_mty import vivo_v2 as W
from test_etapa3 import POINTS, serie, train_set
from test_reglas_v2 import mes


@pytest.fixture(scope="module")
def tabla():
    datos = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (5, 1.25, 1.25)])
    return R.tabla([r for r in datos if r.date <= M.TRAIN_END], {"horaria_simple": {"tau": 0.15}})


def v1(nivel="moderado"):
    return {"zona": "A", "fecha": "2024-03-28", "hora": 12, "nivel": nivel, "p": 0.3, "pago_objetivo": 70.0, "regla": "reglas-v1", "motivos": ["m1"]}


FECHA = dt.date(2024, 3, 28)


def test_r2_alone_emits_an_alert_with_origin_target_and_review(tabla):
    extra = W.crear_extra(tabla)
    a = extra("A", FECHA, 12, 3.0, "libro", 90, [], None)
    assert a["regla"] == "reglas-v2:R2" and a["nivel"] == "critico" and a["revision_humana"] is True
    fila = [f for f in tabla["filas_pago"] if f["zona"] == "A" and f["hora"] == 12][0]
    assert a["pago_objetivo"] == fila["pago_objetivo_mxn"] and a["pago_base"] == fila["referencia_seca_mxn"] and a["fuente_pago_base"] == "referencia_historica"
    assert a["hora_accion"] == "2024-03-28 10:30" and any("soporte débil" in m for m in a["motivos"])
    assert a["ratio_proyectado"] > a["ratio_esperado_con_refuerzo"]


def test_r2_levels_follow_rain_intensity(tabla):
    extra = W.crear_extra(tabla)
    assert extra("A", FECHA, 12, 1.0, "libro", 90, [], None)["nivel"] == "alto"
    assert extra("A", FECHA, 12, 9.0, "libro", 90, [], None)["nivel"] == "critico"


def test_r2_does_nothing_outside_peak_hours_or_below_the_rain_threshold(tabla):
    extra = W.crear_extra(tabla)
    assert extra("A", FECHA, 8, 5.0, "libro", 90, [], None) is None
    assert extra("A", FECHA, 12, 0.2, "libro", 90, [], None) is None
    assert extra("A", FECHA, 12, None, "libro", 90, [], None) is None
    assert extra("A", FECHA, 8, 5.0, "libro", 90, [], v1()) == v1()                 # una alerta v1 se conserva intacta


def test_when_v1_and_r2_coincide_there_is_one_alert_with_the_higher_level_and_both_targets(tabla):
    extra = W.crear_extra(tabla)
    a = extra("A", FECHA, 12, 3.0, "libro", 90, [], v1("moderado"))
    assert a["nivel"] == "critico" and a["pago_objetivo_v1"] == 70.0 and a["pago_objetivo"] != 70.0
    assert a["reglas_activas"] == ["reglas-v1", "reglas-v2:R2"] and a["regla"] == "reglas-v1+R2" and a["motivos"][0] == "m1" and a["revision_humana"]
    assert extra("A", FECHA, 12, 1.0, "libro", 90, [], v1("critico"))["nivel"] == "critico"          # nunca baja el nivel


def test_r2_is_withdrawn_when_the_current_pay_is_already_reinforced(tabla):
    extra = W.crear_extra(tabla)
    ref = [f for f in tabla["filas_pago"] if f["zona"] == "A" and f["hora"] == 12][0]["referencia_seca_mxn"]
    assert extra("A", FECHA, 12, 3.0, "libro", 90, [], None, pago_vigente=ref * 1.2) is None
    a = extra("A", FECHA, 12, 3.0, "libro", 90, [], None, pago_vigente=ref)
    assert a["fuente_pago_base"] == "entrada_vigente" and a["pago_base"] == round(ref, 2)


def test_zone_without_a_pay_row_keeps_the_alert_but_without_a_target(tabla):
    a = W.crear_extra(tabla)("Z", FECHA, 12, 3.0, "libro", 90, [], None)
    assert a["pago_objetivo"] is None and a["pago_base"] is None and a["revision_humana"] is True


def test_neighbours_are_listed_only_when_they_also_meet_r2():
    alertas = [{"zona": "A", "fecha": "d", "hora": 12, "reglas_activas": ["reglas-v2:R2"], "zonas_cercanas": []},
               {"zona": "B", "fecha": "d", "hora": 12, "reglas_activas": ["reglas-v2:R2"], "zonas_cercanas": []},
               {"zona": "C", "fecha": "d", "hora": 12, "reglas_activas": ["reglas-v1"], "zonas_cercanas": []}]
    W.zonas_cercanas_con_r2(alertas, {"A": ["B", "C"], "B": ["A"], "C": ["A"]})
    assert [x["zona"] for x in alertas[0]["zonas_cercanas"]] == ["B"] and [x["zona"] for x in alertas[1]["zonas_cercanas"]] == ["A"] and alertas[2]["zonas_cercanas"] == []


def test_live_run_adds_r2_and_records_the_rules_used(tabla):
    m = M.fit(train_set())
    f = serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0])
    r = W.run_live_v2(m, 0.2, 0.2, POINTS, {}, dt.datetime(2026, 12, 13, 11, 20), tabla, fetcher=f, horizons=(1,),
                      now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    a = r["alertas"][0]
    assert "reglas-v2:R2" in a["reglas_activas"] and a["horizonte_h"] == 1 and a["minutos_disponibles"] == 40
    assert r["reglas"] == {"base": "reglas-v1", "adicional": "reglas-v2", "huella_tabla_v2": tabla["huella"]}


def test_live_run_without_the_extra_rule_is_unchanged():
    m = M.fit(train_set())
    f = serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0])
    r = V.run_live(m, 0.2, 0.2, POINTS, {}, dt.datetime(2026, 12, 13, 11, 20), fetcher=f, horizons=(1,),
                   now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert "reglas_activas" not in r["alertas"][0] and r["alertas"][0]["regla"] == "reglas-v1"


def test_live_run_with_a_failed_forecast_does_not_invoke_r2(tabla):
    m = M.fit(train_set())

    def down(*a, **k):
        from balance_mty import openmeteo as OM
        raise OM.RedError("sin red")
    r = W.run_live_v2(m, 0.2, 0.2, POINTS, {}, dt.datetime(2026, 12, 13, 11, 20), tabla, fetcher=down, horizons=(1,))
    assert r["incidencias"] and all("reglas_activas" not in a or "reglas-v2:R2" not in a["reglas_activas"] for a in r["alertas"])


def test_replay_counts_the_merged_alerts_against_the_realised_saturation(tabla):
    datos = mes([(26, 0.85, 0.6)])
    dia = dt.date(2024, 3, 26)
    m = M.fit([r for r in datos if r.date <= M.TRAIN_END])
    base = V.replay(datos, m, 0.99, dia, {})
    mas = W.replay_v2(datos, m, 0.99, dia, {}, tabla)
    assert mas["aciertos"] >= base["aciertos"] and mas["omitidos"] <= base["omitidos"] and mas["falsas_alarmas"] == base["falsas_alarmas"]
    r2 = [e for e in mas["eventos"] if "reglas-v2:R2" in e.get("reglas_activas", [])]
    assert {e["hora"] for e in r2} == {12, 13} and all(e["saturada_realmente"] for e in r2)
    assert mas["reglas"]["adicional"] == "reglas-v2"


# ---------------------------------------------------------------- nivel por zona
CORTES = {"A": {"moderado": 0.2, "alto": 0.35, "critico": 0.7}, "B": {"moderado": 0.05, "alto": 0.1, "critico": 0.25}}


def test_the_same_risk_gets_a_different_level_in_each_zone():
    alerta = {**v1("alto"), "p": 0.3}
    a, b = W.ajustar_nivel(alerta, CORTES), W.ajustar_nivel({**alerta, "zona": "B"}, CORTES)
    assert (a["nivel"], b["nivel"]) == ("moderado", "critico") and a["nivel_general"] == b["nivel_general"] == "alto"
    assert alerta["nivel"] == "alto" and W.ajustar_nivel(None, CORTES) is None
    assert W.ajustar_nivel({**alerta, "nivel": "sin_estimacion"}, CORTES)["nivel"] == "sin_estimacion"


def test_the_merged_alert_keeps_the_highest_of_the_zone_level_and_the_rain_level(tabla):
    extra = W.crear_extra(tabla, CORTES)
    assert extra("A", FECHA, 12, 0.0, "libro", 90, [], v1("alto"))["nivel"] == "moderado"          # seco: solo el nivel de la zona
    assert extra("A", FECHA, 12, 1.0, "libro", 90, [], v1("alto"))["nivel"] == "alto"              # lluvia ligera en hora pico
    assert extra("B", FECHA, 12, 1.0, "libro", 90, [], {**v1("alto"), "zona": "B"})["nivel"] == "critico"


@pytest.mark.parametrize("falla", [False, True])
def test_live_alerts_carry_the_zone_level_with_and_without_forecast(tabla, monkeypatch, falla):
    from balance_mty import openmeteo as OM
    m = M.fit(train_set())
    monkeypatch.setattr(W.N, "cortes", lambda model, z, tau: {"moderado": 0.0, "alto": 1.1, "critico": 1.2})

    def down(*a, **k):
        raise OM.RedError("sin red")
    f = down if falla else serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 0.0])
    r = W.run_live_v2(m, 0.0, 0.0, POINTS, {}, dt.datetime(2026, 12, 13, 11, 20), tabla, fetcher=f, horizons=(1,),
                      now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert r["alertas"] and all(a["nivel"] == "moderado" and a["nivel_general"] != "moderado" for a in r["alertas"])


# ---------------------------------------------------------------- agente y etapa 4 con R2
from balance_mty import agente as A                                                    # noqa: E402
from balance_mty import etapa4 as E4                                                   # noqa: E402
from test_etapa4 import hechos                                                         # noqa: E402


def test_r2_alert_shows_the_suggested_pay_under_human_review_instead_of_hiding_it():
    h = hechos(revision_humana=True, pago_sugerido=True)
    t = A.plantilla(h)
    assert "Pago sugerido de $55,00 a $62,50 MXN, sujeto a revisión humana antes de las 11:30" in t and "Pago objetivo no fijado" not in t
    assert A.validar(t, h) == [] and len(t.split()) <= A.MAX_PALABRAS


def test_v1_alert_under_review_still_hides_the_target():
    h = hechos(revision_humana=True)
    t = A.plantilla(h)
    assert "Pago objetivo no fijado" in t and "$62,50" not in t and "sugerido" not in t


def test_suggested_pay_text_cannot_change_an_amount():
    h = hechos(revision_humana=True, pago_sugerido=True)
    assert A.validar(A.plantilla(h).replace("$62,50", "$99,00"), h)


def test_facts_from_an_r2_alert_enable_the_suggested_pay_wording():
    a = {"zona": "Centro", "nivel": "critico", "fecha": "2024-03-28", "hora": 19, "hora_accion": "2024-03-28 17:30", "pago_base": 68.0,
         "pago_objetivo": 83.0, "revision_humana": True, "reglas_activas": ["reglas-v2:R2"], "zonas_cercanas": []}
    assert A.hechos_desde_alerta(a, None, ["Centro"]).pago_sugerido is True
    a["reglas_activas"] = ["reglas-v1"]
    assert A.hechos_desde_alerta(a, None, ["Centro"]).pago_sugerido is False


def test_r2_antecedent_is_the_latest_saturated_hour_of_an_unreinforced_rain_event(tabla):
    datos = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (5, 1.25, 1.25)])
    train = [r for r in datos if r.date <= M.TRAIN_END]
    ant = W.crear_antecedente_r2(train)("A", dt.date(2024, 3, 28))
    assert ant["fecha"] == "2024-03-02" and ant["hora"] in (12, 13) and ant["ratio"] > 1.8 and "sin refuerzo" in ant["tipo"]
    assert W.crear_antecedente_r2(train)("A", dt.date(2024, 3, 2)) is None            # nada anterior a esa fecha
    assert W.crear_antecedente_r2(train)("Z", dt.date(2024, 3, 28)) is None


def test_output_folder_keeps_historical_results_untouched():
    assert E4.carpeta_de_salida(None, False) == "resultados/etapa4"
    assert E4.carpeta_de_salida(None, False, True) == "resultados/etapa4_v2"
    assert E4.carpeta_de_salida(None, True, True) == "out/etapa4_v2_modelo"
    assert E4.carpeta_de_salida("x", False, True) == "x"


# ---------------------------------------------------------------- décima revisión (revisión conjunta)
def test_a_v1_response_without_an_estimate_does_not_ruin_a_valid_r2_alert(tabla):
    extra = W.crear_extra(tabla)
    sin = {"zona": "A", "fecha": "2024-03-28", "hora": 12, "nivel": "sin_estimacion", "hora_accion": "", "pago_base": None, "regla": "reglas-v1"}
    a = extra("A", FECHA, 12, 3.0, "libro", 90, [], sin)
    assert a["regla"] == "reglas-v2:R2" and a["hora_accion"] == "2024-03-28 10:30" and a["pago_base"] is not None and a["nivel"] == "critico"


def test_the_current_pay_is_the_starting_amount_of_a_merged_alert(tabla):
    extra = W.crear_extra(tabla)
    ref = [f for f in tabla["filas_pago"] if f["zona"] == "A" and f["hora"] == 12][0]["referencia_seca_mxn"]
    v = dict(v1("alto"), pago_base=70.0)
    a = extra("A", FECHA, 12, 3.0, "libro", 90, [], v, pago_vigente=ref * 0.9)
    assert a["pago_base"] == round(ref * 0.9, 2) and a["fuente_pago_base"] == "entrada_vigente" and "reglas-v2:R2" in a["reglas_activas"]


def test_live_run_accepts_the_current_pay_so_r2_can_be_withdrawn_or_start_from_it(tabla):
    m = M.fit(train_set())
    f = serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0])
    ref = [x for x in tabla["filas_pago"] if x["zona"] == "A" and x["hora"] == 12][0]["referencia_seca_mxn"]
    kw = dict(fetcher=f, horizons=(1,), now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    ahora = dt.datetime(2026, 12, 13, 11, 20)
    base = W.run_live_v2(m, 0.2, 0.2, POINTS, {}, ahora, tabla, pagos_vigentes={("A", 12): ref * 0.95}, **kw)["alertas"][0]
    assert "reglas-v2:R2" in base["reglas_activas"] and base["pago_base"] == round(ref * 0.95, 2) and base["fuente_pago_base"] == "entrada_vigente"
    retirada = W.run_live_v2(m, 0.2, 0.2, POINTS, {}, ahora, tabla, pagos_vigentes={("A", 12): ref * 1.10}, **kw)["alertas"]
    assert all("reglas-v2:R2" not in a.get("reglas_activas", []) for a in retirada)


def test_when_no_neighbour_meets_r2_the_v1_neighbours_are_kept():
    a = {"zona": "A", "fecha": "2024-03-28", "hora": 12, "reglas_activas": ["reglas-v1", W.REGLA], "zonas_cercanas": [{"zona": "Z", "motivo": "v1"}]}
    W.zonas_cercanas_con_r2([a], {"A": ["B"]})
    assert a["zonas_cercanas"] == [{"zona": "Z", "motivo": "v1"}]


def test_formato_consola_sigue_el_formato_del_caso():
    from balance_mty.vivo_v2 import formato_consola
    a = {"zona": "Santiago", "hora": 19, "nivel": "alto", "lluvia_mm": 7.2, "horizonte_h": 2, "ratio_proyectado": 1.9,
         "pago_base": 55.0, "pago_objetivo": 78.0, "hora_accion": "2026-12-14 17:30", "revision_humana": False,
         "zonas_cercanas": [{"zona": "Carretera Nacional", "p": 0.2}, {"zona": "Santa Catarina", "p": 0.1}]}
    t = formato_consola(a)
    assert t.splitlines() == [
        "Zona: Santiago",
        "Precipitación esperada: 7.2 mm/h a las 19:00, dentro de 2 h",
        "Riesgo: ALTO (ratio proyectado ~1.90 según el histórico)",
        "Acción recomendada: subir earnings de 55.00 a 78.00 MXN antes de las 17:30",
        "Zonas secundarias a monitorear: Carretera Nacional, Santa Catarina"]
    a.update(pago_objetivo=50.0, revision_humana=True, lluvia_mm=None, nivel="moderado")
    t = formato_consola(a)
    assert "mantener earnings en 55.00 MXN" in t and "revisión humana" in t and "respaldo horario" in t and "MEDIO" in t
    a["margen_min"] = -50
    assert "sin margen" in formato_consola(a)
