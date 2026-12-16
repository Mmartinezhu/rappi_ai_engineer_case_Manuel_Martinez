"""Uso: python -m balance_mty.etapa4 [--xlsx RUTA] [--out resultados/etapa4] [--dia 2024-03-28]

Reproducción histórica de punta a punta con la lluvia del libro como clima conocido (simulación): alertas del motor,
redacción con plantilla y validador, memoria persistente con reinicio y reintentos de entrega, y cierre diario.
Telegram permanece desactivado: la entrega se simula con un remitente local que falla y luego tiene éxito.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from dataclasses import asdict
from html import escape
from pathlib import Path

from . import agente as A
from . import cierre as C
from . import evaluar as E
from . import geo
from . import memoria as MEM
from . import motor as M
from . import niveles as N
from . import reglas_v2 as R2
from . import telegram as T
from . import vivo_v2 as W
from . import vivo as V
from .etapa3 import near_zones
from .records import load_records

TZ_MTY = dt.timezone(dt.timedelta(hours=-6))              # Monterrey sin horario de verano desde 2022


def _utc(local_naive: dt.datetime) -> dt.datetime:
    return local_naive.replace(tzinfo=TZ_MTY).astimezone(dt.timezone.utc)


def ejecutar(recs, train, model, tau, near, dia: dt.date, out: Path, generador=None, max_modelo: int = 0, proveedor: str | None = None,
             extra=None, reglas=None, antecedente_r2=None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for f in ("memoria.sqlite", "pronosticos.sqlite"):
        (out / f).unlink(missing_ok=True)
    mem, pron = MEM.abrir(out / "memoria.sqlite"), V.init_store(out / "pronosticos.sqlite")
    catalogo = sorted({r.zone for r in train})
    dia_recs = {(r.zone, r.hour): r for r in recs if r.date == dia}

    alertas = []
    for h in range(24):
        for z in catalogo:
            r = dia_recs[(z, h)]
            a = M.make_alert(model, tau, z, dia, h, r.rain, "libro (clima conocido)", V.DEFAULT_LEAD_MIN, near.get(z, []))
            d = asdict(a) if a else None
            if extra is not None:                          # reglas-v2: R2 se suma a la v1; sin ella el comportamiento es el de la v1
                d = extra(z, dia, h, r.rain, "libro (clima conocido)", V.DEFAULT_LEAD_MIN, near.get(z, []), d)
            if d and d["nivel"] != "sin_estimacion":
                alertas.append((d, r))
    if extra is not None:
        W.zonas_cercanas_con_r2([d for d, _ in alertas], near)
    alertas.sort(key=lambda x: (x[0]["hora_accion"], x[0]["zona"]))

    textos, n_modelo_simulado = [], 0
    for a, r in alertas:
        d = a
        # el motor corre cada hora: la alerta se emite en la hora en punto anterior a la hora de acción (aquí 30 minutos antes),
        # para que el operador tenga margen; el pronóstico vigente es la lluvia del libro (simulación)
        ahora = _utc(dt.datetime.fromisoformat(a["hora_accion"]).replace(minute=0))
        pron.execute("INSERT OR REPLACE INTO pronosticos VALUES (?,?,?,?,?,?,?)",
                     (ahora.isoformat(), a["zona"], "libro (clima conocido)", 0.0, 0.0, f"{a["fecha"]}T{a["hora"]:02d}:00", r.rain))
        b, g = M.block_of(a["hora"]), a["grupo_lluvia"]
        if antecedente_r2 is not None and "reglas-v2:R2" in a.get("reglas_activas", []):
            ant = antecedente_r2(a["zona"], dia)                  # la alerta de R2 se compara con eventos de lluvia sin refuerzo, no con cualquier hora saturada
        else:
            ant = A.buscar_antecedente(train, a["zona"], b, g, M.block_of, M.rain_group, antes_de=dia)
        h = A.hechos_desde_alerta(d, ant, catalogo)
        usar_modelo = generador is not None and len(textos) < max_modelo       # tope de mensajes redactados con el modelo
        red = A.redactar(h, generador=generador if usar_modelo else None)
        c = N.cortes(model, a["zona"], tau)
        textos.append({"zona": a["zona"], "hora": a["hora"], "nivel_global": a.get("nivel_general", a["nivel"]),
                       "nivel_local": a["nivel"] if extra is not None else N.nivel_local(a["p"], c), "regla": a.get("regla"),
                       "texto": red["texto"], "origen": red["origen"], "palabras": red["palabras"],
                       "errores_validacion": A.validar(red["texto"], h), "motivo_respaldo": red["motivo_respaldo"], "texto_rechazado": red.get("texto_rechazado"),
                       "errores_modelo": red["errores_validacion"], "modelo_solicitado": bool(usar_modelo),
                       "lectura_larga": red["lectura_larga"], "alerta": d, "ahora_utc": ahora.isoformat()})
    pron.commit()

    # memoria y entrega, intercaladas en orden temporal: cada alerta se registra en su hora y cada ciclo de cinco minutos envía lo debido.
    # El primer intento de cada mensaje lo rechaza Telegram simulado y el segundo tiene éxito; Telegram real permanece desactivado.
    mitad = len(textos) // 2
    tipos = {}
    enviados, fallos, fuera_de_plazo = 0, 0, 0
    vistos, ids = set(), {"n": 0}                  # un identificador de mensaje distinto por confirmación
    ciclo = None

    def enviar_simulado(texto):
        nonlocal fallos, fuera_de_plazo
        if texto not in vistos and "Posible reenvío" not in texto:
            vistos.add(texto)
            fallos += 1
            raise T.TelegramError("simulación de rechazo de red", incierto=False)
        ref = int(texto.rsplit("[ref. ", 1)[1].rstrip("]"))
        lim = mem.execute("SELECT limite_utc FROM entregas WHERE id=?", (ref,)).fetchone()[0]
        fuera_de_plazo += bool(lim and ciclo.isoformat() >= dt.datetime.fromisoformat(lim).isoformat())   # el envío exitoso cae tras la hora de acción
        ids["n"] += 1
        return {"estado": "enviado", "message_id": ids["n"]}
    ahoras = [dt.datetime.fromisoformat(t["ahora_utc"]) for t in textos]
    fin = (ahoras[-1] + dt.timedelta(hours=3)) if ahoras else dt.datetime.now(dt.timezone.utc)
    ciclo, idx = (ahoras[0] if ahoras else fin), 0
    while ciclo <= fin:
        while idx < len(textos) and ahoras[idx] <= ciclo:
            t = textos[idx]
            if idx == mitad:
                mem.close()
                mem = MEM.abrir(out / "memoria.sqlite")                   # cierre y reapertura de la conexión: el estado se recupera del disco
            res = MEM.registrar(mem, t["alerta"], ahoras[idx], texto=t["texto"])      # el plazo es la hora de acción de la alerta
            t["episodio_id"], t["evento"], t["entrega_id"] = res["episodio_id"], res["tipo"], res["entrega_id"]
            tipos[res["tipo"]] = tipos.get(res["tipo"], 0) + 1
            idx += 1
        enviados += MEM.procesar(mem, MEM.fijo(ciclo), enviar_simulado)["enviadas"]
        ciclo += dt.timedelta(minutes=5)
    estados = {r[0]: r[1] for r in mem.execute("SELECT estado, COUNT(*) FROM entregas GROUP BY estado")}

    # confirmación del operador: se simula en la mitad de los episodios, con retraso fijo (propuesta ilustrativa)
    eps = [r[0] for r in mem.execute("SELECT id FROM episodios ORDER BY id")]
    for i, eid in enumerate(eps):
        if i % 2 == 0:
            ab = dt.datetime.fromisoformat(mem.execute("SELECT abierto_utc FROM episodios WHERE id=?", (eid,)).fetchone()[0])
            MEM.confirmar(mem, eid, ab + dt.timedelta(minutes=7))
    metricas = MEM.metricas_operador(mem)

    cierre_sin_telemetria = C.cerrar_dia(mem, pron, dia, {})
    cierre_historico = C.cerrar_dia(mem, pron, dia, {k: v for k, v in dia_recs.items()})
    niveles = {z: N.cortes(model, z, tau) for z in catalogo}
    res = {"fecha": str(dia), "tau": tau, "reglas": reglas or {"base": M.VERSION}, "alertas_generadas": len(textos), "eventos_de_memoria": tipos,
           "entrega": {"enviadas_en_simulacion": enviados, "fallos_simulados": fallos, "estados": estados, "enviadas_fuera_de_plazo": fuera_de_plazo,
                       "telegram_real": T.enviar("prueba", activado=False)},
           "metricas_operador_simulado": metricas, "cierre_sin_telemetria": cierre_sin_telemetria["resumen"],
           "cierre_con_reproduccion_historica": cierre_historico["resumen"], "niveles_locales": niveles,
           "mensajes": textos, "cierre_detalle": cierre_historico,
           "validacion": {"mensajes": len(textos), "con_errores": sum(bool(t["errores_validacion"]) for t in textos),
                          "palabras_max": max((t["palabras"] for t in textos), default=0),
                          "origen_plantilla": sum(t["origen"] == "plantilla" for t in textos),
                          "origen_modelo": sum(t["origen"] == "modelo" for t in textos),
                          "modelo_solicitado": sum(t["modelo_solicitado"] for t in textos), "proveedor_modelo": proveedor,
                          "lectura_larga": sum(t["lectura_larga"] for t in textos)}}
    mem.close()
    pron.close()
    return res


def pagina(r: dict) -> str:
    def tabla(cab, filas):
        return "<table><tr>" + "".join(f"<th>{escape(c)}</th>" for c in cab) + "</tr>" + "".join(
            "<tr>" + "".join(f"<td>{escape(str(x))}</td>" for x in f) + "</tr>" for f in filas) + "</table>"
    largos = sum(m["palabras"] > 40 for m in r["mensajes"])
    n_modelo = sum(m.get("origen") == "modelo" for m in r["mensajes"])
    v, e, cs, ch = r["validacion"], r["entrega"], r["cierre_sin_telemetria"], r["cierre_con_reproduccion_historica"]
    ej = [[m["zona"], f"{m['hora']:02d}:00", m["nivel_global"], m["nivel_local"], m["evento"], m["texto"]] for m in r["mensajes"][:8]]
    nv = [[z, c["factor"], c["moderado"], c["alto"], c["critico"]] for z, c in sorted(r["niveles_locales"].items())]
    return f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>Agente, memoria y cierre diario</title>
<style>body{{font:15px/1.5 system-ui;max-width:1000px;margin:2rem auto;padding:0 1rem}}table{{border-collapse:collapse;margin:1rem 0;font-size:13px}}td,th{{border:1px solid #ccc;padding:3px 7px;text-align:left}}</style>
<h1>Agente redactor, memoria y cierre diario</h1>
<p>Es una simulación sobre el {escape(r['fecha'])}, fecha reservada del libro, con la lluvia del libro como clima conocido. Antes de operar con pronósticos reales hay que validar que ambas lluvias miden lo mismo. Telegram permanece desactivado y no se envió ningún mensaje.</p>
<h2>Mensajes</h2>
<p>El motor generó {r['alertas_generadas']} alertas. {v['mensajes'] - v['con_errores']} de {v['mensajes']} textos pasan el validador y el más largo tiene {v['palabras_max']} palabras; {largos} superan el tope de 40 palabras fijado para una lectura de diez segundos. Se pidió redacción con modelo en {v.get('modelo_solicitado', 'sin registro')} mensajes (proveedor: {escape(str(v.get('proveedor_modelo') or 'ninguno o sin registro'))}); {n_modelo} textos del modelo pasaron la validación y el resto, {len(r['mensajes']) - n_modelo}, es de la plantilla determinista, ya sea porque no se pidió modelo o porque su texto se rechazó o falló. La lectura en diez segundos se acota por palabras y no se midió con una persona en este informe.</p>
{tabla(['Zona','Hora','Nivel global','Nivel local','Evento','Texto'], ej)}
<h2>Memoria y entrega</h2>
<p>Eventos de memoria: {escape(json.dumps(r['eventos_de_memoria'], ensure_ascii=False))}. Las repetidas no generan mensaje. A mitad del día se cerró y reabrió la conexión y el estado se recuperó desde SQLite; no se reinició el proceso. En la simulación el primer intento de cada entrega falla ({e['fallos_simulados']} fallos) y el segundo tiene éxito; estados finales: {escape(json.dumps(e['estados'], ensure_ascii=False))}.</p>
<h2>Niveles locales</h2>
<p>Cada zona escala los cortes por su saturación habitual en seco frente a la de la ciudad (entre 0,7 y 1,4). Solo cambia la etiqueta del nivel; la regla de emisión no cambia. Es una propuesta sin evaluar contra resultados.</p>
{tabla(['Zona','Factor','Moderado desde','Alto desde','Crítico desde'], nv)}
<h2>Cierre diario</h2>
<p>Sin telemetría: {cs['alertas']} alertas, {cs['pendientes']} con resultado pendiente, ningún acierto ni falsa alarma contado. Con la reproducción histórica como telemetría: {ch['con_resultado']} con resultado, {ch['aciertos']} aciertos, {ch['falsas_alarmas']} falsas alarmas y {ch['omitidos']} saturaciones omitidas. El cierre propuesto es a las 23:30 hora de Monterrey; en el equipo de desarrollo la tarea programada `BalanceCierre` está creada y se ejecutó una vez a mano (véase el README); en cualquier otro equipo hay que crearla.</p>
</html>"""


def carpeta_de_salida(out: str | None, con_modelo: bool, r2: bool = False) -> str:
    """Con modelo o con R2, la salida por defecto no pisa la evidencia histórica de resultados/etapa4."""
    return out or ("out/etapa4_v2_modelo" if r2 and con_modelo else "out/etapa4_modelo" if con_modelo else "resultados/etapa4_v2" if r2 else "resultados/etapa4")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Etapa 4: agente, memoria, Telegram y cierre diario")
    ap.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    ap.add_argument("--out", default=None, help="carpeta de salida; con --con-modelo el valor por defecto es out/etapa4_modelo para no pisar resultados/etapa4")
    ap.add_argument("--dia", default="2024-03-28")
    ap.add_argument("--con-modelo", action="store_true", help="redacta los primeros mensajes con un modelo")
    ap.add_argument("--proveedor", choices=("ollama", "anthropic"), default="ollama",
                    help="ollama usa un modelo local sin cargo por llamada a una API; anthropic requiere ANTHROPIC_API_KEY y cuesta dinero")
    ap.add_argument("--max-modelo", type=int, default=3, help="tope de mensajes redactados con el modelo")
    ap.add_argument("--modelo", default=None)
    ap.add_argument("--r2", action="store_true", help="suma la regla R2 de reglas-v2; la salida por defecto es resultados/etapa4_v2")
    a = ap.parse_args(argv)
    a.out = carpeta_de_salida(a.out, a.con_modelo, a.r2)
    if not a.xlsx or not Path(a.xlsx).is_file():
        print("Falta el Excel: indica --xlsx o BALANCE_XLSX_PATH.", file=sys.stderr)
        return 2
    recs, _ = load_records(a.xlsx)
    train, _ = M.split(recs)
    model = M.fit(train)
    taus = E.select_tau(train)
    tau = taus["motor"]["tau"]
    extra, reglas, antecedente_r2 = None, None, None
    if a.r2:
        antecedente_r2 = W.crear_antecedente_r2(train)
        tabla = R2.tabla(train, taus)
        extra = W.crear_extra(tabla, W.cortes_por_zona(model, tau, {r.zone for r in train}))
        reglas = {"base": M.VERSION, "adicional": R2.VERSION, "huella_tabla_v2": tabla["huella"]}
    zones = geo.load_zones(a.xlsx)
    near = near_zones(zones, geo.zone_points(zones))
    generador = None
    if a.con_modelo and a.proveedor == "ollama":
        modelo = a.modelo or A.MODELO_LOCAL_POR_DEFECTO
        generador = lambda h: A.generar_con_ollama(h, modelo=modelo)                        # noqa: E731
    elif a.con_modelo:
        clave = os.environ.get("ANTHROPIC_API_KEY")
        if not clave:
            print("Falta ANTHROPIC_API_KEY para usar el modelo.", file=sys.stderr)
            return 2
        modelo = a.modelo or A.MODELO_POR_DEFECTO
        generador = lambda h: A.generar_con_modelo(h, clave, modelo=modelo)                 # noqa: E731
    r = ejecutar(recs, train, model, tau, near, dt.date.fromisoformat(a.dia), Path(a.out), generador=generador, proveedor=(a.proveedor if a.con_modelo else None),
                 max_modelo=a.max_modelo if a.con_modelo else 0, extra=extra, reglas=reglas, antecedente_r2=antecedente_r2)
    Path(a.out, "resultados_etapa4.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    Path(a.out, "pagina_agente.html").write_text(pagina(r), encoding="utf-8")
    print(f"Listo: {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
