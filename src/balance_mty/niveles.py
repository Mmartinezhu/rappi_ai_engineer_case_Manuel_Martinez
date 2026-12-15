"""Cuatro niveles de riesgo con cortes que dependen de la sensibilidad local de cada zona.

El factor de la zona compara su saturación habitual en seco con la de la ciudad; una zona que se satura con frecuencia
exige una probabilidad mayor para el mismo nivel, de modo que el aviso destaque lo que se aparta de su normalidad.
Solo cambia la etiqueta del nivel; la regla que decide si hay alerta (umbral tau global) no se modifica.
"""
from __future__ import annotations

import statistics as st

BLOQUES = ("almuerzo", "cena", "valle")
FACTOR_MIN, FACTOR_MAX = 0.7, 1.4
CORTE_MODERADO, CORTE_CRITICO = 0.10, 0.50


def factor_zona(model, zona: str) -> float:
    pz, pc = [], []
    for b in BLOQUES:
        z, n, _ = model.p_zone(zona, b, "seco")
        c = model.p_city(b, "seco")
        c = c[0] if isinstance(c, tuple) else c
        if z is not None and c:
            pz.append(z)
            pc.append(c)
    if not pz:
        return 1.0
    return max(FACTOR_MIN, min(FACTOR_MAX, st.mean(pz) / st.mean(pc)))


def cortes(model, zona: str, tau: float) -> dict:
    f = factor_zona(model, zona)
    mod, alto, crit = CORTE_MODERADO * f, tau * f, CORTE_CRITICO * f
    return {"factor": round(f, 3), "moderado": round(mod, 4), "alto": round(alto, 4), "critico": round(crit, 4)}


def nivel_local(p: float, c: dict) -> str:
    if p >= c["critico"]:
        return "critico"
    if p >= c["alto"]:
        return "alto"
    if p >= c["moderado"]:
        return "moderado"
    return "bajo"
