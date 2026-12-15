import datetime as dt

import pytest

from balance_mty import gasto as G
from test_reglas_v2 import mes
from test_patron import rec


def datos():
    base = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (5, 1.25, 1.25), (26, 0.85, 0.6)])
    for i, r in enumerate(base):                       # pago alto de tres horas bajas el día 8
        if r.date.day == 8 and r.hour in (8, 9, 10):
            base[i] = rec(8, r.hour, orders=2, conn=12, earn=r.earn * 1.6, zone=r.zone)
    return base


def test_off_peak_spend_is_pay_over_the_dry_reference_times_orders():
    res = G.analizar(datos(), corte=dt.date(2024, 3, 24))
    b = res["horas_bajas_con_pago_alto"][0]
    assert b["fecha"] == "2024-03-08" and b["horas"] == [8, 9, 10] and b["pedidos"] == 2 * 2 * 3
    assert b["gasto_sobre_referencia_mxn"] == round((50.0 * 1.6 - 50.0) * b["pedidos"])
    assert b["zonas_horas_en_sobreoferta"] == b["zonas_horas"]


def test_unreinforced_events_cost_zero_or_negative_and_have_a_cost_to_reach_the_target():
    res = G.analizar(datos(), corte=dt.date(2024, 3, 24))
    sin = [e for e in res["eventos_de_lluvia"] if not e["con_refuerzo"]]
    assert {e["fecha"][-2:] for e in sin} == {"02", "26"} and all(e["gasto_sobre_referencia_mxn"] < 0 for e in sin)
    assert all(e["costo_de_llevar_a_refuerzo_objetivo_mxn"] > 0 for e in sin)


def test_cost_per_avoided_saturation_hour_uses_the_unreinforced_baseline():
    res = G.analizar(datos(), corte=dt.date(2024, 3, 24))
    con = [e for e in res["eventos_de_lluvia"] if e["con_refuerzo"]]
    assert res["saturacion_media_sin_refuerzo"] == pytest.approx(1.0)
    for e in con:
        assert e["zonas_horas_saturadas_evitadas"] == pytest.approx(e["zonas_horas"] - e["zonas_horas_saturadas"])
        assert e["costo_por_zona_hora_evitada_mxn"] == round(e["gasto_sobre_referencia_mxn"] / e["zonas_horas_saturadas_evitadas"])


def test_reallocation_compares_the_freed_budget_with_the_cost_of_covering_unreinforced_events():
    r = G.analizar(datos(), corte=dt.date(2024, 3, 24))["reasignacion"]
    assert r["presupuesto_liberado_mxn"] > 0 and r["eventos_sin_refuerzo"] == 2
    assert r["costo_de_cubrirlos_al_objetivo_mxn"] > r["costo_de_cubrir_eventos_sin_refuerzo_al_minimo_mxn"] > 0
    assert r["alcanza_para_el_minimo"] == (r["presupuesto_liberado_mxn"] >= r["costo_de_cubrir_eventos_sin_refuerzo_al_minimo_mxn"])


def test_report_states_it_is_an_approximation():
    res = G.analizar(datos(), corte=dt.date(2024, 3, 24))
    assert any("no son pagos reales" in x for x in res["limites"]) and any("no efectos causales" in x for x in res["limites"])


def test_cost_of_covering_unreinforced_events_starts_from_the_observed_pay_not_the_reference():
    res = G.analizar(datos(), corte=dt.date(2024, 3, 24))
    sin = [e for e in res["eventos_de_lluvia"] if not e["con_refuerzo"]]
    assert all(e["gasto_sobre_referencia_mxn"] < 0 for e in sin)                      # se pagó menos que la referencia
    recs = datos()
    ref = G.P.referencia_pago([r for r in recs if r.date < dt.date(2024, 3, 24)])
    for e in sin:                                                                       # llevarlo al refuerzo cuesta más que la prima sobre la referencia
        h0, h1 = map(int, e["horas"].split("-"))
        rr = [r for r in recs if r.date == dt.date.fromisoformat(e["fecha"]) and h0 <= r.hour <= h1]
        prima = sum((res["refuerzo_objetivo"] - 1) * ref[(r.zone, r.hour)] * r.orders for r in rr)
        assert prima < e["costo_de_llevar_a_refuerzo_objetivo_mxn"]
        assert abs(e["costo_de_llevar_a_refuerzo_objetivo_mxn"] - (prima - e["gasto_sobre_referencia_mxn"])) <= 1
        assert e["costo_solo_aumentos_al_objetivo_mxn"] >= e["costo_de_llevar_a_refuerzo_objetivo_mxn"]
    assert res["reasignacion"]["costo_de_cubrirlos_al_objetivo_mxn"] == sum(e["costo_de_llevar_a_refuerzo_objetivo_mxn"] for e in sin)
