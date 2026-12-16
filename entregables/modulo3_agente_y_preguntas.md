# Módulo 3. Agente, mensaje y respuestas de arquitectura

## Flujo

El pronóstico de Open-Meteo por zona entra al motor del Módulo 2, que fija zona, nivel, montos, hora límite y zonas secundarias. Un modelo de lenguaje redacta el texto, un validador comprueba que repita exactamente esas cifras y la memoria decide si se envía a Telegram. Comandos: `python -m balance_mty.entrega --xlsx RUTA --modelo-local qwen2.5:3b --activar` para un ciclo y `python -m balance_mty.bot` con las mismas opciones para operar de forma continua; sin `--activar` nada sale a Telegram.

## Elección del modelo de lenguaje

Se usa un modelo local, `qwen2.5:3b` con Ollama. No tiene cargo por llamadas a una API, los datos de la operación no salen del equipo y la demostración no depende de un servicio externo. Como el motor fija todas las cifras, el modelo solo aporta redacción, y un modelo pequeño basta. La alternativa de pago es Claude Haiku 5.5, el más barato de la familia actual: con 200 a 267 tokens de entrada y 46 a 65 de salida por mensaje, cuesta unos 0,00006 USD por alerta y entre 0,06 y 0,09 USD por todo marzo si se redactaran todas las alertas, según `python -m balance_mty.costo_tokens`. Si el modelo falla o su texto no pasa el validador, se usa una plantilla determinista, así que la alerta sale siempre.

## Diseño del prompt y del mensaje

El prompt recibe solo los datos que el motor ya fijó y pide un texto en español de no más de 40 palabras, con un orden fijo: alerta y hora, pago y plazo, zonas a vigilar y, al final, el antecedente. El validador acepta únicamente redacciones permitidas de cada oración (decisión D16), de modo que el modelo no puede cambiar una cifra, una zona ni el sentido de la acción. Mensaje real de ejemplo, de 37 palabras:

Alerta crítica en Apodaca Centro: saturación probable a las 19:00. Pago sugerido de $68,95 a $84,12 MXN, sujeto a revisión humana antes de las 17:30. Vigilar: Escobedo, La Fe, MTY_Apodaca_Huinalá. Antecedente: 8 mar, 14 h, ratio 2,5.

| Requisito del caso | Dónde está en el mensaje |
| --- | --- |
| Zona y nivel de riesgo | Alerta crítica en Apodaca Centro |
| Qué se espera, según eventos similares | Saturación probable a las 19:00, con el antecedente comparable al final |
| Acción con número específico | Pago de 68,95 a 84,12 MXN |
| Ventana para actuar | Antes de las 17:30 |
| Zonas secundarias | Escobedo, La Fe, MTY_Apodaca_Huinalá |

La prueba de lectura en diez segundos (`scripts/lectura_10s.py`) muestra el mensaje, mide cuánto tarda una persona en decir que lo entendió y después le pregunta zona, nivel, monto y hora límite. Los niveles se escriben baja, media, alta y crítica.

## Falsos positivos

La lluvia pronosticada que no llega genera una alerta de más. Tres medidas lo acotan. La regla de lluvia exige ausencia de refuerzo vigente y se retira si el pago ya está reforzado. Todo monto de la regla de lluvia pasa por revisión humana antes de pagarse. El cierre diario vincula cada pronóstico, la alerta y la saturación observada por zona y hora, para medir cuántas alertas no se cumplieron. En la semana de evaluación, de 360 alertas 219 no terminaron en saturación; casi todas vienen de la regla de seco, y la de lluvia acertó el 93 %. Una falsa alarma cuesta un aviso y, si se paga, el refuerzo de esa hora; una omisión cuesta una hora saturada.

## Fatiga de alertas

Solo se envía la apertura de cada episodio por zona y cada escalada de nivel; las repetidas dentro de la ventana de 3 horas se suprimen. En cada ciclo se envía una alerta por zona, la más urgente, y se descartan las que ya no dejan margen para actuar. El 28 de marzo, 87 alertas se convirtieron en 27 mensajes. La memoria registra cuándo confirma el operador, para medir el tiempo hasta el acuse y el porcentaje sin confirmar.

## Escalamiento a otras ciudades

Se reutiliza todo el código y el flujo: auditoría, clima, motor, redacción, memoria y cierre. Por ciudad hay que cargar polígonos completos y el historial con el mismo ratio, y recalibrar los umbrales, la probabilidad por zona y franja, los pagos de referencia y el tiempo para actuar. Las consultas de clima crecen de forma lineal con las zonas (una por zona y ciclo) y Open-Meteo cubre cualquier coordenada; para cientos de zonas conviene agrupar las que comparten celda de la malla y consultar por lotes. La memoria por zona y episodio ya separa zonas; con varias ciudades bastaría un canal o un destinatario por ciudad. Cada ciudad necesita su propia evaluación cronológica antes de emitir alertas, porque los umbrales de Monterrey no se trasladan.

## Bonus

| Bonus | Estado |
| --- | --- |
| Memoria con ventana configurable | Implementada en `memoria.py`, ventana de 3 horas por defecto, con pruebas de reinicio, escalada y reintentos |
| Nivel diferenciado por zona | Implementado en el bot: los cortes del riesgo histórico se escalan con la saturación habitual en seco de cada zona; La Fe pasa a crítica desde 35 % y San Nicolás desde 66 %. El nivel por lluvia en hora pico depende de los milímetros (decisión D15) |
| Resumen diario | Implementado en el bot: a las 23:00 de Monterrey envía a Telegram un mensaje consolidado con las alertas del día por nivel, las zonas con mayor ratio proyectado y el resultado real frente al proyectado. Sin telemetría del día el resultado real queda pendiente y el cierre se guarda en JSON para conciliarlo; la conciliación está demostrada con la reproducción histórica del 28 de marzo |

## Limitaciones

El pago objetivo de la regla de lluvia se apoya en tres episodios. La precisión del pronóstico a dos y tres horas no se midió, y el tiempo para actuar de 90 minutos es un supuesto. La lluvia del libro no coincide con la que Open-Meteo reporta para marzo de 2024 en esos puntos, así que el canal en vivo necesita validación antes de operar. Con más tiempo se mediría la precisión del pronóstico con los registros guardados, se probaría el efecto del pago con bloques horarios aleatorizados y se conectaría la revisión del pronóstico antes del desembolso al ciclo en vivo.
