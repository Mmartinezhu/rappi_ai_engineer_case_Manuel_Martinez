# Balance operativo en Monterrey

Sistema proactivo de balance entre pedidos y repartidores conectados para 14 zonas de Monterrey. Diagnostica cuándo y dónde se satura la operación, convierte el pronóstico de lluvia de Open-Meteo en alertas con un ajuste de pago concreto y entrega esas alertas al Operations Manager por Telegram, redactadas por un modelo de lenguaje y validadas contra las cifras del motor.

## Documentos del caso

| Entregable | Documento |
| --- | --- |
| Módulo 1: resumen de hallazgos P1 a P5 | `entregables/modulo1_resumen.md` |
| Módulo 2: elección de la API, umbral, anticipación, monto del pago y alertas repetidas | `entregables/modulo2_justificacion.md` |
| Módulo 3: modelo, prompt, mensaje, preguntas de arquitectura, bonus y limitaciones | `entregables/modulo3_agente_y_preguntas.md` |
| Registro de decisiones técnicas con alternativas | `decisiones.md` |
| Límites de la cola de entregas | `docs/limites_cola.md` |
| Plan de la presentación y respuestas preparadas | `presentacion.md` |

## Instalación

Se necesita Python 3.11 o superior. En PowerShell, desde la carpeta del repositorio:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest -q
```

Dependencias: openpyxl, numpy, matplotlib y shapely; pytest solo para las pruebas. Las consultas a Open-Meteo, Telegram y los modelos usan la biblioteca estándar. El libro `rappi_delivery_case_data.xlsx` no se incluye en el repositorio; se lee en modo de solo lectura desde la ruta que se indique.

## Variables de entorno

| Variable | Uso | Obligatoria |
| --- | --- | --- |
| BALANCE_XLSX_PATH | Ruta del libro de Excel | Sí, o el argumento `--xlsx` |
| TELEGRAM_BOT_TOKEN | Token del bot | Solo para enviar a Telegram |
| TELEGRAM_CHAT_ID | Chat o canal de destino | Solo para enviar a Telegram |
| ANTHROPIC_API_KEY | Clave de la API de Anthropic | Solo con `--proveedor anthropic` |
| METNO_USER_AGENT | Identificación de la aplicación ante MET Norway, el proveedor de respaldo (por ejemplo, nombre y URL del proyecto) | No; hay un valor por defecto |

```powershell
$env:BALANCE_XLSX_PATH = "C:/ruta/al/rappi_delivery_case_data.xlsx"
$env:TELEGRAM_BOT_TOKEN = "<token-del-bot>"
$env:TELEGRAM_CHAT_ID = "<id-del-chat>"
```

Las credenciales se leen del entorno, nunca se escriben en archivos ni aparecen en los mensajes de error. `.gitignore` excluye `.env`, `*.xlsx`, `*.sqlite`, `out/` y `.venv/`.

## Reproducción paso a paso

Todos los comandos se ejecutan desde la carpeta del repositorio con el entorno instalado.

### Módulo 1. Diagnóstico

```powershell
.\.venv\Scripts\python -m balance_mty.diagnostico --xlsx $env:BALANCE_XLSX_PATH
.\.venv\Scripts\python -m balance_mty.etapa2 --xlsx $env:BALANCE_XLSX_PATH
```

El primero audita el libro (hojas, correspondencia de zonas, unicidad de las 10.080 combinaciones de zona, fecha y hora, filas incompletas) y escribe `out/diagnostico.json`. El segundo responde P1 a P5 y escribe `resultados/resultados.json`, las figuras `resultados/fig*.png` y la página `resultados/pagina.html`.

### Módulo 2. Motor de alertas

```powershell
.\.venv\Scripts\python -m balance_mty.clima --xlsx $env:BALANCE_XLSX_PATH
.\.venv\Scripts\python -m balance_mty.etapa3 --xlsx $env:BALANCE_XLSX_PATH
.\.venv\Scripts\python -m balance_mty.patron --xlsx $env:BALANCE_XLSX_PATH
.\.venv\Scripts\python -m balance_mty.reglas_v2 --xlsx $env:BALANCE_XLSX_PATH
.\.venv\Scripts\python -m balance_mty.vivo_v2 --xlsx $env:BALANCE_XLSX_PATH
```

`clima` verifica los polígonos WKT, elige un punto interior por zona y descarga las series de Open-Meteo a `datos_clima/`. `etapa3` construye la tabla de reglas versionada y la evalúa con los días 24 a 30 de marzo. `patron` y `reglas_v2` miden la lluvia en hora pico según el refuerzo de pago y añaden la regla de lluvia con su pago objetivo. `vivo_v2` es el script del punto 2c: consulta el pronóstico actual de las 14 zonas e imprime cada alerta así:

```
Zona: Escobedo
Precipitación esperada: 0.0 mm/h a las 12:00, dentro de 2 h
Riesgo: ALTO (ratio proyectado ~2.00 según el histórico)
Acción recomendada: subir earnings de 54.10 a 67.95 MXN antes de las 10:30
Zonas secundarias a monitorear: Apodaca Centro, Cumbres Poniente, Mitras Centro, San Nicolás
```

Si Open-Meteo falla en una zona, se consulta MET Norway (api.met.no), sin clave y con la misma convención horaria; la incidencia queda registrada y la alerta indica la fuente. Si ambos fallan, la zona baja a una alerta solo por horario, sin pago objetivo y con revisión humana. Sin ningún pronóstico, el reloj se verifica con la cabecera Date de Telegram; si tampoco se puede verificar, el ciclo no registra ni envía nada. Las respuestas parciales, caducadas o con otra unidad u otro huso se rechazan y quedan registradas como incidencias.

### Módulo 3. Agente con Telegram

Configuración del bot: crear un bot con BotFather (`/newbot`) y copiar el token; escribirle un mensaje desde la cuenta de destino, o agregarlo al canal, y obtener el identificador del chat (por ejemplo con `@userinfobot`). Definir las dos variables de entorno en la terminal.

```powershell
.\.venv\Scripts\python -m balance_mty.entrega --xlsx $env:BALANCE_XLSX_PATH --modelo-local qwen2.5:3b --activar
.\.venv\Scripts\python -m balance_mty.bot --xlsx $env:BALANCE_XLSX_PATH --modelo-local qwen2.5:3b --activar
```

`entrega` ejecuta un ciclo completo: pronóstico, motor, redacción, validación, memoria y envío. `bot` repite ese ciclo cada 10 minutos, envía un resumen de registro cada hora y, a las 23:00 de Monterrey, el resumen diario con las alertas del día, el ratio proyectado y el resultado real cuando hay telemetría; sin telemetría del día ese resultado queda pendiente y el cierre se guarda en `out/bot/cierres/` para conciliarlo. Sin `--activar` nada sale a Telegram. Con `--ejemplo`, `entrega` construye una alerta de lluvia supuesta en la próxima hora pico para probar el envío a cualquier hora.

El modelo local requiere Ollama con `ollama pull qwen2.5:3b` (1,9 GB). Sin `--modelo-local` se usa la plantilla determinista, con el mismo contenido.

La reproducción histórica del 28 de marzo, con memoria, reintentos y cierre diario conciliado contra el libro, no contacta ningún servicio:

```powershell
.\.venv\Scripts\python -m balance_mty.etapa4 --r2 --xlsx $env:BALANCE_XLSX_PATH
```

Con `--con-modelo` la reproducción redacta con el modelo local, y con `--con-modelo --proveedor anthropic` con Claude Haiku 5.5; `--max-modelo` limita cuántos mensajes se redactan con el modelo.

## Cómo funciona el agente

El motor fija zona, nivel, montos, plazo y zonas secundarias. El modelo recibe solo esos datos y redacta el mensaje; un validador comprueba que el texto repita exactamente esas cifras y siga las oraciones permitidas. Si cambia un dato o la generación falla, se envía la plantilla. Ejemplo:

> Alerta crítica en Apodaca Centro: saturación probable a las 19:00. Pago sugerido de $68,95 a $84,12 MXN, sujeto a revisión humana antes de las 17:30. Vigilar: Escobedo, La Fe, MTY_Apodaca_Huinalá. Antecedente: 8 mar, 14 h, ratio 2,5.

Los niveles son baja, media, alta y crítica, con cortes escalados por la saturación habitual en seco de cada zona, también en vivo. En la regla de lluvia en hora pico el nivel depende de los milímetros pronosticados, y si coinciden las dos reglas se usa el mayor. La memoria en SQLite agrupa por zona y episodio con una ventana configurable de 3 horas: solo se envía la apertura y cada escalada. La entrega es de al menos una vez: un reintento tras un resultado incierto lleva la marca de posible reenvío y la misma referencia. Cada ciclo queda en `out/bot/registro.jsonl` para auditar qué se alertó, cuándo y por qué.

## Costos por uso

| Concepto | Volumen | Costo |
| --- | --- | --- |
| Open-Meteo | 14 consultas por ciclo; con un ciclo cada 10 minutos, unas 2.000 al día | Gratis para uso no comercial |
| MET Norway, respaldo | Solo las zonas en que Open-Meteo falla | Gratis, sin clave; pide un User-Agent identificable |
| Modelo local (Ollama, qwen2.5:3b) | Un mensaje por alerta nueva o escalada | Sin cargo por llamadas a una API |
| Claude Haiku 5.5, alternativa | Unos 200 a 267 tokens de entrada y 46 a 65 de salida por mensaje | Unos 0,00006 USD por alerta; en el mes del libro, entre 0,02 y 0,03 USD redactando solo nuevas y escaladas, y entre 0,06 y 0,09 USD redactando todas ($0,10 y $0,50 por millón de tokens de entrada y salida) |
| Telegram Bot API | Un mensaje por episodio nuevo o escalado, más los resúmenes | Sin costo |

El volumen mensual se calcula con `python -m balance_mty.costo_tokens` sobre las alertas del periodo del libro.

## Estructura

| Carpeta | Contenido |
| --- | --- |
| `src/balance_mty` | Un módulo por responsabilidad: lectura y auditoría del libro, análisis, geometría, clima, motor, evaluación, ejecución en vivo, agente, memoria, Telegram, bot y cierre diario |
| `resultados` | Salidas de cada paso: JSON, figuras y páginas HTML |
| `datos_clima` | Series de Open-Meteo e informe de geometría de las zonas |
| `entregables` | Respuestas a las preguntas de cada módulo |
| `docs` | Límites de la cola de entregas |
| `tests` | Pruebas automáticas, incluidas las de fallos de red, respuestas parciales y caducadas, reinicios y reintentos |
| `scripts` | Prueba de lectura en diez segundos del mensaje |

## Limitaciones

Un solo mes de datos y lluvia de ciudad, igual para las 14 zonas. La lluvia del libro no coincide con la de Open-Meteo para marzo de 2024, así que el canal en vivo debe validarse antes de operar. El pago objetivo de la regla de lluvia sale de tres episodios y se envía sujeto a revisión humana. Los 90 minutos para actuar son un supuesto. La semana de evaluación se consultó durante el diseño. Las relaciones con el pago son asociaciones; medir su efecto requiere un experimento con bloques horarios asignados al azar. Los polígonos de Carretera Nacional y Santiago están truncados en el libro.
