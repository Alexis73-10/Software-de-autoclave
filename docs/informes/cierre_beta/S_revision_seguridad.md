# Revisión de seguridad de los cambios de la beta (PUE, CAL-F, ACT/ASI, TAC)

NTC-IEC 62304:2019 (IEC 62304:2006), Clase C: §7.1–7.4 (análisis de riesgo del software y verificación de las medidas), §8.2 (cambios). ISO 14971 §5–§7 (análisis, evaluación y control del riesgo).

- **Fecha:** 9-dic-2026.
- **Base revisada:** `dev` en `ae6365f5` (`chore(ver): 1.0.0-beta.20`, sobre `4042e848`).
- **Revisor:** Claude (revisión independiente del autor de los cambios, que fue otra sesión). Es una revisión de código y documentos; **no sustituye** la aprobación de Cristian Cubides ni la prueba de banco.
- **Alcance:** las cinco secciones del registro de riesgos que estaban en BORRADOR sin revisión ni banco:
  1. Avisos y alarmas de puerta y cierre desde ERROR (PUE-06 a PUE-10, empaque), commits `1397209a`, `22b2e3be`, `b324ff3e`.
  2. Calibración forzada por el ingeniero y sensor del progreso de fase (CAL-F), commits `3d3b5bb8`, `e0443179`, `f295de74`.
  3. Actualización desde USB con el Setup (ACT) y actualización silenciosa con paquete firmado (ASI), commits `0eb97399`, `3bbe33bd`, `47c2660e`.
  4. Táctiles fijados en cada inicio de sesión (TAC-01), commit `c54bcf7a`.
- **Fuera de alcance:** LAB y COR (no afectan control ni seguridad de la cámara; siguen en BORRADOR, ver la lista de liberación), CMP (tiene su revisión propia).

## 1. Evidencia ejecutada

Entorno: Linux, Python 3.13, dependencias de `requirements.lock.txt` (sin `pywin32`), `QT_QPA_PLATFORM=offscreen`. No se accionó hardware.

| Conjunto | Resultado |
|---|---|
| `test_puerta_avisos_y_cierre_desde_error.py`, `test_alarmas_catalogo.py`, `test_servicio_puertas.py` | pasan |
| `test_s3_calibracion_plausibilidad.py`, `test_t30_02_progreso_fase.py` | pasan |
| `test_asi_paquete.py`, `test_asi_backend.py`, `test_asi_tarea_sistema.py`, `test_asi_ui.py` | pasan |
| `test_act_actualizacion.py`, `test_act_setup_ciclo.py` | pasan salvo `test_script_fijo_lee_todo_del_entorno`: compara una ruta de Windows con `\` y en Linux sale con `/`. Falla del entorno, no del producto; en Windows debe pasar. |
| `test_tac01_fijar_tactiles.py` | pasa (pruebas estáticas del PowerShell) |
| Total | 476 pasan, 1 falla de entorno, 19 omitidas |

**No verificado:** los scripts PowerShell (`aplicar_actualizacion.ps1`, paso 11, TAC-01) solo tienen pruebas estáticas; su ejecución real es de banco. La suite completa (≈14 200 pruebas) no se corrió aquí (ver `docs/versiones/anomalias_conocidas_1.0.0-beta.20.md`).

## 2. Puerta de entrada por cambio (§7.4, §8.2)

| Pregunta | PUE-06..10 | CAL-F | ACT / ASI | TAC-01 |
|---|---|---|---|---|
| ¿Función de seguridad? | Sí: puertas | Sí: calibración de sensores de control | Sí: reemplaza el programa de control | Indirecta: toque en la pantalla equivocada |
| ¿Solicitud de cambio aprobada (8.2.1)? | Pedido de Cristian del 8 y 9-dic en el chat; **sin registro formal** | Pedido del 9-dic; sin registro formal | Pedido del 8-dic y planeación; sin registro formal | Pedido del 8-dic; sin registro formal |
| ¿Causas nuevas de situación peligrosa? | Sí: cierre desde ERROR, reapertura automática, inflado sin tope | Sí: calibración sin límite de plausibilidad (SAF-B03, SAF-B04) | Sí: programa cambiado por una tarea SYSTEM; vuelta atrás que detiene el proceso (SAF-B05) | Sí: táctil deshabilitado si la tarea se corta |
| ¿Interfiere con una medida existente? | Corte por atrapamiento y `_can_close_physical` se conservan (verificado) | Debilita la plausibilidad S3a, que era una medida de HAZ-SEN | Conserva las de ACT; la vuelta atrás no mira el estado del ciclo | No |
| Requisitos / diseño a actualizar | REQ-140..144 (nuevos) | REQ-145, REQ-146 | REQ-147..150 | REQ-151 |
| Verificación a repetir | Banco PUE-B1..B6 | Banco CALF-B1..B3 | Banco ACT-B1..B9, ASI-B1..B8 | Banco TAC-B1..B2 |
| ¿SOUP? | No | No | No (Ed25519 con `cryptography`, ya en la lista) | No |

## 3. Hallazgos

Severidad según `references/formato-hallazgos.md` del auditor: Crítica, Alta, Media, Baja.

### SAF-B01 — Reapertura desde ATRAPADA sin las condiciones de apertura (Baja, preexistente)

- **Evidencia:** `src/autoclave/devices/puertas/advanced_door.py`, `_from_atrapada` (líneas 576–588 en `ae6365f5`): pasa a ABRIENDO sin `_se_puede_reabrir()`; PUE-09 (`_from_cerrando`, tiempo agotado) sí lo exige.
- **Análisis:** ATRAPADA solo se alcanza desde CERRANDO, y cerrar exige la cámara en banda atmosférica (`ServicioPuertas._can_close_physical`). La reapertura protege la mano atrapada; el daño que evita (aplastamiento) es mayor que el que puede causar (dos puertas abiertas, que PUE-08 avisa). Con el cierre desde ERROR (PUE-ERR-01) la secuencia «cerrar la puerta 1 en ERROR con la puerta 2 abierta → atrapamiento → reapertura» deja las dos abiertas.
- **Recomendación:** dejarlo así y documentarlo (HAZ-PUE-ERR-06). No requiere código.

### SAF-B02 — PUE-08 no detecta las dos puertas abiertas con un sensor de cerrada pegado en 1 (Baja)

- **Evidencia:** `ser_puertas.py`, `_vigilar_dos_abiertas`: decide solo por `puerta_N_cerrada`.
- **Análisis:** falla no detectable por software con una sola entrada por posición. La puerta con el sensor pegado se ve CERRADO (si el empaque tiene presión) o ERROR «ambos» (si además lee abierta).
- **Recomendación:** documentarlo como residual de HAZ-PUE-ERR-03; banco PUE-B3 con un sensor puenteado.

### SAF-B03 — Calibración forzada durante un ciclo (Alta)

- **Evidencia:** `src/autoclave/backend/rutas/io.py`, `update_calibration`: `guard_estado(DISTINTO_DE_CICLO, …, excepcion_ingeniero=True)` deja calibrar al ingeniero en CICLO (§5.8 de la tanda 2026-10-14), y desde CAL-F con `permitir_forzar=True` también fuera de los límites de plausibilidad. La recarga es inmediata (`context.units.reload_calibration`).
- **Análisis:** un error de patrón o de dedo en el Principal o en `pres_camara` durante ESTERILIZACION cambia en el mismo tick la referencia del control y de las fallas (temperatura baja, coherencia T–P de C-03). Antes de CAL-F la corrección quedaba acotada (cámara: 10 °C / 50 kPa); ahora no hay tope salvo los rangos de lectura viva. Resultado posible: ciclo COMPLETADO sin haber alcanzado la condición de esterilización (carga no estéril liberada).
- **Recomendación:** rechazar el nivel «forzado» en CICLO (409 propio) y dejar en CICLO solo lo que hoy pasa sin forzar. Es un cambio de 3–5 líneas en `io.py` y una prueba. **Requiere decisión de Cristian** (se presentó en el hilo).

### SAF-B04 — Calibración forzada de presión de cámara y cámara segura (Media)

- **Evidencia:** `core/runtime/camara_segura.evaluar` usa `pres_camara` y la temperatura de seguridad; ambas pasan por la calibración de usuario. `CALIBRACION_PLAUSIBLE_CANAL[("pressure", "pres_camara")]["correccion_max"] = 50` deja de ser tope para el ingeniero.
- **Análisis:** un desplazamiento forzado de presión (p. ej. −80 kPa) hace ver una cámara presurizada como atmosférica: habilita «abrir» en la puerta y retira «NO ABRIR» por presión. La temperatura sigue siendo una condición independiente (una cámara con vapor a presión está por encima de `temp_max_apertura`), así que el peligro exige **dos** calibraciones forzadas erróneas, o aire a presión con la cámara fría. Las barreras físicas (enclavamiento mecánico por presión, D-02; válvulas de alivio) no dependen del software.
- **Recomendación:** no permitir el forzado en los sensores que deciden la cámara segura (`pres_camara` y la sonda de temperatura de seguridad), o pedir que la lectura forzada sea coherente con la otra magnitud (Tsat(P) contra T, como C-03) antes de aplicarla. **Decisión de Cristian.** Mientras tanto: residual MEDIO aceptado solo para el equipo de pruebas.

### SAF-B05 — La vuelta atrás de ASI puede detener Autoclave con un ciclo en curso y borrar su registro (Alta, probabilidad baja)

- **Evidencia:**
  - `backend/arranque/secuencia.py`, `ejecutar_arranque`: `construir_control` → `al_operable()` → `_marcar_arranque_ok(context)`; la marca se escribe **después** de que el control queda operable.
  - `backend/context.py`, `marcar_arranque_actualizacion_ok` y `core/runtime/paquete_actualizacion.marcar_arranque_ok`: un error de escritura se traga dos veces («Nunca lanza»).
  - `tools/estacion/aplicar_actualizacion.ps1`, `Wait-Confirmacion` → `Invoke-VueltaAtras` → `Stop-Autoclave 5` (`Stop-Process -Force`) y `Restore-Bd`, sin consultar el estado de la máquina.
- **Secuencia:** la versión nueva construye el control, pero `arranque_ok.json` no se escribe (disco lleno, ACL, antivirus); el operador inicia un ciclo dentro de los 10 min; a los 600 s la tarea SYSTEM mata el proceso y restaura la base anterior.
- **Daño:** ciclo interrumpido sin software (las salidas se apagan solas por MOD-08 en ≤ 1,5 s, pero sin «NO ABRIR» hasta que la versión anterior arranque, en estado seguro S9) y **pérdida del registro del ciclo** en la base (trazabilidad de la carga). El texto de HAZ-ASI-02 («sin ciclos, porque sin la marca el backend no llegó a construir el control») no se cumple en esta secuencia.
- **Recomendación (una de dos, decisión de Cristian):** (a) si hay una actualización en verificación y la marca no se pudo escribir, el arranque falla con un código propio y el control no se libera (sin ciclos posibles, la vuelta atrás es inocua); o (b) `Invoke-VueltaAtras` por `sin_arranque` consulta `GET /status` en 127.0.0.1 y no detiene el proceso en CICLO (espera al fin del ciclo). Se recomienda (a): falla cerrada y sin dependencia de la red local.

### SAF-B06 — «Reiniciar ahora» sin sesión (Baja)

- **Evidencia:** `backend/rutas/actualizacion.py`, `post_reiniciar_ahora` no exige rol.
- **Análisis:** solo adelanta un reinicio que el ingeniero ya autorizó con contraseña, y el cierre vuelve a comprobar todo bajo `_sm_lock`. El backend escucha en 127.0.0.1.
- **Recomendación:** aceptar; dejarlo escrito en HAZ-ASI-03.

### SAF-B07 — Solicitudes de cambio sin registro formal (Media, documental)

- **Evidencia:** los cuatro cambios nacen de pedidos en el chat del proyecto; no hay `CR-xxx` ni análisis de impacto previo a la implementación (§8.2.1, §7.4.1).
- **Recomendación:** este documento y la tabla de la §2 hacen de análisis de impacto **posterior**; la aprobación de Cristian de las entradas del registro cierra el ciclo. Para la 1.0: plantilla de solicitud de cambio (PRO-03).

### SAF-B08 — Verificador Ed25519 propio: referencia a una prueba que no existe (Baja, documental)

- **Evidencia:** `src/autoclave/core/runtime/ed25519_verificar.py` (cabecera) cita `tests/test_act_firma.py`, que no existe; los vectores del RFC 8032 §7.1 están en `tests/test_act_actualizacion.py` (línea 741 en `ae6365f5`).
- **Análisis:** el verificador es código propio de Clase C (no SOUP) del que depende HAZ-ACT-01 y HAZ-ASI-01. La prueba existe; solo el comentario está desactualizado. Solo se usa con datos públicos, así que no ser de tiempo constante no es un problema.
- **Recomendación:** corregir el comentario en el próximo cambio de código y añadir los vectores 2 y 3 del RFC y un caso de firma alterada en un bit.

## 4. Verificación de los controles declarados en el registro

| Entrada | Control declarado | ¿Se encontró en el código? |
|---|---|---|
| HAZ-PUE-ERR-01 | Cierre desde ERROR conserva atrapamiento, `_can_close_physical` y tope | Sí: `cmd_cerrar` (`_CERRAR_DESDE`), `_from_cerrando` (atrapamiento antes que el cierre), `request_close` → `_can_close_physical` (paro, presión de cámara con lectura ≤ atm + rango, empaque). La pantalla ofrece «Cerrar» en ERROR (`ui_bridge._PUERTA_ABIERTA`). |
| HAZ-PUE-ERR-02 | PUE-06/07 con despeje automático | Sí: `_vigilar_avisos`. |
| HAZ-PUE-ERR-03 | PUE-08 bloqueante, DI sin dato no decide | Sí: `_vigilar_dos_abiertas`; solo equipos de dos puertas (`numero_puertas`). |
| HAZ-PUE-ERR-04 | Reapertura con las condiciones de apertura manual | Sí: `_se_puede_reabrir` → `ServicioPuertas._can_open_physical` + DI de bloqueo; sin el callable, no reabre. |
| HAZ-PUE-ERR-05 | Inflado sin tope con PUE-10 | Sí; `bloquear_off` al iniciar un cierre y en ERROR sin cerrada (nunca junto con desbloquear). |
| HAZ-CAL-F-01 | Solo ingeniero, 409 con motivo, bitácora «forzado», rechazo de lo imposible | Sí (`io.py` 245–306). **No** limita el forzado en CICLO (SAF-B03). |
| HAZ-CAL-F-02 | Progreso con `sensor_principal(cycle)` | Sí (`test_t30_02_progreso_fase.py`). |
| HAZ-ACT-01 | Rechazos, firma, sumas, tope de 10 min | Sí según `test_act_*` (pasan). |
| HAZ-ASI-01 | Firma y doble verificación, sin uniones | Sí según `test_asi_paquete.py` y `test_asi_tarea_sistema.py` (estáticas). |
| HAZ-ASI-02 | Vuelta atrás sin marca | Sí, con la excepción de SAF-B05. |
| HAZ-ASI-03 | Mismos rechazos que ACT, otra vez bajo `_sm_lock` | Sí: `post_paquete` (reautenticación, `DISTINTO_DE_CICLO`, `motivo_camara`) y `bloquear_para_reinicio`. |
| HAZ-TAC-01 | Enable en `finally`, rescate, tope | Sí según `test_tac01_fijar_tactiles.py` (estáticas). |

## 5. Conclusión

- Las medidas declaradas para PUE, ACT, ASI y TAC están en el código, salvo lo señalado.
- **Dos hallazgos Alta** (SAF-B03, SAF-B05) piden una decisión de Cristian antes de la liberación candidata (rc). Para la beta en el equipo de pruebas, sin uso clínico, se pueden aceptar con las restricciones de uso escritas en `docs/versiones/anomalias_conocidas_1.0.0-beta.20.md`.
- Ninguna entrada queda en BAJO definitivo sin banco: los residuales del registro dicen «hasta banco» donde corresponde.
