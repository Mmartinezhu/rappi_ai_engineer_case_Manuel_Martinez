# Límites de la cola de entregas

La cola de `memoria.py` guarda cada alerta registrada y la entrega a Telegram con reintentos. `balance_mty.entrega` ejecuta un ciclo y `balance_mty.bot` la invoca cada 10 minutos. Está probada con transportes simulados, con una simulación aleatoria de 4.000 historias de varios consumidores y con envíos reales a Telegram.

## Garantías

| Garantía | Cómo se cumple |
| --- | --- |
| Una instrucción no se envía después de su hora de acción | El plazo efectivo es el más temprano entre el explícito y la hora de acción; se comprueba en cada intento, justo antes de la red |
| Los plazos usan una hora verificada | El reloj se corrige con la cabecera Date del proveedor de clima que respondió (Open-Meteo o MET Norway) y, si ninguno respondió, con la de Telegram; con un desfase mayor de 2 minutos o sin medición no se registra ni se envía nada |
| Una reserva que vence antes de llamar a la red no gasta un intento | El intento se cuenta al iniciar el envío y se devuelve si no llegó a transmitirse |
| Un resultado de otra reserva no cierra ni cuenta una entrega | El registro del resultado exige la reserva del intento en curso |
| Un éxito tardío con identificador real se registra | Aunque otro consumidor haya tomado la entrega, no se reenvía |
| Una instrucción sustituida por una escalada no se cuenta como enviada | Se clasifica como obsoleta si cambia antes de la red |
| Una alerta que vence mientras se redacta no se registra | El registro usa la hora real del momento |
| Una alerta que venció sin salir no suprime la siguiente del mismo nivel | Solo cuentan las entregas enviadas, vivas o transmitidas |
| Una entrega sin plazo utilizable no se envía | Queda en `casos_para_revision` |
| Un reintento tras un resultado incierto lo advierte | Misma referencia y aviso de posible reenvío; el pago objetivo es absoluto, así que aplicarlo dos veces no cambia nada |

## Riesgos que no elimina

| Riesgo | Efecto posible | Mitigación |
| --- | --- | --- |
| Escalada entre la última comprobación y la red | Sale la instrucción anterior, contada como obsoleta | La referencia permite contrastarla |
| Caída del proceso después de que Telegram acepta el mensaje | El reintento puede duplicarlo; pueden llegar de cero a tres copias | Aviso de posible reenvío y pago objetivo absoluto |
| Telegram no ofrece clave de idempotencia ni consulta de lo enviado por el bot | No se puede comprobar si un mensaje incierto llegó | Entrega de al menos una vez (decisión D17) |
| Recuperación de una reserva | El siguiente mensaje puede llevar el aviso de posible reenvío sin que existiera una copia anterior | Duplicación aparente, no pérdida |
| Resolución de un segundo de la cabecera Date | Error de reloj de ese orden | Margen de 90 minutos para actuar |
| Hora de Monterrey fija en UTC menos 6 | Si la zona cambiara de horario, los plazos se desplazarían una hora | México no aplica horario de verano desde 2022 |

## Requisitos antes de operar

Un canal de revisión humana para `casos_para_revision`, con responsable y tiempo máximo de atención; el bot en un equipo o servicio siempre encendido con reloj sincronizado; y la validación del pronóstico en vivo frente a la lluvia observada. No se probó con pérdida real de paquetes ni con varios procesos sostenidos en el tiempo.
