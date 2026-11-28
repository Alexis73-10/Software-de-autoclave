# Buzzer y paro de emergencia, fallo de arranque y botón «Carga» (27-nov)

Rama `buzzer-arranque-carga` (desde `dev` aab95cd8). Pedido de Cristian Cubides: el buzzer
«se corta» y no reproduce la secuencia con el paro; el arranque falla algunas veces en
«Cargando configuración»; el botón «Carga» de Preciclo debe desaparecer con el registro de
la carga en No. Entrega no compilada; pendiente de banco.

## 1. Buzzer y paro de emergencia

### Causas (verificadas en el código y con simulación)

1. **El patrón avanzaba con el tick del lazo (0,5 s).** `BuzzerPlayer.update()` solo corría en
   el paso 7 de `ControlLoop._tick`; los patrones tienen pasos de 50 ms a 0,8 s. Cada paso
   duraba un tick: los 4 pitidos rápidos de emergencia salían como un encendido/apagado lento
   e irregular y el pitido largo de `BEEP_FALLO` sonaba igual que los cortos.
2. **El ALL_OFF del paro apagaba el buzzer.** `apagar_por_paro()` manda ALL_OFF (32 bobinas en
   0, incluida DO 25) a lo sumo cada 1 s; `_SALIDAS_IGNORADAS_PARO` solo evitaba que el buzzer
   provocara un ALL_OFF extra, no lo sacaba del ALL_OFF.
3. **En CICLO el paro no sonaba.** `buzer_emergencia()` solo se pedía en PREPARACION, PREPARADO
   y FALLA.
4. **Órdenes que se pisaban.** PREPARACION y PREPARADO (sin paro) y la espera de confirmación
   del paro llamaban `buzer_off()` en cada tick sin detener el reproductor: OFF y ON en el
   mismo tick (chasquido/corte de cualquier otro patrón).

### Cambios

- `devices/buzer/buzer.py`: hilo propio (`iniciar_hilo`, 10 ms) que avanza el patrón con su
  tiempo real; `update()` del paso 7 es el **latido** del lazo: sin latido en 1,5 s el hilo
  apaga el buzzer una vez y no lo enciende (lazo detenido, colgado o en modo prueba). Escribe
  solo los cambios. `pausa()` detiene el hilo durante un ALL_OFF y al terminar reescribe el
  estado del patrón. `repeticiones=None` = sin fin, sin hueco entre vueltas. `detener_si()`
  detiene solo un patrón dado. Sin hilo (pruebas que llaman al tick a mano) `update()` sigue
  avanzando el patrón como antes.
- `devices/io/set_io.py`: `buzer_on/off` escriben por `_salida_buzzer` (no pasan por
  `_paro_bloquea`, que nunca bloqueaba el buzzer y mueve estado del paro; sí respetan una
  reasignación sin verificar; el enlace sigue exigiendo tick reciente, MOD-08);
  `buzer_emergencia()` sin fin; `buzer_emergencia_off()`; `reset_all_outputs()` envuelve el
  ALL_OFF en `buzer.pausa()`.
- `services/domain/loop/control_loop.py`: `run()` inicia y detiene el hilo; el paso 7 decide la
  emergencia para todos los estados (`_patron_emergencia`): suena con el paro real en
  cualquier estado (también CICLO) y, fuera de CICLO, con el paro sin datos de entradas (como
  antes); en CICLO, durante la tolerancia de DI vencida, no. Al soltar el paro se detiene solo
  el patrón de emergencia.
- `states/preparacion.py`, `states/preparado.py`, `state_machine.py`: sin `buzer_off()` por
  tick.
- Pruebas: `tests/test_buzzer_hilo_paro.py` (tiempos reales de `BEEP_FALLO` ±60 ms,
  emergencia sin fin, sin latido no suena, pausa del ALL_OFF, reafirmación, CICLO).

### DECISIÓN SIN CONFIRMAR

- **Desgaste de la salida DO 25.** La emergencia son 8 conmutaciones cada 0,55 s (≈15 por
  segundo) mientras dure el paro. Si DO 25 es un relé y no una salida de transistor, se
  desgasta rápido: confirmar el tipo de salida del M31. Si es relé, alargar los pasos a
  ≥ 0,15 s o usar un buzzer con patrón propio.
- **Emergencia sin hueco entre vueltas** (antes la pausa dependía del tick, 0,15–0,6 s).
- **Emergencia en CICLO** (antes no sonaba).
- Tráfico Modbus: hasta ~20 escrituras fc05/s del buzzer con el paro; ver la revisión de
  seguridad.

### Revisión de seguridad (agente `safety-reviewer`, 27-nov)

Sin hallazgos ALTOS. Sin deadlock (orden de candados único: `player._lock` → `_cmd_lock` →
`data_lock`); el ALL_OFF del paro sigue confirmando; MOD-11 no dispara por el buzzer (pasos
< 1 s de tolerancia); quitar `_paro_bloquea` del camino del buzzer no cambia nada; el
reintento de `cargando_configuracion` corre antes de construir el control y es idempotente.

- **SAF-01 (MEDIA/BAJA), corregido:** `iniciar_apagado` (Apagar equipo, reasignación) manda un
  ALL_OFF directo; ahora detiene antes el hilo y calla el buzzer.
- **SAF-04 (BAJA) y pregunta 2, corregidos:** `detener_hilo` deja el buzzer callado y sin
  patrón, y no permite un segundo hilo si el primero no terminó.
- **Pregunta 1, corregida:** el buzzer respeta también los canales de fuente de vapor ausente.
- **SAF-02 (BAJA), sin cambio:** con el paro real dentro de CICLO, la emergencia reemplaza a
  `BEEP_FALLO` y al soltar el paro el aviso de «cámara segura» no se repite (lado seguro).
  Decisión pendiente.
- **SAF-03 (BAJA), sin cambio:** el hilo escribe con el candado del reproductor tomado; con el
  enlace degradado el lazo puede esperar hasta ~0,3 s por tick (antes el lazo hacía esas
  mismas escrituras él mismo). Bajo el margen de 1,5 s de MOD-08.

### Secuencias del buzzer

Hay 3 definidas y 2 en uso: `BEEP_EMERGENCY` (paro), `BEEP_FALLO` (cámara segura tras fallo o
cancelación) y `BEEP_ALARMA` (definida, sin uso: las alarmas no suenan). Propuesta, para
decidir (IEC 60601-1-8, una señal por prioridad): alta (fallo bloqueante / paro), media
(alarma no bloqueante que pide acción), baja o informativa (fin de ciclo exitoso, cámara
entregada). Falta decidir qué alarmas suenan, si se silencian y por cuánto tiempo.

### Banco

1. Paro en PREPARADO: 4 pitidos rápidos continuos, sin cortes cada segundo; ninguna otra
   salida se enciende. 2. Paro durante un ciclo (PREVACÍO y ESTERILIZACIÓN): suena igual.
3. Soltar el paro: el buzzer se calla; tras «Confirmar», nada suena. 4. Fallo o cancelación de
   un ciclo: al llegar a cámara segura, dos cortos y uno largo distinguibles. 5. Modo prueba
   con un patrón sonando: se calla y el buzzer queda manual. 6. Matar el lazo (o el backend):
   el buzzer no queda encendido. 7. Verificar que no aparezca `DISCREPANCIA_SALIDAS` en DO 25.

## 2. Fallo de arranque en «Cargando configuración»

**No se encontró la causa con certeza:** hace falta el `backend.log` de un encendido fallido.
Verificado en el código: la etapa es `cargando_configuracion` (4.ª; la barra en ≈1/3 cuadra);
su fallo es final (sin reintento) y el equipo queda trabado hasta el siguiente encendido, por
eso se ve «a veces»; la pantalla mostraba siempre el texto genérico aunque el backend sabe el
código. No hay un reporte anterior de este fallo en `docs/` ni en el historial de git.

Candidatas (inferencia): error pasajero al leer `global_params.json` o un YAML al encender
(antivirus, indexador) o mientras otro proceso refresca la configuración tras una
actualización (`utils/resources._refrescar_con_respaldo`, sin candado entre procesos).

Cambios:
- **Reintento** de la etapa: 3 intentos con 1 s para `ARR_CONFIG_ILEGIBLE`, `ARR_CICLO_DEFECTO`
  y `ARR_ERROR_INTERNO` (`CONFIGURACION_INVALIDA` es determinista y no se reintenta)
  (`DECISIÓN SIN CONFIRMAR`).
- **Código a la vista:** la fila dice «Fallo de arranque: El arranque no puede continuar
  [ARR_…]» y el detalle dice el código y que el motivo está en `backend.log` de la carpeta de
  datos.
- **Defecto aparte, confirmado con el log del equipo del 7-nov:** `cycles/user/numeros_usados.json`
  se cargaba como programa y degradaba la etapa con `ARR_CICLO_CORRUPTO` en cada encendido.
  Ya no se carga.

Para confirmar la causa: en el próximo fallo, buscar en `datos\data\backend.log`
«Arranque: fallo en cargando_configuracion», «error no previsto en cargando_configuracion»
(con traceback) o «Configuración de fábrica actualizada» en el mismo arranque; con el equipo
trabado, `http://127.0.0.1:8000/arranque` da el código. Pendiente (no hecho): sembrar y
refrescar la configuración en un solo proceso con candado.

## 3. Botón «Carga» de Preciclo

Con `registro_carga_obligatorio` en No el botón no aparece (`RegistroCarga.habilitada`,
`dominio.registro_habilitado`; sin programa o ilegible, tampoco) y el inicio no envía la
carga; un borrador que quedara de otro programa se conserva sin enviarse. Texto de ayuda del
parámetro actualizado (es/en). Consecuencia: con No ya no se puede registrar la carga de
forma opcional. Pruebas en `tests/test_rcb_ventana_carga.py`.

## 4. Impresora térmica: cambio de modelo (27-nov)

Impresora nueva de prueba: SUPERRISC S31 (USB 0FE6:811E), papel de 56 mm (32 columnas).

### Causas verificadas en este PC

1. Windows dio a la impresora nueva el puerto virtual **USB006**; la cola `Impresora_Termica`
   (nombre fijo que usa el software) seguía en **USB005** (la impresora anterior) y quedó
   «sin conexión» (`WorkOffline`). Corregido a mano en este PC.
2. La cola acumulaba **~148 trabajos** del 29-sep al 25-nov (el software envía aunque la
   cola esté sin conexión). Borrados antes de reasociar.
3. **Logo:** con el modo raster de python-escpos (`GS v 0`, el de defecto) la S31 pierde
   bytes y la imagen se come el texto siguiente (bloque de basura). Por columnas
   (`ESC *`, `bitImageColumn`) sale completo. Pruebas en papel A–F.
4. El ticket de arranque era de 48 columnas (80 mm); con 56 mm las líneas se partían.

### Cambios

- `win32_printer.print_startup`: logo con `impl="bitImageColumn"` (`IMPL_IMAGEN`).
- `startup_ticket`: 32 columnas (`_W` 32, rótulo en 12), valores largos en líneas
  indentadas (`_fila`), fechas con un espacio. Papel de 56/58 mm en todos los equipos
  (decisión de Cristian Cubides, 27-nov). El ticket de ciclo ya era de 24.
- `devices/printer/cola_impresora.py`: puertos USB de impresora y si están conectados
  (registro de la interfaz USBPRINT + `CM_Locate_DevNodeW`); `reasociar()` apunta la cola a
  la **única** impresora USB conectada y quita «sin conexión» (con dos o más no adivina);
  `purgar_viejos()` descarta trabajos de más de 1 h.
- Autocorrección en el programa (`win32_printer.activar_autocorreccion`, la activa el
  backend): al consultar el estado con la cola desconectada se intenta reasociar (a lo sumo
  cada 10 s); **no se envía a una cola sin conexión** (las líneas del ticket en vivo se
  descartan con aviso en el log; el ciclo queda en la base y se reimprime desde Historial).
- Rol `Autoclave.exe --rol reparar-impresora` (`estacion/reparar_impresora.py`, requiere
  administrador): crea la cola si falta (controlador «Generic / Text Only» en el puerto de
  la única impresora conectada), la reasocia, da a Usuarios el permiso de administrar
  **solo esa cola** (`(A;;LCSWRC;;;BU)`, sin cambiar permisos) y purga trabajos viejos.
  Códigos 0 / 2 sin admin / 3 sin impresora / 4 error / 5 varias.
- Setup, paso 09 «Impresora térmica» (`tools/estacion/09_impresora.ps1` y su reversión):
  tarea programada **SYSTEM** «Especifika Autoclave - Impresora» al iniciar Windows y al
  iniciar sesión que corre el rol, más una ejecución inmediata; sin casilla, en instalación
  y Reparar; marca `Paso09`; el desinstalador lo revierte antes del 08 (quita la tarea y el
  permiso; no borra la cola); línea en la página final. No ejecutado en un equipo real.
- Opciones › Parámetros del equipo › Impresión: botón **«Imprimir prueba»**
  (`POST /printer/test`, técnico e ingeniero): consulta el estado (lo que reasocia la cola)
  y, si está lista, imprime logo, regla de 32 columnas y acentos.

### Qué pasa al cambiar la impresora en el equipo

- Con el equipo encendido: se conecta la nueva; en la siguiente consulta del estado
  (impresión, aviso de impresora, «Imprimir prueba») el programa reasocia la cola solo.
- Si no lo logra (sin el permiso del paso 09, o la cola no existe): al reiniciar Windows la
  tarea SYSTEM la crea o la reasocia.
- Con dos impresoras USB conectadas no se elige ninguna: dejar solo la del autoclave.

### Pendiente de banco

Paso 09 en el PC industrial (instalar, Reparar, desinstalar); cambio de impresora en
caliente y con reinicio; tira de prueba desde la pantalla; ticket de arranque a 32 columnas
con un modelo y una serie largos.
