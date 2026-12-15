import datetime as dt

import pytest

from balance_mty import motor as M
from balance_mty import reglas_v2 as V
from balance_mty.records import Rec


def rec(dia, hora, orders=2, conn=4, earn=50.0, rain=0.0, zone="A"):
    ratio = orders / conn if conn else 0
    cat = "saturacion" if ratio > 1.8 else "sobreoferta" if ratio < 0.5 else "saludable"
    return Rec(zone=zone, date=dt.date(2024, 3, dia), hour=hora, conn=conn, orders=orders, earn=earn, rain=rain, dow=0, ratio_cat=cat,
               rain_cat="seco" if rain == 0 else ("ligera" if rain < 2.5 else "moderada"))


def mes(eventos=()):
    """30 días, 2 zonas, horas pico 12 y 13. eventos: (día, refuerzo, factor de conectados) con lluvia de 3 mm en las horas pico."""
    out = []
    for dia in range(1, 31):
        for z in ("A", "B"):
            for h in range(24):
                pico = h in (12, 13)
                out.append(rec(dia, h, orders=20 if pico else 2, conn=12 if pico else 4, earn=64.0 if pico else 50.0, zone=z))
    for dia, refuerzo, f in eventos:
        for i, r in enumerate(out):
            if r.date.day == dia and r.hour in (12, 13):
                out[i] = rec(dia, r.hour, orders=24, conn=round(12 * f), earn=r.earn * refuerzo, rain=3.0, zone=r.zone)
    return out


def test_table_ties_each_rule_to_origin_sample_and_fallback():
    datos = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (5, 1.25, 1.25)])
    train = [r for r in datos if r.date <= M.TRAIN_END]
    t = V.tabla(train, {"horaria_simple": {"tau": 0.15}})
    assert t["version"] == "reglas-v2" and t["hereda"] == "reglas-v1" and t["horas_pico"] == [12, 13]
    r2 = [x for x in t["reglas"] if x["id"] == "R2"][0]
    assert r2["muestra"]["eventos_sin_refuerzo"] == 1 and r2["muestra"]["eventos_con_refuerzo_efectivo"] == 3
    assert "revision humana" in r2["alternativa_si_faltan_datos"] and "origen" in r2
    assert len(t["filas_pago"]) == 4 and all(f["origen_pago_base"] == "referencia_historica" for f in t["filas_pago"])


def test_pay_target_is_the_median_boost_times_the_dry_reference_and_flagged_weak():
    datos = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (5, 1.25, 1.25)])
    train = [r for r in datos if r.date <= M.TRAIN_END]
    t = V.tabla(train, {"horaria_simple": {"tau": 0.15}})
    assert t["parametros"]["refuerzo_objetivo"] == pytest.approx(1.25, abs=0.01)
    fila = [f for f in t["filas_pago"] if f["zona"] == "A" and f["hora"] == 12][0]
    assert fila["pago_objetivo_mxn"] == pytest.approx(64.0 * 1.25, abs=0.2)
    assert fila["derivar_a_revision_humana"] is True and fila["motivos_revision"]


def test_without_effective_boosts_there_is_no_automatic_pay_target():
    datos = mes([(2, 0.85, 0.6), (3, 0.9, 0.7)])
    train = [r for r in datos if r.date <= M.TRAIN_END]
    t = V.tabla(train, {"horaria_simple": {"tau": 0.15}})
    assert t["parametros"]["refuerzo_objetivo"] is None
    assert all(f["pago_objetivo_mxn"] is None for f in t["filas_pago"])


def test_levels_follow_the_rain_categories():
    assert V.nivel_r2(1.0) == "alto" and V.nivel_r2(3.0) == "critico" and V.nivel_r2(0.0) is None


def test_r2_alerts_only_for_rain_in_peak_hours():
    r2 = V.regla_r2([12, 13])
    assert r2(rec(1, 12, rain=1.0)) and not r2(rec(1, 12, rain=0.2)) and not r2(rec(1, 8, rain=5.0))


def test_evaluation_compares_v1_and_v2_on_the_reserved_dates():
    datos = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (5, 1.25, 1.25), (26, 0.85, 0.6)])
    res = V.evaluar(datos)
    assert res["periodo_evaluacion"] == ["2024-03-24", "2024-03-30"]
    v = res["variantes"]
    assert set(v) >= {"v1: regla horaria simple", "v1: motor con lluvia conocida", "v2: R2 lluvia en hora pico", "v1: motor o v2 R2"}
    r2 = v["v2: R2 lluvia en hora pico"]["global"]
    assert r2["aciertos"] > 0 and r2["falsas_alarmas"] == 0 and v["v2: R2 lluvia en hora pico"]["en_seco"]["alertas"] == 0
