"""Lectura de solo lectura del libro y normalización de filas."""
from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

SHEETS = {
    "RAW_DATA": ["COUNTRY", "DATE", "HOUR", "CITY", "ZONE", "CONNECTED_RT", "ORDERS", "EARNINGS", "PRECIPITATION_MM"],
    "ZONE_INFO": ["ZONE", "LATITUDE_CENTER", "LONGITUDE_CENTER", "DESCRIPTION"],
    "ZONE_POLYGONS": ["ZONE_ID", "ZONE_NAME", "GEOMETRY_WKT"],
}
# Columnas sin las cuales una fila de RAW_DATA no sirve para el cálculo.
RAW_REQUIRED = ["DATE", "HOUR", "ZONE", "CONNECTED_RT", "ORDERS"]


@dataclass
class SheetRead:
    name: str
    header: list[str]
    rows: list[dict]                      # filas con datos (dict por columna)
    row_numbers: list[int]                # número de fila en la hoja, paralelo a rows
    empty_rows: int = 0
    data_rows: int = 0                    # contadas por iteración, no por max_row
    incomplete: list[dict] = field(default_factory=list)  # {row, missing}


def is_blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, float) and math.isnan(v))


def to_int(v):
    """Acepta enteros guardados como decimales (6.0, '6.0'); rechaza 6.5 y '6.0000000000000001'."""
    if is_blank(v) or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v).strip()) if isinstance(v, (str, float)) else Decimal(v)
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not d.is_finite() or d != d.to_integral_value():
        return None
    return int(d)


def to_float(v):
    if is_blank(v) or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def to_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None
    return None


def read_sheet(wb, name: str) -> SheetRead:
    ws = wb[name]
    it = ws.iter_rows(values_only=True)
    header = [str(c).strip() if c is not None else "" for c in next(it, ())]
    res = SheetRead(name=name, header=header, rows=[], row_numbers=[])
    required = RAW_REQUIRED if name == "RAW_DATA" else SHEETS[name][:1]
    for n, raw in enumerate(it, start=2):
        if all(is_blank(c) for c in raw):
            res.empty_rows += 1
            continue
        res.data_rows += 1
        row = {h: raw[i] if i < len(raw) else None for i, h in enumerate(header) if h}
        res.rows.append(row)
        res.row_numbers.append(n)
        missing = [c for c in required if c in row and is_blank(row[c])]
        if missing:
            res.incomplete.append({"row": n, "missing": missing})
    return res


def open_workbook(path: str | Path):
    """Abre en solo lectura; nunca guarda."""
    return openpyxl.load_workbook(Path(path), read_only=True, data_only=True)
