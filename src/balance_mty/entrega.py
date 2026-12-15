"""Entrega de punta a punta: motor en vivo, agente redactor, memoria con cola de entregas y envío a Telegram.

Uso: python -m balance_mty.entrega --xlsx RUTA [--ejemplo] [--activar] [--db out/entrega/memoria.sqlite]
                                   [--modelo-local qwen2.5:3b] [--zona "Apodaca Centro"] [--lluvia-mm 5.0]

Sin --activar no se contacta a Telegram: la cola se ejercita, las entregas quedan pendientes y nada consume intentos. Con --activar se
necesitan TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en el entorno y la autorización explícita de quien responde por la operación.

Sin --ejemplo se consulta a Open-Meteo (solo coordenadas de las zonas y horas) y se emiten las alertas reales del motor. Con --ejemplo se
construye una alerta de R2 con una lluvia pronosticada supuesta, en la próxima hora pico con margen de acción, y el mensaje sale con el prefijo
"[Ejemplo de prueba]" para que nadie lo confunda con una instrucción real. Volver a ejecutar el comando reintenta lo pendiente, y la memoria
suprime las alertas repetidas del mismo episodio.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

from . import agente as A
from . import evaluar as E
from . import geo
from . import memoria as MEM
from . import motor as M
from . import openmeteo as OM
from . import telegram as T
from . import vivo as V
from . import vivo_v2 as W
from .etapa3 import near_zones, now_monterrey
from .records import load_records

TZ_MTY = dt.timezone(dt.timedelta(hours=-6))
PREFIJO_EJEMPLO = "[Ejemplo de prueba] "


def alerta_de_ejemplo(tabla: dict, zona: str, near: dict, ahora_local: dt.datetime, mm: float, lead_min: int = V.DEFAULT_LEAD_MIN,
                      margen_min: int = 20) -> dict:
    """Alerta de R2 para la próxima hora pico cuya hora de acción queda al menos `margen_min` minutos en el futuro."""
    extra = W.crear_extra(tabla)
    for dia in range(0, 3):
        fecha = (ahora_local + dt.timedelta(days=dia)).date()
        for hora in sorted(tabla["horas_pico"]):
            inicio = dt.datetime.combine(fecha, dt.time(hora)) - dt.timedelta(minutes=lead_min)
            if inicio >= ahora_local + dt.timedelta(minutes=margen_min):
                a = extra(zona, fecha, hora, mm, "ejemplo (lluvia supuesta)", lead_min, near.get(zona, []), None)
                if a is None:
                    raise ValueError(f"R2 no se activa con {mm} mm: sube --lluvia-mm o revisa la zona")
                W.zonas_cercanas_con_r2([a], near)
                if not a.get("zonas_cercanas"):          # la lluvia supuesta cubre la ciudad: las colindantes también la reciben
                    a["zonas_cercanas"] = [{"zona": z, "motivo": "colindante bajo la misma lluvia supuesta"} for z in near.get(zona, [])]
                return a
    raise ValueError("no hay una hora pico próxima con margen de acción")


def correccion_del_reloj(live: dict) -> dt.timedelta | None:
    """Corrección que se suma al reloj del equipo para obtener la hora del servidor de Open-Meteo. Usa el desfase que midió el motor
    con la cabecera Date de una respuesta, sin umbral, y no la diferencia entre el instante de decisión y el momento en que el motor
    devolvió el resultado: esa diferencia mezcla el tiempo de proceso con el desfase y retrasaría el reloj de la cola.
    Devuelve None si el motor no pudo medirlo: entonces no hay una hora verificada para decidir plazos."""
    skew = live.get("desfase_reloj_s")
    return -dt.timedelta(seconds=skew) if isinstance(skew, (int, float)) and not isinstance(skew, bool) else None


def entregar(mem, alertas: list[dict], ahora_utc: dt.datetime, train, catalogo: list[str], antecedente_r2, generador, enviar_fn, reloj,
             prefijo: str = "") -> dict:
    """Redacta, valida y registra cada alerta en la memoria y corre un ciclo de la cola. No envía nada por sí misma: enviar_fn decide.
    prefijo: se antepone al texto ya validado y se guarda con él, de modo que todos los reintentos lo conservan.
    ahora_utc es la hora del ciclo para el informe; el filtro de plazos y cada registro leen reloj() en ese momento, porque redactar
    (sobre todo con un modelo) puede tardar y una alerta puede vencer mientras tanto."""
    registradas, textos, sin_margen, pospuestas = [], [], [], []
    accionables = []
    for d in alertas:
        if d is None or d.get("nivel") == "sin_estimacion":
            continue
        lim = MEM._limite_de_alerta(d)                                  # instante con zona: compara bien horas escritas con desfases distintos
        if (d.get("margen_min") is not None and d["margen_min"] < 0) or lim is None or lim <= reloj():
            # sin tiempo para actuar o con la hora límite ya cumplida: no es una instrucción útil y no debe ocupar el lugar de otra de su zona
            sin_margen.append({"zona": d["zona"], "hora": d["hora"], "margen_min": d.get("margen_min")})
            continue
        accionables.append((lim, d))
    # una zona recibe en cada ciclo solo su instrucción más urgente: si dos horizontes de la misma zona se registraran a la vez, el de nivel
    # mayor reemplazaría al anterior antes de enviarlo y el operador no sabría nada de la hora más próxima. El siguiente ciclo horario
    # vuelve a evaluar la hora pospuesta, que entonces es la más próxima y puede escalar.
    primera = {}
    for lim, d in sorted(accionables, key=lambda x: (x[1]["zona"], x[0])):
        if d["zona"] in primera:
            pospuestas.append({"zona": d["zona"], "hora": d["hora"], "nivel": d["nivel"]})
        else:
            primera[d["zona"]] = (lim, d)
    for lim, d in sorted(primera.values(), key=lambda x: (x[0], x[1]["zona"])):
        fecha = dt.date.fromisoformat(d["fecha"])
        if "reglas-v2:R2" in d.get("reglas_activas", []):
            ant = antecedente_r2(d["zona"], fecha)
        else:
            ant = A.buscar_antecedente(train, d["zona"], M.block_of(d["hora"]), d["grupo_lluvia"], M.block_of, M.rain_group, antes_de=fecha)
        h = A.hechos_desde_alerta(d, ant, catalogo)
        red = A.redactar(h, generador=generador)
        errores = A.validar(red["texto"], h)
        if errores:                                          # el redactor ya cae a la plantilla; si aun así no valida, no se envía
            registradas.append({"zona": d["zona"], "hora": d["hora"], "tipo": "no_enviada", "errores": errores})
            continue
        ahora_reg = reloj()
        if lim <= ahora_reg:                                 # venció mientras se redactaba: no se registra, así no reemplaza una instrucción vigente
            sin_margen.append({"zona": d["zona"], "hora": d["hora"], "margen_min": d.get("margen_min"), "motivo": "venció durante la redacción"})
            continue
        res = MEM.registrar(mem, d, ahora_reg, texto=prefijo + red["texto"])
        registradas.append({"zona": d["zona"], "hora": d["hora"], "nivel": d["nivel"], "tipo": res["tipo"], "entrega_id": res["entrega_id"],
                            "origen": red["origen"], "palabras": red["palabras"]})
        textos.append(prefijo + red["texto"])
    ciclo = MEM.procesar(mem, reloj, enviar_fn)
    pendientes = [dict(r) for r in mem.execute("SELECT id, estado, intentos, incierta, limite_utc FROM entregas WHERE estado IN ('pendiente','fallida','reservada','enviando') ORDER BY id")]
    return {"alertas_recibidas": len([a for a in alertas if a and a.get("nivel") != "sin_estimacion"]), "sin_margen_para_actuar": len(sin_margen),
            "pospuestas_al_siguiente_ciclo": pospuestas,
            "registradas": registradas, "ciclo": ciclo,
            "pendientes": pendientes, "casos_para_revision": MEM.casos_para_revision(mem), "textos": textos}


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Entrega de punta a punta con Telegram (desactivada por defecto)")
    ap.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    ap.add_argument("--db", default=None, help="base de la cola; por defecto out/entrega/memoria.sqlite, o out/entrega/ejemplo.sqlite con --ejemplo para no mezclar pruebas con alertas reales")
    ap.add_argument("--ejemplo", action="store_true", help="usa una alerta de R2 de ejemplo, con prefijo de prueba, en lugar de consultar a Open-Meteo")
    ap.add_argument("--activar", action="store_true", help="envía de verdad a Telegram (requiere TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID)")
    ap.add_argument("--zona", default="Apodaca Centro")
    ap.add_argument("--lluvia-mm", type=float, default=5.0)
    ap.add_argument("--modelo-local", default=None, help="redacta con un modelo de Ollama en este equipo (p. ej. qwen2.5:3b); sin él se usa la plantilla")
    ap.add_argument("--prefijo", default="", help="texto que se antepone a cada alerta real, por ejemplo para marcar un ensayo")
    return ap


def main(argv=None, enviar=None, fetcher=None, reloj=None) -> int:
    codigo, res = ejecutar(parser().parse_args(argv), enviar=enviar, fetcher=fetcher, reloj=reloj)
    if res is not None:
        print(json.dumps({k: v for k, v in res.items() if k != "textos"}, ensure_ascii=False, indent=1))
        for t in res["textos"]:
            print("\n" + t)
    return codigo


def reloj_por_telegram(reloj, opener=None) -> dt.timedelta | None:
    """Corrección del reloj medida con la cabecera Date de api.telegram.org, sin token. None si no responde."""
    try:
        _, fecha = OM._get("https://api.telegram.org/", 10.0, 1, 1.0, opener)
        from email.utils import parsedate_to_datetime
        local = reloj()
        return parsedate_to_datetime(fecha).astimezone(dt.timezone.utc) - local if fecha else None
    except (OM.ClimaError, TypeError, ValueError):
        return None


def ejecutar(a, enviar=None, fetcher=None, reloj=None, medir_reloj=None) -> tuple[int, dict | None]:
    """Un ciclo de la orden de entrega con argumentos ya leídos. Devuelve el código de salida y el resultado (None si no hubo ciclo)."""
    if not a.xlsx or not Path(a.xlsx).is_file():
        print("Falta el Excel: indica --xlsx o BALANCE_XLSX_PATH.", file=sys.stderr)
        return 2, None
    if a.activar and not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        print("Con --activar se necesitan TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en el entorno.", file=sys.stderr)
        return 2, None
    recs, _ = load_records(a.xlsx)
    train, _ = M.split(recs)
    model = M.fit(train)
    taus = E.select_tau(train)
    tau = taus["motor"]["tau"]
    from . import reglas_v2 as R
    tabla = R.tabla(train, taus)
    zones = geo.load_zones(a.xlsx)
    pts = geo.zone_points(zones)
    near = near_zones(zones, pts)
    catalogo = sorted({r.zone for r in train})
    antecedente_r2 = W.crear_antecedente_r2(train)
    reloj = reloj or (lambda: dt.datetime.now(dt.timezone.utc))
    db = a.db or ("out/entrega/ejemplo.sqlite" if a.ejemplo else "out/entrega/memoria.sqlite")
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    desfase = dt.timedelta(0)
    incidencias = []
    if a.ejemplo:
        if a.zona not in catalogo:
            print(f"Zona desconocida: {a.zona}", file=sys.stderr)
            return 2, None
        ahora_local = (reloj().astimezone(TZ_MTY)).replace(tzinfo=None)
        try:
            alertas = [alerta_de_ejemplo(tabla, a.zona, near, ahora_local, a.lluvia_mm)]
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2, None
        ahora_utc = reloj()
    else:
        kw = {"fetcher": fetcher} if fetcher else {}
        kw["store"] = V.init_store(str(Path(db).with_name("pronosticos.sqlite")))        # el cierre diario vincula pronóstico y alerta
        live = W.run_live_v2(model, tau, taus["motor_sin_lluvia"]["tau"], pts, near, now_monterrey(), tabla, **kw)
        alertas, incidencias = live["alertas"], live["incidencias"]
        # el reloj de la cola se corrige con el desfase que el motor midió contra el servidor de Open-Meteo; el registro usa la hora corregida actual
        desfase = correccion_del_reloj(live)
        if desfase is None:
            # Ningún proveedor de clima respondió: todas las zonas quedaron con la alerta por horario. El reloj se verifica
            # entonces con la cabecera Date de Telegram, el mismo servicio que entregará los mensajes.
            desfase = (medir_reloj or reloj_por_telegram)(reloj)
            if desfase is None or abs(desfase.total_seconds()) > 120:
                # sin hora verificada, o con un reloj tan desfasado que la hora base del motor pudo ser otra: no se decide ningún plazo
                print("Sin pronóstico y sin una hora verificada contra Telegram; no se registra ni se envía nada.", file=sys.stderr)
                return 3, None
            incidencias = [{"zona": "(todas)", "incidencia": "sin pronóstico de ningún proveedor; alertas solo por horario y reloj verificado con Telegram"}] + incidencias
        ahora_utc = reloj() + desfase
    reloj_cola = (lambda: reloj() + desfase)

    generador = None
    if a.modelo_local:
        generador = lambda h: A.generar_con_ollama(h, modelo=a.modelo_local)                  # noqa: E731
    prefijo = PREFIJO_EJEMPLO if a.ejemplo else a.prefijo

    def enviar_real(texto):
        return (enviar or T.enviar)(texto, activado=a.activar)

    mem = MEM.abrir(db)
    try:
        res = entregar(mem, alertas, ahora_utc, train, catalogo, antecedente_r2, generador, enviar_real, reloj_cola, prefijo=prefijo)
    finally:
        mem.close()
    res.update({"modo": "ejemplo" if a.ejemplo else "en vivo", "telegram_activado": bool(a.activar), "incidencias": incidencias[:5],
                "desfase_del_reloj_s": round(desfase.total_seconds())})
    if not a.activar:
        res["nota"] = "Telegram desactivado: las entregas quedan pendientes y no consumen intentos; vuelve a ejecutar con --activar para enviarlas"
    return 0, res


if __name__ == "__main__":
    raise SystemExit(main())
