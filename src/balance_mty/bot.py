"""Bot continuo: repite la orden de entrega cada pocos minutos, guarda un registro local de cada ciclo y, con Telegram activado,
envía un mensaje de inicio, un resumen periódico y un mensaje de cierre. Se detiene con Ctrl+C o al cumplir --duracion-h.

Uso: python -m balance_mty.bot --xlsx RUTA --activar [--cada-min 10] [--resumen-cada-min 60] [--resumen-diario 23:00] [--duracion-h 0]

A la hora de --resumen-diario (hora de Monterrey) envía un mensaje consolidado del día: alertas por zona, nivel, ratio proyectado y
el resultado observado. Sin telemetría de pedidos y repartidores del día, el resultado real queda pendiente y el cierre se guarda
en out/bot/cierres/ para conciliarlo después.
Sin --activar corre igual pero nada sale a Telegram. El token y el chat se leen del entorno y nunca se imprimen."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import traceback
from pathlib import Path

from . import cierre as CI
from . import entrega as EN
from . import memoria as MEM
from . import telegram as T
from . import vivo as V
from .memoria import TZ_MTY

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
NIVEL_PLURAL = {"bajo": "bajas", "moderado": "medias", "alto": "altas", "critico": "críticas"}
ORDEN_NIVEL = {"bajo": 0, "moderado": 1, "alto": 2, "critico": 3}

PREFIJO_ENSAYO = "[Ensayo en vivo] "


def _hora_mty(t: dt.datetime) -> str:
    return t.astimezone(TZ_MTY).strftime("%H:%M")


def resumir(ciclo: int, codigo: int, res: dict | None) -> dict:
    """Fila del registro local de un ciclo, sin textos completos ni credenciales."""
    if res is None:
        return {"ciclo": ciclo, "codigo": codigo}
    c = res.get("ciclo", {})
    return {"ciclo": ciclo, "codigo": codigo, "alertas": res.get("alertas_recibidas", 0), "sin_margen": res.get("sin_margen_para_actuar", 0),
            "pospuestas": len(res.get("pospuestas_al_siguiente_ciclo", [])),
            "registradas": {t: sum(1 for r in res.get("registradas", []) if r.get("tipo") == t) for t in ("nueva", "escalada", "repetida", "atrasada", "invalida", "no_enviada")},
            "enviadas": c.get("enviadas", 0), "rechazadas": c.get("rechazadas", 0), "inciertas": c.get("inciertas", 0),
            "obsoletas": c.get("obsoletas", 0), "pendientes": len(res.get("pendientes", [])), "para_revision": len(res.get("casos_para_revision", [])),
            "incidencias": len(res.get("incidencias", [])), "desfase_s": res.get("desfase_del_reloj_s"), "textos": len(res.get("textos", []))}


def texto_resumen(filas: list[dict], desde: dt.datetime, hasta: dt.datetime) -> str:
    ok = [f for f in filas if f["codigo"] == 0]
    fallidos = len(filas) - len(ok)
    s = lambda k: sum(f.get(k, 0) for f in ok)                                                     # noqa: E731
    ultimo = ok[-1] if ok else {}
    return (f"[Registro] {_hora_mty(desde)} a {_hora_mty(hasta)} Monterrey: {len(filas)} ciclos ({fallidos} sin ejecutar). "
            f"Alertas evaluadas {s('alertas')}, sin margen {s('sin_margen')}, mensajes enviados {s('enviadas')}, "
            f"rechazados {s('rechazadas')}, inciertos {s('inciertas')}. Pendientes {ultimo.get('pendientes', 0)}, "
            f"para revisión {ultimo.get('para_revision', 0)}, incidencias de clima {s('incidencias')}.")


def _num(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}".replace(".", ",")


def cierre_del_dia(db: str, dia: dt.date, observados: dict | None = None) -> dict:
    """Cierre del día con la memoria del bot y los pronósticos guardados junto a ella."""
    con_mem = MEM.abrir(db)
    res = CI.cerrar_dia(con_mem, V.init_store(str(Path(db).with_name("pronosticos.sqlite"))), dia, observados or {})
    enviados = con_mem.execute("SELECT count(*) FROM entregas en JOIN eventos e ON e.id = en.evento_id "
                               "WHERE en.estado = 'enviada' AND json_extract(e.alerta_json, '$.fecha') = ?", (dia.isoformat(),)).fetchone()[0]
    proyectado = {}
    for (aj,) in con_mem.execute("SELECT alerta_json FROM eventos ORDER BY id"):
        x = json.loads(aj)
        if x.get("fecha") == dia.isoformat() and x.get("ratio_proyectado") is not None:
            proyectado[(x["zona"], x["hora"])] = x["ratio_proyectado"]
    for f in res["alertas"]:
        f["ratio_proyectado"] = proyectado.get((f["zona"], f["hora"]))
    res["resumen"]["mensajes_enviados"] = enviados
    return res


def texto_resumen_diario(res: dict) -> str:
    dia = dt.date.fromisoformat(res["fecha"])
    cab = f"[Resumen diario] {DIAS[dia.weekday()].capitalize()} {dia.day} {MESES[dia.month - 1]}, Monterrey."
    unicas = [f for f in res["alertas"] if f["cuenta_en_resumen"]]
    if not unicas:
        return cab + " Sin alertas en el día."
    nivel = {}
    for f in res["alertas"]:                                            # nivel más alto alcanzado por cada zona-hora
        k = (f["zona"], f["hora"])
        if ORDEN_NIVEL.get(f["nivel"], -1) > ORDEN_NIVEL.get(nivel.get(k), -1):
            nivel[k] = f["nivel"]
    cuenta = {}
    for n in nivel.values():
        cuenta[n] = cuenta.get(n, 0) + 1
    niveles = ", ".join(f"{cuenta[n]} {NIVEL_PLURAL[n]}" for n in sorted(cuenta, key=lambda n: -ORDEN_NIVEL[n]))
    zonas = len({f["zona"] for f in unicas})
    top = sorted((f for f in unicas if f.get("ratio_proyectado") is not None), key=lambda f: -f["ratio_proyectado"])[:3]
    riesgo = "; ".join(f"{f['zona']} {f['hora']:02d}:00 ratio ~{_num(f['ratio_proyectado'])}" for f in top)
    r = res["resumen"]
    if r["con_resultado"]:
        real = (f"Real frente a proyectado: {r['aciertos']} saturadas de {r['con_resultado']} con dato, {r['falsas_alarmas']} sin saturar, "
                f"{r['omitidos']} saturaciones sin alerta, {r['pendientes']} pendientes.")
    else:
        real = "Real frente a proyectado: pendiente, sin telemetría de pedidos y repartidores del día; queda guardado para conciliar."
    return (f"{cab} Alertas: {len(unicas)} zonas-hora en {zonas} zonas ({niveles}); {r['mensajes_enviados']} mensajes enviados. "
            + (f"Mayor riesgo proyectado: {riesgo}. " if riesgo else "") + real)


def main(argv=None, enviar=None, fetcher=None, reloj=None, dormir=time.sleep, max_ciclos: int | None = None) -> int:
    ap = EN.parser()
    ap.description = "Bot continuo de alertas (Telegram desactivado salvo --activar)"
    ap.add_argument("--cada-min", type=float, default=10.0, help="minutos entre ciclos")
    ap.add_argument("--resumen-cada-min", type=float, default=60.0, help="minutos entre resúmenes a Telegram; 0 los desactiva")
    ap.add_argument("--resumen-diario", default="23:00", help="hora de Monterrey (HH:MM) del resumen diario; 'no' lo desactiva")
    ap.add_argument("--duracion-h", type=float, default=0.0, help="horas que corre antes de detenerse; 0 sin límite")
    ap.add_argument("--registro", default="out/bot/registro.jsonl")
    ap.add_argument("--sin-marca", action="store_true", help=f"no antepone {PREFIJO_ENSAYO.strip()} a las alertas")
    a = ap.parse_args(argv)
    if a.ejemplo:
        print("El bot continuo corre en vivo; para una alerta de ejemplo usa balance_mty.entrega --ejemplo.", file=sys.stderr)
        return 2
    if a.activar and not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        print("Con --activar se necesitan TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en el entorno.", file=sys.stderr)
        return 2
    if a.cada_min < 1:
        print("--cada-min debe ser al menos 1.", file=sys.stderr)
        return 2
    hora_rd = None
    if a.resumen_diario.lower() != "no":
        try:
            hora_rd = dt.time.fromisoformat(a.resumen_diario)
        except ValueError:
            print("--resumen-diario debe ser HH:MM o 'no'.", file=sys.stderr)
            return 2
    if not a.sin_marca and not a.prefijo:
        a.prefijo = PREFIJO_ENSAYO
    a.db = a.db or "out/bot/memoria.sqlite"
    reloj = reloj or (lambda: dt.datetime.now(dt.timezone.utc))
    mandar = enviar or T.enviar
    registro = Path(a.registro)
    registro.parent.mkdir(parents=True, exist_ok=True)
    marca_rd = registro.parent / "resumen_diario_enviado.txt"           # sobrevive a reinicios: un resumen por día
    ultimo_rd = marca_rd.read_text(encoding="utf-8").strip() if marca_rd.exists() else ""

    def aviso(texto: str):
        if a.activar and texto:
            try:
                mandar(texto, activado=True)
            except Exception as e:                                         # un aviso fallido no detiene el bot
                print(f"Aviso no enviado: {type(e).__name__}", file=sys.stderr)

    inicio = reloj()
    fin = inicio + dt.timedelta(hours=a.duracion_h) if a.duracion_h > 0 else None
    ultimo_resumen, pendientes_resumen = inicio, []
    aviso(f"[Registro] Bot iniciado a las {_hora_mty(inicio)} Monterrey: un ciclo cada {a.cada_min:g} min"
          + (f", resumen cada {a.resumen_cada_min:g} min" if a.resumen_cada_min > 0 else "")
          + (f", hasta las {_hora_mty(fin)}" if fin else "") + ".")
    print(f"Bot iniciado. Registro en {registro}. Ctrl+C para detener.", flush=True)
    ciclo, motivo = 0, "detenido"
    try:
        while True:
            ciclo += 1
            t0 = reloj()
            try:
                codigo, res = EN.ejecutar(a, enviar=enviar, fetcher=fetcher, reloj=reloj)
                fila = resumir(ciclo, codigo, res)
            except Exception as e:                                          # un ciclo fallido se registra y el bot sigue
                fila = {"ciclo": ciclo, "codigo": 1, "error": type(e).__name__}
                traceback.print_exc()
            fila["inicio_utc"] = t0.isoformat(timespec="seconds")
            with registro.open("a", encoding="utf-8") as f:
                f.write(json.dumps(fila, ensure_ascii=False) + "\n")
            print(f"{_hora_mty(t0)} ciclo {ciclo}: " + json.dumps({k: v for k, v in fila.items() if k not in ('inicio_utc', 'registradas')}, ensure_ascii=False), flush=True)
            pendientes_resumen.append(fila)
            if fila["codigo"] == 2:                                         # error de configuración: repetir no lo arregla
                motivo = "error de configuración"
                break
            ahora = reloj()
            if a.resumen_cada_min > 0 and ahora - ultimo_resumen >= dt.timedelta(minutes=a.resumen_cada_min):
                aviso(texto_resumen(pendientes_resumen, ultimo_resumen, ahora))
                ultimo_resumen, pendientes_resumen = ahora, []
            local = ahora.astimezone(TZ_MTY)
            if hora_rd and local.time() >= hora_rd and ultimo_rd != local.date().isoformat():
                try:
                    res_dia = cierre_del_dia(a.db, local.date())
                    carpeta = registro.parent / "cierres"
                    carpeta.mkdir(exist_ok=True)
                    (carpeta / f"cierre_{res_dia['fecha']}.json").write_text(json.dumps(res_dia, ensure_ascii=False, indent=1), encoding="utf-8")
                    aviso(texto_resumen_diario(res_dia))
                except Exception as e:                                      # el resumen fallido no detiene el bot
                    print(f"Resumen diario no generado: {type(e).__name__}", file=sys.stderr)
                ultimo_rd = local.date().isoformat()
                marca_rd.write_text(ultimo_rd, encoding="utf-8")
            if (max_ciclos and ciclo >= max_ciclos) or (fin and ahora >= fin):
                motivo = "fin del periodo"
                break
            espera = a.cada_min * 60 - (ahora - t0).total_seconds()
            dormir(max(espera, 5))
    except KeyboardInterrupt:
        motivo = "detenido con Ctrl+C"
    ahora = reloj()
    if pendientes_resumen and a.resumen_cada_min > 0:
        aviso(texto_resumen(pendientes_resumen, ultimo_resumen, ahora))
    aviso(f"[Registro] Bot {motivo} a las {_hora_mty(ahora)} Monterrey tras {ciclo} ciclos.")
    print(f"Bot {motivo} tras {ciclo} ciclos.")
    return 0 if motivo != "error de configuración" else 2


if __name__ == "__main__":
    raise SystemExit(main())
