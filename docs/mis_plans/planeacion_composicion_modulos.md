# Planeación — Composición variable de módulos M31-U y asignación compactada de E/S

Proyecto: Software de Autoclave (Especifika S.A.S.) — NTC-IEC 62304, Clase C
Archivo: docs/mis_plans/planeacion_composicion_modulos.md
Fecha: 21-nov-2026
Estado: BORRADOR — pendiente de los resultados de banco (sección 9) antes de cualquier código.

---

## 1. Objetivo

Permitir que cada equipo trabaje con la cantidad de módulos M31-U que realmente necesita (ejemplo: equipo de 13 salidas con un solo módulo de 16 relés en lugar de dos), fijando la composición desde el software, verificando la capacidad contra el perfil de instalación y generando en la instalación una asignación de E/S compactada como asignación por defecto del equipo.

Hoy la composición es fija (COMPOSICION_INTERNA en modbus_link_config.py: principal XAXX0A00G + esclavos ID 0..4 GXAXX0A00, GAXXXA000, GXXAX00A0, GXXAX00A0, GXDXX0600) y los rangos de puertos también (asignacion_io.py: DI 1-16, DO 1-32, RTD 1-6, AI 1-16). Cualquier diferencia bloquea con TARJETA_VERSION_INCOMPATIBLE.

## 2. Decisiones de Cristian Cubides (21-nov)

- D1. La composición se fija en la instalación y también desde Opciones, solo con rol ingeniero.
- D2. Método de fijar la composición: a criterio de Claude → detección + confirmación contra catálogo de modelos conocidos (sección 4).
- D3. Equipo de 13 salidas: mismo orden de módulos, solo se retira un módulo de DO.
- D4. En la instalación, las E/S se compactan solas: se retiran las funciones que el equipo no tiene y las restantes se desplazan a los puertos libres conservando el orden; el resultado queda como asignación por defecto del equipo.
- D5. Si el perfil de instalación necesita más canales de los que dan los módulos (ej. 24 DO con un módulo de 16), la instalación no se permite. Igual para DI, AI y RTD.
- D6. La compactación NUNCA corre en un equipo ya instalado. En un equipo instalado la reasignación es solo manual.
- D7. Los puertos sobrantes quedan al final de cada grupo.
- D8. Cambio de composición desde Opciones en equipo instalado: si una función queda en un puerto inexistente → bloqueo (CONFIGURACION_INVALIDA) y reasignación manual. No se ofrece compactación.
- D9. Después de cambiar la composición o la asignación de E/S, el equipo queda bloqueado para ciclos hasta registrar una prueba de salidas una por una (CMP-14).
- D10. La calibración de sensores NO es obligatoria tras cambiar la composición o la asignación: al confirmar se muestra solo como recomendación, sin bloquear (CMP-16).

## 3. Requisitos

- CMP-01. Catálogo de modelos conocidos (sección 4). Un modelo fuera del catálogo bloquea la detección y la conexión.
- CMP-02. Composición del equipo persistida como dato del equipo (no en modbus_link.json, que viaja con el paquete). Contenido: modelo del principal, lista ordenada de esclavos (ID 0..n-1), fecha, usuario que la confirmó.
  Ubicación (P-3, revisado el 23-nov): NO dentro de installation_profile.json. El perfil vive en app_root()/installation_profile.json (installation/storage.py), está `locked` y la aplicación no lo modifica; solo lo cambian las herramientas tools/declarar_*.py con el software cerrado (installation/cambio_perfil.py, SAF-05). Como D1 exige cambiar la composición desde Opciones con la aplicación abierta, va en un archivo propio, data/composicion_modulos.json, con el mismo patrón de auditoría de cambio_perfil.py: validación, escritura atómica, respaldo con fecha y línea JSON en un registro de cambios (fecha, usuario, valor anterior, valor nuevo), además de la bitácora.
- CMP-03. Conexión verificada (MOD-06): compara contra la composición persistida, no contra COMPOSICION_INTERNA. Mismas alarmas y mismo bloqueo que hoy (TARJETA_VERSION_INCOMPATIBLE, TARJETA_MODULOS_ORDEN, TARJETA_EXPANSOR_FUERA_DE_LINEA). El esclavo ID n debe seguir siendo NONE.
- CMP-04. Migración: un equipo sin composición persistida toma COMPOSICION_INTERNA como composición guardada (el equipo de pruebas actual sigue funcionando sin cambios y conserva su asignación guardada).
- CMP-05. Capacidad por grupo: puertos(grupo) = suma de canales de ese tipo en la composición, según el catálogo. asignacion_io.puertos() deja de ser constante y se calcula desde la composición persistida.
- CMP-06. Mapa de direcciones Modbus calculado desde la composición y el catálogo, no fijo. Regla (BCO-05, manual de expansiones V1.3, §4.7, p. 35): los registros de DI, DO, AI y AO son continuos por tipo de canal, en el orden del riel. Ejemplo del manual: principal con 8 DI + expansión de 8 DI → la expansión ocupa 0x0008 en adelante. Por lo tanto: dirección base de cada módulo = suma de los canales de ese mismo tipo en los módulos anteriores; la base de cada tipo empieza en 0x0000 (AI 0x0000 por fc04, PT100 0x0DAC por fc04). Consecuencia: un módulo que no tiene canales de un tipo no desplaza ese tipo, así que retirar un módulo de DO no mueve DI, AI ni PT100, y las DO restantes quedan en 0x0000..0x000F.
  PT100: el §4.7 no nombra a la PT100 entre los tipos continuos; con un solo módulo PT100 no importa. Con más de uno, confirmar en banco antes de aceptarlo (hasta entonces el catálogo admite como máximo un módulo PT100).
  El orden de módulos de tipos distintos no cambia el mapa; el de módulos del mismo tipo sí (CMP-R01).
- CMP-07. Configuración de seguridad (MOD-07, ADB-04): los bloques por canal (estado de falla 0x1B58, estado de encendido 0x2904, modo 0x32C8, rango AI 0x0DAC, PT100 0x38A4..0x3BA4) se escriben y verifican solo para los canales que existen en la composición. Comportamiento con canales inexistentes según BCO-04.
- CMP-08. Necesidad del equipo: cantidad de funciones habilitadas por grupo (DI, DO, AI_TEMP→RTD, AI_PRES→AI) a partir del perfil de instalación (tipo de puerta, una o dos puertas, fuente de vapor, sondas, etc.). Las funciones retiradas por el perfil no cuentan.
- CMP-09. Verificación de capacidad en la instalación: si necesidad(grupo) > puertos(grupo) en cualquier grupo, la instalación no termina. Mensaje bilingüe (es/en) con el faltante. Ejemplo: «El equipo necesita 24 DO y los módulos dan 16. Agregue un módulo de 16 relés.»
- CMP-10. Compactación (solo instalación, D4/D6/D7): por grupo, tomar la asignación de fábrica (fabrica_codigo()), quitar las funciones que el perfil no tiene, ordenar las restantes por su puerto de fábrica (orden estable) y asignarlas a los puertos 1..N. Puertos N+1..capacidad quedan libres. El resultado se guarda como asignación por defecto del equipo y como asignación vigente.
- CMP-11. Listado de cableado: antes de confirmar la instalación se muestra la asignación resultante (función → puerto, por grupo) y se puede exportar (texto plano). La instalación exige confirmar que el cableado físico sigue ese listado.
- CMP-12. «Restablecer asignación por defecto» en un equipo instalado: vuelve a la asignación por defecto guardada en la instalación (CMP-10). No recalcula ni compacta. Con confirmación reforzada.
- CMP-13. Cambio de composición desde Opciones (rol ingeniero, D1/D8):
  a) solo sin ciclo en curso, con todas las salidas apagadas y sin reinicio de módulo pendiente;
  b) el software detecta la composición conectada, la muestra en orden con tipo y canales, y el ingeniero la confirma. Requisito del fabricante (manual de expansiones V1.3, p. 27-28): al agregar o retirar un módulo hay que hacer la autonegociación, con el equipo desenergizado al cambiar el riel y luego doble pulsación del botón Reload del principal en menos de 2 s (o desde el software del fabricante). Sin ella el principal reporta código de error 2 en 0x7587 (orden de módulos erróneo, el equipo no funciona) → TARJETA_MODULOS_ORDEN. La pantalla da esta instrucción antes de detectar, y no deja confirmar mientras 0x7587 ≠ 0 o la máscara 0x7588 ≠ 0;
  c) se persiste, se registra en bitácora (antes/después, usuario, fecha) y se rehace la conexión verificada;
  d) se valida la asignación vigente: puerto inexistente → CONFIGURACION_INVALIDA bloqueante y pantalla de asignación de E/S para reasignación manual;
  e) si la necesidad del perfil supera la nueva capacidad → no se permite confirmar la composición.
- CMP-14. Prueba de salidas tras cambiar composición o asignación (desde instalación u Opciones): el equipo queda bloqueado para ciclos hasta registrar una prueba de salidas una por una. Confirmado por Cristian Cubides el 21-nov (D9).
- CMP-16. Recomendación de calibración (D10): al confirmar un cambio de composición o de asignación que mueva alguna función de AI o RTD a otro puerto, se muestra un aviso bilingüe recomendando calibrar los sensores afectados, con la lista de funciones movidas. No bloquea ciclos ni la prueba de salidas. Se registra en bitácora que el aviso se mostró.
- CMP-15. configurar_modulo.py (rol del Setup): informa la composición detectada y la verifica contra el catálogo; deja la confirmación de la composición al asistente de instalación. POR CONFIRMAR: cómo encaja con el flujo actual del Setup (paso 08).

## 4. Catálogo de modelos

Clave normalizada igual que hoy (sin «M31-», sin «-U», sin espacios, sin mayúsculas).

- XAXX0A00G — principal. Sus E/S aparecen como esclavo ID 0 (ADB-01).
- GXAXX0A00 — 16 AI 4-20 mA (E/S del principal, esclavo ID 0).
- GAXXXA000 — 16 DI. INFERIDO de asignacion_io.py («módulo de 16 DI»); confirmar.
- GXXAX00A0 — 16 DO relé. INFERIDO («dos módulos de 16 relés»); confirmar.
- GXDXX0600 — 6 PT100. INFERIDO («módulo de 6 PT100»); confirmar.

Agregar un modelo nuevo al catálogo es un cambio controlado (solicitud de cambio 62304), no una configuración de campo.

Pregunta del 21-nov (principal sin AI y AI como expansión): con el catálogo, un módulo de 16 AI es un esclavo más en cualquier posición. Que funcione sin cambios depende de CMP-06: si el M31 numera cada tipo de canal de forma consecutiva a lo largo del riel, las AI seguirían empezando en 0x0000; si numera por posición, el mapa cambia. Se resuelve con BCO-05 y el manual.

## 5. Hallazgos y riesgos (para el fichero de gestión de riesgos)

- CMP-R01 (Alta). Dos módulos del mismo modelo intercambiados de posición (hoy los dos GXXAX00A0 son vecinos) no se detectan: DO 1-16 y DO 17-32 quedan cambiados en silencio. MOD-11 no lo ve (lee del mismo módulo). Mitigación propuesta: registrar en la composición un identificador por posición si el M31 lo entrega por esclavo (BCO-06); si no existe, rotulado físico + prueba de salidas obligatoria (CMP-14). Con un solo módulo de DO el riesgo desaparece en ese equipo.
- CMP-R02 (Alta). Cableado físico distinto de la asignación compactada. Mitigación: CMP-11 + CMP-14.
- CMP-R03 (Alta). Mapa de direcciones mal calculado para una composición distinta de la base → una orden mueve otra válvula. Mitigación: CMP-06 restringido hasta el banco; pruebas con simulador de composición variable; prueba de salidas.
- CMP-R04 (Media). Escritura o verificación de configuración de seguridad en canales inexistentes: si el M31 descarta en silencio, la verificación de 32 DO falla y el enlace no conecta; si la acepta, se podría creer configurado algo que no existe. Mitigación: CMP-07 + BCO-04.
- CMP-R05 (Media). Compactación ejecutada sobre un equipo cableado. Mitigación: D6, la compactación solo existe en el flujo de instalación; Opciones no la ofrece.
- CMP-R07 (Alta, confirmado en código el 23-nov). La calibración de usuario y la de fábrica de AI y RTD son listas por puerto (asignacion_io.puertos_sin_calibracion, SEN-01 de R8). La de fábrica del equipo guarda además el canal y, si la función cambió de canal, se descarta y rige el neutro con una advertencia en el log (fabrica_equipo.entrada_calibracion_equipo). Efecto al mover un sensor a otro puerto: queda con la calibración de usuario que tuviera ese puerto (de otro sensor o neutra) y pierde la de fábrica. Como D10 no obliga a recalibrar, el sensor movido mediría sin su corrección y sin alarma. Pendiente de decisión (P-5).
- CMP-R06 (Baja). Composición persistida corrupta o ausente. Mitigación: CMP-04 para ausente; corrupta → bloqueo con CONFIGURACION_INVALIDA, nunca volver en silencio a la composición interna.

## 6. Impacto en el código (a verificar por Claude Code antes de planear la tanda)

- protocols/modbus_link_config.py: COMPOSICION_INTERNA pasa a ser solo el valor de migración (CMP-04); catálogo nuevo.
- protocols/modbus_link.py: verificación de composición (CMP-03), mapa de direcciones (CMP-06), bloques de configuración por canal (CMP-07), cantidad de bobinas en lectura/escritura/0F de all_off().
- core/runtime/asignacion_io.py: puertos() calculado (CMP-05), compactación (CMP-10), asignación por defecto del equipo (CMP-12); OFFSET_RAW_PRESION y canal_crudo() dependen del tamaño de la lista cruda «ai».
- backend/context.py: arranque con composición persistida; CONFIGURACION_INVALIDA ante composición corrupta.
- estacion/configurar_modulo.py: CMP-15.
- Perfil de instalación y asistente de instalación: CMP-08, CMP-09, CMP-11 (el asistente está pendiente según la planeación del menú de instalación; verificar qué existe hoy).
- QML Opciones › Módulo E/S (o donde viva hoy la información de módulos): CMP-13.
- tests/helpers/m31_simulado.py: composición, cantidad de bobinas y mapa parametrizables.
- Bitácora: evento de cambio de composición.

## 7. Pruebas

- Simulador con composición base, con un solo módulo de DO, con un modelo desconocido, con un esclavo sobrante, con módulos del mismo tipo intercambiados.
- Capacidad: necesidad = capacidad (pasa), necesidad > capacidad en cada grupo (bloquea, mensaje correcto es/en).
- Compactación: orden conservado, sobrantes al final, funciones retiradas no ocupan puerto, no corre fuera del flujo de instalación.
- Opciones: rol no ingeniero rechazado; con ciclo en curso rechazado; puerto inexistente → CONFIGURACION_INVALIDA; bitácora escrita.
- Migración: equipo sin composición persistida conecta igual que hoy.
- Validación de campo (orden del proyecto): banco → equipo de pruebas → equipo real.

## 8. Trazabilidad 62304

Solicitud de cambio nueva (afecta configuración de seguridad de salidas y asignación de E/S, Clase C). Entradas de riesgo CMP-R01..R06. Requisitos CMP-01..15 con pruebas marcadas @pytest.mark.req.

## 9. Verificaciones de banco (antes de escribir código)

- BCO-01. Composición actual: modelos 0x0C20, esclavos 0x0C80 ID 0..6, firmware 0x0D80, error 0x7587, máscara 0x7588, negociación 0x758A.
- BCO-02. Con dos módulos de DO: qué devuelve leer bobinas 0..47 (fc01) — dónde empieza la excepción o si entrega ceros.
- BCO-03. Retirando un módulo de DO (mismo orden, D3): repetir BCO-01/02; si las bobinas siguen empezando en 0x0000, si 16..31 dan excepción o ceros, y si la PT100 (0x0DAC) y las DI siguen en las mismas direcciones.
- BCO-04. Con un módulo de DO: lectura de 0x1B58, 0x2904 y 0x32C8 canales 17-32; con autorización de Cristian Cubides y sin cargas conectadas, escritura de un canal inexistente y relectura (¿excepción, descarte silencioso o se guarda?).
- BCO-05. RESUELTO el 23-nov en el manual (ver CMP-06): continua por tipo de canal en el orden del riel. El banco solo lo confirma.
- BCO-06. Si 0x0C80 o algún otro registro entrega un identificador único por esclavo (serie o MAC), para CMP-R01.
- BCO-07. Qué devuelve 0x0C80 al retirar un módulo del medio del riel.

## 10. Preguntas abiertas

- P-1. Casi cerrada: con la regla del manual cualquier orden de modelos conocidos tiene mapa calculable. Falta confirmarla en banco (BCO-03) y la PT100 con más de un módulo.
- P-2. Cerrada el 21-nov: CMP-14 confirmada (D9).
- P-3. Cerrada el 23-nov: la composición va en data/composicion_modulos.json (CMP-02).
- P-4. Encaje con el Setup (CMP-15). Pendiente.
- P-5. Se guarda por puerto (CMP-R07). Decidir qué pasa con la calibración al mover un sensor: (a) recomendado, la calibración de usuario y de fábrica viaja con la función al puerto nuevo, en la misma escritura que la reasignación; (b) el puerto nuevo queda neutro y el aviso de D10 lo dice explícitamente.
