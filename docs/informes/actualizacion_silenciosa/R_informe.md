# Actualización silenciosa desde la USB (ASI, 9-dic-2026)

Pedido de Cristian Cubides (8-dic): «no quiero usar el setup en una
actualización… solo aparezca una barra de carga en el software y cuando
termine diga el equipo se reiniciará en x seg para aplicar los cambios; una
actualización no debería cambiar ni el disco ni el puerto ethernet ni nada de
eso». Eligió «paquete firmado y cambio al reiniciar» y aprobó las 6
recomendaciones de la planeación (`docs/mis_plans/planeacion_actualizacion_silenciosa.md`):
reinicio de Windows; cuenta regresiva de 10 s con «Reiniciar ahora», sin
cancelar; vuelta atrás automática si la versión nueva no arranca bien en
10 min o en 2 arranques, restaurando también la base; solo desde la USB; el
Setup sigue en la USB para instalaciones manuales; en modo fábrica se
mantiene la excepción de cámara segura.

Sin revisión de seguridad formal ni banco. Entrega no compilada.

## Cómo funciona

1. **Entrega** (`tools/entrega/compilar_entrega.py`, `paso_paquete_actualizacion`):
   `usb/` lleva además `Autoclave_Actualizacion_<semver>.zip` (solo
   `Autoclave.exe` y `_internal\`, lo mismo que el Setup pone en `{app}`) y su
   manifiesto `.json` (formato 1: versión, `version_minima`, `requiere_setup`,
   suma de cada archivo). Los dos van en `usb/SHA256SUMS.txt`, firmado con
   Ed25519 junto al Setup; el paquete se relee y verifica antes de firmar
   (`comprobar_paquete`). Opciones `--paquete-requiere-setup` (la versión
   cambió algo que solo el Setup instala: scripts de la estación, tareas,
   Inno) y `--paquete-version-minima`.
2. **Pantalla** (Opciones › Opciones avanzadas › Actualizar software, solo
   ingeniero): lista solo los paquetes; ya no ofrece el Setup. Contraseña →
   `POST /system/update/paquete` (mismos rechazos que la ruta del Setup:
   ciclo, modo prueba, paro sin confirmar, apagado en marcha, cámara no
   segura salvo modo fábrica, fuera del ejecutable).
3. **Preparación** (backend, sesión del usuario, `core/runtime/paquete_actualizacion.preparar`):
   firma y suma del zip, regla de versión (no anterior, `requiere_setup`,
   mínima), copia a `data\actualizacion\paquete.zip` (40 %) y extracción a
   `data\actualizacion\nuevo\` comprobando cada archivo, sin rutas
   peligrosas ni sobrantes (60 %). Mientras se prepara y durante la cuenta no
   se puede iniciar un ciclo (409 `actualizacion_pendiente`).
4. **Aviso en las dos pantallas** (`Componentes/AvisoActualizacion.qml`,
   `/status.actualizacion`): barra con porcentaje, luego «El equipo se
   reiniciará en N s» con «Reiniciar ahora». El velo toma los toques.
5. **Reinicio**: pedido `aplicar.json` y cierre ordenado por
   `apagado.bloquear_para_reinicio` (vuelve a comprobar todo bajo
   `_sm_lock`, apaga las salidas) con el código 78; el lanzador ejecuta
   `shutdown /r /t 0`. Si Windows no reinicia, anula el pedido y vuelve a
   abrir Autoclave sin actualizar.
6. **Tarea de sistema** (paso 11 del Setup, «Especifika Autoclave -
   Actualizar», SYSTEM, al iniciar Windows; `tools/estacion/aplicar_actualizacion.ps1`
   en `{app}\estacion`): copia `nuevo` a `{app}\.asi\nuevo` sin seguir uniones,
   segunda verificación con el programa vigente (`Autoclave.exe --rol
   verificar-actualizacion`), respaldo de la base en
   `datos\estacion\asi_respaldo_bd`, cambio de `Autoclave.exe` y `_internal`
   (el anterior queda en `{app}\.asi\anterior`), `DisplayVersion` de Inno, y
   vuelve a abrir Autoclave. Mientras el pedido tenga menos de 10 min el
   lanzador no abre nada (no bloquea la carpeta).
7. **Confirmación o vuelta atrás**: el software marca `arranque_ok.json`
   cuando, con la intro de la interfaz ya visible, el backend verificó la
   instalación, cargó la configuración y la calibración, abrió la base y
   construyó el control (`secuencia._marcar_arranque_ok`). El módulo E/S o los
   sensores sin conectar no provocan una vuelta atrás (son del equipo, no del
   programa). Sin esa marca en 10 min, o si Windows
   arranca otra vez antes de verla, la tarea devuelve el programa anterior,
   restaura la base y la `DisplayVersion`. Un corte a mitad del cambio se
   resuelve en el arranque siguiente (vuelta atrás).
8. **Bitácora**: `actualizacion_iniciada` (detalle `metodo: paquete`) y, en el
   arranque siguiente, `software_actualizado` con `resultado` `aplicada`,
   `revertida` o `rechazada` (`registrar_resultado_asi`).

Una actualización silenciosa no toca el disco, la red del módulo E/S, la zona
horaria, las tareas, los scripts de la estación ni nada fuera de
`Autoclave.exe` y `_internal`.

## Requisito para el primer uso

La tarea de sistema la crea el Setup (paso 11). Cada equipo necesita **una
instalación manual con el Setup de la primera versión que traiga ASI**; desde
ahí, las siguientes se hacen desde el software.

## DECISIÓN SIN CONFIRMAR

- Mientras el pedido tenga menos de 10 min, el lanzador no abre Autoclave. Si
  la tarea de sistema no corre (desactivada, borrada), el equipo queda hasta
  10 min sin software tras el reinicio, con todas las salidas apagadas
  (MOD-08); luego abre la versión anterior y el pedido se aparta.
- La tarea acepta el pedido hasta 15 min después de creado.
- La vuelta atrás restaura la base: se pierde lo registrado por la versión
  nueva antes de fallar (como máximo unos 10 min; sin ciclos, porque sin la
  marca el backend no llegó a construir el control). Otros archivos que la versión nueva haya
  migrado (programas, configuración) no se restauran.
- El programa anterior se conserva en `{app}\.asi\anterior` hasta la
  siguiente actualización.
- La ruta del Setup (`POST /system/update`) sigue en el backend pero la
  pantalla ya no la ofrece.

## Pruebas

`tests/test_asi_paquete.py`, `tests/test_asi_backend.py`,
`tests/test_asi_tarea_sistema.py` (estáticas del PowerShell),
`tests/test_asi_ui.py`. El script de PowerShell no se pudo ejecutar en este
entorno: se prueba en la estación.

## Banco (pendiente)

- ASI-B1: instalar con el Setup la primera versión con ASI; comprobar la tarea
  «Especifika Autoclave - Actualizar».
- ASI-B2: actualizar desde la USB: barra, cuenta de 10 s, reinicio, versión
  nueva en Información del sistema, bitácora `aplicada`.
- ASI-B3: «Reiniciar ahora» desde la pantalla 2.
- ASI-B4: paquete alterado en la USB: error sin reiniciar.
- ASI-B5: vuelta atrás forzada (versión que no llega a la interfaz): en 10 min
  vuelve la anterior con la base restaurada y bitácora `revertida`.
- ASI-B6: corte de energía durante la cuenta y durante la aplicación.
- ASI-B7: red del módulo, zona horaria y disco sin cambios tras actualizar.
