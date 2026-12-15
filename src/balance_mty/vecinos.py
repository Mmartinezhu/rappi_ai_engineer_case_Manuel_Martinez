"""Vigilancia de zonas vecinas tras un ajuste de pago: ¿el refuerzo en una zona traslada el problema a las colindantes?

Una zona refuerza su pago y gana conectados; si las vecinas pierden conectados y su saturación sube frente a su propia referencia seca, el ajuste
pudo trasladar el problema. El criterio compara cada vecina con su propia referencia (conectados y saturación de horas secas del entrenamiento en la misma
hora), no con la zona que ajustó. Es una vigilancia descriptiva, no una prueba de causalidad."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import statistics as st
import sys
from pathlib import Path

from . import geo
from . import patron as P
from . import records as REC
from .etapa3 import near_zones

GANANCIA_MIN = 0.10          # la zona que ajusta gana al menos 10 % de conectados sobre su referencia seca
CAIDA_MIN = 0.10             # la vecina pierde al menos 10 % de conectados sobre la suya
SUBIDA_SAT_MIN = 0.10        # y su saturación sube al menos 10 puntos sobre la suya
TRASLADO, SIN_TRASLADO, SIN_COMPARACION = "traslado probable", "sin traslado", "sin comparación"


def referencias(entrenamiento) -> tuple[dict, dict]:
    """Conectados medios y proporción de saturación por zona y hora en horas secas del entrenamiento."""
    c, s = collections.defaultdict(list), collections.defaultdict(list)
    for r in entrenamiento:
        if r.rain == 0:
            c[(r.zone, r.hour)].append(r.conn)
            s[(r.zone, r.hour)].append(r.ratio_cat == P.SATURACION)
    return {k: st.mean(v) for k, v in c.items()}, {k: st.mean(v) for k, v in s.items()}


def _cambio(rr, base_conn, base_sat) -> dict | None:
    ok = [r for r in rr if (r.zone, r.hour) in base_conn and base_conn[(r.zone, r.hour)] > 0]
    if not ok:
        return None
    return {"conectados_vs_seco": round(st.mean(r.conn / base_conn[(r.zone, r.hour)] for r in ok) - 1, 3),
            "saturacion": round(st.mean(r.ratio_cat == P.SATURACION for r in ok), 3),
            "saturacion_seca": round(st.mean(base_sat.get((r.zone, r.hour), 0.0) for r in ok), 3)}


def vigilar(registros, zona: str, fecha: dt.date, horas: list[int], vecinas: list[str], base_conn: dict, base_sat: dict) -> dict:
    """Compara la zona que ajustó con cada vecina en las horas indicadas."""
    sel = lambda z: [r for r in registros if r.zone == z and r.date == fecha and r.hour in horas]        # noqa: E731
    propia = _cambio(sel(zona), base_conn, base_sat)
    detalle = []
    for v in vecinas:
        c = _cambio(sel(v), base_conn, base_sat)
        if c is None or propia is None:
            detalle.append({"zona": v, "veredicto": SIN_COMPARACION})
            continue
        subida = c["saturacion"] - c["saturacion_seca"]
        traslado = propia["conectados_vs_seco"] >= GANANCIA_MIN and c["conectados_vs_seco"] <= -CAIDA_MIN and subida >= SUBIDA_SAT_MIN
        detalle.append({"zona": v, **c, "subida_saturacion": round(subida, 3), "veredicto": TRASLADO if traslado else SIN_TRASLADO})
    gano = propia is not None and propia["conectados_vs_seco"] >= GANANCIA_MIN
    return {"zona": zona, "fecha": fecha.isoformat(), "horas": horas, "propia": propia, "la_zona_gano_conectados": gano, "vecinas": detalle,
            "veredicto": (TRASLADO if any(d["veredicto"] == TRASLADO for d in detalle) else SIN_TRASLADO) if gano and vecinas else SIN_COMPARACION}


def analizar(registros, near: dict, corte: dt.date = P.CORTE) -> dict:
    """Aplica la vigilancia a cada zona en cada evento de lluvia en hora pico y resume cuántas veces aparece un traslado probable."""
    entr = [r for r in registros if r.date < corte]
    horas = P.horas_pico(entr)
    ref = P.referencia_pago(entr)
    bc, bo = P._bases_secas(entr)
    base_conn, base_sat = referencias(entr)
    resultados, resumen = [], collections.Counter()
    for e in P.eventos_de_lluvia(registros, horas, ref, bc, bo):
        fecha = dt.date.fromisoformat(e["fecha"])
        h0, h1 = map(int, e["horas"].split("-"))
        zonas = sorted({r.zone for r in registros if r.date == fecha})
        por_zona = [vigilar(registros, z, fecha, list(range(h0, h1 + 1)), near.get(z, []), base_conn, base_sat) for z in zonas]
        cuenta = collections.Counter(x["veredicto"] for x in por_zona)
        resumen.update(cuenta)
        resultados.append({"fecha": e["fecha"], "horas": e["horas"], "con_refuerzo": e["con_refuerzo"], "refuerzo_pago": e["refuerzo_pago"],
                           "zonas_que_ganaron_conectados": sum(x["la_zona_gano_conectados"] for x in por_zona),
                           "veredictos": dict(cuenta), "vecinas_que_ganaron_tambien": _vecinas_que_ganaron(por_zona)})
    pares = sum(e["vecinas_que_ganaron_tambien"]["pares_comparados"] for e in resultados)
    tambien = sum(e["vecinas_que_ganaron_tambien"]["vecina_tambien_gano"] for e in resultados)
    return {"criterio": {"ganancia_minima_zona": GANANCIA_MIN, "caida_minima_vecina": CAIDA_MIN, "subida_minima_saturacion_vecina": SUBIDA_SAT_MIN},
            "eventos": resultados, "resumen": dict(resumen),
            "pares_zona_vecina_comparados": pares, "pares_en_que_la_vecina_tambien_gano": tambien,
            "lectura": (f"En los eventos con refuerzo, la vecina también ganó conectados en {tambien} de {pares} pares comparados, porque cada refuerzo del libro cubre "
                        "a varias zonas a la vez. Con un refuerzo simultáneo no hay condiciones claras para observar un traslado entre zonas colindantes."),
            "limites": ["Los siete eventos afectan a la ciudad entera a la vez: un traslado entre zonas colindantes solo puede observarse si el refuerzo es local, y en este libro no lo es.",
                        "El criterio compara cada vecina con su referencia seca del entrenamiento; no establece causalidad.",
                        "La vigilancia está comprobada con datos simulados en las pruebas, no con un refuerzo local real."]}


def _vecinas_que_ganaron(por_zona) -> dict:
    """Entre las zonas que ganaron conectados, cuántas de sus vecinas también los ganaron."""
    ganaron = {x["zona"] for x in por_zona if x["la_zona_gano_conectados"]}
    pares = [(x["zona"], v["zona"]) for x in por_zona if x["la_zona_gano_conectados"] for v in x["vecinas"] if v["veredicto"] != SIN_COMPARACION]
    return {"pares_comparados": len(pares), "vecina_tambien_gano": sum(1 for _, v in pares if v in ganaron)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Vigilancia de zonas vecinas tras un ajuste de pago (solo lectura)")
    ap.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    ap.add_argument("--out", default="resultados/vecinos")
    a = ap.parse_args(argv)
    if not a.xlsx or not Path(a.xlsx).is_file():
        print("Falta el Excel: indica --xlsx o BALANCE_XLSX_PATH.", file=sys.stderr)
        return 2
    zones = geo.load_zones(a.xlsx)
    near = near_zones(zones, geo.zone_points(zones))
    res = analizar(REC.load_records(a.xlsx)[0], near)
    res["zonas_con_vecinas"] = {z: v for z, v in sorted(near.items())}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "vecinos.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
