"""Ejecución en vivo con pronóstico de Open-Meteo y reproducción local de un evento histórico.

Fallos controlados: si Open-Meteo falla en una zona se consulta MET Norway; si ambos fallan, o la serie llega parcial o
caducada, la zona degrada a alerta solo por horario con revisión humana; nunca se inventa un valor ni se reasigna una zona. Cada pronóstico se guarda con su fecha.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import asdict
from pathlib import Path

from . import evaluar as E
from . import metno as MN
from . import motor as M
from . import openmeteo as OM
from .records import Rec

DEFAULT_LEAD_MIN = 90         # supuesto de tiempo necesario para actuar (lectura, decisión y publicación); configurable
MAX_EDAD_MIN = 45             # un pronóstico más viejo que esto se considera caducado


def init_store(path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path))
    con.execute("""CREATE TABLE IF NOT EXISTS pronosticos (
        obtenida_utc TEXT, zona TEXT, fuente TEXT, lat_malla REAL, lon_malla REAL, hora_local TEXT, mm REAL,
        PRIMARY KEY (obtenida_utc, zona, hora_local))""")
    return con


def save_forecast(con, zona: str, s: OM.Serie) -> int:
    rows = [(s.servidor_utc or s.obtenida_utc, zona, s.fuente, s.lat_malla, s.lon_malla, h, v) for h, v in zip(s.horas, s.mm)]
    con.executemany("INSERT OR REPLACE INTO pronosticos VALUES (?,?,?,?,?,?,?)", rows)
    con.commit()
    return len(rows)


def run_live(model: M.Model, tau: float, tau_sin_lluvia: float, points: dict, near: dict, now_local: dt.datetime,
             lead_min: int = DEFAULT_LEAD_MIN, horizons=(1, 2, 3), fetcher=None, store=None,
             max_edad_min: float = MAX_EDAD_MIN, now_utc: dt.datetime | None = None, reloj=None, extra=None) -> dict:
    """now_local: hora local de Monterrey (naive) según el reloj del equipo.

    Fase 1 consulta todas las zonas sin abortar por una; fase 2 fija UNA hora base para todo el ciclo (corrige un
    reloj local desfasado con la cabecera Date del servidor); fase 3 genera las alertas.

    extra: regla adicional opcional (reglas-v2). Se llama solo con un valor de pronóstico válido, como
    extra(zona, fecha, hora, mm, fuente, lead_min, zonas_cercanas, alerta_v1_o_None) y devuelve la alerta fusionada o None.
    Sin ella el comportamiento es el de la v1, sin cambios."""
    fetcher = fetcher or MN.con_respaldo()            # Open-Meteo y, si falla en una zona, MET Norway
    utcnow = reloj or (lambda: dt.datetime.now(dt.timezone.utc))
    t_inicio = now_utc or utcnow()
    incidents, fetched = [], {}
    for zone, p in points.items():
        try:
            fetched[zone] = (fetcher("pronostico", p["lat"], p["lon"], forecast_hours=max(horizons) + 1, past_hours=0, ahora=now_utc), None)
        except (OM.ClimaError, ValueError, KeyError, TypeError) as e:        # cualquier fallo queda aislado en su zona
            fetched[zone] = (None, f"{type(e).__name__}: {e}")
    # Fase 2: reloj de referencia. El instante de decisión es el final de las consultas, no el inicio.
    t_fin = utcnow() if (reloj or now_utc is None) else now_utc
    skew = None
    for serie, _ in fetched.values():
        if serie is not None and serie.servidor_utc:
            # El desfase se mide con el reloj local al RECIBIR esa respuesta y la cabecera Date de esa misma respuesta;
            # así el tiempo que tardan las demás consultas no se confunde con un reloj desajustado.
            srv = dt.datetime.fromisoformat(serie.servidor_utc)
            skew = (dt.datetime.fromisoformat(serie.obtenida_utc) - srv).total_seconds()
            if abs(skew) > 120:
                off = serie.utc_offset_s if serie.utc_offset_s is not None else -6 * 3600
                now_local = ((t_fin - dt.timedelta(seconds=skew)) + dt.timedelta(seconds=off)).replace(tzinfo=None)
                incidents.append({"zona": "(todas)", "incidencia": f"el reloj local difiere {skew / 3600:+.2f} h del servidor de Open-Meteo; se usa la hora del servidor ({now_local.isoformat(timespec='minutes')} en Monterrey)"})
            break
    if skew is None or abs(skew) <= 120:
        now_local = now_local + (t_fin - t_inicio)
    base_hour = now_local.replace(minute=0, second=0, microsecond=0)
    wanted = {h: base_hour + dt.timedelta(hours=h) for h in horizons}
    # Fase 3: alertas
    alerts = []
    for zone, (serie, err) in fetched.items():
        if serie is not None and not err:
            first = dt.datetime.fromisoformat(serie.horas[0])
            if first != base_hour:
                err = f"pronóstico desfasado: su primera hora es {serie.horas[0]} y la hora base es {base_hour.isoformat(timespec='minutes')}"
            elif OM.esta_caducada(serie, max_edad_min, t_fin):
                err = "pronóstico caducado"
            elif store is not None:
                save_forecast(store, zone, serie)
        mm = serie.por_hora() if serie is not None and not err else {}
        fuente_txt = "met-norway-pronostico" if serie is not None and serie.fuente == MN.FUENTE else "open-meteo-pronostico"
        if err:
            incidents.append({"zona": zone, "incidencia": err})
        elif serie.fuente == MN.FUENTE:
            incidents.append({"zona": zone, "incidencia": "; ".join(serie.notas)})
        elif serie.parcial:
            incidents.append({"zona": zone, "incidencia": "pronóstico parcial: " + "; ".join(serie.notas)})
        for h, t in wanted.items():
            key = t.strftime("%Y-%m-%dT%H:00")
            val = mm.get(key)
            if val is not None:
                a = M.make_alert(model, tau, zone, t.date(), t.hour, val, fuente_txt, lead_min, near.get(zone, []))
            else:
                if not err:
                    incidents.append({"zona": zone, "incidencia": f"sin dato para {key}"})
                pw = E.p_no_weather(model, zone, t.hour)
                a = M.make_alert(model, tau_sin_lluvia, zone, t.date(), t.hour, None, "respaldo-horario", lead_min,
                                 near.get(zone, []), p_override=pw) if pw is not None else None
            d = asdict(a) if a is not None else None
            if extra is not None and val is not None:
                d = extra(zone, t.date(), t.hour, val, fuente_txt, lead_min, near.get(zone, []), d)
            if d is not None:
                d.setdefault("lluvia_mm", round(val, 2) if val is not None else None)
                disponibles = (t - now_local).total_seconds() / 60          # desde el instante real de decisión
                d["horizonte_h"] = h
                d["minutos_disponibles"] = round(disponibles)
                d["margen_min"] = round(disponibles - lead_min)
                alerts.append(d)
    return {"ahora_local": now_local.isoformat(timespec="minutes"), "ahora_local_exacta": now_local.isoformat(), "desfase_reloj_s": skew, "hora_base": base_hour.isoformat(timespec="minutes"),
            "lead_min": lead_min, "horizontes": list(horizons), "alertas": alerts, "incidencias": incidents}


def replay(recs: list[Rec], model: M.Model, tau: float, day: dt.date, near: dict, lead_min: int = DEFAULT_LEAD_MIN, extra=None) -> dict:
    """Reproducción local: con la lluvia del libro como clima conocido, hora a hora, contra la saturación realizada."""
    out, tp, fp, fn = [], 0, 0, 0
    sat = {(r.zone, r.hour): r for r in recs if r.date == day}
    zones = sorted({z for z, _ in sat})
    for hour in range(24):
        for z in zones:
            r = sat[(z, hour)]
            a = M.make_alert(model, tau, z, day, hour, r.rain, "libro (clima conocido)", lead_min, near.get(z, []))
            alerta = asdict(a) if a else None
            if extra is not None:                       # regla adicional (reglas-v2); sin ella es la reproducción de la v1
                alerta = extra(z, day, hour, r.rain, "libro (clima conocido)", lead_min, near.get(z, []), alerta)
            real = r.saturated
            tp += bool(alerta and real)
            fp += bool(alerta and not real)
            fn += bool(not alerta and real)
            if alerta or real:
                d = dict(alerta) if alerta else {"zona": z, "hora": hour, "nivel": None}
                d.update({"saturada_realmente": real, "ratio_real": round(r.orders / r.conn, 2) if r.conn else None,
                          "lluvia_mm": r.rain})
                out.append(d)
    return {"fecha": day.isoformat(), "aciertos": tp, "falsas_alarmas": fp, "omitidos": fn, "eventos": out}
