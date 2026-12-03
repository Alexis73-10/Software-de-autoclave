# CB-01: inventario del correo (antes de COR)

Fecha: 3-dic-2026. Rama `correo-brevo` desde `dev` (d32b9514).

## Puntos que armaban o enviaban correo

| Punto | Archivo | Qué hacía | Con COR |
|---|---|---|---|
| Configuración | `ui_qml/exportacion/config_correo.py`, `config/correo.json`, `config/plantillas/correo_neutro.json` | Cuenta Gmail, `smtp.gmail.com:587`, contraseña en keyring `Especifika-Autoclave-Email` | Brevo: remitente, nombre, responder a, destinos; clave en keyring `Especifika-Autoclave-Brevo` |
| Envío | `ui_qml/exportacion/correo.py` | `smtplib` con STARTTLS, `ResultadoEnvio` por destinatario | `Mensaje` y `enviar(config, mensaje)` sobre `services/domain/correo/brevo.py` |
| Historial y Reportes (UI) | `ui_qml/bridge/acciones_ciclos.py` (`enviarCorreo`, `enviarResumen`, `enviarConsolidado`, `_validar_envio`, `_enviar_mensaje`) | SMTP, aviso por destinatario aceptado/rechazado | Brevo, asunto D6, aviso D5, códigos CB-07 |
| Selector de destino | `qml/Componentes/SelectorDestino.qml`, `MenuPrincipal.qml`, `Reportes.qml` | Elegir guardados o escribir uno a mano (con sesión) | Sin cambio |
| Bitácora de envíos | `backend/rutas/reportes.py` `POST /email/sent` | `correo_enviado` con aceptados/rechazados | `correo_enviado` (con `message_id`) o `correo_fallido` (con el código) |
| Configuración del equipo | `backend/rutas/reportes.py` `GET/PUT /email/config`, `core/runtime/config_correo_equipo.py`, `backend/context.py` | Interruptor y destinatarios; `servidor`, `puerto`, `contrasena_configurada` | Igual, con `proveedor`, `remitente`, `responder_a`, `clave_configurada` |
| Correo de prueba | `backend/rutas/reportes.py` `POST /email/test` | Un `EmailMessage` por destinatario guardado | Un solo envío por Brevo a todos los guardados |
| Pantalla Conectividad | `ui_qml/controllers/conectividad_controller.py`, `qml/Pantallas/OpcionesConectividad.qml` | Remitente, servidor, «Contraseña del servidor» | Proveedor, clave del equipo, «Cargar clave» y «Borrar clave» |
| AutoclaveSettings | `ui_pyside/views/ciclos.py` (`_EmailDialog`, `_send_email`) | SMTP con cuenta propia en QSettings | Deshabilitado con su texto (DEP-01, decisión pendiente) |
| Arnés | `ui_qml/historial_ejemplo.py`, `tools/demos_qml/prueba_menu_principal.py` | Doble que devolvía `ResultadoEnvio` | Doble que devuelve `brevo.Resultado` |
| Entrega neutra | `tools/verificar_entrega_neutra.py`, `packaging/*.spec` | Plantilla sin remitente | Acepta solo el remitente de Especifika |

## Referencias a `smtplib`, servidor, puerto y keyring

`smtplib`: `ui_qml/exportacion/correo.py`, `ui_qml/bridge/acciones_ciclos.py`, `backend/rutas/reportes.py`, `ui_pyside/views/ciclos.py` (todas retiradas). `servidor`/`puerto`: `config_correo.py`, `correo.json`, `reportes.py` (`_correo_dto`), `conectividad_controller.py` (retiradas). Keyring `Especifika-Autoclave-Email`: `config_correo.py`, `ui_pyside/views/ciclos.py` (ya no se leen; la entrada no se borra, CB-05). Pruebas: 25 archivos de `tests/` (ver el informe).
