"""Página de justificación del motor de alertas (etapa 3)."""
from __future__ import annotations

from html import escape

from .pagina import CSS, n, pct, pp, table


def _f(x, d=1):
    return "n/d" if x is None else n(x, d)


def _p(x, d=1):
    return "n/d" if x is None else pct(x, d)


def build_page(rules: dict, ev: dict, rep: dict, live: dict | None, geo: dict | None, near: dict) -> str:
    parts = []
    e, t = ev["evaluacion"], ev["umbrales"]
    parts.append("<h1>Motor de alertas de saturación: justificación y evaluación</h1>")
    parts.append(f"<p class='estado'>Versión de reglas {escape(rules['version'])} (huella {rules['huella']}), ajustada con {n(rules['filas_entrenamiento'])} horas-zona del {rules['periodo_entrenamiento'][0]} al {rules['periodo_entrenamiento'][1]}. Las fechas del {e['periodo'][0]} al {e['periodo'][1]} se reservaron y no intervinieron en ningún ajuste. Cada sección indica si es implementación comprobada, simulación o propuesta.</p>")

    parts.append("<h2>Dos hallazgos que condicionan el motor</h2>")
    if geo:
        cs = {f: [z[f]["comparacion_con_libro"] for z in geo["zonas"].values() if "comparacion_con_libro" in z.get(f, {})] for f in ("archivo", "pronostico_historico")}
        rows = []
        for f, lab in (("archivo", "Archivo (reanálisis)"), ("pronostico_historico", "Pronóstico histórico")):
            v = cs[f]
            cr = [x["correlacion_horaria"] for x in v if x["correlacion_horaria"] is not None]
            rows.append([lab, f"{n(min(cr), 2)} a {n(max(cr), 2)}", f"{n(min(x['mm_open_meteo'] for x in v), 0)} a {n(max(x['mm_open_meteo'] for x in v), 0)}",
                         n(v[0]["mm_libro"], 0), f"{min(x['horas_lluvia_om'] for x in v)} a {max(x['horas_lluvia_om'] for x in v)}", v[0]["horas_lluvia_libro"],
                         f"{min(x['coinciden_lluvia'] for x in v)} a {max(x['coinciden_lluvia'] for x in v)}"])
        bd, dl = geo.get("barrido_desfases", {}), geo.get("dias_con_lluvia_libro", [])
        ma, mh = bd["archivo"]["mejor"], bd["pronostico_historico"]["mejor"]
        z0 = bd["archivo"]["correlacion_desfase_cero"]
        parts.append(f"<p>Primero, la lluvia del libro no corresponde a la que Open-Meteo reporta para marzo de 2024 en los puntos de las zonas. A la misma hora, la correlación va de {n(min(z0[0], bd['pronostico_historico']['correlacion_desfase_cero'][0]), 2)} a {n(max(z0[1], bd['pronostico_historico']['correlacion_desfase_cero'][1]), 2)} en las 14 zonas y con ambas fuentes. Se probaron {ma and bd['archivo']['desfases_probados']} desfases enteros de −96 a +96 horas por zona, usando solo el tramo solapado. El máximo es {n(ma['correlacion'], 2)} a {ma['desfase_h']:+d} h en {escape(ma['zona'])} con el archivo y {n(mh['correlacion'], 2)} a {mh['desfase_h']:+d} h en {escape(mh['zona'])} con el pronóstico histórico; en ese último máximo coinciden solo {mh['coinciden']} de {mh['horas_lluvia_libro']} horas con lluvia del libro (corte de 0,1 mm). No encontré un corrimiento que reconcilie las series, y tampoco puedo descartar que esos máximos sean casualidad entre 193 desfases por zona. El libro registra lluvia de al menos 0,1 mm en {len(dl)} días de marzo ({', '.join(d[8:] for d in dl)}).</p>")
        parts.append(table(["Fuente de Open-Meteo", "Correlación horaria con el libro", "mm del mes (Open-Meteo)", "mm del mes (libro)", "Horas con lluvia (Open-Meteo)", "Horas con lluvia (libro)", "Horas que coinciden"], rows))
        parts.append("<p>Consecuencia: el modelo aprende la relación entre la lluvia del libro y la saturación del libro, y esa relación es real dentro de los datos. Usar pronósticos de Open-Meteo en vivo supone que ambas variables miden lo mismo, algo que estos datos no permiten confirmar. Hasta aclarar el origen de la columna PRECIPITATION_MM, el canal meteorológico en vivo es una hipótesis no validada.</p>")
        trunc = [z for z, p in geo["puntos"].items() if p["wkt"]["truncada"]]
        parts.append(f"<p>Segundo, los polígonos de {' y '.join(trunc)} están cortados en {n(geo['puntos'][trunc[0]]['wkt']['caracteres'])} caracteres, el límite de una celda de Excel. Se cerraron conservando solo los vértices completos y quedan marcados como aproximados; para estas dos zonas se usa el centro de ZONE_INFO como punto de consulta y la pertenencia no es verificable. Son las dos zonas con mayor sensibilidad a la lluvia en la etapa 2.</p>")

    parts.append("<h2>Open-Meteo: cobertura, resolución, unidades y costo</h2>")
    parts.append(table(["Aspecto", "Valor comprobado o documentado"],
                       [["Variable", "precipitation, suma horaria en mm, hora local America/Monterrey (comprobado en las respuestas)"],
                        ["Fuentes usadas", "archivo (reanálisis), pronóstico histórico y pronóstico en vivo"],
                        ["Cobertura temporal", "archivo y pronóstico histórico cubren marzo de 2024 sin horas faltantes (comprobado: 720 horas por zona)"],
                        ["Resolución espacial observada", "la celda devuelta queda a 2,8 a 8,1 km del punto en el archivo y a 0,3 a 2,0 km en pronóstico histórico y en vivo (comprobado)"],
                        ["Celdas compartidas", "en el archivo, tres grupos de zonas comparten celda (Centro, La Fe e Independencia; Mitras Centro y Cumbres Poniente; Santa Catarina y San Pedro), por lo que no distingue entre ellas. El pronóstico histórico y el de vivo no comparten celdas"],
                        ["Costo", "uso gratuito sin clave para fines no comerciales dentro de los límites públicos; el uso comercial requiere plan de pago. Un ciclo en vivo usa 14 llamadas"],
                        ["Datos enviados", "solo coordenadas de las zonas y fechas; ningún dato de la operación"]]))

    parts.append("<h2>Geometría y punto por zona</h2>")
    if geo:
        rows = []
        for z, p in geo["puntos"].items():
            f = geo["zonas"][z]["pronostico_historico"]
            rows.append([z, p["metodo"].replace("_", " "), "sí" if p["pertenencia_verificable"] else "no verificable", ", ".join(p["punto_cubierto_por"]) or "ninguna",
                         n(p["area_km2"], 1), n(f["desplazamiento_km"], 1), ("sí" if f["celda_dentro_de_su_zona"] else "no") if p["pertenencia_verificable"] else "indeterminada"])
        parts.append(table(["Zona", "Punto de consulta", "Pertenencia", "Zonas que cubren el punto", "Área km2", "Desplazamiento de malla km", "Celda dentro de la zona"], rows))
        rel = geo["relaciones"]
        mx = max(rel["solapamientos"], key=lambda o: o["area_km2"]) if rel["solapamientos"] else None
        parts.append(f"<p>Hay {len(rel['solapamientos'])} pares de zonas con solapamiento de área positiva (el mayor, {escape(' y '.join(mx['zonas']))}, de {n(mx['area_km2'], 3)} km2, sin importancia práctica) y {len(rel['limites_compartidos'])} pares que comparten límite sin solaparse. Ningún punto de consulta cae en dos zonas. En el pronóstico histórico, la celda de Independencia cae fuera de su zona (la zona mide 4,6 km2 y la malla es más gruesa); no se reasigna, se informa. Para Carretera Nacional y Santiago la pertenencia es indeterminada porque su geometría está truncada; el polígono cerrado de Santiago, además, es inválido (autointersección) y el centro de ZONE_INFO no cae en él.</p>")

    parts.append("<h2>Modelo, niveles y pago objetivo</h2>")
    parts.append(f"<p>La probabilidad de saturación de cada zona, bloque horario (almuerzo de 12 a 14 h, cena de 19 a 21 h y valle) y grupo de lluvia (seco, ligera, moderada o fuerte) se suaviza hacia la tasa de la ciudad con un peso de {M_STRENGTH} observaciones. Los niveles son bajo (menos de 0,10), moderado (de 0,10 a {n(rules['umbral_alerta_p'], 3)}), alto (desde {n(rules['umbral_alerta_p'], 3)}) y crítico (0,50 o más); se emite alerta desde el nivel alto. El umbral se eligió por validación cruzada dejando fuera un día de entrenamiento, maximizando F1: motor {n(t['motor']['tau'], 3)} (F1 {n(t['motor']['f1_cv'], 3)}), regla horaria simple {n(t['horaria_simple']['tau'], 3)} (F1 {n(t['horaria_simple']['f1_cv'], 3)}). Es implementación comprobada; maximizar F1 es una elección de partida que pondera igual precisión y cobertura.</p>")
    parts.append("<p>El pago objetivo es la mediana de EARNINGS de horas comparables no saturadas (misma zona, bloque y grupo de lluvia), con tope en el percentil 95 de la zona y un mínimo de 8 horas comparables; si la zona no alcanza, usa la ciudad y lo marca. El pago base viene de la entrada vigente cuando existe; si no, de la mediana seca histórica, y cada alerta dice cuál usó. Con evidencia débil la alerta pasa a revisión humana. El pago objetivo es una asociación del histórico, no el efecto demostrado de pagar más.</p>")
    sample = [r for r in rules["filas"] if r.get("p_saturacion") is not None and r["grupo_lluvia"] != "seco" and r["bloque"] != "valle" and r["n_celda"] >= 6]
    sample = sorted(sample, key=lambda r: -r["p_saturacion"])[:10]
    parts.append(table(["Zona", "Bloque", "Grupo de lluvia", "p saturación", "Nivel", "Observaciones de la celda", "Origen de p", "Pago objetivo MXN", "Referencia del pago"],
                       [[r["zona"], r["bloque"], r["grupo_lluvia"].replace("_", " "), n(r["p_saturacion"], 3), r["nivel"], r["n_celda"], r["origen_p"].replace("_", " "), _f(r["pago_objetivo"]), r.get("ref_pago", "").replace("_", " ")] for r in sample]))
    parts.append("<p>Se listan las celdas con al menos 6 observaciones de la zona. El soporte de la celda de ciudad se mide en horas distintas de ciudad y no en horas-zona, porque la lluvia es una sola serie: 28 horas-zona pueden ser solo 2 horas reales. Cuando una celda de lluvia no tiene soporte de ciudad, el riesgo se estima como el riesgo seco de la zona y el bloque multiplicado por un factor de aumento agrupado por grupo de lluvia (origen seco por factor de lluvia). Ese factor sale de muy pocas horas y no es monótono con la intensidad, señal de datos escasos.</p>")
    parts.append("<p>La tabla completa, con las 126 combinaciones de zona, bloque y lluvia, su muestra, periodo, motivos de revisión y alternativa cuando faltan datos, está en reglas-v1.csv y reglas-v1.json.</p>")

    parts.append("<h2>Evaluación cronológica en fechas reservadas</h2>")
    cd = ev.get("comparacion_de_disenos_cv")
    if cd:
        parts.append(table(["Diseño (validación cruzada por día, solo entrenamiento; las horas sin estimación cuentan como sin alerta)", "Umbral", "F1"],
                           [[k.replace("_", " "), n(v["tau"], 3), n(v["f1_cv"], 3)] for k, v in cd.items()]))
    parts.append("<p>Historial del desarrollo, para que la evaluación se lea con su límite real. La primera versión medía el soporte de la celda de ciudad en horas-zona y tenía celdas con probabilidad 1,0 apoyadas en solo 2 horas reales; se corrigió al inspeccionar la tabla de reglas, y esa corrección dejó sin estimación casi toda la lluvia. La tercera versión añadió el respaldo por factor de aumento; la tabla anterior compara, solo con validación cruzada en entrenamiento, el diseño sin respaldo y con respaldo, y es reproducible con el comando de la etapa. Las fechas reservadas se consultaron en cada versión, de modo que no son un contraste puro del diseño final; los umbrales sí se fijaron solo con entrenamiento.</p>")
    parts.append(f"<p>Se evaluaron {n(e['filas'])} horas-zona del {e['periodo'][0]} al {e['periodo'][1]}, con {e['eventos']} eventos de saturación, de los cuales {e['eventos_en_seco']} ocurrieron en seco. Solo hubo {e['horas_ciudad_con_lluvia']} horas de ciudad con lluvia en este tramo, de modo que las cifras con lluvia tienen poco soporte. La lluvia se toma del libro como clima conocido: es una simulación retrospectiva, no una medición de anticipación.</p>")
    rows = []
    for name, v in ev["variantes"].items():
        g = v["global"]
        rows.append([name, g["alertas"], g["aciertos"], g["falsas_alarmas"], g["omitidos"], _p(g["precision"]), _p(g["cobertura"]),
                     _p(v["en_seco"]["cobertura"]), _p(v["con_lluvia"]["cobertura"])])
    parts.append(table(["Regla", "Alertas", "Aciertos", "Falsas alarmas", "Omitidos", "Precisión", "Cobertura de eventos", "Cobertura en seco", "Cobertura con lluvia"], rows))
    hs, mo = ev["variantes"]["regla horaria simple"]["global"], ev["variantes"]["motor con lluvia conocida (simulación)"]["global"]
    sl = ev["variantes"]["solo lluvia (cualquier precipitación)"]["global"]
    parts.append(f"<p>El motor con lluvia conocida tiene una precisión de {_p(mo['precision'])} frente a {_p(hs['precision'])} de la regla horaria simple, pero una cobertura menor ({_p(mo['cobertura'])} frente a {_p(hs['cobertura'])}). No mejora a la regla horaria en este tramo: con estos datos el canal meteorológico aporta poco sobre el horario, porque el {_p(e['eventos_en_seco'] / e['eventos'], 0)} de los eventos reservados ocurre en seco. La regla de solo lluvia es la más precisa ({_p(sl['precision'])}) con cobertura de {_p(sl['cobertura'])}. Ninguna regla supera una precisión de 55 %, y con precisión baja la fatiga de alertas es un riesgo real.</p>")
    rows = []
    for name in ("regla horaria simple", "motor sin lluvia", "motor con lluvia conocida (simulación)"):
        i = ev["variantes"][name]["incremental_sobre_lluvia"]
        rows.append([name, _p(i["cobertura_solo_lluvia"]), _p(i["cobertura_union"]), i["alertas_solo_lluvia"], i["alertas_union"], i["alertas_adicionales"], i["eventos_adicionales_cubiertos"]])
    parts.append(table(["Aviso preventivo por horario sumado al aviso por lluvia", "Cobertura solo lluvia", "Cobertura con ambos", "Alertas solo lluvia", "Alertas con ambos", "Alertas adicionales", "Eventos adicionales cubiertos"], rows))
    parts.append("<p>El aviso preventivo por horario y zona cubre los eventos en seco que la lluvia no ve, a costa de varias alertas adicionales por cada evento adicional cubierto. El canal meteorológico queda identificable porque cada alerta lleva su grupo y fuente de lluvia.</p>")
    sw = [r for r in ev["barrido_informativo"]]
    parts.append(table(["Regla", "Umbral", "Alertas", "Aciertos", "Falsas alarmas", "Precisión", "Cobertura"],
                       [[r["regla"], n(r["umbral"], 2), r["alertas"], r["aciertos"], r["falsas_alarmas"], _p(r["precision"]), _p(r["cobertura"])] for r in sw]))
    parts.append("<p>El barrido es informativo y no se usó para elegir el umbral. Muestra que subir el umbral reduce las falsas alarmas a costa de cobertura; la elección entre ambos depende del costo de una alerta falsa frente al de un evento omitido, una decisión de negocio.</p>")
    d_e, d_h = ev["variantes"]["motor con lluvia conocida (simulación)"]["por_dia"], ev["variantes"]["regla horaria simple"]["por_dia"]
    parts.append(table(["Fecha", "Motor: alertas", "Motor: aciertos", "Motor: falsas alarmas", "Horaria: alertas", "Horaria: aciertos", "Horaria: falsas alarmas", "Eventos"],
                       [[d, d_e[d]["alertas"], d_e[d]["aciertos"], d_e[d]["falsas_alarmas"], d_h[d]["alertas"], d_h[d]["aciertos"], d_h[d]["falsas_alarmas"], d_e[d]["eventos"]] for d in d_e]))
    parts.append("<p>El detalle por zona y día de todas las reglas está en evaluacion.json.</p>")

    parts.append("<h2>Horizonte de uno a tres horas y tiempo para actuar</h2>")
    ol = ev["retraso_saturacion_tras_inicio_de_lluvia"]
    lag = ol["primer_retraso_horas"]
    parts.append(f"<p>En el histórico, de {ol['zonas_episodio']} combinaciones de zona y episodio de lluvia, {ol['con_saturacion_en_el_episodio']} tuvieron saturación; en {lag.get(0, lag.get('0', 0))} de ellas la primera hora saturada coincidió con la hora en que empezó a llover. La lluvia y la saturación aparecen a la vez, así que solo un pronóstico emitido antes del inicio deja margen para actuar. Es evidencia comprobada del libro, que no mide cuánto tarda un operador en actuar.</p>")
    lead = live["lead_min"] if live else 90
    parts.append(table(["Horizonte (hora objetivo menos hora de decisión)", "Minutos disponibles si se decide a las hh:00", "Margen sobre el tiempo supuesto", "Minutos disponibles si se decide a las hh:30", "Margen sobre el tiempo supuesto"],
                       [[f"{h} h", h * 60, h * 60 - lead, h * 60 - 30, h * 60 - 30 - lead] for h in (1, 2, 3)]))
    parts.append(f"<p>El tiempo para actuar ({lead} minutos) es un supuesto de configuración, no una medición; el margen real depende del minuto de la hora en que se decide: con 90 minutos, un pronóstico con horizonte de una hora llega siempre tarde, el de dos horas conserva margen positivo solo si se decide antes de las hh:30 (margen de 30 menos los minutos transcurridos de la hora) y el de tres horas lo conserva hasta las hh:30 y más allá. La medición real requiere el registro de confirmación del operador (propuesta). No se pudo evaluar anticipación real con pronósticos fechados en marzo de 2024: la API de pronóstico histórico entrega salidas archivadas de modelos, no pronósticos con plazo de una a tres horas. Por eso la anticipación real queda como propuesta: la ejecución en vivo guarda cada pronóstico con su fecha en una base SQLite para contrastarlo con observaciones posteriores.</p>")

    parts.append("<h2>Reproducción local de un evento</h2>")
    parts.append(f"<p>Reproducción del {rep['fecha']} hora a hora con el clima del libro como conocido y las reglas ajustadas solo con datos anteriores al 24 de marzo: {rep['aciertos']} aciertos, {rep['falsas_alarmas']} falsas alarmas y {rep['omitidos']} omitidos. Es una simulación. El rastro completo con pago base, pago objetivo, ratio proyectado, zonas cercanas y hora de acción por alerta está en reproduccion_{rep['fecha']}.json.</p>")
    ex = [x for x in rep["eventos"] if x.get("nivel")][:6]
    if ex:
        parts.append(table(["Zona", "Hora", "Nivel", "p", "Pago base MXN", "Pago objetivo MXN", "Ratio proyectado", "Hora de acción", "Saturada", "Revisión humana"],
                           [[x["zona"], x["hora"], x["nivel"], n(x["p"], 3), _f(x["pago_base"]), _f(x["pago_objetivo"]), _f(x["ratio_proyectado"], 2), x["hora_accion"], "sí" if x["saturada_realmente"] else "no", "sí" if x["revision_humana"] else "no"] for x in ex]))

    parts.append("<h2>Ejecución en vivo</h2>")
    if live:
        parts.append(f"<p>Ejecución del {live['ahora_local']} (hora de Monterrey) con pronóstico de Open-Meteo para los horizontes {live['horizontes']}: {len(live['alertas'])} alertas y {len(live['incidencias'])} incidencias. Es implementación comprobada del flujo; el modelo se entrenó con marzo de 2024, de modo que la calibración con la lluvia actual no está validada (véase el primer hallazgo). El envío a Telegram permanece desactivado.</p>")
        if live["alertas"]:
            parts.append(table(["Zona", "Hora", "Horizonte", "Nivel", "p", "Fuente de lluvia", "Pago base", "Pago objetivo", "Revisión humana"],
                               [[x["zona"], x["hora"], f"{x['horizonte_h']} h", x["nivel"], n(x["p"], 3), x["fuente_lluvia"], _f(x["pago_base"]), _f(x["pago_objetivo"]), "sí" if x["revision_humana"] else "no"] for x in live["alertas"][:12]]))
        if live["incidencias"]:
            parts.append(table(["Zona", "Incidencia"], [[x["zona"], x["incidencia"]] for x in live["incidencias"][:10]]))
    else:
        parts.append("<p>No se ejecutó en vivo (opción sin red).</p>")
    parts.append("<h2>Pruebas de fallo y límites</h2>")
    parts.append(table(["Escenario", "Comportamiento comprobado en las pruebas"],
                       [["Red caída o error HTTP", "tras los reintentos se lanza un error controlado; la zona degrada a alerta solo por horario con revisión humana"],
                        ["Respuesta inválida (JSON roto, unidad distinta de mm, huso distinto, valores negativos)", "se rechaza; no se usa ningún valor"],
                        ["Serie parcial con nulos o con horas faltantes", "se marca parcial; las horas sin dato usan el respaldo por horario"],
                        ["Pronóstico caducado (más de 45 minutos al momento de decidir)", "se descarta y no se guarda; se usa el respaldo por horario"],
                        ["Pronóstico desfasado (su primera hora no coincide con la hora base)", "se descarta y no se guarda; se usa el respaldo por horario"],
                        ["Reloj local desfasado respecto al servidor", "se mide con la cabecera Date de la respuesta y el reloj local al recibirla; se usa la hora del servidor y se registra"],
                        ["Polígono truncado", "se cierra de forma explícita, se marca aproximado y la pertenencia queda no verificable"]]))
    parts.append(table(["Tema", "Estado", "Límite principal"],
                       [["Geometría, clima y comparación con el libro", "Implementación comprobada", "La lluvia del libro no coincide con Open-Meteo; dos polígonos truncados"],
                        ["Tabla de reglas versionada y pago objetivo", "Implementación comprobada", "El pago objetivo es asociación del histórico, no efecto causal"],
                        ["Evaluación frente a regla horaria", "Simulación con clima conocido", "Siete días reservados con 11 horas de ciudad con lluvia; el motor no supera a la regla horaria"],
                        ["Anticipación de una a tres horas", "Propuesta", "Faltan pronósticos fechados; el tiempo de acción es un supuesto"],
                        ["Ejecución en vivo", "Implementación comprobada del flujo", "El modelo con el clima actual no está validado"]]))
    return f"<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'><title>Motor de alertas: etapa 3</title><style>{CSS}</style></head><body>{''.join(parts)}</body></html>"


M_STRENGTH = 6
