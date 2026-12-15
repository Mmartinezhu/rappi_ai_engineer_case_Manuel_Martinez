"""Página de justificación de reglas-v2: el patrón del libro, las reglas, su evaluación frente a la v1, el gasto de pago y el flujo de entrega.

Lee los resultados ya calculados por patron, reglas_v2, gasto y etapa4 --r2 y distingue lo comprobado, lo simulado y lo propuesto."""
from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path


def _tabla(cab, filas) -> str:
    return ("<table><tr>" + "".join(f"<th>{escape(str(c))}</th>" for c in cab) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{escape(str(x))}</td>" for x in f) + "</tr>" for f in filas) + "</table>")


def _n(x, d=3) -> str:
    return "sin dato" if x is None else f"{x:.{d}f}".replace(".", ",")


def _mxn(x) -> str:
    return "sin dato" if x is None else ("-" if x < 0 else "") + "$" + f"{abs(x):,.0f}".replace(",", ".")


def _dispersion(eventos: list[dict]) -> str:
    """Pago frente a la referencia (eje x) contra proporción de zonas-horas saturadas (eje y), un punto por evento de lluvia."""
    w, h, ml, mb, mt = 560, 300, 56, 44, 16
    xs = [e["refuerzo_pago"] for e in eventos]
    x0, x1 = min(0.8, min(xs) - 0.02), max(1.45, max(xs) + 0.02)
    px = lambda v: ml + (v - x0) / (x1 - x0) * (w - ml - 12)               # noqa: E731
    py = lambda v: mt + (1 - v / 100) * (h - mt - mb)                       # noqa: E731
    marcas = "".join(f'<line x1="{ml}" x2="{w - 12}" y1="{py(v)}" y2="{py(v)}" stroke="#ddd"/><text x="{ml - 6}" y="{py(v) + 4}" text-anchor="end" font-size="11">{v} %</text>'
                     for v in (0, 25, 50, 75, 100))
    ejex = "".join(f'<text x="{px(v)}" y="{h - mb + 16}" text-anchor="middle" font-size="11">{_n(v, 1)}</text>' for v in (0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4) if x0 <= v <= x1)
    puntos = ""
    for e in eventos:
        color = "#1f6f8b" if e["con_refuerzo"] else "#c0392b"
        forma = f'<circle cx="{px(e["refuerzo_pago"])}" cy="{py(e["pct_saturadas"])}" r="6" fill="{color}"/>'
        puntos += forma + f'<text x="{px(e["refuerzo_pago"]) + 9}" y="{py(e["pct_saturadas"]) - 7}" font-size="11">{escape(e["fecha"][-2:])} mar</text>'
    return (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Saturación según el refuerzo de pago en siete eventos de lluvia en hora pico" style="max-width:{w}px;width:100%">'
            f'{marcas}{ejex}{puntos}<text x="{(ml + w) / 2}" y="{h - 6}" text-anchor="middle" font-size="12">Pago por pedido frente a la referencia seca</text>'
            f'<text transform="translate(14 {h / 2}) rotate(-90)" text-anchor="middle" font-size="12">Zonas-horas saturadas</text></svg>'
            '<p class="nota">Rojo: eventos sin refuerzo de pago. Azul: eventos con refuerzo.</p>')


def construir(patron: dict, tabla: dict, evaluacion: dict, gasto: dict, etapa4: dict | None = None, vecinos: dict | None = None) -> str:
    ev = patron["eventos_entrenamiento"] + patron["eventos_reservados"]
    filas_ev = [[e["fecha"], e["horas"], _n(e["lluvia_mm_media"], 1), _n(e["refuerzo_pago"], 2), _n(e["conectados_vs_seco"], 2), _n(e["pedidos_vs_seco"], 2),
                 f'{_n(e["pct_saturadas"], 0)} %', "con refuerzo" if e["con_refuerzo"] else "sin refuerzo"] for e in ev]
    var = evaluacion["variantes"]
    filas_eval = [[n, v["global"]["alertas"], v["global"]["aciertos"], v["global"]["falsas_alarmas"], v["global"]["omitidos"], _n(v["global"]["precision"]),
                   _n(v["global"]["cobertura"]), _n(v["global"]["f1"]), _n(v["alertas_por_dia"], 1)] for n, v in var.items()]
    r2 = [x for x in tabla["reglas"] if x["id"] == "R2"][0]
    filas_reglas = [[x["id"], x["nombre"], x.get("condicion", "regla de la v1 sin cambios"), x["origen"], x.get("alternativa_si_faltan_datos", "heredada de la v1")] for x in tabla["reglas"]]
    p = tabla["parametros"]
    ra = gasto["reasignacion"]
    filas_bajas = [[b["fecha"], ", ".join(f"{h:02d}:00" for h in b["horas"]), _mxn(b["gasto_sobre_referencia_mxn"]),
                    f'{b["zonas_horas_en_sobreoferta"]} de {b["zonas_horas"]}'] for b in gasto["horas_bajas_con_pago_alto"]]
    filas_gasto = [[e["fecha"], "con refuerzo" if e["con_refuerzo"] else "sin refuerzo", _n(e["refuerzo_pago"], 2), _mxn(e["gasto_sobre_referencia_mxn"]),
                    _mxn(e["costo_de_llevar_a_refuerzo_objetivo_mxn"]), f'{e["zonas_horas_saturadas"]} de {e["zonas_horas"]}',
                    _mxn(e.get("costo_por_zona_hora_evitada_mxn")) if e["con_refuerzo"] else "no aplica"] for e in gasto["eventos_de_lluvia"]]
    flujo = "<p>El flujo del agente con R2 no se ejecutó para esta página.</p>"
    if etapa4:
        v, e, c = etapa4["validacion"], etapa4["entrega"], etapa4["cierre_con_reproduccion_historica"]
        msj = next((m["texto"] for m in etapa4["mensajes"] if "R2" in (m.get("regla") or "")), None)
        flujo = (f"<p>Reproducción del {escape(etapa4['fecha'])} con la lluvia del libro como clima conocido: {etapa4['alertas_generadas']} alertas, {v['con_errores']} textos con errores de validación de "
                 f"{v['mensajes']}, texto más largo de {v['palabras_max']} palabras, {e['enviadas_en_simulacion']} entregas simuladas ({e['enviadas_fuera_de_plazo']} fuera de plazo) y un cierre con "
                 f"{c['aciertos']} aciertos, {c['falsas_alarmas']} falsas alarmas y {c['omitidos']} omitidos. Telegram permaneció desactivado.</p>"
                 + (f'<p>Ejemplo de mensaje de R2:</p><blockquote>{escape(msj)}</blockquote>' if msj else ""))
    zonas_vecinas = "<p>La vigilancia de zonas vecinas no se ejecutó para esta página.</p>"
    if vecinos:
        filas_v = [[e["fecha"], e["horas"], "con refuerzo" if e["con_refuerzo"] else "sin refuerzo", e["zonas_que_ganaron_conectados"],
                    f'{e["vecinas_que_ganaron_tambien"]["vecina_tambien_gano"]} de {e["vecinas_que_ganaron_tambien"]["pares_comparados"]}',
                    e["veredictos"].get("traslado probable", 0)] for e in vecinos["eventos"]]
        zonas_vecinas = (f"<p>{escape(vecinos['lectura'])}</p>"
                         + _tabla(["Fecha", "Horas", "Grupo", "Zonas que ganaron conectados", "Pares en que la vecina también ganó", "Traslados probables"], filas_v)
                         + f"<p>Criterio: la zona que ajusta gana al menos {int(vecinos['criterio']['ganancia_minima_zona'] * 100)} % de conectados sobre su referencia seca, y una vecina pierde "
                           f"al menos {int(vecinos['criterio']['caida_minima_vecina'] * 100)} % de los suyos y su saturación sube al menos {int(vecinos['criterio']['subida_minima_saturacion_vecina'] * 100)} puntos sobre la suya. "
                           "La vigilancia está comprobada con datos simulados en las pruebas y no con un refuerzo local real.</p>")
    return f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>Justificación de reglas-v2</title>
<style>body{{font:15px/1.55 system-ui;max-width:1000px;margin:2rem auto;padding:0 1rem;color:#222}}table{{border-collapse:collapse;margin:1rem 0;font-size:13px}}td,th{{border:1px solid #ccc;padding:3px 8px;text-align:left}}th{{background:#f4f4f4}}blockquote{{border-left:3px solid #1f6f8b;margin:1rem 0;padding:.2rem 1rem;background:#f7fafb}}.nota{{font-size:12px;color:#555}}</style>
<h1>Justificación de reglas-v2</h1>
<p>Esta página reúne el patrón que muestra el libro, la regla que se añadió al motor, su evaluación frente a la versión 1, el gasto de pago implicado y el flujo de entrega. Las cifras describen asociaciones medidas en el libro, no efectos causales del pago.</p>
<h2>El patrón del libro</h2>
<p>La demanda tiene horas pico estructurales ({", ".join(f"{h:02d}:00" for h in patron["horas_pico"])}). Los siete eventos de lluvia del mes caen en hora pico y afectan a las 14 zonas a la vez. Cuando el pago por pedido no se refuerza, los conectados caen y casi todas las zonas-horas se saturan. Cuando se refuerza al menos un 12,5 % sobre la referencia seca de la zona y la hora, los conectados se mantienen o suben y la saturación casi desaparece. La lluvia por sí sola no distingue los dos grupos.</p>
{_dispersion(ev)}
{_tabla(["Fecha", "Horas", "Lluvia media (mm)", "Pago vs referencia", "Conectados vs seco", "Pedidos vs seco", "Zonas-horas saturadas", "Grupo"], filas_ev)}
<p>Los eventos del 25 y 28 de marzo caen en las fechas reservadas. El resto es el entrenamiento, del que se deriva la regla.</p>
<h2>Reglas</h2>
<p>La versión 2 conserva sin cambios la regla horaria y el motor de la versión 1 y añade R2. Todo sale de las fechas de entrenamiento ({escape(tabla["periodo_entrenamiento"][0])} a {escape(tabla["periodo_entrenamiento"][1])}).</p>
{_tabla(["Id", "Nombre", "Condición", "Origen", "Alternativa si faltan datos"], filas_reglas)}
<p>Muestra de R2: {r2["muestra"]["eventos_sin_refuerzo"]} eventos sin refuerzo, con proporciones de zonas-horas saturadas de {escape(", ".join(_n(x, 0) + " %" for x in r2["muestra"]["pct_saturadas_sin_refuerzo"]))}, y {r2["muestra"]["eventos_con_refuerzo_efectivo"]} con refuerzo efectivo, con {escape(", ".join(_n(x, 0) + " %" for x in r2["muestra"]["pct_saturadas_con_refuerzo"]))}. El refuerzo objetivo es la mediana de los refuerzos efectivos ({_n(p["refuerzo_objetivo"], 2)}), con mínimo observado de {_n(p["refuerzo_minimo_observado"], 3)}. Con menos de cinco eventos de soporte, todas las filas de pago se marcan para revisión humana.</p>
<h2>Evaluación en las fechas reservadas</h2>
<p>Periodo {escape(evaluacion["periodo_evaluacion"][0])} a {escape(evaluacion["periodo_evaluacion"][1])}, con {evaluacion["eventos"]} eventos de saturación, {evaluacion["eventos_en_seco"]} de ellos en seco.</p>
{_tabla(["Variante", "Alertas", "Aciertos", "Falsas alarmas", "Omitidos", "Precisión", "Cobertura", "F1", "Alertas por día"], filas_eval)}
<p>R2 sola es muy precisa pero no cubre ninguna saturación en seco. Sumada al motor de la versión 1 aumenta la cobertura a cambio de pocas alertas más. Esas fechas ya se habían consultado en etapas anteriores, así que la comparación es de consistencia y no una prueba limpia, y la precisión de R2 depende de que no haya refuerzo: en el entrenamiento fue de {_n(patron["evaluacion_entrenamiento_lluvia_pico"]["precision"])}.</p>
<h2>Gasto de pago</h2>
<p>La exposición económica se aproxima como el pago por pedido sobre la referencia seca de la zona y la hora, por los pedidos recibidos. No son pagos reales.</p>
<p>Fechas con un refuerzo de más de 40 % en toda la ciudad en horas que no son pico:</p>
{_tabla(["Fecha", "Horas", "Gasto sobre la referencia", "Zonas-horas en sobreoferta"], filas_bajas)}
<p>En total son {_mxn(gasto["gasto_total_en_horas_bajas_mxn"])} MXN con sobreoferta en {gasto["zonas_horas_en_sobreoferta_en_horas_bajas"][0]} de {gasto["zonas_horas_en_sobreoferta_en_horas_bajas"][1]} zonas-horas.</p>
{_tabla(["Fecha", "Grupo", "Pago vs referencia", "Gasto sobre la referencia", "Costo de llegar al refuerzo objetivo", "Zonas-horas saturadas", "Costo por zona-hora evitada"], filas_gasto)}
<p>Un gasto negativo significa que en ese evento se pagó menos que la referencia seca.</p>
<p>Cubrir los {ra["eventos_sin_refuerzo"]} eventos sin refuerzo costaría {_mxn(ra["costo_de_cubrir_eventos_sin_refuerzo_al_minimo_mxn"])} MXN con el refuerzo mínimo observado y {_mxn(ra["costo_de_cubrirlos_al_objetivo_mxn"])} MXN con el objetivo, frente a {_mxn(ra["presupuesto_liberado_mxn"])} MXN que se gastaron en horas bajas. Ese presupuesto {"alcanza" if ra["alcanza_para_el_minimo"] else "no alcanza"} para el refuerzo mínimo y {"alcanza" if ra["alcanza_para_el_objetivo"] else "no alcanza"} para el objetivo. El costo por zona-hora evitada crece con el refuerzo, lo que sugiere rendimientos decrecientes, con solo tres eventos de soporte.</p>
<h2>Zonas vecinas</h2>
{zonas_vecinas}
<h2>Flujo de entrega</h2>
{flujo}
<h2>Qué está comprobado, qué es simulación y qué es propuesta</h2>
{_tabla(["Elemento", "Estado"], [["Medición del patrón, reglas-v2 y su evaluación", "Implementación comprobada con pruebas y ejecutada sobre el libro"], ["R2 en la ejecución en vivo", "Comprobada con pronósticos simulados; la ejecución real no tuvo lluvia pronosticada"], ["Reproducción de un día con R2 y agente", "Simulación con la lluvia del libro como clima conocido"], ["Pago objetivo de R2", "Propuesta con soporte débil, derivada a revisión humana"], ["Costo por zona-hora evitada y reasignación del gasto", "Aproximación con pocos eventos"], ["Vigilancia de zonas vecinas", "Implementada y comprobada con datos simulados; el libro no tiene refuerzos locales"], ["Validación con lluvia real y pagos reales", "Propuesta pendiente"]])}
<p>Límites: siete eventos de lluvia, todos de toda la ciudad a la vez; fechas reservadas ya consultadas; asociación y no causalidad; antecedente de R2 limitado a eventos sin refuerzo de la franja de almuerzo.</p>
</html>"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Página de justificación de reglas-v2 desde los resultados ya calculados")
    ap.add_argument("--resultados", default="resultados")
    ap.add_argument("--out", default="resultados/pagina_v2.html")
    a = ap.parse_args(argv)
    r = Path(a.resultados)

    def leer(ruta: str):
        return json.loads((r / ruta).read_text(encoding="utf-8"))
    try:
        etapa4 = leer("etapa4_v2/resultados_etapa4.json") if (r / "etapa4_v2/resultados_etapa4.json").exists() else None
        vecinos = leer("vecinos/vecinos.json") if (r / "vecinos/vecinos.json").exists() else None
        html = construir(leer("patron/patron.json"), leer("reglas_v2/reglas_v2.json"), leer("reglas_v2/evaluacion_v2.json"), leer("gasto/gasto.json"), etapa4, vecinos)
    except FileNotFoundError as e:
        print(f"Falta un resultado: {e.filename}. Ejecuta patron, reglas_v2 y gasto primero.")
        return 2
    Path(a.out).write_text(html, encoding="utf-8")
    print(f"Listo: {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
