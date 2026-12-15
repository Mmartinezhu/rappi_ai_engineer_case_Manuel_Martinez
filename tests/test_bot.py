import datetime as dt
import json

from balance_mty import bot as B
from balance_mty import entrega as EN

XLSX = __file__          # cualquier archivo existente: ejecutar está sustituido


def _reloj():
    t = {"v": dt.datetime(2024, 3, 28, 18, 0, tzinfo=dt.timezone.utc)}
    return t, (lambda: t["v"]), (lambda s: t.__setitem__("v", t["v"] + dt.timedelta(seconds=s)))


def _res(enviadas=1):
    return {"alertas_recibidas": 3, "sin_margen_para_actuar": 1, "pospuestas_al_siguiente_ciclo": [],
            "registradas": [{"tipo": "nueva"}], "ciclo": {"enviadas": enviadas, "rechazadas": 0, "inciertas": 0, "obsoletas": 0},
            "pendientes": [], "casos_para_revision": [], "incidencias": [], "desfase_del_reloj_s": 0, "textos": ["t"]}


def test_runs_cycles_logs_them_and_sends_start_summary_and_end(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    vistos = []

    def ejecutar(a, enviar=None, fetcher=None, reloj=None):
        vistos.append(a.prefijo)
        return 0, _res()
    monkeypatch.setattr(EN, "ejecutar", ejecutar)
    t, reloj, dormir = _reloj()
    mensajes = []
    reg = tmp_path / "r.jsonl"
    cod = B.main(["--xlsx", XLSX, "--activar", "--cada-min", "10", "--resumen-cada-min", "20", "--registro", str(reg)],
                 enviar=lambda texto, activado: mensajes.append((texto, activado)) or {"estado": "enviado", "message_id": 1},
                 reloj=reloj, dormir=dormir, max_ciclos=4)
    assert cod == 0 and vistos == [B.PREFIJO_ENSAYO] * 4
    filas = [json.loads(x) for x in reg.read_text(encoding="utf-8").splitlines()]
    assert [f["ciclo"] for f in filas] == [1, 2, 3, 4] and filas[0]["enviadas"] == 1
    textos = [m[0] for m in mensajes]
    assert textos[0].startswith("[Registro] Bot iniciado") and textos[-1].startswith("[Registro] Bot fin del periodo")
    assert sum(x.startswith("[Registro] 12:") for x in textos) == 2 and all(m[1] for m in mensajes)
    assert "3 ciclos" in textos[1] and "mensajes enviados 3" in textos[1] and "1 ciclos" in textos[2]


def test_without_activar_nothing_goes_to_telegram(monkeypatch, tmp_path):
    monkeypatch.setattr(EN, "ejecutar", lambda a, **k: (0, _res()))
    t, reloj, dormir = _reloj()
    mensajes = []
    B.main(["--xlsx", XLSX, "--registro", str(tmp_path / "r.jsonl")], enviar=lambda texto, activado: mensajes.append(texto),
           reloj=reloj, dormir=dormir, max_ciclos=3)
    assert mensajes == []


def test_a_failing_cycle_is_logged_and_the_bot_continues(monkeypatch, tmp_path):
    llamadas = {"n": 0}

    def ejecutar(a, **k):
        llamadas["n"] += 1
        if llamadas["n"] == 1:
            raise OSError("red")
        return (3, None) if llamadas["n"] == 2 else (0, _res())
    monkeypatch.setattr(EN, "ejecutar", ejecutar)
    t, reloj, dormir = _reloj()
    reg = tmp_path / "r.jsonl"
    B.main(["--xlsx", XLSX, "--registro", str(reg)], reloj=reloj, dormir=dormir, max_ciclos=3)
    filas = [json.loads(x) for x in reg.read_text(encoding="utf-8").splitlines()]
    assert [f["codigo"] for f in filas] == [1, 3, 0] and filas[0]["error"] == "OSError"


def test_a_configuration_error_stops_the_bot(monkeypatch, tmp_path):
    monkeypatch.setattr(EN, "ejecutar", lambda a, **k: (2, None))
    t, reloj, dormir = _reloj()
    assert B.main(["--xlsx", XLSX, "--registro", str(tmp_path / "r.jsonl")], reloj=reloj, dormir=dormir, max_ciclos=5) == 2


def test_the_cycle_waits_the_remaining_interval(monkeypatch, tmp_path):
    t, reloj, dormir = _reloj()

    def ejecutar(a, **k):
        t["v"] += dt.timedelta(minutes=2)                      # el ciclo tarda dos minutos
        return 0, _res()
    monkeypatch.setattr(EN, "ejecutar", ejecutar)
    esperas = []
    B.main(["--xlsx", XLSX, "--registro", str(tmp_path / "r.jsonl")], reloj=reloj, dormir=lambda s: esperas.append(s) or dormir(s), max_ciclos=3)
    assert esperas == [480, 480]


def test_activar_without_credentials_stops_before_anything(monkeypatch, tmp_path):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    llamadas = []
    monkeypatch.setattr(EN, "ejecutar", lambda a, **k: llamadas.append(1) or (0, _res()))
    reg = tmp_path / "r.jsonl"
    assert B.main(["--xlsx", XLSX, "--activar", "--registro", str(reg)], enviar=lambda *x, **k: llamadas.append(2)) == 2
    assert llamadas == [] and not reg.exists()


def test_daily_summary_is_sent_once_at_the_configured_hour_and_survives_a_restart(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(EN, "ejecutar", lambda a, **k: (0, _res()))
    mensajes = []
    args = ["--xlsx", XLSX, "--activar", "--cada-min", "10", "--resumen-cada-min", "0", "--registro", str(tmp_path / "r.jsonl"),
            "--db", str(tmp_path / "m.sqlite")]
    for _ in range(2):                                                 # segundo arranque el mismo día: no repite el resumen
        t = {"v": dt.datetime(2024, 3, 29, 4, 50, tzinfo=dt.timezone.utc)}          # 22:50 en Monterrey
        B.main(args, enviar=lambda texto, activado: mensajes.append(texto), reloj=lambda: t["v"],
               dormir=lambda s: t.__setitem__("v", t["v"] + dt.timedelta(seconds=s)), max_ciclos=4)
    diarios = [m for m in mensajes if m.startswith("[Resumen diario]")]
    assert diarios == ["[Resumen diario] Jueves 28 mar, Monterrey. Sin alertas en el día."]
    assert (tmp_path / "cierres" / "cierre_2024-03-28.json").exists()


def test_daily_summary_text_counts_levels_and_marks_real_result_pending():
    alertas = [{"zona": "A", "hora": 13, "nivel": "alto", "cuenta_en_resumen": True, "ratio_proyectado": 2.1},
               {"zona": "A", "hora": 13, "nivel": "critico", "cuenta_en_resumen": False, "ratio_proyectado": 2.1},
               {"zona": "B", "hora": 20, "nivel": "moderado", "cuenta_en_resumen": True, "ratio_proyectado": 1.9}]
    res = {"fecha": "2024-03-28", "alertas": alertas,
           "resumen": {"con_resultado": 0, "pendientes": 2, "aciertos": 0, "falsas_alarmas": 0, "omitidos": 0, "mensajes_enviados": 2}}
    t = B.texto_resumen_diario(res)
    assert "2 zonas-hora en 2 zonas (1 críticas, 1 medias); 2 mensajes enviados" in t
    assert "A 13:00 ratio ~2,1; B 20:00 ratio ~1,9" in t and "pendiente" in t
    res["resumen"].update(con_resultado=2, pendientes=0, aciertos=1, falsas_alarmas=1, omitidos=3)
    assert "1 saturadas de 2 con dato, 1 sin saturar, 3 saturaciones sin alerta" in B.texto_resumen_diario(res)
