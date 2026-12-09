# Lista de liberación — 1.0.0-beta.20 (NTC-IEC 62304 §5.8)

NTC-IEC 62304:2019 (IEC 62304:2006), Clase C. Fecha: 9-dic-2026. Estado: **BORRADOR; sin firmar.** Esta lista no declara que el software cumple la norma ni que esté aprobado por una autoridad: dice qué evidencia existe y qué falta.

- **Versión:** `1.0.0-beta.20`, `AppVerNum` 1.0.0.2020, etiqueta `v1.0.0-beta.20` (`ae6365f5`, sobre `4042e848`). Historial: `docs/versiones/HISTORIAL_VERSIONES.md`.
- **Uso previsto:** sin uso clínico; equipo de pruebas de Especifika (ver anomalías).
- **Leyenda:** ✔ evidencia existe · ◐ parcial · ✘ falta · **Firma** = la pone Cristian Cubides.

| § | Requisito | Estado | Evidencia | Qué falta | Firma |
|---|---|---|---|---|---|
| 5.8.1 | Verificación completa y resultados evaluados | ◐ | Pruebas de los cambios de la beta: 476 pasan (`docs/informes/cierre_beta/S_revision_seguridad.md` §1). Suite completa de 14 192 pruebas corrida aparte antes de compilar. | Informe de problema (§9) para cada falla conocida de la suite (`t12_v12`, `t28_a14_m3`, `u10b`, `hor_b`, `t19_s2`) con su evaluación de seguridad; banco del bloque BETA (PUE-B1..B5, CALF-B1..B3, ACT/ASI, TAC-B1..B2) y bancos anteriores pendientes. | ☐ |
| 5.8.2 | Anomalías residuales documentadas | ✔ (beta) / ◐ (histórico) | `docs/versiones/anomalias_conocidas_1.0.0-beta.20.md` | Reevaluar AN-01..AN-36 de la alpha.4 y lo abierto entre la alpha.4 y la beta.16 (A-06 de `cierre_1_0_checklist.md`). | ☐ |
| 5.8.3 | Anomalías evaluadas: no contribuyen a un riesgo inaceptable | ◐ | Estimación ISO 14971 en `docs/riesgos/registro_riesgos.md`, sección «Cierre de la beta». | Dos residuales **ALTO** abiertos (HAZ-CAL-F-03 / SAF-B03 y HAZ-ASI-04 / SAF-B05): aceptables para la beta solo con las restricciones de uso escritas; decisión de Cristian Cubides antes del rc. Aprobación del criterio de aceptabilidad propuesto. | ☐ |
| 5.8.4 | Versión documentada | ✔ | `src/autoclave/_version.py` (fuente única), etiqueta anotada con SHA-256 del Setup y del zip, `entrega/v1.0.0-beta.20_2026-12-08/SHA256SUMS.txt` firmado (Ed25519). | — | ☐ |
| 5.8.5 | Cómo se creó la versión (procedimiento y entorno) | ◐ | `tools/entrega/compilar_entrega.py` (`--etapa beta --sin-suite`), `packaging/*.spec`, `requirements.lock.txt`, `_build_info.py` generado en la compilación; memoria del proyecto sobre el PC de compilación. | Procedimiento escrito del entorno de compilación (versión de Python, PyInstaller, Inno Setup, ubicación de secretos y de la clave privada de firma) fuera de la memoria de las sesiones. | ☐ |
| 5.8.6 | Actividades y tareas terminadas | ◐ | Revisión de seguridad independiente de PUE/CAL-F/ACT/ASI/TAC (este cierre); trazabilidad REQ-140..REQ-151 en `docs/riesgos/matriz_trazabilidad.md`. | Solicitudes de cambio formales (SAF-B07, PRO-03); LAB y COR siguen en BORRADOR sin revisión independiente; aprobación del registro de riesgos (A-07). | ☐ |
| 5.8.7 | Archivo del software y la documentación | ◐ | Repositorio git con etiqueta; carpeta `entrega/` en el PC de compilación; USB E: con Setup, paquete ASI, sumas y firma. | Copia de archivo fuera del PC de compilación y plazo de conservación (vida del equipo o requisito reglamentario, el mayor), definido por el SGC de Especifika. | ☐ |
| 5.8.8 | Entrega confiable (sin corrupción ni cambio no autorizado) | ✔ | SHA-256 y firma Ed25519 verificadas en la USB, la copia y antes de aplicar (ACT/ASI); verificación posterior a la copia en la USB (`Write-VolumeCache`, comparación de `Get-FileHash`), aprendida del incidente de la beta.17. | Custodia de la clave privada de firma (AN-B10). | ☐ |

## Pendientes que requieren a Cristian Cubides

**Decisiones (antes del rc):**
1. SAF-B03: ¿rechazar la calibración forzada en CICLO? (recomendado: sí).
2. SAF-B05: ¿cómo evitar que la vuelta atrás de ASI interrumpa un ciclo? (recomendado: opción a, arranque detenido si la marca no se escribe).
3. SAF-B04: ¿excluir del forzado los sensores de la cámara segura, o exigir coherencia Tsat(P)–T?
4. Criterio de aceptabilidad de riesgo propuesto en el registro (sección «Cierre de la beta»).
5. `DECISIÓN SIN CONFIRMAR` de ASI (AN-B08).

**Banco (equipo real):** bloque BETA de `docs/mis_plans/hoja_pruebas_banco_equipo_pruebas.md`: PUE-B1..B5, CALF-B1..B3, ACT-B1..B9, ASI-B1..B8, TAC-B1..B2.

**Firmas:** columna «Aprobación» de la estimación del registro de riesgos y columna «Firma» de esta lista.

## Firma de liberación

| Rol | Nombre | Fecha | Firma |
|---|---|---|---|
| Autor y desarrollador del software | Cristian Cubides | | |
