"""Motor de alertas: riesgo por zona, bloque horario y grupo de lluvia; pago objetivo; tabla de reglas versionada.

Todo se ajusta solo con fechas de entrenamiento (hasta TRAIN_END); las fechas finales quedan reservadas para evaluar.
El grupo de lluvia viene del canal meteorológico y es siempre identificable en cada alerta.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import statistics as st
from collections import defaultdict
from dataclasses import dataclass, field

from .records import Rec

VERSION = "reglas-v1"
TRAIN_END = dt.date(2024, 3, 23)          # D4: se reservan los últimos 7 días (24 a 30 de marzo)
PRIOR_STRENGTH = 6.0                      # peso del prior de ciudad al suavizar la probabilidad de zona
MIN_N_CELL = 6                            # observaciones mínimas de una celda para sustentar una acción
MIN_N_PAY = 8                             # observaciones mínimas de horas comparables para fijar un pago
CRITICAL_P = 0.50
MODERATE_P = 0.10
RAIN_GROUPS = ["seco", "lluvia_ligera", "lluvia_moderada_fuerte"]
LEVELS = ["bajo", "moderado", "alto", "critico"]


def block_of(hour: int) -> str:
    return "almuerzo" if 12 <= hour <= 14 else "cena" if 19 <= hour <= 21 else "valle"


def rain_group(mm: float) -> str:
    return "seco" if mm <= 0 else "lluvia_ligera" if mm < 2.5 else "lluvia_moderada_fuerte"


def level_of(p: float, tau: float) -> str:
    return "critico" if p >= CRITICAL_P else "alto" if p >= tau else "moderado" if p >= MODERATE_P else "bajo"


def split(recs: list[Rec], train_end: dt.date = TRAIN_END):
    return [r for r in recs if r.date <= train_end], [r for r in recs if r.date > train_end]


@dataclass
class Model:
    zone_cells: dict = field(default_factory=dict)      # (zona, bloque, grupo) -> [n, k]
    city_cells: dict = field(default_factory=dict)      # (bloque, grupo) -> [n, k]
    city_hours: dict = field(default_factory=dict)      # (bloque, grupo) -> horas distintas de ciudad (soporte efectivo)
    zone_hour: dict = field(default_factory=dict)       # (zona, hora) -> [n, k]   (regla horaria simple)
    pay: dict = field(default_factory=dict)             # (zona, bloque, grupo) -> {...}
    base_pay: dict = field(default_factory=dict)        # (zona, hora, tipo_dia) -> mediana seca
    zone_cap: dict = field(default_factory=dict)        # zona -> p95 de EARNINGS
    lift: dict = field(default_factory=dict)            # grupo de lluvia -> factor de aumento sobre el riesgo seco
    period: tuple = (None, None)
    n_rows: int = 0

    def p_city(self, block: str, rg: str):
        """La lluvia es una sola serie de ciudad: el soporte efectivo son las horas distintas, no las horas-zona."""
        c = self.city_cells.get((block, rg))
        return None if not c or self.city_hours.get((block, rg), 0) < MIN_N_CELL else c[1] / c[0]

    def p_zone(self, zone: str, block: str, rg: str):
        """Devuelve (p, n_zona, origen). Suaviza hacia el prior de ciudad. Si la celda de lluvia no tiene soporte de
        ciudad, usa el riesgo seco de la zona y bloque multiplicado por el factor de aumento agrupado de esa lluvia."""
        pc = self.p_city(block, rg)
        n, k = self.zone_cells.get((zone, block, rg), [0, 0])
        if pc is None:
            lf = self.lift.get(rg)
            if rg != "seco" and lf is not None:
                pd, nd, _ = self.p_zone(zone, block, "seco")
                if pd is not None:
                    return min(0.99, pd * lf), n, "seco_x_factor_de_lluvia"
            return None, n, "sin_estimacion"
        p = (k + PRIOR_STRENGTH * pc) / (n + PRIOR_STRENGTH)
        return p, n, ("zona" if n >= MIN_N_CELL else "zona_suavizada_con_ciudad")

    def p_hour_rule(self, zone: str, hour: int):
        n, k = self.zone_hour.get((zone, hour), [0, 0])
        return None if n == 0 else k / n


def fit(train: list[Rec], use_lift: bool = True) -> Model:
    m = Model()
    zc, cc, zh = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    pay_ok, pay_sat = defaultdict(list), defaultdict(list)
    dry_pay = defaultdict(list)
    zone_earn = defaultdict(list)
    ch = defaultdict(set)
    ok_hours = defaultdict(set)
    for r in train:
        ch[(block_of(r.hour), rain_group(r.rain))].add((r.date, r.hour))
        if not r.saturated:
            ok_hours[(block_of(r.hour), rain_group(r.rain))].add((r.date, r.hour))
        b, g = block_of(r.hour), rain_group(r.rain)
        for d, key in ((zc, (r.zone, b, g)), (cc, (b, g)), (zh, (r.zone, r.hour))):
            d[key][0] += 1
            d[key][1] += r.saturated
        # horas comparables no saturadas (ratio sano o intermedio, hasta 1,8) y saturadas, para el pago
        (pay_sat if r.saturated else pay_ok)[(r.zone, b, g)].append(r)
        (pay_sat if r.saturated else pay_ok)[("*", b, g)].append(r)
        if r.rain_cat == "seco":
            dry_pay[(r.zone, r.hour, r.daytype)].append(r.earn)
        zone_earn[r.zone].append(r.earn)
    m.zone_cells, m.city_cells, m.zone_hour = dict(zc), dict(cc), dict(zh)
    m.city_hours = {k: len(v) for k, v in ch.items()}
    # Factor de aumento por grupo de lluvia: saturaciones observadas / esperadas con la tasa seca de ciudad en el mismo bloque
    for g in RAIN_GROUPS[1:]:
        hrs = len({h for (b, gg), v in ch.items() if gg == g for h in v})
        n_g = sum(c[0] for (b, gg), c in cc.items() if gg == g)
        k_g = sum(c[1] for (b, gg), c in cc.items() if gg == g)
        exp = sum(c[0] * (cc[(b, "seco")][1] / cc[(b, "seco")][0]) for (b, gg), c in cc.items() if gg == g and (b, "seco") in cc and cc[(b, "seco")][0])
        if use_lift and hrs >= MIN_N_CELL and exp > 0:
            m.lift[g] = k_g / exp
    for k, v in dry_pay.items():
        if len(v) >= 3:
            m.base_pay[k] = st.median(v)
    for z, v in zone_earn.items():
        m.zone_cap[z] = sorted(v)[int(0.95 * (len(v) - 1))]
    keys = set(pay_ok) | set(pay_sat)
    for k in keys:
        ok, sat = pay_ok.get(k, []), pay_sat.get(k, [])
        m.pay[k] = {"n_ok": len(ok), "n_sat": len(sat),
                    "h_ok": len(ok_hours.get((k[1], k[2]), ())) if k[0] == "*" else len(ok),
                    "pago_ok": st.median([r.earn for r in ok]) if ok else None,
                    "pago_sat": st.median([r.earn for r in sat]) if sat else None,
                    "ratio_sat": st.median([r.orders / r.conn for r in sat if r.conn]) if sat else None}
    m.period = (min(r.date for r in train).isoformat(), max(r.date for r in train).isoformat())
    m.n_rows = len(train)
    return m


def pay_target(m: Model, zone: str, block: str, rg: str, base: float | None):
    """Pago objetivo y su sustento. Devuelve (objetivo, nivel_de_referencia, n, motivos_de_revision)."""
    reasons = []
    for key, nivel in (((zone, block, rg), "zona"), (("*", block, rg), "ciudad")):
        c = m.pay.get(key)
        if c and c["h_ok"] >= MIN_N_PAY and c["pago_ok"] is not None:
            if nivel == "ciudad":
                reasons.append("pago objetivo tomado de la ciudad por falta de horas comparables en la zona")
            if c["pago_sat"] is not None and c["pago_ok"] <= c["pago_sat"]:
                reasons.append("en horas comparables el pago de las horas sin saturar no supera al de las saturadas")
            cap = m.zone_cap.get(zone)
            tgt = c["pago_ok"] if cap is None else min(c["pago_ok"], cap)
            if base is not None and tgt <= base:
                reasons.append("el pago objetivo no supera al pago base")
            return tgt, nivel, c["h_ok"], reasons
    return None, "sin_sustento", 0, ["sin horas comparables suficientes para fijar un pago objetivo"]


def base_pay_for(m: Model, zone: str, hour: int, daytype: str, vigente: float | None = None):
    """Pago base: la entrada vigente si existe; si no, la referencia histórica seca. Siempre dice cuál usó."""
    if vigente is not None:
        return vigente, "entrada_vigente"
    v = m.base_pay.get((zone, hour, daytype))
    return (v, "referencia_historica") if v is not None else (None, "sin_dato")


def rules_table(m: Model, tau: float, zones: list[str], taus_info: dict) -> dict:
    """Tabla de reglas versionada: cada fila enlaza umbral, nivel, pago y su cálculo de origen."""
    rows = []
    for z in zones:
        for b in ("almuerzo", "cena", "valle"):
            for g in RAIN_GROUPS:
                p, n, origen = m.p_zone(z, b, g)
                if p is None:
                    rows.append({"zona": z, "bloque": b, "grupo_lluvia": g, "p_saturacion": None, "nivel": None,
                                 "n_celda": n, "origen_p": origen, "pago_objetivo": None,
                                 "alternativa_si_faltan_datos": "revision humana; sin alerta automatica"})
                    continue
                lvl = level_of(p, tau)
                tgt, nivel_ref, n_pay, motivos = pay_target(m, z, b, g, None)
                rows.append({"zona": z, "bloque": b, "grupo_lluvia": g, "p_saturacion": round(p, 4), "nivel": lvl,
                             "n_celda": n, "origen_p": origen, "emite_alerta": p >= tau,
                             "pago_objetivo": None if tgt is None else round(tgt, 2), "ref_pago": nivel_ref, "n_pago": n_pay,
                             "motivos_revision": motivos,
                             "alternativa_si_faltan_datos": "usar celda de ciudad; si tampoco hay soporte, revision humana"})
    body = {"version": VERSION, "periodo_entrenamiento": list(m.period), "filas_entrenamiento": m.n_rows,
            "umbral_alerta_p": tau,
            "umbrales": {"moderado": MODERATE_P, "alto": tau, "critico": CRITICAL_P},
            "calculo_origen": {
                "p_saturacion": "(k + m*p_ciudad)/(n + m) por zona, bloque horario y grupo de lluvia; m=%s; ratio > 1,8" % PRIOR_STRENGTH,
                "pago_objetivo": "mediana de EARNINGS de horas comparables no saturadas (zona, bloque, grupo); tope p95 de la zona; minimo %d horas" % MIN_N_PAY,
                "umbral_alerta": taus_info},
            "filas": rows}
    body["huella"] = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    return body


NEAR_KM = 6.0


def neighbors(zone: str, near: dict) -> list[str]:
    return near.get(zone, [])


@dataclass
class Alert:
    zona: str
    fecha: str
    hora: int
    nivel: str
    p: float
    grupo_lluvia: str
    fuente_lluvia: str
    origen_p: str
    n_celda: int
    pago_base: float | None
    fuente_pago_base: str
    pago_objetivo: float | None
    ref_pago: str
    ratio_proyectado: float | None
    hora_accion: str
    zonas_cercanas: list = field(default_factory=list)
    revision_humana: bool = False
    motivos: list = field(default_factory=list)
    regla: str = VERSION


def make_alert(m: Model, tau: float, zone: str, date: dt.date, hour: int, mm: float, fuente: str, lead_min: int,
               near_zones: list[str], pago_vigente: float | None = None, p_override: float | None = None) -> Alert | None:
    b, g = block_of(hour), rain_group(mm if mm is not None else 0.0)
    if p_override is not None:
        # Sin canal meteorológico (pronóstico ausente, parcial o caducado): solo riesgo por horario, sin pago objetivo.
        if p_override < tau:
            return None
        daytype = "fin_de_semana" if date.weekday() >= 5 else "entre_semana"
        base, fb = base_pay_for(m, zone, hour, daytype, pago_vigente)
        start = dt.datetime.combine(date, dt.time(hour)) - dt.timedelta(minutes=lead_min)
        return Alert(zone, date.isoformat(), hour, level_of(p_override, tau), round(p_override, 4), "desconocido", fuente,
                     "sin_canal_meteorologico", 0, None if base is None else round(base, 2), fb, None, "sin_sustento", None,
                     start.strftime("%Y-%m-%d %H:%M"), [], True,
                     ["sin pronóstico utilizable: alerta solo por horario y pago objetivo no fijado"])
    p, n, origen = m.p_zone(zone, b, g)
    if p is None:
        return Alert(zone, date.isoformat(), hour, "sin_estimacion", 0.0, g, fuente, origen, n, None, "sin_dato", None,
                     "sin_sustento", None, "", [], True, ["sin soporte suficiente para estimar riesgo"])
    if p < tau:
        return None
    daytype = "fin_de_semana" if date.weekday() >= 5 else "entre_semana"
    base, fb = base_pay_for(m, zone, hour, daytype, pago_vigente)
    tgt, ref, n_pay, motivos = pay_target(m, zone, b, g, base)
    c = m.pay.get((zone, b, g)) or m.pay.get(("*", b, g)) or {}
    vecinos = []
    for z in near_zones:
        pz, nz, oz = m.p_zone(z, b, g)
        if pz is not None and pz >= tau and nz >= MIN_N_CELL:
            vecinos.append({"zona": z, "p": round(pz, 3)})
    motivos = list(motivos)
    if n < MIN_N_CELL:
        motivos.append(f"la celda de la zona tiene {n} observaciones (minimo {MIN_N_CELL}); la probabilidad se suavizó con la ciudad")
    if fb != "entrada_vigente":
        motivos.append("pago base tomado de una referencia historica, no de una entrada vigente")
    revision = tgt is None or any(("no supera" in x) or ("sin horas" in x) for x in motivos) or n < MIN_N_CELL
    start = dt.datetime.combine(date, dt.time(hour)) - dt.timedelta(minutes=lead_min)
    return Alert(zone, date.isoformat(), hour, level_of(p, tau), round(p, 4), g, fuente, origen, n,
                 None if base is None else round(base, 2), fb, None if tgt is None else round(tgt, 2), ref,
                 c.get("ratio_sat"), start.strftime("%Y-%m-%d %H:%M"), vecinos, revision, motivos)
