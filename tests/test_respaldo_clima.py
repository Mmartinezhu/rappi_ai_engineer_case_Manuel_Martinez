import datetime as dt
import json
from pathlib import Path

import pytest

from balance_mty import entrega as EN
from balance_mty import metno as MN
from balance_mty import motor as M
from balance_mty import openmeteo as OM
from balance_mty import vivo as V
from test_etapa3 import body, train_set

U = lambda h, m=0: dt.datetime(2026, 12, 13, h, m, tzinfo=dt.timezone.utc)          # noqa: E731
XLSX = Path("C:/Users/User/Downloads/rappi_delivery_case_data.xlsx")


def met(inicios_utc, mm, unidad="mm"):
    ts = [{"time": t, "data": {"next_1_hours": {"summary": {}, "details": {"precipitation_amount": v}}}} for t, v in zip(inicios_utc, mm)]
    return json.dumps({"geometry": {"coordinates": [-100.31, 25.69, 540]},
                       "properties": {"meta": {"units": {"precipitation_amount": unidad}}, "timeseries": ts}})


def test_met_norway_labels_each_hour_like_open_meteo_in_monterrey_time():
    # el bloque de 18:00 a 19:00 UTC es de 12:00 a 13:00 en Monterrey y, como en Open-Meteo, se etiqueta 13:00
    raw = met(["2026-12-13T18:00:00Z", "2026-12-13T19:00:00Z", "2026-12-13T20:00:00Z"], [0.0, 3.4, 1.0])
    s = MN.parse_response(raw, 25.6, -100.3, dt.datetime(2026, 12, 13, 12, 0), 4, ahora=U(18, 5))
    assert s.fuente == MN.FUENTE and s.horas[0] == "2026-12-13T12:00"
    assert s.por_hora()["2026-12-13T13:00"] == 0.0 and s.por_hora()["2026-12-13T14:00"] == 3.4
    assert s.por_hora()["2026-12-13T12:00"] is None and not s.parcial          # la hora base ya pasó y no es horizonte


def test_met_norway_rejects_other_units_and_series_that_do_not_cover_the_hours():
    with pytest.raises(OM.RespuestaInvalida):
        MN.parse_response(met(["2026-12-13T18:00:00Z"], [1.0], unidad="in"), 25.6, -100.3, dt.datetime(2026, 12, 13, 12), 4)
    with pytest.raises(OM.RespuestaInvalida):
        MN.parse_response(met(["2026-12-20T18:00:00Z"], [1.0]), 25.6, -100.3, dt.datetime(2026, 12, 13, 12), 4)
    with pytest.raises(OM.RespuestaInvalida):
        MN.parse_response("<html>", 25.6, -100.3, dt.datetime(2026, 12, 13, 12), 4)


def test_the_chain_uses_met_norway_only_when_open_meteo_fails_and_reports_both_failures():
    def cae(*a, **k):
        raise OM.RedError("sin red")
    llamadas = []
    respaldo = lambda lat, lon, horas, base, ahora=None: llamadas.append(base) or MN.parse_response(          # noqa: E731
        met(["2026-12-13T18:00:00Z"], [2.0]), lat, lon, base, horas, ahora)
    s = MN.con_respaldo(cae, respaldo)("pronostico", 25.6, -100.3, forecast_hours=2, past_hours=0, ahora=U(18, 5))
    assert llamadas == [dt.datetime(2026, 12, 13, 12, 0)] and "Open-Meteo falló" in s.notas[0]
    ok = MN.con_respaldo(lambda *a, **k: "open-meteo", respaldo)("pronostico", 25.6, -100.3, forecast_hours=2, past_hours=0)
    assert ok == "open-meteo" and len(llamadas) == 1

    def cae_met(*a, **k):
        raise OM.RespuestaInvalida("unidad")
    with pytest.raises(OM.ClimaError, match="Open-Meteo: .*MET Norway: "):
        MN.con_respaldo(cae, cae_met)("pronostico", 25.6, -100.3, forecast_hours=2, past_hours=0, ahora=U(18, 5))


def test_the_live_engine_alerts_with_met_norway_rain_and_keeps_the_source_identifiable():
    def cae(*a, **k):
        raise OM.RedError("sin red")

    def respaldo(lat, lon, horas, base, ahora=None):
        s = MN.parse_response(met(["2026-12-13T18:00:00Z", "2026-12-13T19:00:00Z"], [3.0, 3.0]), lat, lon, base, horas, ahora)
        s.servidor_utc = U(18, 5).isoformat()
        return s
    r = V.run_live(M.fit(train_set()), 0.2, 0.2, {"A": {"lat": 25.6, "lon": -100.3}}, {}, dt.datetime(2026, 12, 13, 12, 5),
                   horizons=(1,), fetcher=MN.con_respaldo(cae, respaldo), now_utc=U(18, 5))
    assert r["desfase_reloj_s"] == 0 and r["alertas"][0]["fuente_lluvia"] == "met-norway-pronostico"
    assert any("MET Norway" in i["incidencia"] for i in r["incidencias"])


def test_the_live_engine_falls_back_to_the_schedule_rule_when_every_provider_fails():
    def cae(*a, **k):
        raise OM.ClimaError("Open-Meteo: sin red; MET Norway: sin red")
    r = V.run_live(M.fit(train_set()), 0.2, 0.2, {"A": {"lat": 25.6, "lon": -100.3}}, {}, dt.datetime(2026, 12, 13, 11, 5),
                   horizons=(1,), fetcher=cae, now_utc=U(17, 5))
    assert r["desfase_reloj_s"] is None and r["alertas"][0]["fuente_lluvia"] == "respaldo-horario"


def test_the_telegram_clock_is_read_from_the_date_header():
    class R:
        headers = {"Date": "Sun, 13 Dec 2026 18:00:30 GMT"}

        def read(self):
            return b""

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    assert EN.reloj_por_telegram(lambda: U(18), opener=lambda url, timeout: R()) == dt.timedelta(seconds=30)

    def cae(url, timeout):
        raise OSError("sin red")
    assert EN.reloj_por_telegram(lambda: U(18), opener=cae) is None


@pytest.mark.skipif(not XLSX.exists(), reason="requiere el Excel del caso")
@pytest.mark.parametrize("correccion, codigo", [(dt.timedelta(seconds=1), 0), (None, 3), (dt.timedelta(minutes=5), 3)])
def test_a_live_cycle_without_any_forecast_runs_on_the_schedule_rule_only_with_a_verified_clock(tmp_path, correccion, codigo):
    def cae(*a, **k):
        raise OM.ClimaError("Open-Meteo: sin red; MET Norway: sin red")
    a = EN.parser().parse_args(["--xlsx", str(XLSX), "--db", str(tmp_path / "m.sqlite")])
    c, res = EN.ejecutar(a, fetcher=cae, medir_reloj=lambda reloj: correccion)
    assert c == codigo
    if codigo == 0:
        assert any("sin pronóstico" in i["incidencia"] for i in res["incidencias"]) and not res["telegram_activado"]
        assert (tmp_path / "pronosticos.sqlite").exists()
