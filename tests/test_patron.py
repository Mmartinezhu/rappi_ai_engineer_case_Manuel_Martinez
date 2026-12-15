import datetime as dt

from balance_mty import patron as P
from balance_mty.records import Rec


def rec(dia, hora, orders=2, conn=4, earn=50.0, rain=0.0, zone="Z"):
    ratio = orders / conn if conn else 0
    cat = "saturacion" if ratio > 1.8 else "sobreoferta" if ratio < 0.5 else "saludable"
    return Rec(zone=zone, date=dt.date(2024, 3, dia), hour=hora, conn=conn, orders=orders, earn=earn, rain=rain, dow=0, ratio_cat=cat,
               rain_cat="seco" if rain == 0 else "ligera")


def mes(con_evento=()):
    """Dos zonas, 8 días: las horas 12 y 13 son pico (20 pedidos) y el resto tiene 2. Los eventos añaden lluvia y cambian pago y conectados."""
    out = []
    for dia in range(1, 9):
        for z in ("A", "B"):
            for h in range(24):
                pico = h in (12, 13)
                out.append(rec(dia, h, orders=20 if pico else 2, conn=12 if pico else 4, earn=64.0 if pico else 50.0, zone=z))
    for dia, boost, conn_mult in con_evento:
        for i, r in enumerate(out):
            if r.date.day == dia and r.hour in (12, 13):
                out[i] = rec(dia, r.hour, orders=24, conn=round(12 * conn_mult), earn=r.earn * boost, rain=3.0, zone=r.zone)
    return out


def test_peak_hours_are_derived_from_volume():
    assert P.horas_pico([r for r in mes() if r.date.day <= 5]) == [12, 13]


def test_events_separate_boosted_from_unboosted_rain():
    datos = mes([(2, 0.85, 0.6), (3, 1.2, 1.2)])
    entr = [r for r in datos if r.date.day <= 5]
    horas = P.horas_pico(entr)
    ref = P.referencia_pago(entr)
    bc, bo = P._bases_secas(entr)
    ev = P.eventos_de_lluvia(entr, horas, ref, bc, bo)
    por_dia = {e["fecha"][-2:]: e for e in ev}
    assert por_dia["02"]["con_refuerzo"] is False and por_dia["02"]["pct_saturadas"] == 100
    assert por_dia["03"]["con_refuerzo"] is True and por_dia["03"]["pct_saturadas"] == 0
    assert por_dia["03"]["refuerzo_pago"] > por_dia["02"]["refuerzo_pago"]


def test_metrics_count_hits_false_alarms_and_misses():
    datos = [rec(1, 12, orders=20, conn=4), rec(1, 13, orders=2, conn=4), rec(1, 14, orders=20, conn=4)]
    m = P._metricas(datos, lambda r: r.hour in (12, 13))
    assert (m["aciertos"], m["falsas_alarmas"], m["omitidos"]) == (1, 1, 1) and m["precision"] == 0.5 and m["cobertura"] == 0.5


def test_pay_target_is_marked_weak_and_for_human_review_with_few_events():
    datos = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (7, 0.85, 0.6)])
    res = P.analizar(datos, corte=dt.date(2024, 3, 6))
    assert res["pago_objetivo"]["derivar_a_revision_humana"] is True and res["pago_objetivo"]["eventos_de_soporte"] == 2
    assert res["resumen_entrenamiento"]["sin_refuerzo"]["eventos"] == 1 and res["resumen_entrenamiento"]["con_refuerzo"]["eventos"] == 2


def test_high_pay_in_off_peak_hours_is_listed_apart_from_peak_hours():
    datos = mes()
    for i, r in enumerate(datos):
        if r.date.day == 3 and r.hour in (8, 9, 10, 12):
            datos[i] = rec(3, r.hour, orders=r.orders, conn=r.conn, earn=r.earn * 1.6, zone=r.zone)
    entr = [r for r in datos if r.date.day <= 5]
    out = P._pagos_altos_en_horas_bajas(datos, P.referencia_pago(entr), P.horas_pico(entr))
    assert out == [{"fecha": "2024-03-03", "horas": [8, 9, 10, 12], "horas_pico": [12], "horas_bajas": [8, 9, 10]}]


def test_the_report_states_its_limits():
    res = P.analizar(mes([(2, 0.85, 0.6), (3, 1.2, 1.2)]), corte=dt.date(2024, 3, 6))
    assert any("no una prueba limpia" in x for x in res["limites"]) and any("no efecto causal" in x for x in res["limites"])
