"""Patrón de interacción entre lluvia, hora pico y pago, detectado en el libro.

Los eventos de lluvia en hora pico del libro (D12) se dividen en los que recibieron un refuerzo de pago y los que no. Este módulo
mide esa interacción solo con las fechas de entrenamiento, derivando todo de los datos, y comprueba la regla resultante en las fechas reservadas.
Es una evidencia de asociación en 7 eventos de lluvia, no una estimación causal, y no modifica el motor de la etapa 3."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import statistics as st
from pathlib import Path

from . import records as REC

CORTE = dt.date(2024, 3, 24)        # primera fecha reservada, la misma de la etapa 3
UMBRAL_LLUVIA_MM = 0.5              # D1: la categoría ligera empieza en cualquier lluvia medible; aquí basta con que llueva en la hora
REFUERZO_MIN = 1.05                 # un refuerzo de pago es un pago medio de al menos 5 % sobre la referencia seca de la misma zona y hora
TAU = 0.15                          # el mismo umbral del motor de la etapa 3
SATURACION = "saturacion"


def horas_pico(entrenamiento) -> list[int]:
    """Horas cuyo volumen medio de pedidos por zona-hora es al menos el doble del volumen medio global, en entrenamiento."""
    por_hora = collections.defaultdict(list)
    for r in entrenamiento:
        por_hora[r.hour].append(r.orders)
    media = st.mean(r.orders for r in entrenamiento)
    return sorted(h for h, v in por_hora.items() if st.mean(v) >= 2 * media)


def referencia_pago(entrenamiento) -> dict:
    """Pago mediano por pedido en horas secas, por zona y hora."""
    d = collections.defaultdict(list)
    for r in entrenamiento:
        if r.rain == 0:
            d[(r.zone, r.hour)].append(r.earn)
    return {k: st.median(v) for k, v in d.items()}


def _bloques(horas: list[int]) -> dict[int, tuple[int, ...]]:
    """Agrupa horas pico consecutivas en bloques."""
    out, actual = {}, []
    for h in horas + [None]:
        if actual and (h is None or h != actual[-1] + 1):
            for x in actual:
                out[x] = tuple(actual)
            actual = []
        if h is not None:
            actual.append(h)
    return out


def eventos_de_lluvia(registros, horas: list[int], ref: dict, base_conn: dict, base_ped: dict) -> list[dict]:
    """Un evento es una fecha y un bloque pico con lluvia media de al menos el umbral. Para cada uno: refuerzo de pago, cambio de
    conectados y de pedidos respecto a una referencia seca de la misma zona y hora, y proporción de zonas-horas saturadas."""
    bl = _bloques(horas)
    grupos = collections.defaultdict(list)
    for r in registros:
        if r.hour in bl:
            grupos[(r.date, bl[r.hour])].append(r)
    out = []
    for (fecha, bloque), rr in sorted(grupos.items()):
        if st.mean(r.rain for r in rr) < UMBRAL_LLUVIA_MM:
            continue
        ok = [r for r in rr if (r.zone, r.hour) in ref and (r.zone, r.hour) in base_conn]
        if not ok:
            continue
        out.append({
            "fecha": fecha.isoformat(), "horas": f"{bloque[0]}-{bloque[-1]}", "lluvia_mm_media": round(st.mean(r.rain for r in rr), 2),
            "refuerzo_pago": round(st.mean(r.earn / ref[(r.zone, r.hour)] for r in ok), 3),
            "conectados_vs_seco": round(st.mean(r.conn / base_conn[(r.zone, r.hour)] for r in ok), 3),
            "pedidos_vs_seco": round(st.mean(r.orders / base_ped[(r.zone, r.hour)] for r in ok), 3),
            "pct_saturadas": round(100 * st.mean(r.ratio_cat == SATURACION for r in rr), 1),
            "ratio_medio": round(st.mean(r.orders / r.conn for r in rr if r.conn), 2),
            "zonas_horas": len(rr), "con_refuerzo": st.mean(r.earn / ref[(r.zone, r.hour)] for r in ok) >= REFUERZO_MIN})
    return out


def _bases_secas(entrenamiento):
    c, o = collections.defaultdict(list), collections.defaultdict(list)
    for r in entrenamiento:
        if r.rain == 0:
            c[(r.zone, r.hour)].append(r.conn)
            o[(r.zone, r.hour)].append(r.orders)
    return {k: st.mean(v) for k, v in c.items()}, {k: st.mean(v) for k, v in o.items()}


def _metricas(registros, pred) -> dict:
    tp = fp = fn = 0
    for r in registros:
        y, p = r.ratio_cat == SATURACION, pred(r)
        tp += p and y
        fp += p and not y
        fn += (not p) and y
    pr = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    return {"aciertos": tp, "falsas_alarmas": fp, "omitidos": fn, "precision": round(pr, 3), "cobertura": round(rc, 3),
            "f1": round(2 * pr * rc / (pr + rc), 3) if pr + rc else 0.0}


def analizar(registros, corte: dt.date = CORTE) -> dict:
    entr = [r for r in registros if r.date < corte]
    test = [r for r in registros if r.date >= corte]
    horas = horas_pico(entr)
    ref = referencia_pago(entr)
    bc, bo = _bases_secas(entr)
    ev_entr = eventos_de_lluvia(entr, horas, ref, bc, bo)
    ev_test = eventos_de_lluvia(test, horas, ref, bc, bo)
    sin = [e for e in ev_entr if not e["con_refuerzo"]]
    con = [e for e in ev_entr if e["con_refuerzo"]]
    ph = collections.defaultdict(list)
    for r in entr:
        ph[(r.zone, r.hour)].append(r.ratio_cat == SATURACION)
    ph = {k: st.mean(v) for k, v in ph.items()}
    horaria = lambda r: ph.get((r.zone, r.hour), 0.0) >= TAU                        # noqa: E731
    lluvia_pico = lambda r: r.hour in horas and r.rain >= UMBRAL_LLUVIA_MM          # noqa: E731
    # pago objetivo: la mediana de los refuerzos de entrenamiento con saturación de 10 % o menos; el soporte se informa y es débil
    efectivos = sorted(e["refuerzo_pago"] for e in con if e["pct_saturadas"] <= 10)
    objetivo = None
    if efectivos:
        objetivo = {"refuerzo_mediano": round(st.median(efectivos), 3), "refuerzo_minimo_observado": efectivos[0], "eventos_de_soporte": len(efectivos),
                    "evidencia": "débil: menos de cinco eventos" if len(efectivos) < 5 else "suficiente", "derivar_a_revision_humana": len(efectivos) < 5}
    pagos_en_horas_bajas = _pagos_altos_en_horas_bajas(registros, ref, horas)
    return {
        "corte": corte.isoformat(), "horas_pico": horas,
        "eventos_entrenamiento": ev_entr, "eventos_reservados": ev_test,
        "resumen_entrenamiento": {
            "sin_refuerzo": {"eventos": len(sin), "pct_saturadas_medio": round(st.mean(e["pct_saturadas"] for e in sin), 1) if sin else None},
            "con_refuerzo": {"eventos": len(con), "pct_saturadas_medio": round(st.mean(e["pct_saturadas"] for e in con), 1) if con else None}},
        "pago_objetivo": objetivo,
        "evaluacion_reservadas": {"regla_horaria": _metricas(test, horaria), "regla_lluvia_en_hora_pico": _metricas(test, lluvia_pico),
                                  "union": _metricas(test, lambda r: horaria(r) or lluvia_pico(r))},
        "evaluacion_entrenamiento_lluvia_pico": _metricas(entr, lluvia_pico),
        "pagos_altos_en_horas_bajas": pagos_en_horas_bajas,
        "limites": ["La regla se formuló solo con eventos de entrenamiento, pero las fechas reservadas ya se habían consultado en etapas anteriores: es una comprobación de consistencia, no una prueba limpia.",
                    f"Los dos eventos reservados son ambos sin refuerzo; la precisión de la regla depende de que no haya refuerzo, y en entrenamiento {len(con)} de {len(ev_entr)} eventos lo tuvieron.",
                    "Siete eventos de lluvia en total: asociación, no efecto causal del pago."]}


def _pagos_altos_en_horas_bajas(registros, ref, horas) -> list[dict]:
    """Fechas con un refuerzo de pago de más de 40 % sobre la referencia seca en toda la ciudad, y proporción de ese tiempo que cae
    en horas que no son pico. Relaciona la calibración mensual con el hallazgo de lluvia."""
    por_dia_hora = collections.defaultdict(list)
    for r in registros:
        if (r.zone, r.hour) in ref and r.rain == 0:
            por_dia_hora[(r.date, r.hour)].append(r.earn / ref[(r.zone, r.hour)])
    out = collections.defaultdict(list)
    for (d, h), v in por_dia_hora.items():
        if st.mean(v) > 1.4:
            out[d].append(h)
    return [{"fecha": d.isoformat(), "horas": sorted(hs), "horas_pico": sorted(h for h in hs if h in horas), "horas_bajas": sorted(h for h in hs if h not in horas)}
            for d, hs in sorted(out.items())]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Patrón de lluvia, hora pico y pago en el libro (solo lectura)")
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--out", default="resultados/patron")
    a = ap.parse_args(argv)
    registros = REC.load_records(a.xlsx)[0]
    res = analizar(registros)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "patron.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
