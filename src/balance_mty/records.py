"""Registros validados de RAW_DATA y categorías de lluvia."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from . import ratio as R
from .workbook import open_workbook, read_sheet, to_date, to_float, to_int

# Cortes horarios de la AMS: ligera < 2,5 mm; moderada 2,5 a 7,6 mm; fuerte > 7,6 mm.
LIGHT_MAX = 2.5
MODERATE_MAX = 7.6
RAIN_CATS = ["seco", "ligera", "moderada", "fuerte"]


def rain_category(mm: float) -> str:
    if mm <= 0:
        return "seco"
    if mm < LIGHT_MAX:
        return "ligera"
    if mm <= MODERATE_MAX:
        return "moderada"
    return "fuerte"


@dataclass(frozen=True)
class Rec:
    zone: str
    date: dt.date
    hour: int
    conn: int
    orders: int
    earn: float
    rain: float
    dow: int           # 0 = lunes
    ratio_cat: str
    rain_cat: str

    @property
    def saturated(self) -> bool:
        return self.ratio_cat == "saturacion"

    @property
    def over(self) -> bool:
        return self.ratio_cat == "sobreoferta"

    @property
    def daytype(self) -> str:
        return "fin_de_semana" if self.dow >= 5 else "entre_semana"


def load_records(path) -> tuple[list[Rec], int]:
    wb = open_workbook(path)
    try:
        sheet = read_sheet(wb, "RAW_DATA")
    finally:
        wb.close()
    recs, bad = [], 0
    for r in sheet.rows:
        d, h = to_date(r.get("DATE")), to_int(r.get("HOUR"))
        c, o = to_int(r.get("CONNECTED_RT")), to_int(r.get("ORDERS"))
        e, p = to_float(r.get("EARNINGS")), to_float(r.get("PRECIPITATION_MM"))
        z = str(r.get("ZONE") or "").strip()
        if None in (d, h, c, o, e, p) or not z or not (0 <= h <= 23) or c < 0 or o < 0 or p < 0:
            bad += 1
            continue
        recs.append(Rec(z, d, h, c, o, e, p, d.weekday(), R.classify(o, c), rain_category(p)))
    return recs, bad
