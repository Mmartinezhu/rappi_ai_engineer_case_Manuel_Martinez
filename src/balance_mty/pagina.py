"""Página HTML de resultados, magnitudes y límites (sin negritas ni listas de guiones)."""
from __future__ import annotations

from html import escape


def n(x, d=0):
    s = f"{abs(x):,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("−" if round(x, d) < 0 else "") + s


def pct(x, d=1):
    v = round(x * 100, d)
    if v == 0:
        v = 0.0
    return ("−" if v < 0 else "") + n(abs(v), d) + " %"


def pp(x, d=1):
    return ("+" if x >= 0 else "−") + n(abs(x) * 100, d) + " pp"


def ic(v, f=pp):
    return f"[{f(v[0])} a {f(v[1])}]"


def table(head, rows):
    h = "".join(f"<th>{escape(str(c))}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


CSS = """
body{font-family:Segoe UI,Arial,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#1a202c;line-height:1.5}
h1{font-size:1.7rem} h2{font-size:1.25rem;margin-top:2.2rem;border-bottom:1px solid #e2e8f0;padding-bottom:.2rem}
table{border-collapse:collapse;margin:.8rem 0;font-size:.88rem;width:100%} th,td{border:1px solid #e2e8f0;padding:.3rem .5rem;text-align:left}
th{background:#f7fafc} img{max-width:100%;margin:.6rem 0} .estado{color:#4a5568;font-size:.85rem}
"""


def build_page(r: dict) -> str:
    c, ll, t, k, p = r["critico"], r["lluvia"], r["territorial"], r["calibracion"], r["pago"]
    tot = c["total"]
    horas_pico = sorted(c["por_hora"], key=lambda x: -x["proporcion"])[:6]
    hp = ", ".join(f"{h['hora']} h ({pct(h['proporcion'], 0)})" for h in sorted(horas_pico, key=lambda x: x["hora"]))
    zs = sorted(c["por_zona"], key=lambda x: -x["proporcion"])
    all_rain = next(f for f in ll["filas"] if f["categoria"] == "toda lluvia")
    terr_sorted = sorted(t["zonas"], key=lambda z: -z["dif"])
    top2 = terr_sorted[:2]
    parts = []
    parts.append(f"<h1>Balance operativo en Monterrey: resultados de la etapa 2</h1><p class='estado'>Datos: marzo de 2024, 14 zonas, {n(r['filas_validas'])} horas-zona válidas (720 por zona) y {r['filas_descartadas']} descartadas. Todas las cifras son implementación comprobada sobre el libro local; no hay simulación ni propuesta en esta página. El análisis es un diagnóstico retrospectivo del mes cerrado: las referencias secas pueden incluir fechas posteriores a la hora comparada y no deben usarse para evaluar qué habría detectado una alerta en tiempo real.</p>")

    parts.append("<h2>Resumen</h2>")
    parts.append(f"<p>{n(tot['eventos'])} de {n(tot['horas_validas'])} horas-zona están saturadas ({pct(tot['eventos'] / tot['horas_validas'])}). Esas horas concentran {n(tot['pedidos_expuestos'])} de {n(tot['pedidos_totales'])} pedidos ({pct(tot['pedidos_expuestos'] / tot['pedidos_totales'])}), que son pedidos expuestos y no pérdidas comprobadas. La saturación se concentra en las horas {hp}.</p>")
    parts.append(f"<p>Con lluvia, el {pct(all_rain['sat_lluvia'])} de las horas-zona está saturado frente al {pct(all_rain['sat_base_seca'])} en horas secas comparables, una diferencia de {pp(all_rain['dif_sat'])} {ic(all_rain['dif_sat_ic'])}. Aun así, {n(tot['eventos_en_seco'])} de los {n(tot['eventos'])} eventos ({pct(tot['eventos_en_seco'] / tot['eventos'], 0)}) ocurren en seco, por lo que un aviso basado solo en lluvia dejaría fuera la mayor parte de la saturación.</p>")

    parts.append("<h2>Horas y zonas críticas</h2><img src='fig1_zonas_horas_criticas.png' alt='Mapa de calor de saturación por zona y hora'>")
    parts.append("<p>Cada celda es la proporción de los 30 días en que esa zona estuvo saturada a esa hora. Los eventos son horas-zona con ratio mayor que 1,8.</p>")
    parts.append(table(["Zona", "Horas válidas", "Eventos", "Proporción", "Pedidos expuestos", "Pedidos totales"],
                       [[z["zona"], n(z["horas_validas"]), z["eventos"], pct(z["proporcion"]), n(z["pedidos_expuestos"]), n(z["pedidos_totales"])] for z in zs]))
    parts.append(table(["Celda crítica", "Eventos / días", "Proporción", "Pedidos expuestos"],
                       [[f"{x['zona']}, {x['hora']} h", f"{x['eventos']} / {x['horas_validas']}", pct(x["proporcion"], 0), n(x["pedidos_expuestos"])] for x in c["top_celdas"][:6]]))
    parts.append("<p>Límite: sin datos de cancelaciones o tiempos de espera no se puede afirmar cuántos pedidos se perdieron.</p>")

    parts.append("<h2>Factor externo: lluvia</h2><img src='fig2_factor_lluvia.png' alt='Efecto de la lluvia'>")
    parts.append(f"<p>Cada hora con lluvia se compara con las horas secas de la misma zona, hora y día de la semana (media de esas horas). La lluvia es una sola serie para toda la ciudad: coincide en las 14 zonas en cada hora, de modo que el número de horas de ciudad es el soporte real. Del total de horas-zona con lluvia pareadas, {ll['horas_con_control_posterior']} de {ll['horas_pareadas']} usan algún control seco posterior. Los intervalos se calculan remuestreando las fechas con lluvia y mantienen fija la base seca, así que no incluyen la incertidumbre de estimar esa base. Las categorías siguen los cortes horarios de la AMS: ligera por debajo de 2,5 mm, moderada de 2,5 a 7,6 mm y fuerte por encima.</p>")
    parts.append(table(["Intensidad", "Horas de ciudad", "Días", "Ratio con lluvia", "Ratio seco comparable", "Cambio del ratio (IC)", "Pedidos", "Conectados", "Parte del cambio explicada por pedidos", "Exceso de saturación (IC)"],
                       [[f["categoria"], f["horas_ciudad"], f["fechas"], n(f["ratio_lluvia"], 2), n(f["ratio_base_seca"], 2),
                         f"{pct(f['cambio_ratio'], 0)} {ic(f['cambio_ratio_ic'], lambda v: pct(v, 0))}", pct(f["cambio_pedidos"], 0), pct(f["cambio_conectados"], 0),
                         pct(f["parte_log_por_pedidos"], 0) if f["parte_log_por_pedidos"] is not None else "n/d", f"{pp(f['dif_sat'])} {ic(f['dif_sat_ic'])}"] for f in ll["filas"]]))
    lig = next(f for f in ll["filas"] if f["categoria"] == "ligera")
    fue = next((f for f in ll["filas"] if f["categoria"] == "fuerte"), None)
    parts.append(f"<p>En lluvia ligera el ratio sube sobre todo porque caen los conectados ({pct(lig['cambio_conectados'], 0)}) y los pedidos aumentan poco ({pct(lig['cambio_pedidos'], 0)}). A mayor intensidad el peso pasa a los pedidos" + (f": en lluvia fuerte suben {pct(fue['cambio_pedidos'], 0)} con conectados casi sin cambio ({pct(fue['cambio_conectados'], 0)})" if fue else "") + ". El mecanismo es una lectura de las medias agregadas; con pocos días de lluvia moderada y fuerte los intervalos son amplios y algunos incluyen el cero.</p>")

    parts.append("<h2>Sensibilidad territorial</h2><img src='fig3_sensibilidad_territorial.png' alt='Sensibilidad por zona'>")
    parts.append(f"<p>Todas las zonas reciben la misma lluvia, así que la comparación entre ellas es de lluvia comparable. La diferencia de riesgo es la proporción de horas saturadas con lluvia menos la de horas secas comparables. Las zonas con menos de {t['min_eventos']} eventos con lluvia se agrupan y se muestran aparte.</p>")
    parts.append(table(["Zona", "Horas con lluvia", "Eventos", "Días con lluvia", "Con lluvia", "Seco comparable", "Diferencia (IC)", "Soporte"],
                       [[z["zona"], z["horas_lluvia"], z["eventos_lluvia"], z["fechas_lluvia"], pct(z["sat_lluvia"], 0), pct(z["sat_base_seca"], 0), f"{pp(z['dif'])} {ic(z['ic'])}",
                         "agrupada" if z["bajo_soporte"] else "propia"] for z in terr_sorted]))
    g = t["agrupado_bajo_soporte"]
    if g:
        parts.append(f"<p>Grupo de bajo soporte ({', '.join(g['zonas'])}): {g['horas_lluvia']} horas con lluvia, {g['eventos_lluvia']} eventos, diferencia {pp(g['dif'])} {ic(g['ic'])}. Para toda la ciudad la diferencia es {pp(t['global']['dif'])} {ic(t['global']['ic'])}.</p>")
    parts.append(f"<p>{top2[0]['zona']} y {top2[1]['zona']} muestran la mayor diferencia ({pp(top2[0]['dif'], 0)} y {pp(top2[1]['dif'], 0)}). Como hipótesis, ambas son de las zonas con menos pedidos y conectados por hora, donde pocas personas mueven el ratio por encima de 1,8; sin datos de red vial, cobertura o composición de flota no se puede atribuir la diferencia a la geografía. Los intervalos de varias zonas se traslapan, así que el orden entre ellas no es firme.</p>")

    parts.append("<h2>Calibración mensual de pagos</h2><img src='fig4_calibracion_pagos.png' alt='Fechas con pago alto y sobreoferta'>")
    parts.append(f"<p>Referencia: {k['referencia']}. Se considera pago alto el que supera la referencia en al menos {round((k['factor_pago_alto'] - 1) * 100)} %. Todas las referencias tienen al menos {3} observaciones secas en la celda. El pago por pedido multiplicado por pedidos recibidos solo aproxima la exposición económica.</p>")
    parts.append(f"<p>Hay {k['horas_pago_alto']} horas-zona con pago alto; en {pct(k['sobreoferta_en_pago_alto'])} de ellas hay sobreoferta, frente a {pct(k['sobreoferta_en_pago_normal'])} con pago normal. Los {k['eventos_conjuntos']} eventos de pago alto con sobreoferta suman una exposición aproximada de ${n(k['gasto_aprox_total'])} MXN, de los cuales ${n(k['gasto_exceso_total'])} MXN corresponden al pago por encima de la referencia.</p>")
    parts.append(table(["Fecha", "Día", "Horas con pago alto", "Horas con sobreoferta", "Eventos conjuntos", "Referencia mismo día de la semana", "Exceso aproximado (MXN)"],
                       [[x["fecha"], ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"][x["dia"]], x["pago_alto"], x["sobreoferta"], x["conjuntos"],
                         n(x["ref_mismo_dia_semana"], 1) if x["ref_mismo_dia_semana"] is not None else "n/d", n(x["gasto_exceso"])] for x in k["top_fechas"]]))
    parts.append(table(["Umbral de pago alto", "Horas con pago alto", "Eventos conjuntos", "Sobreoferta en pago alto"],
                       [[f"{round(s['factor'] * 100 - 100)} % sobre la referencia", s["horas_pago_alto"], s["conjuntos"], pct(s["sobreoferta_en_pago_alto"])] for s in k["sensibilidad"]]))
    parts.append("<p>Las fechas de la tabla son las de mayor exceso. La lista completa está en calibracion_por_fecha.csv y los eventos individuales más costosos en calibracion_ejemplos.csv. Con 30 días, la referencia de cada día de la semana se apoya en tres o cuatro fechas, porque se excluye la fecha evaluada. Las referencias incluyen las propias horas evaluadas y son retrospectivas.</p>")

    parts.append("<h2>Pago y saturación</h2><img src='fig5_pago_y_saturacion.png' alt='Pago y saturación'>")
    a, cd, it, rp, so = p["agregado"], p["condicionado"], p["interaccion"], p["respuesta_a_saturacion_previa"], p["solapamiento"]
    parts.append(table(["Comparación", "Estimación", "IC 95 % por fecha"],
                       [["Saturación por cada +10 MXN, agregado", pp(a["coef_por_10_mxn"], 2), ic(a["ic"], lambda v: pp(v, 2))],
                        ["Saturación por cada +10 MXN, controlando zona, hora e intensidad de lluvia", pp(cd["coef_por_10_mxn"], 2), ic(cd["ic"], lambda v: pp(v, 2))],
                        ["Efecto adicional del pago cuando llueve (interacción), por +10 MXN", pp(it["coef_extra_lluvia_por_10"], 2), ic(it["ic_extra"], lambda v: pp(v, 2))],
                        ["Diferencia de pago tras una hora saturada, sin controles", f"{n(rp['dif_mxn_sin_controles'], 2)} MXN", "n/d"],
                        ["Diferencia de pago tras una hora saturada, condicionada", f"{n(rp['dif_mxn_condicionada'], 2)} MXN", ic(rp["ic_condicionada"], lambda v: n(v, 2) + " MXN")]]))
    aj = p["ajustes"]
    parts.append(table(["Controles incluidos", "Saturación por cada +10 MXN"],
                       [["Ninguno", pp(aj["sin_controles"], 2)], ["Solo intensidad de lluvia", pp(aj["solo_lluvia"], 2)],
                        ["Solo zona y hora", pp(aj["solo_zona_hora"], 2)], ["Zona, hora e intensidad de lluvia", pp(aj["los_tres"], 2)]]))
    parts.append(f"<p>Mayor pago se asocia con menos saturación, y la asociación se vuelve más negativa al ajustar: la mayor parte del cambio aparece al controlar zona y hora, y menos al controlar la lluvia. La interacción con lluvia no se distingue de cero. La diferencia de pago tras una hora saturada cambia de signo al condicionar ({n(rp['dif_mxn_sin_controles'], 2)} frente a {n(rp['dif_mxn_condicionada'], 2)} MXN), por lo que el histórico no permite saber si los incentivos responden a la saturación previa.</p>")
    parts.append(f"<p>Solapamiento: la distribución de pagos con lluvia comparte el {pct(so['coeficiente'], 0)} con la de seco (medianas {n(so['mediana_lluvia'], 1)} y {n(so['mediana_seco'], 1)} MXN) y el {pct(so['lluvia_dentro_p5_p95_seco'], 0)} de los pagos con lluvia cae dentro del rango p5 a p95 del seco. Con lluvia no hay observaciones en el quintil más bajo de pago, por lo que esa comparación no es posible. {escape(p['nota'])}</p>")

    parts.append("<h2>Magnitudes y límites</h2>")
    parts.append(table(["Tema", "Estado", "Límite principal"],
                       [["Horas y zonas críticas", "Implementación comprobada", "Pedidos expuestos no son pérdidas; un solo mes"],
                        ["Efecto de la lluvia", "Implementación comprobada", "Pocos días con lluvia moderada y fuerte; la lluvia es una sola serie de ciudad"],
                        ["Sensibilidad territorial", "Implementación comprobada; explicaciones geográficas son hipótesis", "Zonas de bajo volumen con ratio inestable; intervalos que se traslapan"],
                        ["Calibración de pagos", "Implementación comprobada", "Referencia con pocas observaciones; la exposición económica es aproximada"],
                        ["Pago y saturación", "Implementación comprobada como asociación", "Sin causalidad; el pago pudo responder a la demanda o a la saturación previa"]]))
    return f"<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'><title>Balance operativo en Monterrey: etapa 2</title><style>{CSS}</style></head><body>{''.join(parts)}</body></html>"
