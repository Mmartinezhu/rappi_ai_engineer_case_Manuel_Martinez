"""Uso: python -m balance_mty.clima [--xlsx RUTA] [--out datos_clima] [--start 2024-03-01] [--end 2024-03-30]

Descarga precipitación horaria de Open-Meteo para un punto interior de cada zona (archivo y pronóstico histórico),
verifica pertenencia, límites compartidos, solapamientos y desplazamiento de la malla, y compara con la lluvia del libro.
Solo se envían coordenadas de las zonas y fechas; no se envía ningún dato de la operación.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
from collections import defaultdict
from pathlib import Path

from shapely.geometry import Point

from . import geo
from . import openmeteo as OM
from .records import load_records


def _corr(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((x - mb) ** 2 for x in b))
    return None if sa == 0 or sb == 0 else sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def excel_rain_by_hour(recs) -> dict:
    """Serie de ciudad del libro (idéntica en las 14 zonas); se verifica."""
    by = defaultdict(set)
    for r in recs:
        by[f"{r.date.isoformat()}T{r.hour:02d}:00"].add(r.rain)
    multi = [k for k, v in by.items() if len(v) > 1]
    return {k: next(iter(v)) for k, v in by.items()}, len(multi)


def compare(series: OM.Serie, excel: dict, umbral_mm: float = 0.1) -> dict:
    om = series.por_hora()
    keys = sorted(k for k in excel if om.get(k) is not None)
    x = [excel[k] for k in keys]
    y = [om[k] for k in keys]
    wx = [v >= umbral_mm for v in x]
    wy = [v >= umbral_mm for v in y]
    tp = sum(a and b for a, b in zip(wx, wy))
    return {"horas_comparadas": len(keys), "correlacion_horaria": _corr(x, y),
            "mm_libro": sum(x), "mm_open_meteo": sum(y),
            "horas_lluvia_libro": sum(wx), "horas_lluvia_om": sum(wy), "coinciden_lluvia": tp,
            "sensibilidad": tp / sum(wx) if sum(wx) else None, "precision": tp / sum(wy) if sum(wy) else None}


def barrido_desfases(series: dict, excel: dict, maxlag: int = 96, umbral: float = 0.1) -> dict:
    """series: zona -> Serie. Compara el libro en la hora t con Open-Meteo en t+lag, solo sobre el tramo solapado."""
    ks = sorted(excel)
    x = [excel[k] for k in ks]
    best = None
    lag0 = []
    for z, s in series.items():
        om = s.por_hora()
        y = [om.get(k) for k in ks]
        for lag in range(-maxlag, maxlag + 1):
            a, b = [], []
            for i in range(len(ks)):
                j = i + lag
                if 0 <= j < len(ks) and y[j] is not None:
                    a.append(x[i])
                    b.append(y[j])
            c = _corr(a, b) if len(a) > 30 else None
            if lag == 0 and c is not None:
                lag0.append(c)
            if c is not None and (best is None or c > best["correlacion"]):
                wa = [v >= umbral for v in a]
                wb = [v >= umbral for v in b]
                best = {"correlacion": c, "desfase_h": lag, "zona": z, "horas_solapadas": len(a),
                        "horas_lluvia_libro": sum(wa), "coinciden": sum(p and q for p, q in zip(wa, wb))}
    return {"mejor": best, "desfases_probados": 2 * maxlag + 1, "correlacion_desfase_cero": [min(lag0), max(lag0)]}


def dias_con_lluvia(excel: dict, umbral: float = 0.1) -> list[str]:
    return sorted({k[:10] for k, v in excel.items() if v >= umbral})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Clima de Open-Meteo para las zonas")
    ap.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    ap.add_argument("--out", default="datos_clima")
    ap.add_argument("--start", default="2024-03-01")
    ap.add_argument("--end", default="2024-03-30")
    a = ap.parse_args(argv)
    if not a.xlsx or not Path(a.xlsx).is_file():
        print("Falta el Excel: indica --xlsx o BALANCE_XLSX_PATH.", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    start, end = dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end)
    zones = geo.load_zones(a.xlsx)
    pts = geo.zone_points(zones)
    rel = geo.pair_relations(zones)
    recs, _ = load_records(a.xlsx)
    excel, multi = excel_rain_by_hour(recs)

    barrido, series_por_fuente = {}, {"archivo": {}, "pronostico_historico": {}}
    report = {"puntos": pts, "relaciones": rel, "lluvia_libro_horas_con_valores_distintos_entre_zonas": multi, "zonas": {}}
    for z, p in pts.items():
        entry = {"punto_pedido": [p["lon"], p["lat"]], "metodo_punto": p["metodo"]}
        for fuente in ("archivo", "pronostico_historico"):
            try:
                s = OM.fetch(fuente, p["lat"], p["lon"], start, end)
            except OM.ClimaError as e:
                entry[fuente] = {"error": str(e)}
                continue
            series_por_fuente[fuente][z] = s
            (out / f"serie_{fuente}_{p['zone_id']}.json").write_text(json.dumps(s.__dict__, ensure_ascii=False), encoding="utf-8")
            cell = (s.lon_malla, s.lat_malla)
            entry[fuente] = {
                "celda_malla": list(cell), "desplazamiento_km": geo.km(p["lon"], p["lat"], *cell),
                "celda_dentro_de_su_zona": bool(zones[z]["geom"].covers(Point(*cell))) if p["pertenencia_verificable"] else None,
                "celda_cae_en": geo.containing_zones(zones, *cell) if p["pertenencia_verificable"] else None,
                "pertenencia_de_celda": "verificable" if p["pertenencia_verificable"] else "indeterminada (geometría truncada)", "parcial": s.parcial, "notas": s.notas,
                "comparacion_con_libro": compare(s, excel),
            }
        report["zonas"][z] = entry
    for fuente in ("archivo", "pronostico_historico"):
        cells = defaultdict(list)
        for z, e in report["zonas"].items():
            if "celda_malla" in e.get(fuente, {}):
                cells[tuple(e[fuente]["celda_malla"])].append(z)
        report[f"zonas_que_comparten_celda_{fuente}"] = [v for v in cells.values() if len(v) > 1]
    for fuente, sr in series_por_fuente.items():
        if sr:
            barrido[fuente] = barrido_desfases(sr, excel)
    report["barrido_desfases"] = barrido
    report["dias_con_lluvia_libro"] = dias_con_lluvia(excel)
    (out / "informe_geo_clima.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
