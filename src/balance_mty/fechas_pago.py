"""Demanda en las fechas de pago de México: ¿suben los pedidos en la quincena?

La media del índice del grupo de días de pago se compara con dos escalas de ruido: la de los días ordinarios tomados de uno en uno y la de grupos de días
elegidos al azar del mismo tamaño, que es la comparación correcta porque una media de varios días varía menos que un día suelto.

Las ventanas se fijan antes de mirar los datos: el pago habitual de la quincena es el 15 y el 30 o el último día del mes, y si cae en fin de semana muchas
empresas pagan el viernes anterior. Para marzo de 2024 eso da el 29 de febrero (visible como el 1 y el 2 de marzo), el 15 y el 29 de marzo; cada ventana
cubre el día de pago y el siguiente. El 29 de marzo fue Viernes Santo con bancos cerrados el 28 y el 29, así que el pago pudo adelantarse al 27 y esa
variante se informa aparte. La demanda se compara solo en horas secas, hora por hora y zona por zona, para que la lluvia no se confunda con el pago."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import random
import statistics as st
from pathlib import Path

from . import records as REC

VENTANAS = {"principal": [1, 2, 15, 16, 29, 30],
            "adelantada": [1, 2, 15, 16, 27, 28],
            "solo_dia_de_pago": [1, 15, 29]}
SEMANA = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def _indice_por_dia(registros) -> dict[dt.date, float]:
    """Pedidos por zona y hora secas divididos entre la media de esa zona y hora en todas las horas secas del periodo; 1,0 es una demanda típica."""
    base = collections.defaultdict(list)
    for r in registros:
        if r.rain == 0:
            base[(r.zone, r.hour)].append(r.orders)
    ref = {k: st.mean(v) for k, v in base.items()}
    dia = collections.defaultdict(list)
    for r in registros:
        if r.rain == 0 and ref.get((r.zone, r.hour), 0) > 0:
            dia[r.date].append(r.orders / ref[(r.zone, r.hour)])
    return {d: st.mean(v) for d, v in dia.items() if v}


def comparar(registros, dias_de_mes: list[int]) -> dict:
    """Índice medio de los días del mes indicados frente al de los demás, con la posición del grupo entre todas las combinaciones posibles de días."""
    idx = _indice_por_dia(registros)
    pago = [d for d in idx if d.day in dias_de_mes]
    resto = [d for d in idx if d.day not in dias_de_mes]
    if not pago or not resto:
        return {"dias_de_pago": [d.isoformat() for d in pago], "sin_comparacion": True}
    m_pago, m_resto = st.mean(idx[d] for d in pago), st.mean(idx[d] for d in resto)
    sd = st.stdev(idx[d] for d in resto) if len(resto) > 1 else 0.0
    # escala del ruido: cuántos días ordinarios, tomados de uno en uno, igualan o superan la media del grupo
    mayores = sum(1 for d in resto if idx[d] >= m_pago)
    # y cuántos grupos de días elegidos al azar, del mismo tamaño y de entre todos los días, la igualan o superan (semilla fija, 20.000 sorteos)
    todos, azar = list(idx.values()), random.Random(2024)
    sorteos = 20000
    prop = sum(1 for _ in range(sorteos) if st.mean(azar.sample(todos, len(pago))) >= m_pago) / sorteos
    return {"dias_de_pago": [d.isoformat() for d in sorted(pago)], "indice_en_pago": round(m_pago, 3), "indice_resto": round(m_resto, 3),
            "diferencia_pct": round(100 * (m_pago / m_resto - 1), 2), "desviacion_entre_dias_ordinarios": round(sd, 3),
            "dias_ordinarios_con_indice_mayor_o_igual": mayores, "dias_ordinarios": len(resto),
            "proporcion_de_grupos_al_azar_con_media_mayor_o_igual": round(prop, 3)}


def por_dia(registros) -> list[dict]:
    idx = _indice_por_dia(registros)
    return [{"fecha": d.isoformat(), "dia": SEMANA[d.weekday()], "indice": round(v, 3)} for d, v in sorted(idx.items())]


def por_dia_de_la_semana(registros) -> dict:
    idx = _indice_por_dia(registros)
    g = collections.defaultdict(list)
    for d, v in idx.items():
        g[SEMANA[d.weekday()]].append(v)
    return {k: round(st.mean(g[k]), 3) for k in SEMANA if k in g}


def demanda_total_por_dia(registros) -> dict:
    """Pedidos totales por día, para que se vea cuánto de la variación es lluvia y no pago."""
    t, lluvia = collections.defaultdict(int), collections.defaultdict(bool)
    for r in registros:
        t[r.date] += r.orders
        lluvia[r.date] |= r.rain > 0
    con = [v for d, v in t.items() if lluvia[d]]
    sin = [v for d, v in t.items() if not lluvia[d]]
    return {"pedidos_dia_con_lluvia_media": round(st.mean(con)) if con else None, "pedidos_dia_sin_lluvia_media": round(st.mean(sin)) if sin else None}


def analizar(registros) -> dict:
    return {"ventanas": {k: comparar(registros, v) for k, v in VENTANAS.items()},
            "indice_por_dia_de_la_semana": por_dia_de_la_semana(registros),
            "indice_por_dia": por_dia(registros), "demanda_total": demanda_total_por_dia(registros),
            "metodo": "Índice = pedidos por zona y hora secas entre la media de esa zona y hora en todas las horas secas del periodo; solo se usan horas sin lluvia.",
            "limites": ["El periodo tiene 30 días y solo tres ventanas de pago, una de ellas en Semana Santa.",
                        "El día exacto de pago depende de cada empresa; las ventanas se fijaron por la costumbre general y no se ajustaron a los datos.",
                        "Una diferencia pequeña frente a la dispersión entre días ordinarios no distingue un efecto del ruido.",
                        "El índice mide demanda en horas secas, de modo que no recoge el efecto combinado de la lluvia y el pago."]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Demanda en las fechas de pago de México (solo lectura)")
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--out", default="resultados/fechas_pago")
    a = ap.parse_args(argv)
    res = analizar(REC.load_records(a.xlsx)[0])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "fechas_pago.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
