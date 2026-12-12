# Esterilización por F0 (F0E, 12-dic-2026)

Pedido de Cristian Cubides (12-dic): que el equipo esterilice también solo con F0, sin importar el tiempo; que registre el F0 en todo el proceso, incluidas la descompresión y el secado; que lo muestre desde el primer segundo; y que no permita guardar un parámetro de F0 con letalidad insuficiente. Evaluación previa con la puerta de entrada de NTC-IEC 62304:2019 (función de seguridad, Clase C). Riesgos HAZ-F0E-01..03; trazabilidad REQ-141..REQ-144.

## Decisiones (Cristian Cubides, «de acuerdo», 12-dic)

| Id | Decisión |
|---|---|
| F0E-01 | `globals.criterio_fin` = `tiempo` \| `tiempo_y_f0` \| `solo_f0` reemplaza al bool `globals.F0`. Migración al cargar: true → `tiempo_y_f0`, false → `tiempo` (sin cambio de comportamiento), auditoría y `.bak`, sin SIS-06. Un valor desconocido se lee `tiempo_y_f0`. Solo laboratorio: fuera de lab el backend rechaza otro criterio (422 `f0_no_disponible`) y la fase lo trata como `tiempo`. |
| F0E-02 | Letalidad mínima con F0 como criterio: `F0_objetivo` >= 12 min (sólidos) y >= 8 min (líquidos, `DECISIÓN SIN CONFIRMAR`); con `solo_f0`, el objetivo debe alcanzarse a `temperatura_esterilizacion` dentro de `tiempo_max_f0` (`F0_objetivo <= tiempo_max_f0 × 10^((T_est − 121,1)/10)`). Código `COHERENCIA_F0`, al guardar (rechazo) y al cargar (`errores_programa`). |
| F0E-03 | Dos valores: F0 total del ciclo (`estado.f0_acumulado`, todas las fases del ciclo, también precalentamiento, prevacío, descompresión y secado; base `f0_final`) y F0 de exposición (`estado.f0_exposicion`, solo Calentamiento y Esterilización, el criterio de fin; base `f0_exposicion`, migración v18). Se calculan siempre en laboratorio, con cualquier criterio. Mismas reglas TMG-01 y pausa por DI o exposición; el tick de entrada a Calentamiento no suma a la exposición. |
| F0E-04 | `solo_f0`: la fase termina con `f0_exposicion >= F0_objetivo`, sin Referencia fuera de banda y sin falla en conteo; tope `globals.tiempo_max_f0` (min, 60, 5–240) → FALLO `est_timeout_f0`. Siguen las fallas de banda, C-03, C-13 y el debounce; sin piso de temperatura propio. `tiempo_y_f0` sin cambio (tope 2 × tiempo). |
| F0E-05 | Indicador «F0 (min)» en Ciclo en curso desde el primer segundo (`GET /cycle/current/progress.f0`): F0 total y, con F0 como criterio, «exposición / objetivo». Tirilla: «F0 exposición» y «F0 total» en el pie y encabezado «Fin por F0 · objetivo N min» con `solo_f0`. PDF: solo los valores, sin curva. Rol para editar: ingeniero (sin cambio). Sonda: Principal (HAZ-SEN-02). |

## Pendiente

- Confirmar el F0 mínimo de líquidos (8 min).
- Revisión de seguridad independiente y banco (bloque F0E): fin por F0 a 121 y 134 °C, tope, Referencia fuera de banda, indicador en la pantalla real (no verificado visualmente).
