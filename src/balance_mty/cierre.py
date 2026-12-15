"""Cierre diario en hora de Monterrey: vincula pronóstico, alerta y resultado observado por zona y hora.

Si no hay telemetría observada para una hora, el resultado queda pendiente y no se cuenta como acierto ni como error.
"""
from __future__ import annotations

import datetime as dt
import json

HORA_CIERRE = dt.time(23, 30)          # configurable; se ejecuta después de la última hora operativa del día


def proxima_ejecucion(ahora_local: dt.datetime, hora: dt.time = HORA_CIERRE) -> dt.datetime:
    """Próximo cierre en hora local de Monterrey (naive)."""
    hoy = dt.datetime.combine(ahora_local.date(), hora)
    return hoy if ahora_local < hoy else hoy + dt.timedelta(days=1)


def dia_a_cerrar(ahora_local: dt.datetime, hora: dt.time = HORA_CIERRE) -> dt.date:
    """El cierre de las 23:30 cierra el día en curso; un cierre atrasado (antes de la hora) cierra el día anterior."""
    return ahora_local.date() if ahora_local.time() >= hora else ahora_local.date() - dt.timedelta(days=1)


def _pronostico(con_pron, zona: str, hora_local: str, hasta_utc: str):
    r = con_pron.execute("SELECT mm, obtenida_utc, fuente FROM pronosticos WHERE zona=? AND hora_local=? AND obtenida_utc<=? "
                         "ORDER BY obtenida_utc DESC LIMIT 1", (zona, hora_local, hasta_utc)).fetchone()
    return None if r is None else {"mm": r[0], "obtenido_utc": r[1], "fuente": r[2]}


def cerrar_dia(con_mem, con_pron, dia: dt.date, observados: dict) -> dict:
    """observados: {(zona, hora): Rec o None}. Una zona-hora ausente del diccionario se considera sin telemetría."""
    filas, vistos, contados = [], set(), set()
    cur = con_mem.execute("SELECT e.ts_utc, e.tipo, e.nivel, e.alerta_json, e.episodio_id FROM eventos e ORDER BY e.id")
    for ts, tipo, nivel, aj, eid in cur.fetchall():
        a = json.loads(aj)
        if a["fecha"] != dia.isoformat():
            continue
        clave = (a["zona"], a["hora"])
        vistos.add(clave)
        hl = f"{a['fecha']}T{a['hora']:02d}:00"
        obs = observados.get(clave)
        if obs is not None and obs.date != dia:
            obs = None                                   # telemetría de otra fecha no resuelve esta alerta
        filas.append({"zona": a["zona"], "hora": a["hora"], "episodio_id": eid, "evento": tipo, "nivel": nivel,
                      "pronostico": _pronostico(con_pron, a["zona"], hl, ts),
                      "resultado": "pendiente" if obs is None else ("saturada" if obs.saturated else "no_saturada"),
                      "ratio_real": None if obs is None or not obs.conn else round(obs.orders / obs.conn, 2),
                      "cuenta_en_resumen": clave not in contados})
        contados.add(clave)
    omitidos = []
    for (z, h), r in observados.items():
        if r is not None and r.saturated and (z, h) not in vistos and r.date == dia:
            omitidos.append({"zona": z, "hora": h, "ratio_real": round(r.orders / r.conn, 2) if r.conn else None})
    # el resumen cuenta una vez cada zona-hora aunque varios eventos del episodio apunten a ella
    unicas = [f for f in filas if f["cuenta_en_resumen"]]
    con_res = [f for f in unicas if f["resultado"] != "pendiente"]
    aciertos = sum(f["resultado"] == "saturada" for f in con_res)
    return {"fecha": dia.isoformat(), "alertas": filas, "omitidos": omitidos,
            "resumen": {"eventos": len(filas), "alertas": len(unicas), "con_resultado": len(con_res), "pendientes": len(unicas) - len(con_res),
                        "aciertos": aciertos, "falsas_alarmas": len(con_res) - aciertos, "omitidos": len(omitidos),
                        "alertas_sin_pronostico_vinculado": sum(f["pronostico"] is None for f in unicas)}}


def main(argv=None) -> int:
    """Uso: python -m balance_mty.cierre --memoria RUTA --pronosticos RUTA [--dia AAAA-MM-DD] [--xlsx RUTA] [--out DIR]

    Sin --xlsx no hay telemetría observada y todos los resultados quedan pendientes. Con --xlsx se usa el libro como
    telemetría (reproducción histórica). El día por defecto se calcula con la hora de Monterrey."""
    import argparse
    import sys
    from pathlib import Path

    from . import memoria as MEM
    from . import vivo as V
    ap = argparse.ArgumentParser(description="Cierre diario por zona y hora")
    ap.add_argument("--memoria", required=True)
    ap.add_argument("--pronosticos", required=True)
    ap.add_argument("--dia")
    ap.add_argument("--xlsx")
    ap.add_argument("--out", default="resultados/cierres")
    a = ap.parse_args(argv)
    for ruta in (a.memoria, a.pronosticos):
        if not Path(ruta).is_file():
            print(f"No existe {ruta}.", file=sys.stderr)
            return 2
    if a.dia:
        dia = dt.date.fromisoformat(a.dia)
    else:
        from .etapa3 import now_monterrey
        dia = dia_a_cerrar(now_monterrey())
    observados = {}
    if a.xlsx:
        from .records import load_records
        recs, _ = load_records(a.xlsx)
        observados = {(r.zone, r.hour): r for r in recs if r.date == dia}
    res = cerrar_dia(MEM.abrir(a.memoria), V.init_store(a.pronosticos), dia, observados)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"cierre_{dia.isoformat()}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res["resumen"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
