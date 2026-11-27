# Prompt para Claude Code: fuentes del sistema en las capturas offscreen

Trabajo sin supervisión (lo lanza Cristian Cubides con `tools\tandas\lanzar_prompt.ps1 -Nombre fuentes_offscreen`). Todo en español: informes, commits, comentarios y mensajes. Usa siempre el código local de `C:\Users\tecni\Documents\codigo_autoclave`. No supongas nada sin leer el código.

## Problema

Las capturas y los detectores QML que corren con `QT_QPA_PLATFORM=offscreen` salen sin fuentes o con otra letra. Causa: en Windows, la plataforma `offscreen` de Qt no usa la base de fuentes de Windows. Usa la de FreeType, que busca las fuentes en `QT_QPA_FONTDIR` (por defecto `<PySide6>/lib/fonts`, carpeta que no existe). Qt lo avisa con «Qt no longer ships fonts» (`tests/banco/rv_interaccion.py` filtra ese mensaje). Así faltan Tahoma (`Tipografia.familiaReloj`) y Consolas (`Tipografia.familiaMono`), y Montserrat solo está si el arnés llama a `_cargar_fuentes()`.

Consecuencia: `textos_caben_qml.py` y `solapes_qml.py` miden la tinta y el ancho del texto con una fuente distinta a la del equipo, y un «0 solapes» o «0 recortes» con fuentes faltantes no vale para los textos.

## Objetivo

1. Que todo proceso Qt `offscreen` en Windows vea las fuentes del sistema y las fuentes propias (Montserrat).
2. Que una captura o revisión con fuentes faltantes quede marcada como no válida, nunca como «sin problemas».
3. Repetir las capturas de la revisión visual con fuentes reales y reportar lo que cambie.

Solo pruebas y herramientas. El producto no corre en offscreen; no cambia nada visible ni de comportamiento en el equipo.

## Reglas de trabajo

- Rama `fuentes-offscreen` creada desde `dev` (no desde `modo-fabrica`). No toques archivos sin seguimiento de otros planes.
- Lleva `docs/informes/fuentes_offscreen/estado.md` (paso → Hecho/Pendiente, último commit) al día después de cada commit; al reanudar, sigue desde el primer paso pendiente.
- Todo proceso Qt con `QT_QPA_PLATFORM=offscreen`; ninguna ventana visible.
- Máximo 2 subagentes a la vez; los subagentes no corren la suite completa.
- Sin merge a `dev` y sin compilar la entrega.

## Etapa A: diagnóstico (antes de cambiar nada)

1. Escribe `tests/banco/fuentes_offscreen_diagnostico.py`: en un subproceso offscreen crea la `QGuiApplication`, llama a `_cargar_fuentes()` e imprime en JSON: `QT_QPA_FONTDIR` vigente, el número de familias de `QFontDatabase.families()`, si están Montserrat, Tahoma y Consolas, el resultado (id) de cada `addApplicationFont`, y para cada una de las tres familias `QFontInfo(QFont(familia)).family()` y el ancho de `QFontMetricsF` de un texto fijo («Esterilización 134 °C»). Córrelo una vez sin `QT_QPA_FONTDIR` y otra con `QT_QPA_FONTDIR=%WINDIR%\Fonts`.
2. Deja el resultado en `docs/informes/fuentes_offscreen/A_diagnostico.md` (sin tablas). Si con `QT_QPA_FONTDIR` las tres familias no se resuelven, detente: escribe `CERRADO.txt` con `BLOQUEADO:` y lo que viste, y no sigas.
3. Commit: «FOF etapa A: diagnóstico de fuentes en offscreen».

## Etapa B: corrección central

1. En `src/autoclave/ui_qml/app.py`, al importar el módulo (antes de que nadie cree la `QGuiApplication`), si `sys.platform == "win32"` y `QT_QPA_PLATFORM` es `offscreen`, fija con `os.environ.setdefault` `QT_QPA_FONTDIR` a `os.path.join(WINDIR o C:\Windows, "Fonts")`. Comentario breve del porqué. Sin efecto en la plataforma `windows` ni en el compilado.
2. Agrega en `app.py` una función pura `fuentes_faltantes(familias_requeridas=None) -> list[str]` que devuelva las familias de `Tipografia.qml` (Montserrat, Tahoma, Consolas; léelas del archivo o déjalas en una constante única con prueba que las compare con el QML) que no estén en `QFontDatabase.families()`.
3. Revisa TODOS los arneses que fijan `offscreen` (`grep -rn QT_QPA_PLATFORM tests tools`, más de 15 archivos: `tests/helpers/*.py`, `tests/banco/*.py`, `tools/demos_qml/`). Para cada uno confirma que el subproceso importa `autoclave.ui_qml.app` antes de crear la `QGuiApplication`; si no, que llame a una función `preparar_fuentes_offscreen()` de `app.py` (la misma lógica del punto 1) antes de crearla, y a `_cargar_fuentes()` después si usa Montserrat. Para los que corren bajo pytest, fija además `QT_QPA_FONTDIR` en `tests/conftest.py` con `os.environ.setdefault` (los subprocesos copian `os.environ`). Lista lo revisado en el informe.
4. Prueba `tests/test_fof_fuentes_offscreen.py`: en un subproceso offscreen, sin `QT_QPA_FONTDIR` en el entorno de partida, tras importar `app` y `_cargar_fuentes()`, `fuentes_faltantes()` devuelve lista vacía y `QFontInfo` resuelve las tres familias. Se salta (`skip`) fuera de Windows. Otra prueba: un `QT_QPA_FONTDIR` ya fijado no se pisa.
5. Commit: «FOF etapa B: fuentes del sistema en offscreen».

## Etapa C: capturas no válidas sin fuentes

1. `tests/banco/hor_capturas.py`, `tests/banco/i4_truncado_banco.py`, `tests/banco/rv_interaccion.py` y los ejecutores de `tests/helpers/textos_caben_qml.py` y `tests/helpers/solapes_qml.py`: tras `_cargar_fuentes()`, llaman a `fuentes_faltantes()`; si no está vacía, lo escriben en el resumen (clave `fuentes_faltantes`), imprimen un aviso claro y el resumen no cuenta como revisión válida (en las pruebas automáticas, fallo con el mensaje de las familias faltantes, no un paso en verde).
2. Quita el filtro de «no longer ships fonts» de `rv_interaccion.py` solo si ya no aparece; si sigue apareciendo con las fuentes resueltas, déjalo y anótalo.
3. Corre las pruebas QML relacionadas: `test_tema_oscuro.py`, `test_v8a_*`, `test_v8b_textos.py`, `test_u10a_textos_caben_qml.py`, `test_u10b_textos_caben_qml.py`, `test_t21_textos_caben_qml.py`, `test_hor_*`, `test_rv_solapes_qml.py`, `test_fof_*`. Si alguna falla ahora porque mide con la fuente real (texto que no cabe, solape nuevo), NO cambies la prueba ni el QML: es un hallazgo; anótalo en la etapa D.
4. Commit: «FOF etapa C: revisión inválida con fuentes faltantes».

## Etapa D: recaptura con fuentes reales

1. Repite las capturas de la revisión visual con `tests/banco/hor_capturas.py --plataforma offscreen` en `docs/informes/fuentes_offscreen/capturas/<WxH>_<idioma>/`: 1200x1920 y 1920x1200, claro y oscuro, es y en; además `i4_truncado_banco.py` en es y en. Procesos largos en segundo plano.
2. Compara los `resumen_*.json` (textos que no caben, solapes, fuera del lienzo) contra los de `docs/informes/revision_visual/final/` (o la última carpeta de capturas de esa revisión) y revisa con Read las PNG de los escenarios que cambien, más una muestra de Preciclo, Ciclo en curso, relojes (Tahoma) y Catálogo de carga (Consolas).
3. Escribe `docs/informes/fuentes_offscreen/hallazgos.md`, sin tablas, un hallazgo por entrada FOF-NN: pantalla y escenario, tamaño, tema, idioma, qué se ve, evidencia (PNG y zona), severidad (ALTA si tapa alarmas, NO ABRIR, valores del ciclo o un control operativo; MEDIA si afecta la lectura; BAJA estética). **No corrijas QML en esta tanda:** todo queda para decisión de Cristian Cubides.
4. Commit: «FOF etapa D: capturas con fuentes reales y hallazgos».

## Etapa E: informe y cierre

1. `docs/informes/fuentes_offscreen/R_informe.md`: causa, cambio hecho, arneses revisados, pruebas corridas con resultado, resumen de hallazgos FOF y limitaciones que siguen (offscreen no dibuja `MultiEffect` ni recorta `Shape`; el aspecto en el panel real de la estación sigue pendiente de verificar a ojo). Indica que la skill `revision-visual-pantallas` debe pedir esta verificación de fuentes (Cristian Cubides la actualiza; tú no la edites).
2. Agrega a `CLAUDE.md`, en «Revisión visual (RV, 19-nov)», una viñeta corta: offscreen en Windows usa `QT_QPA_FONTDIR` fijado por `ui_qml/app.py`; una revisión con `fuentes_faltantes` no vacía no es válida.
3. Corre la suite completa una vez (`pytest -q`, en segundo plano) y anota el resultado.
4. Último acto: `docs/informes/fuentes_offscreen/CERRADO.txt` con fecha, último commit de la rama y resultado de la suite.
