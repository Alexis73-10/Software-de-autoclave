# FOF etapa C: revisión inválida con fuentes faltantes

## Cambios

- `tests/banco/hor_capturas.py`: el guion llama a `fuentes_faltantes()` tras `_cargar_fuentes()`; con faltantes imprime «AVISO: FUENTES FALTANTES …», agrega `fuentes_faltantes` al `RESUMEN` y el proceso padre escribe el aviso por tema y sale con código 1. Con todas las fuentes el resumen queda idéntico al de antes (sin clave nueva).
- `tests/banco/resp_capturas.py` (reutiliza el guion de `hor_capturas`): aviso por tamaño y tema; `analizar()` muestra la clave como un escenario con error.
- `tests/banco/i4_truncado_banco.py`: el guion devuelve `fuentes_faltantes`; `revisar(..., exigir_fuentes=True)` falla con las familias (lo usan `test_i4_truncado_qml.py`, `test_v8b_truncado_qml.py`, `cap9_capturas_banco.py` y `v8b_capturas.py`); el modo banco (`__main__`) usa `exigir_fuentes=False`, escribe `fuentes_faltantes` en `resumen_i4_<idioma>.json`, avisa y sale con código 1.
- `tests/helpers/textos_caben_qml.py`: los cinco ejecutores (`revisar`, `revisar_main`, `revisar_menu`, `revisar_reportes`, `revisar_componentes`) imprimen `FUENTES_FALTANTES=` y pasan por `_exigir_fuentes`, que agrega la clave y falla con las familias.
- `tests/helpers/solapes_qml.py`: `revisar_qml` falla con las familias faltantes antes de devolver solapes.
- `tests/banco/rv_interaccion.py`: escribe `fuentes.json` con `fuentes_faltantes`, la antepone a cada `registro_<flujo>.json` si no está vacía, avisa y devuelve 1.
- Pruebas nuevas en `tests/test_fof_fuentes_offscreen.py`: `_exigir_fuentes` y un caso de punta a punta en que `QT_QPA_FONTDIR` apunta a una carpeta vacía y el detector de solapes falla nombrando Tahoma en lugar de dar «0 solapes».

## Filtro «no longer ships fonts» de rv_interaccion.py

Verificado con un subproceso offscreen que carga un `Window` con texto en Tahoma: sin `QT_QPA_FONTDIR` aparece «QFontDatabase: Cannot find font directory …/PySide6/lib/fonts. Note that Qt no longer ships fonts…»; tras importar `autoclave.ui_qml.app` (que fija `QT_QPA_FONTDIR`) no aparece ningún mensaje de fuentes. Se quitó el filtro (las dos condiciones, `"QFontDatabase"` y `"no longer ships fonts"`, que atrapaban ese mismo mensaje); si vuelve, queda en los avisos del registro.

## Pruebas QML relacionadas

Corridas en el worktree con `PYTHONPATH=<worktree>\src`: `test_tema_oscuro.py`, `test_v8a_*.py`, `test_v8b_textos.py`, `test_u10a_textos_caben_qml.py`, `test_u10b_textos_caben_qml.py`, `test_t21_textos_caben_qml.py`, `test_hor_*.py`, `test_rv_solapes_qml.py`, `test_fof_*.py`, y además `test_i4_truncado_qml.py` y `test_v8b_truncado_qml.py` (usan `i4_truncado_banco.revisar`).

Resultado: 644 pasan y 6 dan error, en 15 min.

Los 6 errores son de `test_hor_b_textos_contraste_qml.py` (los tres casos en es y en) y vienen de antes, no de esta tanda: el QML de la prueba asigna `forzable: true` a `PantallaCicloEnCurso`, propiedad que se retiró en el commit ef04d191 («barra "Terminando" sin confirmación forzada…»), así que el componente no carga («Cannot assign to non-existent property "forzable"») y `rootObjects()` sale vacío. No es un texto que no cabe ni un solape medido con la fuente real. No se cambió la prueba (fuera del alcance de esta tanda); queda anotado para Cristian Cubides.

Ninguna prueba falló por medir con la fuente real: con Tahoma y Consolas resueltas, los detectores de textos y solapes siguen sin hallazgos en las pruebas automáticas.
