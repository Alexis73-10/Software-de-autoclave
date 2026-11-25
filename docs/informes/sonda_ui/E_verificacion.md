# E. Verificación en vivo con la sonda

25-nov-2026. Rama `sonda-ui`. Sesión offscreen de dos puertas (`tools/sonda_ui/sesion.py`): backend real contra el M31 simulado (127.0.0.1:15020), puerta 1 y puerta 2 cada una en su proceso con su sonda (127.0.0.1:18761 y :18762). Todo se hizo por la CLI (`tools/sonda_ui/cli.py`); el guion reproducible es `E_recorrido.sh` y su salida completa `E_salida.txt`. La bitácora de la corrida final está en `sesiones/20261125-042259/` (`p1.jsonl`, `p2.jsonl`, `sesion.jsonl`, capturas, registros del backend y de las pantallas). La revisión de cobertura después de las correcciones está en `E_salida_cobertura.txt` (sesión `20261125-042720`).

Las condiciones se prepararon solo con el mando del M31 simulado: DI 01, 02, 09, 10, 13 y 14 en 1 (aire comprimido, presión de agua, agua de la bomba, agua del generador, vapor de suministro y suministro eléctrico), AI 02 (chaqueta) a 350 kPa y AI 03/04 (empaques) a 300 kPa. Con eso el equipo pasó de PREPARACION a PREPARADO con las dos puertas CERRADO. Cuenta de prueba del worktree: `sondaing` (ingeniero), creada por `preparar_datos.py` solo en la base del worktree.

## Pasos (corrida final)

| # | Paso | Resultado |
|---|---|---|
| 0 | `cli.py iniciar` | Sesión lista en ~8 s; las dos sondas responden. |
| 1 | Condiciones con `m31` | PREPARADO; quedan SIS-04 (mantenimiento vencido de la base copiada) y por un momento PUE-05 de la puerta 2. |
| 2 | Arranque | La pantalla ya estaba en Preciclo (sin Reposo) en las dos puertas. |
| 3 | **Buzón (SUI-06)** | `instantanea` y `buscar` por `--buzon`: mismas respuestas que por TCP. |
| 4 | Login | Engranaje tocado **por el buzón** (`tocar … --buzon`), Menú, tarjeta Iniciar sesión, campos con el teclado en pantalla (`teclear`), Opciones abierta. |
| 5 | Preciclo y programa | Inicio → Preciclo; selector abierto; fila «2 Instrumental 134 °C» tocada por su nombre accesible; el nombre de la zona del programa cambió a «PROGRAMA: INSTRUMENTAL 134°C». |
| 6 | Ventana de carga | Abierta con el botón Carga y cerrada con «Listo». |
| 7 | Iniciar | Arrastre de la manija del deslizador (dx 315): `machine_state` CICLO, fase PRE_VACIO, sin modal de operador (sesión abierta). |
| 8 | Puerta 2 | Ciclo en curso visible en la puerta 2 (`tarjetaCicloEnCurso`), instantánea y captura. |
| 9 | Zoom y lupa | Pellizco de dos dedos (eventos táctiles reales) en `toqueGraficaMultitactil`, eje Y: aparece `lupaZoomGrafica`; tocarla restablece y desaparece. |
| 10 | Cancelar | Arrastre de la manija del deslizador de cancelar (dx 200): fase CANCELADO, sin modal (CAN-01). Panel de fin de ciclo con «CARGA NO ESTÉRIL». |
| 11 | Confirmar | CONFIRMAR apareció a los ~57 s (tras el secado tras fallo A13, que terminó `sin_vacio` con CIC-21 porque el simulado no hace vacío, y la entrega de la cámara); modal de confirmación; «Aceptar» → PREPARADO y Preciclo en las dos puertas. |
| 12 | Avisos QML y cierre | `detener` restauró `modbus_link.json` y los programas reescritos; el worktree quedó limpio. |

Corridas previas del mismo guion (bitácoras `20261125-041514` y `-041930`) sirvieron para ajustar el guion: el pellizco en X no daba zoom (ver SUI-H05), el primer arrastre de cancelar tomó la raíz del deslizador en lugar de la manija, y dos arrastres terminaban fuera de la ventana (avisos «Mouse event … outside target window»). En la corrida final no hay avisos de la sonda (`toque_desviado` ni «ningún ítem acepta el toque»).

## «toque_desviado»

- Primera sesión (antes de la corrección `b0642404`): todos los nodos de Ciclo en curso salían desviados a `detectorToques`. Era un **defecto de la sonda**: `MouseArea` tiene su propia propiedad `enabled` (no la de `Item`) y `isEnabled()` sigue en True con `enabled: false`. Corregido en `arbol.habilitado()` y con prueba en `tests/test_sui_sonda_qml.py`. El arnés RV (`rv_interaccion.py`) conserva el comportamiento anterior a propósito (la tanda movió su lógica sin cambiarla): **sus «toque_desviado» hacia una MouseArea apagada son falsos positivos** (DECISIÓN SIN CONFIRMAR: no se cambió el arnés RV).
- Login: al tocar `botonIniciarSesion` tras confirmar la contraseña, la sonda avisó un desvío hacia `vistaPrograma` (primera sesión) o no encontró el botón (corrida final): la tecla Confirmar del teclado ya inicia la sesión, así que el botón está desapareciendo. No es un defecto (ver SUI-H03).
- Corrida final: ninguno.

## Avisos QML

| Puerta | Aviso | Lectura |
|---|---|---|
| 2 | `Main.qml: Could not set initial property registroCarga` | SUI-H01 |
| 1 y 2 | `FT_New_Face failed with index 0 : 2` | SUI-H02 |
| 1 | `Mouse event at 1203, 1677 occurs outside target window` | del guion (arrastres que salían de la ventana), corregido |

## Hallazgos de la UI (no se corrigen en esta tanda salvo accesibilidad)

- **SUI-H01 (BAJA):** la puerta 2 avisa al arrancar `Could not set initial property registroCarga`: `app.py` pasa `registroCarga = None` en la puerta 2 (RCB-09) y `Main.qml` lo rechaza como propiedad inicial. Sin efecto visible; ensucia los avisos de cada arranque de la puerta 2.
- **SUI-H02 (BAJA):** `FT_New_Face failed with index 0 : 2` en las dos puertas en offscreen: FreeType no abre una de las fuentes de `%WINDIR%\Fonts` (FOF). Las familias requeridas sí están (`fuentes_faltantes()` vacío en el arnés RV); queda por identificar el archivo.
- **SUI-H03 (observación):** Confirmar en el teclado de la contraseña inicia la sesión sin tocar «Iniciar sesión». Es el comportamiento vigente; un guion que toca después el botón lo encuentra desapareciendo.
- **SUI-H04 (por revisar):** antes del login, Preciclo lista `botonPuertaPreciclo` («ABRIR PUERTA»); en las capturas de Preciclo tomadas después de volver de Opciones el botón no se ve (queda el hueco a la izquierda de CARGA). No se investigó la causa (`visible: raiz.puertaConActuador`).
- **SUI-H05 (observación, ZOM):** con menos de 2 min de datos el pellizco en X no hace zoom (el mínimo de la ventana X es 2 min, ZOM) y no aparece la lupa; en Y sí. Es el diseño, pero un operador que pellizca al inicio del ciclo no ve respuesta.
- **SUI-H06 (offscreen, conocido):** con zoom en Y, las curvas se dibujan fuera del área de trazado, sobre la cabecera y los indicadores (captura `p1_…_grafica_con_zoom.png`). Offscreen no recorta los `Shape` (ya anotado en RV, CLAUDE.md «Revisión visual»); la lupa y el botón de pantalla completa salen como recuadros vacíos porque offscreen no dibuja `IconoColor`/`MultiEffect`. Verificar en ventana real.
- **SUI-H07 (observación):** el `Loader` `introArranque` sigue visible (1200 × 1920, sin contenido que reciba toques) después de la intro; `rv_flujos_base.despertar()` espera `buscar(nombre="introArranque") is None` hasta 60 s y por eso esa espera siempre agota su tope.

## Accesibilidad en vivo (SUI-A3)

`cobertura` = ítems visibles que aceptan toques con rol y nombre accesibles (propios o de su padre/abuelo).

| Pantalla | Puerta | Corrida final | Tras las correcciones |
|---|---|---|---|
| Preciclo | 1 | 11/12 (falta `listaAlarmasPreciclo`) | 12/12 |
| Preciclo | 2 | 9/10 (ídem) | — |
| Menú principal | 1 | 10/10 | — |
| Login con teclado | 1 | 42/44 (`campoUsuario`, `campoClave`) | 44/44 |
| Opciones (Parámetros del ciclo) | 1 | 29/31 (`vistaPrograma`, `rielOpciones`) | 31/31 |
| Selector de programa | 1 | 18/20 (`listaAlarmasPreciclo`, `listaSelectorCiclo`) | 20/20 |
| Ventana de carga | 1 | 16/17 (`listaAlarmasPreciclo`) | — (misma lista, corregida) |
| Ciclo en curso | 1 y 2 | 9/9 | — |
| Fin de ciclo (cancelado) | 1 | 8/8 | — |
| Modal de confirmación | 1 | 15/15 | — |

Correcciones de accesibilidad hechas en esta etapa: rol y nombre en `listaAlarmasPreciclo`, `listaSelectorCiclo`, `rielOpciones`, `vistaPrograma`, `campoUsuario` y `campoClave` (claves existentes). Además se retiró `Accessible.passwordEdit` (Login y `CampoFormulario`): con él, Qt devuelve el nombre accesible vacío (comprobado con una ventana mínima), así que el campo de contraseña quedaba sin nombre.
