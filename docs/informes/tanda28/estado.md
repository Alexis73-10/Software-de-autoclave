# Estado tanda28

| Paso | Estado | Commit |
|---|---|---|
| A7 | Hecho | (ver git log) |
| Revisor final + suite + CERRADO.txt | Pendiente | |

Corrección A7 (revisión H1/H2): `calibracion_atm.motivo_incoherente_empaque` (y `_limites`, `no_existe`, `tipo_invalido`) en es/en, prueba por AST de todo motivo emitible; se retira `incoherente` de `_CLAVES_CALIBRACION_ATM` (nadie lo emite) y `test_f6_codigos_rutas` usa `incoherente_empaque`.
