# A. Diseño de la sonda de interacción con la UI (SUI)

25-nov-2026. Rama `sonda-ui` (worktree `.claude/worktrees/sonda-ui`). Manda `docs/mis_plans/planeacion_sonda_ui.md` (SUI-D1..D3, SUI-01..06, SUI-L1..L6, SUI-A1..A4).

## Piezas (`tools/sonda_ui/`, fuera de `src/`)

| Módulo | Qué hace |
|---|---|
| `arbol.py` | Lógica común sobre el árbol de ítems, movida de `tests/banco/rv_interaccion.py` sin cambiar su comportamiento: recorrido, `visible`, `receptor` (ítem que recibe el toque en x, y), `relacionados`, `centro`, búsqueda de teclas y el algoritmo de `teclear`, toque y arrastre con QTest. `PROHIBIDOS_RV` (la lista de siempre) y `PROHIBIDOS` (más impresión y cierre de fábrica). `rv_interaccion.py` la importa. |
| `limites.py` | SUI-L1 (worktree, `sys.frozen`, `AUTOCLAVE_BACKEND_URL`, `modbus_link.json`), rutas (worktree, repositorio principal, buzón, bitácoras) y el token. |
| `sonda.py` | La sonda dentro del proceso de la UI: servidor TCP en un hilo, cola hacia el hilo de la GUI y las operaciones de SUI-04 que miran o tocan la ventana. Solo lee propiedades y genera eventos de QTest. |
| `lanzador.py` | Proceso de una puerta: ejecuta `autoclave.ui_qml.app.main` en el mismo proceso y monta la sonda al llegar a `QGuiApplication.exec`. |
| `despachador.py` | Un único camino para cada petición (CLI, MCP, buzón): valida el token, atiende las operaciones de la sesión (`sesion_estado`, `backend_status`, `m31`, `esperar` con condición de backend) y reenvía las demás a la sonda de la puerta por TCP. |
| `sesion.py` | `iniciar | estado | detener` y el supervisor (proceso aparte) que levanta el backend simulado, las dos puertas y atiende el buzón. |
| `preparar_datos.py` | Copia `data/` e `installation_profile.json` del repositorio principal al worktree si faltan, deja impresora y correo sin envío real y crea la cuenta de prueba del worktree. |
| `cli.py` | Salida JSON compacta, una línea. |
| `mcp_server.py` | Servidor MCP (SDK oficial `mcp` 2.x, `MCPServer`, stdio). Dependencia solo de desarrollo (`tools/sonda_ui/requirements-dev.txt`). |

## Montaje sin tocar `app.py`

Como `rv_interaccion.py`: `lanzador.py` reemplaza `QGuiApplication.exec` por una función que, ya creadas las ventanas por `app.main`, monta la sonda (`Sonda(ventanas)`) y luego llama al `exec` original. `QWindow.showFullScreen` se reemplaza por un `setGeometry` al lienzo lógico (1200 × 1920 por defecto; `--ancho/--alto`) para que offscreen y visible tengan las mismas coordenadas. Offscreen por defecto (`QT_QPA_PLATFORM=offscreen`, fuentes por `preparar_fuentes_offscreen`); con `--visible --escala` se fija `QT_SCALE_FACTOR` y la ventana de la puerta 2 va a la derecha de la 1. `AUTOCLAVE_REINICIO_PC=0` siempre. Los avisos del motor QML se guardan con `qInstallMessageHandler` (anillo de 500) para `avisos_qml`. Nada de `src/` importa `tools.sonda_ui`.

## Puertos, protocolo y token

- Sonda de la puerta 1 en `127.0.0.1:18761`, de la puerta 2 en `127.0.0.1:18762` (SUI-L4: el servidor se crea con la dirección literal `127.0.0.1`; cualquier otra se rechaza al construirlo).
- JSON por líneas (UTF-8): petición `{"id": "...", "token": "...", "op": "tocar", "args": {...}}`, respuesta `{"id": "...", "ok": true, "r": ...}` o `{"id": "...", "ok": false, "error": "codigo", "detalle": "..."}`. Una conexión puede llevar varias peticiones.
- Token: `secrets.token_hex(16)` por sesión, en `<worktree>/_sonda_ui/sesion.json` (ignorado por git) y copiado en `_sonda_buzon/sesion.json` del repositorio principal para el chat. Se compara con `hmac.compare_digest`; un token ausente o distinto responde `token_invalido` sin ejecutar nada.
- Hilo de la GUI: el hilo del servidor pone la petición en una cola y emite una señal en conexión en cola; la GUI la atiende de a una (bandera de ocupado, para que el `qWait` interno de un toque no ejecute otra petición a mitad) y el hilo espera la respuesta (tope 45 s).

## Referencias

- `p<puerta>e<n>`: `n` es el índice del ítem en el recorrido en preorden (hijos por z) de la instantánea. Cada instantánea guarda el mapa ref → ítem (débil) y su número; una ref de otra instantánea o de un ítem destruido no se usa a ciegas.
- Respaldo por ruta de objectName: cada nodo trae `ruta` (los objectName de sus ancestros con nombre y el propio, más el índice entre hermanos del mismo nombre si se repite, p. ej. `pantallaPreciclo/deslizadorIniciarCiclo/manijaDeslizadorInicio`). Si la ref ya no es válida (ítem destruido o instantánea nueva), la operación busca por `ruta`; si la encuentra única la usa y lo dice (`"via": "ruta"`), si no responde `ref_vencida` y pide una instantánea nueva.
- Se acepta también `{"objectName": ...}` o `{"ruta": ...}` en lugar de la ref.

## Instantánea

Lista plana (menos tokens que un árbol anidado): por nodo `ref`, `pa` (ref del padre listado), `t` (tipo QML), `on` (objectName), `tx` (texto propio o, en un interactivo sin texto, los textos de su unidad, 60 caracteres), `rol`/`nom`/`des`/`chk` (accesibles, leídos con `QQmlProperty(item, "Accessible.x", qmlContext(item))`, solo lectura), `r` [x, y, w, h] en coordenadas de la ventana, `en`: 0 solo si está deshabilitado, `val` (value/checked/currentIndex si existe), `i`: 1 si acepta toques, y `desv` (tipo:objectName del ítem que recibe el toque en su centro cuando no es él, como `Arnes.receptor`). Por defecto `solo_interactivos=true` (lo que acepta toques: `acceptedMouseButtons`, `acceptTouchEvents`, o con un `TapHandler`/`DragHandler`/`PinchHandler` hijo) y tope de 250 nodos (`truncado: true`); `raiz` (ref u objectName) y `profundidad` acotan.

## Receptor del toque

Igual que `Arnes.receptor`: recorrido desde `contentItem` por hijos en orden de z descendente, saltando invisibles, transparentes, deshabilitados y lo recortado por `clip`; el primero que contiene el punto y acepta botones es el receptor. Para los ítems sin botones pero con manejador de puntero (`DragHandler` del deslizador) cuenta el ítem dueño del manejador. `tocar` lo informa como `toque_desviado` (no lo impide).

## Dos dedos

`QTest.createTouchDevice()` (un `QPointingDevice` táctil) y `QTest.touchEvent(ventana, dispositivo)` con `press(0)`, `press(1)`, `move`… `commit()` y `release`, como `tests/test_zom_grafica_zoom_qml.py`. `dos_dedos(ref, separacion0, separacion1, eje="x"|"y"|"diag", pasos)` pellizca alrededor del centro del ítem.

## Límites

- SUI-L1: `limites.verificar()` en `sesion iniciar`, en el lanzador antes de montar y en el despachador: worktree (`.git` es archivo), sin `sys.frozen`, `AUTOCLAVE_BACKEND_URL` vacío o en 127.0.0.1, `modbus_link.json` del worktree con IP 127.0.0.1 (el supervisor lo comprueba después de que el backend simulado lo reescribe y antes de lanzar las puertas; al detener se restaura el original).
- SUI-L2: ninguna operación fija propiedades ni invoca métodos: la prueba AST revisa `sonda.py`, `arbol.py` y `despachador.py`.
- SUI-L3: `PROHIBIDOS` se compara (sin mayúsculas) con objectName, texto y nombre accesible del objetivo, del receptor y de sus 3 ancestros; responde `no accionado por seguridad`.
- SUI-L5: cada proceso escribe su bitácora JSONL en `docs/informes/sonda_ui/sesiones/<AAAAMMDD-HHMMSS>/` (`p1.jsonl`, `p2.jsonl`, `sesion.jsonl`).

## Buzón (SUI-06)

`<repo principal>/_sonda_buzon/peticiones/<id>.json` → el supervisor lo lee, lo pasa por el mismo `despachador` y escribe `respuestas/<id>.json` (temporal + `os.replace`). Las capturas pedidas por el buzón van a `_sonda_buzon/capturas/`. `_sonda_buzon/` en `.gitignore`.

## Cuenta de prueba

`preparar_datos.py` crea en la base del worktree (nunca en la del repositorio principal; se niega si la ruta no está dentro del worktree) un ingeniero `sondaing` con contraseña `sonda1234`, igual que RV creó `ingrv`. Es preparación del entorno de desarrollo, no un escenario de la UI.
