"""Tokens y costo del agente de pago si hubiera redactado todas las alertas del periodo del libro.

Reproduce cada día con el motor (con y sin R2), intercepta lo que se enviaría al modelo (instrucción de sistema y datos de la alerta) sin llamar a ninguna API
y estima los tokens a partir de los caracteres. No hay tokenizador local: el factor de caracteres por token es un rango, no una medida. La estimación no
sustituye a `usage` de una respuesta real ni a `count_tokens`."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import agente as A
from . import etapa3 as E3  # noqa: F401  (near_zones vive aquí)
from . import etapa4 as S4
from . import geo
from . import motor as M
from . import evaluar as E
from . import reglas_v2 as R2
from . import vivo_v2 as W
from .etapa3 import near_zones
from .records import load_records

# caracteres por token: 4,0 da menos tokens (cota inferior de gasto) y 3,0 más (cota superior); el español con JSON suele caer entre ambos
CHARS_POR_TOKEN = {"bajo": 4.0, "alto": 3.0}
# USD por millón de tokens (entrada, salida) al 2026-11-03 según el catálogo de modelos; verificar el precio vigente antes de usarlos
PRECIOS = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00)}
MAX_TOKENS_SALIDA = 300                 # tope fijado en la llamada; la salida real es la alerta (decenas de tokens)


def estimar(llamadas: list[tuple[int, int]], modelo: str = "claude-haiku-5-5") -> dict:
    """llamadas: (caracteres de entrada, caracteres de salida) por solicitud. Devuelve tokens y USD en el rango bajo-alto."""
    pin, pout = PRECIOS[modelo]
    out = {"solicitudes": len(llamadas)}
    for nombre, cpt in CHARS_POR_TOKEN.items():
        ti = sum(round(c / cpt) for c, _ in llamadas)
        to = sum(round(c / cpt) for _, c in llamadas)
        out[nombre] = {"tokens_entrada": ti, "tokens_salida": to, "usd": round(ti * pin / 1e6 + to * pout / 1e6, 4)}
    return out


def _dia(recs, train, model, tau, near, dia, tabla_extra, tmp: Path) -> dict:
    llamadas: list[tuple[int, int]] = []

    def espia(h):
        sistema, usuario = A.prompt_para_modelo(h)
        t = A.plantilla(h)                       # la respuesta ideal tiene el largo de la plantilla; no se llama a ninguna API
        llamadas.append((len(sistema) + len(usuario), len(t)))
        return t
    extra, reglas, ant = tabla_extra if tabla_extra else (None, None, None)
    r = S4.ejecutar(recs, train, model, tau, near, dia, tmp, generador=espia, max_modelo=10 ** 9, proveedor="espia", extra=extra, reglas=reglas, antecedente_r2=ant)
    eventos = [m["evento"] for m in r["mensajes"]]
    nuevos = [i for i, e in enumerate(eventos) if e in ("nueva", "escalada")]
    return {"alertas": len(llamadas), "llamadas_todas": llamadas, "llamadas_solo_nuevas_y_escaladas": [llamadas[i] for i in nuevos],
            "entregas_enviadas": r["entrega"]["enviadas_en_simulacion"]}


def analizar(xlsx: str, tmp: Path, modelos=("claude-haiku-5-5",)) -> dict:
    recs, _ = load_records(xlsx)
    train, _ = M.split(recs)
    model = M.fit(train)
    taus = E.select_tau(train)
    tau = taus["motor"]["tau"]
    near = near_zones(geo.load_zones(xlsx), geo.zone_points(geo.load_zones(xlsx)))
    tabla = R2.tabla(train, taus)
    r2 = (W.crear_extra(tabla), {"base": M.VERSION, "adicional": R2.VERSION, "huella_tabla_v2": tabla["huella"]}, W.crear_antecedente_r2(train))
    dias = sorted({r.date for r in recs})
    res = {"dias": len(dias), "periodo": [dias[0].isoformat(), dias[-1].isoformat()], "variantes": {}}
    for nombre, extra in (("v1", None), ("v1 más R2", r2)):
        todas, utiles, enviadas, por_dia = [], [], 0, []
        for d in dias:
            x = _dia(recs, train, model, tau, near, d, extra, tmp)
            todas += x["llamadas_todas"]
            utiles += x["llamadas_solo_nuevas_y_escaladas"]
            enviadas += x["entregas_enviadas"]
            por_dia.append(x["alertas"])
        res["variantes"][nombre] = {
            "alertas_en_el_periodo": len(todas), "alertas_por_dia_media": round(len(todas) / len(dias), 1), "alertas_por_dia_maxima": max(por_dia),
            "mensajes_enviados_en_simulacion": enviadas,
            "redactar_todas": {m: estimar(todas, m) for m in modelos},
            "redactar_solo_nuevas_y_escaladas": {m: estimar(utiles, m) for m in modelos},
            "caracteres_medios_por_solicitud": {"entrada": round(sum(c for c, _ in todas) / max(len(todas), 1)), "salida": round(sum(c for _, c in todas) / max(len(todas), 1))}}
    res["supuestos"] = ["Los tokens se estiman con 3 a 4 caracteres por token porque no hay tokenizador local; el rango es una cota, no una medida.",
                        "La salida se toma con el largo de la plantilla determinista; la del modelo real puede variar unas decenas de caracteres.",
                        f"Cada solicitud usa thinking desactivado y max_tokens {MAX_TOKENS_SALIDA}; no hay reintentos, porque un texto rechazado cae a la plantilla.",
                        "Precios en USD por millón de tokens al 2026-11-03, con prompts de hasta 100.000 tokens; verificar el vigente.",
                        "Redactar solo las alertas nuevas y escaladas exige consultar la memoria antes de llamar al modelo; la implementación actual redacta todas antes de suprimir las repetidas.",
                        "No se incluyen impuestos, comisiones ni uso de caché; no se llamó a ninguna API."]
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Estimación de tokens y costo del agente de pago en el periodo del libro (no llama a ninguna API)")
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--out", default="resultados/costo_tokens")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path("out/costo_tmp")
    res = analizar(a.xlsx, tmp, modelos=tuple(PRECIOS))
    (out / "costo_tokens.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {out}", file=sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
