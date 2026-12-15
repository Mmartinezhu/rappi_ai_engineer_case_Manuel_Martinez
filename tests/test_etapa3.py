import datetime as dt
import io
import json
import urllib.error

import pytest

from balance_mty import evaluar as E
from balance_mty import geo
from balance_mty import motor as M
from balance_mty import openmeteo as OM
from balance_mty import ratio as R
from balance_mty import vivo as V
from balance_mty.records import Rec, rain_category


def body(hours=("2024-03-05T00:00", "2024-03-05T01:00"), mm=(0.0, 1.2), unit="mm", tz="America/Monterrey", **kw):
    d = {"latitude": 25.69, "longitude": -100.31, "elevation": 546, "utc_offset_seconds": -21600, "timezone": tz,
         "hourly_units": {"time": "iso8601", "precipitation": unit}, "hourly": {"time": list(hours), "precipitation": list(mm)}}
    d.update(kw)
    return json.dumps(d)


class Resp:
    def __init__(self, text, date="Sun, 13 Dec 2026 20:49:52 GMT"):
        self._b, self.headers = text.encode(), {"Date": date}

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_ok(text, **kw):
    return lambda url, timeout=0: Resp(text, **kw)


# ----------------------------------------------------------------- Open-Meteo
def test_parse_ok_and_units():
    s = OM.parse_response(body(), "archivo", 25.68, -100.32)
    assert s.mm == [0.0, 1.2] and not s.parcial


@pytest.mark.parametrize("raw,msg", [("{no json", "ilegible"), (body(unit="inch"), "Unidad"), (body(tz="UTC"), "Huso"),
                                      (body(mm=(0.0, -1.0)), "negativa"), (body(hours=(), mm=()), "vac"),
                                      (json.dumps({"error": True, "reason": "x"}), "error")])
def test_parse_rejects_invalid(raw, msg):
    with pytest.raises(OM.RespuestaInvalida, match=msg):
        OM.parse_response(raw, "archivo", 0, 0)


def test_partial_series_is_flagged():
    s = OM.fetch("archivo", 25.6, -100.3, dt.date(2024, 3, 5), dt.date(2024, 3, 5), opener=opener_ok(body(mm=(0.0, None))))
    assert s.parcial and s.nulos == 1 and any("esperaban 24" in n for n in s.notas)


def test_network_failure_retries_then_raises():
    calls = []

    def boom(url, timeout=0):
        calls.append(1)
        raise urllib.error.URLError("sin red")

    with pytest.raises(OM.RedError):
        OM.fetch("pronostico", 25.6, -100.3, forecast_hours=4, retries=2, backoff=0, opener=boom)
    assert len(calls) == 3


def test_client_error_is_not_retried():
    calls = []

    def bad(url, timeout=0):
        calls.append(1)
        raise urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b""))

    with pytest.raises(OM.RedError):
        OM.fetch("pronostico", 25.6, -100.3, retries=3, backoff=0, opener=bad)
    assert len(calls) == 1


def test_expired():
    s = OM.parse_response(body(), "pronostico", 0, 0, ahora=dt.datetime(2026, 12, 13, 10, 0, tzinfo=dt.timezone.utc))
    assert OM.esta_caducada(s, 45, dt.datetime(2026, 12, 13, 11, 0, tzinfo=dt.timezone.utc))
    assert not OM.esta_caducada(s, 45, dt.datetime(2026, 12, 13, 10, 30, tzinfo=dt.timezone.utc))


def test_url_has_local_timezone_and_mm():
    u = OM.build_url("pronostico", 25.6, -100.3, forecast_hours=4)
    assert "America%2FMonterrey" in u and "precipitation_unit=mm" in u and "forecast_hours=4" in u


# ----------------------------------------------------------------- geometría
def test_truncated_wkt_is_closed_and_flagged():
    full = "POLYGON ((0 0, 4 0, 4 4, 0 4, 0 0))"
    g, meta = geo.parse_wkt("POLYGON ((0 0, 4 0, 4 4, 0 4, 0 0")      # cortado dentro del anillo
    assert meta["truncada"] is True and g.area > 0
    g2, meta2 = geo.parse_wkt(full)
    assert meta2["truncada"] is False and g2.area == 16


def test_interior_point_when_centroid_outside():
    from shapely import wkt
    c = wkt.loads("POLYGON ((0 0, 10 0, 10 10, 9 10, 9 1, 0 1, 0 0))")      # forma en L: centroide fuera
    lon, lat, how = geo.interior_point(c)
    from shapely.geometry import Point
    assert how == "punto_interior" and c.contains(Point(lon, lat))


# ----------------------------------------------------------------- motor
def rec(z="A", d=dt.date(2024, 3, 4), h=12, c=2, o=2, e=55.0, rain=0.0):
    return Rec(z, d, h, c, o, e, rain, d.weekday(), R.classify(o, c), rain_category(rain))


def train_set():
    out = []
    for i in range(20):
        d = dt.date(2024, 3, 1) + dt.timedelta(days=i)
        wet = i % 2 == 0
        out.append(rec(d=d, h=12, c=2, o=5 if wet else 2, e=60 if not wet else 50, rain=3.0 if wet else 0.0))
    return out


def test_split_reserves_final_dates():
    recs = [rec(d=dt.date(2024, 3, 23)), rec(d=dt.date(2024, 3, 24))]
    tr, te = M.split(recs)
    assert [r.date.day for r in tr] == [23] and [r.date.day for r in te] == [24]


def test_probability_smooths_toward_city_and_levels():
    m = M.fit(train_set())
    p, n, origen = m.p_zone("A", "almuerzo", "lluvia_moderada_fuerte")
    assert p > 0.9 and n == 10 and origen == "zona"
    p2, n2, o2 = m.p_zone("Z_nueva", "almuerzo", "lluvia_moderada_fuerte")      # zona sin datos: usa ciudad
    assert n2 == 0 and o2 == "zona_suavizada_con_ciudad" and p2 == pytest.approx(m.p_city("almuerzo", "lluvia_moderada_fuerte"))
    assert M.level_of(0.6, 0.2) == "critico" and M.level_of(0.2, 0.2) == "alto" and M.level_of(0.12, 0.2) == "moderado" and M.level_of(0.01, 0.2) == "bajo"


def test_pay_target_uses_comparable_unsaturated_hours_and_flags_weak_evidence():
    m = M.fit(train_set())
    tgt, ref, n, motivos = M.pay_target(m, "A", "almuerzo", "lluvia_moderada_fuerte", base=40.0)
    # sin horas no saturadas comparables en lluvia no hay pago: revisión humana
    assert tgt is None and "sin horas" in " ".join(motivos)
    tgt2, ref2, n2, mot2 = M.pay_target(m, "A", "almuerzo", "seco", base=40.0)
    assert tgt2 == 60.0 and n2 == 10


def test_base_pay_prefers_current_entry():
    m = M.fit(train_set())
    assert M.base_pay_for(m, "A", 12, "entre_semana", vigente=70.0) == (70.0, "entrada_vigente")
    v, src = M.base_pay_for(m, "A", 12, "entre_semana")
    assert src in ("referencia_historica", "sin_dato")


def test_rules_table_is_versioned_and_hashed():
    m = M.fit(train_set())
    a = M.rules_table(m, 0.2, ["A"], {})
    b = M.rules_table(m, 0.2, ["A"], {})
    assert a["version"] == M.VERSION and a["huella"] == b["huella"] and len(a["filas"]) == 9
    assert all("alternativa_si_faltan_datos" in f for f in a["filas"])


def test_selection_never_sees_reserved_days():
    recs = train_set() + [rec(d=dt.date(2024, 3, 25), h=12, c=1, o=9, e=99)]
    tr, te = M.split(recs)
    assert all(r.date <= M.TRAIN_END for r in tr) and len(te) == 1
    assert E.select_tau(tr)["motor"]["dias_cv"] == len({r.date for r in tr})


# ----------------------------------------------------------------- en vivo
POINTS = {"A": {"lat": 25.6, "lon": -100.3}}


def live(fetcher, now=dt.datetime(2026, 12, 13, 11, 20), **kw):
    m = M.fit(train_set())
    return V.run_live(m, 0.2, 0.2, POINTS, {}, now, fetcher=fetcher, horizons=(1,), **kw)


def _mk(hours, mm, date=None, ahora=None, srv=dt.datetime(2026, 12, 13, 17, 20, tzinfo=dt.timezone.utc), recibida=None):
    """Respuesta simulada: cabecera Date del servidor = srv; reloj local al recibirla = recibida (por defecto srv)."""
    s = OM.parse_response(body(hours=hours, mm=mm), "pronostico", 25.6, -100.3, ahora=recibida or srv)
    s.servidor_utc = srv.isoformat()
    return s


def serie(hours, mm, **kw):
    return lambda fuente, lat, lon, **k: _mk(hours, mm, **kw)


def test_live_ok_with_forecast():
    r = live(serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0]), now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert len(r["alertas"]) == 1 and r["alertas"][0]["fuente_lluvia"] == "open-meteo-pronostico"
    # decisión a las 11:20; objetivo 12:00 = 40 min disponibles; con 90 min supuestos el margen real es -50
    assert r["alertas"][0]["grupo_lluvia"] == "lluvia_moderada_fuerte" and r["alertas"][0]["minutos_disponibles"] == 40 and r["alertas"][0]["margen_min"] == -50


def test_live_network_failure_degrades_to_hourly_fallback_with_review():
    def down(*a, **k):
        raise OM.RedError("sin red")
    r = live(down)
    assert r["incidencias"] and all(x["revision_humana"] and x["fuente_lluvia"] == "respaldo-horario" for x in r["alertas"])
    assert all(x["pago_objetivo"] is None for x in r["alertas"])


def test_live_partial_series_uses_fallback_for_missing_hour():
    r = live(serie(["2026-12-13T11:00"], [0.0]), now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert any("sin dato" in i["incidencia"] for i in r["incidencias"])


def test_live_expired_forecast_is_discarded():
    r = live(serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0]), now_utc=dt.datetime(2026, 12, 13, 19, 0, tzinfo=dt.timezone.utc))
    assert any("caducado" in i["incidencia"] for i in r["incidencias"])
    assert all(x["fuente_lluvia"] == "respaldo-horario" for x in r["alertas"])


def test_live_detects_skewed_local_clock():
    # el reloj local marca 22:20 UTC cuando el servidor dice 17:20: desfase de +5 h
    r = live(serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0], recibida=dt.datetime(2026, 12, 13, 22, 20, tzinfo=dt.timezone.utc)),
             now=dt.datetime(2026, 12, 13, 16, 20), now_utc=dt.datetime(2026, 12, 13, 22, 20, tzinfo=dt.timezone.utc))
    assert any("difiere" in i["incidencia"] for i in r["incidencias"])


def test_forecasts_are_stored_with_date(tmp_path):
    con = V.init_store(tmp_path / "e.sqlite")
    live(serie(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0]), store=con, now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert con.execute("select count(*), min(obtenida_utc) from pronosticos").fetchone()[0] == 2


def test_city_support_counts_distinct_hours_not_zone_hours():
    # 14 zonas x 1 hora de lluvia = 14 horas-zona, pero 1 sola hora de ciudad: no sustenta la celda
    recs = [rec(z=f"Z{i}", d=dt.date(2024, 3, 4), h=12, c=1, o=5, rain=3.0) for i in range(14)]
    m = M.fit(recs)
    assert m.city_cells[("almuerzo", "lluvia_moderada_fuerte")][0] == 14
    assert m.city_hours[("almuerzo", "lluvia_moderada_fuerte")] == 1
    assert m.p_city("almuerzo", "lluvia_moderada_fuerte") is None
    assert m.p_zone("Z0", "almuerzo", "lluvia_moderada_fuerte")[2] == "sin_estimacion"


def test_unsupported_rain_cell_falls_back_to_dry_times_lift():
    recs = []
    for i in range(12):
        d = dt.date(2024, 3, 1) + dt.timedelta(days=i)
        recs.append(rec(d=d, h=3, c=1, o=3, rain=1.0))                      # lluvia ligera en el valle: siempre saturada
        recs.append(rec(d=d, h=3, c=2, o=5 if i % 4 == 0 else 1, rain=0.0))  # valle seco: a veces saturada
        recs.append(rec(d=d, h=13, c=2, o=5 if i % 3 == 0 else 1, rain=0.0))  # almuerzo seco con saturación
    m = M.fit(recs)
    assert m.lift["lluvia_ligera"] > 1
    p, n, origen = m.p_zone("A", "almuerzo", "lluvia_ligera")               # almuerzo con lluvia no existe en los datos
    assert origen == "seco_x_factor_de_lluvia" and p is not None and p <= 0.99
    assert p > m.p_zone("A", "almuerzo", "seco")[0]


def test_margin_uses_real_minute_of_decision():
    def f(fuente, lat, lon, **k):
        return _mk(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0], srv=dt.datetime(2026, 12, 13, 17, 0, tzinfo=dt.timezone.utc))
    r = live(f, now=dt.datetime(2026, 12, 13, 11, 0), now_utc=dt.datetime(2026, 12, 13, 17, 0, tzinfo=dt.timezone.utc))
    assert r["alertas"][0]["minutos_disponibles"] == 60 and r["alertas"][0]["margen_min"] == -30


def test_single_base_hour_when_first_zone_fails_and_clock_is_skewed():
    m = M.fit(train_set())
    pts = {"A": {"lat": 25.6, "lon": -100.3}, "B": {"lat": 25.7, "lon": -100.2}}

    def f(fuente, lat, lon, **k):
        if lat == 25.6:
            raise OM.RedError("sin red")
        # reloj local 22:53 UTC al recibir; el servidor dice 17:53 UTC (11:53 en Monterrey)
        return _mk(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0], srv=dt.datetime(2026, 12, 13, 17, 53, tzinfo=dt.timezone.utc),
                   recibida=dt.datetime(2026, 12, 13, 22, 53, tzinfo=dt.timezone.utc))

    r = V.run_live(m, 0.2, 0.2, pts, {}, dt.datetime(2026, 12, 13, 16, 53), horizons=(1,), fetcher=f,
                   now_utc=dt.datetime(2026, 12, 13, 22, 53, tzinfo=dt.timezone.utc))
    hours = {a["hora"] for a in r["alertas"]}
    assert r["hora_base"] == "2026-12-13T11:00" and hours <= {12}          # ambas zonas usan la hora corregida


def test_non_numeric_precipitation_is_isolated_per_zone():
    m = M.fit(train_set())
    pts = {"A": {"lat": 25.6, "lon": -100.3}, "B": {"lat": 25.7, "lon": -100.2}}

    def f(fuente, lat, lon, **k):
        if lat == 25.6:
            return OM.parse_response(body(hours=["2026-12-13T11:00"], mm=["sin dato"]), "pronostico", lat, lon)
        return _mk(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0])

    r = V.run_live(m, 0.2, 0.2, pts, {}, dt.datetime(2026, 12, 13, 11, 20), horizons=(1,), fetcher=f,
                   now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert any(i["zona"] == "A" for i in r["incidencias"]) and any(a["zona"] == "B" for a in r["alertas"])


def test_stale_forecast_content_is_detected_even_if_just_downloaded():
    r = live(serie(["2026-12-12T08:00", "2026-12-12T09:00"], [0.0, 4.0]), now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert any("desfasado" in i["incidencia"] for i in r["incidencias"])


def test_http_400_reports_one_attempt():
    def bad(url, timeout=0):
        raise urllib.error.HTTPError(url, 400, "bad", {}, io.BytesIO(b""))
    with pytest.raises(OM.RedError, match="1 intento"):
        OM.fetch("pronostico", 25.6, -100.3, retries=3, backoff=0, opener=bad)


def test_margin_is_measured_at_the_end_of_the_queries():
    # decisión iniciada a las 11:29 y terminada a las 11:31; objetivo 13:00 (horizonte 2) -> 89 min -> margen -1
    ticks = iter([dt.datetime(2026, 12, 13, 17, 31, tzinfo=dt.timezone.utc)])

    def f(fuente, lat, lon, **k):
        return _mk(["2026-12-13T11:00", "2026-12-13T12:00", "2026-12-13T13:00"], [0.0, 0.0, 4.0],
                   srv=dt.datetime(2026, 12, 13, 17, 31, tzinfo=dt.timezone.utc))

    m = M.fit(train_set())
    r = V.run_live(m, 0.2, 0.2, {"A": {"lat": 25.6, "lon": -100.3}}, {}, dt.datetime(2026, 12, 13, 11, 29), horizons=(2,),
                   fetcher=f, reloj=lambda: next(ticks, dt.datetime(2026, 12, 13, 17, 31, tzinfo=dt.timezone.utc)),
                   now_utc=dt.datetime(2026, 12, 13, 17, 29, tzinfo=dt.timezone.utc))
    a = r["alertas"][0]
    assert a["hora"] == 13 and a["minutos_disponibles"] == 89 and a["margen_min"] == -1


@pytest.mark.parametrize("first", ["2026-12-13T10:00", "2026-12-13T12:00"])
def test_forecast_starting_one_hour_off_is_rejected(first):
    r = live(serie([first, "2026-12-13T13:00"], [0.0, 4.0]), now_utc=dt.datetime(2026, 12, 13, 17, 21, tzinfo=dt.timezone.utc))
    assert any("desfasado" in i["incidencia"] for i in r["incidencias"])


def test_cv_counts_abstentions_as_no_alert():
    tr = train_set()
    a = E.select_tau(tr, use_lift=False)["motor"]
    assert a["observaciones"] == len(tr)                  # ninguna hora se descarta del denominador


def _serie_en(hours, mm, recibida_utc, servidor_utc=None):
    s = OM.parse_response(body(hours=hours, mm=mm), "pronostico", 25.6, -100.3, ahora=recibida_utc)
    s.servidor_utc = (servidor_utc or recibida_utc).isoformat()
    return s


def test_hour_boundary_crossing_with_synchronized_clocks_is_not_a_skew():
    U = lambda h, m: dt.datetime(2026, 12, 13, h, m, tzinfo=dt.timezone.utc)
    resp = iter([_serie_en(["2026-12-13T12:00", "2026-12-13T13:00"], [0.0, 4.0], U(17, 58)),
                 _serie_en(["2026-12-13T12:00", "2026-12-13T13:00"], [0.0, 4.0], U(18, 2))])
    ticks = iter([U(18, 2)])
    m = M.fit(train_set())
    pts = {"A": {"lat": 25.6, "lon": -100.3}, "B": {"lat": 25.7, "lon": -100.2}}
    r = V.run_live(m, 0.2, 0.2, pts, {}, dt.datetime(2026, 12, 13, 11, 58), horizons=(1,),
                   fetcher=lambda *a, **k: next(resp), reloj=lambda: next(ticks, U(18, 2)), now_utc=U(17, 58))
    assert not any("difiere" in i["incidencia"] for i in r["incidencias"])
    assert r["hora_base"] == "2026-12-13T12:00" and {a["hora"] for a in r["alertas"]} == {13}


def test_age_is_checked_at_decision_time_not_at_start():
    U = lambda h, m: dt.datetime(2026, 12, 13, h, m, tzinfo=dt.timezone.utc)
    s = _serie_en(["2026-12-13T11:00", "2026-12-13T12:00"], [0.0, 4.0], U(17, 5))
    m = M.fit(train_set())
    r = V.run_live(m, 0.2, 0.2, {"A": {"lat": 25.6, "lon": -100.3}}, {}, dt.datetime(2026, 12, 13, 11, 5), horizons=(1,),
                   fetcher=lambda *a, **k: s, reloj=lambda: U(17, 55), now_utc=U(17, 5), max_edad_min=45)
    assert any("caducado" in i["incidencia"] for i in r["incidencias"])
