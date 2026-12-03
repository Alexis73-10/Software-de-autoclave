# Preselección del programa al arrancar (2-dic)

Rama `preseleccion-programa-arranque` (desde `dev` be05052a). Entrega no compilada.

## Síntoma (prueba en el equipo, Cristian Cubides)

Bowie & Dick sale seleccionado en cada encendido, pero no aparece en el
listado de Preciclo ni en Opciones › Programas (no se puede eliminar). Al
cambiar de programa ya no se puede volver a elegir; al reiniciar vuelve a salir.

## Causa

`BackendContext.cargar_configuracion` preseleccionaba `cycles["bowe_dick"]`
con solo mirar que existiera, estuviera habilitado y no dañado. El listado
(`GET /programas/seleccionables`) y `/cycle/select` exigen además **origen de
usuario** y **número**. Un Bowie & Dick que no cumple eso queda preseleccionado
pero oculto:

1. **Copia de fábrica sin copia de usuario** (`source == "factory"`): pasa si
   `cycles/user/bowe_dick.json` falta o no se puede leer. Al fallar la carga
   del de usuario queda en `cycles` el de `factory/`. Es lo más probable en el
   equipo.
2. **Sin número**: otro programa con el número 1 (`_descartar_numeros_repetidos`).

`/cycle/start` no revisa origen ni habilitado (solo dañado), así que ese
programa oculto **se podía iniciar** desde el arranque.

## Corrección

- `cycle_manager.es_seleccionable(cycle, cap)`: la regla única de Preciclo
  (de usuario, con número, habilitado, no dañado, líquidos solo con
  `cap.has_liquids`).
- El arranque preselecciona Bowie & Dick solo si es seleccionable; si no,
  `primer_programa_disponible(cap)`, que ahora usa la misma regla. El log dice
  por qué Bowie & Dick no se preseleccionó (origen, número, habilitado, dañado).
- `/programas/seleccionables` usa `es_seleccionable` (mismo criterio que antes,
  ahora compartido).

Pruebas: `tests/test_preseleccion_programa_arranque.py` (nuevas);
ajustados los dobles de `test_secuencia_arranque.py` (`_Ciclos` con un Bowie &
Dick de usuario con número) y `test_arranque_config_reintento.py` (firma con `cap`).

## Qué revisar en el equipo

En el log del backend del arranque:
- `No se pudo cargar el programa ...\cycles\user\bowe_dick.json` → caso 1
  (archivo de usuario ilegible). Con la corrección ese equipo arranca con el
  primer programa seleccionable; hay que reparar o restaurar ese archivo para
  recuperar Bowie & Dick (desde un respaldo o reinstalando).
- `cycle_number 1 repetido` o `cede el número 1` → caso 2.
- Si no aparece ninguno, revisar si existe `cycles\user\bowe_dick.json` en la
  carpeta de datos.

## Segundo seguro al iniciar (aprobado por Cristian Cubides, 3-dic)

`_validar_inicio` (`rutas/ciclo.py`) rechaza con 409 `programa_no_seleccionable`
un programa que no cumple `es_seleccionable` (o sin programa seleccionado),
después de las revisiones de dañado y de líquidos (que conservan sus códigos).
Texto `ciclo.err_programa_no_seleccionable` (es/en) vía
`sesion_backend._CLAVES_INICIO_CICLO`; log con id, origen, número y habilitado.
Los dobles `MagicMock` de 6 archivos de pruebas del inicio ahora declaran un
programa real (`source="user"`, `number=1`, `habilitado=True`).

## Reportes: «faltó» solo con Bowie & Dick activo

Antes el calendario marcaba «Faltó» (y el texto «No se ejecutó Bowie & Dick»)
en todo día con operación sin ciclos del programa **número 01**, sin importar
qué programa fuera. Con Bowie & Dick deshabilitado, o con otro programa en el
01 (en modo fábrica un programa nuevo toma el 1 libre tras borrar Bowie &
Dick), el calendario mostraba «Faltó» todos los días.

Ahora (`rutas/reportes._prueba_diaria_activa`): el 01 es la prueba diaria solo
si `cycles["bowe_dick"]` tiene el número 1 y es seleccionable. Si no, sin
«faltó» (queda «no ejecutado»), el 01 no se agrega solo a la lista ni se
prefiere. `armar_calendario`/`armar_dia` reciben `prueba_diaria` (por defecto
True: el simulador no cambia). La fixture de
`test_backend_dashboard_reportes.py` usa ahora el id real `bowe_dick`.

**DECISIÓN SIN CONFIRMAR:** si se deshabilita Bowie & Dick, los días pasados que
decían «Faltó» pasan a «No ejecutado» (el estado se calcula con la
configuración de hoy, no se guarda). Los días con ciclos de Bowie & Dick no
cambian.

## Cómo quitar Bowie & Dick (verificado con los archivos reales)

- **Equipo nuevo sin Bowie & Dick:** en modo fábrica, borrar el programa de
  fábrica (`DELETE /fabrica/programas/bowe_dick`). No vuelve desde `factory/`
  ni con una actualización; el arranque elige el primer programa seleccionable.
- **Equipo entregado:** Bowie & Dick no se puede borrar (solo se borran los
  personalizados); se **deshabilita** en Opciones › Programas. Antes hay que
  elegir otro programa en Preciclo (no se deshabilita el seleccionado).
- Pruebas: `test_real_*` en `tests/test_preseleccion_programa_arranque.py`
  (normal, JSON de usuario ilegible, deshabilitado, borrado en fábrica).

## Pendiente

- Riesgo y trazabilidad sin actualizar; banco en el equipo.
- Fallas previas (también en `dev` sin estos cambios):
  `test_c2_programas_persistentes::test_usuario_con_valores_fuera_de_catalogo_no_es_ejecutable`,
  `test_s1_sen01_fuera_de_ciclo::test_camara_sin_lectura_run_no_queda_lista[preparado_state]`,
  `test_t16_s4_programas::test_cargar_configuracion_fija_el_config_antes_de_cargar`
  y las que dependen de los JSON de `cycles/user` reescritos por la suite.
