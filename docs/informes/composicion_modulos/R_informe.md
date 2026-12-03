# Composición de módulos M31-U y asignación compactada (CMP) — informe final

Rama `composicion-modulos` (worktree `codigo_autoclave_cmp`, desde `dev` d0367ef2), sin unir a `dev`; entrega no compilada. Planeación: `docs/mis_plans/planeacion_composicion_modulos.md`. Estado por paso: `estado.md`. Revisión de seguridad: `S_revision_seguridad.md`.

## Decisiones de Cristian (23-nov)

1. **Código sin banco, mapa fijo.** Las verificaciones BCO-01..07 no se hicieron. El software solo admite la composición base (`composicion_modulos.admitida`): un equipo con un solo módulo de DO queda rechazado (arranque: CONFIGURACION_INVALIDA; Opciones: 409 `composicion_no_admitida`). El mapa de direcciones se calcula con la regla del manual (§4.7) y una prueba lo compara con el mapa fijo; el enlace sigue con direcciones y cantidades fijas. CMP-06/07 quedan restringidos.
2. **P-5 = (a).** Al reasignar una analógica, su calibración de usuario y de fábrica (secciones `user` y `factory` del YAML de calibración) viaja con ella, en la misma operación y con el mismo deshacer.

## Qué se hizo, por requisito

| Req. | Implementación | Pruebas |
|---|---|---|
| CMP-01 | Catálogo en `core/runtime/composicion_modulos.py` (canales de `GAXXXA000`, `GXXAX00A0`, `GXDXX0600` inferidos; máximo un PT100) | `test_cmp_composicion.py` |
| CMP-02, 04 | `data/composicion_modulos.json` con respaldo fechado y `composicion_modulos_cambios.jsonl`; sin archivo = base | `test_cmp_composicion.py`, `test_cmp_arranque.py` |
| CMP-03 | `devices/factory._config_enlace`: la composición esperada del enlace es la persistida | `test_cmp_arranque.py` |
| CMP-05 | `asignacion_io.fijar_capacidad` desde el contexto antes de validar la asignación | `test_cmp_composicion.py`, `test_cmp_arranque.py` |
| CMP-06 | `mapa_direcciones` (cálculo y prueba; el enlace no lo usa todavía) | `test_cmp_composicion.py` |
| CMP-07 | Sin cambio (la composición es siempre la base) | — |
| CMP-08, 09 | `compactacion_io.necesidad`, `composicion_modulos.faltantes`; el asistente no instala sin capacidad (texto es/en) | `test_cmp_instalacion.py` |
| CMP-10, 12 | Compactación solo en la primera instalación; `data/asignacion_defecto_equipo.json` como base y destino de «Restaurar fábrica» | `test_cmp_composicion.py`, `test_cmp_instalacion.py`, `test_cmp_arranque.py` |
| CMP-11 | Paso «Cableado» en `Instalacion.qml`, `planIO`/`exportarListado` (datos y USB), casilla obligatoria | `test_cmp_instalacion.py`, `test_l0_contrasenas_instalacion.py` |
| CMP-13 | `GET`/`POST /io/composition`, `OpcionesComposicion.qml`, `ComposicionController`; el enlace publica la composición detectada | `test_cmp_composicion_api.py`, `test_cmp_composicion_ui.py`, `test_cmp_configurar_modulo.py` |
| CMP-14 | Reutiliza la verificación de R8: todas las salidas habilitadas quedan sin verificar tras la instalación y tras confirmar la composición | `test_cmp_instalacion.py`, `test_cmp_composicion_api.py` |
| CMP-15 | `configurar-modulo` informa `composicion_detectada`, `en_catalogo`, `admitida` (P-4 sigue pendiente) | `test_t20_s1_rol.py`, `test_cmp_configurar_modulo.py` |
| CMP-16 | Recomendación de calibrar en el diálogo, la respuesta y la bitácora (`recomendacion_calibracion`) | `test_cmp_reasignacion_calibracion.py`, `test_cmp_composicion_ui.py` |

Rutas nuevas fijadas en `docs/informes/tanda15/base/` (`/io/composition`). Eventos de bitácora nuevos: `composicion_modulos_cambiada` (configuración) y `recomendacion_calibracion` (mantenimiento y calibración). Riesgos HAZ-CMP-01..08; trazabilidad REQ-124..REQ-129, REQ-132 y REQ-133; banco: bloque CMP (CMP-B1..B4).

## Revisión de seguridad

4 ALTA, 6 MEDIA y 6 BAJA (`S_revision_seguridad.md`). Corregidas todas las ALTA (SAF-02 con un criterio provisional) y casi todas las demás, en el commit 622c81c0. Lo más importante:
- La compactación ya no puede correr en un equipo instalado (solo v2 INS y sin ningún rastro de instalación previa).
- La compactación de DO no saca salidas de su bloque de común de 8 relés; el buzzer sigue en DO 25.
- La asignación no se puede escribir con la composición o el defecto dañados, ni perderse por mezclar bases; el respaldo lleva la asignación completa.

## DECISIÓN SIN CONFIRMAR y preguntas a Cristian

1. **Comunes de los relés (SAF-02, HAZ-CMP-08):** ¿grupos de 8 y qué tensión? Con el criterio actual no se ahorra un módulo de DO, lo que choca con el objetivo del equipo de 13 salidas.
2. **Funciones no usadas:** ocupan los puertos detrás de las usadas (el modelo exige un puerto por función), en lugar de quedar libres (CMP-10). Hará falta «función sin puerto» antes de admitir composiciones con menos puertos que funciones.
3. **Calibración de fábrica del equipo (SAF-07):** ¿P-5 (a) incluye `calibracion_fabrica_equipo.yaml`? Hoy «defecto» de un sensor movido rige el neutro.
4. **Reinstalación de servicio con v1/INS** de un equipo anterior: hoy no compacta.
5. **P-4:** encaje de la composición con la página final del Setup.

## Pendiente

- Banco BCO-01..07 y, después, levantar la compuerta: usar el mapa calculado en el enlace, bloques MOD-07 por canal existente, capacidad explícita en el asistente (SAF-14).
- Llevar la asignación por defecto y la composición en el respaldo y en el paquete de liberación (SAF-04); restaurar calibración de respaldo sin su asignación (SAF-06); anotar la reversión en el `.jsonl` (SAF-13); huella del listado confirmado (SAF-15).
- Ver las pantallas nuevas en la estación real (las capturas offscreen no tienen fuentes); `OpcionesComposicion.qml` solo se probó con un backend simulado.
- Unir a `dev`, compilar y banco CMP-B1..B4.

## Suite completa

Corrida aislada en el worktree (commit da452621, `-n 4`, `PYTHONPATH=src`): **32 failed, 13189 passed, 11 skipped, 15 xfailed, 6 errors** (`suite_completa.txt`). Contra la base de `dev` (`docs/informes/modo_fabrica/suite_base.txt`: 20 fallos y 6 errores preexistentes, que siguen igual) hubo 12 fallos nuevos, corregidos en el commit de cierre:

- 4 de integración con el simulador M31 (`test_t19_integracion_modbus`, `test_t20_integracion`, 2 de `test_t26_arq_*`): `devices/factory._config_enlace` leía la configuración desde `modbus_link_config` y las pruebas la sustituyen en `modbus_link.cargar_config`; ahora usa ese mismo punto de carga.
- 6 del asistente (`test_m1_asistente_qml`, `test_e2_nombres_familia`): **fallo real del QML**: la casilla del cableado se borraba al avanzar al Resumen y `instalar()` siempre se rechazaba. Corregido en `Instalacion.qml` (solo se borra al entrar a Cableado); el banco `tests/banco/m1_asistente_banco.py` recorre ahora el paso Cableado con una carpeta temporal; indicador «Paso 4 de 10».
- 1 de bitácora (`test_t17_f2_bitacora`): datos sin `cableado_confirmado`.
- 1 intermitente en paralelo (`test_p1_salida_modo_prueba::…[boton]`): pasa solo y en el grupo.

Los 12, más las pruebas de composición y enlace relacionadas, pasan juntos (201). No se volvió a correr la suite completa tras estas correcciones.
