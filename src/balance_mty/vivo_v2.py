"""Ejecución en vivo y reproducción con la regla R2 de reglas-v2 sumada a la v1 (decisión D18, opción B).

R2 se suma por el gancho `extra` de `vivo.run_live` y `vivo.replay`: sin ese gancho el comportamiento es el de la v1. Por cada zona y hora hay a lo sumo
una alerta. Si la v1 y R2 coinciden, la alerta lleva el mayor nivel, el pago objetivo de R2 (con el de la v1 a la vista) y la lista de reglas activas;
si solo R2 se cumple, se emite una alerta de R2. El pago objetivo de R2 viene de un soporte débil y la alerta siempre deriva a revisión humana."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

from . import evaluar as E
from . import geo
from . import motor as M
from . import niveles as N
from . import patron as P
from . import reglas_v2 as R
from . import vivo as V
from .etapa3 import near_zones, now_monterrey
from .records import load_records

REGLA = "reglas-v2:R2"


def _rank(nivel) -> int:
    return M.LEVELS.index(nivel) if nivel in M.LEVELS else -1


def cortes_por_zona(model, tau: float, zonas) -> dict:
    """Cortes de nivel de cada zona, escalados con su saturación habitual en seco (decisión D15)."""
    return {z: N.cortes(model, z, tau) for z in zonas}


def ajustar_nivel(alerta: dict | None, cortes: dict | None) -> dict | None:
    """Sustituye el nivel general por el de la zona. Solo cambia la etiqueta: la emisión sigue con el umbral global."""
    if not alerta or not cortes or alerta["zona"] not in cortes or alerta["nivel"] not in M.LEVELS:
        return alerta
    return {**alerta, "nivel_general": alerta["nivel"], "nivel": N.nivel_local(alerta["p"], cortes[alerta["zona"]])}


def crear_extra(tabla: dict, cortes: dict | None = None):
    """Devuelve la función `extra` que aplica R2 con una tabla reglas-v2. No usa red ni estado.
    Con `cortes`, la alerta por riesgo histórico lleva el nivel de su zona; el nivel de R2 depende solo de la lluvia."""
    horas = set(tabla["horas_pico"])
    umbral = tabla["parametros"]["umbral_lluvia_mm"]
    minimo = tabla["parametros"]["refuerzo_vigente_minimo"]
    r2 = [x for x in tabla["reglas"] if x["id"] == "R2"][0]
    filas = {(f["zona"], f["hora"]): f for f in tabla["filas_pago"]}
    sin = r2["muestra"]["pct_saturadas_sin_refuerzo"]
    p_r2 = round(sum(sin) / len(sin) / 100, 3) if sin else None

    def extra(zona, fecha, hora, mm, fuente, lead_min, cercanas, alerta, pago_vigente=None):
        alerta = ajustar_nivel(alerta, cortes)
        if hora not in horas or mm is None or mm < umbral:
            return alerta
        fila = filas.get((zona, hora))
        ref = fila["referencia_seca_mxn"] if fila else None
        if pago_vigente is not None and ref and pago_vigente >= minimo * ref:
            return alerta                                    # refuerzo ya aplicado: R2 se retira (no verificable con este libro)
        nivel = R.nivel_r2(mm)
        if nivel is None or p_r2 is None:
            return alerta
        base, fuente_base = (pago_vigente, "entrada_vigente") if pago_vigente is not None else (ref, "referencia_historica")
        objetivo = fila["pago_objetivo_mxn"] if fila else None
        inicio = dt.datetime.combine(fecha, dt.time(hora)) - dt.timedelta(minutes=lead_min)
        motivos = ["R2: lluvia pronosticada de %.1f mm en hora pico sin refuerzo de pago vigente" % mm,
                   "soporte débil: %d eventos con refuerzo y %d sin refuerzo en entrenamiento" % (r2["muestra"]["eventos_con_refuerzo_efectivo"],
                                                                                                   r2["muestra"]["eventos_sin_refuerzo"])]
        if fila:
            motivos += fila["motivos_revision"]
        if fuente_base != "entrada_vigente":
            motivos.append("pago base tomado de una referencia historica, no de una entrada vigente")
        r2d = {"zona": zona, "fecha": fecha.isoformat(), "hora": hora, "nivel": nivel, "p": p_r2, "grupo_lluvia": M.rain_group(mm), "fuente_lluvia": fuente,
               "origen_p": "R2: proporción de zonas-horas saturadas en eventos de entrenamiento sin refuerzo",
               "n_celda": r2["muestra"]["eventos_sin_refuerzo"], "pago_base": None if base is None else round(base, 2), "fuente_pago_base": fuente_base,
               "pago_objetivo": objetivo, "ref_pago": "referencia_historica_x_refuerzo_mediano", "ratio_proyectado": tabla["parametros"]["ratio_sin_refuerzo"],
               "ratio_esperado_con_refuerzo": tabla["parametros"]["ratio_con_refuerzo"], "hora_accion": inicio.strftime("%Y-%m-%d %H:%M"),
               "zonas_cercanas": [], "revision_humana": True, "motivos": motivos, "regla": REGLA, "reglas_activas": [REGLA], "lluvia_mm": round(mm, 2)}
        if alerta is None or alerta.get("nivel") == "sin_estimacion":
            return r2d                                       # una respuesta de la v1 sin estimación no trae hora de acción ni pago: se emite la alerta de R2 completa
        # coinciden la v1 y R2: una sola alerta con el mayor nivel y el pago objetivo de R2; el de la v1 queda a la vista
        fusion = dict(alerta)
        if pago_vigente is not None:                         # con una entrada vigente, el monto inicial es ese pago y no el de la v1
            fusion.update({"pago_base": round(pago_vigente, 2), "fuente_pago_base": "entrada_vigente"})
        fusion.update({"nivel": max(alerta["nivel"], nivel, key=_rank), "pago_objetivo": objetivo if objetivo is not None else alerta.get("pago_objetivo"),
                       "pago_objetivo_v1": alerta.get("pago_objetivo"), "ratio_esperado_con_refuerzo": r2d["ratio_esperado_con_refuerzo"],
                       "regla": f"{alerta.get('regla', M.VERSION)}+R2", "reglas_activas": [alerta.get("regla", M.VERSION), REGLA],
                       "revision_humana": True, "lluvia_mm": r2d["lluvia_mm"], "motivos": list(alerta.get("motivos", [])) + motivos})
        return fusion
    return extra


def crear_antecedente_r2(train):
    """Antecedente comparable para R2: la última hora saturada de la zona dentro de un evento de lluvia en hora pico sin refuerzo de pago.
    El antecedente de la v1 (misma zona, bloque y grupo de lluvia) puede ser un evento reforzado, que no es comparable con una alerta de R2."""
    horas = P.horas_pico(train)
    ref = P.referencia_pago(train)
    bc, bo = P._bases_secas(train)
    sin = [e for e in P.eventos_de_lluvia(train, horas, ref, bc, bo) if not e["con_refuerzo"]]
    ventanas = [(dt.date.fromisoformat(e["fecha"]), *map(int, e["horas"].split("-"))) for e in sin]

    def antecedente(zona: str, antes_de: dt.date | None = None) -> dict | None:
        c = [r for r in train if r.zone == zona and r.saturated and (antes_de is None or r.date < antes_de)
             and any(r.date == d and h0 <= r.hour <= h1 for d, h0, h1 in ventanas)]
        if not c:
            return None
        r = max(c, key=lambda x: (x.date, x.hour))
        return {"fecha": r.date.isoformat(), "hora": r.hour, "ratio": r.orders / r.conn, "pago": r.earn, "mismo_grupo_de_lluvia": False,
                "tipo": "evento de lluvia en hora pico sin refuerzo de pago"}
    return antecedente


def zonas_cercanas_con_r2(alertas: list[dict], near: dict) -> None:
    """Para cada alerta con R2, las zonas cercanas que también cumplen R2 en la misma hora (mismo evento meteorológico)."""
    activas = {(a["zona"], a["fecha"], a["hora"]) for a in alertas if a and REGLA in a.get("reglas_activas", [])}
    for a in alertas:
        if a and REGLA in a.get("reglas_activas", []):
            a["zonas_cercanas"] = [{"zona": z, "motivo": "R2 también se cumple en la misma hora"} for z in near.get(a["zona"], [])
                                   if (z, a["fecha"], a["hora"]) in activas] or a.get("zonas_cercanas", [])


def run_live_v2(model, tau, tau_sin_lluvia, points, near, now_local, tabla, pagos_vigentes: dict | None = None, **kw) -> dict:
    """pagos_vigentes: {(zona, hora): MXN por pedido} con el pago que está en vigor; si una zona y hora ya tienen un refuerzo de al menos 1,05 veces
    su referencia seca, R2 se retira, y si no, ese pago es el monto inicial. Sin este diccionario R2 usa la referencia histórica como base."""
    extra = crear_extra(tabla, cortes_por_zona(model, tau, points))
    if pagos_vigentes:
        base = extra
        extra = lambda zona, fecha, hora, *r: base(zona, fecha, hora, *r, pago_vigente=pagos_vigentes.get((zona, hora)))        # noqa: E731
    res = V.run_live(model, tau, tau_sin_lluvia, points, near, now_local, extra=extra, **kw)
    # sin pronóstico no se llama a `extra`: la alerta por horario se ajusta aquí, con los cortes de su propio umbral
    cortes_horario = cortes_por_zona(model, tau_sin_lluvia, points)
    res["alertas"] = [ajustar_nivel(a, cortes_horario) if a.get("origen_p") == "sin_canal_meteorologico" else a for a in res["alertas"]]
    zonas_cercanas_con_r2(res["alertas"], near)
    res["reglas"] = {"base": M.VERSION, "adicional": R.VERSION, "huella_tabla_v2": tabla["huella"]}
    return res


def replay_v2(recs, model, tau, day, near, tabla, lead_min: int = V.DEFAULT_LEAD_MIN) -> dict:
    rep = V.replay(recs, model, tau, day, near, lead_min=lead_min,
                   extra=crear_extra(tabla, cortes_por_zona(model, tau, {r.zone for r in recs})))
    zonas_cercanas_con_r2([e for e in rep["eventos"] if e.get("nivel")], near)
    rep["reglas"] = {"base": M.VERSION, "adicional": R.VERSION, "huella_tabla_v2": tabla["huella"]}
    return rep


NIVEL_CONSOLA = {"bajo": "BAJO", "moderado": "MEDIO", "alto": "ALTO", "critico": "CRÍTICO"}


def _mxn(x):
    return f"{x:.2f}" if isinstance(x, (int, float)) else "sin dato"


def formato_consola(a: dict) -> str:
    """Una alerta en el formato de lectura rápida del caso: zona, lluvia, riesgo, acción y zonas secundarias."""
    mm = a.get("lluvia_mm")
    lluvia = "sin dato (respaldo horario)" if mm is None else f"{mm:.1f} mm/h"
    h = a.get("horizonte_h")
    cuando = f"a las {a['hora']:02d}:00" + (f", dentro de {h} h" if h else "")
    ratio = a.get("ratio_proyectado")
    riesgo = NIVEL_CONSOLA.get(a.get("nivel"), str(a.get("nivel")).upper())
    riesgo += f" (ratio proyectado ~{ratio:.2f} según el histórico)" if isinstance(ratio, (int, float)) else ""
    base, obj = a.get("pago_base"), a.get("pago_objetivo")
    plazo = str(a.get("hora_accion", ""))[-5:]
    if isinstance(base, (int, float)) and isinstance(obj, (int, float)) and obj > base:
        accion = f"subir earnings de {_mxn(base)} a {_mxn(obj)} MXN antes de las {plazo}"
    else:
        accion = f"mantener earnings en {_mxn(base)} MXN y vigilar antes de las {plazo}"
    if a.get("revision_humana"):
        accion += " (sujeto a revisión humana)"
    if isinstance(a.get("margen_min"), (int, float)) and a["margen_min"] < 0:
        accion += "; sin margen: la hora para actuar ya pasó"
    sec = ", ".join(z["zona"] if isinstance(z, dict) else str(z) for z in a.get("zonas_cercanas", [])) or "ninguna"
    return (f"Zona: {a['zona']}\nPrecipitación esperada: {lluvia} {cuando}\nRiesgo: {riesgo}\n"
            f"Acción recomendada: {accion}\nZonas secundarias a monitorear: {sec}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ejecución en vivo y reproducción con reglas-v2 (R2 sumada a la v1)")
    ap.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    ap.add_argument("--out", default="resultados/vivo_v2")
    ap.add_argument("--sin-red", action="store_true", help="omite la ejecución en vivo")
    ap.add_argument("--replay", default="2024-03-28")
    a = ap.parse_args(argv)
    if not a.xlsx or not Path(a.xlsx).is_file():
        print("Falta el Excel: indica --xlsx o BALANCE_XLSX_PATH.", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    recs, _ = load_records(a.xlsx)
    train, _ = M.split(recs)
    model = M.fit(train)
    taus = E.select_tau(train)
    tau = taus["motor"]["tau"]
    tabla = R.tabla(train, taus)
    zones = geo.load_zones(a.xlsx)
    pts = geo.zone_points(zones)
    near = near_zones(zones, pts)
    rep = replay_v2(recs, model, tau, dt.date.fromisoformat(a.replay), near, tabla)
    (out / f"reproduccion_v2_{a.replay}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    if not a.sin_red:
        con = V.init_store(out / "pronosticos.sqlite")
        live = run_live_v2(model, tau, taus["motor_sin_lluvia"]["tau"], pts, near, now_monterrey(), tabla, store=con)
        con.close()
        (out / "ejecucion_en_vivo_v2.json").write_text(json.dumps(live, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Ejecución en vivo {live['ahora_local']} (hora de Monterrey): {len(live['alertas'])} alertas, "
              f"{len(live['incidencias'])} incidencias")
        for a in sorted(live["alertas"], key=lambda x: (x["hora"], x["zona"])):
            print("\n" + formato_consola(a))
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
