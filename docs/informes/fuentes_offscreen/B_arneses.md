# FOF etapa B: corrección central y arneses revisados

## Cambio

- `src/autoclave/ui_qml/app.py`: `preparar_fuentes_offscreen(entorno=None, plataforma=None)` se llama al importar el módulo, antes de importar PySide6. Solo en `win32` y con `QT_QPA_PLATFORM` que empieza por `offscreen`, fija con `setdefault` `QT_QPA_FONTDIR` a `%WINDIR%\Fonts` (o `%SystemRoot%`, o `C:\Windows`). No pisa un valor ya fijado. Con la plataforma `windows` (producto y compilado) no hace nada.
- `app.py`: constante `FAMILIAS_TIPOGRAFIA = ("Montserrat", "Tahoma", "Consolas")` y función `fuentes_faltantes(familias_requeridas=None)`, que devuelve las que no están en `QFontDatabase.families()` (requiere `QGuiApplication` y `_cargar_fuentes()` para Montserrat).
- `tests/conftest.py`: en Windows, `os.environ.setdefault("QT_QPA_FONTDIR", %WINDIR%\Fonts)` para las pruebas en proceso y los subprocesos que copian `os.environ`. Las plataformas reales lo ignoran.
- `tests/test_fof_fuentes_offscreen.py`: subproceso offscreen sin `QT_QPA_FONTDIR` de partida resuelve las tres familias y `fuentes_faltantes()` queda vacía; un `QT_QPA_FONTDIR` ya fijado no se pisa; reglas puras de `preparar_fuentes_offscreen`; las familias de la constante son las de `Tipografia.qml`.

## Arneses que fijan offscreen (fuera de pytest)

Revisados con `grep -rln QT_QPA_PLATFORM tests tools`. Criterio: el proceso que crea la `QGuiApplication` importa `autoclave.ui_qml.app` antes de crearla (con eso corre `preparar_fuentes_offscreen`) y llama a `_cargar_fuentes()` después.

- `tests/banco/can_capturas_deslizador.py`: importa `app` antes y llama a `_cargar_fuentes()`. Bien (además corre en plataforma real).
- `tests/banco/cap9_capturas_banco.py`: importa `QML_DIR, _cargar_fuentes` de `app` antes; bien.
- `tests/banco/hor_capturas.py`: bien.
- `tests/banco/i4_truncado_banco.py`: bien.
- `tests/banco/llf_capturas_barra_fases.py`: bien (plataforma real).
- `tests/banco/m1_asistente_banco.py`: bien.
- `tests/banco/o11_capturas_banco.py`: bien.
- `tests/banco/opciones_qml_banco.py`: bien.
- `tests/banco/p9_capturas_banco.py`: bien.
- `tests/banco/rep_capturas_reportes.py`: bien.
- `tests/banco/resp_capturas.py`: reutiliza el guion de `hor_capturas.py`; bien.
- `tests/banco/resp_geometria_igual.py`: guion de `hor_capturas.py` con plataforma `windows`; sin efecto, bien.
- `tests/banco/rv_interaccion.py`: fija la plataforma, importa `app` y corre `app.main()`, que crea la `QGuiApplication` y llama a `_cargar_fuentes()`; bien.
- `tests/banco/t21_capturas_fin_ciclo.py`: bien.
- `tests/banco/t26_smp_latencia_salidas.py`: solo `QCoreApplication` (sin texto dibujado); no aplica.
- `tests/banco/zom_capturas_grafica.py`: bien (plataforma real).
- `tests/banco/fuentes_offscreen_diagnostico.py`: propio de esta tanda.
- `tests/helpers/opciones_qml_doble.py`: bien.
- `tests/helpers/textos_caben_qml.py` (los tres guiones `_SCRIPT`, `_SCRIPT_MAIN`, `_SCRIPT_MENU`): bien.
- `tests/helpers/solapes_qml.py`: **corregido**. Su guion creaba la `QGuiApplication` sin importar `app` ni cargar Montserrat (medía todo con la única familia que hubiera, o ninguna). Ahora importa `_cargar_fuentes` de `app` antes y lo llama después de crearla.
- `tools/demos_qml/prueba_menu_principal.py`: importa de `app` antes y llama a `_cargar_fuentes()`; bien.

Las ~150 pruebas `tests/test_*.py` que fijan offscreen corren bajo pytest y reciben `QT_QPA_FONTDIR` de `tests/conftest.py`, además de la propia importación de `app` donde la hacen.
