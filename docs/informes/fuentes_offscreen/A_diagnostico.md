# FOF etapa A: diagnóstico de fuentes en offscreen

Fecha: 23-nov-2026. Rama `fuentes-offscreen` (desde `dev` d0367ef2), worktree `codigo_autoclave_fof`.
Equipo de desarrollo: Windows 11, Python 3.14.3, PySide6 6.11.1.

Banco: `tests/banco/fuentes_offscreen_diagnostico.py`. Corre un subproceso con `QT_QPA_PLATFORM=offscreen` por caso, crea la `QGuiApplication`, llama a `_cargar_fuentes()` de `autoclave.ui_qml.app` (registrando el id de cada `addApplicationFont`) y mide `QFontInfo(QFont(familia)).family()` y el ancho de «Esterilización 134 °C» a 26 px con `QFontMetricsF`. Resultado crudo en `A_diagnostico.json`.

## Caso 1: sin QT_QPA_FONTDIR

- `QT_QPA_FONTDIR` vigente: ninguno (Qt busca en `<PySide6>/lib/fonts`, que no existe; en esa carpeta solo hay `cmake`).
- `QFontDatabase.families()`: 1 familia (solo Montserrat, porque `_cargar_fuentes()` la agregó). Sin `_cargar_fuentes()` la base quedaría vacía.
- `addApplicationFont`: ids 0 a 4 (Bold, Light, Medium, Regular, SemiBold), todos válidos.
- Montserrat: en la base, `QFontInfo` = Montserrat, ancho 256,0 px.
- Tahoma: no está en la base, `QFontInfo` = Montserrat (sustitución), ancho 256,0 px.
- Consolas: no está en la base, `QFontInfo` = Montserrat (sustitución), ancho 256,0 px.

Conclusión: en offscreen los relojes (Tahoma) y los códigos del Catálogo de carga (Consolas) se miden y se dibujan con Montserrat. El texto de prueba mide 256 px en lugar de 236 px (Tahoma, +8 %) o 294 px (Consolas, −13 %), de modo que los detectores de textos que no caben y de solapes medían con un ancho equivocado en esas dos familias.

## Caso 2: con QT_QPA_FONTDIR=%WINDIR%\Fonts

- `QT_QPA_FONTDIR` vigente: `C:\WINDOWS\Fonts`.
- `QFontDatabase.families()`: 297 familias.
- `addApplicationFont`: ids 0 a 4, todos válidos (Montserrat no está instalada en Windows; se sigue cargando de `assets/fuentes`).
- Montserrat: en la base, `QFontInfo` = Montserrat, ancho 256,0 px.
- Tahoma: en la base, `QFontInfo` = Tahoma, ancho 236,0 px.
- Consolas: en la base, `QFontInfo` = Consolas, ancho 294,0 px.

Conclusión: con `QT_QPA_FONTDIR` apuntando a la carpeta de fuentes de Windows las tres familias de `Tipografia.qml` se resuelven. No hay bloqueo: se sigue con la etapa B.

## Aviso «Qt no longer ships fonts»

En este banco el aviso no apareció en la salida de error de ninguno de los dos casos (el subproceso no instala un manejador de mensajes ni crea un motor QML). `tests/banco/rv_interaccion.py` lo filtra; se revisa en la etapa C si sigue apareciendo allí una vez fijado `QT_QPA_FONTDIR`.
