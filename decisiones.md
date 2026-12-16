# Registro de decisiones

Cada decisión lista las alternativas consideradas, la elegida y su motivo.

## D1. Cómo medir la lluvia

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Cualquier precipitación mayor que 0 mm | Máximo de horas lluviosas; simple | Mezcla llovizna con tormenta y diluye el efecto |
| B. Mayor o igual que 0,5 mm por hora | Filtra llovizna | Umbral arbitrario y menos poder estadístico |
| C. Categorías: seco, ligera, moderada, fuerte | Muestra la relación dosis-respuesta | Celdas con pocos eventos en 30 días |

Decisión: C, con los cortes horarios de la AMS: ligera menos de 2,5 mm, moderada de 2,5 a 7,6 mm y fuerte más de 7,6 mm. La categoría fuerte tiene poco soporte, así que cada cifra se reporta con su soporte e intervalo.

## D2. Sensibilidad por zona

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Diferencia de proporción de horas saturadas, lluvia frente a seco comparable, con intervalo por día | Transparente y verificable a mano | No ajusta todos los confusores a la vez |
| B. Regresión logística con efectos fijos de zona, hora y día | Control simultáneo de confusores | Más difícil de auditar; riesgo de sobreajuste con 30 días |
| C. Modelo jerárquico con contracción | Estabiliza zonas con pocos eventos | Complejo de explicar y mantener |

Decisión: A, con una regla explícita de soporte mínimo que agrupa las zonas con pocos eventos.

## D3. Referencia para calibrar el pago

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Mediana del pago en horas secas por zona, hora y tipo de día | Robusta a picos; no mezcla el pago de lluvia | Retrospectiva; pocas observaciones por celda |
| B. Mismo día de la semana anterior | Comparable en calendario | Una sola observación; muy ruidosa |
| C. Mediana de la zona en todo el mes | Mucho soporte | Ignora la hora y marca picos normales |

Decisión: A. Si la celda tiene menos de 3 observaciones secas se usa la mediana de zona y hora; en el libro las 672 celdas tienen al menos 8.

## D4. Reserva cronológica para evaluar el motor

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Últimos 7 días | Cubre una semana completa | Deja 23 días para ajustar |
| B. Últimos 5 días | Más datos para ajustar | No cubre todos los días de la semana |
| C. Origen móvil con varias ventanas | Estima la variabilidad | Muy pocos eventos por ventana |

Decisión: A, días 24 a 30 de marzo.

## D5. Fuente de precipitación de Open-Meteo

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Pronóstico histórico | Conserva el pronóstico emitido | Cobertura histórica limitada |
| B. Archivo (reanálisis) | Cobertura larga y estable | Es observación, no pronóstico |
| C. Ambas | Distingue simulación con clima conocido de anticipación real | Más consultas y más código |

Decisión: C para contrastar marzo de 2024; en vivo se usa el pronóstico.

## D6. Punto de consulta de cada zona

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Punto interior garantizado dentro del polígono | Cumple la pertenencia | Requiere shapely |
| B. Centro de ZONE_INFO | Ya está en el libro | Puede caer fuera del polígono |
| C. Varios puntos por zona | Captura variación interna | Multiplica las consultas |

Decisión: A, con registro de límites compartidos, solapamientos y celdas compartidas de la malla del proveedor.

## D7. Redacción del mensaje

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Modelo por API de pago con validador y plantilla de respaldo | Buena redacción en español | Requiere clave y tiene costo por mensaje |
| B. Solo plantilla determinista | Sin costo ni riesgo de alucinación | Sin redacción por modelo |
| C. Modelo local con validador y plantilla de respaldo | Sin cargo por llamadas a una API; los datos no salen del equipo | Requiere instalar Ollama y el modelo |

Decisión: C con `qwen2.5:3b`. Como el motor fija las cifras y el validador las comprueba, un modelo pequeño basta. Claude Haiku 5.5 queda como alternativa, a unos 0,00006 USD por alerta.

## D8. Memoria persistente

| Opción | Pros | Contras |
| --- | --- | --- |
| A. SQLite | Transaccional, sobrevive a reinicios, sin servidor | Esquema que mantener |
| B. Archivos JSON | Simple | Riesgo de corrupción; sin consultas |
| C. Redis | Rápido y con expiración | Un servicio más para 14 zonas |

Decisión: A.

## D9. Programación del resumen diario

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Programador de tareas del sistema | Sin dependencias | Depende de la zona horaria del equipo |
| B. Dentro del bot continuo | Usa la memoria y el canal del bot; hora de Monterrey explícita | Solo corre mientras el bot está activo |
| C. Tarea en la nube | Corre sin un equipo encendido | Despliegue y credenciales fuera del equipo |

Decisión: B, a las 23:00 de Monterrey, cuando ya cerró la mayoría de los restaurantes. Un archivo de marca evita repetir el resumen tras un reinicio.

## D10. Mejoras adicionales

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Implementar las de bajo costo y dejar la experimental como propuesta | Refuerza el flujo en vivo | Una mejora sin código |
| B. Implementar todas | Máxima cobertura | Los incentivos aleatorizados no se pueden probar sin operación real |
| C. Solo propuesta escrita | Menor esfuerzo | Sin evidencia de ejecución |

Decisión: A. Están implementadas el registro de la confirmación del operador y la vigilancia de zonas vecinas, y la revisión del pronóstico antes del desembolso existe como función probada sin conectar al ciclo en vivo; los incentivos por bloques horarios aleatorizados quedan como propuesta.

## D11. Formato de las visualizaciones

| Opción | Pros | Contras |
| --- | --- | --- |
| A. PNG con matplotlib dentro de una página HTML | Reproducible; igual en cualquier proyector | Sin interacción |
| B. HTML interactivo | Permite explorar | Más dependencias |

Decisión: A.

## D12. Lluvia del libro frente a Open-Meteo

La lluvia del libro no coincide con la que Open-Meteo reporta para marzo de 2024 en los puntos de las zonas: la correlación horaria va de −0,04 a 0,01 y ningún desfase de hasta 96 horas la explica.

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Calibrar con la lluvia del libro y usar Open-Meteo en vivo, con la advertencia visible | Respeta la relación observada en los datos | Supone que ambas lluvias miden lo mismo |
| B. Aclarar el origen de la columna antes de usar el canal en vivo | Elimina la incertidumbre | Depende de una respuesta externa |
| C. Calibrar con la lluvia de Open-Meteo | Canal coherente | La saturación del libro no responde a esa lluvia |
| D. Usar solo el aviso por horario | No afirma nada sin validar | Pierde la parte meteorológica |

Decisión: A. Antes de operar hay que comprobar que la lluvia que alimenta al motor mide lo mismo que la pronosticada.

## D13. Polígonos truncados de Carretera Nacional y Santiago

Ambos WKT están cortados en 32.767 caracteres, el límite de una celda de Excel.

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Cerrarlos de forma explícita, marcarlos aproximados y consultar el centro de ZONE_INFO | Sin reasignaciones silenciosas | Pertenencia no verificable |
| B. Pedir la geometría completa | Resuelve el problema | Depende de la fuente |
| C. Excluir ambas zonas | Sin geometría dudosa | Son las más sensibles a la lluvia |

Decisión: A.

## D14. Umbral de emisión y tiempo para actuar

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Umbral por F1 en validación cruzada y 90 minutos para actuar | Neutral y reproducible | No refleja costos reales |
| B. Priorizar precisión | Menos fatiga | Menos cobertura |
| C. Priorizar cobertura | Menos eventos omitidos | Más falsas alarmas |

Decisión: A. Ambos parámetros deben ajustarse con el costo real de una falsa alarma frente a una omisión y con el tiempo real de reacción.

## D15. Niveles por zona

Los cuatro niveles del riesgo histórico se escalan con la saturación habitual de cada zona en seco, en vivo y en la reproducción. La regla de lluvia en hora pico fija su nivel por milímetros y, si coinciden, se usa el mayor.

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Emisión con umbral global y nivel ajustado por zona | No cambia la evaluación del motor | Una alerta emitida puede tener un nivel menor en su zona |
| B. Umbral de emisión por zona | Coherencia entre emisión y nivel | Exige reevaluar con fechas ya usadas en el diseño |
| C. Niveles globales | Más simple | Sin diferenciación por sensibilidad |

Decisión: A.

## D16. Libertad del modelo al redactar

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Oraciones permitidas con los datos del motor | Ninguna cifra, negación o zona ajena puede pasar | El modelo aporta poco estilo |
| B. Texto libre con validador flexible | Mensajes más naturales | Cada prueba encontró nuevas formas de alterar el sentido |
| C. Solo plantilla | Sin riesgo | Sin redacción por modelo |

Decisión: A. Con `qwen2.5:3b`, 3 de 5 textos pasaron la validación y el resto se envió con la plantilla.

## D17. Garantía de entrega

Si Telegram acepta un mensaje y el proceso cae antes de registrar el resultado, un reintento puede duplicarlo.

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Al menos una vez | No pierde una alerta por un resultado incierto | Puede duplicar tras una caída |
| B. Como máximo una vez | Nunca duplica | Puede perder la alerta |
| C. Idempotencia consultando el chat | Sin duplicados ni pérdidas | Telegram no permite al bot leer lo que envió |

Decisión: A. El reintento lleva el aviso de posible reenvío y la misma referencia, y el pago objetivo es absoluto. Los límites están en `docs/limites_cola.md`.

## D18. Uso del patrón de lluvia, hora pico y pago

La lluvia en hora pico satura casi todas las horas-zona cuando el pago no se refuerza y casi ninguna con refuerzo de al menos 12,5 %.

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Solo como hallazgo | Sin cambios en el motor | El motor no supera a la regla horaria |
| B. Segunda regla en una versión nueva de la tabla | Mejora medida y la versión anterior sigue comparable | Soporte de 7 episodios |
| C. Sustituir el motor | Más simple | Pierde la saturación en seco, el 51 % de los eventos de la semana de evaluación |

Decisión: B, en `reglas_v2.py`. El pago objetivo se envía sujeto a revisión humana por su soporte débil.

## D19. Texto del nivel y orden del mensaje

El nivel se escribe baja, media, alta o crítica, en concordancia con "alerta" y con los nombres que pide el caso. El orden del mensaje es alerta, pago con hora límite, zonas a vigilar y antecedente al final, porque el operador necesita primero qué hacer y para cuándo; el antecedente sirve para comparar después.

## D20. Respaldo del pronóstico

| Opción | Pros | Contras |
| --- | --- | --- |
| A. Segundo proveedor sin clave (MET Norway) | La regla de lluvia sigue activa si cae Open-Meteo | Otro formato que validar; pide un User-Agent identificable |
| B. Solo alertas por horario si cae Open-Meteo | Simple; el bot no queda sin avisos | Sin lluvia mientras dure la caída |
| C. Segundo proveedor con clave (WeatherAPI) | Pronóstico horario de 3 días | Registro y otra credencial |

Decisión: A y B. Open-Meteo es el principal; si falla en una zona se consulta MET Norway, convertido a la misma convención (lluvia de la hora anterior, hora de Monterrey); si ambos fallan, la zona recibe la alerta por horario. Si ningún proveedor responde, el reloj de los plazos se verifica con Telegram.
