"""reglas-v2: añade a la tabla v1 la regla de lluvia en hora pico y su pago objetivo, sin modificar la v1 (decisión D18, opción B).

La v2 conserva la regla horaria y el motor de la v1 y suma la regla R2. Cada fila de la tabla enlaza umbral, nivel y pago con su cálculo de origen,
muestra, periodo y alternativa cuando faltan datos. Todo se deriva de las fechas de entrenamiento; las reservadas solo se usan para evaluar, y como ya se
habían consultado antes la mejora no es una prueba limpia. Asociación, no efecto causal del pago."""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import statistics as st
from pathlib import Path

from . import evaluar as E
from . import motor as M
from . import patron as P
from . import records as REC

VERSION = "reglas-v2"
HEREDA = M.VERSION
MIN_EVENTOS_SOPORTE = 5          # por debajo se marca evidencia débil y se deriva a revisión humana
NIVEL_POR_GRUPO = {"lluvia_ligera": "alto", "lluvia_moderada_fuerte": "critico"}


def regla_r2(horas: list[int]):
    """Alerta: pronóstico de lluvia de al menos el umbral en una hora pico."""
    return lambda r: r.hour in horas and r.rain >= P.UMBRAL_LLUVIA_MM


def nivel_r2(mm: float) -> str | None:
    g = M.rain_group(mm)
    return NIVEL_POR_GRUPO.get(g)


def tabla(train, taus_info: dict) -> dict:
    """Tabla de reglas v2: parámetros, reglas con su origen y una fila de pago objetivo por zona y hora pico."""
    horas = P.horas_pico(train)
    ref = P.referencia_pago(train)
    bc, bo = P._bases_secas(train)
    ev = P.eventos_de_lluvia(train, horas, ref, bc, bo)
    con = [e for e in ev if e["con_refuerzo"] and e["pct_saturadas"] <= 10]
    sin = [e for e in ev if not e["con_refuerzo"]]
    objetivo = round(st.median(e["refuerzo_pago"] for e in con), 3) if con else None
    minimo = round(min(e["refuerzo_pago"] for e in con), 3) if con else None
    debil = len(con) < MIN_EVENTOS_SOPORTE
    n_ref = collections.Counter((r.zone, r.hour) for r in train if r.rain == 0)
    filas = []
    for (zona, hora), pago in sorted(ref.items()):
        if hora not in horas:
            continue
        filas.append({"zona": zona, "hora": hora, "referencia_seca_mxn": round(pago, 2), "n_referencia": n_ref[(zona, hora)],
                      "pago_objetivo_mxn": None if objetivo is None else round(pago * objetivo, 2),
                      "origen_pago_base": "referencia_historica", "derivar_a_revision_humana": debil,
                      "motivos_revision": (["soporte de menos de 5 eventos con refuerzo: evidencia débil"] if debil else []),
                      "alternativa_si_faltan_datos": "revision humana; sin pago automatico"})
    cuerpo = {
        "version": VERSION, "hereda": HEREDA, "periodo_entrenamiento": [min(r.date for r in train).isoformat(), max(r.date for r in train).isoformat()],
        "horas_pico": horas,
        "parametros": {"umbral_lluvia_mm": P.UMBRAL_LLUVIA_MM, "refuerzo_vigente_minimo": P.REFUERZO_MIN, "refuerzo_objetivo": objetivo,
                       "refuerzo_minimo_observado": minimo,
                       "ratio_sin_refuerzo": round(st.mean(e["ratio_medio"] for e in sin), 2) if sin else None,
                       "ratio_con_refuerzo": round(st.mean(e["ratio_medio"] for e in con), 2) if con else None},
        "reglas": [
            {"id": "R1", "nombre": "horaria por zona y hora", "origen": f"{HEREDA}: regla horaria simple", "umbral": taus_info["horaria_simple"],
             "cambia_respecto_de_v1": False},
            {"id": "R2", "nombre": "lluvia pronosticada en hora pico sin refuerzo de pago vigente",
             "condicion": f"lluvia >= {P.UMBRAL_LLUVIA_MM} mm en una hora pico y pago vigente < {P.REFUERZO_MIN} veces la referencia seca de la zona y hora",
             "niveles": {"lluvia_ligera": "alto", "lluvia_moderada_fuerte": "critico"},
             "origen": "eventos de lluvia en hora pico del periodo de entrenamiento, divididos por refuerzo de pago",
             "muestra": {"eventos_sin_refuerzo": len(sin), "eventos_con_refuerzo_efectivo": len(con),
                         "pct_saturadas_sin_refuerzo": [e["pct_saturadas"] for e in sin], "pct_saturadas_con_refuerzo": [e["pct_saturadas"] for e in con]},
             "soporte_por_nivel": {"lluvia_ligera": "1 evento sin refuerzo", "lluvia_moderada_fuerte": "1 evento sin refuerzo"},
             "alternativa_si_faltan_datos": "revision humana; sin alerta automatica",
             "retiro": "si el pago vigente ya es al menos 1,05 veces la referencia seca, la alerta se retira por refuerzo ya aplicado (no verificable con este libro)"}],
        "filas_pago": filas}
    cuerpo["huella"] = hashlib.sha256(json.dumps(cuerpo, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    return cuerpo


def evaluar(recs) -> dict:
    """v1 y v2 sobre las fechas reservadas, global, en seco, con lluvia, por zona y por día, y con costo en alertas por día."""
    train, test = M.split(recs)
    m = M.fit(train)
    taus = E.select_tau(train)
    t_h, t_e = taus["horaria_simple"]["tau"], taus["motor"]["tau"]
    horas = P.horas_pico(train)
    r2 = regla_r2(horas)
    horaria = lambda r: (m.p_hour_rule(r.zone, r.hour) or 0) >= t_h                                                        # noqa: E731
    motor = lambda r: (m.p_zone(r.zone, M.block_of(r.hour), M.rain_group(r.rain))[0] or 0) >= t_e                           # noqa: E731
    variantes = {"v1: regla horaria simple": horaria, "v1: motor con lluvia conocida": motor, "v2: R2 lluvia en hora pico": r2,
                 "v2: R1 o R2": lambda r: horaria(r) or r2(r), "v1: motor o v2 R2": lambda r: motor(r) or r2(r)}
    out = {}
    dias = len({r.date for r in test})
    for nombre, fn in variantes.items():
        flags = [(fn(r), r.saturated) for r in test]
        met = E.metrics(flags)
        met["f1"] = round(E.f1(met["aciertos"], met["falsas_alarmas"], met["omitidos"]), 3)
        pz, pd = collections.defaultdict(list), collections.defaultdict(list)
        for f, r in zip(flags, test):
            pz[r.zone].append(f)
            pd[r.date.isoformat()].append(f)
        out[nombre] = {"global": met, "en_seco": E.metrics([f for f, r in zip(flags, test) if r.rain_cat == "seco"]),
                       "con_lluvia": E.metrics([f for f, r in zip(flags, test) if r.rain_cat != "seco"]),
                       "alertas_por_dia": round(met["alertas"] / dias, 1),
                       "por_zona": {z: E.metrics(v) for z, v in sorted(pz.items())}, "por_dia": {d: E.metrics(v) for d, v in sorted(pd.items())}}
    return {"periodo_evaluacion": [min(r.date for r in test).isoformat(), max(r.date for r in test).isoformat()], "eventos": sum(r.saturated for r in test),
            "eventos_en_seco": sum(r.saturated and r.rain_cat == "seco" for r in test), "variantes": out}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="reglas-v2 y su evaluación frente a v1 (solo lectura)")
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--out", default="resultados/reglas_v2")
    a = ap.parse_args(argv)
    recs = REC.load_records(a.xlsx)[0]
    train, _ = M.split(recs)
    taus = E.select_tau(train)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "reglas_v2.json").write_text(json.dumps(tabla(train, taus), ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "evaluacion_v2.json").write_text(json.dumps(evaluar(recs), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
