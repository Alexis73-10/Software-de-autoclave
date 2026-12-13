# Cierre de la beta (1.0.0-beta.24) y paso al rc

Fecha: 13-dic. Autor y desarrollador del software: Cristian Cubides (`AUTORES.md`).

## 1. Estado al cierre

- Última entrega de la beta: **`1.0.0-beta.24`** (etiqueta `v1.0.0-beta.24`, commit `11f535c8`, `AppVerNum` 1.0.0.2024). Detalle de commits en `docs/versiones/HISTORIAL_VERSIONES.md`.
- `dev` y las etiquetas `v1.0.0-beta.23` y `v1.0.0-beta.24` empujadas a `origin` el 13-dic (avance rápido, sin divergencia).
- Lista de liberación §5.8: `docs/versiones/liberacion_1.0.0-beta.20.md`. Revisión de seguridad: `S_revision_seguridad.md` (SAF-B01..B08). Estimación ISO 14971 y restricciones de uso: sección «Cierre de la beta» de `docs/riesgos/registro_riesgos.md`.
- Las beta.21 a beta.24 se compilaron con `--sin-suite` (ver §3, suite).

## 2. Pendiente de la firma de Cristian Cubides (no aprobado en este cierre)

| Ítem | Estado |
|---|---|
| Criterio de aceptabilidad S/P del registro de riesgos (sección «Cierre de la beta») | ☐ **PENDIENTE DE FIRMA** |
| Lista de liberación §5.8 (`liberacion_1.0.0-beta.20.md`, columna «Firma» y firma de liberación) | ☐ **PENDIENTE DE FIRMA** |
| Columna «Aprobación» de la estimación de riesgos | ☐ **PENDIENTE DE FIRMA** |
| Residual **ALTO** de HAZ-CAL-F-03 (SAF-B03) y HAZ-ASI-04 (SAF-B05): baja a BAJO con la beta.24 (incluye el PR 51) solo tras aprobar los bancos CALF-B2 y ASI-B8 | ☐ Rigen las restricciones de uso 1 y 3 del registro hasta entonces |

Este documento no aprueba ni firma ninguno de esos ítems.

## 3. Pasa al rc (`1.0.0-rc.N`)

| # | Pendiente | Tipo | Referencia |
|---|---|---|---|
| RC-01 | Banco BCO-03/07 con un solo módulo de DO, **obligatorio antes de liberar**: la compuerta de composición menor que la base se abrió sin banco (opción B, 12-dic). | Banco | HAZ-CMP-09 (ALTA), REQ-154; `docs/mis_plans/prompt_banco_composicion_modulos.txt` |
| RC-02 | Esterilización por F0 (F0E): banco y verificación del indicador F0 en la estación, más la revisión de seguridad independiente. El PR 58 sigue **abierto** (sin unir a `dev`): no forma parte de la beta.24. | Banco + revisión + merge | PR 58 (`claude/project-thread-avazjz`) |
| RC-03 | Táctiles: asociación táctil→monitor tras 2 o 3 reinicios y un corte de energía. | Banco | HAZ-TAC-01, TAC-B1/TAC-B2 |
| RC-04 | Actualización silenciosa desde la USB: prueba con la instalación previa por Setup (primer uso del paso 11). | Banco | HAZ-ASI-01..04, ASI-B1..B8 |
| RC-05 | Aprobación de CALF-B2 y ASI-B8 con la beta.24 para cerrar el residual ALTO de SAF-B03 y SAF-B05. | Banco + firma | §2 |
| RC-06 | Fallas conocidas de la suite: `u10b`, `hor_b`, `t19_s2` (las corrige otro hilo; `t12_v12` y `t28_a14_m3` ya corregidas, pendientes de PR). Cada una necesita su informe de problema con evaluación de seguridad (§5.8.1). Hasta cerrarlas, las entregas se compilan con `--sin-suite`. | Código + informe | `liberacion_1.0.0-beta.20.md` §5.8.1 |

Los demás pendientes de la lista §5.8 (5.8.2, 5.8.5 a 5.8.7, decisiones SAF-B04 y AN-B08) siguen abiertos como estaban y también pasan al rc.
