"""Ensayo cronometrado de la presentación en los siete bloques del caso: muestra cada bloque con su tiempo objetivo y mide cuánto tardas en él."""
import time

BLOQUES = [
    (3, "Contexto y enfoque", "El ratio, las cifras de apertura y qué se priorizó", "README.md"),
    (8, "Módulo 1", "P1 a P5: horas, lluvia, zonas, fechas de pago ineficiente, pago y saturación", "resultados/pagina.html"),
    (5, "Módulo 2", "Open-Meteo, umbral, anticipación, pago objetivo, evaluación y motor en vivo", "entregables/modulo2_justificacion.md"),
    (5, "Módulo 3", "Mensaje, validador y demostración en vivo en Telegram", "scripts/demo_telegram.py"),
    (4, "Decisiones técnicas", "Arquitectura, modelo, memoria, entrega y presupuesto", "decisiones.md"),
    (2, "Limitaciones", "Qué falta medir y qué se haría con más tiempo", "entregables/modulo3_agente_y_preguntas.md"),
    (10, "Preguntas", "Respuestas preparadas", "presentacion.md"),
]


def main():
    print("Ensayo de la presentación. Pulsa Enter para empezar cada bloque y Enter otra vez al terminarlo.\n")
    filas = []
    for objetivo, nombre, contenido, evidencia in BLOQUES:
        input(f"Siguiente: {nombre} ({objetivo} min). Abre {evidencia}. Enter para empezar...")
        t0 = time.monotonic()
        print(f"  Hablando: {contenido}")
        input("  Enter al terminar el bloque...")
        real = (time.monotonic() - t0) / 60
        filas.append((nombre, objetivo, real))
        print(f"  {real:.1f} min de {objetivo} ({real - objetivo:+.1f})\n")
    print("Resultado")
    for nombre, objetivo, real in filas:
        print(f"  {nombre:<22}{objetivo:>4} min objetivo {real:>6.1f} min reales {real - objetivo:+.1f}")
    total = sum(r for _, _, r in filas)
    objetivo = sum(o for _, o, _ in filas)
    print(f"  {'Total':<22}{objetivo:>4} min objetivo {total:>6.1f} min reales {total - objetivo:+.1f}")


if __name__ == "__main__":
    main()
