# Actualización del software desde USB (ACT, 2-dic-2026)

Pedido de Cristian Cubides: actualizar desde el propio programa, sin cerrar el
software con el Administrador de tareas. Decisión suya: **solo desde USB y solo el
ingeniero**. Rama `actualizacion-usb` (desde `dev`), **sin commit**; entrega no
compilada.

## Qué hace

1. Opciones › Opciones avanzadas › **Actualizar software** (segmento nuevo, solo con
   sesión de ingeniero). Lista los `Autoclave_Setup_<versión>.exe` de la raíz de cada
   USB, con su estado (más nueva, misma versión = reparar, más vieja) y el motivo si
   no se puede instalar (sin línea en `SHA256SUMS.txt`, versión anterior, archivo
   demasiado grande).
2. «Actualizar» → modal de confirmación → contraseña del ingeniero (teclado de
   acción, TEC-ACC) → `POST /system/update`.
3. El backend reautentica y rechaza (antes de tocar nada) en CICLO, modo prueba,
   confirmación de paro pendiente, apagado en marcha, **cámara no segura o sin datos
   vigentes** (SAF-01) y fuera del ejecutable instalado. Verifica la suma en la USB,
   copia el Setup a `%TEMP%\Especifika_actualizacion` (`.parcial` + verificación +
   renombre), escribe `datos\actualizacion\pedido.json` y hace el mismo cierre
   ordenado que «Reiniciar software» (R11): revalida todo bajo `_sm_lock` (también la
   cámara), `iniciar_apagado` (todo apagado) y sale con el código **77**.
4. El lanzador (`exe_unico.py`) toma el pedido, exige que el Setup esté en la carpeta
   de la copia, vuelve a verificar la suma y deja un proceso de PowerShell desligado,
   fuera de la carpeta del programa. Ese proceso espera a que el lanzador y el backend
   terminen, verifica la suma otra vez y abre el Setup con su asistente normal
   (Windows pide la confirmación de administrador). Al cerrarse el Setup, borra la
   copia y vuelve a abrir Autoclave, **se haya instalado o no**. Si en el asistente
   se eligió Desinstalar, espera al desinstalador y no vuelve a abrir.
5. En el arranque siguiente, la bitácora recibe `software_actualizado` (versión
   anterior → versión que arrancó, si se aplicó o no, motivo). La solicitud queda
   como `actualizacion_iniciada` (categoría sistema).

Registro del proceso de espera: `%TEMP%\Especifika_actualizacion\actualizacion.log`.

## Revisión de seguridad (agente revisor, 2-dic)

| Hallazgo | Sev. | Estado |
|---|---|---|
| SAF-01: se permitía actualizar con la cámara presurizada o caliente (FALLA nivelando, PREPARACION); con el software cerrado nada muestra NO ABRIR durante minutos | ALTA | **Corregido**: `motivo_camara()` (mismo criterio que CONFIRMAR/NO ABRIR, falla cerrada, exige datos vigentes) antes de copiar y otra vez bajo `_sm_lock` (`bloquear_para_reinicio(comprobar=...)`); la pantalla muestra el motivo y deshabilita los botones. |
| SAF-02: solo integridad, no autenticidad (la suma viaja en la misma USB); copia en `%TEMP%` escribible; pedido sin restringir | MEDIA | **Corregido (2-dic, sin certificado comercial):** firma Ed25519 propia de Especifika (ver «Firma de Especifika»); el lanzador toma la suma del `SHA256SUMS.txt` firmado junto a la copia, no del pedido, y exige la carpeta de la copia; el script verifica la suma justo antes de abrir el Setup. |
| SAF-03: PowerShell bloqueado (antivirus/AMSI/política) sin respaldo; UAC o asistente abiertos sin tope; Desinstalar relanzaba Autoclave sobre una instalación que se borra | MEDIA | **Corregido** lo primero (señal de vida `espera_viva.txt`: sin ella en 15 s el lanzador mata el proceso y relanza como R11) y lo tercero (espera a `unins*`/`_iu*`, no relanza si ya no existe el ejecutable). Lo segundo, con **tope** (decisión de Cristian Cubides, 2-dic): ver «Tope». |
| SAF-04: rutas interpoladas en el script (comillas tipográficas, corchetes) | BAJA | **Corregido**: script fijo; rutas, argumentos, PID y suma por variables de entorno (que el script borra de su proceso); rutas con `[`/`]` no se usan (relanza sin actualizar). |
| SAF-05: una excepción imprevista en el `finally` del lanzador dejaba el equipo sin software | BAJA | **Corregido**: `try/except` con `relanzar_software` de respaldo. |
| SAF-06: corte de energía a mitad del Setup; Instalación limpia aparta el resultado; sin HAZ/REQ/banco | BAJA | Registrado en HAZ-ACT-01; banco ACT abajo. |

Descartado por el revisor: carrera copia ↔ bloqueo (revalidación bajo lock y
`deshacer`), concurrencia con R11/apagar, salidas encendidas (ALL_OFF, `stop`,
MOD-08), regresión en R11 y en el apagado.

## Firma de Especifika (2-dic)

Cristian Cubides: «hay que probar que sí sea de Especifika, pero no tengo certificado».

- Par de claves **Ed25519 propio**. La privada está solo en
  `%USERPROFILE%\Documents\especifika_secretos\firma_actualizacion.json` (o en
  `ESPECIFIKA_FIRMA`), generada el 2-dic con `python tools/entrega/firma_actualizacion.py generar`.
  La pública, `c2769fa6…ba3a`, está en `core/runtime/firma_actualizacion.py`.
  **Hay que hacer una copia de respaldo de la privada:** sin ella, ningún equipo
  instalado acepta una actualización desde la USB (habría que usar el Setup a mano).
- `compilar_entrega.py` comprueba antes de compilar que la privada exista y
  corresponda a la pública del programa. Al final firma `usb/SHA256SUMS.txt` en
  `usb/SHA256SUMS.txt.firma` y verifica la firma.
- El programa verifica con `core/runtime/ed25519_verificar.py`, en Python puro y
  según el RFC 8032, sin SOUP nuevo. Se prueba con el vector del RFC y contra
  `cryptography`. No acepta un `SHA256SUMS.txt` sin firma (`sin_firma`), con firma
  ajena o modificado después de firmarlo (`firma_invalida`), ni nada si el programa
  no trae clave (`sin_clave`).
- La clave pública vive en la carpeta del programa, que solo los administradores
  pueden cambiar. Quien no sea administrador no puede reemplazarla.
- **Límite:** las versiones compiladas antes de esto (beta.10 y anteriores) no
  traen la función. La primera vez hay que instalar a mano.

## Tope (2-dic)

Cristian Cubides: «con tope; el equipo entra en suspensión, apaga todas las
salidas; abre en la uno».

- Mientras el software está cerrado, el módulo E/S deja todas las salidas
  apagadas (MOD-08). La confirmación de Windows aparece en la pantalla de la
  puerta 1, y la pantalla de Actualizar lo dice.
- El Setup se abre en un trabajo aparte. Si la confirmación de administrador o el
  asistente siguen abiertos pasados **10 minutos** (`TOPE_SETUP_S`), Autoclave
  vuelve a abrir. El script sigue esperando al Setup hasta 4 h y, cuando se
  cierra, intenta abrir Autoclave otra vez. Si Autoclave ya está abierto, el
  mutex de instancia única hace que el segundo lanzador termine sin abrir nada.
  Si se instala después del tope, el Setup cierra Autoclave (CloseApplications) y
  se vuelve a abrir al terminar.
- Probado con el PowerShell real de Windows (`test_script_real_de_powershell`):
  cierre normal, tope (Autoclave abre a los 4 s y de nuevo al cerrar), Desinstalar
  (no abre) y copia alterada (no abre el Setup, sí Autoclave). Esa prueba encontró
  un error que ya existía: en Windows PowerShell 5.1 los argumentos de
  `ConvertFrom-Json` no pasaban a `Start-Process`, y Autoclave no habría vuelto a
  abrir. Está corregido.

## `DECISIÓN SIN CONFIRMAR`

- Setup con **asistente normal** (no silencioso): así el técnico elige Actualizar,
  Reparar o Instalación limpia y no se fuerzan pasos como el 06 (táctiles).
- **Se permite la misma versión** (Reparar); una versión anterior se rechaza.
- Tope de **10 min** y espera posterior de 4 h.
- Firma propia en lugar de Authenticode: Windows sigue mostrando «editor
  desconocido» en la confirmación de administrador. Lo que vale es la
  verificación del programa.
- Copia en **`%TEMP%` del usuario** (fuera de `datos`, que la Instalación limpia
  aparta, y de `{app}`, que el Setup reemplaza).
- Topes: 60 s de espera a cada proceso, 15 s para la señal de vida, 15 min al
  desinstalador, 2 GiB por archivo, 200 MiB de margen de espacio, 180 s del POST.
- Solo con la cámara segura y datos vigentes (más estricto que R11).

## Pendientes de Cristian Cubides

1. Copia de respaldo de `especifika_secretos\firma_actualizacion.json`.
2. Confirmar la pública `c2769fa6…ba3a` en el commit.
3. Las `DECISIÓN SIN CONFIRMAR` de arriba.

## Banco ACT (pendiente, en la estación real)

- ACT-B1: actualizar de la beta.10 a una más nueva: UAC en la pantalla táctil, el
  asistente, y Autoclave vuelve a abrir solo con la versión nueva; fila
  `software_actualizado` en la bitácora.
- ACT-B2: rechazar el UAC y cancelar el asistente: Autoclave vuelve a abrir con la
  versión anterior (fila con «no aplicada»).
- ACT-B3: elegir Desinstalar en el asistente: Autoclave no vuelve a abrir.
- ACT-B4: cámara caliente o presurizada: «Actualizar» deshabilitado con el motivo;
  si se calienta durante la copia, 409 y nada se cierra.
- ACT-B5: corte de energía durante el Setup: qué arranca después.
- ACT-B6: dejar la confirmación de Windows sin responder 10 min: Autoclave vuelve a abrir; aceptarla después e instalar: Autoclave se cierra y vuelve a abrir con la versión nueva.
- ACT-B7: `Start-Process -Wait` dentro de `Start-Job` con el Setup elevado.
- ACT-B8: USB sin `SHA256SUMS.txt.firma` o con un Setup de otra compilación: «Actualizar» deshabilitado con el motivo.

## Pruebas

`tests/test_act_actualizacion.py` (68; incluye firma: vector RFC 8032, cruce con `cryptography`, sin firma, firma ajena, sumas cambiadas, sin clave, herramienta, lanzador sin firma o con suma del pedido cambiada; y el script real de PowerShell en 4 casos): versiones, sumas, candidatos, copia,
pedido y resultado, script y entorno, lanzador (éxito, sin señal de vida, carpeta
ajena, copia alterada, sin pedido), vigilancia con el código 77, API (roles, orden
clave → apagado → auditoría, ciclo, modo prueba, suma, versión, USB, 503, cámara no
segura antes de copiar y durante la copia, evaluación que falla), controlador y
pantalla en es/en. Base de rutas `docs/informes/tanda15/base/` actualizada.

Suite completa (antes de las correcciones SAF): 4581 pasaron. Hubo 1 fallo y 1 error, y los dos existían antes de este cambio (se comprobó sin él): `test_c2_programas_persistentes::test_usuario_con_valores_fuera_de_catalogo_no_es_ejecutable` y `test_hor_b_textos_contraste_qml` (ventana sin raíz). Además, `test_fab_e5_rutas` falla si corre después de `test_r11_*`, también sin este cambio.

Después de las correcciones pasan las pruebas relacionadas: ACT, R11, T15, v8b, i18n y fab_e5 por separado. La segunda corrida de la suite completa se detuvo porque el sistema se quedó sin memoria y está pendiente.

## Segunda revisión de seguridad (firma y tope, 2-dic)

Sin hallazgos en el verificador Ed25519. Lo que se corrigió:

| Hallazgo | Sev. | Corrección |
|---|---|---|
| SAF-A1: Autoclave, abierto otra vez tras el tope, podía iniciar un ciclo; si alguien terminaba el asistente, el Setup lo cerraba a mitad del ciclo | ALTA | Antes de volver a abrir Autoclave, el script escribe `datos\actualizacion\setup_abierto.json` (su PID) y lo borra al cerrarse el Setup. Mientras la marca exista y el proceso siga vivo, `POST /cycle/start` responde 409 `actualizacion_pendiente`, con texto es/en que remite a la pantalla de la puerta 1. Falla cerrada: si la marca no se puede leer o hay un error, no se inicia. |
| SAF-M1: el Setup se podía cambiar entre la suma y su apertura (en `%TEMP%`) | MEDIA | El script abre el Setup sin permitir escribir, renombrar ni borrar (`FileShare.Read`) y calcula la suma sobre ese mismo flujo. El archivo queda abierto hasta que el Setup termina. |
| SAF-M2: si el Setup terminaba después de 4 h, nadie volvía a abrir Autoclave | MEDIA | El script espera al Setup sin límite y siempre vuelve a abrir Autoclave al final. |
| SAF-B1: el lanzador no volvía a comprobar «no anterior» | BAJA | `lanzar_actualizacion` rechaza una versión anterior a la instalada. |
| SAF-B2: argumentos con espacios o comillas mal citados | BAJA | Los cita Python con `subprocess.list2cmdline`. |
| SAF-B3: el Setup se abría con el backend todavía vivo | BAJA | Si algún proceso no terminó en su tope, el Setup no se abre y Autoclave se vuelve a abrir. |

Siguen abiertos (banco):
- Si `Start-Job` abre una ventana de consola visible en la estación.
- Si con todas las salidas apagadas la puerta queda desbloqueada con la cámara presurizada. Esto no aplica a la actualización, porque solo se permite con la cámara segura.
- Que un Setup abierto a mano desde la USB con un ciclo en curso también cerraría Autoclave. Esto ya pasaba antes de este cambio; la recomendación es que el Setup consulte `/status` y se niegue durante un ciclo.

## El instalador se niega durante un ciclo (pedido de Cristian Cubides, 2-dic)

Se cubren los dos sentidos:

- **Instalador (`tools/instalador/act_ciclo.iss`, lo incluye `autoclave.iss`):** consulta `GET http://127.0.0.1:8000/status` al abrirse (`InitializeSetup`, también en modo silencioso), al pasar por «Preparando la instalación» y en `PrepareToInstall`, justo antes de cerrar las aplicaciones. Decide así:
  - sin respuesta (Autoclave cerrado): instala;
  - 503 de arranque (`arranque_en_curso` o `arranque_fallido`): instala, porque sin control no hay ciclo;
  - `machine_state` = `CICLO`: no instala (mensaje `CicloEnCurso`). Esto incluye la espera de la entrega de la cámara y la confirmación del resultado;
  - cualquier otra respuesta: no instala (`CicloNoVerificable`, falla cerrada), con la indicación de usar Actualizar software o cerrar Autoclave.
- **Backend (`POST /cycle/start`):** con un proceso `Autoclave_Setup_*.exe` o `.tmp` en marcha, sea abierto a mano o por la actualización, responde 409 `actualizacion_pendiente` (`actualizacion.setup_en_ejecucion`, psutil). Si no puede listar los procesos, cuenta como abierto (falla cerrada).
- **Pruebas (`tests/test_act_setup_ciclo.py`):** se compila con ISCC un Setup mínimo que incluye `act_ciclo.iss` y se ejecuta contra un backend falso en 10 casos: sin backend, CICLO (con y sin espacios), PREPARADO, FALLA, los dos 503 de arranque, otro 503, 500 y respuesta sin estado. También comprueban el orden de las llamadas en `autoclave.iss` y los textos es/en.
- **Límites:**
  - Solo se protege el equipo donde corre el instalador (127.0.0.1:8000).
  - Si un ciclo empieza durante el instante que va de la última consulta del instalador a que cierre las aplicaciones (menos de 1 s), el cierre no se evita. Ese inicio lo rechaza el backend, porque el proceso del Setup ya está en marcha.
  - Banco ACT-B9: abrir el Setup desde la USB con un ciclo en curso y con Autoclave en reposo.

## Corrección: el Setup no se abría (9-dic)

- **Síntoma (beta.14 a beta.16, PC de pruebas):** al pedir la actualización, Autoclave se cerraba y volvía a abrir sin actualizar; el log decía «el proceso que abre el Setup no arrancó» y no existía `actualizacion.log`.
- **Causa (verificada en Windows):** `lanzar_actualizacion` abría `powershell.exe` con `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`. Con `DETACHED_PROCESS`, PowerShell sale con código 0 sin ejecutar `-EncodedCommand` (con python y pythonw, con o sin `-WindowStyle Hidden`, con o sin stdio en DEVNULL). La prueba `test_script_real_de_powershell` no lo detectaba porque usa `subprocess.run`, sin esas banderas.
- **Corrección (`exe_unico.lanzar_actualizacion`):** `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` y stdin/stdout/stderr en DEVNULL. Con eso PowerShell ejecuta el script y sigue vivo después de que Autoclave sale (verificado con pythonw, python y con un lanzador hijo DETACHED de otro pythonw; PowerShell tarda ≈1,4 s en dar la señal de vida, dentro del tope de 15 s). El motivo de fallo ahora dice si PowerShell salió (con su código) o si no dio señal de vida a tiempo.
- `relanzar_software` sigue con `DETACHED_PROCESS` porque lanza `Autoclave.exe` (GUI), que no tiene el problema.
- **Consecuencia:** un equipo con beta.16 o anterior no puede actualizarse desde el software; la primera versión con esta corrección se instala a mano desde la USB. Pruebas: `test_lanzador_no_usa_detached_process_y_cierra_stdio`, `test_lanzador_anota_el_codigo_de_salida_de_powershell`.
