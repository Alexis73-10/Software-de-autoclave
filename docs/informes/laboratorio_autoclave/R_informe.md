# LAB: conexión del lector de la ventana «Carga» con el Software de laboratorio (núcleo para la demo, 2-dic-2026)

Rama `laboratorio-autoclave` (worktree `codigo_autoclave_lab`, creada desde `dev`). Solo commits: sin merge a `dev`, sin push y sin compilar. Riesgos HAZ-LAB-01..06 (borrador) en `docs/riesgos/registro_riesgos.md`; trazabilidad REQ-134..REQ-137 en `docs/riesgos/matriz_trazabilidad.md`.

Decisiones de Cristian Cubides (2-dic) aplicadas:

1. Solo el núcleo para la demo (lo que queda fuera está en la §7).
2. La convivencia es por prefijo. Una lectura con prefijo de laboratorio es una unidad: formato y Luhn locales, cantidad 1 y sin repetir en el mismo ciclo, y luego se verifica con el servidor. Todo lo demás sigue la regla de RCB tal como hoy. Con el laboratorio deshabilitado no cambia nada.
3. Los rechazos avisan, no bloquean. Un error de formato, Luhn o lote deja la lectura fuera, con mensaje local. Un rechazo del servidor deja la fila en rojo con el motivo y una advertencia en ámbar. La fila se puede quitar; si se deja, el ciclo arranca igual.
4. La red nunca detiene la producción. La lectura no espera a la red y, sin conexión, la fila queda «sin verificar» y el ciclo arranca.

## 1. Qué se hizo

### Backend: `src/autoclave/core/runtime/laboratorio/`

Es un paquete nuevo. No toca el control, la máquina de estados, las fases, las salidas ni la seguridad de la cámara.

- **`identificador.py`.** Reglas puras del identificador: `PREFIJO-NNNNNNND`, con prefijo de 2 a 5 letras, 7 dígitos y un dígito de control Luhn que duplica desde el dígito de la derecha. Ejemplo: `LV-00000018`.
  - Normaliza la lectura (quita espacios de los extremos y pasa a mayúsculas).
  - `es_de_laboratorio()` decide la convivencia por prefijo: el texto empieza con `P-` o con `PL-`.
  - `analizar()` devuelve el motivo local: `formato`, `control`, `lote` (código de lote `PL-`) o `prefijo`.
- **`configuracion.py`.** Lee `laboratorio.json` (ver la §3). El archivo ausente, ilegible o con un campo inválido equivale a deshabilitado y no da error de arranque. El token tiene `repr=False` y nunca sale en `publico()` ni en los motivos de invalidez.
- **`cliente.py`.** Cliente HTTP con `urllib`, así que no suma SOUP.
  - Va sin proxy y con tiempos cortos.
  - Cualquier código HTTP da `Respuesta(status, datos)`.
  - Sin respuesta lanza `SinConexion` con el motivo `sin_red`, `tiempo_agotado` o `respuesta_ilegible`.
  - El token solo va en la cabecera `Authorization: Bearer`.
- **`cola.py`.** Guarda `laboratorio_envios.json` en la carpeta `data` con escritura atómica y tiene tres listas:
  - `abiertos`: ciclos enlazados que aún no terminan, con sus unidades.
  - `cola`: un PUT por ciclo; el más nuevo reemplaza al anterior en su lugar.
  - `rechazados`: tope de 200.
  - Un archivo ilegible se aparta como `.ilegible`. Si falla la escritura, queda en el log y el estado sigue en memoria.
- **`envio.py`.** Arma el cuerpo de `PUT /ciclos/{equipo}/{numero}`: programa, operador, inicio y fin con zona horaria, resultado, `sin_verificar` y las unidades con `orden`, `resultado_local` y `sin_verificar`. El resultado se mapea así:
  - COMPLETADO, CANCELADO e INTERRUMPIDO pasan igual.
  - Cualquier otro (FALLO, EMERGENCIA, NO CONFORME, vacío…) se envía como FALLO.
- **`servicio.py` (`ServicioLaboratorio`).**
  - `verificar` hace primero la validación local y luego `POST /verificar` con un tiempo corto (2 s). Sin respuesta, el resultado es `sin_conexion`. El resultado queda en caché 4 h por identificador. El `resultado_local` de cada unidad del ciclo sale de esa caché, no de lo que mande la UI.
  - `registrar_inicio` no usa la red ni lanza nunca. Deja un inicio pendiente.
  - El hilo trabajador `laboratorio` hace lo siguiente:
    1. Enlaza el pendiente con la primera fila nueva de `ciclos` que cumpla `fecha_inicio >= inicio − 2 s` y no esté ya enlazada. De esa fila toma el número de ciclo del ticket, el programa, el operador y el inicio.
    2. Encola el PUT `EN_CURSO`.
    3. Revisa los ciclos abiertos cada 5 s. Cuando uno tiene `fecha_fin` (entrega, confirmación o cierre como interrumpido al arrancar), encola el PUT final.
    4. Envía la cola con espera creciente de 2 a 60 s.
    5. Consulta `GET /estado` cada 30 s.
  - Las respuestas del envío se tratan así:
    - 2xx: enviado.
    - 409 o 422: pasa a rechazados, con aviso en el log y sin reintento.
    - 401 o 403: marca de credencial rechazada y se reintenta.
    - Otro código o sin red: reintento.
  - Si el pendiente no se enlaza en 120 s, se descarta con aviso en el log.

### Backend: rutas y arranque

- `backend/context.py` crea la propiedad `laboratorio` de forma perezosa: lee la configuración de `app_root()/data`. Una configuración inválida deja un aviso en el log, sin el token.
- `backend/rutas/laboratorio.py` agrega dos rutas:
  - `GET /laboratorio/estado`, sin rol.
  - `POST /laboratorio/verificar`, con cuerpo `{identificador ≤128, borrador_id ≤64}`.

  Con el laboratorio deshabilitado responden 409 `laboratorio_deshabilitado`. Están registradas en `server.py`. El hilo arranca en `iniciar_arranque`, dentro de un `try` que nunca detiene el arranque.
- En `backend/rutas/ciclo.py`, `start_cycle` llama a `_registrar_laboratorio(body)` después de aceptar y auditar el inicio, fuera del lock. Lee `body["laboratorio"]["unidades"]` y nunca falla el inicio.
- La base de rutas `docs/informes/tanda15/base/` se regeneró con solo adiciones (`rutas.json` y `openapi.json`), y la docstring de `tests/test_t15_rutas_equivalentes.py` trae la entrada LAB.

### UI (ventana «Carga» de Preciclo)

- **`ui_qml/domain/registro_carga.py`.**
  - `BorradorCarga` suma `prefijos_lab`, `unidades_lab`, `solo_laboratorio` y `por_verificar`.
  - Una lectura con prefijo de laboratorio va a `_leer_unidad_lab`. Si tiene un error local, no entra y muestra el aviso `laboratorio.aviso_*`. Si se repite, se rechaza con `laboratorio.aviso_repetida`. Si es válida, entra con cantidad 1 en «verificando».
  - `aplicar_verificacion` lleva la unidad a uno de estos estados: `verificada`, `advertencia` (ámbar), `rechazo` (rojo) o `sin_verificar`.
  - También suma `quitar_unidad` y `unidades_para_inicio`.
  - Las unidades no son el lote ni los elementos de RCB: `para_inicio()` no cambia.
- **`ui_qml/bridge/registro_carga_qml.py`.**
  - `actualizarLaboratorio` consulta `GET /laboratorio/estado` en un hilo.
  - Cada lectura de laboratorio lanza su `POST /laboratorio/verificar` en un hilo, con tope de 12 s del lado de la UI, y la lectura nunca espera.
  - Suma las propiedades `laboratorioHabilitado`, `laboratorioConexion`, `laboratorioTexto`, `soloLaboratorio` y `totalLaboratorio`, el slot `quitarUnidad` y `laboratorio_para_inicio()` (`{borrador_id, unidades}`).
  - El `borrador_id` es nuevo en cada borrador.
- `ui_qml/bridge/comandos_ciclo.py` y `cliente/ui_service_backend.py` mandan `laboratorio` junto a `carga` en el mismo `POST /cycle/start`.
- **`Componentes/VentanaCarga.qml`.**
  - Muestra un indicador de conexión: verde conectado, ámbar sin conexión, rojo credencial rechazada y gris comprobando. La conexión se refresca cada 10 s con la ventana abierta.
  - Cada fila de laboratorio muestra el identificador y un chip con el estado. La fila va en rojo si hay rechazo y en ámbar si hay advertencia, y tiene el botón «Quitar» en lugar de «−1».
  - El total suma «· N unidades de laboratorio».
  - Si la ventana solo recibe unidades de laboratorio, oculta los pasos de RCB.
  - Usa solo colores ya existentes de `Tema/Colores.qml`.
- En `Pantallas/PantallaPreciclo.qml`, el botón «Carga» aparece también con el laboratorio habilitado, aunque el programa no registre la carga.
- Hay textos es/en en la sección `laboratorio` y la clave `accesible.ventana_carga_quitar_unidad`.

Capturas offscreen de la ventana con las cinco situaciones: `ventana_carga_lab_0.png` (tema claro) y `ventana_carga_lab_1.png` (tema oscuro), en esta carpeta.

## 2. Archivos

- **Nuevos.**
  - `src/autoclave/core/runtime/laboratorio/{__init__,identificador,configuracion,cliente,cola,envio,servicio}.py`.
  - `src/autoclave/backend/rutas/laboratorio.py`.
  - `tests/helpers/laboratorio_falso.py`.
  - `tests/test_lab_identificador.py`, `test_lab_cliente_cola.py`, `test_lab_servicio.py`, `test_lab_rutas.py` y `test_lab_ui.py`.
- **Modificados.**
  - Backend: `backend/context.py`, `backend/server.py` y `backend/rutas/ciclo.py`.
  - Cliente y UI: `cliente/ui_service_backend.py`, `ui_qml/domain/registro_carga.py`, `ui_qml/bridge/registro_carga_qml.py` y `ui_qml/bridge/comandos_ciclo.py`.
  - QML: `Componentes/VentanaCarga.qml` y `Pantallas/PantallaPreciclo.qml`.
  - Textos: `i18n/es.json` y `i18n/en.json`.
  - Pruebas y base de rutas: `tests/test_i18n.py` (familias dinámicas), `tests/test_t15_rutas_equivalentes.py` (docstring) y `docs/informes/tanda15/base/{rutas,openapi}.json`.

No se tocó `ticket_formatter.py`, `CycleLogger`, la tabla `lecturas` ni el esquema de `autoclave.db`, porque es lo que toca el trabajo `tirilla-tres-sondas`. Tampoco se tocaron ControlLoop, la máquina de estados, las fases ni las salidas.

## 3. Formato de `laboratorio.json`

Va en la carpeta de datos del programa (`<datos>\data\laboratorio.json`; en desarrollo, `<repo>/data/laboratorio.json`). Para la demo se edita a mano.

```json
{
  "habilitado": true,
  "url": "http://192.168.50.10:8080",
  "equipo": "AC-01",
  "token": "lab_…(el que muestra el Software de laboratorio al dar de alta el autoclave)",
  "prefijos": ["LV"],
  "tiempo_verificar_s": 2.0,
  "tiempo_envio_s": 5.0,
  "estado_cada_s": 30
}
```

Reglas de cada campo:

- `url`: `http(s)://host[:puerto][/ruta]`. El cliente agrega `/api/v1/autoclave/...`.
- `equipo`: de 1 a 32 caracteres ASCII imprimibles.
- `token`: de 8 a 256 caracteres ASCII imprimibles.
- `prefijos`: de 2 a 5 letras, como máximo 10. Si falta, vale `["LV"]`.
- Los tres tiempos son opcionales, con rangos de 0,2 a 10, de 0,5 a 30 y de 5 a 600 s.

Cualquier campo inválido, `habilitado` distinto de `true`, o el archivo ausente o ilegible dejan el laboratorio deshabilitado. En ese caso todo queda como hoy y el log dice el motivo sin el token.

Archivo propio del servicio: `<datos>\data\laboratorio_envios.json` (cola, ciclos abiertos y rechazados). No guarda el token.

## 4. Cómo probar la demo

1. En el Software de laboratorio, desde su repo, haga lo siguiente:
   - Arránquelo.
   - Dé de alta el autoclave (Administración › Autoclaves) y copie el token.
   - Dé de alta unas unidades `LV-…` y, si quiere ver una advertencia, llene una con un lote.
2. En el equipo o en el worktree, escriba `data/laboratorio.json` con la URL, el equipo y el token, y arranque el autoclave.
3. En Preciclo, toque «Carga» y lea con el lector, o con «Escribir código»:
   - Una unidad bien formada se verifica: queda en verde si está bien, en ámbar si tiene una advertencia (sin llenado, vencida, lote vencido) o en rojo si se rechaza (no registrada, dada de baja, en otro ciclo en curso).
   - `LV-00000017` (dígito de control malo) y `LVL-…` (lote) no entran, con aviso.
   - Una segunda lectura de la misma unidad se rechaza.
   - Un código sin prefijo de laboratorio sigue la regla de RCB: es el lote y luego los elementos.
4. Inicie el ciclo. En el laboratorio, el ciclo aparece EN_CURSO con sus unidades a los pocos segundos de que el ciclo exista en la base. Al confirmar o entregar, aparece con el resultado final.
5. Pruebas sin red:
   - Detenga el servidor del laboratorio. Las lecturas quedan «Sin verificar (sin conexión)», el indicador pasa a ámbar y el ciclo arranca.
   - Arranque de nuevo el servidor. El ciclo se envía solo, marcado `sin_verificar`.

**Prueba de punta a punta hecha** contra el servidor real del laboratorio:

- **Cómo se montó.** Corrió desde su repo y su `.venv`, en `127.0.0.1:18080`, con una carpeta de datos temporal propia (`LAB_DATOS`), así que no tocó `datos/` ni `datos_dev/`. Se importó su `crear_app` y se arrancó con `python -B`. El token se creó en esa base temporal por la misma página de administración. No se modificó ni se copió ningún archivo del laboratorio.
- **Resultados de la verificación:**
  - `LV-00000018` (llena) dio `ok`.
  - `LV-00000026` dio `ok` con la advertencia `sin_llenado`.
  - `LV-00000042` dio `desconocida`.
  - `LV-00000017` dio `formato_invalido`/`control`, que es un rechazo local sin red.
- **Ciclo completado.** El ciclo 42 COMPLETADO llegó con sus 3 unidades en orden y `resultado_local` ok/ok/desconocida.
- **Reenvío y cambio de resultado.** El reenvío idéntico dio 200 `sin_cambios`, y el cambio de resultado final dio 409.
- **Sin servidor.** La verificación dio `sin_conexion` y el ciclo 43 FALLO quedó en la cola con `sin_verificar`. Al volver el servidor se envió solo: llegó FALLO con `sin_verificar` = 1 y la unidad con `resultado_local` `sin_conexion`.

Los guiones de esa prueba quedaron fuera del repo, en el scratchpad de la sesión.

## 5. Pruebas

- **Nuevas.** `tests/test_lab_identificador.py` (39), `test_lab_cliente_cola.py` (19, con un servidor HTTP falso local), `test_lab_servicio.py` (20), `test_lab_rutas.py` (7) y `test_lab_ui.py` (26). Esta última cubre el dominio, el puente con un backend falso, el inicio con la carga y las unidades, el cliente y la carga del QML en tema claro y oscuro sin avisos.
- **Subconjunto pedido.** RCB, LAB, `test_arquitectura_capas`, `test_t15_rutas_equivalentes`, `test_tema_oscuro`, `test_sui_accesibilidad`, `test_i18n`, `test_i18n_linea_base`, `test_v8b_textos`, `test_t22_regla_teclado_accion` y `test_sesion_backend`: **603 passed**. Corrida aparte con `test_i1_i18n_backend`: 773 passed.
- **Suite completa.** Ver la §8.

## 6. `DECISIÓN SIN CONFIRMAR`

1. **Las unidades de laboratorio van aparte de la carga de RCB.** Van en el campo `laboratorio` de `/cycle/start`, no son el lote ni los elementos, no se guardan en `autoclave.db` (sin migración) y no salen en la tirilla, el PDF ni el correo. Tampoco cuentan para `registro_carga_obligatorio`: un programa con RCB obligatorio sigue pidiendo lote y elementos.
2. **Ventana solo de laboratorio.** Con el programa en RCB «No» y el laboratorio habilitado, el botón «Carga» aparece y la ventana solo acepta unidades de laboratorio (`laboratorio.aviso_solo_laboratorio`).
3. **Enlace del inicio con el ciclo.** Se hace con la primera fila nueva de `ciclos` dentro de los 120 s, porque así no se toca el `CycleLogger`. Si en ese plazo no aparece la fila, las unidades se descartan con aviso en el log y no se envía nada.
4. **Un ciclo sin unidades de laboratorio no se envía.**
5. **Mapeo del resultado.** Cualquier resultado distinto de COMPLETADO, CANCELADO o INTERRUMPIDO se envía como FALLO.
6. **Sin sesión, el operador** que se envía es el de la fila del ciclo (T30-01).
7. **Tiempos.** Son estos:
   - Verificación: 2 s en el backend y 12 s de tope en la UI.
   - Envío: 5 s.
   - Estado: cada 30 s en el backend, 30 s de refresco en la UI fuera de la ventana y 10 s con la ventana abierta.
   - Espera entre reintentos: de 2 a 60 s.
   - Vigencia de la verificación: 4 h.
   - Máximo de unidades por ciclo: 200.
8. **Respuestas del servidor.** Un 409 o 422 del envío pasa a «rechazados» y no se reintenta: queda en el log y en la cuenta de `/laboratorio/estado`, sin pantalla propia. Un 401 o 403 se reintenta con espera creciente y la ventana muestra «credencial del equipo rechazada».
9. **Cliente sin proxy** (red por cable al laboratorio, D-12) y con `http` permitido. HTTPS funciona si la URL lo trae, sin configuración de certificados.
10. **Releer el lote de RCB no lo suma como elemento.** Es el comportamiento existente; solo quedó marcado.

## 7. Fuera de alcance (decisión 1)

- La marca «sin verificar» en el ticket, el PDF y el correo, y en general cualquier salida impresa de las unidades de laboratorio.
- El paso del Setup para el segundo adaptador Ethernet (red del laboratorio) y la regla del cortafuegos.
- La pantalla de Opciones para configurar la conexión. Hoy es `laboratorio.json` a mano, y el token queda en un archivo de la carpeta `datos`, que Usuarios puede modificar (HAZ-LAB-04).
- Historial y búsqueda por unidad de laboratorio en el autoclave: la trazabilidad vive en el Software de laboratorio.
- Revisión de seguridad independiente y banco.

## 8. Resultado de la suite completa

(ver la línea final, agregada al terminar la corrida)
