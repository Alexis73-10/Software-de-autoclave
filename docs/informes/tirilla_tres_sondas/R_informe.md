# Informe: tirilla con las entradas mostradas (TIR-01..10)

Fecha: 2-dic-2026. Rama `tirilla-tres-sondas` desde `dev` (0f220af2). Pedido: `docs/mis_plans/prompt_claude_code_tirilla_tres_sondas.md`. Referencia visual: `docs/diseno/mockups/tirilla/tirilla_58mm_separadores.pdf`, variante B.

**Alcance:** registro impreso y guardado del ciclo, impresión y presentación. No cambia el control, las fases, las salidas ni la seguridad de la cámara; por eso no se pidió revisor de seguridad (el inventario no encontró nada fuera de registro, impresión y presentación).

**Entrega no compilada.** Para compilar: `python tools/entrega/compilar_entrega.py` desde `dev` limpio.

## 1. Resumen del inventario (paso 1, `inventario.md`)

- El ticket sale de `ticket_formatter` en tres lugares: registro en vivo (`CycleLogger`), reimpresión del backend (`POST /cycle/history/print`) y `ui_pyside` (que armaba su propio ticket y ya no era igual a `format_ticket`). También lo usan el PDF del correo (`pdf_ciclo`) y el paquete de liberación (`paquete_liberacion._ticket` → `pdf_liberacion`).
- **No hay vista previa del ticket en QML:** «Imprimir» de Historial solo hace el POST. La captura «en las dos orientaciones» no aplica; se capturaron los dos PDF (paso 5).
- **Hallazgo corregido:** la reimpresión imprimía `temp_camara` cruda, mientras que la tirilla en vivo imprime la Principal (RS-08). Con una Principal distinta de `temp_camara`, las dos no coincidían. Con TIR-07 la reimpresión usa los valores guardados por columna y, en los ciclos viejos, `temp_principal`.
- El PDF de liberación (Courier WinAnsi) convertía `│ ─ ┼` en «?»; ahora los dibuja como trazos.
- Nada del inventario toca el control.

## 2. Cambios

| Archivo | Cambio |
|---|---|
| `core/runtime/columnas_ticket.py` (nuevo) | TIR-10. `resolver` (puro) y `columnas_de_programa`: entradas mostradas del programa, sin No en uso ni no instaladas, tope 3, Principal siempre (primera si falta). También `describir` (clave, tipo, principal, nombre es/en), `valores` (por columna, con la clave del estado) y `columnas_por_omision`. Nunca lanza. |
| `services/domain/logging/ticket_formatter.py` | TIR-01..09. Constantes de la tabla, `lineas_leyenda`, `lineas_cabecera_tabla`, `linea_separador_fase`, `cambio_de_fase`, `format_row(lectura, p, columnas)` y celdas sin ceros a la izquierda. `para_impresora` / `sin_control` / `es_linea_tabla`. `columnas_validas` / `columnas_de_ciclo` / `columnas_legadas`. `format_ticket` con separadores y `temp_final_de`. |
| `services/domain/logging/cycle_logger.py` | Columnas fijadas en `_on_inicio`; van a `crear_ciclo`, al encabezado del respaldo y a `meta`. `valor_1..3` en cada lectura. Separador al cambiar de fase. Todo trabajo con tabla pasa por `para_impresora`. |
| `services/domain/logging/db_manager.py` | Migración v17 (`ciclos.columnas_ticket`, `lecturas.valor_1..3`). `crear_ciclo(columnas_ticket=)`, `insertar_lectura(valor_1..3)`, reimportación del respaldo con columnas y valores. |
| `devices/printer/realtime_printer.py` | `enqueue` no agrega salto tras el ESC 2 final (`FIN_TRABAJO_CON_TABLA`). |
| `backend/rutas/historial.py` | La reimpresión envía `para_impresora(format_ticket(...))`. |
| `ui_pyside/views/ciclos.py` | Arma el ticket con `format_ticket` (antes, su propio armado sin carga, F0 ni resultado). Imprime con `para_impresora`. |
| `ui_qml/exportacion/pdf_ciclo.py` | Fuente mono Consolas (`_fuente_mono`). En offscreen, la «monospace» del sistema resolvía a una proporcional. |
| `services/domain/exportacion/pdf_basico.py` | Con la fuente mono, `│ ─ ┼` se dibujan como trazos vectoriales (verticales continuas) y en el texto quedan como espacios. `envolver` conserva los espacios iniciales. |
| `i18n/es.json`, `en.json` | `ticket_ciclo.marca_control` = «(control)». |
| `tests/banco/tir_capturas_ticket.py` (nuevo) | Capturas de los dos PDF y del ticket de ejemplo. |

Commits: fc6743c4 (paso 1), 76b4e0b4 (pasos 2–4), 32581206 (paso 5), 511d635f (paso 6), más el commit del cierre.

## 3. Ticket de ejemplo (generado por el código)

Salida de `tests/banco/tir_capturas_ticket.py` (`capturas/ticket_ejemplo.txt`), con un ciclo de Instrumental 134 y las columnas Principal, Referencia y presión de cámara. La Referencia no tiene lectura en la segunda fila H:

```
------------------------
Fecha: 02/DIC/2026
Hora:  10:00:00
Num serie: SN260001
Modelo: SPK-SAT 45V
SoftW.: 1.0.0-beta.10
Ciclo No.: 000124
Instrumental 134
(solido)
Temp. Ester.: 134.0 C
Tiempo Ester.: 4 min
T1: Temperatura cámara (control)
T2: Temperatura referencia
P1: Presión cámara
           │  T1  │  T2  │  P1  
F  Hora    │     C│     C│   kPa
───────────┼──────┼──────┼──────
PH 00:00:00│  95.3│  93.8│ 101.8
···········│······│······│······
PV 00:01:30│  88.1│  86.0│  15.2
PV 00:06:40│ 104.6│ 101.9│ 212.4
···········│······│······│······
H  00:12:10│ 101.2│  97.4│ 108.5
H  00:15:10│ 128.7│   ---│ 253.9
···········│······│······│······
S  00:17:05│ 134.3│ 134.1│ 306.8
S  00:19:05│ 134.6│ 134.4│ 309.1
···········│······│······│······
E  00:21:06│ 134.4│ 134.5│ 307.9
Temp. final: 134 C
Estado: COMPLETADO
Hora fin: 10:30:00
Operador: ____________
------------------------
```

**Bytes a la impresora:** cada tramo de la tabla va entre `ESC 3 24` y `ESC 2`. La leyenda, «Temp. final» y el pie salen con la interlínea de fábrica. Una fila en vivo es un trabajo propio (`ESC 3 24` + fila + `\n` + `ESC 2`). En cp437, `│ ─ ┼ ·` son 0xB3, 0xC4, 0xC5 y 0xFA.

**Capturas** (`capturas/`, plataforma offscreen, `fuentes_faltantes()` vacía):
- `pdf_ciclo_correo.png` y su recorte `pdf_ciclo_correo_ticket.png`: Consolas, todos los glifos presentes.
- `pdf_liberacion_ciclo.png` y `pdf_liberacion_ciclo_p1.png`: trazos continuos.
- `resumen.json`.

## 4. Pruebas

### Nuevas (`tests/test_tir_*.py`, 64 pruebas)

| Archivo | Cubre |
|---|---|
| `test_tir_columnas.py` | Resolución de columnas: orden del menú, No en uso, no instaladas, Principal siempre y primera (descarta la última), tope 3, sin presión, sin Referencia, Principal distinta de `temp_camara`, nombres es/en, caída ante error. |
| `test_tir_formato.py` | Anchos exactos en las 16 combinaciones idioma × temperatura × presión, para 1 a 3 columnas, varios valores (incluido sin dato) y todas las fases. Rótulos y unidades. Decimales por unidad y psig con «v». Una columna sin dato y todas sin dato. Fase en 2. Reglas del separador y su igualdad en la reimpresión. Leyenda que se parte sin recortar. Encabezado y pie en 24. Columnas guardadas inválidas. |
| `test_tir_impresion.py` | Bytes cp437 de la caja. ESC 3 24 / ESC 2. Fila autocontenida. Separador y fila en un solo trabajo. Encabezado con la tabla al final. Tramos intercalados. Texto sin tabla con los mismos bytes. `RealtimePrinter` sin salto tras ESC 2. La reimpresión del backend pasa por `para_impresora`. |
| `test_tir_vivo_reimpresion.py` | `CycleLogger` con base real: tirilla en vivo (sin bytes de control) igual a la reimpresión; cada trabajo con tabla termina en ESC 2; columnas fijas aunque el programa cambie a mitad de ciclo; valores en la base y el respaldo; reimportación del respaldo con columnas; respaldo viejo sin columnas; migración v16 → v17 con un ciclo viejo de Principal `temp_ref`; sin bytes de control en la base, el paquete de liberación ni el PDF. |

### Modificadas

| Archivo | Motivo |
|---|---|
| `test_ticket_formatter.py` | Formato nuevo de la fila (sin ceros a la izquierda, `│`, fase en 2). La equivalencia vivo/reimpresión incluye ahora los separadores. |
| `test_i3_ticket_idioma_unidades.py` | Final del encabezado nuevo (leyenda y cabecera de tres líneas). Filas sin ceros a la izquierda; `│   ---` sin dato; `│ 273.2│` en °F. |
| `test_cycle_logger_printer.py` | Compara el texto sin los bytes de control (`sin_control`). |
| `test_ciclos_print.py` | `ui_pyside` imprime `para_impresora(ticket)`. |
| `test_t31_entrega_ticket.py` | La impresora falsa quita los bytes de control y el salto final del trabajo con tabla. Ayudante `_sin_sep` para ignorar el separador de fase. Cadenas esperadas con el formato nuevo. |
| `test_rcb_tirilla_pdf.py` | Las tres últimas líneas del encabezado son la cabecera de la tabla (antes, una línea). |
| `test_m1_modelo_documentos.py` | Encabezado de hasta 24 columnas; la tabla, hasta 32. |
| `test_o1_operador_ciclo.py`, `test_s2b_d8_2_14_avisos_ticket_bd.py`, `test_i4_ingles_backend.py`, `test_automatizacion_ciclos_bd.py`, `test_db_audit_log.py`, `test_rcb_migracion_v15.py`, `test_t30_03_usuarios.py` | Versión de esquema 16 → 17. |
| `test_fab_e1_estado_fabrica.py` | Lista de migraciones con v17, sin perder v16. |
| `test_backend_cycle_summary.py` | La fila reimpresa por `POST /cycle/history/print` tiene el formato nuevo (`│ 120.0│ 200.0`, antes `0120.0 0200.0`). |
| `test_t16_r_correcciones.py` | `_build_cycle_lines` de `ui_pyside` usa ahora `format_ticket`, que lee la fila completa de la base; la prueba le pasa serie, modelo, versión, nombre, tipo, temperatura y tiempo. |

### Suite completa

`python -m pytest -q -p no:cacheprovider -n 6 tests`: **30 failed, 13419 passed, 11 skipped, 15 xfailed, 13 errors** (23 min).

Para separarlas, los 18 archivos con fallas se corrieron sin paralelo en esta rama y en `dev` (0f220af2, worktree aparte):

- **Por TIR (2, corregidas):** `test_backend_cycle_summary.py::test_imprimir_encola_el_ticket_de_cada_ciclo_en_orden` y `test_t16_r_correcciones.py::test_reimpresion_pyside_lleva_no_conforme`. Ver la tabla de arriba; tras el ajuste, 60 passed.
- **Fallan igual en `dev`, anteriores a TIR (35 = 22 failed + 13 errors):**
  - `test_hor_b_textos_contraste_qml.py` (6 errores) y `test_hor_c_menu_reportes_qml.py` (7 errores).
  - `test_llf_barra_fases_qml.py`: 2 a 4, distintas en cada corrida (animación, no determinista).
  - `test_q1_r1p3_rango_calentamiento.py` (1), `test_s1_sen01_fuera_de_ciclo.py` (1) y `test_s9_planta_simulada.py` (4).
  - `test_t12_c07_c13_json.py` (1), `test_t12_v12_ventana_referencia_en_cero.py` (3) y `test_t17_copia_programa.py` (1).
  - `test_t28_a14_m3_brecha.py` (2) y `test_t29_descompresion_fin_modo_solido.py` (6).
  - `test_c2_programas_persistentes.py` (1; en `dev` también falla al correrlo solo).
  - Varias dependen del estado de `cycles/user`, que la suite reescribe (los programas quedan «DAÑADOS» por el alivio de chaqueta de 340 kPa de otra prueba); el árbol se restauró con `git checkout -- src/autoclave/cycles/user` después de cada corrida.
- **Solo en paralelo (pasan sin paralelo en la rama y en `dev`):** `test_t19_s1_enlace.py`, `test_t26_arq_retencion.py`, `test_t8_e1_asistente_texto_final.py` y `test_w10_pantalla2_instalacion.py`.

**Conclusión:** la suite no está en verde, pero ninguna de las fallas que quedan viene de TIR; todas fallan igual en `dev`. No se tocaron porque están fuera del alcance (control, QML, programas). **DECISIÓN PENDIENTE de Cristian Cubides:** sanear esas fallas previas en un trabajo aparte.

## 5. DECISIÓN SIN CONFIRMAR

1. **Interlínea de la tabla ESC 3 24** (`INTERLINEA_TABLA_PUNTOS`; pedida así en TIR-02). Falta comprobar en la SUPERRISC S31 que las verticales salen continuas (banco TIR-B1).
2. **Principal añadida con 4 columnas:** si la Principal no estaba elegida y quedan 4, se descarta la última entrada mostrada (TIR-10).
3. **Rótulos y unidades:** T1/P1 centrados en su celda; la unidad, a la derecha (`rjust(6)`).
4. **`temp_drenaje`:** si se elige en Entradas mostradas, se imprime aunque no tenga rol de ciclo ni rótulo «(monitoreo)». Solo se excluyen las sondas de temperatura del ciclo en No en uso y las no instaladas.
5. **Nombre de la columna en los dos idiomas:** se guarda en es y en (`columnas_ticket.nombre`). La reimpresión usa el idioma vigente al reimprimir, con caída a es → en → clave.
6. **Valor de más de 6 caracteres:** la celda muestra `******` para conservar el ancho. No ocurre en los rangos publicados (P7: 0–200 °C, −10–450 kPa).
7. **Valor no finito** (NaN o infinito): se imprime `---`.
8. **PDF del correo con Consolas:** si no está, se usa la fuente de ancho fijo del sistema.
9. **PDF de liberación:** `│ ─ ┼` dibujados como trazos vectoriales (Courier WinAnsi no tiene esos glifos).
10. **`ui_pyside` (AutoclaveSettings):** ahora usa `format_ticket`, así que su reimpresión trae carga, F0 y líneas del resultado, igual que el backend.
11. **Ciclos viejos:** T1 = `temp_principal`, con la Principal de `asignacion_sensores`. Sin asignación guardada, T1 = `temp_camara` (lo que se imprimía entonces). P1 = `pres_camara`.
12. **Final del trabajo:** `para_impresora` agrega ESC 2 al final de todo trabajo con tabla, aunque su última línea no sea de la tabla.
13. **Captura «en las dos orientaciones»:** no aplica, porque no hay vista previa QML del ticket. Se capturaron el PDF del correo y el de liberación.

## 6. DECISIÓN PENDIENTE (hallazgos anteriores a TIR, sin cambio)

1. **Línea de unidades en inglés:** «Units: F, psig (v=inHg vacuum)» mide 30 columnas en un encabezado de 24. Ya pasaba antes de TIR; la prueba de 24 columnas la exceptúa.
2. **Números del encabezado distintos en vivo y en la reimpresión:**
   - Causa: en vivo «Temp. Ester.» y «Tiempo Ester.» salen tal como vienen del programa; si el JSON los trae como enteros, se ve «134 C» / «4 min». La reimpresión los lee de la base como REAL y da «134.0 C» / «4.0 min».
   - Alcance: solo el encabezado; la tabla es idéntica. `test_tir_vivo_reimpresion.py` usa flotantes en el programa falso y lo anota.
   - Arreglo propuesto: formatear esos dos campos igual en `format_header`, con `:g`.
3. **Ciclo registrado sin base:** su reimpresión desde el respaldo lleva «SIN OPERADOR / SIN BD», que la tirilla en vivo no imprimió. La tabla es la misma.

## 7. Riesgo, trazabilidad y banco

- **Riesgo:** HAZ-TIR-01 en `docs/riesgos/registro_riesgos.md`, sección «Tirilla con las entradas mostradas (TIR, 2-dic-2026)».
- **Trazabilidad:** REQ-131 en `docs/riesgos/matriz_trazabilidad.md` (REQ-124..129 están reservados para la rama `composicion-modulos`).
- **Banco:** bloque TIR en `docs/mis_plans/hoja_pruebas_banco_equipo_pruebas.md`, en la SUPERRISC S31:
  - TIR-B1: ciclo con Referencia.
  - TIR-B2: ciclo sin Referencia.
  - TIR-B3: sonda No en uso entre las entradas mostradas.
  - TIR-B4: reimpresión idéntica y ticket siguiente con interlínea normal.
- **CLAUDE.md:** sección «Tirilla con las entradas mostradas (TIR, 2-dic)».

## Cierre

- Pruebas TIR (64) en verde. Suite: sin fallas nuevas respecto de `dev`; las anteriores se listan en la sección 4.
- Merge a `dev` sin push; commit del merge en `CERRADO.txt`.
- No compilado. Para compilar: `python tools/entrega/compilar_entrega.py`.
