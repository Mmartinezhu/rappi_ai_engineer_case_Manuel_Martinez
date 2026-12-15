"""Demostración guiada de Telegram para la presentación.

Recorre cuatro pasos con la orden de entrega real (balance_mty.entrega) sobre una base nueva, para que el resultado no dependa de
envíos anteriores:

  1. Alerta nueva con lluvia ligera supuesta: llega un mensaje de nivel alto.
  2. La misma alerta otra vez: no llega nada, porque las repetidas dentro de la ventana se suprimen.
  3. Lluvia moderada supuesta en la misma zona y hora: llega una escalada a nivel crítico.
  4. Opcional: el motor en vivo con el pronóstico real de Open-Meteo, sin enviar nada.

Uso, desde la carpeta del repositorio:
  .venv\\Scripts\\python scripts\\demo_telegram.py --ensayo      (sin enviar; no necesita credenciales)
  .venv\\Scripts\\python scripts\\demo_telegram.py               (envía; requiere TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID)

El script no imprime el token ni el identificador del chat. Pulsa Enter para avanzar y escribe s para saltar un paso.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from balance_mty import entrega as EN  # noqa: E402

XLSX_POR_DEFECTO = os.environ.get("BALANCE_XLSX_PATH", "C:/Users/User/Downloads/rappi_delivery_case_data.xlsx")
NIVELES = {"bajo": "baja", "moderado": "media", "alto": "alta", "critico": "crítica"}


def correr(argv: list[str], enviar=None) -> dict | None:
    codigo, res = EN.ejecutar(EN.parser().parse_args(argv), enviar=enviar)
    if codigo != 0 or res is None:
        print(f"  La orden terminó con código {codigo}. Revisa la conexión y las variables de entorno.")
        return None
    return res


def informar(res: dict, activar: bool) -> None:
    for r in res.get("registradas", []):
        nivel = NIVELES.get(r["nivel"], r["nivel"])
        if r["tipo"] == "repetida":
            print(f"  Registrada como repetida (nivel {nivel}). No se envía nada: ya hay un aviso vigente del mismo nivel.")
        else:
            print(f"  Registrada como {r['tipo']} (nivel {nivel}), {r['palabras']} palabras, redacción: {r['origen']}.")
    ciclo = res.get("ciclo", {})
    if activar:
        print(f"  Telegram: {ciclo.get('enviadas', 0)} enviadas, {ciclo.get('rechazadas', 0)} rechazadas, "
              f"{ciclo.get('inciertas', 0)} inciertas.")
    else:
        print("  Ensayo: el envío está desactivado, no sale nada hacia Telegram.")
    nuevos = [t for t, r in zip(res.get("textos", []), res.get("registradas", [])) if r["tipo"] != "repetida"]
    for t in nuevos:
        print(f"\n  Texto:\n  {t}\n")
    if res.get("casos_para_revision"):
        print(f"  Casos para revisión inmediata: {len(res['casos_para_revision'])}")


def pausa(titulo: str, explicacion: str) -> bool:
    print("\n" + "-" * 72)
    print(titulo)
    print(explicacion)
    resp = input("Enter para ejecutar, s para saltar: ").strip().lower()
    return resp != "s"


def main(argv: list[str] | None = None, enviar=None, entrada=None) -> int:
    global input
    if entrada is not None:
        input = entrada  # noqa: A001  (pruebas)
    ap = argparse.ArgumentParser(description="Demostración guiada de Telegram")
    ap.add_argument("--ensayo", action="store_true", help="recorre los pasos sin enviar nada")
    ap.add_argument("--xlsx", default=XLSX_POR_DEFECTO)
    ap.add_argument("--zona", default="Apodaca Centro")
    ap.add_argument("--carpeta", default=str(RAIZ / "out" / "demo"))
    a = ap.parse_args(argv)

    activar = not a.ensayo
    print("Demostración de Telegram")
    print(f"  Modo: {'envío real' if activar else 'ensayo sin envío'}")
    print(f"  Excel: {'encontrado' if Path(a.xlsx).exists() else 'NO ENCONTRADO'}")
    if not Path(a.xlsx).exists():
        return 2
    if activar:
        faltan = [v for v in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if not os.environ.get(v)]
        print(f"  Credenciales en el entorno: {'sí' if not faltan else 'faltan ' + ', '.join(faltan)}")
        if faltan:
            return 2

    marca = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    carpeta = Path(a.carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    db = str(carpeta / f"demo-{marca}.sqlite")
    base = ["--xlsx", a.xlsx, "--ejemplo", "--db", db, "--zona", a.zona] + (["--activar"] if activar else [])

    pasos = [
        ("Paso 1. Alerta nueva",
         "Lluvia ligera supuesta (1 mm) en la próxima hora pico. Debe llegar una alerta de nivel alta.",
         ["--lluvia-mm", "1.0"]),
        ("Paso 2. La misma alerta otra vez",
         "Mismo pronóstico. No debe llegar nada: la memoria suprime las repetidas dentro de la ventana de 3 horas.",
         ["--lluvia-mm", "1.0"]),
        ("Paso 3. Escalada",
         "La lluvia supuesta sube a 5 mm (moderada). Debe llegar una alerta de nivel crítica que sustituye a la anterior.",
         ["--lluvia-mm", "5.0"]),
    ]
    for titulo, explicacion, extra in pasos:
        if pausa(titulo, explicacion):
            res = correr(base + extra, enviar)
            if res is None:
                return 1
            informar(res, activar)

    if pausa("Paso 4 (opcional). Motor en vivo",
             "Consulta el pronóstico real de Open-Meteo para las 14 zonas y muestra cuántas alertas emitiría ahora. No envía nada."):
        res = correr(["--xlsx", a.xlsx, "--db", str(carpeta / f"vivo-{marca}.sqlite")])
        if res is not None:
            regs = res.get("registradas", [])
            print(f"  Alertas evaluadas: {res.get('alertas_recibidas', 0)}; sin margen para actuar: "
                  f"{res.get('sin_margen_para_actuar', 0)}; registradas: {len(regs)}.")
            if res.get("incidencias"):
                print(f"  Incidencias del pronóstico: {len(res['incidencias'])}")
            for t in res.get("textos", [])[:3]:
                print(f"  {t}")
            if not regs:
                print("  En este momento no hay alertas con margen para actuar; es lo esperado fuera de las horas previas a un pico.")

    print("\nFin de la demostración.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
