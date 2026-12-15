"""Gasto de pago: lo pagado de más en horas bajas, lo pagado en eventos de lluvia y lo que costaría cubrir los eventos sin refuerzo.

Aproxima la exposición económica como (pago por pedido menos la referencia seca de la misma zona y hora) por los pedidos recibidos. No mide pagos
reales ni el efecto de los pedidos que el refuerzo atrae: es una cifra de orden de magnitud con pocos eventos, y los costos por hora evitada
son asociaciones con pocos eventos, no efectos causales. Todo parte de las fechas de entrenamiento para la referencia."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics as st
from pathlib import Path

from . import patron as P
from . import records as REC


def _exceso(rr, ref) -> float:
    """MXN pagados sobre la referencia seca de cada zona y hora, por los pedidos recibidos; negativo si se pagó menos."""
    return sum((r.earn - ref[(r.zone, r.hour)]) * r.orders for r in rr if (r.zone, r.hour) in ref)


def _costo_hasta(rr, ref, refuerzo: float | None, solo_aumentos: bool = False) -> int | None:
    """MXN que costaría llevar el pago observado hasta refuerzo × referencia seca, por los pedidos recibidos. Neto cuando el pago observado estaba por
    debajo de la referencia (la diferencia completa); con solo_aumentos no se resta nada donde el pago observado ya superaba ese nivel."""
    if refuerzo is None:
        return None
    pasos = [(refuerzo * ref[(r.zone, r.hour)] - r.earn) * r.orders for r in rr if (r.zone, r.hour) in ref]
    return round(sum(max(x, 0.0) for x in pasos) if solo_aumentos else sum(pasos))


def horas_bajas(registros, ref, horas_pico: list[int]) -> list[dict]:
    """Fechas con refuerzo de más de 40 % en toda la ciudad en horas que no son pico: gasto sobre la referencia y proporción de sobreoferta."""
    out = []
    for f in P._pagos_altos_en_horas_bajas(registros, ref, horas_pico):
        d = dt.date.fromisoformat(f["fecha"])
        rr = [r for r in registros if r.date == d and r.hour in f["horas_bajas"] and (r.zone, r.hour) in ref]
        out.append({"fecha": f["fecha"], "horas": f["horas_bajas"], "gasto_sobre_referencia_mxn": round(_exceso(rr, ref)), "pedidos": sum(r.orders for r in rr),
                    "zonas_horas": len(rr), "zonas_horas_en_sobreoferta": sum(r.ratio_cat == "sobreoferta" for r in rr)})
    return out


def eventos(registros, ref, horas_pico: list[int], base_conn, base_ped, refuerzo_objetivo: float | None, refuerzo_minimo: float | None = None) -> list[dict]:
    """Por evento de lluvia en hora pico: gasto sobre la referencia, costo incremental de llegar al refuerzo objetivo y saturación."""
    out = []
    for e in P.eventos_de_lluvia(registros, horas_pico, ref, base_conn, base_ped):
        d = dt.date.fromisoformat(e["fecha"])
        h0, h1 = map(int, e["horas"].split("-"))
        rr = [r for r in registros if r.date == d and h0 <= r.hour <= h1 and (r.zone, r.hour) in ref]
        costo_objetivo = _costo_hasta(rr, ref, refuerzo_objetivo)
        out.append({"fecha": e["fecha"], "horas": e["horas"], "refuerzo_pago": e["refuerzo_pago"], "con_refuerzo": e["con_refuerzo"], "pedidos": sum(r.orders for r in rr),
                    "gasto_sobre_referencia_mxn": round(_exceso(rr, ref)), "costo_de_llevar_a_refuerzo_objetivo_mxn": costo_objetivo,
                    "costo_de_llevar_a_refuerzo_minimo_mxn": _costo_hasta(rr, ref, refuerzo_minimo),
                    "costo_solo_aumentos_al_objetivo_mxn": _costo_hasta(rr, ref, refuerzo_objetivo, True),
                    "costo_solo_aumentos_al_minimo_mxn": _costo_hasta(rr, ref, refuerzo_minimo, True),
                    "zonas_horas": len(rr), "zonas_horas_saturadas": sum(r.ratio_cat == P.SATURACION for r in rr)})
    return out


def analizar(registros, corte: dt.date = P.CORTE) -> dict:
    entr = [r for r in registros if r.date < corte]
    horas = P.horas_pico(entr)
    ref = P.referencia_pago(entr)
    bc, bo = P._bases_secas(entr)
    ev_entr = P.eventos_de_lluvia(entr, horas, ref, bc, bo)
    efectivos = [e["refuerzo_pago"] for e in ev_entr if e["con_refuerzo"] and e["pct_saturadas"] <= 10]
    objetivo = round(st.median(efectivos), 3) if efectivos else None
    minimo = round(min(efectivos), 3) if efectivos else None
    bajas = horas_bajas(registros, ref, horas)
    ev = eventos(registros, ref, horas, bc, bo, objetivo, minimo)
    con = [e for e in ev if e["con_refuerzo"]]
    sin = [e for e in ev if not e["con_refuerzo"]]
    sat_sin = sum(e["zonas_horas_saturadas"] for e in sin) / sum(e["zonas_horas"] for e in sin) if sin else None
    for e in con:           # costo por zona-hora saturada evitada frente a la saturación media de los eventos sin refuerzo; solo asociación
        if sat_sin is not None:
            evitadas = sat_sin * e["zonas_horas"] - e["zonas_horas_saturadas"]
            e["zonas_horas_saturadas_evitadas"] = round(evitadas, 1)
            e["costo_por_zona_hora_evitada_mxn"] = round(e["gasto_sobre_referencia_mxn"] / evitadas) if evitadas > 0 else None
    liberado = sum(b["gasto_sobre_referencia_mxn"] for b in bajas)
    def total(clave: str) -> int | None:
        v = [e[clave] for e in sin]
        return None if not v or any(x is None for x in v) else sum(v)
    costo_minimo, costo_objetivo = total("costo_de_llevar_a_refuerzo_minimo_mxn"), total("costo_de_llevar_a_refuerzo_objetivo_mxn")
    return {"corte": corte.isoformat(), "refuerzo_objetivo": objetivo, "refuerzo_minimo_observado": minimo,
            "horas_bajas_con_pago_alto": bajas, "gasto_total_en_horas_bajas_mxn": liberado,
            "zonas_horas_en_sobreoferta_en_horas_bajas": [sum(b["zonas_horas_en_sobreoferta"] for b in bajas), sum(b["zonas_horas"] for b in bajas)],
            "eventos_de_lluvia": ev, "saturacion_media_sin_refuerzo": None if sat_sin is None else round(sat_sin, 3),
            "reasignacion": {"presupuesto_liberado_mxn": liberado, "costo_de_cubrir_eventos_sin_refuerzo_al_minimo_mxn": costo_minimo,
                             "costo_de_cubrirlos_al_objetivo_mxn": costo_objetivo,
                             "costo_solo_aumentos_al_minimo_mxn": total("costo_solo_aumentos_al_minimo_mxn"),
                             "costo_solo_aumentos_al_objetivo_mxn": total("costo_solo_aumentos_al_objetivo_mxn"), "eventos_sin_refuerzo": len(sin),
                             "base_del_costo": "pago observado en el evento hasta refuerzo por referencia seca, por los pedidos recibidos (neto)",
                             "alcanza_para_el_minimo": None if costo_minimo is None else liberado >= costo_minimo,
                             "alcanza_para_el_objetivo": None if costo_objetivo is None else liberado >= costo_objetivo},
            "limites": ["La exposición se aproxima como pago sobre la referencia seca por pedidos recibidos; no son pagos reales.",
                        "Los costos por zona-hora evitada son asociaciones en 7 eventos, no efectos causales del pago.",
                        "El refuerzo no se cobra solo sobre los pedidos observados: un refuerzo mayor atrae más conectados y puede cambiar los pedidos atendidos.",
                        "La referencia seca viene de las fechas de entrenamiento y los eventos incluyen fechas reservadas ya consultadas."]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Gasto de pago y reasignación (solo lectura)")
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--out", default="resultados/gasto")
    a = ap.parse_args(argv)
    res = analizar(REC.load_records(a.xlsx)[0])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "gasto.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
