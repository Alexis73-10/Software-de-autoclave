# Prompt: tanda 28, flujo A — A7

Trabajo sin supervisión. A7. Ya hay trabajo de A7 sin commit en el árbol: revísalo, complétalo y commitéalo. Informes, comentarios y mensajes de commit en español. Máximo 4 subagentes a la vez; los subagentes no corren la suite completa (solo sus pruebas); revisor de seguridad donde se indica y revisor final sobre el diff. Lleva `docs/informes/tanda28/estado.md` (paso → Hecho/Pendiente, último commit) al día tras cada commit y, al reanudar, sigue desde el primer paso pendiente; si el árbol tiene cambios sin commit de un paso Pendiente, revísalos, complétalos y commitéalos con el prefijo del paso. Sin push. Hallazgos numerados con severidad (`AJ28A-NN`). Lo que decidas sin confirmación de Cristian se marca `DECISIÓN SIN CONFIRMAR`.

**Entorno.** Trabajas en el worktree `C:\Users\tecni\Documents\codigo_autoclave_t28`, rama `tanda28`, creada desde la punta de `tanda27`. La tanda 27 sigue corriendo en `C:\Users\tecni\Documents\codigo_autoclave` y hay otros 3 flujos (28, 28b, 28c, 28d menos este) en worktrees hermanos: NO toques otras carpetas, ni las ramas `tanda27`, `dev` ni las de los otros flujos. Corre todo (pytest, QML, scripts) desde esta carpeta con `PYTHONPATH=<worktree>\src`. Hay varias suites corriendo a la vez: no uses el puerto 8000 en las pruebas (puerto 0 o 127.0.0.1 efímero), no compiles (PyInstaller) y, si un fallo parece de puertos, CPU o tiempo, repítelo solo antes de darlo por válido. Al terminar NO unas a `dev`: deja la rama `tanda28` lista y escribe `docs/informes/tanda28/CERRADO.txt` (fecha, último commit de la rama, resultado de la suite completa con `pytest tests`). La unión la hace el director.

**Archivos compartidos.** Para evitar conflictos con los otros flujos: tu informe va en `docs/informes/tanda28/A_informe_a.md` (una sección por punto, no en `A_informe.md`); las filas de banco van a la hoja de banco T28 y las notas de riesgos, trazabilidad y `CLAUDE.md` se agregan como bloques nuevos al final de su sección, sin reordenar ni reescribir lo existente. Donde un punto dice «T27», «tanda 27» o `A_informe.md`, léase T28, tanda 28 y tu archivo de informe.

Cada punto lleva commit propio con el prefijo indicado. Al terminar cada punto, sus pruebas en verde; al terminar todos, suite completa en verde. Ninguna prueba de seguridad se relaja.

- **A7. Mensaje de incoherencia equivocado en Parámetros del equipo (Cristian, 5-nov).** Commit propio `A7`, sección en `A_informe.md`, junto con A6 y antes de la depuración.
  - Síntoma: al cambiar `presion_suministro_vapor` el rechazo dice «La presión de empaque debe quedar al menos 20 kPa sobre la atmosférica y el vacío de empaque al menos 10 kPa por debajo», que no corresponde.
  - Causa: `ConfigManager._incoherencia` y `_incoherencia_limites` devuelven el mismo código `"incoherente"`, y `parametros_equipo_controller._MENSAJES` lo traduce siempre a `opciones.equipo_err_empaque`.
  - Corrección:
    1. Backend: códigos distintos por regla, con detalle en la respuesta 422:
       - `incoherente_empaque`, con `presion_empaque`, `vacio_empaque`, `presion_atmosferica` y los márgenes;
       - `incoherente_limites`, con `regla` (`suministro_bajo_alivio` | `alivio_bajo_fondo` | `corte_bajo_alivio_chaqueta`) y los valores vigentes y propuestos de fondo, suministro, alivio de cámara, alivio de chaqueta y `presion_max_chaqueta_control`.
       - Revisa `backend/rutas/sistema.py:752`, el texto del 422 y `sesion_backend.codigos_conocidos`. Mantén `"incoherente"` solo si algún cliente lo necesita, y anótalo.
    2. UI: texto i18n es/en propio por regla, con los valores en las unidades vigentes. Ejemplo: «La presión de suministro de vapor debe quedar por debajo de los alivios de cámara ({alivio_camara}) y de chaqueta ({alivio_chaqueta}).» El mensaje se ve dentro de la ventana de ajuste (misma corrección que A6), sin `elide`.
    3. La ventana de ajuste muestra el rango válido efectivo de los parámetros acoplados (suministro, alivios, fondo, `presion_max_chaqueta_control`, empaque, vacío, atmosférica), calculado por el backend con la misma función que valida (`min_efectivo`/`max_efectivo` en la lectura de los parámetros del equipo), no repetida en QML.
    4. Pruebas:
       - cada regla devuelve su código y su texto;
       - suministro ≥ alivio da el texto de límites, nunca el de empaque;
       - el rango efectivo coincide con la validación;
       - cobertura por AST de todas las causas de `PUT /global_params` con texto es/en.
  - No cambies las reglas ni los márgenes. Fila en la hoja de banco T27.

## Restricciones

- Sin cambio funcional fuera de lo descrito. Ninguna prueba de seguridad se relaja.
- Suite completa con `pytest tests`. Sin push. Cualquier duda de seguridad: se anota `DECISIÓN SIN CONFIRMAR` y se sigue con la opción más conservadora.
