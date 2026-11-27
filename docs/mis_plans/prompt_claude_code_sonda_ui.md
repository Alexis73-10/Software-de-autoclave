# Tanda sonda_ui: sonda de interacción con la UI QML (SUI)

Trabajo sin supervisión. Responde, escribe informes y commits en español. Lee primero `CLAUDE.md` y `docs/mis_plans/planeacion_sonda_ui.md` (decisiones SUI-D1..D3, arquitectura SUI-01..05, límites SUI-L1..L6, accesibilidad SUI-A1..A4); el plan manda sobre este prompt si difieren.

## Reglas de la tanda

- Precondición: debe existir `docs/informes/cierre_limpieza/CERRADO.txt` sin `BLOQUEADO:` en la primera línea y `git status` limpio en `dev`. Si no se cumple, no hagas nada más: escribe `docs/informes/sonda_ui/CERRADO.txt` con `BLOQUEADO: falta cerrar la tanda cierre_limpieza`.

- Rama `sonda-ui` creada desde `dev`, en un worktree propio (`.claude/worktrees/sonda-ui`). No toques la rama `modo-fabrica` ni el árbol de trabajo principal (tiene cambios sin commit de Cristian Cubides).
- `docs/informes/sonda_ui/estado.md` (paso → Hecho/Pendiente, último commit) al día después de cada commit; al reanudar, sigue desde el primer paso pendiente.
- Máximo 4 subagentes a la vez; los subagentes no corren la suite completa. Un solo revisor, al final.
- No escribas código de producto en `src/` salvo lo de accesibilidad (etapa D). Nada en `src/` importa `tools.sonda_ui`.
- Sin unir a `dev` y sin compilar la entrega: Cristian Cubides decide tras revisar.
- Si algo bloquea y necesita a Cristian Cubides: anótalo en `docs/informes/sonda_ui/dudas.md`, sigue con lo que no dependa de eso; si nada puede seguir, cierra con `BLOQUEADO:`.
- Antes de diseñar, lee el código real: `src/autoclave/ui_qml/app.py`, `doble_pantalla.py`, `tests/banco/rv_interaccion.py`, `rv_backend_simulado.py`, `rv_flujos*.py`, `tests/helpers/solapes_qml.py`, `tests/helpers/m31_simulado.py`, `Componentes/PanelTeclado.qml`, `Componentes/DeslizadorInicio.qml`, `Componentes/GraficaCiclo.qml`. Reutiliza; no dupliques (si conviene, mueve la lógica común de `rv_interaccion.py` a un módulo compartido en `tools/sonda_ui/` y haz que `rv_interaccion.py` la importe sin cambiar su comportamiento).

## Etapas

A. Diseño corto `docs/informes/sonda_ui/A_diseno.md`: puertos, formato del protocolo y del token, formato de referencias (`p1e37`, válidas por instantánea, con respaldo por ruta de objectName), cómo se monta la sonda sin tocar `app.py`, cómo se detecta el receptor del toque (como `Arnes.receptor`) y cómo se hacen los dos dedos (`QTest.touchEvent` con un `QPointingDevice` táctil). Sin esperar aprobación.

B. Sonda y sesión (`tools/sonda_ui/`): lanzador con sonda, `sesion.py iniciar|estado|detener` (backend simulado + puerta 1 + puerta 2, offscreen por defecto, `--visible --escala`), todas las herramientas de SUI-04 y los límites SUI-L1..L5. `cli.py` con salida JSON compacta y el buzón de archivos SUI-06 (agrega `_sonda_buzon/` al `.gitignore`; prueba: una petición en el buzón produce la misma respuesta que por TCP y un token inválido se rechaza). Pruebas en `tests/test_sui_*.py`: negativas de SUI-L1 (fuera de worktree, frozen, URL o IP no locales), SUI-L2 (no existe ninguna operación de escritura de propiedades ni de invocación; prueba por AST del módulo), SUI-L3 (prohibidos), token inválido, instantánea y toque sobre una ventana QML mínima offscreen, y que ningún archivo de `src/` ni `packaging/*.spec` mencione `sonda_ui`.

C. MCP y skill: `tools/sonda_ui/mcp_server.py` (SDK oficial de MCP para Python, transporte stdio; dependencia solo de desarrollo, fuera del lock del producto y de la lista SOUP), `.mcp.json` en la raíz del repo y `.claude/skills/sonda-ui/SKILL.md` (iniciar sesión, preferir `instantanea` y `buscar` a capturas, refrescar la instantánea tras cada acción, límites). Descripciones de herramientas breves para gastar pocos tokens; la instantánea con `solo_interactivos` por defecto y tope de nodos.

D. Accesibilidad (SUI-A1..A4) en `src/autoclave/ui_qml/qml/`: rol y nombre en cada componente propio que acepta toques y en las zonas táctiles sueltas de las pantallas, textos con `I18n.t(..., I18n.lang)` (claves nuevas en es y en si hacen falta; nunca nombres internos). Sin cambiar geometría, colores, textos visibles ni comportamiento; respeta las reglas de `tests/test_tema_oscuro.py` y de textos (D8-5.4). Prueba estática `tests/test_sui_accesibilidad.py` (componentes de `Componentes/` con MouseArea, TapHandler o DragHandler declaran `Accessible.role` y `Accessible.name` en la raíz; excepciones listadas y justificadas). Corre `tests/test_rv_solapes_qml.py` y las pruebas QML afectadas.

E. Verificación en vivo con la propia sonda (por la CLI; repite al menos una instantánea y un toque por el buzón SUI-06), sesión offscreen con las dos puertas: arranque → login (usuario de pruebas del worktree) → Preciclo en la puerta 1 → seleccionar programa → abrir y cerrar la ventana de carga → iniciar con el deslizador → Ciclo en curso visto también desde la puerta 2 → zoom de dos dedos en la gráfica y lupa → cancelar con el deslizador de cancelar → confirmar. Prepara las condiciones solo con el mando del M31 simulado. Informe `E_verificacion.md`: pasos, «toque_desviado», avisos QML y cobertura de accesibilidad (ítems interactivos visibles sin rol o nombre, por pantalla recorrida). Los hallazgos de la UI se reportan con código SUI-H01.., no se corrigen en esta tanda salvo los de accesibilidad.

F. Revisor (uno) sobre los límites SUI-L1..L6 y sobre que la etapa D no cambió comportamiento. Corrige lo que encuentre. Suite completa una vez al final.

K. Informe final `docs/informes/sonda_ui/R_informe.md` en español: qué se hizo, cómo usarla (comandos de la CLI y del MCP), hallazgos, `DECISIÓN SIN CONFIRMAR` y pendientes. Agrega a `CLAUDE.md` una sección corta «Sonda de interacción con la UI (SUI, 25-nov)». Registra el cambio de accesibilidad en el registro de riesgos (sin impacto en seguridad, justificado) y en la trazabilidad con el siguiente REQ libre. Di explícitamente que no se unió a `dev` ni se compiló la entrega. Último acto: `docs/informes/sonda_ui/CERRADO.txt` (fecha, último commit, resultado de la suite).
