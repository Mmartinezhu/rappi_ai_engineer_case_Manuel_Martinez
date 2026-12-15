import datetime as dt

from balance_mty import patron as P
from balance_mty import vecinos as V
from test_patron import rec


def mundo(conn_a, conn_b, orders_b=2):
    """Tres días secos de referencia (1 a 3) y un día 4 en la hora 12: A ajusta, B es su vecina, C no tiene vecinas."""
    out = []
    for dia in (1, 2, 3):
        for z in "ABC":
            out.append(rec(dia, 12, orders=8, conn=8, zone=z))
    out.append(rec(4, 12, orders=8, conn=conn_a, zone="A"))
    out.append(rec(4, 12, orders=orders_b, conn=conn_b, zone="B"))
    out.append(rec(4, 12, orders=8, conn=8, zone="C"))
    return out


def correr(datos, vecinas=("B",)):
    entr = [r for r in datos if r.date.day <= 3]
    bc, bs = V.referencias(entr)
    return V.vigilar(datos, "A", dt.date(2024, 3, 4), [12], list(vecinas), bc, bs)


def test_displacement_is_flagged_when_the_neighbour_loses_connected_and_saturates():
    r = correr(mundo(conn_a=12, conn_b=4, orders_b=20))                    # A gana 50 %, B cae 50 % y se satura
    assert r["veredicto"] == V.TRASLADO and r["vecinas"][0]["veredicto"] == V.TRASLADO and r["vecinas"][0]["subida_saturacion"] == 1.0


def test_no_displacement_when_the_neighbour_also_gains_connected():
    r = correr(mundo(conn_a=12, conn_b=12))
    assert r["veredicto"] == V.SIN_TRASLADO and r["vecinas"][0]["conectados_vs_seco"] > 0


def test_a_neighbour_that_drops_without_saturating_is_not_flagged():
    assert correr(mundo(conn_a=12, conn_b=4, orders_b=2))["veredicto"] == V.SIN_TRASLADO


def test_nothing_to_compare_if_the_zone_did_not_gain_or_has_no_neighbours():
    assert correr(mundo(conn_a=8, conn_b=4, orders_b=20))["veredicto"] == V.SIN_COMPARACION
    assert correr(mundo(conn_a=12, conn_b=4, orders_b=20), vecinas=())["veredicto"] == V.SIN_COMPARACION


def test_neighbour_without_reference_is_not_compared():
    datos = mundo(conn_a=12, conn_b=4, orders_b=20) + [rec(4, 12, orders=2, conn=4, zone="D")]
    r = correr(datos, vecinas=("D",))
    assert r["vecinas"][0]["veredicto"] == V.SIN_COMPARACION


def test_summary_counts_verdicts_and_states_its_limits():
    datos = []
    for dia in range(1, 24):
        for z in "AB":
            for h in range(24):
                pico = h in (12, 13)
                datos.append(rec(dia, h, orders=20 if pico else 2, conn=12 if pico else 4, earn=64.0 if pico else 50.0, zone=z))
    for z in "AB":                                         # evento reservado: lluvia con refuerzo en ambas zonas a la vez
        for h in range(24):
            pico = h in (12, 13)
            datos.append(rec(26, h, orders=24 if pico else 2, conn=14 if pico else 4, earn=80.0 if pico else 50.0, rain=3.0 if pico else 0.0, zone=z))
    res = V.analizar(datos, {"A": ["B"], "B": ["A"]}, corte=dt.date(2024, 3, 24))
    assert res["eventos"] and res["pares_en_que_la_vecina_tambien_gano"] == res["pares_zona_vecina_comparados"] > 0
    assert V.TRASLADO not in res["resumen"] and any("no establece causalidad" in x for x in res["limites"])
