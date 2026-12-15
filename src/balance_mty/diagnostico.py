"""Uso: python -m balance_mty.diagnostico [--xlsx RUTA] [--out DIR]

La ruta se toma de --xlsx o de la variable BALANCE_XLSX_PATH. El libro solo se lee.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .audit import EXPECTED_COMBINATIONS, audit_workbook


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Diagnóstico reproducible del libro de Monterrey")
    p.add_argument("--xlsx", default=os.environ.get("BALANCE_XLSX_PATH"))
    p.add_argument("--out", default="out")
    p.add_argument("--expected", type=int, default=EXPECTED_COMBINATIONS)
    a = p.parse_args(argv)
    if not a.xlsx or not Path(a.xlsx).is_file():
        print("Falta el Excel: indica --xlsx o BALANCE_XLSX_PATH. Calibración pendiente.", file=sys.stderr)
        return 2
    res = audit_workbook(a.xlsx, a.expected)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "diagnostico.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("sheets", "zones", "raw", "ratio_categories") if k in res},
                     ensure_ascii=False, indent=2, default=str)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
