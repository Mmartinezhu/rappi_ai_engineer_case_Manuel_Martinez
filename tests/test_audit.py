import datetime as dt

import openpyxl
import pytest

from balance_mty import ratio as R
from balance_mty.audit import audit_workbook
from balance_mty.diagnostico import main
from balance_mty.workbook import to_int

RAW_H = ["COUNTRY", "DATE", "HOUR", "CITY", "ZONE", "CONNECTED_RT", "ORDERS", "EARNINGS", "PRECIPITATION_MM"]


def make_book(path, raw_rows, zones=("A", "B"), poly_zones=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "RAW_DATA"
    ws.append(RAW_H)
    for r in raw_rows:
        ws.append(r)
    zi = wb.create_sheet("ZONE_INFO")
    zi.append(["ZONE", "LATITUDE_CENTER", "LONGITUDE_CENTER", "DESCRIPTION"])
    for z in zones:
        zi.append([z, 25.6, -100.3, "x"])
    zp = wb.create_sheet("ZONE_POLYGONS")
    zp.append(["ZONE_ID", "ZONE_NAME", "GEOMETRY_WKT"])
    for i, z in enumerate(poly_zones if poly_zones is not None else zones):
        zp.append([float(100 + i), z, "POLYGON ((0 0, 1 0, 1 1, 0 0))"])
    wb.save(path)


def row(z, d, h, c, o, rain=0.0):
    return ["Mexico", d, float(h), "Monterrey", z, float(c), float(o), 50.0, rain]


@pytest.mark.parametrize("o,c,exp", [
    (1, 3, "sobreoferta"),            # 0.33
    (1, 2, "intermedia_baja"),        # 0.5 no es sobreoferta (estricto)
    (9, 10, "saludable"),             # 0.9 incluido
    (12, 10, "saludable"),            # 1.2 incluido
    (13, 10, "intermedia_alta"),
    (18, 10, "intermedia_alta"),      # 1.8 no es saturación (estricto)
    (19, 10, "saturacion"),
    (3, 0, "demanda_sin_conectados"),
    (0, 0, "sin_actividad"),
    (0, 4, "sobreoferta"),
])
def test_classify(o, c, exp):
    assert R.classify(o, c) == exp


def test_integer_as_decimal():
    assert to_int(6.0) == 6 and to_int("6.0") == 6
    assert to_int("6.0000000000000001") is None and to_int("abc") is None
    assert to_int(6.5) is None and to_int(None) is None and to_int(True) is None


def test_audit_counts_empty_incomplete_duplicates(tmp_path):
    p = tmp_path / "t.xlsx"
    d = "2024-03-01"
    rows = [
        row("A", d, 0, 2, 1), row("B", d, 0, 0, 0), row("A", d, 1, 0, 3),
        row("A", d, 1, 1, 1),                              # duplicado (A, d, 1)
        [None] * 9,                                        # fila vacía
        ["Mexico", d, 2.0, "Monterrey", "B", None, 2.0, 1.0, 0.0],  # incompleta
        row("B", d, 3, 1.5, 2),                            # no entero -> inválida
    ]
    make_book(p, rows)
    res = audit_workbook(p, expected_combinations=4)
    raw = res["sheets"]["RAW_DATA"]
    assert raw["data_rows"] == 6 and raw["empty_rows"] == 1 and raw["incomplete_rows"] == 1
    assert res["raw"]["valid_rows"] == 4 and res["raw"]["invalid_rows"] == 2
    assert res["raw"]["duplicated_keys"] == 1 and res["raw"]["matches_expected"] is False
    cats = res["ratio_categories"]
    assert cats["sin_actividad"] == 1 and cats["demanda_sin_conectados"] == 1


def test_zone_mismatch_reported(tmp_path):
    p = tmp_path / "t.xlsx"
    make_book(p, [row("A", "2024-03-01", 0, 1, 1), row("C", "2024-03-01", 0, 1, 1)],
              zones=("A", "C"), poly_zones=("A",))
    res = audit_workbook(p, 2)
    assert res["zones"]["raw_not_in_polygons"] == ["C"]
    assert res["zones"]["zone_ids"] == {"A": 100}


def test_date_as_datetime(tmp_path):
    p = tmp_path / "t.xlsx"
    make_book(p, [row("A", dt.datetime(2024, 3, 1), h, 2, 2) for h in range(24)], zones=("A",))
    assert audit_workbook(p, 24)["raw"]["matches_expected"] is True


def test_missing_workbook_returns_pending(tmp_path, capsys):
    assert main(["--xlsx", str(tmp_path / "no.xlsx")]) == 2
    assert "pendiente" in capsys.readouterr().err


def test_workbook_not_modified(tmp_path):
    p = tmp_path / "t.xlsx"
    make_book(p, [row("A", "2024-03-01", 0, 2, 2)], zones=("A",))
    before = p.read_bytes()
    audit_workbook(p, 1)
    assert p.read_bytes() == before


def test_swapped_key_is_detected(tmp_path):
    # 4 claves distintas y sin duplicados, pero la rejilla completa tiene huecos
    p = tmp_path / "t.xlsx"
    rows = [row("A", "2024-03-01", 0, 1, 1), row("A", "2024-03-01", 1, 1, 1),
            row("A", "2024-03-02", 0, 1, 1), row("A", "2024-03-03", 5, 1, 1)]
    make_book(p, rows, zones=("A",))
    raw = audit_workbook(p, 4)["raw"]
    assert raw["unique_zone_date_hour"] == 4 and raw["duplicated_keys"] == 0
    assert raw["missing_keys"] >= 1
    assert raw["matches_expected"] is False


def test_blank_zone_is_invalid(tmp_path):
    p = tmp_path / "t.xlsx"
    make_book(p, [row("A", "2024-03-01", 0, 1, 1), row("  ", "2024-03-01", 0, 1, 1)], zones=("A",))
    res = audit_workbook(p, 1)
    assert res["raw"]["invalid_rows"] == 1 and res["zones"]["raw"] == 1


def test_zone_id_conflict_reported(tmp_path):
    p = tmp_path / "t.xlsx"
    make_book(p, [row("A", "2024-03-01", 0, 1, 1)], zones=("A",), poly_zones=("A", "A"))
    assert audit_workbook(p, 1)["zones"]["zone_id_conflicts"] == [{"zone": "A", "ids": [100, 101]}]


def test_catalog_zone_missing_from_data_is_detected(tmp_path):
    # Catálogo A; los datos traen 24 horas de B (no catalogada): debe haber 24 faltantes y 24 sobrantes
    p = tmp_path / "t.xlsx"
    make_book(p, [row("B", "2024-03-01", h, 1, 1) for h in range(24)], zones=("A",))
    raw = audit_workbook(p, 24)["raw"]
    assert raw["matches_expected"] is False and raw["missing_keys"] == 24 and raw["extra_keys"] == 24


def test_interior_day_removed_is_consistent(tmp_path):
    p = tmp_path / "t.xlsx"
    rows = [row("A", f"2024-03-0{d}", h, 1, 1) for d in (1, 3) for h in range(24)]   # falta el día 2
    make_book(p, rows, zones=("A",))
    raw = audit_workbook(p, 72)["raw"]
    assert raw["missing_keys"] == 24 and raw["missing_vs_full_grid"] == 24 and raw["matches_expected"] is False
