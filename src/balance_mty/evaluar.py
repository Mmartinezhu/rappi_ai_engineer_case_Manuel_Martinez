"""Evaluación cronológica del motor con fechas finales reservadas, frente a una regla horaria simple."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from . import motor as M
from .records import Rec

TAU_GRID = [round(0.05 + 0.025 * i, 3) for i in range(0, 23)]       # 0,05 a 0,60


def f1(tp, fp, fn):
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def _score(pairs, tau):
    tp = sum(1 for p, y in pairs if p >= tau and y)
    fp = sum(1 for p, y in pairs if p >= tau and not y)
    fn = sum(1 for p, y in pairs if p < tau and y)
    return tp, fp, fn


def p_no_weather(m: M.Model, zone: str, hour: int):
    """Motor sin canal meteorológico: mismo modelo agregado sobre grupos de lluvia."""
    b = M.block_of(hour)
    n = sum(m.zone_cells.get((zone, b, g), [0, 0])[0] for g in M.RAIN_GROUPS)
    k = sum(m.zone_cells.get((zone, b, g), [0, 0])[1] for g in M.RAIN_GROUPS)
    nc = sum(m.city_cells.get((b, g), [0, 0])[0] for g in M.RAIN_GROUPS)
    kc = sum(m.city_cells.get((b, g), [0, 0])[1] for g in M.RAIN_GROUPS)
    if nc == 0:
        return None
    return (k + M.PRIOR_STRENGTH * kc / nc) / (n + M.PRIOR_STRENGTH)


def select_tau(train: list[Rec], use_lift: bool = True) -> dict:
    """Validación cruzada dejando fuera un día de entrenamiento: elige el umbral que maximiza F1 en cada regla."""
    days = sorted({r.date for r in train})
    pe, ph, pn = [], [], []
    for d in days:
        sub_tr = [r for r in train if r.date != d]
        m = M.fit(sub_tr, use_lift)
        for r in (x for x in train if x.date == d):
            y = r.saturated
            p = m.p_zone(r.zone, M.block_of(r.hour), M.rain_group(r.rain))[0]
            # Una hora sin estimación (abstención) cuenta como "sin alerta": así todos los diseños puntúan las mismas horas.
            pe.append((0.0 if p is None else p, y))
            q = m.p_hour_rule(r.zone, r.hour)
            ph.append((0.0 if q is None else q, y))
            w = p_no_weather(m, r.zone, r.hour)
            pn.append((0.0 if w is None else w, y))
    out = {}
    for name, pairs in (("motor", pe), ("horaria_simple", ph), ("motor_sin_lluvia", pn)):
        best = max(TAU_GRID, key=lambda t: (f1(*_score(pairs, t)), -t))
        tp, fp, fn = _score(pairs, best)
        out[name] = {"tau": best, "f1_cv": round(f1(tp, fp, fn), 4), "dias_cv": len(days), "observaciones": len(pairs)}
    return out


def metrics(rows):
    tp = sum(1 for a, y in rows if a and y)
    fp = sum(1 for a, y in rows if a and not y)
    fn = sum(1 for a, y in rows if not a and y)
    return {"alertas": tp + fp, "eventos": tp + fn, "aciertos": tp, "falsas_alarmas": fp, "omitidos": fn,
            "precision": tp / (tp + fp) if tp + fp else None, "cobertura": tp / (tp + fn) if tp + fn else None}


def evaluate(recs: list[Rec], taus: dict | None = None) -> dict:
    train, test = M.split(recs)
    m = M.fit(train)
    taus = taus or select_tau(train)
    t_e, t_h, t_n = taus["motor"]["tau"], taus["horaria_simple"]["tau"], taus["motor_sin_lluvia"]["tau"]
    variants = {
        "regla horaria simple": lambda r: (m.p_hour_rule(r.zone, r.hour) or 0) >= t_h,
        "motor sin lluvia": lambda r: (p_no_weather(m, r.zone, r.hour) or 0) >= t_n,
        "solo lluvia (cualquier precipitación)": lambda r: r.rain > 0,
        "motor con lluvia conocida (simulación)": lambda r: (m.p_zone(r.zone, M.block_of(r.hour), M.rain_group(r.rain))[0] or 0) >= t_e,
    }
    res = {"entrenamiento": {"periodo": list(m.period), "filas": len(train)},
           "evaluacion": {"periodo": [min(r.date for r in test).isoformat(), max(r.date for r in test).isoformat()],
                          "filas": len(test), "eventos": sum(r.saturated for r in test),
                          "eventos_en_seco": sum(r.saturated and r.rain_cat == "seco" for r in test),
                          "horas_ciudad_con_lluvia": len({(r.date, r.hour) for r in test if r.rain > 0})},
           "umbrales": taus, "variantes": {}}
    flags = {}
    for name, fn in variants.items():
        flags[name] = [(fn(r), r.saturated) for r in test]
        res["variantes"][name] = {"global": metrics(flags[name]), "en_seco": metrics([f for f, r in zip(flags[name], test) if r.rain_cat == "seco"]),
                                  "con_lluvia": metrics([f for f, r in zip(flags[name], test) if r.rain_cat != "seco"])}
        pz, pd = defaultdict(list), defaultdict(list)
        for f, r in zip(flags[name], test):
            pz[r.zone].append(f)
            pd[r.date.isoformat()].append(f)
        res["variantes"][name]["por_zona"] = {z: metrics(v) for z, v in sorted(pz.items())}
        res["variantes"][name]["por_dia"] = {d: metrics(v) for d, v in sorted(pd.items())}
    # Aporte incremental de la alerta preventiva por horario sobre el canal meteorológico, en seco y en total
    lluvia = flags["solo lluvia (cualquier precipitación)"]
    for name in ("regla horaria simple", "motor sin lluvia", "motor con lluvia conocida (simulación)"):
        a = flags[name]
        union = [(x[0] or y[0], x[1]) for x, y in zip(lluvia, a)]
        res["variantes"][name]["incremental_sobre_lluvia"] = {
            "cobertura_solo_lluvia": metrics(lluvia)["cobertura"], "cobertura_union": metrics(union)["cobertura"],
            "alertas_solo_lluvia": metrics(lluvia)["alertas"], "alertas_union": metrics(union)["alertas"],
            "alertas_adicionales": metrics(union)["alertas"] - metrics(lluvia)["alertas"],
            "eventos_adicionales_cubiertos": metrics(union)["aciertos"] - metrics(lluvia)["aciertos"]}
    return res


def onset_lags(recs: list[Rec]) -> dict:
    """Evidencia para el horizonte: desde el inicio de cada episodio de lluvia, cuántas horas tarda cada zona en saturarse."""
    by = defaultdict(dict)
    for r in recs:
        by[(r.date, r.hour)][r.zone] = r
    hours = sorted(by)
    rain = {k: next(iter(v.values())).rain for k, v in by.items()}
    eps, cur = [], []
    prev = None
    for k in hours:
        t = dt.datetime.combine(k[0], dt.time(k[1]))
        if rain[k] > 0 and (prev is not None and (t - prev) == dt.timedelta(hours=1) and cur):
            cur.append(k)
        elif rain[k] > 0:
            if cur:
                eps.append(cur)
            cur = [k]
        else:
            if cur:
                eps.append(cur)
            cur = []
        prev = t
    if cur:
        eps.append(cur)
    lag_count = defaultdict(int)
    zonas_con_sat, zonas_ep = 0, 0
    for ep in eps:
        t0 = dt.datetime.combine(ep[0][0], dt.time(ep[0][1]))
        for z in {z for z in by[ep[0]]}:
            zonas_ep += 1
            lags = []
            for k in ep:
                if by[k][z].saturated:
                    lags.append(int((dt.datetime.combine(k[0], dt.time(k[1])) - t0).total_seconds() // 3600))
            if lags:
                zonas_con_sat += 1
                lag_count[min(lags)] += 1
    return {"episodios": len(eps), "duracion_horas": [len(e) for e in eps], "zonas_episodio": zonas_ep,
            "con_saturacion_en_el_episodio": zonas_con_sat, "primer_retraso_horas": dict(sorted(lag_count.items()))}


def sweep(recs: list[Rec], taus=(0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50)) -> list[dict]:
    """Compromiso entre precisión, cobertura y falsas alarmas en las fechas reservadas. Solo informativo:
    el umbral operativo se fija con validación cruzada en entrenamiento, no con esta tabla."""
    train, test = M.split(recs)
    m = M.fit(train)
    rows = []
    for t in taus:
        for name, f in (("regla horaria simple", lambda r: (m.p_hour_rule(r.zone, r.hour) or 0) >= t),
                        ("motor con lluvia conocida (simulación)",
                         lambda r: (m.p_zone(r.zone, M.block_of(r.hour), M.rain_group(r.rain))[0] or 0) >= t)):
            x = metrics([(f(r), r.saturated) for r in test])
            rows.append({"regla": name, "umbral": t, **x})
    return rows
