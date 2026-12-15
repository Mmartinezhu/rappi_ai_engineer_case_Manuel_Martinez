import datetime as dt

import pytest

from balance_mty import analisis as A
from balance_mty import ratio as R
from balance_mty.pagina import build_page, n, pct, pp
from balance_mty.records import Rec, rain_category


def rec(z="A", d=dt.date(2024, 3, 4), h=12, c=2, o=2, e=55.0, rain=0.0):
    return Rec(z, d, h, c, o, e, rain, d.weekday(), R.classify(o, c), rain_category(rain))


@pytest.mark.parametrize("mm,cat", [(0, "seco"), (0.1, "ligera"), (2.49, "ligera"), (2.5, "moderada"),
                                    (7.6, "moderada"), (7.61, "fuerte"), (10.3, "fuerte")])
def test_rain_category_boundaries(mm, cat):
    assert rain_category(mm) == cat


def week_set(rain_o, rain_c):
    """Cuatro lunes secos (ratio 1) y un lunes con lluvia moderada."""
    dry = [rec(d=dt.date(2024, 3, 4) + dt.timedelta(days=7 * i), o=2, c=2) for i in range(1, 4)]
    wet = rec(d=dt.date(2024, 3, 4), o=rain_o, c=rain_c, rain=3.0)
    return dry + [wet]


def test_matching_uses_same_zone_hour_weekday():
    recs = week_set(4, 2)
    ms, dropped = A.match_rain(recs)
    assert len(ms) == 1 and dropped == 0 and ms[0]["n0"] == 3 and ms[0]["o0"] == 2 and ms[0]["c0"] == 2
    other = recs + [rec(z="B", o=9, c=1, rain=3.0)]          # sin base seca en la zona B
    ms2, dropped2 = A.match_rain(other)
    assert dropped2 == 1 and len(ms2) == 1


def test_rain_effect_decomposition_orders_only():
    eff = A.rain_effect(week_set(4, 2))                       # pedidos x2, conectados sin cambio
    f = next(x for x in eff["filas"] if x["categoria"] == "moderada")
    assert f["cambio_pedidos"] == pytest.approx(1.0) and f["cambio_conectados"] == pytest.approx(0.0)
    assert f["parte_log_por_pedidos"] == pytest.approx(1.0)
    assert f["cambio_ratio"] == pytest.approx(1.0)
    assert f["dif_sat"] == pytest.approx(1.0)                  # ratio 2 > 1.8 -> sat lluvia 1, seco 0
    # ratio con lluvia = 2.0 -> saturación; la base seca no lo está
    eff2 = A.rain_effect(week_set(4, 2))
    assert next(x for x in eff2["filas"] if x["categoria"] == "toda lluvia")["sat_lluvia"] == 1.0


def test_bootstrap_is_deterministic():
    recs = week_set(4, 2)
    assert A.rain_effect(recs) == A.rain_effect(recs)


def test_pay_reference_and_joint_events():
    base = [rec(d=dt.date(2024, 3, 4) + dt.timedelta(days=7 * i), e=50.0, o=2, c=2) for i in range(1, 5)]
    target = rec(d=dt.date(2024, 3, 4), e=60.0, o=0, c=4)        # pago +20 % y sobreoferta
    cal = A.calibration(base + [target])
    assert cal["eventos_conjuntos"] == 1
    assert cal["niveles_referencia"] == {"zona_hora_tipo_dia": 1}
    assert cal["gasto_aprox_total"] == 0.0                        # 0 pedidos recibidos


def test_reference_falls_back_with_few_observations():
    recs = [rec(e=50.0), rec(d=dt.date(2024, 3, 5), e=52.0)]
    ref = A.pay_reference(recs)
    assert "zona" in ref["niveles"] or "zona_hora" in ref["niveles"]


def test_territorial_pools_low_support_zones():
    recs = []
    for z in ("A", "B"):
        recs += week_set(4, 2)
        recs = [Rec(z, r.date, r.hour, r.conn, r.orders, r.earn, r.rain, r.dow, r.ratio_cat, r.rain_cat) if r.zone == "A" and i >= len(recs) - 4 else r
                for i, r in enumerate(recs)]
    t = A.territorial(recs)
    assert all(z["bajo_soporte"] for z in t["zonas"])            # 1 evento < MIN_SAT_EVENTS
    assert t["agrupado_bajo_soporte"] is not None


def test_formatting_es():
    assert pct(-0.0004, 0) == "0 %" and pct(-0.14, 0) == "−14 %"
    assert n(1234.5, 1) == "1.234,5" and pct(0.1234) == "12,3 %" and pp(-0.05) == "−5,0 pp"
