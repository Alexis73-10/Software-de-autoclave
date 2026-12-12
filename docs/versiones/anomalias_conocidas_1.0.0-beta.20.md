# Anomalías residuales conocidas — 1.0.0-beta.20

NTC-IEC 62304:2019 (IEC 62304:2006) §5.8.2 y §5.8.3. Fecha: 9-dic-2026. Base: etiqueta `v1.0.0-beta.20` (`ae6365f5`, sobre `4042e848`). Estado: **BORRADOR para la aprobación de Cristian Cubides.**

**Uso previsto de esta versión:** sin uso clínico. Equipo de pruebas de Especifika, en verificación de banco y validación del proceso. No se libera carga para uso clínico con esta versión.

**Alcance de esta lista:** las anomalías de los cambios de la beta (puertas PUE-06 a PUE-10, calibración forzada CAL-F, actualización ACT/ASI, táctiles TAC-01) y el estado de la suite. **Las anomalías AN-01 a AN-36 de `anomalias_conocidas_1.0.0-alpha.4.md` y lo abierto entre la alpha.4 y la beta.16 no se reevaluaron aquí** (pendiente A-06 de `docs/mis_plans/cierre_1_0_checklist.md`); hasta esa revisión siguen vigentes como estaban escritas.

Ninguna de estas anomalías anula las protecciones independientes del software: el enclavamiento mecánico de la puerta por presión (D-02), las válvulas de alivio mecánicas de cámara y chaqueta, y el paro de emergencia por hardware.

## Abiertas, con restricción de uso

| ID | Anomalía | Efecto | Mitigación / restricción para la beta | Destino |
|---|---|---|---|---|
| AN-B01 (SAF-B03, HAZ-CAL-F-03) | El ingeniero puede aplicar una calibración **forzada** con un ciclo en curso; la recarga es inmediata. | Una calibración errónea del Principal o de la presión de cámara cambia la referencia del control y de las fallas a mitad de ESTERILIZACION. | **No calibrar con un ciclo en curso.** Corrección en el PR 51 (unido a `dev` el 12-dic): 409 `CALIBRACION_FORZADA_EN_CICLO`. | Compilar una entrega con el PR 51; banco CALF-B2; antes del rc |
| AN-B02 (SAF-B05, HAZ-ASI-04) | Si la versión nueva construye el control pero no puede escribir `arranque_ok.json`, a los 10 min la tarea de actualización detiene Autoclave (sin mirar si hay ciclo) y restaura la base anterior. | Ciclo interrumpido y su registro perdido en la base (queda el respaldo JSONL). | **Tras una actualización silenciosa, no iniciar ciclos hasta ver la versión nueva en Información del sistema y `software_actualizado` = `aplicada` en la bitácora.** Corrección en el PR 51 (unido a `dev` el 12-dic): arranque detenido con `ARR_ACTUALIZACION` (opción a). | Compilar una entrega con el PR 51; banco ASI-B8; antes del rc |
| AN-B03 (SAF-B04, HAZ-CAL-F-04) | La calibración forzada no tiene tope en `pres_camara`, que decide la cámara segura junto con la temperatura. | Con la presión y la temperatura forzadas erróneamente a la vez, «abrir» quedaría habilitado con presión residual. | Una calibración forzada en un sensor de cámara se verifica contra patrón antes del siguiente ciclo. | Decisión de Cristian Cubides |
| AN-B04 (SAF-B02) | PUE-08 no detecta las dos puertas abiertas si un sensor de cerrada queda pegado en 1. | Falla no detectable con una entrada por posición. | Banco PUE-B3; mantenimiento de los finales de carrera. | Aceptar (residual) |
| AN-B05 (SAF-B01) | La reapertura automática tras un atrapamiento no exige las condiciones de apertura manual. | Puede dejar las dos puertas abiertas; PUE-08 avisa y bloquea el inicio. | Intencional: prioridad a liberar la mano atrapada. | Aceptar (residual) |
| AN-B06 (HAZ-TAC-01) | Durante 1–3 min tras el inicio de sesión el táctil puede estar cruzado o reiniciándose (la app arranca antes que la tarea). | Un toque puede caer en la pantalla equivocada en ese lapso. | Esperar a que la tarea termine antes de operar; banco TAC-B1/B2. | Banco |

## Abiertas, sin restricción de uso

| ID | Anomalía | Efecto | Destino |
|---|---|---|---|
| AN-B07 (SAF-B06) | «Reiniciar ahora» de la actualización no exige sesión. | Solo adelanta un reinicio que el ingeniero ya autorizó; el cierre vuelve a comprobar todo. | Aceptar |
| AN-B08 (ASI) | Hasta 10 min sin software tras el reinicio si la tarea de sistema no corre; la vuelta atrás no restaura programas ni configuración migrados por la versión nueva; el programa anterior queda en `{app}\.asi\anterior` hasta la siguiente actualización (`DECISIÓN SIN CONFIRMAR` del informe ASI). | Equipo sin supervisión con las salidas apagadas (MOD-08); configuración migrada que no vuelve. | Decisión de Cristian Cubides |
| AN-B09 (ASI) | La primera versión con ASI exige una instalación manual con el Setup en cada equipo (crea la tarea de sistema del paso 11). | Sin ella, la actualización silenciosa no se aplica. | Procedimiento de instalación |
| AN-B10 (ACT) | Firma Ed25519 propia, no Authenticode: Windows muestra «editor desconocido»; la clave privada vive en el PC de compilación. | Punto crítico de la cadena de confianza. | Custodia de la clave (SGC) |
| AN-B11 (PUE-10) | La válvula de inflado del empaque queda activa sin tope hasta confirmar la presión (decisión de Cristian Cubides). | Consumo de aire con fuga o empaque roto; PUE-10 bloquea el inicio. | Aceptado |

## Estado de la suite (verificación §5.8.1)

- Suite completa en la compilación de la beta.20: 14 192 pruebas (memoria del proyecto, entrega del 9-dic). Fallan desde la beta.18: `test_t12_v12_*` (3 casos de `ventana_referencia_en_cero`), `test_t28_a14_m3_brecha` (2 casos), `test_u10b_*` y `test_hor_b_*`; falla de orden conocida en `test_t19_s2` (también en la beta.17). La beta.20 se compiló con `--sin-suite`, aceptado por Cristian Cubides.
- Reverificado el 9-dic en Linux (revisión de la beta): los 5 casos de `t12_v12` y `t28_a14_m3` siguen fallando; `u10b`, `hor_b` y `t19_s2` no se reverificaron aquí. **Cada falla necesita su informe de problema (§9) con la evaluación de si afecta a la seguridad antes del rc.**
- Pruebas de los cambios de la beta: 476 pasan, 1 falla de entorno (`test_act_actualizacion.py::test_script_fijo_lee_todo_del_entorno`, ruta de Windows en Linux), 19 omitidas. Detalle en `docs/informes/cierre_beta/S_revision_seguridad.md` §1.

## No verificado

- Ejecución real de los scripts PowerShell de ASI y TAC-01 (solo pruebas estáticas): banco ASI-B1..B8, TAC-B1..B2.
- Toda prueba de banco del bloque BETA de la hoja de pruebas.
