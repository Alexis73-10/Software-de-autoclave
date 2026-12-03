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

## Pendiente / recomendación (sin implementar)

- **Defensa en `/cycle/start`**: rechazar un programa que no cumpla
  `es_seleccionable` (hoy solo rechaza dañado). Toca la ruta de inicio del
  ciclo; espera la decisión de Cristian Cubides.
- La regla de `/cycle/select` sigue con sus códigos propios (no se cambió).
- Riesgo y trazabilidad sin actualizar.
- `test_c2_programas_persistentes.py::test_usuario_con_valores_fuera_de_catalogo_no_es_ejecutable`
  falla también en `dev` sin estos cambios (previa).
