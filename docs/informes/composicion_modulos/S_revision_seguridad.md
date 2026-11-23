# Composición de módulos (CMP) — revisión de seguridad y correcciones

Revisión de solo lectura del agente `safety-reviewer` (23-nov) sobre los commits
08966017..62ac0b2c de la rama `composicion-modulos`. Correcciones en el commit
622c81c0 (y los textos de la UI en el commit de las pantallas).

| ID | Sev. | Hallazgo | Estado |
|---|---|---|---|
| SAF-01 | ALTA | D6 fallaba abierto: un código v1 contaba como primera instalación y solo se miraban tres archivos de `data/`; un equipo cableado con el perfil perdido se compactaba. | **Corregido.** `es_reinstalacion` = no es v2 INS; `puede_compactar` exige además sin perfil previo (aunque sea inválido) ni copia apartada, base sin ciclos ni `equipo_instalado` (`DbManager.base_usada`), sin evidencia de cierre de fábrica; error = no compacta. |
| SAF-02 | ALTA | La compactación movía salidas entre grupos de común de los relés (el buzzer de 24 VDC a DO 23). | **Corregido con criterio provisional.** Compactación de DO dentro de cada bloque de 8 relés; el buzzer sigue en DO 25. Cristian debe confirmar el cableado de comunes (HAZ-CMP-08). |
| SAF-03 | ALTA | Los cambios de `asignacion_io.json` se calculaban contra bases distintas; en un arranque bloqueado `/io/composition` reescribía una asignación dañada como vacía. | **Corregido.** Base leída del archivo por defecto; 409 `configuracion_bloqueada` a `/io/assignment` y `/factory` con composición o defecto dañados; `/io/composition` responde 409 `asignacion_invalida` con la asignación ilegible. |
| SAF-04 | ALTA | Sin la asignación por defecto (otro disco, borrado) regía la de fábrica con el cableado compactado; el respaldo mezclaba bases. | **Corregido en parte.** La composición guarda `compactada` (se conserva en cambios posteriores); sin el archivo por defecto en un equipo compactado → CONFIGURACION_INVALIDA; el respaldo lleva `asignacion_completa` y al restaurarlo los cambios se recalculan contra la base del equipo. **Pendiente:** llevar el archivo por defecto y la composición en el respaldo y el paquete de liberación. |
| SAF-05 | MEDIA | La prueba de salidas pendiente se podía perder (lista del contexto vacía en un arranque bloqueado; composición escrita antes que la asignación). | **Corregido.** `_pendientes_tras` une lo pendiente del archivo; en `/io/composition` se escribe primero la asignación. |
| SAF-06 | MEDIA | El origen del movimiento de la calibración era la memoria, no la asignación guardada; el respaldo no trata la calibración por función. | **Corregido en parte.** Origen = asignación guardada; con ella ilegible no se mueve nada y solo se recomienda calibrar. **Pendiente:** restaurar una calibración de respaldo sin su asignación (técnico) la aplica por puerto. |
| SAF-07 | MEDIA | La calibración de fábrica del equipo (`calibracion_fabrica_equipo.yaml`) no viaja: «defecto» de un sensor movido rige el neutro. | **Sin cambio, pregunta a Cristian** (¿P-5 a incluye ese archivo? Hoy solo lo escribe el cierre de fábrica, FAB-06). |
| SAF-08 | MEDIA | Sin `io_enabled` legible la instalación terminaba con un listado vacío y sin prueba de salidas. | **Corregido.** `planear` falla con `io_enabled_vacio` si no hay salidas o sonda de temperatura. |
| SAF-09 | MEDIA | Una calibración podía intercalarse entre el movimiento y el reinicio; un deshacer fallido solo quedaba en el log. | **Corregido.** `_lock_archivos` desde el movimiento hasta detener el lazo (orden `_lock_escritura` → `_lock_archivos` → `_sm_lock`, el de `programas.py`); deshacer fallido → CONFIGURACION_INVALIDA y bloqueo. |
| SAF-10 | MEDIA | Una función nueva en una actualización dejaba todo equipo compactado bloqueado. | **Corregido.** Va a su puerto de fábrica si está libre en su grupo; si no, `defecto_incompleto`. |
| SAF-11 | BAJA | Detección de composición de un intento anterior publicada como vigente. | **Corregido.** Se limpia al iniciar cada intento de conexión. |
| SAF-12 | BAJA | Las lecturas extra de esclavos no se cortaban con `stop()`. | **Corregido.** |
| SAF-13 | BAJA | Deshacer no atómico; el registro `.jsonl` no anota la reversión. | **Corregido en parte** (deshacer atómico); la reversión no se anota en el `.jsonl`. |
| SAF-14 | BAJA | El asistente valida contra la capacidad global, no la planeada. | Latente mientras rija la compuerta; anotado para el levantamiento. |
| SAF-15 | BAJA | `aplicar()` no volvía a comprobar D6; sin huella del listado confirmado. | **Corregido en parte** (D6 al aplicar); sin huella del listado. |
| SAF-16 | BAJA | `en_catalogo` no es «admitida». | **Corregido.** `admitida` en el resultado de `configurar-modulo`. |

Preguntas abiertas de la revisión (a Cristian): 1) cableado y tensión de los comunes de los relés por grupo de 8 (SAF-02); 2) ¿el procedimiento de servicio admite reinstalar con v1 o INS un equipo anterior? (SAF-01, hoy no compacta); 3) ¿la sección `calibration.factory` es igual por canal en todo equipo? (movimiento de la sección factory frente a `calibracion_otro_enlace`); 4) ¿P-5 (a) incluye `calibracion_fabrica_equipo.yaml`? (SAF-07).
