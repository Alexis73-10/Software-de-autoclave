# SN260002 (Vitroplantas del Caribe): compilación, módulo E/S, código de instalación y NEG-01 — 27-nov-2026

Pedido de Cristian Cubides: verificar la compilación, revisar lo pendiente con el módulo E/S conectado y dejar instalable el equipo SN260002 (SPK-SAT 430H2-LAB), con el Setup lo más sencillo posible.

## 1. Compilación 1.0.0-beta.6

- `entrega/v1.0.0-beta.6_2026-11-26` corresponde a `7ea52fb4` (punta de `dev`, árbol limpio).
- `sha256sum -c SHA256SUMS.txt`: Setup, zip y `Autoclave.exe` OK; coinciden con el mensaje de la etiqueta `v1.0.0-beta.6`.
- `tools/verificar_entrega_neutra.py` sobre la carpeta compilada: salida 0 (correo neutro, solo `cycles/factory` con 6 programas, calibración Modbus neutra, K_t real).

## 2. Módulo E/S del SN260002 (conectado al PC de desarrollo)

- Responde en 192.168.3.7:502 (IP de fábrica = la esperada: no hace falta cambiarla). MAC `005431829140`.
- Estado inicial: `0x7587 = 2`, `0x758A = 1` (orden incorrecto / negociación pendiente) y los 7 esclavos en `NONE`: el principal nunca se había negociado.
- Se negoció por Modbus (`0x7584 = 1`, `0x7585 = 1`), sin el botón Reload ni salidas. Tras la negociación: error 0, negociación 0, composición `GXAXX0A00, GAXXXA000, GXXAX00A0, GXXAX00A0, GXDXX0600` (ID 5 `NONE`), firmware `9232-0-13 / v1.0,v1.0,v1.0,v1.0,-`. `ModbusLink.leer_identidad()` la acepta: **es la composición base**, así que este equipo **no necesita la rama `composicion-modulos` (CMP)**. (El levantamiento del tablero dice «5 cuerpos en total»: con el principal contado como esclavo 0 son las 5 expansiones de la base; revisar el texto del levantamiento.)

## 3. NEG-01: el Setup negocia solo el módulo

- `ModbusLink.negociar_direcciones()` (`protocols/modbus_link.py`): `0x7584 = 1`, `0x7585 = 1` (fc06), sondeo de `0x7587..0x758A` hasta 0 (tope 15 s), desconexión siempre. Solo sin hilo de sondeo.
- `estacion/configurar_modulo.py`: si la identidad falla con causa `orden`, vuelve a comprobar que no haya backend, negocia una vez y repite la lectura (al menos 10 s más). La composición se verifica igual: un riel distinto de la base sigue rechazado (`composicion`). Resultado con la clave nueva `negociado`; texto `configurar_modulo.ok_negociado` y `orden_accion` actualizado (es/en).
- Setup (`autoclave.iss`): con `negociado = true` añade «El orden de los módulos de expansión se negoció automáticamente.»; `ModuloRes_orden` explica la negociación manual si la automática no terminó.
- No escribe bobinas, configuración de seguridad ni reinicia el módulo; el software sigue verificando la composición al conectar (MOD-06).
- Pruebas: `tests/test_t20_s1_rol.py` (NEG-01: negocia con error 2 y/o 0x758A = 1, negociación que no termina, riel distinto tras negociar, backend que aparece, sin negociación cuando no hace falta). Simulador: `NEG_PROTECCION`, `NEG_ORDEN`, `negociacion_no_resuelve`, `modelos_tras_negociar`.
- **Revisión independiente (auditor de temporización y Modbus), corregida:**
  - TMG-01 (MEDIA): la negociación se da por terminada solo con 0x7586 = 1 además de 0x7587, máscara y 0x758A en 0, y con pausa de 0,5 s antes de cada sondeo.
  - TMG-02 (MEDIA): un fallo de lectura o la falta de respuesta a la orden 0x7585 no abortan: se reabre el socket y se sigue sondeando hasta el tope.
  - TMG-03 (MEDIA, condicional): solo se negocia un principal **sin esclavos registrados** (0x0C80 en NONE; ilegible = registrado). Un equipo instalado con el riel cambiado (p. ej. las dos `GXXAX00A0` intercambiadas, que la verificación de modelos no distingue) sigue exigiendo el Reload deliberado; `negociar_direcciones` devuelve `registrado` sin escribir (comprobado en el módulo real ya negociado).
  - TMG-04 (BAJA): si se negoció y la composición falla, el Setup avisa que el principal quedó negociado con el riel tal como está y que hay que volver a negociar tras corregirlo.
  - TMG-05 (BAJA): el texto de espera del Setup dice «hasta 1 minuto si hay que negociar».
  - Simulador: `modulo_recien_armado()`, `negociacion_tarda_s` (0x7586 = 0 con banderas en 0) y `silencio_al_negociar_s`, con pruebas para cada caso.
- **DECISIÓN SIN CONFIRMAR:** topes de 15 s (negociación) y 10 s (relectura); cómo evoluciona 0x7586 y si el M31 corta el TCP al negociar (en el módulo del SN260002 terminó en menos de 1 s sin cortar). La autonegociación por registro solo se probó en este módulo (SN260002); falta el banco con un riel mal armado.

## 4. Código de instalación de SN260002

- El generador nuevo con la excepción D-G76 (rama `excepcion-ins-sin-doble-aprobacion` de `generador_especifika`, a7c3854) **no está desplegado**: `C:\ProgramData\Especifika\Generador\generador.db` es la base del generador antiguo (v1; tablas `codigos_generados` y `usuarios`). Un v1 instala pero no entra a modo fábrica (SAF-04), y Cristian pidió modo fábrica.
- Por decisión de Cristian (27-nov), el INS v2 se calculó **fuera del generador** con el mismo cálculo que `Emision._codigo_de` (`generador.formato.codigo_instalacion`) y el maestro real (`especifika_secretos/generador_secretos.json`, DPAPI):
  - parámetros: `SN260002`, INS, generación 1, licencia permanente (P = G = 0), sin `orig`, `emerg` 0, ventana desde 2026-11-27, fabricación (sin originales);
  - huella K_t del maestro = huella de la K_t empaquetada en la beta.6 (`022865a02cbe…`);
  - verificado con `autoclave.installation.activacion_v2`: válido 27-nov a 3-dic (formato v2, tipo INS → entra a modo fábrica), inválido el 4-dic y para SN260003;
  - **huella SHA-256 del código:** `579f53f7e36f217131324ff20dac2d83b0e78ea148f0ce89a7340c7857dda620`. El código no se guarda en el repositorio.
- **Pendiente:** registrar esta emisión en el generador cuando se despliegue (no quedó en su base ni en su auditoría).

## 5. Perfil previsto del SN260002 (asistente)

Clase «Piso laboratorio»; 2 puertas «Avanzada (con empaque)»; 430 L; carga horizontal (modelo `SPK-SAT 430H2-LAB`); enfriamiento 4; fuente de vapor caldera; entradas de suministro: solo `aire_comprimido` (sin `agua_bomba`: su sensor va en serie con la bobina del contactor, sin `agua_generador`, `vapor_suministro` ni `suministro_electrico`); sondas: cámara, segunda de cámara, referencia y drenaje; `agua_camara` (DI 12) se lee siempre. Coincide con `Hadware/Mapa_ES_PISO_LAB_doble_puerta_avanzada_caldera.pdf`.

## 6. Pendiente

- Gestos (beta.5): falta el registro del PC del equipo para saber qué paso falló.
- Desplegar el generador nuevo y unir la rama de la excepción.
- Rama CMP sigue abierta (no la necesita este equipo).

## 7. Suite completa

Con el código final (`-n 4`, `PYTHONPATH=src`, Python 3.14 del sistema): **21 failed, 13280 passed, 11 skipped, 15 xfailed, 6 errors** (`suite_completa.txt`). Frente a la base de `dev` (`docs/informes/modo_fabrica/suite_base.txt`: 20 fallos y 6 errores preexistentes) solo hay uno nuevo, `test_t26_arq_retencion.py::test_main_con_espera_no_arranca_al_escuchar`, que pasa solo 3 de 3 veces (intermitente con carga en paralelo; no toca el enlace ni el rol). Las pruebas de Modbus y del rol (59) pasan. La suite reescribe `cycles/user` (problema conocido): se restauró con `git checkout`.
