"""Uso: python -m balance_mty.etapa2 [--xlsx RUTA] [--out resultados]

Genera resultados.json, CSV de apoyo, cinco PNG y pagina.html. Solo lee el libro.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

from . import analisis as A
from . import graficas as G
from .pagina import build_page
from .records import load_records


def _clean(o):
    import numpy as np
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if k != "ref"}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    return o


def run(xlsx: str, out: Path) -> dict:
    recs, bad = load_records(xlsx)
    out.mkdir(parents=True, exist_ok=True)
    res = {"filas_validas": len(recs), "filas_descartadas": bad,
           "critico": A.critical(recs), "lluvia": A.rain_effect(recs), "territorial": A.territorial(recs),
           "calibracion": A.calibration(recs), "pago": A.pay_saturation(recs)}
    res = _clean(res)
    (out / "resultados.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, rows in (("territorial_por_dia.csv", res["territorial"]["por_dia"]),
                       ("calibracion_por_fecha.csv", res["calibracion"]["por_fecha"]),
                       ("calibracion_ejemplos.csv", res["calibracion"]["ejemplos"])):
        with open(out / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    G.fig1_heatmap(res["critico"], out / "fig1_zonas_horas_criticas.png")
    G.fig2_lluvia(res["lluvia"], out / "fig2_factor_lluvia.png")
    G.fig3_territorial(res["territorial"], out / "fig3_sensibilidad_territorial.png")
    G.fig4_calibracion(res["calibracion"], out / "fig4_calibracion_pagos.png")
    G.fig5_pago(res["pago"], out / "fig5_pago_y_saturacion.png")
    (out / "pagina.html").write_text(build_page(res), encoding="utf-8")
    return res


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Etapa 2: cinco análisis, gráficas y página de resultados")
    p.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    p.add_argument("--out", default="resultados")
    a = p.parse_args(argv)
    if not a.xlsx or not Path(a.xlsx).is_file():
        print("Falta el Excel: indica --xlsx o BALANCE_XLSX_PATH. Calibración pendiente.", file=sys.stderr)
        return 2
    run(a.xlsx, Path(a.out))
    print(f"Listo: {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
