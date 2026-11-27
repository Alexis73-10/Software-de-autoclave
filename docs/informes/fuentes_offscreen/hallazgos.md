# FOF etapa D: capturas con fuentes reales y hallazgos

Fecha: 23-nov-2026. Rama `fuentes-offscreen`. No se corrigió ningún QML: todo queda para decisión de Cristian Cubides.

## Qué se capturó

- `tests/banco/hor_capturas.py --plataforma offscreen` en `capturas/1200x1920_es`, `1200x1920_en`, `1920x1200_es` y `1920x1200_en`, temas claro y oscuro (137 escenarios por tema). Ningún resumen trae `fuentes_faltantes`: las cuatro corridas son válidas.
- `tests/banco/i4_truncado_banco.py` en `capturas/1024x1638` (es y en, 28 pantallas): 0 textos que no caben y 0 solapes en los dos idiomas, igual que en `revision_visual/final/1024x1638`.
- Muestra aparte de Opciones › Catálogo de carga con `i4_truncado_banco.revisar` en `capturas/catalogo_carga/` (es y en): 0 problemas, pero sin backend la lista sale vacía y no se ve ningún código en Consolas (ver FOF-01).

## Cómo se separó el efecto de la fuente

La comparación directa con `docs/informes/revision_visual/final/` (`comparacion_vs_revision_visual.json`, script `tests/banco/fof_comparar_resumenes.py`) mezcla tres causas: la fuente, los cambios de `dev` desde el 21-nov (RCB, modo fábrica, ajustes del 22-nov) y los textos que dependen de la hora o la fecha de la corrida (el reloj y la fecha de la barra superior, los ciclos de ejemplo «de hoy»). Para aislar la fuente se corrió una captura de control con el mismo código y `QT_QPA_FONTDIR` en una carpeta vacía (la situación de antes: solo Montserrat). Esa corrida se detuvo por el límite de tiempo del proceso en segundo plano después de terminar 1200x1920 es claro; ese caso queda como muestra (`control_sin_fuentes_1200x1920_es_resumen_claro.json`, comparación en `comparacion_vs_control_sin_fuentes.json`). El control marcó su resumen con `fuentes_faltantes: ["Tahoma", "Consolas"]` y avisó que no era válido, como pide la etapa C.

Resultado de la muestra: con la fuente real el número de textos que no caben (37), de elementos fuera del lienzo (24) y de solapes (34) es idéntico al del control, y los solapes son los mismos. Solo cambia la geometría de los textos en Tahoma: la fecha «23 nov - 2026» de la barra mide 174 px en lugar de 186 px, y la hora de la barra pasa de 280 a 283 px de ancho. Ningún hallazgo aparece ni desaparece por la fuente.

Diferencias frente a `revision_visual/final/` que **no** son de la fuente (también están en el control o se explican por la hora):

- `e_main_sin_conexion` y `b_ciclo_pantalla_completa`: los mismos solapes con otra hora y otra fecha en el texto (el detector identifica el solape por el texto). Es RV-10 y el falso positivo de la fecha bajo el panel opaco.
- `menu_historial_destino`: solapes de las filas del historial y de la fecha con el selector de destino. El selector es opaco (`capturas/1920x1200_es/hor_claro_menu_historial_destino.png` está limpia); es FP-06 de la revisión visual. Cambian porque la lista de ciclos de ejemplo depende del día.
- `reportes_correo`: desaparecen tres `fuera` (`seccionMantenimiento`, `seccionAlarmas`, `seccionOperadores`, dentro del `Flickable` de Reportes, FP-06). Cambio de código o de datos posterior a la revisión visual, no de la fuente.
- `intro` (oscuro): desaparece el solape entre las dos imágenes animadas del logo (fotograma de la animación, FP-06).

PNG revisadas con Read: Reposo (reloj grande en Tahoma, 1200x1920 es claro), `e_main_sin_conexion` (fecha en Tahoma, base frente a nueva), `b_ciclo_pantalla_completa` (Ciclo en curso, gráfica a pantalla completa), Historial › destino (1920x1200 es claro) y Catálogo de carga (es). Los relojes y las fechas se ven ahora en Tahoma como en el equipo; no se ve ningún texto cortado ni montado que no estuviera antes.

## Hallazgos

### FOF-01. Catálogo de carga: un código de más de 27 caracteres no cabe ni a la letra mínima
- Pantalla Opciones › Catálogo de carga, fila de la lista (`OpcionesCatalogoCarga.qml`, texto del código en `Tipografia.familiaMono`, ancho `_anchoCodigo − 24` = 216 px de diseño, `HorizontalFit` con `minimumPixelSize: Escala.fuenteMinima`, 14 px); todos los tamaños, los dos temas y los dos idiomas (el código no se traduce).
- Qué pasa: medido con Qt en offscreen con las fuentes reales, en Consolas negrita a 14 px caben 27 caracteres en 216 px (a 24 px, el tamaño nominal, 16). El registro de carga admite códigos de hasta 64 caracteres (RCB, `core/runtime/registro_carga.py`); uno de 64 mide 512 px a 14 px, más del doble de la columna. Con la sustitución anterior (Montserrat) cabían 25, así que el límite ya existía y no lo trae la fuente; la fuente real lo deja medido con la letra del equipo. Lo mismo vale para el código en el diálogo de editar (30 px nominales) y en el de alta (28 px).
- Evidencia: medición en esta etapa (código de prueba `INS-0042-ABCD-7781-…`); `capturas/catalogo_carga/FOF_es_OpcionesCatalogoCarga.png` muestra la columna CÓDIGO (lista vacía sin backend: no hay captura con un código largo).
- Severidad: MEDIA (afecta la lectura del código, que es la identidad del elemento; no tapa alarmas ni valores del ciclo). Hay que confirmar en la pantalla real qué pasa con el texto que sobra (si invade la columna NOMBRE o se recorta) con un catálogo que tenga códigos largos.

### FOF-02. La verificación de Consolas en capturas queda sin cubrir
- `hor_capturas.py` no tiene ningún escenario con filas del Catálogo de carga ni con la ventana de carga del Preciclo con códigos, que son los únicos lugares que usan `Tipografia.familiaMono`.
- Qué pasa: las capturas con fuentes reales confirman Tahoma (relojes y fechas), pero Consolas solo queda verificada por el diagnóstico de la etapa A (se resuelve y mide 294 px en el texto de prueba) y por la medición de FOF-01.
- Evidencia: lista de escenarios (`hor_capturas.py --listar`); `grep familiaMono` solo encuentra `OpcionesCatalogoCarga.qml`.
- Severidad: BAJA (falta de cobertura de la revisión, no un defecto visible). Sugerencia para Cristian Cubides: agregar un escenario del catálogo con códigos de 1, 27 y 64 caracteres.

### FOF-03. Una prueba QML relacionada no carga desde antes de esta tanda
- `tests/test_hor_b_textos_contraste_qml.py` (6 casos, es y en): el QML de la prueba asigna `forzable: true` a `PantallaCicloEnCurso`, propiedad que se retiró en el commit ef04d191, y el componente no carga. No es un hallazgo de la fuente: esa prueba no mide nada desde entonces. Detalle en `C_revision_invalida.md`.
- Severidad: BAJA (las comprobaciones de textos de Preciclo y Ciclo en curso de esa prueba no corren; otras pruebas cubren las mismas pantallas).

No hay hallazgos ALTA: con las fuentes reales no aparece ningún texto que tape alarmas, NO ABRIR, valores del ciclo ni un control operativo.
