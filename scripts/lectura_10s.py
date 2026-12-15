"""Prueba de lectura en diez segundos: muestra una alerta, mide el tiempo hasta que la persona pulsa Enter y
comprueba cuatro datos. Uso: python scripts/lectura_10s.py [archivo_con_la_alerta]"""
import sys
import time
import unicodedata
from pathlib import Path

PREGUNTAS = [("¿En qué zona?", "apodaca centro"), ("¿Qué nivel de alerta?", "alt"),
             ("¿A cuánto hay que subir el pago (MXN)?", "70,50"), ("¿Antes de qué hora?", "10:30")]


def norm(t):
    t = unicodedata.normalize("NFD", t.strip().lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn").replace(".", ",")


texto = Path(sys.argv[1] if len(sys.argv) > 1 else "out/mensaje_ejemplo.txt").read_text(encoding="utf-8").strip()
input("Cuando pulses Enter aparece el mensaje. Léelo y pulsa Enter otra vez apenas entiendas qué hay que hacer.")
print("\n" + texto + "\n")
t0 = time.perf_counter()
input("(Enter cuando hayas entendido)")
seg = time.perf_counter() - t0
print("\n" * 40)
ok = 0
for p, esperado in PREGUNTAS:
    r = input(p + " ")
    bien = norm(esperado) in norm(r)
    ok += bien
    print("  correcto" if bien else f"  esperado: {esperado}")
print(f"\nTiempo de lectura: {seg:.1f} s ({'dentro' if seg <= 10 else 'fuera'} de 10 s). Datos correctos: {ok} de {len(PREGUNTAS)}.")
