# Inventario: qué produce, guarda, lee o muestra las filas del ticket del ciclo (TIR, paso 1)

Fecha: 2-dic-2026. Rama `tirilla-tres-sondas` desde `dev` (0f220af2). Solo lectura del código; rutas relativas a `src/autoclave/`.

## 1. Formato (`services/domain/logging/ticket_formatter.py`)

| Función | Qué hace hoy |
|---|---|
| `format_header(meta, p)` (l. 464) | Encabezado de 24 columnas (`ANCHO_TICKET`) y, al final, la cabecera de columnas en una línea: `"  Hora      C      kPa"`. |
| `format_row(lectura, p)` (l. 535) | Fila `F HH:MM:SS 0134.3 0306.8` con ceros a la izquierda (`:06.1f`). Fase con `ljust(1)`: las filas `PH`/`PV` miden 25 y las demás 24. Lee `fase_codigo`, `timestamp_rel`, `temp_camara`, `pres_camara`. Sin dato: ` -----`. |
| `_pres_fila` (l. 522) | Presión en la unidad vigente con `u.DECIMALES`; psig con «v» de vacío (inHg); psi sin P_atm = ` -----`. |
| `format_footer` (l. 547) | Pie (24 columnas, sin cambio en TIR-09). |
| `lineas_resultado` (l. 597) | «Error de ciclo» y «F0 total» tras la primera fila «E» (ENT-06). |
| `format_ticket(ciclo, lecturas, p)` (l. 687) | Reimpresión: encabezado + `format_row` por lectura + líneas del resultado + pie. **Hallazgo:** usa `lecturas[i]["temp_camara"]` (la columna cruda de `temp_camara`), mientras el ticket en vivo imprime la sonda Principal (`temp_principal`, RS-08). Con una Principal distinta de `temp_camara` la reimpresión no era igual a la tirilla en vivo. TIR-07 lo corrige: los ciclos viejos se reimprimen con `temp_principal` como T1. |

Ningún texto del formato lleva bytes de control.

## 2. Registro en vivo (`services/domain/logging/cycle_logger.py`)

- `_on_inicio` (l. 455): arma `meta` y encola `format_header` (un trabajo de impresora). Fija `self._presentacion` (idioma y unidades del inicio, para todo el ticket).
- `_registrar_lectura` (l. 1003): lee `temp_camara`, la Principal (`sensor_principal(programa)`) y `pres_camara`; arma el dict `lectura` (`temp`, `pres`, `temp_principal`, `para_imprimir`...), lo escribe en el respaldo y después en la base (TMG-03), y encola `format_row` con la Principal como `temp_camara` (un trabajo por fila).
- `_on_resultado` (l. 661): fila «E» y `lineas_resultado` (otro trabajo). `_tick_espera` (l. 723): filas «E» de la espera de la entrega. `_on_cierre` (l. 737): fila «E» final y `format_footer`.
- Códigos de fase (`_FASE_A_CODIGO`): `PH`, `PV`, `H`, `S`, `E`, `F`; SECADO y DESCOMPRESION no están en el mapa y salen como `" "`.

## 3. Base (`services/domain/logging/db_manager.py`)

- Tabla `lecturas` (l. 55): `id, ciclo_id, timestamp_rel, timestamp_abs, fase_codigo, temp_camara, pres_camara, para_imprimir` + `temp_principal` (migración v2). `ESQUEMA_VERSION` = 16 (l. 611). Las migraciones son aditivas con `PRAGMA table_info` + `ALTER TABLE ADD COLUMN` sin DEFAULT.
- `insertar_lectura` (l. 1708), `get_lecturas_ciclo` (l. 1740) y `get_lecturas_para_imprimir` (l. 1748, `SELECT *` con `para_imprimir=1`).
- `crear_ciclo` (l. 1286): parámetros con nombre; `carga` en la misma transacción.
- Reimportación del respaldo: `importar_ciclo_respaldo` (l. 1436; encabezado con `.get`), `_insertar_lectura_respaldo` (l. 1518; lee solo `temp`, `pres`, `temp_principal`... e ignora las claves desconocidas) y `_completar_ciclo_respaldo` (l. 1535; deduplica por `timestamp_abs`, `timestamp_rel`, `fase_codigo`).
- `lecturas_grafica` no se toca.

## 4. Respaldo (`core/runtime/respaldo_ciclos.py`)

`RespaldoCiclos.encabezado/lectura/resultado/cierre` (l. 95–104): una línea JSON por registro (`ensure_ascii=False`), con flush y fsync. `leer` (l. 114) deja pasar claves desconocidas. Un respaldo viejo (sin las claves nuevas) se reimporta igual.

## 5. Salidas

| Salida | Archivo | Fuente / codificación | ¿Dibuja `│ ─ ┼ ·`? |
|---|---|---|---|
| Ticket en vivo | `cycle_logger.py` → `devices/printer/realtime_printer.RealtimePrinter.enqueue` → `win32_printer.print_raw` | cp437 de la impresora (`text.encode("cp437", errors="replace")`, l. 144). `enqueue` agrega `\n` si falta; un trabajo RAW por llamada; no se envía ESC @ ni corte. | Sí: en cp437 `│`=0xB3, `─`=0xC4, `┼`=0xC5, `·`=0xFA (verificado en el paso 4). Depende de que la impresora tenga la tabla PC437 activa (HAZ-TIR-01). |
| Reimpresión | `backend/rutas/historial.py:67` (`POST /cycle/history/print`): `format_ticket` + `_comun._encolar_en_impresora` (un `enqueue` por ticket) | cp437, igual que arriba | Sí |
| Datos de la reimpresión para la UI | `GET /cycle/history/{id}/ticket` (`historial.py:173`): `{ciclo, lecturas}` crudos (`SELECT *`), sin texto | — | — |
| Vista previa QML | **No existe.** `ui_qml/bridge/acciones_ciclos.imprimir` solo hace `POST /cycle/history/print`; ningún `.qml` muestra el ticket. | — | — |
| PDF del ciclo (correo, QML) | `ui_qml/bridge/acciones_ciclos._datos_ciclo` (l. 572, `format_ticket`) → `ui_qml/exportacion/pdf_ciclo.dibujar_ciclo` (l. 393), QPainter sobre QPdfWriter, `QFontDatabase.systemFont(FixedFont)` 8 pt | Unicode (Qt) | Sí si la fuente de ancho fijo del sistema los tiene (Courier New y Consolas los tienen; Qt sustituye el glifo que falte). Se verifica en el paso 5. |
| PDF consolidado (QML) | `ui_qml/exportacion/pdf_consolidado.py:44` → `dibujar_ciclo` | igual | igual |
| Correo | `ui_qml/exportacion/correo.py:72` | texto plano; el cuerpo no lleva el ticket ni las lecturas, solo el PDF adjunto | no aplica |
| Paquete de liberación | `core/runtime/paquete_liberacion._ticket` (l. 326, `format_ticket`) → `services/domain/exportacion/pdf_liberacion.ciclo_pdf` (l. 301, `Flujo.linea`) → `pdf_basico` | PDF escrito a mano, Courier Type1 estándar con WinAnsiEncoding; `_texto_pdf` codifica cp1252 con `replace` | **No**: `·` existe en cp1252, pero `│ ─ ┼` salen como «?». **Propuesta (aplicada en el paso 5):** en `DocumentoPdf.texto` con la fuente mono, cada `│ ─ ┼` se cambia por un espacio y se dibuja como trazo vectorial en su celda (Courier: 0,6 em por carácter), con la vertical a la altura completa de la línea para que salga continua. |
| `ui_pyside` (AutoclaveSettings) | `ui_pyside/views/ciclos.py:57` `_build_cycle_lines` (arma el ticket con `format_header/format_row/format_footer`, sin carga, F0 ni líneas del resultado: ya no era igual a `format_ticket`), impresión `print_raw` (l. 393), PDF/QPrinter con «Courier New» 7 pt (l. 53) | cp437 al imprimir; Unicode en el PDF | Courier New tiene los glifos de caja. |
| Resumen por periodo, ticket de arranque, conectividad, prueba, mantenimiento | `reportes.py`, `arranque_equipo.py`, `control_loop.py`, `mantenimiento.py`, `impresion_menu.py` | cp437 | No llevan tabla: sus bytes no cambian. |

Otros lectores de `lecturas` que no formatean el ticket: `simulador/repeticion.py:48`, `tools/importar_ciclo_tuttnauer.py:89` (INSERT de columnas existentes; sigue válido con las columnas nuevas en NULL).

## 6. Entradas mostradas, roles y nombres (para TIR-10)

- Entradas mostradas: campo de primer nivel `entradas_mostradas` del JSON del programa (`Cycle.entradas_mostradas`); `core/managers/gestion_programas.entradas_de(c, habilitadas)` (l. 480) da la selección (quita las AI no habilitadas por el perfil = sonda no instalada) o la omisión (`entradas_por_omision`). Claves de AI: `temp_camara`, `temp_2_camara`, `temp_referencia`, `temp_drenaje`, `temp_drenaje_camara`, `pres_camara`, `pres_chaqueta`, `pres_empaque_1`, `pres_empaque_2`.
- Habilitadas: `io_names.leer_io_enabled(profile)["AI"]` (`backend/rutas/_comun._ai_habilitadas`, l. 217).
- No en uso (SON-01, «(monitoreo)» en pantalla): `gestion_programas.entradas_no_en_uso(c, habilitadas)` (l. 440): AI de las sondas de temperatura del ciclo que no son Principal ni Referencia.
- Principal: `sensores_ciclo.sensor_principal(programa)` (`temp_camara`, `temp_2_camara`, `temp_ref`) → AI con `gestion_programas.AI_DE_SENSOR` (`temp_ref` → `temp_referencia`). Clave en el estado: `io_names.clave_estado(ai)` (`temp_referencia` → `temp_ref`).
- Nombre de pantalla: `i18n io.ai.<clave>` (p. ej. «Temperatura cámara», «Presión cámara»); la UI lo arma en `OpcionesParametrosCiclo.qml` (`_nombreEntrada`). No existía una función de backend que lo diera; se agrega en `core/runtime/columnas_ticket.py`.
- La decisión de las columnas va en `core/` (TIR-10 y el paso 2), no en la UI.
