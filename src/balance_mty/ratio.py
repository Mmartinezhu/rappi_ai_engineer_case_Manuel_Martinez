"""Ratio órdenes por repartidor conectado y su clasificación.

Límites (de la especificación):
  sobreoferta   ratio < 0.5            (estricto)
  intermedia_baja 0.5 <= ratio < 0.9
  saludable     0.9 <= ratio <= 1.2    (incluye 0.9 y 1.2)
  intermedia_alta 1.2 < ratio <= 1.8
  saturacion    ratio > 1.8            (estricto)
Casos sin ratio: conectados = 0 con pedidos > 0 -> demanda_sin_conectados;
                 conectados = 0 y pedidos = 0   -> sin_actividad.
"""
from __future__ import annotations

OVERSUPPLY_MAX = 0.5
HEALTHY_MIN = 0.9
HEALTHY_MAX = 1.2
SATURATION_MIN = 1.8

CATEGORIES = [
    "sobreoferta", "intermedia_baja", "saludable", "intermedia_alta", "saturacion",
    "demanda_sin_conectados", "sin_actividad",
]


def classify(orders: int, connected: int) -> str:
    if connected == 0:
        return "demanda_sin_conectados" if orders > 0 else "sin_actividad"
    r = orders / connected
    if r < OVERSUPPLY_MAX:
        return "sobreoferta"
    if r > SATURATION_MIN:
        return "saturacion"
    if HEALTHY_MIN <= r <= HEALTHY_MAX:
        return "saludable"
    return "intermedia_baja" if r < HEALTHY_MIN else "intermedia_alta"


def ratio(orders: int, connected: int):
    return None if connected == 0 else orders / connected
