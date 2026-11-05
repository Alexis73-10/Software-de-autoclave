# Tanda 28, flujo A — informe (A7)

## A7. Mensaje de incoherencia equivocado en Parámetros del equipo

**Causa.** `ConfigManager._incoherencia` y `_incoherencia_limites` devolvían el mismo código `"incoherente"`, que la UI traducía siempre a `opciones.equipo_err_empaque`.

**Corrección (sin cambiar reglas ni márgenes).**
- Backend (`config_manager.py`, `rutas/sistema.py`): `incoherente_empaque` (detalle: `presion_empaque`, `vacio_empaque`, `presion_atmosferica`, márgenes) e `incoherente_limites` (detalle: `regla` ∈ `suministro_bajo_alivio` | `alivio_bajo_fondo` | `corte_bajo_alivio_chaqueta` | `sin_referencia`, valores `vigentes` y `propuestos`, margen). La función única `_incoherencia_detalle` decide; la usan `fijar` y el rango efectivo. El 422 lleva el detalle.
- Rango efectivo: la lectura de parámetros publica `min_efectivo`/`max_efectivo` (bisección con la misma función que valida; sin acople o con vigente incoherente, `min`/`max`).
- UI: textos es/en por regla con valores en las unidades vigentes, dentro de la ventana de ajuste y la banda (que crece con el texto, sin `elide`); la ventana muestra el rango efectivo y la línea «Acotado por otros parámetros».
- `sesion_backend.codigos_conocidos` reconoce los dos códigos. `"incoherente"` se conserva solo en `_CLAVES_CALIBRACION_ATM` (filas viejas del historial); `incoherente_empaque` se añadió ahí porque la calibración atmosférica ahora lo recibe.

**Pruebas.** `tests/test_t28_a7_incoherencia_parametros.py` (cada regla con su código y texto; suministro ≥ alivio nunca da el de empaque; rango efectivo = validación; cobertura por AST de las causas de `PUT /global_params` con texto es/en). Fila de banco T28-A7.

**Hallazgos.**
- AJ28A-01 (BAJA): el rango efectivo se calcula por bisección con paso 0,01 (1 en enteros); es exacto para reglas lineales. `DECISIÓN SIN CONFIRMAR`.
- AJ28A-02 (BAJA): `incoherente_limites` con `regla: sin_referencia` tiene texto propio (falla cerrada sin valores de referencia). `DECISIÓN SIN CONFIRMAR`.
