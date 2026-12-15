"""Auditoría del libro: hojas, zonas, unicidad y distribución del ratio."""
from __future__ import annotations

import datetime as dt
from collections import Counter

from . import ratio as R
from .workbook import (SHEETS, open_workbook, read_sheet, to_date, to_float, to_int)

EXPECTED_COMBINATIONS = 10080


def audit_workbook(path, expected_combinations: int = EXPECTED_COMBINATIONS, start_date: dt.date | None = None) -> dict:
    wb = open_workbook(path)
    try:
        sheets = {n: read_sheet(wb, n) for n in SHEETS if n in wb.sheetnames}
        missing_sheets = [n for n in SHEETS if n not in wb.sheetnames]
    finally:
        wb.close()
    return audit_sheets(sheets, missing_sheets, expected_combinations, start_date)


def audit_sheets(sheets: dict, missing_sheets: list[str] | None = None,
                 expected_combinations: int = EXPECTED_COMBINATIONS, start_date: dt.date | None = None) -> dict:
    out: dict = {"missing_sheets": missing_sheets or [], "sheets": {}}
    for n, s in sheets.items():
        miss_cols = [c for c in SHEETS[n] if c not in s.header]
        out["sheets"][n] = {
            "data_rows": s.data_rows, "empty_rows": s.empty_rows,
            "incomplete_rows": len(s.incomplete), "incomplete_detail": s.incomplete[:50],
            "missing_columns": miss_cols,
        }

    raw, info, poly = (sheets.get(k) for k in ("RAW_DATA", "ZONE_INFO", "ZONE_POLYGONS"))
    if not (raw and info and poly):
        out["zones"] = None
        return out

    zr = {str(r["ZONE"]).strip() for r in raw.rows if r.get("ZONE") is not None}
    zi = {str(r["ZONE"]).strip() for r in info.rows if r.get("ZONE") is not None}
    zp = {str(r["ZONE_NAME"]).strip() for r in poly.rows if r.get("ZONE_NAME") is not None}
    ids: dict = {}
    id_conflicts: list = []
    for r in poly.rows:
        nm = str(r.get("ZONE_NAME") or "").strip()
        if not nm:
            continue
        zid = to_int(r.get("ZONE_ID"))
        if nm in ids and ids[nm] != zid:
            id_conflicts.append({"zone": nm, "ids": [ids[nm], zid]})
        ids.setdefault(nm, zid)
    zr.discard("")
    out["zones"] = {
        "raw": len(zr), "info": len(zi), "polygons": len(zp),
        "raw_not_in_polygons": sorted(zr - zp), "info_not_in_polygons": sorted(zi - zp),
        "polygons_not_in_raw": sorted(zp - zr), "raw_not_in_info": sorted(zr - zi),
        "zone_ids": ids, "zone_id_conflicts": id_conflicts,
        "wkt_present": sum(1 for r in poly.rows if str(r.get("GEOMETRY_WKT") or "").strip()),
    }

    # Filas válidas de RAW_DATA
    keys: Counter = Counter()
    cats: Counter = Counter()
    invalid: list[dict] = []
    dates = set()
    valid = 0
    for n, r in zip(raw.row_numbers, raw.rows):
        d, h = to_date(r.get("DATE")), to_int(r.get("HOUR"))
        c, o = to_int(r.get("CONNECTED_RT")), to_int(r.get("ORDERS"))
        z = r.get("ZONE")
        z = None if z is None or not str(z).strip() else z
        if None in (d, h, c, o) or z is None or not (0 <= h <= 23) or c < 0 or o < 0:
            invalid.append({"row": n, "DATE": str(r.get("DATE")), "HOUR": str(r.get("HOUR")),
                            "ZONE": str(z), "CONNECTED_RT": str(r.get("CONNECTED_RT")),
                            "ORDERS": str(r.get("ORDERS"))})
            continue
        valid += 1
        dates.add(d)
        keys[(str(z).strip(), d, h)] += 1
        cats[R.classify(o, c)] += 1
        if to_float(r.get("PRECIPITATION_MM")) is None:
            cats["_sin_precipitacion"] += 1

    dup = {k: v for k, v in keys.items() if v > 1}
    # Rejilla de referencia única: catálogo ZONE_INFO x días esperados x 24 horas.
    # Días esperados = combinaciones esperadas / (zonas del catálogo x 24). Inicio: start_date o la fecha mínima observada.
    catalog = sorted(zi)
    per_day = len(catalog) * 24
    grid_note = None
    if dates and per_day:
        days = expected_combinations // per_day
        if days * per_day != expected_combinations:
            days = (max(dates) - min(dates)).days + 1
            grid_note = "las combinaciones esperadas no son múltiplo de zonas x 24; se usó el rango observado"
        d0 = start_date or min(dates)
        grid = {(z, d0 + dt.timedelta(days=i), h) for z in catalog for i in range(days) for h in range(24)}
    else:
        grid = set()
    missing_keys = sorted(grid - keys.keys())
    extra_keys = sorted(keys.keys() - grid)
    out["raw"] = {
        "valid_rows": valid, "invalid_rows": len(invalid), "invalid_detail": invalid[:50],
        "unique_zone_date_hour": len(keys), "duplicated_keys": len(dup),
        "duplicated_sample": [[k[0], k[1].isoformat(), k[2], v] for k, v in list(dup.items())[:20]],
        "expected_combinations": expected_combinations,
        "missing_keys": len(missing_keys), "extra_keys": len(extra_keys),
        "missing_sample": [[k[0], k[1].isoformat(), k[2]] for k in missing_keys[:20]],
        "extra_sample": [[k[0], k[1].isoformat(), k[2]] for k in extra_keys[:20]],
        "matches_expected": len(keys) == expected_combinations and not dup
                            and not missing_keys and not extra_keys,
        "date_min": min(dates).isoformat() if dates else None,
        "date_max": max(dates).isoformat() if dates else None,
        "distinct_dates": len(dates),
        "reference_grid_size": len(grid), "grid_note": grid_note,
        "missing_vs_full_grid": len(missing_keys),
        "rows_without_precipitation": cats.pop("_sin_precipitacion", 0),
    }
    out["ratio_categories"] = {k: cats.get(k, 0) for k in R.CATEGORIES}
    return out
