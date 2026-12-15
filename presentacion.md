# Preparación de la presentación

Este documento reúne el plan de la presentación, las respuestas preparadas para las preguntas más probables y las mejoras adicionales con su indicador. Cada cifra procede de los resultados del repositorio y se señala si es implementación comprobada, simulación o propuesta.

## Plan de la presentación

Sigue la estructura sugerida por el caso, en siete bloques. Los tiempos del caso suman 37 minutos aunque la sesión se anuncia de 30; conviene confirmar con quien organiza si las preguntas quedan dentro o fuera de esos 30.

| Minutos | Bloque | Qué se muestra | Evidencia |
| --- | --- | --- | --- |
| 3 | Contexto y enfoque | Cómo se interpretó el problema: el ratio, sus franjas y las cifras de apertura. Qué se priorizó: el diagnóstico primero, porque los umbrales y montos del motor salen de él | entregables/modulo1_resumen.md |
| 8 | Módulo 1 | P1 horas y zonas críticas, P2 lluvia y su mecanismo, P3 sensibilidad por zona, P4 las cuatro fechas con pago ineficiente, P5 pago y saturación con el patrón de los siete episodios | resultados/pagina.html, resultados/pagina_v2.html |
| 5 | Módulo 2 | Por qué Open-Meteo, el umbral de 0,5 mm/h, la anticipación, el pago objetivo, la evaluación, la reproducción del 28 de marzo y el motor corriendo en vivo con `python -m balance_mty.vivo_v2` | entregables/modulo2_justificacion.md |
| 5 | Módulo 3 | El mensaje y el validador, y la demostración en vivo con `scripts/demo_telegram.py`, que envía al menos un mensaje real | entregables/modulo3_agente_y_preguntas.md |
| 4 | Decisiones técnicas | El motor decide y el modelo solo redacta, el modelo local y su alternativa de pago, la memoria, la entrega de al menos una vez y el presupuesto de pago | decisiones.md |
| 2 | Limitaciones | Qué falta medir y qué se haría con más tiempo o datos | entregables/modulo3_agente_y_preguntas.md |
| 10 | Preguntas | Respuestas de la sección siguiente | Esta página |

La demostración del módulo 3 es en vivo y envía mensajes reales a Telegram con las credenciales de la persona que presenta, definidas en su terminal. El tiempo de habla de cada bloque se mide con `scripts/ensayo_30min.py`.

## Mensaje de ejemplo

Alerta de la regla de lluvia generada en la reproducción del 28 de marzo de 2024, con la lluvia del libro como clima conocido (simulación):

Alerta crítica en Apodaca Centro: saturación probable a las 19:00. Pago sugerido de $68,95 a $84,12 MXN, sujeto a revisión humana antes de las 17:30. Vigilar: Escobedo, La Fe, MTY_Apodaca_Huinalá. Antecedente: 8 mar, 14 h, ratio 2,5.

Tiene 37 palabras, por debajo del tope de 40 que se fijó para una lectura de diez segundos. El orden es la alerta, el pago con su hora límite, las zonas a vigilar y, al final, el antecedente.

## Cifras para el diagnóstico

| Pregunta | Resultado | Límite |
| --- | --- | --- |
| Horas críticas | 513 de 10.080 horas por zona saturadas (5,1 %), con 13.657 de 95.158 pedidos expuestos, concentradas de 12 a 14 y de 19 a 21 | Los pedidos expuestos no son pérdidas comprobadas |
| Lluvia | 26,8 % de horas saturadas con lluvia frente a 7,4 % en seco comparable, una diferencia de 19,4 puntos con intervalo de 2,4 a 33,9 | El 68 % de los eventos ocurre en seco; la lluvia del libro es una sola serie de ciudad |
| Territorio | Santiago sube 37 puntos y Carretera Nacional 35, frente a 11 en San Nicolás. Los pedidos suben parecido en todas las zonas; la diferencia está en los conectados, que caen al 72 % en Santiago y al 96 % en San Nicolás | Son zonas de poco volumen y sus polígonos están truncados; la explicación geográfica es hipótesis |
| Pagos | De 118 horas-zona con pago alto y sobreoferta, 116 caen el 3, 7, 14 y 22 de marzo, en horas de poca demanda; el pago sobre la referencia en ellas suma unos 23.100 MXN | Aproximación con los pedidos recibidos |
| Pago y saturación | Más pago se asocia con menos saturación | Asociación sin causalidad |

## Respuestas preparadas

### Falsas alarmas

| Pregunta | Respuesta | Evidencia |
| --- | --- | --- |
| ¿Cuántas falsas alarmas genera el motor? | En la semana reservada, con la lluvia conocida, el motor con la regla de lluvia emitió 360 alertas con 141 aciertos y 219 falsas alarmas: precisión de 39 % y cobertura de 83 %. La regla horaria simple tuvo 30 % y 69 % | resultados/reglas_v2/evaluacion_v2.json |
| ¿Es mejor que la regla horaria? | Con la regla de lluvia sí en esa semana, en precisión y en cobertura. La semana se consultó durante el diseño, así que es una comprobación de consistencia. La regla de lluvia sola acierta el 93 % pero cubre el 46 %, porque no ve la saturación en seco | Misma evaluación |
| ¿Cómo se acota el costo de una falsa alarma? | Con revisión humana ante evidencia débil, un pago objetivo con tope en el percentil 95 de la zona y alertas repetidas suprimidas. El costo monetario de una falsa alarma no se midió | decisiones.md |
| ¿Cómo se mediría de verdad? | Con bloques horarios aleatorizados y límite de gasto: propuesta, sin implementar | Sección de mejoras |

### Fatiga de alertas

| Pregunta | Respuesta | Evidencia |
| --- | --- | --- |
| ¿Cuántos mensajes recibe el operador? | En la reproducción del 28 de marzo, 45 alertas se condensaron en 15 mensajes, porque las repetidas dentro de una ventana de 3 horas se suprimen. Es simulación | resultados/etapa4/resultados_etapa4.json |
| ¿Qué evita que se ignoren? | Solo se envían episodios nuevos y escaladas; una escalada reemplaza al aviso anterior pendiente. El mensaje tiene unas 37 palabras, con un tope de 40; la lectura en diez segundos se mide con `scripts/lectura_10s.py`, que pregunta zona, nivel, monto y hora límite tras mostrarlo | scripts/lectura_10s.py |
| ¿Cómo se sabría que hay fatiga? | Con la confirmación del operador: minutos desde que se abre el episodio hasta el primer acuse y porcentaje sin confirmar. No mide cuándo se leyó la alerta ni cuándo se cambió el pago. La función existe y se probó; los valores de la reproducción son simulados y no miden a nadie | memoria.py |

### Expansión a otras ciudades

| Pregunta | Respuesta |
| --- | --- |
| ¿Qué se reutiliza? | El código completo, la estructura de la tabla de reglas y el flujo de auditoría, clima, motor, redacción y cierre |
| ¿Qué debe recalibrarse por ciudad? | Umbrales, probabilidades por zona, bloque horario y grupo de lluvia, pagos de referencia y el tiempo para actuar, que hoy es un supuesto de 90 minutos |
| ¿Qué se necesita de datos? | Polígonos completos y verificables de las zonas, historial suficiente por celda (el motor exige soporte mínimo) y la misma definición de ratio |
| ¿Qué cambia en el clima? | La zona horaria, la cobertura del proveedor y la resolución de su malla frente al tamaño de las zonas. En Monterrey tres grupos de zonas comparten celda en el archivo de reanálisis |
| ¿Qué cuesta? | Las consultas crecen de forma lineal con las zonas; con 14 zonas son 14 por ciclo |
| ¿Qué advertencia hay? | Los resultados de Monterrey no se trasladan. Cada ciudad necesita su propia evaluación cronológica antes de emitir alertas |

### Otras preguntas previsibles

| Pregunta | Respuesta |
| --- | --- |
| ¿Por qué la lluvia del libro no coincide con la de Open-Meteo? | No se pudo establecer. La correlación horaria va de −0,04 a 0,01 en las 14 zonas y ningún desfase de hasta 96 horas la reconcilia. Se calibró con la lluvia del libro (decisión D12); antes de operar con pronósticos reales hay que validar que ambas lluvias miden lo mismo |
| ¿El modelo de lenguaje decide algo? | No. El motor fija cifras y acciones y el texto debe coincidir con redacciones permitidas; si no, se usa la plantilla |
| ¿Y si la lluvia pronosticada no llega? | La alerta sale de más. El monto de la regla de lluvia pasa por revisión humana antes de pagarse, y el cierre diario vincula pronóstico, alerta y resultado observado para medir cuántas alertas no se cumplieron |
| ¿Qué pasa si falla la red o el pronóstico llega incompleto? | La zona afectada degrada a una alerta solo por horario, sin pago objetivo y con revisión humana. Con un pronóstico parcial, los horizontes que conservan un valor válido pueden activar R2 y la hora sin dato usa el respaldo horario. Está probado con respuestas parciales, caducadas, inválidas y caídas de red |
| ¿Funciona con Telegram real? | Sí. El bot continuo envía las alertas, un resumen de registro por hora y el resumen diario de las 23:00. El envío está desactivado por defecto y las credenciales se leen de variables de entorno |
| ¿Los análisis de pago prueban que pagar más reduce la saturación? | No. Describen asociaciones; la respuesta del pago a la saturación previa cambia de signo al condicionar por zona, hora y lluvia |

## Mejoras adicionales

| Propuesta | Decisión que permite tomar | Indicador | Estado |
| --- | --- | --- | --- |
| Revisar el pronóstico antes del desembolso | Cancelar o actualizar una recomendación si la tormenta se desplaza | Alertas retiradas a tiempo y eventos críticos omitidos | Función implementada y probada; sin datos reales para medir el indicador |
| Registrar confirmación del operador | Medir el tiempo desde la apertura del episodio hasta la confirmación del operador | Mediana de minutos hasta la confirmación y porcentaje sin confirmar. Hoy no separa entrega, lectura y actuación: faltarían registros de lectura y de cambio de pago | Función implementada y probada; valores de la reproducción simulados |
| Vigilar zonas vecinas tras un ajuste | Detectar si la redistribución de repartidores traslada el problema | Cambio de conectados y saturación en zonas colindantes | Implementada y ejecutada sobre el libro: en 24 combinaciones comparables no se observó traslado |
| Probar incentivos por bloques horarios aleatorizados | Estimar el efecto incremental del pago con límites de gasto y reglas de suspensión | Costo por hora de saturación evitada e incertidumbre | Propuesta sin implementar |
