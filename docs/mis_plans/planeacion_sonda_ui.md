# Planeación: sonda de interacción con la UI QML (SUI)

25-nov-2026. Objetivo: que Claude (chat, por la CLI) y Claude Code (por MCP) puedan leer y operar las dos pantallas QML del Software de Autoclave como un operador, a partir del árbol de ítems (no solo de capturas), del mismo modo que Playwright MCP opera un navegador.

## Decisiones de Cristian Cubides (25-nov)

- SUI-D1: las dos pantallas (puerta 1 y puerta 2) en la misma sesión, cada una en su proceso, operables desde la misma sesión del agente.
- SUI-D2: la sonda solo opera como operador (toques, arrastres, teclado en pantalla). No fija propiedades ni invoca métodos o slots. Los escenarios se preparan solo con el backend real contra el M31 simulado (mando DI/AI) y con la propia UI.
- SUI-D3: se agregan `Accessible.role` y `Accessible.name` (y `Accessible.checked`/`Accessible.description` donde aplique) a los componentes interactivos propios, con textos de I18n.

## Por qué propia y no una existente

Revisado el 25-nov: los MCP de UI Automation de Windows solo ven lo que Qt Quick publica como accesible (casi nada en nuestros componentes propios hasta SUI-D3) y no hacen arrastres ni dos dedos; qt-mcp es para QWidgets (no menciona QML) e inactivo; qtPilot es beta 0.1.5 e inyecta su sonda en el proceso; Spix es C++ con CMake. Ya existen en el repositorio el arnés `tests/banco/rv_interaccion.py` (toques QTest en el centro visible, «toque_desviado», teclado en pantalla, captura de la pantalla 2), `tests/helpers/solapes_qml.py` y `tests/banco/rv_backend_simulado.py` (backend real contra el M31 simulado, solo en worktree).

## Arquitectura

- SUI-01 Sin código de producto: la sonda vive en `tools/sonda_ui/`, fuera de `src/`. Un lanzador propio ejecuta `autoclave.ui_qml.app.main` en el mismo proceso (como `rv_interaccion.py`) y monta la sonda sobre las ventanas de `QGuiApplication.topLevelWindows()`. Nada de `src/` importa `tools.sonda_ui`; ningún `.spec` la empaqueta.
- SUI-02 Sesión: `tools/sonda_ui/sesion.py iniciar|estado|detener` levanta, solo desde un worktree, el backend simulado (reutiliza `rv_backend_simulado.py`), la UI de la puerta 1 y la de la puerta 2, cada una con su sonda en 127.0.0.1 (puertos fijos, p. ej. 18761 y 18762). Opción `--visible --escala` para verlas en el monitor; por defecto offscreen.
- SUI-03 Protocolo: JSON por líneas sobre TCP local, con un token aleatorio por sesión guardado en el worktree; toda operación se ejecuta en el hilo de la GUI.
- SUI-04 Herramientas (mismas funciones en la CLI y en el MCP):
  - `sesion_estado`, `ventanas`;
  - `instantanea(puerta, raiz?, solo_interactivos?, profundidad?)`: árbol con referencias (`p1e37`), objectName, tipo QML, texto, rol y nombre accesibles, visible, habilitado, rectángulo, valor/marcado y, para lo que acepta toques, si su centro lo recibe otro ítem;
  - `buscar(puerta, objectName|texto|rol)`, `leer(ref, propiedad)` (solo lectura);
  - `tocar(ref)`, `tocar_en(puerta, x, y)`, `arrastrar(ref, dx, dy)`, `dos_dedos(ref, ...)` (zoom de la gráfica), `teclear(puerta, texto)` tocando el teclado en pantalla;
  - `esperar(puerta, condición, tope ≤ 30 s)`, `captura(puerta)` (apoyo), `avisos_qml(puerta)`;
  - `backend_status()`, `m31(di|ai, canal, valor)` sobre el mando `_rv_m31.json`.
- SUI-06 Buzón de archivos (para Claude en el chat): el shell del chat corre en una máquina virtual que no alcanza el 127.0.0.1 de Windows, pero sí lee y escribe la carpeta del repositorio. La sesión atiende además un buzón `_sonda_buzon/` en la raíz del repositorio principal (no del worktree; ignorado por git): una petición `peticiones/<id>.json` con el mismo formato y token que el TCP produce `respuestas/<id>.json` (escritura atómica, renombrando un temporal). Las capturas van a `_sonda_buzon/capturas/`. Mismos límites SUI-L1..L5.
- SUI-05 Entradas: `tools/sonda_ui/cli.py` (salida JSON compacta, para el chat por `device_bash` y para scripts) y `tools/sonda_ui/mcp_server.py` (stdio, registrado en `.mcp.json` del repositorio) para Claude Code. Skill del repositorio `.claude/skills/sonda-ui/SKILL.md` con el modo de uso.

## Límites obligatorios

- SUI-L1 Se niega fuera de un worktree, con `sys.frozen`, con `AUTOCLAVE_BACKEND_URL` distinto de 127.0.0.1 o con el `modbus_link.json` del worktree apuntando a otra IP que 127.0.0.1. Nunca contra el módulo real ni en el banco con vapor.
- SUI-L2 Sin fijar propiedades ni invocar métodos (SUI-D2).
- SUI-L3 Controles prohibidos (se responde «no accionado por seguridad»): la lista `PROHIBIDOS` de `rv_interaccion.py` más impresión y cierre de fábrica. `AUTOCLAVE_REINICIO_PC=0` siempre.
- SUI-L4 Escucha solo en 127.0.0.1, con token.
- SUI-L5 Bitácora de acciones de cada sesión en `docs/informes/sonda_ui/sesiones/`.
- SUI-L6 IEC 62304: herramienta de desarrollo fuera del producto, no es SOUP. Si se usa como evidencia de verificación, se registra como herramienta del SGC.

## Accesibilidad (SUI-D3)

- SUI-A1 Cada componente de `Componentes/` que acepta toques o arrastres declara en su raíz `Accessible.role` y `Accessible.name` (I18n, en vivo con `I18n.lang`); interruptores y casillas con `Accessible.checked`; el deslizador con su rol y nombre; filas de alarma con nombre y `Accessible.description`.
- SUI-A2 Los botones y zonas táctiles sueltos en `Pantallas/` reciben lo mismo.
- SUI-A3 Prueba estática y verificación en vivo con la sonda: todo ítem visible que acepta toques tiene rol y nombre, con excepciones justificadas.
- SUI-A4 Sin cambio de geometría, colores ni comportamiento; los textos no cambian.
