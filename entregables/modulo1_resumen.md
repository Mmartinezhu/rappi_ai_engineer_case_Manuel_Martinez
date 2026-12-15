# Módulo 1. Resumen de hallazgos

Datos: 14 zonas, 30 días de marzo de 2024, 10.080 horas-zona. Ratio = pedidos / repartidores conectados; saturación por encima de 1,8. Reproducción: `python -m balance_mty.etapa2`, que genera `resultados/resultados.json`, las figuras y `resultados/pagina.html`.

| Pregunta | Hallazgo | Impacto y control |
| --- | --- | --- |
| P1. Horas y zonas críticas | 513 horas-zona saturadas (5,1 %). El 97 % cae de 12 a 14 h, donde se satura entre el 24,5 % y el 27,9 % de las horas-zona, y de 19 a 21 h, entre el 12,1 % y el 16,2 %. Más afectadas: San Nicolás y Santiago (45 horas cada una), MTY_Guadalupe (44) y Carretera Nacional (43) | 13.657 de 95.158 pedidos (14,4 %) entraron en horas saturadas; son pedidos expuestos, no pérdidas comprobadas. Figura 1 |
| P2. Variable externa | La precipitación. Con lluvia la saturación pasa de 7,4 % a 26,8 % (+19,4 puntos, intervalo 2,4 a 33,9) y el ratio de 1,15 a 1,49 | Comparación con horas secas de la misma zona, hora y día de la semana. Mecanismo: pedidos +19 % y conectados −8 %; la demanda explica el 68 % del cambio, el 42 % en lluvia ligera y el 99 % en fuerte. Figura 2 |
| P3. Zonas vulnerables | Con la misma lluvia, Santiago sube 37 puntos, Carretera Nacional 35 y San Nicolás 11 | Los pedidos suben entre 15 % y 21 % en todas las zonas; la diferencia está en la oferta: los conectados caen al 72 % en Santiago, 79 % en Carretera Nacional y 96 % en San Nicolás. Acceso por carretera y relieve como explicación, en hipótesis. Figura 3 |
| P4. Calibración del pago | De 118 horas-zona con pago al menos 15 % sobre la referencia y sobreoferta, 116 caen el 22 de marzo (15 a 17 h), 3 de marzo (8 a 10 h), 7 de marzo (15 a 16 h) y 14 de marzo (9 a 11 h) | Unos 23.100 MXN sobre la referencia en horas de poca demanda, mientras cuatro episodios de lluvia en hora pico no tuvieron refuerzo. Figura 4 |
| P5. Pago y saturación | No es simple. 10 MXN más se asocian con 2,7 puntos menos de saturación sin controles y 11,7 con controles de lluvia, zona y hora (intervalo 8,5 a 15,4) | En hora pico con al menos 0,5 mm y sin refuerzo se satura entre el 88 % y el 98 %; con refuerzo, entre el 2 % y el 4 %. No hay evidencia de que el pago responda a la saturación de la hora anterior. Asociación, sin causalidad demostrada. Figura 5 |

## Impacto en la operación

La saturación se concentra en seis horas del día. La lluvia la multiplica por más de tres y golpea más a las zonas periféricas porque allí se desconectan los repartidores. El 68 % de las horas saturadas ocurre en seco, así que un sistema basado solo en clima dejaría fuera dos de cada tres. El incentivo estuvo en horas sin demanda mientras la lluvia en hora pico quedaba sin refuerzo: reubicar ese gasto ayuda, aunque no alcanza para cubrir los episodios de lluvia sin refuerzo.

## Límites

Un solo mes de datos y lluvia de ciudad, igual para las 14 zonas. Las relaciones con el pago son asociaciones; medir su efecto requiere asignar refuerzos por bloques horarios al azar.
