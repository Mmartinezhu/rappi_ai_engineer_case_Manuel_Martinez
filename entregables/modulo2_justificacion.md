# Módulo 2. Justificación de umbrales y reglas del motor

El motor combina dos reglas versionadas en `resultados/reglas_v2/reglas_v2.json`, cada una con su origen, muestra y alternativa si faltan datos. Se ajustaron con los días 1 a 23 de marzo y se evaluaron con los días 24 a 30. Ejecución en vivo: `python -m balance_mty.vivo_v2 --xlsx RUTA`.

## API de clima

Open-Meteo: no requiere clave, devuelve precipitación horaria en mm (la unidad de PRECIPITATION_MM) en el huso de Monterrey, y ofrece pronóstico, pronóstico histórico y archivo con la misma respuesta, lo que permitió contrastar marzo de 2024. Es gratuita para uso no comercial; un ciclo hace 14 consultas. WeatherAPI y OpenWeatherMap exigen registro y clave sin aportar un dato que el caso necesite. Cada zona se consulta en un punto interior de su polígono WKT, verificado con punto en polígono, y el cliente rechaza respuestas con otra unidad u otro huso. Si Open-Meteo falla en una zona, se consulta MET Norway, también sin clave y con cobertura mundial; si ambos fallan, la zona recibe la alerta por horario con revisión humana.

## Umbral de precipitación

Se alerta con 0,5 mm/h o más pronosticados en hora pico (12 a 14 y 19 a 21 h) sin refuerzo de pago vigente:

| Lluvia en hora pico, sin refuerzo | Horas-zona | Saturadas | Ratio medio |
| --- | --- | --- | --- |
| Seco | 1.459 | 24 % | 1,54 |
| Menos de 0,5 mm | 42 | 33 % | 1,68 |
| De 0,5 a 2,5 mm | 42 | 95 % | 2,72 |
| De 2,5 a 7,6 mm | 60 | 88 % | 2,38 |
| Más de 7,6 mm | 42 | 98 % | 2,83 |

El umbral en mm es el mismo para todas las zonas porque las 14 comparten las mismas 44 horas de lluvia y no hay variación para estimar uno propio. Lo que cambia por zona es el nivel del riesgo histórico, con cortes escalados por la saturación habitual en seco de cada zona. Una segunda regla cubre la saturación en seco (68 % del total): probabilidad por zona, bloque horario y lluvia, con umbral 0,10 elegido por validación cruzada.

## Anticipación

En 55 de 73 episodios la saturación empezó en la misma hora que la lluvia: reaccionar al observarla llega tarde. Con 90 minutos supuestos para atraer repartidores, el pronóstico a 1 h llega siempre tarde, a 2 h sirve si se decide antes del minuto 30 y a 3 h siempre deja margen. El motor usa 2 y 3 h y descarta la alerta sin margen. La precisión del pronóstico a esos horizontes se mide guardando cada pronóstico fechado y contrastándolo con lo observado.

## Cuánto subir el pago

Pago objetivo: 1,22 veces la referencia seca de la misma zona y hora, el refuerzo mediano de los tres episodios de lluvia con refuerzo (0 % a 7 % de horas saturadas, frente a 50 % a 100 % sin refuerzo). Por ejemplo, Apodaca Centro a las 19 h pasa de 68,95 a 84,12 MXN, y el ratio proyectado de 2,42 a 1,36. Con solo tres episodios de soporte, el monto se envía sujeto a revisión humana. En seco, el objetivo es la mediana del pago en horas comparables no saturadas, con tope en el percentil 95 de la zona.

## Alertas repetidas

Una memoria persistente agrupa por zona las alertas de un mismo episodio en una ventana configurable de 3 horas. Solo se envía la apertura y cada escalada de nivel. El 28 de marzo, 87 alertas se convirtieron en 27 mensajes.

## Evaluación

En la semana reservada (170 horas-zona saturadas), el motor acertó el 39 % de sus alertas y cubrió el 83 % de los eventos, frente a 30 % y 69 % de una regla horaria simple. Esa semana se consultó durante el diseño: es una comprobación de consistencia, y el rendimiento futuro necesita datos nuevos.
