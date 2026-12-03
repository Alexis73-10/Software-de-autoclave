# Correo de ciclos por la API de Brevo (COR): informe

Fecha: 3-dic-2026. Rama `correo-brevo` desde `dev` (d32b9514). Decisiones D1–D6 de Cristian Cubides (3-dic) en `docs/mis_plans/prompt_claude_code_correo_brevo.md`. Riesgos HAZ-COR-01..06 (borrador), trazabilidad REQ-138 y REQ-139, banco: bloque COR (COR-B1..B7).

**Desvío del prompt, decidido por mí:** el prompt dice «no unir a `dev` ni compilar». Cristian Cubides pidió el mismo día que el correo quede en la 1.0 y que, al terminar, se compile y se copie a la USB. Por eso la rama se une a `dev` cuando las pruebas pasan y entra en la beta.13.

## Lo hecho

| Paso | Resultado |
|---|---|
| CB-01 | Inventario en `inventario.md`. |
| CB-02 | Causa del 20-oct (abajo) y pruebas de regresión del destinatario escrito a mano (solo, y con los guardados) contra el camino nuevo: `tests/test_cor_acciones.py::test_cb02_*` y `tests/test_dr_h06_correo_manual_punta_a_punta_qml.py` (teclado y selector reales). |
| CB-03 | `services/domain/correo/brevo.py`: `urllib`, TLS verificado con el almacén del sistema, timeout 20 s, encabezados `api-key`/`content-type`/`accept`, cuerpo con `sender`, `to` sin repetidos, `replyTo`, `subject`, `htmlContent`, `textContent`, `attachment` en base64, sin `bcc`. 201 con `messageId` = enviado; `sin_red`, `clave_invalida` (401/403), `rechazado` (400 y otros 4xx, sin reintento), `limite` (429), `proveedor` (5xx o 201 sin `messageId`), más `adjunto_grande` y `sin_clave`. Dos reintentos (2 y 4 s) ante 429/5xx, sin pasar de 20 s en total. En el log solo destinatarios, asunto, tamaño del adjunto, código, `messageId` e intentos. Sin dependencias nuevas (no hay SOUP nuevo). |
| CB-04 | `config/correo.json` y la plantilla neutra con el formato pedido; clave en keyring `Especifika-Autoclave-Brevo`; `configurado` = envío activo + remitente + clave; `correo_equipo.json` igual. `tools/verificar_entrega_neutra.py` acepta solo el remitente de Especifika. |
| CB-05 | Un solo camino (`ui_qml/exportacion/correo.enviar`) para la UI y el backend; `smtplib` fuera de `src/autoclave`. `ui_pyside`: el botón de correo de AutoclaveSettings ya no envía y dice que el envío se hace desde la pantalla principal (decisión pendiente, DEP-01). La entrada vieja del keyring no se borra. |
| CB-06 | Asunto «Ciclo 000123 Completado - SN260001» (varios: «Ciclos 000123 Completado, 000124 Fallo - SN…», hasta 5 y «y N más»), con la serie original en automatización; cuerpo con programa, fecha y resultado de cada ciclo, la carga (RCB) como ya iba, y el aviso D5 al pie. Versión HTML simple del mismo texto. Resumen y consolidado conservan su asunto (no tienen resultado de un ciclo). |
| CB-07 | Avisos `correo_brevo.error_*` (es/en, los tres pedidos con el texto exacto); el correo de prueba de Conectividad usa el mismo camino y códigos (502 `correo_<código>`); bitácora `correo_enviado` con `message_id` y `correo_fallido` con el código, en la categoría de `correo_enviado` (sistema). |
| CB-08 | `PUT /email/key` y `POST /email/key/delete` (solo ingeniero, reautenticación con `dependencias.reautenticar`, fuera de ciclo, cuerpo validado sin repetir lo recibido); bitácora `correo_clave_cambiada`/`correo_clave_borrada` (configuración) sin el valor. Opciones › Conectividad: estado «Configurada / No configurada», «Cargar clave» (clave oculta y luego la contraseña, `abrirAlfanumericoAccion`), «Borrar clave» con `ModalConfirmacion`; el admin solo ve el estado. |
| CB-09 | `services/domain/correo/uso_mensual.py`: hilo `correo-uso-mensual` del backend (arranca con el arranque, espera 5 min y revisa cada 6 h); consulta `GET /v3/smtp/statistics/aggregatedReport?days=1` cada 30 días (fecha en `data/correo_uso.json`); sin clave no consulta ni anota; solo log. |
| CB-10 | `tests/test_cor_brevo_transporte.py`, `test_cor_acciones.py`, `test_cor_backend.py`, `test_cor_uso_mensual.py`, `test_cor_paso10_sin_autoplay.py`, más las pruebas anteriores adaptadas (abajo). |
| CB-11 | Riesgos, trazabilidad, banco, sección en `CLAUDE.md` y este informe. |
| Extra | Paso 10 de la estación: sin reproducción automática al conectar una USB (pedido de Cristian Cubides del 3-dic). |

## Causa de la falla del 20-oct

Con el código del 3-dic la falla no se reproduce: las pruebas del destinatario escrito a mano (solo, y con los guardados) pasaban con el camino SMTP (diagnóstico del 2-nov) y pasan con el nuevo. La causa ya estaba en `docs/informes/dashboard_reportes/F_diagnostico_correo.md` y se confirma:

1. **Causa raíz (corregida el 22-oct, `6a264a0d`, C2 de la tanda 7):** el teclado entrega lo escrito en vivo y el selector de entonces tomaba cada entrega como la elección. La primera dirección parcial con forma válida («juan@gmail.c») salía al servidor; las teclas siguientes se descartaban porque la acción ya estaba ocupada, y el aviso verde nombraba esa dirección parcial. La dirección completa nunca llegaba.
2. **Por qué «no llega aunque diga enviado» podía seguir pasando con SMTP:** Gmail acepta el `RCPT TO` de una dirección inexistente o mal escrita y luego devuelve el rebote al buzón del remitente; el equipo solo veía la aceptación. Con Brevo pasa lo mismo después del 201, pero el rebote queda en el panel de Brevo (registros por `messageId`) y el `message_id` va a la bitácora para buscarlo.
3. **Por qué hoy «los correos no funcionan» (causa probable, no verificada en el equipo):** el envío dependía de una contraseña de aplicación de la cuenta Gmail del equipo, guardada en el keyring de cada PC. La entrega neutra (D9-7) va sin remitente ni contraseña y la pantalla no tenía cómo cargarla, de modo que un equipo instalado quedaba «Correo no configurado». Con COR la clave la carga el ingeniero desde la pantalla.

Una prueba que «falle antes de corregir» (CB-02) solo era posible con el selector de antes del 22-oct; esa comprobación ya se hizo el 2-nov (informe citado) y no se repite.

## Tope del adjunto

La referencia de la API (`developers.brevo.com/reference/send-transac-email`) no fija un tamaño. El centro de ayuda de Brevo («Add an attachment to a transactional email», `help.brevo.com/hc/en-us/articles/4402811730962`) pide adjuntos de menos de 4 MB y un correo transaccional de 20 MB como máximo con el contenido. Se rechaza antes de enviar un adjunto de más de 4 MB con «No se pudo enviar: el adjunto supera 4 MB. Envíe menos ciclos a la vez». El consolidado de 200 ciclos (`MAX_CICLOS_CONSOLIDADO`) puede pasar de 4 MB: en ese caso se avisa y no se envía.

## Paso 10 de la estación: USB sin reproducción automática

`tools/estacion/10_sin_reproduccion_automatica.ps1` fija con respaldo (`Set-RegValor`) `NoDriveTypeAutoRun` = 255 y `NoAutorun` = 1 en `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer` y `NoAutoplayfornonVolume` = 1 en `HKLM\SOFTWARE\Policies\Microsoft\Windows\Explorer`; su inverso restaura los valores. El Setup lo aplica sin casilla en todos los modos (instalación, actualización y Reparar: `AplicarSinAutoplay`, después del 09), lo anota como `Paso10` y el desinstalador lo revierte primero. Así el PC del autoclave lo recibe al instalar la beta.13 como actualización. Se compila con ISCC en `tests/test_act_setup_ciclo.py`.

## Pruebas anteriores

Borradas por no tener objeto (SMTP y resultado por destinatario): `tests/test_correo_ciclos.py`, `tests/test_c2_correo_destinatarios.py`, `tests/test_u8_correo_rechazo_parcial_qml.py` y el doble `tests/helpers/smtp_falso.py`. Adaptadas al modelo nuevo: ver la lista del commit (configuración, puente de acciones, C2, O2g, REP-13, entrega neutra, DR-H06 y las pantallas que usaban los textos retirados).

## DECISIÓN SIN CONFIRMAR

1. Texto del aviso D5 (es/en, `exportacion.aviso_automatico`).
2. Tope del adjunto de 4 MB (ayuda de Brevo; la API no lo publica).
3. Un ciclo NO CONFORME registrado antes de la tanda 21 sale en el asunto como «referencia sin verificar» (DR-H01 prohíbe «conforme»); el aviso completo sigue en el cuerpo.
4. Hasta 5 ciclos nombrados en el asunto y «y N más».
5. La consulta mensual: estadísticas agregadas de 1 día, revisión cada 6 h, primera a los 5 min del arranque; un fallo cuenta como intento (reintenta a los 30 días). Hasta COR-B5.
6. Un 403 de Brevo se trata como `clave_invalida` (igual que 401), y cualquier 4xx distinto de 401/403/429 como `rechazado`.
7. Resumen y consolidado conservan su asunto actual (no tienen resultado de un ciclo).
8. La clave se pide oculta en el teclado en pantalla; si el teclado no acepta pegar, hay que escribirla (≈90 caracteres). Ver pendientes.

## Pendiente de Cristian Cubides

- Banco COR-B1..B7 (sobre todo B1 bandeja de entrada y no spam, B5 último uso en Brevo, B7 USB).
- Cargar la clave de cada equipo (una por equipo, de Brevo) en Opciones › Conectividad como ingeniero.
- `ui_pyside` (AutoclaveSettings): adaptar el botón de correo a Brevo o retirarlo (DEP-01).
- Cómo llevar la clave al equipo sin escribirla a mano en el teclado en pantalla (por ejemplo, un archivo en la USB que se lea y se borre, como la contraseña web del módulo).
- Revisión de seguridad independiente de HAZ-COR-01..06.
