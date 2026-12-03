# Tanda correo_brevo: envío de ciclos por correo con la API de Brevo

Autor de las decisiones: Cristian Cubides (3-dic-2026). Lee CLAUDE.md antes de empezar.
Trabajo sin supervisión: lleva `docs/informes/correo_brevo/estado.md` (paso → Hecho/Pendiente, último commit) al día después de cada commit; al reanudar sigue desde el primer paso pendiente. Último acto: `docs/informes/correo_brevo/CERRADO.txt` (fecha, último commit, resultado de la suite). Si te bloquea algo que necesita a Cristian Cubides, escríbelo igual con `BLOQUEADO:` y el motivo en la primera línea.

Rama `correo-brevo` desde `dev`. No unir a `dev` ni compilar: entrega no compilada.

## Contexto

Hoy el correo de ciclos sale por SMTP con STARTTLS (`ui_qml/exportacion/correo.py`, `config_correo.py`, `config/correo.json` con una cuenta de Gmail; contraseña en keyring `Especifika-Autoclave-Email`). Hay dos caminos de envío: la UI (`ui_qml/bridge/acciones_ciclos.py`) y el backend (`backend/rutas/reportes.py`, correo de prueba y resúmenes). Falla abierta desde el 20-oct: si el operador escribe un correo a mano, no llega nada aunque el software diga que se envió.

Especifika ya tiene: cuenta de Brevo, dominio `notificaciones.especifika.com` autenticado (DKIM y DMARC), remitente verificado `Especifika <ciclos@notificaciones.especifika.com>`, bloqueo de IP desconocidas desactivado, claves API restringidas a «Emails transaccionales» (una por equipo, sin vencimiento; Brevo la da de baja tras 90 días seguidos sin uso). La clave NO está en el repositorio ni en este prompt.

## Decisiones de Cristian Cubides (3-dic)

- D1 Envío solo manual. Sin red o sin respuesta del proveedor: se descarta, se muestra «No se pudo enviar» con el motivo y queda en la bitácora. Sin cola ni reintentos diferidos.
- D2 La clave API la carga el ingeniero en Opciones › Conectividad, con reautenticación. Nunca se muestra después de guardada (solo «configurada» / «no configurada»), se puede reemplazar o borrar.
- D3 Responder a: `soporte@especifika.com`.
- D4 Sin copia oculta (bcc) a soporte.
- D5 Los correos advierten que es un envío automático y que una respuesta llega a Especifika S.A.S., fabricante del equipo, no a quien lo envió en el hospital.
- D6 Asunto con el resultado real del ciclo (el texto vigente de pantalla y ticket: completado, fallido, cancelado…). Ninguna palabra «aprobado», «conforme» ni «apto» (regla DR-H01).

## Pasos

CB-01 Inventario: todos los puntos que arman o envían correo (UI, backend, prueba de Conectividad, resúmenes de Reportes, `ui_pyside` `_EmailDialog`, `historial_ejemplo.py`) y todas las referencias a `smtplib`, `servidor_smtp`, `puerto` y el servicio de keyring. Guárdalo en `docs/informes/correo_brevo/inventario.md`.

CB-02 Diagnóstico de la falla del 20-oct: reprodúcela con una prueba que falle antes de corregir (destinatario escrito a mano solo, y escrito a mano + guardados). Anota la causa raíz en el informe.

CB-03 Transporte Brevo en un módulo puro (sin Qt), por ejemplo `services/domain/correo/brevo.py`:
- `POST https://api.brevo.com/v3/smtp/email` con la biblioteca estándar (`urllib.request`, TLS verificado con el almacén del sistema, timeout 20 s). Sin dependencias nuevas; si una resulta inevitable, regístrala como SOUP y dilo en el informe.
- Encabezados `api-key`, `content-type: application/json`, `accept: application/json`.
- Cuerpo: `sender` {name "Especifika", email del remitente}, `to` (todos los destinatarios, sin repetidos, sin distinguir mayúsculas), `replyTo` {soporte@especifika.com}, `subject`, `htmlContent` y `textContent`, `attachment` [{name, content en base64}] con el PDF o el ZIP de varios ciclos (como hoy). Sin `bcc`.
- Resultado: 201 con `messageId` = enviado; cualquier otra cosa = no enviado, con un código propio: `sin_red` (DNS, conexión, timeout), `clave_invalida` (401), `rechazado` (400, sin reintentar), `limite` (429), `proveedor` (5xx). Ante 429 y 5xx, hasta 2 reintentos inmediatos (2 s y 4 s) mientras el operador espera; total por debajo de 20 s. Brevo acepta o rechaza el envío entero: ya no hay resultado por destinatario.
- Nunca en logs ni en la bitácora: la clave, el base64 ni el cuerpo. Solo destinatarios, asunto, tamaño del adjunto, código y messageId.
- Antes de enviar, rechaza un adjunto mayor que el tope que publica Brevo (consúltalo en developers.brevo.com y cítalo en el informe) con un mensaje propio.

CB-04 Configuración: `config/correo.json` pasa a `{"proveedor": "brevo", "remitente": "ciclos@notificaciones.especifika.com", "nombre_remitente": "Especifika", "responder_a": "soporte@especifika.com", "destinos": []}` (sin la cuenta de Gmail ni sus destinos). La clave en keyring con un servicio nuevo `Especifika-Autoclave-Brevo`. `ConfigCorreo.configurado` = envío activo + remitente + clave. Un `correo_equipo.json` existente (interruptor y destinatarios) se conserva tal cual.

CB-05 Retiro del camino SMTP: un solo camino de envío (Brevo) para UI y backend; `smtplib` fuera de `src/autoclave` salvo `ui_pyside` si retirarlo rompe DEP-01: en ese caso, adáptalo al módulo nuevo o deja el diálogo de correo de `ui_pyside` deshabilitado con su texto, y anótalo como decisión pendiente de Cristian Cubides. La entrada vieja del keyring no se borra (no es nuestra en equipos ajenos); solo deja de leerse.

CB-06 Contenido (es/en según el idioma del equipo, claves i18n nuevas):
- Asunto: «Ciclo {número} {resultado} - {serie}» (en automatización, la serie original, como el PDF).
- Cuerpo breve con programa, fecha y resultado, y al pie el aviso D5, por ejemplo: «Correo automático enviado desde el autoclave {serie}. Si responde, su mensaje llegará a Especifika S.A.S., fabricante del equipo, y no a la persona que lo envió.» Texto final en `DECISIÓN SIN CONFIRMAR`.
- Sin datos de pacientes. La carga del ciclo (RCB) va como ya va en el PDF.

CB-07 Mensajes al operador (es/en): «Enviado» solo con 201; `sin_red`: «No se pudo enviar: el equipo no tiene conexión a internet»; `clave_invalida`: «La clave de correo del equipo está vencida o anulada. Contacte a soporte de Especifika»; `limite`: «Se alcanzó el límite diario de correos. Intente mañana»; `rechazado`/`proveedor`: textos propios. El correo de prueba de Conectividad usa el mismo camino y los mismos mensajes. Bitácora: `correo_enviado` (con `message_id`) y `correo_fallido` (con el código), en la categoría que ya use `correo_enviado`.

CB-08 Opciones › Conectividad (solo ingeniero, reautenticación): campo para pegar la clave con `abrirAlfanumericoAccion` (regla TEC-ACC), botón Guardar, estado «configurada / no configurada», Borrar con confirmación modal. Ruta de backend de solo escritura (la clave nunca vuelve en un GET), bitácora `correo_clave_cambiada` / `correo_clave_borrada` sin el valor. El admin no ve ni cambia la clave. Textos es/en.

CB-09 Uso mensual de la clave: un hilo del backend, fuera del lazo de control, que una vez cada 30 días (fecha del último intento en `data/`, monotonic no aplica: es calendario) hace una consulta de solo lectura dentro del permiso «Emails transaccionales» (busca en la documentación de Brevo la más liviana, por ejemplo el reporte agregado de estadísticas) para que Brevo no dé de baja la clave por inactividad. Solo log, sin bitácora; un fallo no muestra nada al operador. `DECISIÓN SIN CONFIRMAR` hasta el banco COR-B5.

CB-10 Pruebas (`tests/test_cor_*.py`), con un servidor HTTP falso en 127.0.0.1 o `urlopen` simulado, nunca contra Brevo: cuerpo JSON exacto (sender, to, replyTo, sin bcc, adjunto base64); destinatario a mano solo y con guardados (regresión del 20-oct); 201 con messageId; 400 sin reintento; 401; 429 y 5xx con 2 reintentos; timeout y sin DNS → `sin_red`; «Enviado» imposible sin 201; la clave y el base64 nunca en logs (capturar logging); asunto sin «aprobado/conforme/apto»; aviso D5 en es y en en; GET de configuración sin la clave; solo ingeniero cambia la clave; el hilo mensual respeta los 30 días y no corre sin clave. Suite completa en verde.

CB-11 Documentación: riesgo nuevo en `docs/riesgos/registro_riesgos.md` (el correo es de conveniencia, no reemplaza el registro del equipo; fallo de envío sin efecto en el control; clave en keyring, TLS verificado; clave filtrada → solo permite enviar correos, se anula en Brevo), trazabilidad REQ nueva, banco COR en la hoja de pruebas, sección corta «Correo de ciclos por Brevo (COR)» en CLAUDE.md, e informe `docs/informes/correo_brevo/R_informe.md` con la causa del 20-oct, la lista de `DECISIÓN SIN CONFIRMAR` y lo pendiente de Cristian Cubides.

## Banco (lo hace Cristian Cubides con la clave real)

COR-B1 Envío de un ciclo a una cuenta Gmail y a una Outlook: llega a la bandeja de entrada, no a spam, con el PDF y el aviso D5. COR-B2 Destinatario escrito a mano. COR-B3 Cable de red desconectado: «No se pudo enviar», nada queda en cola. COR-B4 Clave borrada en Brevo: mensaje de clave vencida o anulada. COR-B5 Tras la consulta mensual (forzada), la columna «Último uso» de la clave en Brevo cambia. COR-B6 Responder al correo recibido: la respuesta llega a soporte@especifika.com.
