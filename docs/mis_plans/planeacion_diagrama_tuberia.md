# Planeación: diagrama de tubería animado (V1.1, V11-21)

Estado: **BORRADOR. Sin código.** Las pantallas requieren aprobación visual de Cristian Cubides antes de implementar (regla del 22-dic-2026).
Fecha: 22-dic-2026. Prefijo de decisiones: DTB-NN. Prefijo de preguntas: P-NN.
Origen: pantalla «Gráf. Flujo Princ.» de un esterilizador con PLC (HMI Siemens) visto en mantenimiento: la válvula o bomba activa y su tubería cambian de color.

## 1. Alcance

- Vista «Tubería» en la pantalla de ciclo en curso, en el mismo rectángulo que la gráfica, con el selector «Gráfica | Tubería» y pantalla completa.
- Solo lectura: tocar una válvula muestra su nombre, su salida y su estado. No acciona nada; el accionamiento sigue solo en Entradas / Salidas (modo prueba).
- Fuera de alcance: lógica de control, fases, alarmas, generador de vapor interno (tiene su propia planeación).

## 2. Qué existe hoy (dev, 1.0.0-beta.24)

| Dato | Fuente | Situación |
|---|---|---|
| Salidas (válvulas, bomba) | `/status.sensors.digital_outputs` (`rutas/sistema.py`) | Ya publicado; son las bobinas leídas del módulo E/S |
| Presiones y temperaturas | `/status.sensors` | Ya publicado |
| Conexión y vigencia | `/status.card_connected`, `estado_modulo_es` | Ya publicado |
| Qué canales tiene el equipo | `io_names.filtrar_por_perfil` | Existe, pero solo sale por `/io/channels`, que exige técnico o ingeniero |

Conclusión: el control no se toca y el backend tampoco. Como el diagrama es solo para técnico e ingeniero (DTB-11), `/io/channels` ya sirve con sus roles actuales.

## 3. Diseño propuesto

- **DTB-01, estados de un tramo:** gris = sin fluido; color tenue = línea con presión, quieta; color pleno con puntos en movimiento = circulando. El HMI de referencia solo distingue dos.
- **DTB-02, avance:** al abrir una válvula el color avanza por la tubería en el sentido del flujo; al cerrar se desvanece.
- **DTB-03, cámara y chaqueta:** la chaqueta se tiñe según su presión (o se llena de agua en el enfriamiento de líquidos); dentro de la cámara la densidad del vapor sigue la presión medida. La carga cambia entre paquetes y botellas según `tipo_carga`.
- **DTB-04, colores:** válvula abierta en verde; vapor, escape, vacío, aire comprimido, aire filtrado y agua con color propio. Ninguno usa los tres colores de alarma (`alarmaAlta`, `alarmaMedia`, `alarmaBaja`). Se agregan a `Tema/Colores.qml` en claro y oscuro.
- **DTB-05, honestidad del dato:** el diagrama muestra la **salida activada**, no la posición real de la válvula, que el equipo no mide. El detalle lo dice.
- **DTB-06, sin datos:** sin conexión o con datos vencidos, todo queda atenuado y punteado, con «—». Nunca se congela el último estado.
- **DTB-07, según el equipo:** los elementos que el perfil o la asignación de E/S no tienen no se dibujan (una puerta, sin bomba, sin chaqueta, función «Sin puerto»).
- **DTB-08, avisos:** el panel de fin de ciclo y los avisos críticos siguen teniendo prioridad y cierran la pantalla completa, igual que con la gráfica.
- **DTB-09, horizontal:** en 1920x1200 la columna de la gráfica mide unos 690 px; el mismo dibujo dejaría los textos en unos 11 px. Ahí necesita una distribución propia (o abrir siempre en pantalla completa). Su mockup se aprueba aparte.
- **DTB-10, dos drenajes (Cristian Cubides, 22-dic):** el criterio es el contacto con la carga. **Drenaje 1, con contacto:** salida de la bomba de vacío y descompresiones de cámara (rápida y lenta). **Drenaje 2, sin contacto:** descompresión de chaqueta, salida de agua del intercambiador y demás líneas sin contacto con la carga. Los dos circuitos nunca se unen en el dibujo. El sensor de temperatura de drenaje está en el Drenaje 2 (P-06).
- **DTB-11, quién lo ve (Cristian Cubides, 22-dic):** solo con sesión de técnico o ingeniero. Sin sesión o con otro rol, el selector «Gráfica | Tubería» no aparece y la pantalla queda como hoy. Propuesta: al cerrarse la sesión, también por inactividad, la vista vuelve sola a la gráfica y se cierra la pantalla completa.
- **DTB-12, intercambiador (Cristian Cubides, 22-dic): opción B, tubos y deflectores.** El vapor entra rojo y cambia a azul al cruzar los tubos de agua; sin agua sale rojo. El color representa el estado de las salidas (vacío y agua), no una temperatura medida.
- **DTB-13, chaqueta (Cristian Cubides, 22-dic):** el vapor y el agua entran por un mismo colector, unido a la chaqueta en dos puntos, los dos por la parte superior; cada uno llega por su ramal con su válvula.
- **DTB-14, salida de cámara (Cristian Cubides, 22-dic):** una sola salida; el vacío y las descompresiones se separan de ella en una T.
- **DTB-15, pantalla completa:** se abre con el botón de ampliar y se cierra con «CERRAR», como la gráfica. En vertical (1200x1920) lleva distribución propia, cerca de 1,4 veces más grande, con las lecturas de cámara y chaqueta al lado: el dibujo apaisado casi no ganaría tamaño.
- **DTB-16, puertas (Cristian Cubides, 22-dic):** solo como texto, en un recuadro por puerta. La posición física de cada entrada va en un «diagrama de entradas» aparte, idea para más adelante en la 1.1, sin desarrollar.
- **DTB-17, presión del empaque (por aprobar en el mockup):** en el recuadro de cada puerta, valor de `/status.sensors.pressure.empaque_N` (ya publicado, en las unidades del equipo) y estado: «Empaque sellado» con lectura >= `presion_empaque` (300 kPa de fábrica), «Empaque liberado» con lectura <= `vacio_empaque` (30 kPa), solo «Empaque» entre los dos, «—» sin dato vigente. Solo en puertas con empaque inflable (guillotina, `door_type` avanzada); `sensores_empaque` hoy incluye todo tipo distinto de `simple`, así que la condición debe ser que la puerta defina `ai.presion_empaque` (`devices/factory`). Sin ramales nuevos. Los umbrales se deben leer de la configuración, no fijarlos en la pantalla; confirmar al implementar cómo los obtiene la pantalla. Es una indicación: en ciclo, el fallo por empaque sigue siendo PUE-03 (60 % de `presion_empaque`).
- **DTB-18, lectura del dibujo:** cruces de tubería con arco; el vapor ya enfriado tiene color propio, distinto del agua; leyenda de colores en pantalla.

- **DTB-19, agua de la bomba de vacío (Cristian Cubides, 22-dic):** la bomba no toma el agua de la red, sino de un tanque de reserva pequeño que la red llena con un flotador mecánico. La válvula «Agua bomba» (`agua_bomba`, DO 18) va justo a la salida del tanque, entre este y la bomba. El dibujo del tanque es fijo: el software no mide su nivel ni sabe cuándo entra agua, así que el tramo red-tanque nunca se pinta «circulando» y la red no se activa con esa válvula. La protección por falta de agua es por hardware (flotador en la bobina del contactor); la entrada digital `agua_bomba` existe en el código, pero solo cuenta si el perfil la declara cableada.

## 4. Implementación propuesta (tras aprobar)

1. **Topología como datos** (`ui_qml/domain/diagrama_tuberia.py`): lista de tramos {fluido, trazo, salidas que lo hacen circular, condición de presión}. Función pura `estado_tramos(status, canales)`, probable sin Qt.
2. **Componentes QML:** `DiagramaTuberia.qml`, `TramoTuberia.qml` (`QtQuick.Shapes`), `ValvulaDiagrama.qml`, `CamaraDiagrama.qml`. Textos es/en.
3. **Integración** en `PantallaCicloEnCurso.qml` con `SelectorSegmentos.qml`. La animación se detiene si la vista no es visible.
4. **Verificación:** pruebas del dominio por fase y por perfil, capturas claro/oscuro vertical y horizontal, y CPU del proceso de interfaz en el PC de la estación con las dos pantallas.

Esfuerzo: M. Banco: comparar cada salida, una por una en modo prueba, con el tramo que se pinta.

## 5. Riesgos (primera estimación, sin aprobar)

| Riesgo | Control |
|---|---|
| El operador toma «abierta» como posición real y no busca una válvula trabada | DTB-05; las alarmas de proceso no cambian |
| Dibujo distinto a la tubería real: diagnóstico equivocado | Topología confirmada por Cristian Cubides y verificación en banco |
| Un pulso más corto que el periodo de consulta no se ve | Declararlo; el lazo trabaja a 0,5 s y los pulsos se configuran en segundos |
| La animación carga la interfaz | Se detiene oculta; medir en banco |

## 6. Preguntas para Cristian Cubides

1. **P-01. Respondida (22-dic):** las descompresiones de la cámara no pasan por el intercambiador; van directo al Drenaje 1. Por el intercambiador pasa solo la línea de vacío. Corregido en el mockup.
2. **P-02. Respondida:** la bomba descarga al Drenaje 1.
3. **P-03. Respondida (22-dic):** entran por la misma conexión, unidos en una T, cada uno con su válvula. Así está dibujado.
4. **P-04. Respondida:** la chaqueta va al Drenaje 2, separado del de la cámara.
5. **P-05. Respondida (22-dic):** solo técnico e ingeniero (DTB-11).
6. **P-06. Respondida (22-dic):** el sensor está en el Drenaje 2, el del agua que sale del intercambiador. El Drenaje 1 no tiene sensor y se calienta demasiado: pendiente aparte, para después (otro sensor u otra solución), fuera de este plan.
