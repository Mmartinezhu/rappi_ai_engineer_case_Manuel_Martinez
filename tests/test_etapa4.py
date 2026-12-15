import datetime as dt
import io
import json
import urllib.error

import pytest

from balance_mty import agente as A
from balance_mty import cierre as C
from balance_mty import memoria as MEM
from balance_mty import motor as M
from balance_mty import niveles as N
from balance_mty import ratio as R
from balance_mty import telegram as T
from balance_mty import vivo as V
from balance_mty.records import Rec, rain_category

U = lambda d, h, m=0: dt.datetime(2024, 3, d, h, m, tzinfo=dt.timezone.utc)


def rec(z="A", d=dt.date(2024, 3, 4), h=12, c=2, o=2, e=55.0, rain=0.0):
    return Rec(z, d, h, c, o, e, rain, d.weekday(), R.classify(o, c), rain_category(rain))


def hechos(**kw):
    base = dict(zona="Centro", nivel="alto", fecha="2024-03-28", hora=13, hora_accion="2024-03-28 11:30", pago_base=55.0,
                pago_objetivo=62.5, antecedente={"fecha": "2024-03-07", "hora": 13, "ratio": 2.1, "pago": 52.0},
                zonas_secundarias=["Santiago", "La Fe"], catalogo_zonas=["Centro", "Santiago", "La Fe", "Escobedo"])
    base.update(kw)
    return A.Hechos(**base)


def alerta(zona="Centro", nivel="alto", hora=13):
    return {"zona": zona, "fecha": "2024-03-28", "hora": hora, "nivel": nivel, "hora_accion": "2024-03-28 11:30",
            "pago_base": 55.0, "pago_objetivo": 62.5, "zonas_cercanas": [], "revision_humana": False}


# ---------------------------------------------------------------- agente
def test_template_passes_its_own_validator_and_reads_in_ten_seconds():
    h = hechos()
    t = A.plantilla(h)
    assert A.validar(t, h) == [] and len(t.split()) <= A.MAX_PALABRAS
    assert "$55,00" in t and "$62,50" in t and "13:00" in t and "11:30" in t and "7 mar, 13 h, ratio 2,1" in t


def test_template_without_antecedent_or_target_states_it():
    h = hechos(antecedente=None, pago_objetivo=None, revision_humana=True)
    t = A.plantilla(h)
    assert "Sin antecedente comparable" in t and "revisión humana" in t and A.validar(t, h) == []


@pytest.mark.parametrize("mutacion", [
    lambda t: t.replace("$62,50", "$72,50"),             # monto objetivo cambiado
    lambda t: t.replace("$55,00", "$45,00"),             # monto inicial cambiado
    lambda t: t.replace("13:00", "14:00"),               # hora objetivo cambiada
    lambda t: t.replace("11:30", "12:30"),               # plazo cambiado
    lambda t: t.replace("alta", "baja"),                 # nivel cambiado
    lambda t: t.replace("Centro", "Escobedo"),           # zona cambiada
    lambda t: t.replace("Santiago", "Escobedo"),         # zona secundaria sustituida por otra
    lambda t: t.replace("ratio 2,1", "ratio 3,5"),       # antecedente cambiado
    lambda t: t + " Habrá 12 repartidores más.",         # cifra inventada
])
def test_validator_rejects_changed_data(mutacion):
    h = hechos()
    assert A.validar(mutacion(A.plantilla(h)), h) != []


def test_validator_rejects_long_text():
    h = hechos()
    assert any("excede" in e for e in A.validar(A.plantilla(h) + " " + "palabra " * 40, h))


def test_redactar_uses_model_text_when_valid():
    h = hechos()
    ok = A.plantilla(h).replace("saturación probable a las", "se prevé saturación a las")
    r = A.redactar(h, generador=lambda x: ok)
    assert r["origen"] == "modelo" and r["texto"] == ok and r["errores_validacion"] == []


def test_redactar_falls_back_when_model_changes_a_number():
    h = hechos()
    r = A.redactar(h, generador=lambda x: A.plantilla(h).replace("$62,50", "$99,00"))
    assert r["origen"] == "plantilla" and r["texto"] == A.plantilla(h) and r["errores_validacion"]


def test_redactar_falls_back_when_generation_fails_and_when_not_requested():
    h = hechos()

    def falla(x):
        raise TimeoutError("sin red")
    r = A.redactar(h, generador=falla)
    assert r["origen"] == "plantilla" and "TimeoutError" in r["motivo_respaldo"]
    assert A.redactar(h)["motivo_respaldo"] == "modelo no solicitado"


def test_model_call_sends_only_alert_facts_and_parses_text():
    visto = {}

    class R_:
        def __init__(self, b):
            self.b = b

        def read(self):
            return self.b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout=0):
        visto["body"] = json.loads(req.data)
        visto["key"] = req.get_header("X-api-key")
        return R_(json.dumps({"content": [{"type": "text", "text": "hola"}]}).encode())
    assert A.generar_con_modelo(hechos(), "CLAVE-SECRETA", opener=opener) == "hola"
    assert visto["body"]["thinking"] == {"type": "disabled"} and visto["body"]["model"] == "claude-haiku-5-5"
    enviado = json.dumps(visto["body"], ensure_ascii=False)
    assert "Centro" in enviado and "CLAVE-SECRETA" not in enviado and visto["key"] == "CLAVE-SECRETA"
    contenido = json.loads(visto["body"]["messages"][0]["content"])
    assert set(contenido) == {"alerta", "antecedente", "pago", "vigilancia"}            # solo oraciones permitidas, nada del exterior
    assert all(isinstance(v, list) for v in contenido.values())


def test_antecedent_prefers_same_rain_group_and_earlier_dates():
    tr = [rec(d=dt.date(2024, 3, 1), c=2, o=5, rain=3.0), rec(d=dt.date(2024, 3, 2), c=2, o=5, rain=0.0),
          rec(d=dt.date(2024, 3, 20), c=2, o=5, rain=3.0)]
    a = A.buscar_antecedente(tr, "A", "almuerzo", "lluvia_moderada_fuerte", M.block_of, M.rain_group, antes_de=dt.date(2024, 3, 10))
    assert a["fecha"] == "2024-03-01" and a["mismo_grupo_de_lluvia"] is True
    b = A.buscar_antecedente(tr[1:2], "A", "almuerzo", "lluvia_moderada_fuerte", M.block_of, M.rain_group)
    assert b["fecha"] == "2024-03-02" and b["mismo_grupo_de_lluvia"] is False
    assert A.buscar_antecedente(tr, "B", "almuerzo", "seco", M.block_of, M.rain_group) is None


# ---------------------------------------------------------------- memoria
def test_new_repeated_and_escalated_alerts(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    a = MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="t")
    b = MEM.registrar(con, alerta(nivel="alto"), U(28, 11))
    c = MEM.registrar(con, alerta(nivel="critico"), U(28, 12))
    assert (a["tipo"], b["tipo"], c["tipo"]) == ("nueva", "repetida", "escalada")
    assert a["episodio_id"] == b["episodio_id"] == c["episodio_id"]
    assert b["entrega_id"] is None and a["entrega_id"] and c["entrega_id"]      # la repetida no genera mensaje
    assert con.execute("SELECT nivel_max FROM episodios").fetchone()[0] == "critico"


def test_window_separates_episodes_and_zones(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    a = MEM.registrar(con, alerta(), U(28, 10))
    b = MEM.registrar(con, alerta(), U(28, 10) + dt.timedelta(hours=4))          # fuera de la ventana de 3 h
    c = MEM.registrar(con, alerta(zona="Santiago"), U(28, 10, 30))
    d = MEM.registrar(con, alerta(), U(28, 10) + dt.timedelta(hours=4), ventana_h=6)
    assert b["tipo"] == "nueva" and b["episodio_id"] != a["episodio_id"]
    assert c["tipo"] == "nueva" and c["episodio_id"] not in (a["episodio_id"], b["episodio_id"])
    assert d["tipo"] == "repetida"                                                # ventana configurable


def test_memory_survives_restart(tmp_path):
    p = tmp_path / "m.sqlite"
    con = MEM.abrir(p)
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10))
    con.close()
    con2 = MEM.abrir(p)                                                           # reinicio del proceso
    r = MEM.registrar(con2, alerta(nivel="alto"), U(28, 11))
    s = MEM.registrar(con2, alerta(nivel="critico"), U(28, 11, 30))
    assert (r["tipo"], s["tipo"]) == ("repetida", "escalada")


def test_delivery_retries_with_backoff_then_gives_up(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    r = MEM.registrar(con, alerta(), U(28, 10), texto="t")
    eid = r["entrega_id"]
    assert [x["id"] for x in MEM.pendientes(con, U(28, 10))] == [eid]
    assert MEM.marcar(con, eid, False, U(28, 10), "red") == "fallida"
    assert MEM.pendientes(con, U(28, 10, 4)) == []                                # aún dentro de la espera de 5 min
    assert [x["id"] for x in MEM.pendientes(con, U(28, 10, 5))] == [eid]
    assert MEM.marcar(con, eid, False, U(28, 10, 5), "red") == "fallida"
    assert MEM.pendientes(con, U(28, 10, 14)) == [] and len(MEM.pendientes(con, U(28, 10, 15))) == 1   # espera doble de 10 min
    assert MEM.marcar(con, eid, False, U(28, 10, 15), "red") == "agotada"
    assert MEM.pendientes(con, U(28, 12)) == []


def test_delivery_success_after_failure_and_restart(tmp_path):
    p = tmp_path / "m.sqlite"
    con = MEM.abrir(p)
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    MEM.marcar(con, eid, False, U(28, 10), "red")
    con.close()
    con = MEM.abrir(p)
    assert len(MEM.pendientes(con, U(28, 10, 5))) == 1
    assert MEM.marcar(con, eid, True, U(28, 10, 5), message_id=1) == "enviada"
    assert MEM.pendientes(con, U(28, 11)) == []


def test_operator_confirmation_metrics(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    e1 = MEM.registrar(con, alerta(), U(28, 10))["episodio_id"]
    MEM.registrar(con, alerta(zona="Santiago"), U(28, 10))
    MEM.confirmar(con, e1, U(28, 10, 12))
    m = MEM.metricas_operador(con)
    assert m["episodios"] == 2 and m["confirmados"] == 1 and m["pct_sin_confirmar"] == 0.5
    assert m["mediana_minutos_hasta_confirmar"] == 12


def test_review_before_disbursement_cancels_updates_or_keeps():
    previa = {"zona": "Centro", "nivel": "alto", "pago_objetivo": 62.5}
    assert MEM.revisar_antes_de_desembolso(previa, 0.0, lambda mm: None)["accion"] == "cancelar"
    assert MEM.revisar_antes_de_desembolso(previa, 9.0, lambda mm: {"nivel": "critico", "pago_objetivo": 70.0})["accion"] == "actualizar"
    assert MEM.revisar_antes_de_desembolso(previa, 3.0, lambda mm: dict(previa))["accion"] == "mantener"


# ---------------------------------------------------------------- Telegram
def test_telegram_is_disabled_by_default_and_never_calls_network():
    def boom(*a, **k):
        raise AssertionError("no debe llamar a la red")
    assert T.enviar("x", opener=boom, token="t", chat_id="c")["estado"] == "desactivado"


def test_telegram_requires_credentials_when_enabled(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    with pytest.raises(T.TelegramError, match="faltan"):
        T.enviar("x", activado=True)


def test_telegram_sends_and_hides_token_in_errors():
    class R_:
        def read(self):
            return json.dumps({"ok": True, "result": {"message_id": 7}}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    assert T.enviar("x", activado=True, token="SECRETO", chat_id="1", opener=lambda r, timeout=0: R_()) == {"estado": "enviado", "message_id": 7}

    def falla(req, timeout=0):
        raise urllib.error.URLError(f"fallo en {req.full_url}")
    with pytest.raises(T.TelegramError) as e:
        T.enviar("x", activado=True, token="SECRETO", chat_id="1", opener=falla)
    assert "SECRETO" not in str(e.value)


# ---------------------------------------------------------------- cierre diario
def _stores(tmp_path):
    mem = MEM.abrir(tmp_path / "m.sqlite")
    pron = V.init_store(tmp_path / "p.sqlite")
    return mem, pron


def test_daily_close_links_forecast_alert_and_outcome(tmp_path):
    mem, pron = _stores(tmp_path)
    pron.execute("INSERT INTO pronosticos VALUES (?,?,?,?,?,?,?)", ("2024-03-28T16:00:00+00:00", "Centro", "pronostico", 25.6, -100.3, "2024-03-28T13:00", 4.0))
    pron.execute("INSERT INTO pronosticos VALUES (?,?,?,?,?,?,?)", ("2024-03-28T18:00:00+00:00", "Centro", "pronostico", 25.6, -100.3, "2024-03-28T13:00", 0.0))
    pron.commit()
    MEM.registrar(mem, alerta(hora=13), U(28, 17))                                  # la alerta llegó antes del segundo pronóstico
    obs = {("Centro", 13): rec("Centro", dt.date(2024, 3, 28), 13, 2, 5), ("Santiago", 14): rec("Santiago", dt.date(2024, 3, 28), 14, 2, 5)}
    r = C.cerrar_dia(mem, pron, dt.date(2024, 3, 28), obs)
    f = r["alertas"][0]
    assert f["resultado"] == "saturada" and f["pronostico"]["mm"] == 4.0             # usa el pronóstico vigente al emitir
    assert r["omitidos"] == [{"zona": "Santiago", "hora": 14, "ratio_real": 2.5}]
    assert r["resumen"]["aciertos"] == 1 and r["resumen"]["omitidos"] == 1


def test_daily_close_marks_pending_without_telemetry(tmp_path):
    mem, pron = _stores(tmp_path)
    MEM.registrar(mem, alerta(hora=13), U(28, 17))
    r = C.cerrar_dia(mem, pron, dt.date(2024, 3, 28), {})
    s = r["resumen"]
    assert r["alertas"][0]["resultado"] == "pendiente" and s["pendientes"] == 1 and s["aciertos"] == 0 and s["falsas_alarmas"] == 0
    assert s["alertas_sin_pronostico_vinculado"] == 1


def test_daily_close_ignores_other_days(tmp_path):
    mem, pron = _stores(tmp_path)
    MEM.registrar(mem, alerta(hora=13), U(28, 17))
    assert C.cerrar_dia(mem, pron, dt.date(2024, 3, 27), {})["resumen"]["alertas"] == 0


def test_schedule_uses_monterrey_local_time():
    t = C.HORA_CIERRE
    assert C.proxima_ejecucion(dt.datetime(2024, 3, 28, 10, 0)) == dt.datetime(2024, 3, 28, t.hour, t.minute)
    assert C.proxima_ejecucion(dt.datetime(2024, 3, 28, 23, 45)) == dt.datetime(2024, 3, 29, t.hour, t.minute)
    assert C.dia_a_cerrar(dt.datetime(2024, 3, 28, 23, 45)) == dt.date(2024, 3, 28)
    assert C.dia_a_cerrar(dt.datetime(2024, 3, 29, 8, 0)) == dt.date(2024, 3, 28)    # cierre atrasado


# ---------------------------------------------------------------- niveles locales
def test_local_levels_scale_with_zone_baseline():
    tr = []
    for i in range(30):                                                              # A se satura con frecuencia en seco; B casi nunca
        d = dt.date(2024, 3, 1) + dt.timedelta(days=i)
        tr.append(rec("A", d, 12, 2, 5 if i % 2 else 2))
        tr.append(rec("B", d, 12, 2, 5 if i % 10 == 0 else 2))
    m = M.fit(tr)
    ca, cb = N.cortes(m, "A", 0.15), N.cortes(m, "B", 0.15)
    assert ca["factor"] > cb["factor"] and ca["alto"] > cb["alto"]
    assert N.nivel_local(0.45, cb) in ("alto", "critico") and N.nivel_local(0.01, ca) == "bajo"
    assert 0.7 <= cb["factor"] <= ca["factor"] <= 1.4


def test_zone_name_contained_in_another_zone_name_is_not_a_foreign_zone():
    h = hechos(zona="Apodaca Centro", zonas_secundarias=["Mitras Centro"], catalogo_zonas=["Apodaca Centro", "Mitras Centro", "Centro", "Escobedo"])
    t = A.plantilla(h)
    assert A.validar(t, h) == []
    assert A.validar(t + " Vigilar Centro.", h) != []                                        # una oración ajena se rechaza


# ---------------------------------------------------------------- validador por papel de cada dato
@pytest.mark.parametrize("mutacion", [
    lambda t: t.replace("de $55,00 a $62,50", "de $62,50 a $55,00"),                 # montos intercambiados
    lambda t: t.replace("a las 13:00", "a las 11:30").replace("antes de las 11:30", "antes de las 13:00"),   # hora y plazo intercambiados
    lambda t: t.replace("antes de las", "después de las"),
    lambda t: t.replace("Alerta alta", "Alerta baja, antes alta"),
    lambda t: t + " Hay 13 repartidores.",                                           # reutiliza un número autorizado
    lambda t: t.replace("Antecedente: 7 mar, 13 h, ratio 2,1.", "Con antecedente comparable."),
    lambda t: t.replace("Vigilar: Santiago, La Fe.", "Vigilar: Santiago."),            # zona secundaria omitida
    lambda t: t + " Revisar escobedo.",                                              # zona ajena en minúsculas
])
def test_validator_checks_role_of_each_datum(mutacion):
    h = hechos()
    assert A.validar(A.plantilla(h), h) == []
    assert A.validar(mutacion(A.plantilla(h)), h) != []


def test_validator_detects_missing_secondary_zone_contained_in_primary_name():
    h = hechos(zona="Apodaca Centro", zonas_secundarias=["Centro", "La Fe"], catalogo_zonas=["Apodaca Centro", "Centro", "La Fe", "Escobedo"])
    t = A.plantilla(h)
    assert A.validar(t, h) == []
    assert A.validar(t.replace("Centro, ", "", 1) if "Vigilar: Centro, " in t else t.replace("Vigilar: Centro", "Vigilar:"), h) != []


def test_no_antecedent_text_cannot_claim_one():
    h = hechos(antecedente=None)
    assert A.validar(A.plantilla(h), h) == []
    assert A.validar(A.plantilla(h).replace("Sin antecedente comparable", "Con antecedente comparable"), h) != []


# ---------------------------------------------------------------- memoria entre procesos
def test_registrar_is_serialized_across_connections(tmp_path):
    import sqlite3
    p = tmp_path / "m.sqlite"
    a = MEM.abrir(p)
    a.execute("BEGIN IMMEDIATE")                                                      # otro proceso está registrando
    b = sqlite3.connect(str(p), timeout=0.1, isolation_level=None)
    with pytest.raises(sqlite3.OperationalError):
        b.execute("BEGIN IMMEDIATE")                                                  # el segundo no puede intercalarse
    a.execute("ROLLBACK")
    b.close()


def test_reclamar_gives_each_delivery_to_one_consumer_and_terminal_state_is_final(tmp_path):
    p = tmp_path / "m.sqlite"
    a, b = MEM.abrir(p), MEM.abrir(p)
    eid = MEM.registrar(a, alerta(), U(28, 10), texto="t")["entrega_id"]
    r1 = MEM.reclamar(a, U(28, 10))
    assert [x["id"] for x in r1] == [eid]
    assert MEM.reclamar(b, U(28, 10, 1)) == []                                        # reservada por el primero
    assert MEM.iniciar_envio(a, eid, r1[0]["reserva"], U(28, 10, 1)) is not None
    assert MEM.marcar(a, eid, True, U(28, 10, 1), reserva=r1[0]["reserva"], message_id=1) == "enviada"
    assert MEM.marcar(b, eid, False, U(28, 10, 2), "fallo tardío") == "enviada"      # no revierte un envío confirmado
    assert a.execute("SELECT intentos FROM entregas").fetchone()[0] == 1


def test_expired_lease_lets_another_consumer_retry(tmp_path):
    p = tmp_path / "m.sqlite"
    a, b = MEM.abrir(p), MEM.abrir(p)
    eid = MEM.registrar(a, alerta(), U(28, 10), texto="t")["entrega_id"]
    MEM.reclamar(a, U(28, 10))
    assert [x["id"] for x in MEM.reclamar(b, U(28, 10, 3))] == [eid]                 # el primero no respondió en 2 minutos


def test_escalation_replaces_stale_pending_delivery(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    viejo = MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="alto")["entrega_id"]
    MEM.reclamar(con, U(28, 10))
    MEM.marcar(con, viejo, False, U(28, 10), "red")
    nuevo = MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 2), texto="critico")["entrega_id"]
    assert [x["id"] for x in MEM.reclamar(con, U(28, 10, 5))] == [nuevo]              # la instrucción anterior ya no se reenvía
    assert con.execute("SELECT estado FROM entregas WHERE id=?", (viejo,)).fetchone()[0] == "reemplazada"


def test_late_event_does_not_join_episode_opened_after_it(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10, 33))
    r = MEM.registrar(con, alerta(), U(28, 0, 30))                                    # evento atrasado, anterior a la apertura
    assert r["tipo"] == "nueva"
    assert con.execute("SELECT MIN(ultima_utc) FROM episodios").fetchone()[0] <= U(28, 10, 33).isoformat(timespec="seconds")


# ---------------------------------------------------------------- cierre y Telegram
def test_close_ignores_telemetry_from_another_date(tmp_path):
    mem, pron = _stores(tmp_path)
    MEM.registrar(mem, alerta(hora=13), U(28, 17))
    otro_dia = rec("Centro", dt.date(2024, 3, 29), 13, 2, 5)
    r = C.cerrar_dia(mem, pron, dt.date(2024, 3, 28), {("Centro", 13): otro_dia})
    assert r["alertas"][0]["resultado"] == "pendiente" and r["resumen"]["aciertos"] == 0


def test_close_counts_one_outcome_once_for_several_events(tmp_path):
    mem, pron = _stores(tmp_path)
    MEM.registrar(mem, alerta(hora=13), U(28, 16))
    MEM.registrar(mem, alerta(hora=13), U(28, 16, 30))                                # repetida para la misma zona-hora
    obs = {("Centro", 13): rec("Centro", dt.date(2024, 3, 28), 13, 2, 5)}
    r = C.cerrar_dia(mem, pron, dt.date(2024, 3, 28), obs)
    assert r["resumen"]["eventos"] == 2 and r["resumen"]["alertas"] == 1 and r["resumen"]["aciertos"] == 1


def test_telegram_http_error_status_from_transport_is_an_error():
    class R_:
        status = 503

        def read(self):
            return json.dumps({"ok": True}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    with pytest.raises(T.TelegramError, match="503"):
        T.enviar("x", activado=True, token="t", chat_id="1", opener=lambda r, timeout=0: R_())


# ---------------------------------------------------------------- validador: casos adicionales
@pytest.mark.parametrize("mutacion", [
    lambda t: t.replace("Subir pago", "No subir pago"),                                # negación
    lambda t: t + " Bono $62,50.",                                                     # monto repetido con otro papel
    lambda t: t.replace("Antecedente:", "Precedente:"),
    lambda t: t.replace("Alerta alta en Centro", "Alerta alta en Santiago").replace("Vigilar: Santiago", "Vigilar: Centro"),   # zonas intercambiadas
    lambda t: t.replace("a las 13:00", "para las 13:00"),                               # pierde el papel de hora objetivo
])
def test_validator_closed_vocabulary_and_roles(mutacion):
    h = hechos()
    assert A.validar(mutacion(A.plantilla(h)), h) != []


def test_validator_accepts_every_permutation_and_variant_of_the_closed_grammar():
    import itertools
    h = hechos()
    r = A.oraciones(h)
    n = 0
    for orden in itertools.permutations(r):
        for variantes in itertools.product(*(r[k] for k in orden)):
            assert A.validar(" ".join(variantes), h) == [], variantes
            n += 1
    assert n >= 24 * 3


def test_no_antecedent_rejects_synonym():
    h = hechos(antecedente=None)
    assert A.validar(A.plantilla(h).replace("Sin antecedente comparable", "Existe precedente comparable"), h) != []


def test_stale_consumer_result_does_not_exhaust_newer_reservation(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    a = MEM.reclamar(con, U(28, 10))[0]
    b = MEM.reclamar(con, U(28, 10, 3))[0]                                            # la reserva de a venció antes de la red
    assert b["reserva"] == a["reserva"] + 1
    assert MEM.iniciar_envio(con, eid, a["reserva"], U(28, 10, 4)) is None            # a ya no puede enviar
    assert MEM.marcar(con, eid, False, U(28, 10, 4), "tardío", reserva=a["reserva"]) == "obsoleta"
    assert MEM.iniciar_envio(con, eid, b["reserva"], U(28, 10, 4)) is not None
    assert MEM.marcar(con, eid, True, U(28, 10, 5), reserva=b["reserva"], message_id=1) == "enviada"


def test_leases_that_expire_before_the_network_consume_no_attempts(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    for k in range(MEM.MAX_INTENTOS + 2):
        assert len(MEM.reclamar(con, U(28, 10, 3 * k))) == 1                          # el consumidor cae antes de llamar a la red
    assert con.execute("SELECT estado, intentos, incierta FROM entregas WHERE id=?", (eid,)).fetchone()[:] == ("reservada", 0, 0)
    r = MEM.reclamar(con, U(28, 10, 40))[0]
    assert MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10, 40))["intentos"] == 1
    assert MEM.marcar(con, eid, True, U(28, 10, 41), reserva=r["reserva"], message_id=9) == "enviada"
    assert con.execute("SELECT message_id FROM entregas").fetchone()[0] == 9


def test_leases_that_expire_after_the_network_started_are_uncertain_and_end_exhausted(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    for k in range(MEM.MAX_INTENTOS):
        r = MEM.reclamar(con, U(28, 10, 3 * k))[0]
        assert MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10, 3 * k)) is not None   # cae después de iniciar la red
    assert MEM.reclamar(con, U(28, 10, 20)) == []
    assert con.execute("SELECT estado, intentos, incierta FROM entregas WHERE id=?", (eid,)).fetchone()[:] == ("agotada", MEM.MAX_INTENTOS, 1)
    caso = MEM.casos_para_revision(con)[0]
    assert caso["id"] == eid and caso["incierta"] == 1 and "tres intentos" in caso["ultimo_error"]


def test_replaced_delivery_is_not_current_for_a_consumer_that_already_claimed_it(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="alto")["entrega_id"]
    r = MEM.reclamar(con, U(28, 10))[0]
    assert MEM.vigente(con, eid, r["reserva"], U(28, 10, 1)) is True
    MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 1), texto="critico")
    assert MEM.vigente(con, eid, r["reserva"], U(28, 10, 1)) is False                       # se comprueba justo antes de enviar
    assert MEM.marcar(con, eid, True, U(28, 10, 2), reserva=r["reserva"], message_id=1) == "reemplazada"


def test_late_event_does_not_overwrite_current_level(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="moderado"), U(28, 10))
    MEM.registrar(con, alerta(nivel="alto"), U(28, 11))
    MEM.registrar(con, alerta(nivel="bajo"), U(28, 10, 30))                            # evento atrasado
    nivel_actual, nivel_max = con.execute("SELECT nivel_actual, nivel_max FROM episodios").fetchone()
    assert (nivel_actual, nivel_max) == ("alto", "alto")


def test_late_episode_does_not_absorb_the_next_current_alert(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10))
    MEM.registrar(con, alerta(nivel="bajo"), U(28, 9, 30))                             # abre un episodio atrasado
    r = MEM.registrar(con, alerta(nivel="alto"), U(28, 10, 5))
    assert r["tipo"] == "repetida"                                                     # va al episodio con actividad más reciente


# ---------------------------------------------------------------- validador: negaciones e instrucciones fuera de lugar
@pytest.mark.parametrize("mutacion", [
    lambda t: t.replace("Subir pago", "Sin subir pago"),
    lambda t: t.replace("Subir pago de", "Pago objetivo no fijado. Subir pago de"),
    lambda t: t.replace("saturación probable", "sin riesgo"),
    lambda t: t.replace("Antecedente:", "Plazo:"),
    lambda t: t.replace("Alerta alta en Centro:", "Alerta alta en Centro y Santiago:"),
    lambda t: t + " Subir pago de $55,00 a $62,50 MXN.",                                  # instrucción duplicada
    lambda t: "Vigilar: Santiago, La Fe. Alerta alta en Centro: saturación probable a las 13:00." + t.split("13:00.", 1)[1].replace(" Vigilar: Santiago, La Fe.", ""),  # válido: control abajo
])
def test_closed_grammar_rejects_the_findings(mutacion):
    h = hechos()
    txt = mutacion(A.plantilla(h))
    if txt.startswith("Vigilar: Santiago, La Fe. Alerta"):                                 # esta variante solo reordena: debe pasar
        assert A.validar(txt, h) == []
    else:
        assert A.validar(txt, h) != []


def test_human_review_text_cannot_carry_a_pay_instruction():
    h = hechos(revision_humana=True)
    assert A.validar(A.plantilla(h), h) == []
    assert A.validar(A.plantilla(h) + " Subir pago de $55,00 a $62,50 MXN antes de las 11:30.", h) != []


def test_secondary_zone_contained_in_another_secondary_cannot_be_omitted():
    h = hechos(zonas_secundarias=["Mitras Centro", "Centro"], catalogo_zonas=["Mitras Centro", "Centro", "Centro Norte"])
    assert A.validar(A.plantilla(h), h) == []
    assert A.validar(A.plantilla(h).replace("Vigilar: Mitras Centro, Centro.", "Vigilar: Mitras Centro."), h) != []


@pytest.mark.parametrize("zona,catalogo", [("Rincón_Bajo", ["Rincón_Bajo", "Las"]), ("Las", ["Las", "Rincón_Bajo"]), ("Santa Lucía", ["Santa Lucía", "Peña_Norte"])])
def test_template_always_passes_whatever_the_zone_name(zona, catalogo):
    h = hechos(zona=zona, catalogo_zonas=catalogo, pago_base=1200.0, pago_objetivo=1250.0)
    t = A.plantilla(h)
    assert A.validar(t, h) == [], t


def test_marcar_without_reservation_cannot_close_a_reserved_delivery(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    r1 = MEM.reclamar(con, U(28, 10))[0]
    assert MEM.marcar(con, eid, True, U(28, 10, 1), reserva=r1["reserva"], message_id=1) == "obsoleta"     # no se inició el envío
    MEM.iniciar_envio(con, eid, r1["reserva"], U(28, 10, 1))
    assert MEM.marcar(con, eid, False, U(28, 10, 1), "fallo sin número") == "obsoleta"
    assert con.execute("SELECT estado, intentos FROM entregas").fetchone()[:] == ("enviando", 1)
    assert MEM.marcar(con, eid, True, U(28, 10, 1), reserva=r1["reserva"], message_id=1) == "enviada"


def test_vigente_is_false_after_the_lease_expires(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    r = MEM.reclamar(con, U(28, 10))[0]
    assert MEM.vigente(con, eid, r["reserva"], U(28, 10, 1)) is True
    assert MEM.vigente(con, eid, r["reserva"], U(28, 10, 10)) is False


def test_late_escalation_does_not_replace_the_current_delivery(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="moderado"), U(28, 10), texto="mod")
    actual = MEM.registrar(con, alerta(nivel="alto"), U(28, 11), texto="alto")["entrega_id"]
    tarde = MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 45), texto="crit")
    assert tarde["tipo"] == "atrasada" and tarde["entrega_id"] is None
    assert con.execute("SELECT estado FROM entregas WHERE id=?", (actual,)).fetchone()[0] == "pendiente"
    assert con.execute("SELECT nivel_actual, nivel_max FROM episodios").fetchone()[:] == ("alto", "critico")


def test_close_cli_marks_pending_without_telemetry(tmp_path, capsys):
    mem = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(mem, alerta(hora=13), U(28, 17))
    mem.close()
    V.init_store(tmp_path / "p.sqlite").close()
    assert C.main(["--memoria", str(tmp_path / "m.sqlite"), "--pronosticos", str(tmp_path / "p.sqlite"),
                   "--dia", "2024-03-28", "--out", str(tmp_path / "c")]) == 0
    r = json.loads((tmp_path / "c" / "cierre_2024-03-28.json").read_text(encoding="utf-8"))
    assert r["resumen"]["pendientes"] == 1 and r["resumen"]["aciertos"] == 0
    assert C.main(["--memoria", str(tmp_path / "no.sqlite"), "--pronosticos", str(tmp_path / "p.sqlite")]) == 2


def test_telegram_cli_is_disabled_without_flag_and_fails_cleanly_without_credentials(monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert T.main(["--texto", "prueba"], opener=lambda *a, **k: (_ for _ in ()).throw(AssertionError("sin red"))) == 0
    assert "desactivado" in capsys.readouterr().out
    assert T.main(["--texto", "prueba", "--activar"]) == 2
    assert "faltan" in capsys.readouterr().err


def test_local_model_only_talks_to_this_machine_and_parses_reply():
    class R_:
        def __init__(self, b):
            self.b = b

        def read(self):
            return self.b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    visto = {}

    def opener(req, timeout=0):
        visto["url"], visto["body"] = req.full_url, json.loads(req.data)
        return R_(json.dumps({"message": {"content": " hola local "}}).encode())
    assert A.generar_con_ollama(hechos(), opener=opener) == " hola local "      # el adaptador no altera el texto recibido
    assert visto["url"] == "http://127.0.0.1:11434/api/chat" and visto["body"]["stream"] is False
    for host in ("http://example.com:11434", "http://192.168.1.20:11434", "https://api.openai.com"):
        with pytest.raises(ValueError):
            A.generar_con_ollama(hechos(), host=host, opener=opener)


# ---------------------------------------------------------------- correcciones de la revisión 4
def test_late_critical_does_not_silence_a_later_current_critical(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="moderado"), U(28, 10), texto="mod")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 11), texto="alto")
    tarde = MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 45), texto="crit tarde")
    vigente_ = MEM.registrar(con, alerta(nivel="critico"), U(28, 11, 5), texto="crit vigente")
    assert tarde["tipo"] == "atrasada" and tarde["entrega_id"] is None
    assert vigente_["tipo"] == "escalada" and vigente_["entrega_id"] is not None
    assert MEM.registrar(con, alerta(nivel="critico"), U(28, 11, 20), texto="otra")["tipo"] == "repetida"


def test_old_database_without_communicated_level_still_escalates(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="moderado"), U(28, 10), texto="mod")
    con.execute("UPDATE episodios SET nivel_comunicado=NULL")                 # base creada antes de la columna
    assert MEM.registrar(con, alerta(nivel="alto"), U(28, 11), texto="alto")["tipo"] == "escalada"


def test_template_is_always_valid_even_with_double_spaces_or_long_zone_names():
    for zona in ("Apodaca  Centro", "Zona con un nombre extraordinariamente largo de Monterrey y su area metropolitana norte oriente"):
        h = hechos(zona=zona, zonas_secundarias=["San Nicolás de los Garza Norte", "Santa Catarina Poniente", "Ciudad Apodaca Centro"])
        red = A.redactar(h)
        assert A.validar(red["texto"], h) == [], (zona, A.validar(red["texto"], h))
        assert red["origen"] == "plantilla"
    largo = A.redactar(h)
    assert largo["lectura_larga"] is True


def test_model_text_over_the_word_cap_is_still_rejected():
    h = hechos()
    assert A.validar(A.plantilla(h) + " " + "palabra " * 30, h)


def test_local_model_does_not_follow_redirects():
    import urllib.error
    assert A._SIN_REDIRECCIONES.handlers and any(isinstance(x, A._NoRedirigir) for x in A._SIN_REDIRECCIONES.handlers)
    req = A.urllib.request.Request("http://127.0.0.1:1/api/chat")
    assert A._NoRedirigir().redirect_request(req, None, 307, "x", {}, "http://example.com/") is None
    assert urllib.error  # una redirección se convierte en HTTPError y el flujo cae a la plantilla


def test_telegram_error_never_contains_the_encoded_token():
    import urllib.error
    token = "123456:ABC-secreto"

    def opener(req, timeout=0):
        raise urllib.error.URLError(f"fallo en https://api.telegram.org/bot123456%3AABC-secreto/sendMessage")
    with pytest.raises(T.TelegramError) as e:
        T.enviar("hola", activado=True, token=token, chat_id="1", opener=opener)
    assert "secreto" not in str(e.value) and "123456" not in str(e.value) and "URLError" in str(e.value)

    def http(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 401, "no autorizado", {}, None)
    with pytest.raises(T.TelegramError) as e2:
        T.enviar("hola", activado=True, token=token, chat_id="1", opener=http)
    assert "HTTP 401" in str(e2.value) and "secreto" not in str(e2.value)


def test_default_output_with_a_model_does_not_overwrite_the_historical_results():
    from balance_mty import etapa4 as E
    assert E.carpeta_de_salida(None, False) == "resultados/etapa4"
    assert E.carpeta_de_salida(None, True) == "out/etapa4_modelo"
    assert E.carpeta_de_salida("otra", True) == "otra"


# ---------------------------------------------------------------- correcciones de la segunda revisión
def test_migrated_database_reconstructs_the_communicated_level_from_events(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="moderado"), U(28, 10), texto="mod")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 11), texto="alto")
    MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 45), texto="atrasado")
    con.execute("UPDATE episodios SET nivel_comunicado=NULL")                 # como una base creada por la versión anterior
    assert MEM.registrar(con, alerta(nivel="critico"), U(28, 11, 5), texto="vigente")["tipo"] == "escalada"


def test_telegram_ok_false_never_copies_the_server_description():
    token = "123456:ABC-secreto"

    class R_:
        status = 200

        def read(self):
            return json.dumps({"ok": False, "error_code": 401, "description": "bad bot123456%3AABC-secreto"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    with pytest.raises(T.TelegramError) as e:
        T.enviar("hola", activado=True, token=token, chat_id="1", opener=lambda req, timeout=0: R_())
    assert "secreto" not in str(e.value) and "123456" not in str(e.value) and "401" in str(e.value)


def test_model_returning_the_long_template_with_extra_spaces_is_flagged_as_long_reading():
    h = hechos(zona="Zona con un nombre extraordinariamente largo de Monterrey y su area metropolitana norte oriente",
               zonas_secundarias=["San Nicolás de los Garza Norte", "Santa Catarina Poniente", "Ciudad Apodaca Centro"])
    base = A.plantilla(h)
    assert len(base.split()) > A.MAX_PALABRAS
    red = A.redactar(h, generador=lambda hh: base.replace(" ", "   "))
    assert red["lectura_larga"] is True and red["texto"] == base
    var = A.redactar(h, generador=lambda hh: " ".join(reversed(base.split(". "))) )
    assert var["origen"] == "plantilla"


def test_local_model_ignores_environment_proxies(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.ejemplo:3128")
    monkeypatch.setenv("http_proxy", "http://proxy.ejemplo:3128")
    # con un proxy en el entorno, un abridor normal instala su manejador; el del adaptador local no
    assert any(isinstance(x, A.urllib.request.ProxyHandler) for x in A.urllib.request.build_opener().handlers)
    assert not any(isinstance(x, A.urllib.request.ProxyHandler) for x in A._SIN_REDIRECCIONES.handlers)


# ---------------------------------------------------------------- correcciones de la tercera revisión
def test_intermediate_version_with_a_wrong_stored_level_still_escalates(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="moderado"), U(28, 10), texto="mod")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 11), texto="alto")
    MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 45), texto="atrasado")
    con.execute("UPDATE episodios SET nivel_comunicado='critico'")            # la versión intermedia guardó el máximo observado
    assert MEM.registrar(con, alerta(nivel="critico"), U(28, 11, 5), texto="vigente")["tipo"] == "escalada"


def test_telegram_protocol_errors_never_leak_the_token():
    import http.client
    token = "123456:ABC-secreto"

    def opener(req, timeout=0):
        raise http.client.BadStatusLine("HTTP/1.1 bot123456:ABC-secreto bot123456%3AABC-secreto")
    with pytest.raises(T.TelegramError) as e:
        T.enviar("hola", activado=True, token=token, chat_id="1", opener=opener)
    assert "secreto" not in str(e.value) and "BadStatusLine" in str(e.value)


def test_model_long_template_with_extra_spaces_falls_back_and_counts_as_template():
    h = hechos(zona="Zona con un nombre extraordinariamente largo de Monterrey y su area metropolitana norte oriente",
               zonas_secundarias=["San Nicolás de los Garza Norte", "Santa Catarina Poniente", "Ciudad Apodaca Centro"])
    base = A.plantilla(h)
    red = A.redactar(h, generador=lambda hh: base.replace(" ", "   "))
    assert red["origen"] == "plantilla" and red["texto"] == base
    exacta = A.redactar(h, generador=lambda hh: base)
    assert exacta["origen"] == "modelo" and exacta["lectura_larga"] is True


def test_report_accepts_results_from_the_previous_format():
    from pathlib import Path

    from balance_mty import etapa4 as E
    ruta = Path(__file__).resolve().parents[1] / "resultados" / "etapa4" / "resultados_etapa4.json"
    if not ruta.exists():
        pytest.skip("sin resultados de la reproducción")
    r = json.loads(ruta.read_text(encoding="utf-8"))
    for k in ("modelo_solicitado", "proveedor_modelo", "lectura_larga"):
        r["validacion"].pop(k, None)
    for m in r["mensajes"]:
        m.pop("lectura_larga", None)
        m.pop("modelo_solicitado", None)
    html = E.pagina(r)
    assert "sin registro" in html and "superan el tope de 40 palabras" in html


# ---------------------------------------------------------------- correcciones de la cuarta revisión
def test_telegram_rejects_unexpected_json_shapes_without_printing_server_text(monkeypatch, capsys):
    token = "123456:ABC-secreto"

    def respuesta(payload):
        class R_:
            status = 200

            def read(self):
                return json.dumps(payload).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return lambda req, timeout=0: R_()
    for payload in ([], {"ok": "false", "result": {"message_id": 7}}, {"ok": 1, "result": {"message_id": 7}}, {"ok": True, "result": None}, {"ok": True, "result": {"message_id": "bot123456%3AABC-secreto"}},
                    {"ok": True, "result": {"message_id": True}}):
        with pytest.raises(T.TelegramError) as e:
            T.enviar("hola", activado=True, token=token, chat_id="1", opener=respuesta(payload))
        assert "secreto" not in str(e.value)
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
        monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
        assert T.main(["--texto", "hola", "--activar"], opener=respuesta(payload)) == 2
        assert capsys.readouterr().out == ""
    assert T.enviar("hola", activado=True, token=token, chat_id="1", opener=respuesta({"ok": True, "result": {"message_id": 7}}))["message_id"] == 7
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    assert T.main(["--texto", "hola", "--activar"], opener=respuesta({"ok": True, "result": {"message_id": 7}})) == 0


def test_adapters_keep_the_exact_text_so_outer_spaces_fall_back():
    h = hechos(zona="Zona con un nombre extraordinariamente largo de Monterrey y su area metropolitana norte oriente",
               zonas_secundarias=["San Nicolás de los Garza Norte", "Santa Catarina Poniente", "Ciudad Apodaca Centro"])
    base = A.plantilla(h)

    class R_:
        def __init__(self, b):
            self.b = b

        def read(self):
            return self.b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    opener = lambda req, timeout=0: R_(json.dumps({"message": {"content": "  " + base + "  "}}).encode())          # noqa: E731
    assert A.generar_con_ollama(h, opener=opener) == "  " + base + "  "
    assert A.redactar(h, generador=lambda hh: A.generar_con_ollama(hh, opener=opener))["origen"] == "plantilla"
    opener2 = lambda req, timeout=0: R_(json.dumps({"content": [{"type": "text", "text": " " + base + " "}]}).encode())  # noqa: E731
    assert A.generar_con_modelo(h, "k", opener=opener2) == " " + base + " "


def test_report_rebuilds_model_counters_from_the_messages():
    from pathlib import Path

    from balance_mty import etapa4 as E
    ruta = Path(__file__).resolve().parents[1] / "resultados" / "etapa4" / "resultados_etapa4.json"
    if not ruta.exists():
        pytest.skip("sin resultados de la reproducción")
    r = json.loads(ruta.read_text(encoding="utf-8"))
    for k in ("origen_modelo", "origen_plantilla", "modelo_solicitado", "proveedor_modelo", "lectura_larga"):
        r["validacion"].pop(k, None)
    assert "45" in E.pagina(r)


def test_local_model_with_non_text_content_falls_back_to_the_template():
    class R_:
        def __init__(self, b):
            self.b = b

        def read(self):
            return self.b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    for contenido in (None, ["a"], 7):
        opener = lambda req, timeout=0, c=contenido: R_(json.dumps({"message": {"content": c}}).encode())       # noqa: E731
        red = A.redactar(hechos(), generador=lambda hh: A.generar_con_ollama(hh, opener=opener))
        assert red["origen"] == "plantilla" and "TypeError" in red["motivo_respaldo"]


# ---------------------------------------------------------------- D17: entrega al menos una vez, modificada
def test_uncertain_attempt_is_retried_with_a_stable_reference_and_a_resend_notice(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="Subir pago a $70,50 MXN.")["entrega_id"]
    r = MEM.reclamar(con, U(28, 10))[0]
    f = MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10))
    primero = MEM.texto_para_envio(f)
    assert primero == f"Subir pago a $70,50 MXN. [ref. {eid}]" and "Posible reenvío" not in primero
    assert MEM.marcar(con, eid, False, U(28, 10), "TimeoutError", reserva=r["reserva"], incierto=True) == "fallida"
    r2 = MEM.reclamar(con, U(28, 10, 6))[0]
    f2 = MEM.iniciar_envio(con, eid, r2["reserva"], U(28, 10, 6))
    segundo = MEM.texto_para_envio(f2)
    assert segundo.startswith(f"Posible reenvío de la alerta {eid}.") and segundo.endswith(f"[ref. {eid}]") and "$70,50" in segundo
    assert MEM.marcar(con, eid, False, U(28, 10, 6), "rechazo", reserva=r2["reserva"]) == "fallida"
    assert con.execute("SELECT incierta FROM entregas").fetchone()[0] == 1               # la marca se conserva tras un rechazo posterior


def test_explicit_rejection_does_not_flag_a_resend(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    r = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10))
    MEM.marcar(con, eid, False, U(28, 10), "HTTP 400", reserva=r["reserva"], incierto=False)
    r2 = MEM.reclamar(con, U(28, 10, 6))[0]
    assert "Posible reenvío" not in MEM.texto_para_envio(MEM.iniciar_envio(con, eid, r2["reserva"], U(28, 10, 6)))


def test_a_delivery_is_never_sent_after_its_deadline(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t", limite=U(28, 10, 30))["entrega_id"]
    r = MEM.reclamar(con, U(28, 10))[0]
    assert MEM.vigente(con, eid, r["reserva"], U(28, 10, 1)) is True
    assert MEM.vigente(con, eid, r["reserva"], U(28, 10, 31)) is False
    assert MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10, 31)) is None
    assert MEM.reclamar(con, U(28, 10, 33)) == []
    caso = MEM.casos_para_revision(con)[0]
    assert caso["id"] == eid and "fuera de plazo" in caso["ultimo_error"]


def test_a_retry_that_would_fall_after_the_deadline_is_closed_for_review_at_once(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t", limite=U(28, 10, 8))["entrega_id"]
    r = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10))
    assert MEM.marcar(con, eid, False, U(28, 10, 1), "red", reserva=r["reserva"]) == "fallida"       # el siguiente cae a las 10:06
    r2 = MEM.reclamar(con, U(28, 10, 6))[0]
    MEM.iniciar_envio(con, eid, r2["reserva"], U(28, 10, 6))
    assert MEM.marcar(con, eid, False, U(28, 10, 7), "red", reserva=r2["reserva"]) == "agotada"      # el siguiente caería a las 10:17
    assert "sin tiempo" in MEM.casos_para_revision(con)[0]["ultimo_error"]


def test_escalation_replaces_a_reserved_delivery_and_it_is_not_sent(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="alto")["entrega_id"]
    r = MEM.reclamar(con, U(28, 10))[0]
    MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 1), texto="critico")
    assert con.execute("SELECT estado FROM entregas WHERE id=?", (eid,)).fetchone()[0] == "reemplazada"
    assert MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10, 1)) is None


def test_old_database_with_an_enviando_row_is_treated_as_uncertain(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    con.execute("UPDATE entregas SET estado='enviando', intentos=1, incierta=0, proximo_intento_utc=?", (U(28, 10, 2).isoformat(),))
    r = MEM.reclamar(con, U(28, 10, 5))[0]
    assert con.execute("SELECT incierta, intentos FROM entregas WHERE id=?", (eid,)).fetchone()[:] == (1, 1)
    assert "Posible reenvío" in MEM.texto_para_envio(MEM.iniciar_envio(con, eid, r["reserva"], U(28, 10, 5)))


def test_procesar_runs_a_cycle_with_a_fake_sender(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(zona="A"), U(28, 10), texto="a")
    MEM.registrar(con, alerta(zona="B"), U(28, 10), texto="b")
    MEM.registrar(con, alerta(zona="C"), U(28, 10), texto="c")
    enviados = []

    def enviar(texto):
        if "[ref. 2]" in texto and not any("[ref. 2]" in x for x in enviados):
            enviados.append(texto)
            raise T.TelegramError("HTTP 400", incierto=False)
        if "[ref. 3]" in texto and not any("[ref. 3]" in x for x in enviados):
            enviados.append(texto)
            raise T.TelegramError("TimeoutError", incierto=True)
        enviados.append(texto)
        return {"estado": "enviado", "message_id": len(enviados)}
    assert MEM.procesar(con, MEM.fijo(U(28, 10)), enviar) == {"enviadas": 1, "rechazadas": 1, "inciertas": 1, "omitidas": 0, "obsoletas": 0}
    assert MEM.procesar(con, MEM.fijo(U(28, 10, 20)), enviar)["enviadas"] == 2
    assert [x for x in enviados if "Posible reenvío" in x] and sum("Posible reenvío" in x for x in enviados) == 1
    assert {r[0] for r in con.execute("SELECT estado FROM entregas")} == {"enviada"}


def test_telegram_flags_which_failures_may_have_reached_the_chat():
    import socket

    def con_(exc):
        def opener(req, timeout=0):
            raise exc
        return opener

    def incierto(exc):
        with pytest.raises(T.TelegramError) as e:
            T.enviar("hola", activado=True, token="1:a", chat_id="1", opener=con_(exc))
        return e.value.incierto
    assert incierto(urllib.error.URLError(ConnectionRefusedError())) is False
    assert incierto(urllib.error.URLError(socket.gaierror())) is False
    assert incierto(urllib.error.HTTPError("u", 400, "x", {}, None)) is False
    assert incierto(urllib.error.HTTPError("u", 502, "x", {}, None)) is True
    assert incierto(TimeoutError()) is True
    assert incierto(urllib.error.URLError(TimeoutError())) is True


# ---------------------------------------------------------------- correcciones de la sexta revisión
def test_procesar_reads_the_clock_for_every_delivery_and_result(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(zona="A"), U(28, 10), texto="a", limite=U(28, 10, 1))
    MEM.registrar(con, alerta(zona="B"), U(28, 10), texto="b", limite=U(28, 10, 1))
    reloj = {"t": U(28, 10)}
    llamadas = []

    def enviar(texto):
        llamadas.append(texto)
        reloj["t"] = U(28, 10, 3)                              # la primera llamada tarda: ya pasó el plazo y la reserva
        return {"estado": "enviado", "message_id": 1}
    res = MEM.procesar(con, lambda: reloj["t"], enviar)
    # de una en una: la segunda se reserva después del primer envío, con la hora real, y como ya pasó su plazo queda agotada por plazo
    assert len(llamadas) == 1 and res["enviadas"] == 1 and res["omitidas"] == 0
    assert con.execute("SELECT estado, cierre FROM entregas ORDER BY id").fetchall()[1][:] == ("agotada", "plazo")


def test_late_result_of_an_expired_reservation_cannot_close_or_double_count(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    a = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, eid, a["reserva"], U(28, 10))
    b = MEM.reclamar(con, U(28, 10, 3))[0]                                         # la reserva de a venció con la red iniciada
    MEM.iniciar_envio(con, eid, b["reserva"], U(28, 10, 3))
    assert MEM.marcar(con, eid, False, U(28, 10, 4), "rechazo", reserva=b["reserva"]) == "fallida"
    assert MEM.marcar(con, eid, False, U(28, 10, 4), "rechazo repetido", reserva=b["reserva"]) == "obsoleta"   # no se cuenta dos veces
    # el éxito tardío de a es un mensaje que Telegram confirmó: la entrega queda enviada y no se repite (antes quedaba fallida y se reenviaba)
    assert MEM.marcar(con, eid, True, U(28, 10, 5), reserva=a["reserva"], message_id=99) == "enviada"
    fila = con.execute("SELECT estado, intentos, message_id FROM entregas").fetchone()
    assert fila[:] == ("enviada", 2, 99)
    assert MEM.marcar(con, eid, True, U(28, 10, 6), reserva=a["reserva"], message_id=100) == "obsoleta"          # un segundo éxito del mismo intento no cuenta


def test_escalation_after_iniciar_envio_prevents_the_send_and_is_not_counted_as_sent(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="alto")
    real = MEM.iniciar_envio
    llamadas = []

    def con_escalada(c, eid, reserva, ahora):
        fila = real(c, eid, reserva, ahora)
        MEM.registrar(c, alerta(nivel="critico"), U(28, 10, 0), texto="critico")           # la escalada llega justo después
        return fila
    MEM.iniciar_envio = con_escalada
    try:
        res = MEM.procesar(con, MEM.fijo(U(28, 10)), lambda t: llamadas.append(t) or {"estado": "enviado", "message_id": 1})
    finally:
        MEM.iniciar_envio = real
    # la instrucción obsoleta nunca llegó al remitente; la escalada sale en el mismo ciclo
    assert res["obsoletas"] == 1 and res["enviadas"] == 1 and len(llamadas) == 1 and llamadas[0].startswith("critico")


def test_escalation_during_the_send_counts_as_obsolete_not_sent(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="alto")

    def enviar(texto):
        MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 0), texto="critico")
        return {"estado": "enviado", "message_id": 1}
    res = MEM.procesar(con, MEM.fijo(U(28, 10)), enviar)
    assert res["obsoletas"] == 1 and res["enviadas"] == 1                                      # la alta quedó obsoleta y la crítica salió en el mismo ciclo
    assert [r[0] for r in con.execute("SELECT estado FROM entregas ORDER BY id")] == ["reemplazada", "enviada"]


def test_default_deadline_is_the_alert_action_hour(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")                       # hora_accion 2024-03-28 11:30 en Monterrey (UTC-6)
    assert con.execute("SELECT limite_utc FROM entregas").fetchone()[0].startswith("2024-03-28T17:30")


def test_migration_recovers_the_deadline_or_sends_the_row_to_review(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    ok = MEM.registrar(con, alerta(zona="A"), U(28, 10), texto="a")["entrega_id"]
    sin = MEM.registrar(con, alerta(zona="B"), U(28, 10), texto="b")["entrega_id"]
    con.execute("UPDATE entregas SET limite_utc=NULL, estado='enviando', intentos=1")           # base anterior a D17
    con.execute("UPDATE eventos SET alerta_json='{}' WHERE id=(SELECT evento_id FROM entregas WHERE id=?)", (sin,))
    con.close()
    con = MEM.abrir(tmp_path / "m.sqlite")
    assert con.execute("SELECT limite_utc FROM entregas WHERE id=?", (ok,)).fetchone()[0].startswith("2024-03-28T17:30")
    estado, motivo = con.execute("SELECT estado, ultimo_error FROM entregas WHERE id=?", (sin,)).fetchone()
    assert estado == "agotada" and "sin plazo" in motivo
    assert MEM.reclamar(con, U(29, 10))[:] == []                                            # un día después no se envía nada


def test_procesar_does_not_count_a_disabled_or_unconfirmed_response_as_sent(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(zona="A"), U(28, 10), texto="a")
    MEM.registrar(con, alerta(zona="B"), U(28, 10), texto="b")
    respuestas = iter([T.enviar("x", activado=False), {"estado": "enviado"}])
    res = MEM.procesar(con, MEM.fijo(U(28, 10)), lambda t: next(respuestas))
    assert res["enviadas"] == 0 and res["rechazadas"] == 1 and res["inciertas"] == 1
    assert {r[0] for r in con.execute("SELECT message_id FROM entregas")} == {None}
    assert {r[0] for r in con.execute("SELECT estado FROM entregas")} == {"pendiente", "fallida"}          # desactivado devuelve el intento; sin confirmación lo cuenta
    assert sorted(r[0] for r in con.execute("SELECT intentos FROM entregas")) == [0, 1]


def test_telegram_failures_before_transmission_are_not_flagged_as_possible_duplicates():
    import errno
    import ssl

    def incierto(reason):
        def opener(req, timeout=0):
            raise urllib.error.URLError(reason)
        with pytest.raises(T.TelegramError) as e:
            T.enviar("hola", activado=True, token="1:a", chat_id="1", opener=opener)
        return e.value.incierto
    assert incierto(OSError(errno.ENETUNREACH, "red inalcanzable")) is False
    assert incierto(OSError(errno.EHOSTUNREACH, "host inalcanzable")) is False
    assert incierto(ssl.SSLCertVerificationError("certificado")) is False
    assert incierto(OSError(errno.ECONNRESET, "reinicio de conexión")) is True


def test_pendientes_includes_a_reserved_delivery_whose_lease_expired(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    MEM.reclamar(con, U(28, 10))
    assert len(MEM.pendientes(con, U(28, 10, 3))) == 1
    assert len(MEM.reclamar(con, U(28, 10, 3))) == 1


# ---------------------------------------------------------------- correcciones de la séptima revisión
def test_deadline_is_rechecked_with_a_fresh_clock_right_before_the_network(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t", limite=U(28, 10, 30))
    tiempos = iter([U(28, 10, 29, ) + dt.timedelta(seconds=58), U(28, 10, 29) + dt.timedelta(seconds=59)])
    ultimo = {"t": U(28, 10, 30) + dt.timedelta(seconds=3)}

    def reloj():
        return next(tiempos, ultimo["t"])               # la tercera lectura, justo antes de la red, ya pasó el plazo
    llamadas = []
    res = MEM.procesar(con, reloj, lambda t: llamadas.append(t) or {"estado": "enviado", "message_id": 1})
    assert llamadas == [] and res["obsoletas"] == 1 and res["enviadas"] == 0


def test_migration_keeps_the_earlier_of_the_stored_deadline_and_the_action_hour(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]                 # hora de acción: 17:30 UTC
    con.execute("UPDATE entregas SET limite_utc=?", (U(28, 18).isoformat(),))             # versión anterior: hora de saturación
    con.close()
    con = MEM.abrir(tmp_path / "m.sqlite")
    assert con.execute("SELECT limite_utc FROM entregas WHERE id=?", (eid,)).fetchone()[0].startswith("2024-03-28T17:30")
    assert MEM.procesar(con, MEM.fijo(U(28, 17, 35)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 0


def test_alert_without_a_usable_deadline_is_never_sent(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    sin = alerta()
    del sin["hora_accion"]
    eid = MEM.registrar(con, sin, U(28, 10), texto="t")["entrega_id"]
    assert MEM.procesar(con, MEM.fijo(U(28, 10)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 0
    caso = MEM.casos_para_revision(con)[0]
    assert caso["id"] == eid and "sin plazo" in caso["ultimo_error"]


def test_a_late_success_of_an_older_reservation_is_not_counted_as_sent_twice(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    a = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, eid, a["reserva"], U(28, 10))
    b = MEM.reclamar(con, U(28, 10, 3))[0]
    MEM.iniciar_envio(con, eid, b["reserva"], U(28, 10, 3))
    assert MEM.marcar(con, eid, True, U(28, 10, 4), reserva=b["reserva"], message_id=2) == "enviada"
    assert MEM.marcar(con, eid, True, U(28, 10, 5), reserva=a["reserva"], message_id=1) == "obsoleta"
    assert con.execute("SELECT message_id FROM entregas").fetchone()[0] == 2


def test_migrated_sending_row_with_no_recoverable_deadline_keeps_its_uncertainty(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    con.execute("UPDATE entregas SET estado='enviando', intentos=1, incierta=0, limite_utc=NULL")
    con.execute("UPDATE eventos SET alerta_json='{}'")
    con.close()
    con = MEM.abrir(tmp_path / "m.sqlite")
    assert con.execute("SELECT estado, incierta FROM entregas WHERE id=?", (eid,)).fetchone()[:] == ("agotada", 1)


# ---------------------------------------------------------------- correcciones de la octava revisión
def test_the_clock_is_read_after_the_final_query(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t", limite=U(28, 10, 30))
    lecturas = iter([U(28, 10), U(28, 10), U(28, 10, 29, ) + dt.timedelta(seconds=59)])
    final = U(28, 10, 30) + dt.timedelta(seconds=1)
    llamadas = []
    MEM.procesar(con, lambda: next(lecturas, final), lambda t: llamadas.append(t) or {"estado": "enviado", "message_id": 1})
    assert llamadas == []                                   # la última lectura, posterior a la consulta, ya pasó el plazo


def test_an_explicit_deadline_cannot_extend_the_action_hour(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t", limite=U(28, 19))              # hora de acción 17:30 UTC
    assert con.execute("SELECT limite_utc FROM entregas").fetchone()[0].startswith("2024-03-28T17:30")
    assert MEM.procesar(con, MEM.fijo(U(28, 17, 31)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 0


def test_an_explicit_deadline_does_not_rescue_an_alert_without_usable_action_hour(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    mala = alerta()
    mala["hora_accion"] = "ilegible"
    MEM.registrar(con, mala, U(28, 10), texto="t", limite=U(28, 19))
    assert MEM.procesar(con, MEM.fijo(U(28, 10)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 0
    assert len(MEM.casos_para_revision(con)) == 1


def test_an_unsendable_escalation_neither_replaces_the_live_alert_nor_silences_the_corrected_one(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="alto")
    mala = alerta(nivel="critico")
    mala["hora_accion"] = "ilegible"
    assert MEM.registrar(con, mala, U(28, 10, 1), texto="critico malo")["tipo"] == "invalida"
    assert con.execute("SELECT estado FROM entregas ORDER BY id").fetchone()[0] == "pendiente"      # el aviso alto sigue vigente
    assert MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 2), texto="critico bueno")["tipo"] == "escalada"
    enviados = []
    MEM.procesar(con, MEM.fijo(U(28, 10, 3)), lambda t: enviados.append(t) or {"estado": "enviado", "message_id": len(enviados)})
    assert len(enviados) == 1 and "critico bueno" in enviados[0]


def test_migration_runs_in_one_transaction_and_does_not_overwrite_a_concurrent_confirmation(tmp_path):
    ruta = tmp_path / "m.sqlite"
    con = MEM.abrir(ruta)
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    con.execute("UPDATE entregas SET estado='enviando', intentos=1, limite_utc=NULL")
    con.execute("UPDATE eventos SET alerta_json='{}'")
    otra = MEM.abrir(ruta)                                   # la migración corre al abrir y cierra la fila para revisión
    assert otra.execute("SELECT estado, incierta FROM entregas WHERE id=?", (eid,)).fetchone()[:] == ("agotada", 1)
    assert MEM.marcar(con, eid, True, U(28, 10, 1), reserva=0, message_id=5) == "obsoleta"          # la confirmación posterior ya no la reabre
    assert con.execute("SELECT message_id FROM entregas").fetchone()[0] is None


def test_a_send_skipped_before_the_network_does_not_consume_an_attempt_or_flag_uncertainty(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t", limite=U(28, 10, 1))
    lecturas = iter([U(28, 10), U(28, 10)])
    llamadas = []
    MEM.procesar(con, lambda: next(lecturas, U(28, 10, 2)), lambda t: llamadas.append(t) or {"estado": "enviado", "message_id": 1})
    fila = con.execute("SELECT estado, intentos, incierta FROM entregas").fetchone()
    assert llamadas == [] and fila["intentos"] == 0 and fila["incierta"] == 0 and fila["estado"] == "agotada"      # nunca salió, pero ya pasó la hora límite
    assert MEM.reclamar(con, U(28, 10, 3)) == [] and con.execute("SELECT estado, incierta FROM entregas").fetchone()[:] == ("agotada", 0)


def test_migration_ignores_an_unreadable_stored_deadline(tmp_path):
    ruta = tmp_path / "m.sqlite"
    con = MEM.abrir(ruta)
    eid = MEM.registrar(con, alerta(), U(28, 10), texto="t")["entrega_id"]
    con.execute("UPDATE entregas SET limite_utc='ilegible'")
    con.execute("UPDATE eventos SET alerta_json='{}'")
    con.close()
    con = MEM.abrir(ruta)
    assert con.execute("SELECT estado FROM entregas WHERE id=?", (eid,)).fetchone()[0] == "agotada"


def test_critical_level_is_written_with_its_accent_and_validated_that_way():
    h = hechos(nivel="critico")
    assert "Alerta crítica en" in A.plantilla(h) and A.validar(A.plantilla(h), h) == []
    assert "falta el nivel" in A.validar(A.plantilla(h).replace("crítica", "critica"), h)


def test_every_level_agrees_in_gender_with_alerta_and_the_validator_requires_it():
    esperado = {"bajo": "baja", "moderado": "media", "alto": "alta", "critico": "crítica"}
    for nivel, texto in esperado.items():
        h = hechos(nivel=nivel)
        t = A.plantilla(h)
        assert f"Alerta {texto} en Centro" in t and A.validar(t, h) == []
        assert "falta el nivel" in A.validar(t.replace(texto, nivel), h)


def test_template_puts_the_antecedent_last_and_the_prompt_asks_the_model_to_do_the_same():
    h = hechos()
    t = A.plantilla(h)
    assert t.rindex("Antecedente:") > t.index("Subir pago") and t.index("Vigilar:") < t.index("Antecedente:") and t.endswith("ratio 2,1.")
    assert "Sin antecedente comparable." in A.plantilla(hechos(antecedente=None)).split("Vigilar:")[1]
    assert "al final el antecedente" in A.prompt_para_modelo(h)[0]
    assert A.validar(" ".join(reversed([v[0] for v in A.oraciones(h).values()])), h) == []        # el validador sigue aceptando cualquier orden


# ---------------------------------------------------------------- décima revisión (revisión conjunta)
def test_an_escalation_whose_deadline_already_passed_does_not_replace_the_live_alert(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="a")                                       # plazo 11:30 local, vigente
    r2 = MEM.registrar(con, {**alerta(nivel="critico"), "hora_accion": "2024-03-28 04:01"}, U(28, 10, 1), texto="vencida")   # 04:01 local = 10:01 UTC, ya venció
    assert r2["tipo"] == "invalida"
    r3 = MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 2), texto="valida")
    assert r3["tipo"] == "escalada"                                                                        # la corrección posterior no queda silenciada
    estados = [r[0] for r in con.execute("SELECT estado FROM entregas ORDER BY id")]
    assert estados == ["reemplazada", "agotada", "pendiente"]
    assert "plazo vencido" in con.execute("SELECT ultimo_error FROM entregas WHERE id=?", (r2["entrega_id"],)).fetchone()[0]


def test_an_explicit_utc_offset_in_the_action_hour_is_respected(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    a = {**alerta(), "hora_accion": "2024-03-28T17:30:00+00:00"}
    r = MEM.registrar(con, a, U(28, 10), texto="t")
    lim = con.execute("SELECT limite_utc FROM entregas WHERE id=?", (r["entrega_id"],)).fetchone()[0]
    assert lim.startswith("2024-03-28T17:30:00")                                                           # no se pasa a 23:30 UTC
    assert MEM.procesar(con, MEM.fijo(U(28, 17, 31)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 0
    sin_zona = MEM.registrar(con, {**alerta(zona="B"), "hora_accion": "2024-03-28 11:30"}, U(28, 10), texto="t")
    assert con.execute("SELECT limite_utc FROM entregas WHERE id=?", (sin_zona["entrega_id"],)).fetchone()[0].startswith("2024-03-28T17:30:00")   # sin zona = Monterrey (UTC-6)


def test_a_release_after_another_consumer_took_over_still_returns_the_unsent_attempt(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    for ciclo in range(3):                                          # el consumidor A se demora, B recupera la reserva y A devuelve su intento
        t0 = U(28, 10, 10 * ciclo)
        a = MEM.reclamar(con, t0)[0]
        MEM.iniciar_envio(con, a["id"], a["reserva"], t0)
        t1 = t0 + dt.timedelta(minutes=3)                           # la reserva de A venció
        b = MEM.reclamar(con, t1)[0]
        assert b["reserva"] == a["reserva"] + 1 and b["incierta"] == 1
        assert MEM.liberar(con, a["id"], a["reserva"], t1) is True   # A no envió nada y devuelve su intento aunque B ya la tomó
        e = con.execute("SELECT estado, intentos FROM entregas").fetchone()
        assert e["estado"] != "agotada" and e["intentos"] == 0
        con.execute("UPDATE entregas SET estado='pendiente', proximo_intento_utc=? WHERE id=?", (MEM._iso(t1), a["id"]))
    assert MEM.casos_para_revision(con) == []


def test_a_release_with_no_matching_attempt_changes_nothing(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    a = MEM.reclamar(con, U(28, 10))[0]
    assert MEM.liberar(con, a["id"], a["reserva"], U(28, 10)) is False
    assert con.execute("SELECT intentos FROM entregas").fetchone()[0] == 0


def test_procesar_rejects_a_bare_datetime_so_a_frozen_clock_must_be_explicit(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    with pytest.raises(TypeError, match="fijo"):
        MEM.procesar(con, U(28, 10), lambda t: {"estado": "enviado", "message_id": 1})
    assert MEM.procesar(con, MEM.fijo(U(28, 10)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 0


def test_a_repeated_operator_acknowledgement_is_stored_once(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    r = MEM.registrar(con, alerta(), U(28, 10), texto="t")
    assert MEM.confirmar(con, r["episodio_id"], U(28, 10, 7)) is True
    assert MEM.confirmar(con, r["episodio_id"], U(28, 10, 7)) is False
    assert MEM.confirmar(con, r["episodio_id"], U(28, 10, 9), quien="otro") is True
    assert con.execute("SELECT COUNT(*) FROM confirmaciones").fetchone()[0] == 2


# ---------------------------------------------------------------- verificación de la décima revisión
def _tres_intentos_con_el_tercero_en_vuelo(con):
    """Dos rechazos de red a las 10:00 y 10:05 y un tercer consumidor que inicia a las 10:15 y se demora; plazo a las 10:30 (17:30 UTC... aquí 11:30 local)."""
    MEM.registrar(con, {**alerta(), "hora_accion": "2024-03-28 04:30"}, U(28, 10), texto="t")        # plazo 10:30 UTC
    for hora in (U(28, 10, 0), U(28, 10, 5)):
        e = MEM.reclamar(con, hora)[0]
        MEM.iniciar_envio(con, e["id"], e["reserva"], hora)
        MEM.marcar(con, e["id"], False, hora, "rechazo", reserva=e["reserva"])
        con.execute("UPDATE entregas SET proximo_intento_utc=? WHERE id=?", (MEM._iso(hora), e["id"]))
    t3 = U(28, 10, 15)
    e = MEM.reclamar(con, t3)[0]
    MEM.iniciar_envio(con, e["id"], e["reserva"], t3)
    return e


def test_a_delivery_closed_for_attempts_while_the_last_one_was_in_flight_reopens_if_that_attempt_never_left(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    e = _tres_intentos_con_el_tercero_en_vuelo(con)
    assert MEM.reclamar(con, U(28, 10, 17)) == []                                     # otro consumidor la ve con tres intentos y la cierra
    assert con.execute("SELECT estado FROM entregas").fetchone()[0] == "agotada"
    assert MEM.liberar(con, e["id"], e["reserva"], U(28, 10, 18)) is True              # el tercero nunca salió a la red y aún hay 12 minutos
    f = con.execute("SELECT estado, intentos FROM entregas").fetchone()
    assert f["estado"] == "pendiente" and f["intentos"] == 2 and MEM.casos_para_revision(con) == []
    assert len(MEM.reclamar(con, U(28, 10, 19))) == 1


def test_a_closed_delivery_is_not_reopened_after_its_deadline_or_if_the_attempt_was_marked(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    e = _tres_intentos_con_el_tercero_en_vuelo(con)
    MEM.reclamar(con, U(28, 10, 17))
    assert MEM.liberar(con, e["id"], e["reserva"], U(28, 10, 31)) is False            # el plazo ya pasó
    con2 = MEM.abrir(tmp_path / "n.sqlite")
    e2 = _tres_intentos_con_el_tercero_en_vuelo(con2)
    MEM.reclamar(con2, U(28, 10, 17))
    MEM.marcar(con2, e2["id"], False, U(28, 10, 18), "red", reserva=e2["reserva"])      # el tercero sí llegó a la red y falló
    assert MEM.liberar(con2, e2["id"], e2["reserva"], U(28, 10, 18)) is False
    assert con2.execute("SELECT estado FROM entregas").fetchone()[0] == "agotada"


def test_a_transmitted_attempt_cannot_be_released_even_if_its_reservation_changed(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    a = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10))
    b = MEM.reclamar(con, U(28, 10, 3))[0]                                              # la reserva de A venció y B la tomó
    assert MEM.marcar(con, a["id"], True, U(28, 10, 4), reserva=a["reserva"], message_id=5) == "enviada"    # A sí transmitió: queda enviada
    intentos = con.execute("SELECT intentos FROM entregas").fetchone()[0]
    assert MEM.liberar(con, a["id"], a["reserva"], U(28, 10, 4)) is False                # y ya no puede devolver ese intento
    assert con.execute("SELECT intentos FROM entregas").fetchone()[0] == intentos
    assert b["reserva"] == a["reserva"] + 1


def test_three_delayed_consumers_that_never_transmitted_leave_the_delivery_available(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(), "hora_accion": "2024-03-28 05:30"}, U(28, 10), texto="t")           # plazo 11:30 UTC
    consumidores = []
    for minuto in (0, 3, 6):                                    # cada uno inicia su envío y se demora más que la reserva
        e = MEM.reclamar(con, U(28, 10, minuto))[0]
        MEM.iniciar_envio(con, e["id"], e["reserva"], U(28, 10, minuto))
        consumidores.append(e)
    assert MEM.reclamar(con, U(28, 10, 9)) == [] and con.execute("SELECT estado, intentos FROM entregas").fetchone()[1] == 3
    for e in consumidores:
        assert MEM.liberar(con, e["id"], e["reserva"], U(28, 10, 10)) is True
    f = con.execute("SELECT estado, intentos, en_vuelo FROM entregas").fetchone()
    assert f["estado"] == "pendiente" and f["intentos"] == 0 and f["en_vuelo"] == "" and MEM.casos_para_revision(con) == []


# ---------------------------------------------------------------- última verificación de la revisión conjunta
def _tres_en_vuelo(con, limite_h="04:30"):
    MEM.registrar(con, {**alerta(), "hora_accion": f"2024-03-28 {limite_h}"}, U(28, 10), texto="t")       # plazo 10:30 UTC
    out = []
    for minuto in (0, 2):
        e = MEM.reclamar(con, U(28, 10, minuto))[0]
        MEM.iniciar_envio(con, e["id"], e["reserva"], U(28, 10, minuto))
        out.append(e)
    return out


def test_two_delayed_consumers_and_a_disabled_third_leave_the_delivery_available(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    a, b = _tres_en_vuelo(con)
    res = MEM.procesar(con, MEM.fijo(U(28, 10, 4)), lambda t: {"estado": "desactivado"})          # el tercero ve el envío desactivado
    assert res["rechazadas"] == 1 and con.execute("SELECT intentos FROM entregas").fetchone()[0] == 2
    assert MEM.liberar(con, a["id"], a["reserva"], U(28, 10, 5)) is True and MEM.liberar(con, b["id"], b["reserva"], U(28, 10, 5)) is True
    f = con.execute("SELECT estado, intentos, en_vuelo FROM entregas").fetchone()
    assert f["estado"] == "pendiente" and f["intentos"] == 0 and f["en_vuelo"] == ""
    assert MEM.procesar(con, MEM.fijo(U(28, 10, 6)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 1


def test_three_disabled_responses_never_exhaust_the_delivery(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(), "hora_accion": "2024-03-28 05:30"}, U(28, 10), texto="t")
    for minuto in (0, 5, 15):
        MEM.procesar(con, MEM.fijo(U(28, 10, minuto)), lambda t: {"estado": "desactivado"})
    assert con.execute("SELECT estado, intentos FROM entregas").fetchone()[:] == ("pendiente", 0)
    assert MEM.procesar(con, MEM.fijo(U(28, 10, 16)), lambda t: {"estado": "enviado", "message_id": 1})["enviadas"] == 1


def test_only_a_close_by_attempts_can_be_reopened_not_one_whose_error_text_looks_like_it(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(), "hora_accion": "2024-03-28 04:30"}, U(28, 10), texto="t")           # plazo 10:30 UTC
    a = MEM.reclamar(con, U(28, 10, 0))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10, 0))                                          # el primero se demora
    b = MEM.reclamar(con, U(28, 10, 3))[0]                                                               # su reserva (2 min) venció
    MEM.iniciar_envio(con, b["id"], b["reserva"], U(28, 10, 3))
    MEM.marcar(con, b["id"], False, U(28, 10, 26), "tres intentos previos", reserva=b["reserva"])         # sin tiempo para otro intento (10:31 pasa del plazo): cierre por plazo, no por intentos
    f = con.execute("SELECT estado, cierre FROM entregas").fetchone()
    assert f["estado"] == "agotada" and f["cierre"] == "sin_tiempo"
    assert MEM.liberar(con, a["id"], a["reserva"], U(28, 10, 27)) is False                               # el texto del error ya no la reabre
    assert con.execute("SELECT estado, cierre FROM entregas").fetchone()[:] == ("agotada", "sin_tiempo")


def test_releasing_after_the_deadline_closes_the_delivery_instead_of_reopening_it(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(), "hora_accion": "2024-03-28 04:30"}, U(28, 10), texto="t")
    e = MEM.reclamar(con, U(28, 10, 29))[0]
    MEM.iniciar_envio(con, e["id"], e["reserva"], U(28, 10, 29))
    assert MEM.liberar(con, e["id"], e["reserva"], U(28, 10, 31)) is True
    f = con.execute("SELECT estado, intentos, cierre FROM entregas").fetchone()
    assert (f["estado"], f["intentos"], f["cierre"]) == ("agotada", 0, "plazo")


def test_an_old_database_with_a_sending_row_keeps_its_attempt_releasable(tmp_path):
    import sqlite3
    ruta = tmp_path / "vieja.sqlite"
    con = MEM.abrir(ruta)
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    e = MEM.reclamar(con, U(28, 10))[0]
    con.execute("UPDATE entregas SET estado='enviando', intentos=1, reserva=1, en_vuelo=''")
    con.close()
    raw = sqlite3.connect(ruta)
    raw.execute("ALTER TABLE entregas DROP COLUMN en_vuelo")                                           # base creada antes de la columna
    raw.execute("ALTER TABLE entregas DROP COLUMN cierre")
    raw.commit()
    raw.close()
    nueva = MEM.abrir(ruta)
    assert nueva.execute("SELECT en_vuelo FROM entregas").fetchone()[0] == "1"
    assert MEM.liberar(nueva, e["id"], 1, U(28, 10, 1)) is True and nueva.execute("SELECT intentos FROM entregas").fetchone()[0] == 0


# ---------------------------------------------------------------- cuarta verificación: intentos en vuelo, migración intermedia
def test_an_attempt_still_in_flight_does_not_lengthen_the_wait_of_the_first_real_rejection(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(), "hora_accion": "2024-03-28 04:12"}, U(28, 10), texto="t")           # plazo 10:12 UTC
    a = MEM.reclamar(con, U(28, 10, 0))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10, 0))                                          # A se demora sin transmitir
    b = MEM.reclamar(con, U(28, 10, 3))[0]
    MEM.iniciar_envio(con, b["id"], b["reserva"], U(28, 10, 3))
    assert MEM.marcar(con, b["id"], False, U(28, 10, 3), "rechazo", reserva=b["reserva"]) == "fallida"  # un solo intento transmitido: reintento a las 10:08, no a las 10:13
    f = con.execute("SELECT estado, proximo_intento_utc, cierre FROM entregas").fetchone()
    assert f["proximo_intento_utc"].startswith("2024-03-28T10:08") and f["cierre"] is None
    assert MEM.liberar(con, a["id"], a["reserva"], U(28, 10, 4)) is True
    assert con.execute("SELECT intentos FROM entregas").fetchone()[0] == 1
    assert len(MEM.reclamar(con, U(28, 10, 8))) == 1


def _base_de_version_intermedia(ruta, estado, error, en_vuelo, intentos, reserva):
    import sqlite3
    con = MEM.abrir(ruta)
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    con.execute("UPDATE entregas SET estado=?, ultimo_error=?, en_vuelo=?, intentos=?, reserva=?, cierre=NULL", (estado, error, en_vuelo, intentos, reserva))
    con.commit()
    con.close()
    raw = sqlite3.connect(ruta)
    raw.execute("ALTER TABLE entregas DROP COLUMN cierre")                                                # base creada antes de la columna cierre
    raw.commit()
    raw.close()
    return MEM.abrir(ruta)


def test_a_database_from_the_previous_version_recovers_the_reason_for_an_exhausted_delivery(tmp_path):
    con = _base_de_version_intermedia(tmp_path / "v.sqlite", "agotada", " | tres intentos de red sin confirmación", "1,2,3", 3, 3)
    assert con.execute("SELECT cierre FROM entregas").fetchone()[0] == "intentos"
    for r in (1, 2, 3):                                                                                  # los tres consumidores demorados nunca transmitieron
        assert MEM.liberar(con, 1, r, U(28, 10, 11)) is True
    f = con.execute("SELECT estado, intentos, en_vuelo FROM entregas").fetchone()
    assert (f["estado"], f["intentos"], f["en_vuelo"]) == ("pendiente", 0, "")


def test_a_database_from_the_previous_version_keeps_the_attempt_of_a_row_being_sent(tmp_path):
    con = _base_de_version_intermedia(tmp_path / "v.sqlite", "enviando", None, "", 1, 3)
    assert con.execute("SELECT en_vuelo FROM entregas").fetchone()[0] == "3"
    assert MEM.liberar(con, 1, 3, U(28, 10, 1)) is True and con.execute("SELECT intentos FROM entregas").fetchone()[0] == 0


def test_deadline_and_out_of_time_closes_are_recovered_from_their_text(tmp_path):
    a = _base_de_version_intermedia(tmp_path / "a.sqlite", "agotada", "fuera de plazo: ya pasó la hora límite de ajuste del pago", "", 1, 1)
    b = _base_de_version_intermedia(tmp_path / "b.sqlite", "agotada", "x | sin tiempo para otro intento antes de la hora límite", "", 1, 1)
    assert a.execute("SELECT cierre FROM entregas").fetchone()[0] == "plazo" and b.execute("SELECT cierre FROM entregas").fetchone()[0] == "sin_tiempo"



# ---------------------------------------------------------------- revisión propia antes de la última verificación
def test_a_late_success_after_the_delivery_was_closed_or_reclaimed_is_recorded_and_not_resent(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(), "hora_accion": "2024-03-28 04:30"}, U(28, 10), texto="t")
    a = MEM.reclamar(con, U(28, 10, 0))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10, 0))
    b = MEM.reclamar(con, U(28, 10, 3))[0]                                              # otro consumidor toma la entrega
    assert MEM.marcar(con, a["id"], True, (U(28, 10, 3) + dt.timedelta(seconds=10)), reserva=a["reserva"], message_id=11) == "enviada"
    assert MEM.iniciar_envio(con, b["id"], b["reserva"], (U(28, 10, 3) + dt.timedelta(seconds=20))) is None        # b ya no transmite: no hay duplicado
    assert MEM.casos_para_revision(con) == [] and con.execute("SELECT message_id FROM entregas").fetchone()[0] == 11
    con2 = MEM.abrir(tmp_path / "n.sqlite")
    MEM.registrar(con2, {**alerta(), "hora_accion": "2024-03-28 04:30"}, U(28, 10), texto="t")
    for minuto in (0, 3, 6):
        e = MEM.reclamar(con2, U(28, 10, minuto))[0]
        MEM.iniciar_envio(con2, e["id"], e["reserva"], U(28, 10, minuto))
    MEM.reclamar(con2, U(28, 10, 9))                                                    # tres intentos contados: queda agotada
    assert MEM.marcar(con2, 1, True, (U(28, 10, 9) + dt.timedelta(seconds=30)), reserva=e["reserva"], message_id=12) == "enviada"
    assert MEM.casos_para_revision(con2) == []


def test_a_failure_or_a_success_without_message_id_from_an_old_reservation_still_cannot_close_the_delivery(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    a = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10))
    b = MEM.reclamar(con, U(28, 10, 3))[0]
    assert MEM.marcar(con, a["id"], False, (U(28, 10, 3) + dt.timedelta(seconds=10)), "red", reserva=a["reserva"]) == "obsoleta"
    with pytest.raises(ValueError):                                                                        # un éxito sin message_id no es una confirmación
        MEM.marcar(con, a["id"], True, (U(28, 10, 3) + dt.timedelta(seconds=20)), reserva=a["reserva"])
    assert con.execute("SELECT estado FROM entregas").fetchone()[0] == "reservada" and MEM.iniciar_envio(con, b["id"], b["reserva"], (U(28, 10, 3) + dt.timedelta(seconds=30))) is not None


def test_an_escalated_delivery_stays_replaced_even_if_the_old_attempt_succeeds_late(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="alto")
    a = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10))
    MEM.registrar(con, alerta(nivel="critico"), U(28, 10, 1), texto="critico")
    assert MEM.marcar(con, a["id"], True, (U(28, 10, 1) + dt.timedelta(seconds=30)), reserva=a["reserva"], message_id=7) == "reemplazada"
    assert [r[0] for r in con.execute("SELECT estado FROM entregas ORDER BY id")] == ["reemplazada", "pendiente"]



# ---------------------------------------------------------------- verificación tras la revisión propia
def test_a_confirmation_needs_a_real_integer_message_id(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    a = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10))
    for malo in (None, False, True, "5", 5.0):
        with pytest.raises(ValueError):
            MEM.marcar(con, a["id"], True, U(28, 10, 1), reserva=a["reserva"], message_id=malo)
    assert con.execute("SELECT estado FROM entregas").fetchone()[0] == "enviando"


def test_a_slow_send_does_not_let_the_next_reservation_expire(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(zona="A"), "hora_accion": "2024-03-28 04:10"}, U(28, 10), texto="a")     # plazo 10:10 UTC
    MEM.registrar(con, {**alerta(zona="B"), "hora_accion": "2024-03-28 04:04"}, U(28, 10), texto="b")     # plazo 10:04 UTC
    reloj = {"t": U(28, 10)}
    enviados = []

    def lento(texto):
        enviados.append((texto, reloj["t"]))
        reloj["t"] += dt.timedelta(minutes=2, seconds=6)                                                  # el primer envío tarda más que una reserva
        return {"estado": "enviado", "message_id": len(enviados)}
    res = MEM.procesar(con, lambda: reloj["t"], lento)
    assert res["enviadas"] == 2 and res["omitidas"] == 0 and {r[0] for r in con.execute("SELECT estado FROM entregas")} == {"enviada"}


def test_releasing_an_untransmitted_attempt_on_an_already_sent_delivery_returns_it(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(), U(28, 10), texto="t")
    a = MEM.reclamar(con, U(28, 10))[0]
    MEM.iniciar_envio(con, a["id"], a["reserva"], U(28, 10))
    b = MEM.reclamar(con, U(28, 10, 3))[0]
    MEM.iniciar_envio(con, b["id"], b["reserva"], U(28, 10, 3))
    assert MEM.marcar(con, a["id"], True, U(28, 10, 3), reserva=a["reserva"], message_id=4) == "enviada"
    assert MEM.liberar(con, b["id"], b["reserva"], U(28, 10, 4)) is True
    assert con.execute("SELECT estado, intentos, en_vuelo FROM entregas").fetchone()[:] == ("enviada", 1, "")
    assert MEM.liberar(con, b["id"], b["reserva"], U(28, 10, 4)) is False



def test_an_alert_that_never_left_does_not_suppress_the_next_one_of_the_same_level(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, {**alerta(nivel="alto"), "hora_accion": "2024-03-28 04:01"}, U(28, 10), texto="primera")       # plazo 10:01 UTC
    MEM.procesar(con, MEM.fijo(U(28, 10)), lambda t: {"estado": "desactivado"})                                         # envío desactivado
    MEM.reclamar(con, U(28, 10, 2))                                                                                      # venció sin salir
    assert con.execute("SELECT estado, intentos FROM entregas").fetchone()[:] == ("agotada", 0)
    r = MEM.registrar(con, {**alerta(nivel="alto"), "hora_accion": "2024-03-28 05:00"}, U(28, 10, 2), texto="segunda")
    assert r["tipo"] == "escalada" and r["entrega_id"] is not None
    assert con.execute("SELECT estado FROM entregas WHERE id=?", (r["entrega_id"],)).fetchone()[0] == "pendiente"


def test_an_alert_that_was_transmitted_still_suppresses_a_repetition(tmp_path):
    con = MEM.abrir(tmp_path / "m.sqlite")
    MEM.registrar(con, alerta(nivel="alto"), U(28, 10), texto="primera")
    MEM.procesar(con, MEM.fijo(U(28, 10)), lambda t: {"estado": "enviado", "message_id": 1})
    assert MEM.registrar(con, alerta(nivel="alto"), U(28, 10, 5), texto="segunda")["tipo"] == "repetida"
