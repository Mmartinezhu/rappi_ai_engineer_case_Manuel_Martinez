"""Cinco análisis de la etapa 2. Funciones puras sobre una lista de Rec.

Convenciones: pedidos expuestos = pedidos en horas saturadas (no son pérdidas comprobadas).
Los intervalos son percentiles 2,5 y 97,5 de un bootstrap por fecha (remuestreo de días).
"""
from __future__ import annotations

import math
import statistics as st
from collections import defaultdict

import numpy as np

from .records import RAIN_CATS, Rec

SEED = 20240301
BOOT = 2000
MIN_SAT_EVENTS = 10          # soporte mínimo por zona para estimar sola
HIGH_PAY_FACTOR = 1.15       # pago alto = al menos 15 % sobre la referencia
MIN_REF_OBS = 3              # observaciones mínimas para la referencia por zona, hora y tipo de día


def _rng():
    return np.random.default_rng(SEED)


def _ci(per_date: dict, stat, boot=BOOT):
    """per_date: fecha -> vector numpy. stat: vector sumado -> número."""
    dates = sorted(per_date)
    if len(dates) < 2:
        return None, None
    mat = np.array([per_date[d] for d in dates], dtype=float)
    rng = _rng()
    vals = []
    for _ in range(boot):
        idx = rng.integers(0, len(dates), len(dates))
        v = stat(mat[idx].sum(axis=0))
        if v is not None and math.isfinite(v):
            vals.append(v)
    if not vals:
        return None, None
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


# ---------------------------------------------------------------- análisis 1
def critical(recs: list[Rec]) -> dict:
    zones = sorted({r.zone for r in recs})
    cell = defaultdict(lambda: [0, 0, 0])          # (zona, hora) -> [saturadas, válidas, pedidos expuestos]
    for r in recs:
        c = cell[(r.zone, r.hour)]
        c[1] += 1
        if r.saturated:
            c[0] += 1
            c[2] += r.orders
    matrix = [[cell[(z, h)][0] / cell[(z, h)][1] if cell[(z, h)][1] else 0 for h in range(24)] for z in zones]
    per_zone = []
    for z in zones:
        rs = [r for r in recs if r.zone == z]
        sat = [r for r in rs if r.saturated]
        per_zone.append({"zona": z, "horas_validas": len(rs), "eventos": len(sat),
                         "proporcion": len(sat) / len(rs), "pedidos_expuestos": sum(r.orders for r in sat),
                         "pedidos_totales": sum(r.orders for r in rs)})
    per_hour = []
    for h in range(24):
        rs = [r for r in recs if r.hour == h]
        sat = [r for r in rs if r.saturated]
        per_hour.append({"hora": h, "horas_validas": len(rs), "eventos": len(sat), "proporcion": len(sat) / len(rs)})
    top = sorted(((k, v) for k, v in cell.items()), key=lambda kv: (-kv[1][0], kv[0]))[:10]
    sat_all = [r for r in recs if r.saturated]
    dry_sat = [r for r in sat_all if r.rain_cat == "seco"]
    return {
        "zonas": zones, "matriz": matrix, "por_zona": per_zone, "por_hora": per_hour,
        "top_celdas": [{"zona": k[0], "hora": k[1], "eventos": v[0], "horas_validas": v[1],
                        "proporcion": v[0] / v[1], "pedidos_expuestos": v[2]} for k, v in top],
        "total": {"horas_validas": len(recs), "eventos": len(sat_all),
                  "pedidos_expuestos": sum(r.orders for r in sat_all),
                  "pedidos_totales": sum(r.orders for r in recs),
                  "eventos_en_seco": len(dry_sat), "eventos_con_lluvia": len(sat_all) - len(dry_sat)},
    }


# ---------------------------------------------------------------- pareo seco
def dry_index(recs: list[Rec]) -> dict:
    idx = defaultdict(list)
    for r in recs:
        if r.rain_cat == "seco":
            idx[(r.zone, r.hour, r.dow)].append(r)
    return idx


def match_rain(recs: list[Rec]) -> tuple[list[dict], int]:
    """Cada hora con lluvia se compara con las horas secas de la misma zona, hora y día de la semana."""
    idx = dry_index(recs)
    out, dropped = [], 0
    for r in recs:
        if r.rain_cat == "seco":
            continue
        base = idx.get((r.zone, r.hour, r.dow), [])
        if not base:
            dropped += 1
            continue
        out.append({"rec": r, "n0": len(base),
                    "o0": sum(b.orders for b in base) / len(base), "c0": sum(b.conn for b in base) / len(base),
                    "sat0": sum(b.saturated for b in base) / len(base)})
    return out, dropped


def _vec(ms: list[dict]) -> np.ndarray:
    # [O1, C1, O0, C0, n, sat1, sat0]
    return np.array([sum(m["rec"].orders for m in ms), sum(m["rec"].conn for m in ms),
                     sum(m["o0"] for m in ms), sum(m["c0"] for m in ms), len(ms),
                     sum(m["rec"].saturated for m in ms), sum(m["sat0"] for m in ms)], dtype=float)


def _per_date(ms):
    g = defaultdict(list)
    for m in ms:
        g[m["rec"].date].append(m)
    return {d: _vec(v) for d, v in g.items()}


def _ratio_change(v):
    if v[1] == 0 or v[3] == 0 or v[2] == 0:
        return None
    return (v[0] / v[1]) / (v[2] / v[3]) - 1


def _sat_diff(v):
    return None if v[4] == 0 else (v[5] - v[6]) / v[4]


# ---------------------------------------------------------------- análisis 2
def rain_effect(recs: list[Rec]) -> dict:
    ms, dropped = match_rain(recs)
    later = sum(1 for m in ms if any(b.date > m["rec"].date for b in dry_index(recs)[(m["rec"].zone, m["rec"].hour, m["rec"].dow)]))
    groups = {c: [m for m in ms if m["rec"].rain_cat == c] for c in RAIN_CATS[1:]}
    groups["toda lluvia"] = ms
    res = []
    for name, g in groups.items():
        if not g:
            continue
        v = _vec(g)
        pd = _per_date(g)
        r1, r0 = v[0] / v[1], v[2] / v[3]
        d_o, d_c = v[0] / v[2] - 1, v[1] / v[3] - 1
        lr = math.log(r1 / r0) if r1 > 0 and r0 > 0 else None
        share_o = (math.log(v[0] / v[2]) / lr) if lr and abs(lr) > 1e-9 else None
        lo, hi = _ci(pd, _sat_diff)
        rlo, rhi = _ci(pd, _ratio_change)
        res.append({"categoria": name, "horas_zona": int(v[4]), "horas_ciudad": len({(m['rec'].date, m['rec'].hour) for m in g}),
                    "fechas": len(pd), "ratio_lluvia": r1, "ratio_base_seca": r0,
                    "cambio_ratio": r1 / r0 - 1, "cambio_ratio_ic": [rlo, rhi],
                    "cambio_pedidos": d_o, "cambio_conectados": d_c, "parte_log_por_pedidos": share_o,
                    "sat_lluvia": v[5] / v[4], "sat_base_seca": v[6] / v[4],
                    "dif_sat": (v[5] - v[6]) / v[4], "dif_sat_ic": [lo, hi],
                    "soporte_base_min": min(m["n0"] for m in g)})
    return {"filas": res, "horas_sin_base_seca": dropped, "horas_con_control_posterior": later, "horas_pareadas": len(ms)}


# ---------------------------------------------------------------- análisis 3
def territorial(recs: list[Rec]) -> dict:
    ms, _ = match_rain(recs)
    zones = sorted({m["rec"].zone for m in ms})
    rows, per_day = [], []
    for z in zones:
        g = [m for m in ms if m["rec"].zone == z]
        v = _vec(g)
        pd = _per_date(g)
        lo, hi = _ci(pd, _sat_diff)
        rows.append({"zona": z, "horas_lluvia": int(v[4]), "eventos_lluvia": int(v[5]), "fechas_lluvia": len(pd),
                     "sat_lluvia": v[5] / v[4], "sat_base_seca": v[6] / v[4], "dif": (v[5] - v[6]) / v[4],
                     "ic": [lo, hi], "bajo_soporte": v[5] < MIN_SAT_EVENTS})
        for d, vec in sorted(pd.items()):
            per_day.append({"zona": z, "fecha": d.isoformat(), "horas_lluvia": int(vec[4]), "eventos": int(vec[5]),
                            "dif": (vec[5] - vec[6]) / vec[4] if vec[4] else None})
    low = [r for r in rows if r["bajo_soporte"]]
    pooled = None
    if low:
        g = [m for m in ms if m["rec"].zone in {r["zona"] for r in low}]
        v = _vec(g)
        lo, hi = _ci(_per_date(g), _sat_diff)
        pooled = {"zonas": [r["zona"] for r in low], "horas_lluvia": int(v[4]), "eventos_lluvia": int(v[5]),
                  "dif": (v[5] - v[6]) / v[4], "ic": [lo, hi]}
    allv = _vec(ms)
    # Heterogeneidad: dispersión de la diferencia entre zonas frente a lo esperable por azar (bootstrap por fecha).
    return {"zonas": rows, "por_dia": per_day, "agrupado_bajo_soporte": pooled,
            "global": {"dif": _sat_diff(allv), "ic": list(_ci(_per_date(ms), _sat_diff)), "horas": int(allv[4])},
            "min_eventos": MIN_SAT_EVENTS}


# ---------------------------------------------------------------- análisis 4
def _median(xs):
    return st.median(xs) if xs else None


def pay_reference(recs: list[Rec]) -> dict:
    """Referencia explícita: mediana de EARNINGS en horas secas de la misma zona, hora y tipo de día.
    Si hay menos de MIN_REF_OBS observaciones: mediana seca de la zona y hora; si no, de la zona."""
    dry = [r for r in recs if r.rain_cat == "seco"]
    a, b, c = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in dry:
        a[(r.zone, r.hour, r.daytype)].append(r.earn)
        b[(r.zone, r.hour)].append(r.earn)
        c[r.zone].append(r.earn)
    ref, level = {}, defaultdict(int)
    for r in recs:
        k = (r.zone, r.hour, r.daytype)
        if k in ref:
            continue
        if len(a[k]) >= MIN_REF_OBS:
            ref[k], lv = _median(a[k]), "zona_hora_tipo_dia"
        elif len(b[(r.zone, r.hour)]) >= MIN_REF_OBS:
            ref[k], lv = _median(b[(r.zone, r.hour)]), "zona_hora"
        else:
            ref[k], lv = _median(c[r.zone]), "zona"
        level[lv] += 1
    return {"ref": ref, "niveles": dict(level)}


def calibration(recs: list[Rec], factor: float = HIGH_PAY_FACTOR) -> dict:
    pr = pay_reference(recs)
    ref = pr["ref"]
    high = lambda r: r.earn >= factor * ref[(r.zone, r.hour, r.daytype)]
    joint = [r for r in recs if high(r) and r.over]
    hp = [r for r in recs if high(r)]
    norm = [r for r in recs if not high(r)]
    by_date = defaultdict(lambda: {"conjuntos": 0, "pago_alto": 0, "sobreoferta": 0, "gasto_aprox": 0.0, "gasto_exceso": 0.0})
    for r in recs:
        d = by_date[r.date]
        d["sobreoferta"] += r.over
        if high(r):
            d["pago_alto"] += 1
    for r in joint:
        d = by_date[r.date]
        d["conjuntos"] += 1
        d["gasto_aprox"] += r.earn * r.orders
        d["gasto_exceso"] += (r.earn - ref[(r.zone, r.hour, r.daytype)]) * r.orders
    rows = []
    for d, v in sorted(by_date.items()):
        same = [w["conjuntos"] for e, w in by_date.items() if e != d and e.weekday() == d.weekday()]
        rows.append({"fecha": d.isoformat(), "dia": d.weekday(), **v,
                     "ref_mismo_dia_semana": (sum(same) / len(same)) if same else None})
    # Sensibilidad al umbral de pago alto
    sens = []
    for f in (1.10, 1.15, 1.25):
        hp_f = [r for r in recs if r.earn >= f * ref[(r.zone, r.hour, r.daytype)]]
        sens.append({"factor": f, "horas_pago_alto": len(hp_f),
                     "conjuntos": sum(r.over for r in hp_f),
                     "sobreoferta_en_pago_alto": sum(r.over for r in hp_f) / len(hp_f) if hp_f else None})
    return {
        "referencia": "mediana de EARNINGS en horas secas, misma zona, hora y tipo de día (entre semana o fin de semana)",
        "niveles_referencia": pr["niveles"], "factor_pago_alto": factor,
        "horas_pago_alto": len(hp), "horas_pago_normal": len(norm),
        "sobreoferta_en_pago_alto": sum(r.over for r in hp) / len(hp) if hp else None,
        "sobreoferta_en_pago_normal": sum(r.over for r in norm) / len(norm) if norm else None,
        "eventos_conjuntos": len(joint),
        "gasto_aprox_total": sum(r.earn * r.orders for r in joint),
        "gasto_exceso_total": sum((r.earn - ref[(r.zone, r.hour, r.daytype)]) * r.orders for r in joint),
        "por_fecha": rows,
        "top_fechas": sorted(rows, key=lambda x: (-x["gasto_exceso"], x["fecha"]))[:10],
        "sensibilidad": sens,
        "ejemplos": [{"zona": r.zone, "fecha": r.date.isoformat(), "hora": r.hour, "pago": r.earn,
                      "referencia": ref[(r.zone, r.hour, r.daytype)], "pedidos": r.orders, "conectados": r.conn}
                     for r in sorted(joint, key=lambda r: -(r.earn - ref[(r.zone, r.hour, r.daytype)]) * r.orders)[:15]],
    }


# ---------------------------------------------------------------- análisis 5
def _design(recs, earn_rain_interaction=False, with_controls=True, zone_hour=True, rain=True):
    zones = sorted({r.zone for r in recs})
    cols = ["const", "pago10"]
    X = []
    for r in recs:
        row = [1.0, r.earn / 10.0]
        if with_controls:
            if zone_hour:
                row += [1.0 if r.zone == z else 0.0 for z in zones[1:]]
                row += [1.0 if r.hour == h else 0.0 for h in range(1, 24)]
            if rain:
                row += [1.0 if r.rain_cat == c else 0.0 for c in RAIN_CATS[1:]]
        if earn_rain_interaction:
            row += [r.earn / 10.0 if r.rain_cat != "seco" else 0.0]
        X.append(row)
    return np.array(X)


def _ols(X, y):
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return beta


def _boot_coef(recs, X, y, pos, boot=400):
    dates = sorted({r.date for r in recs})
    rows_by_date = defaultdict(list)
    for i, r in enumerate(recs):
        rows_by_date[r.date].append(i)
    rng = _rng()
    vals = []
    for _ in range(boot):
        pick = rng.integers(0, len(dates), len(dates))
        idx = np.concatenate([rows_by_date[dates[j]] for j in pick])
        b = _ols(X[idx], y[idx])
        vals.append(b[pos])
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


def pay_saturation(recs: list[Rec]) -> dict:
    y = np.array([1.0 if r.saturated else 0.0 for r in recs])
    out: dict = {}
    # Modelo 0: sin controles
    X0 = _design(recs, with_controls=False)
    b0 = _ols(X0, y)
    out["agregado"] = {"coef_por_10_mxn": float(b0[1]), "ic": _boot_coef(recs, X0, y, 1)}
    # Modelo 1: controla zona, hora y categoría de lluvia
    X1 = _design(recs)
    b1 = _ols(X1, y)
    out["condicionado"] = {"coef_por_10_mxn": float(b1[1]), "ic": _boot_coef(recs, X1, y, 1)}
    # Descomposición del ajuste: un control a la vez
    out["ajustes"] = {
        "sin_controles": float(b0[1]),
        "solo_lluvia": float(_ols(_design(recs, zone_hour=False), y)[1]),
        "solo_zona_hora": float(_ols(_design(recs, rain=False), y)[1]),
        "los_tres": float(b1[1]),
    }
    # Modelo 2: interacción con lluvia (efecto adicional del pago cuando llueve)
    X2 = _design(recs, earn_rain_interaction=True)
    b2 = _ols(X2, y)
    out["interaccion"] = {"coef_seco_por_10": float(b2[1]), "coef_extra_lluvia_por_10": float(b2[-1]),
                          "ic_extra": _boot_coef(recs, X2, y, X2.shape[1] - 1)}
    # Respuesta del pago a la saturación previa (misma zona, hora anterior)
    idx = {(r.zone, r.date, r.hour): r for r in recs}
    import datetime as dt
    pairs = []
    for r in recs:
        t = dt.datetime.combine(r.date, dt.time(r.hour)) - dt.timedelta(hours=1)
        p = idx.get((r.zone, t.date(), t.hour))
        if p is not None:
            pairs.append((r, p))
    sub = [a for a, _ in pairs]
    ys = np.array([a.earn for a in sub])
    prev = np.array([1.0 if p.saturated else 0.0 for _, p in pairs])
    zones = sorted({a.zone for a in sub})
    Xl = np.column_stack([np.ones(len(sub)), prev,
                          np.array([[1.0 if a.zone == z else 0.0 for z in zones[1:]] for a in sub]),
                          np.array([[1.0 if a.hour == h else 0.0 for h in range(1, 24)] for a in sub]),
                          np.array([[1.0 if a.rain_cat == c else 0.0 for c in RAIN_CATS[1:]] for a in sub])])
    bl = _ols(Xl, ys)
    X_raw = np.column_stack([np.ones(len(sub)), prev])
    br = _ols(X_raw, ys)
    out["respuesta_a_saturacion_previa"] = {
        "pares": len(sub), "dif_mxn_sin_controles": float(br[1]), "dif_mxn_condicionada": float(bl[1]),
        "ic_condicionada": _boot_coef(sub, Xl, ys, 1)}
    # Tasa de saturación por quintil de pago: agregada y por lluvia
    earn = np.array([r.earn for r in recs])
    cuts = np.percentile(earn, [20, 40, 60, 80])
    q = np.searchsorted(cuts, earn, side="right")
    def rate(mask):
        return [float(y[mask & (q == k)].mean()) if (mask & (q == k)).any() else None for k in range(5)]
    wet = np.array([r.rain_cat != "seco" for r in recs])
    out["quintiles"] = {"cortes_mxn": [float(c) for c in cuts], "todos": rate(np.ones(len(recs), bool)),
                        "seco": rate(~wet), "lluvia": rate(wet),
                        "n_seco": [int(((~wet) & (q == k)).sum()) for k in range(5)],
                        "n_lluvia": [int((wet & (q == k)).sum()) for k in range(5)]}
    # Solapamiento de la distribución de pagos entre seco y lluvia
    bins = np.arange(math.floor(earn.min()), math.ceil(earn.max()) + 2, 2.0)
    h_dry, _ = np.histogram(earn[~wet], bins=bins)
    h_wet, _ = np.histogram(earn[wet], bins=bins)
    ov = float(np.minimum(h_dry / h_dry.sum(), h_wet / h_wet.sum()).sum())
    lo_d, hi_d = np.percentile(earn[~wet], [5, 95])
    out["solapamiento"] = {"coeficiente": ov, "mediana_seco": float(np.median(earn[~wet])),
                           "mediana_lluvia": float(np.median(earn[wet])),
                           "lluvia_dentro_p5_p95_seco": float(((earn[wet] >= lo_d) & (earn[wet] <= hi_d)).mean())}
    out["nota"] = "Asociaciones del histórico; no se atribuye causalidad porque el pago pudo fijarse en respuesta a la demanda o a la saturación previa."
    return out
