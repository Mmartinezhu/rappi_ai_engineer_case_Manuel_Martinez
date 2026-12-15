"""Uso: python -m balance_mty.etapa3 [--xlsx RUTA] [--out resultados/etapa3] [--sin-red]

Ajusta el motor con las fechas de entrenamiento, escribe la tabla de reglas versionada, evalúa en las fechas reservadas,
reproduce un evento, ejecuta en vivo (si hay red) y genera la página de justificación.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
from pathlib import Path

from . import evaluar as E
from . import geo
from . import motor as M
from . import vivo as V
from .pagina3 import build_page
from .records import load_records

NEAR_KM = 6.0


def now_monterrey() -> dt.datetime:
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Monterrey")).replace(tzinfo=None)
    except Exception:                                           # noqa: BLE001  Monterrey sin horario de verano desde 2022
        return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=-6)).replace(tzinfo=None)


def near_zones(zones: dict, pts: dict) -> dict:
    rel = geo.pair_relations(zones)
    near = {z: set() for z in zones}
    for r in rel["solapamientos"] + rel["limites_compartidos"]:
        a, b = r["zonas"]
        near[a].add(b)
        near[b].add(a)
    for a in zones:
        for b in zones:
            if a != b and geo.km(pts[a]["lon"], pts[a]["lat"], pts[b]["lon"], pts[b]["lat"]) <= NEAR_KM:
                near[a].add(b)
    return {z: sorted(v) for z, v in near.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Etapa 3: motor de alertas")
    ap.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    ap.add_argument("--out", default="resultados/etapa3")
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
    zones_list = sorted({r.zone for r in train})          # catálogo tomado solo del entrenamiento

    rules = M.rules_table(model, tau, zones_list, taus)
    (out / "reglas-v1.json").write_text(json.dumps(rules, ensure_ascii=False, indent=1), encoding="utf-8")
    cols = ["zona", "bloque", "grupo_lluvia", "p_saturacion", "nivel", "emite_alerta", "n_celda", "origen_p", "pago_objetivo", "ref_pago", "n_pago", "motivos_revision", "alternativa_si_faltan_datos"]
    with open(out / "reglas-v1.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rules["filas"]:
            w.writerow({**r, "motivos_revision": " | ".join(r.get("motivos_revision", []))})

    ev = E.evaluate(recs, taus)
    sin_factor = E.select_tau(train, use_lift=False)["motor"]
    ev["comparacion_de_disenos_cv"] = {
        "motor_sin_respaldo_de_factor": {"tau": sin_factor["tau"], "f1_cv": sin_factor["f1_cv"]},
        "motor_con_respaldo_de_factor": {"tau": taus["motor"]["tau"], "f1_cv": taus["motor"]["f1_cv"]},
        "regla_horaria_simple": {"tau": taus["horaria_simple"]["tau"], "f1_cv": taus["horaria_simple"]["f1_cv"]},
        "motor_sin_lluvia": {"tau": taus["motor_sin_lluvia"]["tau"], "f1_cv": taus["motor_sin_lluvia"]["f1_cv"]}}
    ev["barrido_informativo"] = E.sweep(recs)
    ev["retraso_saturacion_tras_inicio_de_lluvia"] = E.onset_lags(recs)
    (out / "evaluacion.json").write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")

    zones = geo.load_zones(a.xlsx)
    pts = geo.zone_points(zones)
    near = near_zones(zones, pts)
    rep = V.replay(recs, model, tau, dt.date.fromisoformat(a.replay), near)
    (out / f"reproduccion_{a.replay}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")

    live = None
    if not a.sin_red:
        con = V.init_store(out / "pronosticos.sqlite")
        live = V.run_live(model, tau, taus["motor_sin_lluvia"]["tau"], pts, near, now_monterrey(), store=con)
        con.close()
        (out / "ejecucion_en_vivo.json").write_text(json.dumps(live, ensure_ascii=False, indent=1), encoding="utf-8")
    geo_report = json.loads(Path("datos_clima/informe_geo_clima.json").read_text(encoding="utf-8")) if Path("datos_clima/informe_geo_clima.json").exists() else None
    (out / "pagina_motor.html").write_text(build_page(rules, ev, rep, live, geo_report, near), encoding="utf-8")
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
