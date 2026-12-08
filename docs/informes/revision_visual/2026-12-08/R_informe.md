# Revisión visual: avisos de puerta y cierre desde ERROR (8-dic)

Alcance: los cambios de la rama `claude/project-thread-ocdq5e` (PR #36). Se revisaron Preciclo con la puerta 1 y la puerta 2 en ERROR (botón «Cerrar»), Preciclo con la puerta 2 como referencia, la campana con PUE-06/PUE-07 y la ventana de detalle de cada aviso.

Capturas: `hor_capturas.py --plataforma offscreen`, tamaños 1200×1920 y 1920×1200, temas claro y oscuro, es y en (48 PNG en las carpetas `<WxH>_<idioma>/`). Escenarios nuevos: `b_preciclo_puerta1_error` y `b_preciclo_puerta2_error` en `tests/banco/hor_escenarios_b.py`, y `e_notificaciones_pue`, `e_detalle_pue06` y `e_detalle_pue07` en `tests/banco/hor_escenarios_e.py`.

## Detectores

- `problemas`, `fuera` y `solapes` vacíos en los 6 escenarios, en los 8 resúmenes.
- **Validez limitada:** `fuentes_faltantes` = Tahoma y Consolas (contenedor Linux sin esas fuentes; Montserrat sí está). Los textos con Tahoma o Consolas se midieron con una fuente de reemplazo, así que el resultado sobre esos textos no es concluyente. Los textos de las filas de aviso y de la ventana de detalle usan Montserrat.

## Hallazgos

- **RV-01 (BAJA, anterior al cambio):** en inglés la descripción de PUE-06/PUE-07 dice «Puerta 1»/«Puerta 2» («Puerta 2 is in error: …»). Evidencia: `1200x1920_en/hor_oscuro_e_detalle_pue07.png`, zona y 975–1010. Origen: revisión visual. El parámetro `{puerta}` es el nombre interno de la puerta y no se traduce; pasa igual en PUE-01..05 (`alarmas.PUE-0N.plantilla` en `i18n/en.json`). Componente: `AdvancedDoor.name` / `alarmas_i18n`. No se corrige en este PR.

No se encontraron solapes, recortes ni textos fuera de su caja atribuibles al cambio. Las filas «Puerta sin posición confirmada» y «Puerta atrapada» (y sus textos en inglés, que son más largos) caben en la tarjeta de alarmas y en la campana en los dos tamaños, y la ventana de detalle reparte la descripción y la acción en dos líneas sin tocar el botón «Cerrar».

## A confirmar en banco

- Botón de puerta de Preciclo en tema claro: en offscreen sale sin fondo ni ícono y, en vertical, sin el texto visible (puerta 1 y puerta 2). La captura de referencia `b_preciclo_programa_largo`, sin ningún cambio de esta rama, sale igual, y en tema oscuro y en horizontal se ve «CERRAR PUERTA»/«CLOSE DOOR». Se atribuye a que offscreen no dibuja `MultiEffect`/`Shape`; hay que verlo en la pantalla real.

## Falsos positivos descartados

- Círculo vacío del ícono de puerta en Preciclo: `IconoColor` usa `MultiEffect`, que offscreen no dibuja.
