import datetime as dt
import json

import pytest

from balance_mty import entrega as EN
from balance_mty import memoria as MEM
from balance_mty import motor as M
from balance_mty import reglas_v2 as R
from balance_mty import telegram as T
from balance_mty import vivo_v2 as W
from test_reglas_v2 import mes

TZ = EN.TZ_MTY


@pytest.fixture(scope="module")
def datos():
    d = mes([(2, 0.85, 0.6), (3, 1.2, 1.2), (4, 1.3, 1.3), (5, 1.25, 1.25)])
    return [r for r in d if r.date <= M.TRAIN_END]


@pytest.fixture(scope="module")
def tabla(datos):
    return R.tabla(datos, {"horaria_simple": {"tau": 0.15}})


def _contexto(datos):
    return datos, sorted({r.zone for r in datos}), W.crear_antecedente_r2(datos)


def L(h, m=0, dia=28):
    return dt.datetime(2024, 3, dia, h, m, tzinfo=TZ)


def test_the_example_alert_targets_the_next_peak_hour_with_room_to_act(tabla):
    ahora = dt.datetime(2024, 3, 28, 9, 0)                                              # local naive
    a = EN.alerta_de_ejemplo(tabla, "A", {}, ahora, 5.0)
    inicio = dt.datetime.fromisoformat(a["hora_accion"])
    assert inicio >= ahora + dt.timedelta(minutes=20) and a["regla"] == "reglas-v2:R2" and a["fuente_lluvia"].startswith("ejemplo")
    assert a["hora"] in tabla["horas_pico"]
    tarde = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 23, 0), 5.0)          # sin hora pico hoy: pasa al día siguiente
    assert tarde["fecha"] == "2024-03-29"


def test_the_example_rejects_a_rain_that_does_not_trigger_r2(tabla):
    with pytest.raises(ValueError):
        EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 0.1)


def test_one_cycle_registers_the_alert_and_sends_it_once_with_its_reference(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    enviados = []
    res = EN.entregar(mem, [a], L(9).astimezone(dt.timezone.utc), train, catalogo, ant, None,
                      lambda t: enviados.append(t) or {"estado": "enviado", "message_id": 7}, MEM.fijo(L(9).astimezone(dt.timezone.utc)))
    assert res["ciclo"]["enviadas"] == 1 and len(enviados) == 1 and enviados[0].endswith("[ref. 1]")
    assert res["registradas"][0]["tipo"] == "nueva" and res["pendientes"] == [] and res["casos_para_revision"] == []


def test_a_rerun_retries_a_failed_delivery_without_a_duplicate_alert(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    t0 = L(9).astimezone(dt.timezone.utc)

    def falla(_):
        raise T.TelegramError("simulación de rechazo de red", incierto=False)
    r1 = EN.entregar(mem, [a], t0, train, catalogo, ant, None, falla, MEM.fijo(t0))
    assert r1["ciclo"]["rechazadas"] == 1 and len(r1["pendientes"]) == 1
    t1 = t0 + dt.timedelta(minutes=6)                                                    # pasado el primer retroceso
    enviados = []
    r2 = EN.entregar(mem, [a], t1, train, catalogo, ant, None, lambda t: enviados.append(t) or {"estado": "enviado", "message_id": 9}, MEM.fijo(t1))
    assert r2["registradas"][0]["tipo"] == "repetida" and r2["ciclo"]["enviadas"] == 1 and len(enviados) == 1 and r2["pendientes"] == []


def test_a_disabled_send_leaves_the_delivery_pending_without_consuming_attempts(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    t0 = L(9).astimezone(dt.timezone.utc)
    for k in range(4):                                                                   # cuatro ejecuciones en seco
        r = EN.entregar(mem, [a], t0 + dt.timedelta(minutes=6 * k), train, catalogo, ant, None,
                        lambda t: T.enviar(t, activado=False), MEM.fijo(t0 + dt.timedelta(minutes=6 * k)))
    f = mem.execute("SELECT estado, intentos FROM entregas").fetchone()
    assert (f["estado"], f["intentos"]) == ("pendiente", 0) and r["casos_para_revision"] == []


def test_an_alert_whose_deadline_already_passed_is_not_sent(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    tarde = dt.datetime.fromisoformat(a["hora_accion"]).replace(tzinfo=TZ).astimezone(dt.timezone.utc) + dt.timedelta(minutes=1)
    enviados = []
    res = EN.entregar(mem, [a], tarde, train, catalogo, ant, None, lambda t: enviados.append(t) or {"estado": "enviado", "message_id": 1}, MEM.fijo(tarde))
    assert enviados == [] and res["registradas"] == [] and res["sin_margen_para_actuar"] == 1          # no se registra ni ocupa el lugar de otra


def test_alerts_without_an_estimate_are_skipped(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    t0 = L(9).astimezone(dt.timezone.utc)
    res = EN.entregar(mem, [{"zona": "A", "nivel": "sin_estimacion"}, None], t0, train, catalogo, ant, None, lambda t: {"estado": "enviado", "message_id": 1}, MEM.fijo(t0))
    assert res["alertas_recibidas"] == 0 and res["registradas"] == [] and res["ciclo"]["enviadas"] == 0


def test_the_command_requires_credentials_before_touching_anything_when_activated(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    libro = tmp_path / "x.xlsx"
    libro.write_bytes(b"")
    db = tmp_path / "m.sqlite"
    assert EN.main(["--xlsx", str(libro), "--ejemplo", "--activar", "--db", str(db)]) == 2
    assert not db.exists() and "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err


def test_the_command_needs_the_workbook(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("BALANCE_XLSX_PATH", raising=False)
    assert EN.main(["--ejemplo", "--db", str(tmp_path / "m.sqlite")]) == 2
    assert "Falta el Excel" in capsys.readouterr().err


def test_alerts_that_arrive_without_time_to_act_are_reported_but_not_registered(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    t0 = L(9).astimezone(dt.timezone.utc)
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    tarde, bien = {**a, "margen_min": -20}, {**a, "margen_min": 15}
    enviados = []
    res = EN.entregar(mem, [tarde, bien], t0, train, catalogo, ant, None, lambda t: enviados.append(t) or {"estado": "enviado", "message_id": 1}, MEM.fijo(t0))
    assert res["sin_margen_para_actuar"] == 1 and len(res["registradas"]) == 1 and len(enviados) == 1 and res["casos_para_revision"] == []


def test_the_clock_correction_is_the_measured_offset_not_the_processing_time():
    assert EN.correccion_del_reloj({"desfase_reloj_s": 6 * 3600.0}) == -dt.timedelta(hours=6)          # equipo adelantado seis horas
    assert EN.correccion_del_reloj({"desfase_reloj_s": -180}) == dt.timedelta(minutes=3)               # equipo atrasado tres minutos
    assert EN.correccion_del_reloj({"desfase_reloj_s": 0.4}) == -dt.timedelta(seconds=0.4)             # sin umbral
    assert EN.correccion_del_reloj({"ahora_local": "2024-03-28T12:00", "desfase_reloj_s": None}) is None   # sin medición no hay hora verificada


def test_the_example_prefix_is_stored_with_the_text_so_every_retry_keeps_it(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    t0 = L(9).astimezone(dt.timezone.utc)
    EN.entregar(mem, [a], t0, train, catalogo, ant, None, lambda t: {"estado": "desactivado"}, MEM.fijo(t0), prefijo=EN.PREFIJO_EJEMPLO)       # ejecución en seco
    enviados = []
    t1 = t0 + dt.timedelta(minutes=6)
    EN.entregar(mem, [], t1, train, catalogo, ant, None, lambda t: enviados.append(t) or {"estado": "enviado", "message_id": 3}, MEM.fijo(t1))      # luego una ejecución sin ejemplo
    assert len(enviados) == 1 and enviados[0].startswith(EN.PREFIJO_EJEMPLO) and "[ref. 1]" in enviados[0]
    assert mem.execute("SELECT texto FROM entregas").fetchone()[0].startswith(EN.PREFIJO_EJEMPLO)


def test_the_printed_texts_are_the_stored_texts_with_their_prefix(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    t0 = L(9).astimezone(dt.timezone.utc)
    res = EN.entregar(mem, [a], t0, train, catalogo, ant, None, lambda t: {"estado": "desactivado"}, MEM.fijo(t0), prefijo=EN.PREFIJO_EJEMPLO)
    assert res["textos"] == [mem.execute("SELECT texto FROM entregas").fetchone()[0]] and res["textos"][0].startswith(EN.PREFIJO_EJEMPLO)


def test_each_zone_gets_only_its_most_urgent_instruction_per_cycle(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    a = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 1.0)          # 12:00, nivel alto
    assert a["hora"] == 12 and a["nivel"] == "alto"
    mas_tarde = {**W.crear_extra(tabla)("A", dt.date(2024, 3, 28), 13, 9.0, "ejemplo", 90, [], None), "margen_min": 10}   # 13:00, crítico
    t0 = L(9).astimezone(dt.timezone.utc)
    enviados = []
    res = EN.entregar(mem, [mas_tarde, a], t0, train, catalogo, ant, None, lambda t: enviados.append(t) or {"estado": "enviado", "message_id": len(enviados)}, MEM.fijo(t0))
    assert [r["hora"] for r in res["registradas"]] == [12] and res["pospuestas_al_siguiente_ciclo"] == [{"zona": "A", "hora": 13, "nivel": "critico"}]
    assert len(enviados) == 1 and "12:00" in enviados[0]
    assert [r[0] for r in mem.execute("SELECT estado FROM entregas")] == ["enviada"]                # la hora más próxima no se reemplazó


def test_an_expired_alert_does_not_take_the_place_of_a_valid_one_of_its_zone(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    base = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    t0 = L(12).astimezone(dt.timezone.utc)
    vencida = {**base, "hora": 13, "hora_accion": "2024-03-28 12:00", "margen_min": 0}
    valida = {**base, "hora": 14, "hora_accion": "2024-03-28 13:00", "margen_min": 60}
    enviados = []
    res = EN.entregar(mem, [vencida, valida], t0, train, catalogo, ant, None, lambda t: enviados.append(t) or {"estado": "enviado", "message_id": 1}, MEM.fijo(t0))
    assert [r["hora"] for r in res["registradas"]] == [14] and len(enviados) == 1 and res["sin_margen_para_actuar"] == 1


def test_the_most_urgent_alert_is_chosen_by_instant_even_with_different_offsets(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    base = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 5.0)
    t0 = L(12).astimezone(dt.timezone.utc)
    pronto = {**base, "hora": 13, "hora_accion": "2024-03-28T18:20:00+00:00"}                           # 12:20 en Monterrey
    tarde = {**base, "hora": 14, "hora_accion": "2024-03-28T13:00:00-06:00"}
    res = EN.entregar(mem, [tarde, pronto], t0, train, catalogo, ant, None, lambda t: {"estado": "enviado", "message_id": 1}, MEM.fijo(t0))
    assert [r["hora"] for r in res["registradas"]] == [13] and res["pospuestas_al_siguiente_ciclo"][0]["hora"] == 14


def test_an_escalation_that_expires_while_it_is_written_does_not_replace_a_valid_instruction(tabla, datos, tmp_path):
    train, catalogo, ant = _contexto(datos)
    mem = MEM.abrir(tmp_path / "m.sqlite")
    base = EN.alerta_de_ejemplo(tabla, "A", {}, dt.datetime(2024, 3, 28, 9, 0), 1.0)
    t0 = L(12).astimezone(dt.timezone.utc)
    moderada = {**base, "nivel": "moderado", "hora": 14, "hora_accion": "2024-03-28 12:30"}
    MEM.registrar(mem, moderada, t0, texto="moderada")
    alta = {**base, "nivel": "alto", "hora": 13, "hora_accion": "2024-03-28 12:01", "margen_min": 1}
    horas = iter([t0, t0 + dt.timedelta(minutes=2)])                                    # el filtro lee las 12:00; el registro, tras redactar, las 12:02
    res = EN.entregar(mem, [alta], t0, train, catalogo, ant, None, lambda t: {"estado": "desactivado"}, lambda: next(horas, t0 + dt.timedelta(minutes=2)))
    assert res["registradas"] == [] and res["sin_margen_para_actuar"] == 1
    assert [r[0] for r in mem.execute("SELECT estado FROM entregas")] == ["pendiente"]          # la moderada sigue vigente


def test_example_alert_lists_neighbouring_zones_as_secondary(tabla):
    ahora = dt.datetime(2024, 3, 28, 9, 0)
    a = EN.alerta_de_ejemplo(tabla, "A", {"A": ["B", "C"]}, ahora, 5.0)
    assert [z["zona"] for z in a["zonas_cercanas"]] == ["B", "C"]
