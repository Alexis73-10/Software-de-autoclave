# Informe: cierre_limpieza (25-nov)

Trabajo sin supervisión según `docs/mis_plans/prompt_claude_code_cierre_limpieza.md` (decisiones 1 a 6 de Cristian Cubides del 25-nov). Estado paso a paso en `estado.md`; dudas y desvíos en `dudas.md` (D-01 a D-09).

**No se compiló la entrega (decisión 6).** El comando es `python tools/entrega/compilar_entrega.py`, desde `dev` limpio. **No se hizo push** ni se tocó ninguna rama remota.

## Qué se unió a `dev`

| Rama | Commits | Unión |
|---|---|---|
| `ajustes-22nov` (nueva, desde `dev` con los cambios sin commit de `modo-fabrica`) | f2a32ed9 código y pruebas (alarmas por causa, NO ABRIR oculto en ciclo, motivos nuevos, CIC-09/SEN-11 al salir de CICLO, sección en `CLAUDE.md`); 851e606e documentos sueltos (`docs/alarmas_y_notificaciones.txt`, `docs/informes/fuentes_offscreen/`, planes y prompts de `docs/mis_plans/`, incluido este prompt) | 3c8307be (`--no-ff`) |
| `fuentes-offscreen` (FOF) | 6 commits hasta 5558e09a | dcf81ca7 (`--no-ff`, sin conflictos; `CLAUDE.md` conserva FOF y los ajustes del 22-nov) |

Pruebas del paso 1 antes del commit: las dos nuevas, las cuatro modificadas y las 6 de i18n, 482 pasan; además precalentamiento, prevacío, `ui_bridge` y `test_t26_ald_detalle_alarmas` pasan archivo por archivo (la corrida conjunta se colgó, D-05; en la suite completa no se repitió).

Después de la suite: 07ef8b5d, `tests/test_t27_sin_esp32.py` exceptúa `docs/respaldos/` (los respaldos literales de este cierre citan el hardware retirado; es el único cambio en pruebas y no toca código de producto).

## Suite completa (paso 3)

Una vez sobre `dev` en dcf81ca7, `pytest tests -n 4`: **22 failed, 13113 passed, 11 skipped, 15 xfailed, 6 errors** (35 min 56 s). Salida en `suite_dev.txt`.

- Contra la base de `docs/informes/modo_fabrica/suite_base.txt` (20 fallos + 6 errores) solo hay dos más:
  - `test_t27_sin_esp32.py::test_no_quedan_rastros_del_esp32_fuera_de_las_excepciones`: causado por `docs/respaldos/` de este cierre; corregido en 07ef8b5d (pasa).
  - `test_t26_arq_revision.py::test_latido_se_renueva_en_cada_tick_retenido_aunque_verificar_sensores_lance`: intermitente en paralelo (ya anotado en el informe de modo fábrica); pasa solo en `dev`.
- Todos los fallos se corrieron también sobre `respaldo-pre-cierre-dev` (worktree temporal, ya quitado): las mismas 17 + 6 fallan allí. `test_c2_programas_persistentes.py::test_usuario_con_valores_fuera_de_catalogo_no_es_ejecutable` y `test_t28_a14_m3_brecha.py` dependen de los restos ignorados que deja la suite en `cycles/user` (`*.bak`, `fabrica_vistos.lst`): con ellos fallan también en la base (D-06).
- **Ninguna regresión causada por las uniones.**

Fallos de base (sin tocar): `test_c2_programas_persistentes` (1), `test_q1_r1p3_rango_calentamiento::test_hay_10_perfiles`, `test_t12_c07_c13_json::test_son_los_10_programas`, `test_t12_v12_ventana_referencia_en_cero` (3), `test_t17_copia_programa[estabilizacion]`, `test_s1_sen01_fuera_de_ciclo[preparado_state]`, `test_s9_planta_simulada[arranque_sin_presion-1..4]`, `test_t29_descompresion_fin_modo_solido` (6 programas de fábrica), `test_t28_a14_m3_brecha` (2) y los 6 errores de `test_hor_b_textos_contraste_qml`.

## Qué se borró y dónde quedó cada respaldo

| Qué | Acción | Respaldo |
|---|---|---|
| Cambios sin commit y archivos sin seguimiento de `modo-fabrica` | Pasaron a `ajustes-22nov` | `docs/respaldos/cierre_25nov/sin_commit.patch`, `sin_seguimiento.txt` y `sin_seguimiento/` |
| `dev` y `modo-fabrica` al empezar | — | Etiquetas `respaldo-pre-cierre-dev` (d0367ef2) y `respaldo-pre-cierre-modo-fabrica` (a977f51f) |
| Rama `main` (local) | Borrada con `-D` (D-09) | Etiqueta `respaldo-main-31oct` (fa58d851) |
| Ramas `modo-fabrica`, `ajustes-22nov`, `fuentes-offscreen` | Borradas con `-d` (unidas a `dev`) | Contenidas en `dev` |
| Rama `tanda28` | **No se borró**: A7 (c27b1ebb, 4bbea3c5) no está en `dev` (D-01, D-02) | La propia rama |
| 5 stashes | `git stash clear` | `docs/respaldos/stashes/stash_<n>_*.patch` + `INDICE.md`, y etiquetas `respaldo-stash-0..4` con el contenido completo, binarios incluidos (D-04) |
| Worktree `codigo_autoclave_fof` | Quitado (`git worktree remove --force`) | `docs/respaldos/worktrees/codigo_autoclave_fof.patch` (un temporal del arnés) |
| Worktree `codigo_autoclave_cmp` | **Conservado** (rama abierta; D-03) | — |
| 13 carpetas de `.claude/worktrees/` | 12 borradas: 11 idénticas a commits de `dev`, `anuncios-voz` con `.patch`; `agent-ad265…` sin permiso, queda (D-07) | `docs/respaldos/worktrees/INDICE.md` y `anuncios-voz.patch` |

## Estado final

- Rama actual `dev`; `git status` limpio tras el commit de cierre.
- Ramas locales: `dev`, `composicion-modulos` y `tanda28` (esta última por D-01; el prompt esperaba solo las dos primeras).
- `git worktree list`: el repositorio principal y `codigo_autoclave_cmp` (D-03; el prompt esperaba solo el principal, pero suponía que la carpeta no existía).
- Sin stashes.
- `composicion-modulos` queda abierta, sin unir, pendiente del banco BCO-01 a BCO-07 y de las decisiones de su `R_informe.md` (decisión 3).
- `CLAUDE.md`: modo fábrica y fuentes offscreen marcadas como unidas; composición de módulos anotada como abierta. El estado viejo de PAM queda sin tocar (D-08).

## Pendiente para Cristian Cubides

1. D-01/D-02: unir A7 de `tanda28` a `dev` o descartarlo.
2. D-03: quitar o no el worktree `codigo_autoclave_cmp`.
3. D-07: borrar como administrador `.claude/worktrees/agent-ad265c7339bc98e37`.
4. D-08 y D-09: estado de PAM en `CLAUDE.md`; revisar si algo de `main` (4 commits sin unión) falta en `dev`.
5. Compilar la entrega y hacer push cuando lo decida.
