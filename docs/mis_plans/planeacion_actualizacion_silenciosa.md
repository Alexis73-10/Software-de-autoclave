# Planeación: actualización silenciosa con paquete firmado (ASI)

Borrador del 8-dic para revisión de Cristian Cubides. Reemplaza, cuando se apruebe, el camino «Setup con asistente» de ACT para las actualizaciones. El Setup queda para la primera instalación, la instalación limpia y para cambiar la unidad, la red del módulo, la zona o la estación.

## Objetivo

Que la actualización se haga desde Opciones › Actualizar software con una barra de progreso dentro de Autoclave y, al terminar, el aviso «El equipo se reiniciará en N s para aplicar los cambios». Sin UAC, sin asistente y sin tocar nada fuera de la carpeta `programa`.

## Qué cambia y qué no

| Se cambia | No se toca |
|---|---|
| `X:\Especifika\Autoclave\programa\` completa (exe, `_internal\`, `estacion\` con sus scripts) | Unidad de instalación, `datos\` (perfil, base, calibración, programas, usuarios, logs) |
| Versión en el registro de programas instalados (`DisplayVersion`) | Red del módulo (paso 08), zona horaria, inicio de sesión, escritorio, táctiles, impresora, autoplay |
| | Contraseña web del módulo, licencia, tarea de arranque |

## Flujo

1. **Entrega (`compilar_entrega.py`)**: además del Setup, genera `usb\Autoclave_Actualizacion_<semver>.zip` con la carpeta `programa` completa y un `manifiesto.json` (versión, versión mínima desde la que se puede actualizar, SHA-256 de cada archivo, `requiere_setup`). La línea del zip va en `SHA256SUMS.txt`, que ya se firma con la clave Ed25519 de Especifika.
2. **En el software (ingeniero, reautenticación, mismas condiciones de hoy: sin ciclo, sin modo prueba, sin paro pendiente, cámara segura salvo en modo fábrica)**:
   - lista los paquetes de la USB y verifica la firma, la suma y el manifiesto;
   - con barra de progreso: copia el zip a `datos\actualizacion\`, lo verifica y lo extrae a `datos\actualizacion\nuevo\`, comprobando la suma de cada archivo contra el manifiesto;
   - deja el pedido `datos\actualizacion\aplicar.json` y muestra la cuenta regresiva de reinicio (como REI-01, en las dos pantallas), con cierre ordenado: todo apagado, base cerrada, ModbusLink cerrado;
   - reinicia Windows.
3. **Al arrancar Windows, tarea de sistema «Especifika Autoclave - Actualizar» (SYSTEM, al inicio, antes del inicio de sesión)**, instalada por el Setup:
   - ejecuta un script fijo que vive en `datos\estacion\` (solo Administradores y SYSTEM pueden escribir ahí);
   - vuelve a verificar la firma y la suma de **cada** archivo de `nuevo\` con el `Autoclave.exe` vigente (`--rol verificar-actualizacion`, Ed25519 en Python puro). La carpeta `datos\actualizacion` la pueden escribir los usuarios, así que sin esta segunda verificación un usuario podría colar archivos en `programa`;
   - copia la base `autoclave.db` a `datos\actualizacion\respaldo_db\`;
   - mueve `programa` → `programa.anterior` y `nuevo` → `programa` con las ACL de `programa`; actualiza `DisplayVersion`;
   - si algo falla antes del cambio, no toca nada y deja el motivo.
4. **Primer arranque de la versión nueva**: si el backend llega a «terminado», escribe la marca de éxito, la bitácora `software_actualizado` y borra `nuevo\` y el zip. `programa.anterior` se conserva hasta la siguiente actualización.
5. **Vuelta atrás**: si la versión nueva no deja la marca de éxito en N minutos (o falla N arranques), la tarea restaura `programa.anterior` y la base respaldada en el siguiente arranque, y deja `software_actualizacion_revertida` en la bitácora.

## Seguridad (borrador, para la revisión de seguridad)

- Nada se escribe en `programa` sin dos verificaciones de firma: una en la sesión del usuario y otra como SYSTEM sobre lo que ya está extraído.
- El script de la tarea y el ejecutable que verifica están en carpetas que el usuario no puede escribir.
- Una versión anterior se rechaza; una con `requiere_setup` o una «versión mínima» mayor que la instalada se rechaza con el mensaje de usar el Setup.
- El reinicio solo ocurre con todo apagado y fuera de ciclo; un ciclo que alguien intente arrancar durante la preparación se rechaza (409 `actualizacion_pendiente`, como hoy).

## Transición

- El equipo de pruebas (beta.17) y cualquier equipo anterior necesita **una** instalación manual con el Setup de la primera versión que traiga ASI, porque la tarea de sistema la crea el Setup.
- El PR 39 (corrección del lanzador de PowerShell) queda como arreglo del camino actual hasta entonces.

## Preguntas para Cristian

1. **Reinicio**: ¿reinicio de Windows (como dices) o basta con reiniciar Autoclave? Recomiendo Windows: la tarea corre antes del inicio de sesión y nada usa la carpeta.
2. **Cuenta regresiva**: ¿10 s como al terminar la instalación, con «Reiniciar ahora» y sin cancelar?
3. **Vuelta atrás**: ¿automática si la versión nueva no arranca en 10 minutos o en 2 arranques seguidos? ¿Restaurar también la base respaldada (se perderían solo datos de una versión que nunca arrancó bien)?
4. **Desde la USB o también por red**: por ahora solo USB. ¿Correcto?
5. **Setup en la USB**: ¿se sigue copiando el Setup a la USB junto al paquete, para instalaciones manuales?
6. **Modo fábrica**: ¿se mantiene que en modo fábrica no se exige la cámara segura?
