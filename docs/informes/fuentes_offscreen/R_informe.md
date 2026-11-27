# FOF: fuentes del sistema en las capturas offscreen (informe final)

Fecha: 23-nov-2026. Rama `fuentes-offscreen` creada desde `dev` (d0367ef2), trabajada en el worktree `C:\Users\tecni\Documents\codigo_autoclave_fof` porque el directorio principal estaba en `modo-fabrica` con cambios sin confirmar de otro trabajo. Sin merge a `dev` y sin compilar. Solo pruebas y herramientas, más una función de preparación en `ui_qml/app.py` que no actúa fuera de `offscreen`: nada cambia en el equipo.

Informes de etapa: `A_diagnostico.md` (con `A_diagnostico.json`), `B_arneses.md`, `C_revision_invalida.md`, `hallazgos.md`; estado en `estado.md`.

## Causa

En Windows, la plataforma `offscreen` de Qt no usa la base de fuentes de Windows sino la de FreeType, que busca en `QT_QPA_FONTDIR` (por defecto `<PySide6>/lib/fonts`, que no existe). Medido en la etapa A: sin `QT_QPA_FONTDIR` la base tiene una sola familia (Montserrat, que agrega `_cargar_fuentes()`), y Tahoma y Consolas se sustituyen por Montserrat; «Esterilización 134 °C» a 26 px mide 256 px en las tres, cuando en Tahoma mide 236 px y en Consolas 294 px. Con `QT_QPA_FONTDIR=%WINDIR%\Fonts` la base tiene 297 familias y las tres se resuelven. Además, el detector de solapes (`tests/helpers/solapes_qml.py`) no cargaba Montserrat en su propio subproceso.

## Cambio hecho

- `src/autoclave/ui_qml/app.py`: `preparar_fuentes_offscreen()` se ejecuta al importar el módulo (antes de PySide6): solo en `win32` y con `QT_QPA_PLATFORM` `offscreen`, fija con `setdefault` `QT_QPA_FONTDIR` a `%WINDIR%\Fonts` (o `%SystemRoot%`, o `C:\Windows`); nunca pisa un valor ya fijado; sin efecto en la plataforma `windows` ni en el compilado. Nueva constante `FAMILIAS_TIPOGRAFIA` (Montserrat, Tahoma, Consolas, comparada con `Tema/Tipografia.qml` por una prueba) y función pura `fuentes_faltantes(familias_requeridas=None)`.
- `tests/conftest.py`: en Windows, `QT_QPA_FONTDIR` con `setdefault` para las pruebas en proceso y los subprocesos.
- `tests/helpers/solapes_qml.py`: el subproceso importa `app` antes de crear la `QGuiApplication` y llama a `_cargar_fuentes()`.
- Revisión inválida sin fuentes (etapa C) en `hor_capturas.py`, `resp_capturas.py`, `i4_truncado_banco.py`, `rv_interaccion.py` y los ejecutores de `textos_caben_qml.py` y `solapes_qml.py`: con familias faltantes, clave `fuentes_faltantes` en el resumen, aviso y código de salida 1 en los bancos; fallo con las familias en las pruebas automáticas.
- `rv_interaccion.py`: se quitó el filtro del mensaje «QFontDatabase: Cannot find font directory … Qt no longer ships fonts», que ya no aparece con `QT_QPA_FONTDIR` fijado (verificado).
- Herramientas nuevas: `tests/banco/fuentes_offscreen_diagnostico.py` (diagnóstico de la etapa A) y `tests/banco/fof_comparar_resumenes.py` (comparación de resúmenes).
- Prueba nueva `tests/test_fof_fuentes_offscreen.py` (6 casos): offscreen sin `QT_QPA_FONTDIR` de partida resuelve las tres familias y `fuentes_faltantes()` queda vacía; un valor ya fijado no se pisa; reglas puras de `preparar_fuentes_offscreen`; familias iguales a las del QML; `_exigir_fuentes`; y, de punta a punta, el detector de solapes con `QT_QPA_FONTDIR` en una carpeta vacía falla nombrando Tahoma en vez de dar «0 solapes». Los casos con subproceso offscreen se saltan fuera de Windows.
- `CLAUDE.md`: viñeta «Fuentes en offscreen (FOF, 23-nov)» en «Revisión visual (RV, 19-nov)».

## Arneses revisados

Los 21 archivos de `tests/banco`, `tests/helpers` y `tools/demos_qml` que fijan `QT_QPA_PLATFORM` están listados uno por uno en `B_arneses.md`. Todos los que crean una `QGuiApplication` importan `autoclave.ui_qml.app` antes (con eso corre `preparar_fuentes_offscreen`) y llaman a `_cargar_fuentes()` después, salvo `solapes_qml.py`, que se corrigió. `resp_geometria_igual.py`, `can_capturas_deslizador.py`, `llf_capturas_barra_fases.py` y `zom_capturas_grafica.py` usan la plataforma real y `t26_smp_latencia_salidas.py` solo una `QCoreApplication`. Las pruebas `tests/test_*.py` que fijan offscreen reciben el valor de `tests/conftest.py`.

## Pruebas corridas

- Etapa B: `test_fof_fuentes_offscreen.py`, `test_ui_qml_app.py` y `test_rv_solapes_qml.py`: 24 pasan.
- Etapa C: `test_tema_oscuro.py`, `test_v8a_*.py`, `test_v8b_textos.py`, `test_u10a_textos_caben_qml.py`, `test_u10b_textos_caben_qml.py`, `test_t21_textos_caben_qml.py`, `test_hor_*.py`, `test_rv_solapes_qml.py`, `test_fof_*.py`, `test_i4_truncado_qml.py` y `test_v8b_truncado_qml.py`: 644 pasan y 6 dan error. Los 6 son de `test_hor_b_textos_contraste_qml.py` y vienen de antes (asigna `forzable` a `PantallaCicloEnCurso`, propiedad retirada en ef04d191); no son de la fuente (FOF-03). Ninguna prueba falló por medir con la fuente real.
- Suite completa: ver «Resultado de la suite» al final.

## Resumen de hallazgos

Detalle en `hallazgos.md`. Las capturas con fuentes reales (1200x1920 y 1920x1200, claro y oscuro, es y en; i4 a 1024x1638 en es y en) son válidas (sin `fuentes_faltantes`). En la muestra de control con el mismo código y sin fuentes del sistema (1200x1920 es claro) los textos que no caben, los elementos fuera del lienzo y los solapes son exactamente los mismos: la fuente real no agrega ni quita hallazgos de los detectores, solo cambia la geometría de los textos en Tahoma (la fecha de la barra pasa de 186 a 174 px). Las diferencias frente a `revision_visual/final/` se deben a la hora y la fecha de la corrida y a cambios de código posteriores a la revisión visual, y caen en hallazgos o falsos positivos ya conocidos (RV-10, FP-06).

- FOF-01 (MEDIA): en Catálogo de carga, un código de más de 27 caracteres no cabe ni a la letra mínima en la columna de 216 px (en Consolas real caben 27 a 14 px; se admiten 64). El límite existía con la sustitución anterior (25); la fuente real solo lo deja medido con la letra del equipo. Falta verlo en la pantalla real con códigos largos.
- FOF-02 (BAJA): ningún escenario de `hor_capturas.py` muestra códigos en Consolas; esa familia queda verificada solo por el diagnóstico y la medición de FOF-01.
- FOF-03 (BAJA): `test_hor_b_textos_contraste_qml.py` no carga desde ef04d191.

Ningún hallazgo ALTA.

## Limitaciones que siguen

- La captura de control sin fuentes del sistema solo terminó 1200x1920 es claro (se detuvo por el límite de tiempo del proceso en segundo plano); las demás combinaciones se compararon solo contra `revision_visual/final/`.
- Offscreen sigue sin dibujar `MultiEffect` (íconos de color) y sin recortar los `Shape`; esas zonas se verifican en ventana real.
- El aspecto en el panel real de la estación (escalado, DPI, suavizado de la letra) sigue pendiente de verificar a ojo.
- La skill `revision-visual-pantallas` debe pedir esta verificación de fuentes (que el resumen no traiga `fuentes_faltantes` y, si se corre a mano, que `fuentes_faltantes()` quede vacía); Cristian Cubides la actualiza, no se editó aquí.

## Resultado de la suite

`pytest -q` en el worktree (13 132 pruebas recolectadas), en dos tramos porque el proceso en segundo plano tiene un tope de 2 h:

- Tramo 1, `pytest -q` sin paralelo: se cortó por el tope a las 10 865 pruebas (hasta `test_t30_03_usuarios.py`): 10 820 pasan, 25 fallan, 6 dan error, 10 se saltan, 4 xfail. Los 6 errores y 20 de los 25 fallos son exactamente los de la base del modo fábrica (`docs/informes/modo_fabrica/suite_base.txt`: `test_hor_b_textos_contraste_qml` ×6, `test_c2_programas_persistentes`, `test_q1_r1p3_rango_calentamiento`, `test_s1_sen01_fuera_de_ciclo`, `test_s9_planta_simulada` ×4, `test_t12_c07_c13_json`, `test_t12_v12_ventana_referencia_en_cero` ×3, `test_t17_copia_programa`, `test_t28_a14_m3_brecha` ×2, `test_t29_descompresion_fin_modo_solido` ×6). Los otros 5 (`test_nuevo_usuario_puente.py` ×3, `test_p1_salida_modo_prueba.py::test_cerrar_sesion_sale_del_modo_prueba_antes_del_logout[boton]` y `test_t26_arq_revision.py::test_latido_se_renueva_en_cada_tick_retenido_aunque_verificar_sensores_lance`, ya dado como intermitente en el informe del modo fábrica) pasan al correrlos solos (13 pasan): dependen del orden de la suite, no de esta tanda.
- Tramo 2, `pytest -q -n 4` con los archivos desde `test_t30_03_usuarios.py` hasta el final: 2276 pasan, 1 se salta, 11 xfail, sin fallos.

Conclusión: ninguna regresión; los únicos rojos son los preexistentes de la base. La suite reescribe `src/autoclave/cycles/user/*.json` (comportamiento ya conocido); se restauraron con `git checkout`. Queda sin confirmar un QML temporal `src/autoclave/ui_qml/qml/_hor_23224.qml` del proceso cortado (no se borró porque un hook retuvo el borrado; no se incluye en ningún commit y Cristian Cubides puede borrarlo).
