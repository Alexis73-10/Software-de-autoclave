# Planeación: marca de fallo o cancelación en la gráfica del ciclo (V1.1)

Estado: **DISEÑO APROBADO por Cristian Cubides (22-dic-2026), opción A en todas las gráficas. IMPLEMENTADO** el 30-dic en `dev-1.1`, con el hallazgo del §7 (la leyenda del PDF pasa de línea).
Fecha: 22-dic-2026. Prefijo de decisiones: MFG-NN. Número V11-NN por asignar al unir con las demás ramas de planeación de la 1.1.
Origen: pedido de Cristian (22-dic): al fallar o cancelar el ciclo, la gráfica no muestra en qué momento ocurrió.

## 1. Qué pasa hoy (dev, 1.0.0-beta.24)

- Tras el resultado, `CycleLogger._seguir_pantalla` sigue muestreando la curva hasta la entrega de la cámara (ENT-10). La despresurización y el enfriamiento posteriores se dibujan como si fueran parte del ciclo.
- `GraficaCiclo.qml` y `pdf_ciclo._grafica` solo dibujan divisores al **inicio** de cada fase. No hay divisor de fin.
- Efecto adicional: la última fase se extiende hasta el final de la curva y su ícono (o su nombre en el PDF) queda centrado sobre un tramo que ya no pertenece a ella.
- En el PDF, `consigna_esterilizacion` prolonga la consigna hasta el final de la curva si el ciclo falló en esterilización: la línea sigue después del corte.

## 2. Propuesta visual

- **MFG-01, línea:** vertical, continua y más gruesa que las de fase (que son grises y punteadas), en el instante del corte.
- **MFG-02, color:** el que ya usa el círculo de la fase cortada (FC-06): `Colores.alarmaAlta` para fallo y paro de emergencia, `Colores.advertencia` para cancelación.
- **MFG-03, etiqueta:** «Fallo · 21:07 min», «Cancelado · 21:07 min» o «Paro de emergencia · 21:07 min». Es el tiempo desde el inicio del ciclo, en el mismo formato del cursor. Va bajo los íconos de fase, a la derecha de la línea; si no cabe, a la izquierda. El texto evita depender solo del color. Textos nuevos en es y en.
- **MFG-04, zona posterior:** sombreado suave (10 %) del color de la marca, desde el corte hasta el final de la curva (opción A, aprobada; la B, sin sombreado, se descartó).
- **MFG-05, última fase:** su tramo termina en la marca, así que el ícono queda en su lugar.
- **MFG-06, alcance:** ciclo en curso (tarjeta y pantalla completa), detalle del ciclo en Historial, Último ciclo, Ciclos hoy y Reportes, y PDF del ciclo y consolidado. Los detalles y la captura del correo comparten `DetalleCiclo.qml`.
- **MFG-07, consigna del PDF:** termina en la marca.
- **MFG-08, zoom:** la marca y el sombreado se recortan a la ventana visible, como los divisores de fase.

Un ciclo COMPLETADO no cambia.

## 3. De dónde sale el instante

`lecturas_grafica.fase` ya guarda el `fase_ciclo` de cada muestra (~1 s) y `/graph` ya la publica. El corte es la primera muestra con un cierre no exitoso. **No cambian el backend, la base de datos ni el control.**

- Se implementa en `AcumuladorGrafica` (nuevo `terminacion()`), con `progreso_ciclo.tipo_terminacion`. Devuelve `{min, tipo}` o `None`.
- Error máximo esperado: el periodo de muestreo, cerca de 1 s.
- Funciona también con los ciclos ya guardados que tengan muestras posteriores al corte.
- Si no hay muestras posteriores (entrega inmediata, ciclos anteriores a ENT-10), se usa la última muestra, solo si el resultado guardado del ciclo es fallo, cancelado o emergencia.
- Fases antiguas retiradas (`PURGA`, `ESTABILIZACION`) no son cierres: el corte solo vale si ninguna muestra posterior vuelve a una fase normal.
- Sin dato fiable no se dibuja la marca. Un ciclo INTERRUMPIDO (corte de energía) tampoco la lleva: no hay muestra del instante del corte.

## 4. Archivos previstos

`ui_qml/domain/ciclo_en_curso.py`, `ui_qml/bridge/progreso_ciclo.py`, `ui_qml/bridge/ciclos_historial.py`, `ui_qml/bridge/resumen_sistema.py`, `ui_qml/bridge/acciones_ciclos.py`, `ui_qml/domain/consignas.py`, `Componentes/GraficaCiclo.qml`, `Componentes/DetalleCiclo.qml`, `Pantallas/PantallaCicloEnCurso.qml`, `MenuPrincipal.qml`, `Reportes.qml`, `Exportacion/CapturaDetalleCiclo.qml`, `ui_qml/exportacion/pdf_ciclo.py`, `i18n/es.json` y `en.json`.

## 5. Riesgo e impacto

- Solo presentación: no toca control, fases, alarmas ni salidas.
- Reduce la mala lectura de la evidencia (tomar la despresurización tras un fallo por exposición o descompresión normal).
- Riesgo que introduce: una marca en el minuto equivocado. Mitigación: sale de la muestra registrada, no de un cálculo de la interfaz, y se prueba contra `ciclo_fases.fin_s`.

## 6. Pruebas

- Dominio: fallo, cancelación, emergencia, completado, sin muestras posteriores, fases antiguas, lectura incremental y cambio de ciclo.
- La marca coincide con `ciclo_fases.fin_s` de la última fase, con tolerancia de 2 s.
- QML: marca con y sin zoom, corte al inicio y al final del eje (la etiqueta no se sale ni se recorta), claro y oscuro, vertical y horizontal, es y en.
- PDF: marca, consigna recortada y PDF de un ciclo completado idéntico al actual.

## 7. Hallazgo aparte

En el PDF del mockup, con las dos consignas, la leyenda se sale por la derecha («Consigna…» queda cortada). `_leyenda` no pasa de línea. Es anterior a este cambio; se propone corregirlo en la misma entrega.

## 8. Mockups

En `/mnt/project-files/marca_fin_grafica/`: `1_flujo_cancelacion.png`, `2_fallo_hoy_y_opciones.png`, `3_reportes_y_pdf.png`, `4_oscuro_y_horizontal.png`. Son capturas de las pantallas reales con un prototipo desechable y datos de ejemplo.

## 9. Decisiones de Cristian Cubides (22-dic-2026)

- **P-01:** opción A: línea, etiqueta y zona posterior sombreada.
- **P-02:** la marca va en todas las gráficas: ciclo en curso, Historial, Último ciclo, Ciclos hoy, Reportes y PDF.
