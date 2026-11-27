# Tanda cierre_limpieza: cerrar lo pendiente y dejar el repositorio limpio (25-nov)

Trabajo sin supervisión. Responde, escribe informes y commits en español. Lee primero `CLAUDE.md`. Trabaja en el repositorio principal `C:\Users\tecni\Documents\codigo_autoclave` (hoy en la rama `modo-fabrica`, ya unida a `dev`, con cambios sin commit). Decisiones de Cristian Cubides del 25-nov: las seis de abajo, todas aceptadas.

## Reglas

- `docs/informes/cierre_limpieza/estado.md` (paso → Hecho/Pendiente, último commit) al día después de cada commit; al reanudar, sigue desde el primer paso pendiente y vuelve a mirar `git status` antes de actuar.
- Nada se pierde: antes de borrar una rama, un stash o una carpeta, deja una etiqueta o un `.patch` y verifica que existe y no está vacío. Si algo no se puede respaldar, no lo borres: anótalo en `docs/informes/cierre_limpieza/dudas.md`.
- No cambies código de producto salvo para resolver conflictos de unión o una falla de prueba causada por la unión; cualquier otro cambio, a `dudas.md`.
- Sin `push`, sin tocar ramas remotas y sin compilar la entrega.
- Un solo agente; subagentes solo si hacen falta (máximo 4) y sin suite completa.
- Si un paso queda bloqueado y lo siguiente depende de él, cierra con `BLOQUEADO:` en `CERRADO.txt`.

## Pasos

0. Respaldo inicial. Etiquetas locales `respaldo-pre-cierre-dev` (sobre `dev`) y `respaldo-pre-cierre-modo-fabrica`. Guarda `git diff` de los cambios sin commit en `docs/respaldos/cierre_25nov/sin_commit.patch` y la lista de archivos sin seguimiento en `sin_seguimiento.txt` (copia también esos archivos dentro de esa carpeta). Anota en `estado.md` la salida de `git status`, `git branch -vv`, `git worktree list` y `git stash list`.

1. Ajustes del 22-nov (decisión 1). `git switch -c ajustes-22nov dev` llevando los cambios sin commit (si hay conflicto, usa el `.patch` del paso 0). Excluye archivos de ejecución (`data/`, `.bak`, `__pycache__`, logs) que no deban versionarse. Corre las pruebas afectadas: `tests/test_motivos_y_acciones_por_causa.py`, `tests/test_no_abrir_oculto_en_ciclo.py`, las cuatro pruebas modificadas y las de i18n. Dos commits: código y pruebas; documentos sueltos (`docs/alarmas_y_notificaciones.txt`, `docs/informes/fuentes_offscreen/`, los planes y prompts sin seguimiento de `docs/mis_plans/`, incluidos `planeacion_sonda_ui.md`, `prompt_claude_code_sonda_ui.md` y este prompt). Une a `dev` con `--no-ff`.

2. `fuentes-offscreen` (decisión 2). Une a `dev` con `--no-ff`; resuelve conflictos conservando lo de las dos partes (en `CLAUDE.md`, la sección FOF y la de los ajustes del 22-nov).

3. Suite completa una sola vez sobre `dev` tras los pasos 1 y 2. Para cada prueba que falle, córrela sobre `respaldo-pre-cierre-dev`: si también falla allí es de base (lístala sin tocarla); si es nueva, corrígela si la causa es la unión y es clara; si no, `dudas.md`.

4. `composicion-modulos` (decisión 3): queda abierta, sin unir, pendiente del banco BCO-01 a BCO-07 y de las decisiones de su `R_informe.md`. Solo `git worktree prune` para quitar los registros sin carpeta (`codigo_autoclave_cmp` y `codigo_autoclave_fof`).

5. `tanda28` y `main` (decisión 4).
   - `tanda28`: verifica que lo de c27b1ebb y 4bbea3c5 ya está en `dev` (compara el contenido de cada archivo tocado y corre `tests/test_t28_a7_incoherencia_parametros.py` sobre `dev`). Si todo está, etiqueta `respaldo-tanda28` y borra la rama; si falta algo, no la borres y descríbelo en `dudas.md`.
   - `main`: etiqueta `respaldo-main-31oct` y borra la rama local.
   - Borra con `git branch -d` las ramas ya unidas a `dev` (`modo-fabrica`, `ajustes-22nov`, `fuentes-offscreen`).

6. Stashes (decisión 5). Exporta cada uno a `docs/respaldos/stashes/stash_<n>_<descripcion>.patch` con `git stash show -p --include-untracked`, más un `INDICE.md` (número, rama, fecha, mensaje, archivos). Verifica que cada `.patch` existe y no está vacío; luego elimínalos todos.

7. Carpetas sueltas de `.claude\worktrees\` (no registradas en `git worktree list`). Por cada una: si es un checkout con cambios sin commit o con commits que no están en ninguna rama ni etiqueta, exporta un `.patch` a `docs/respaldos/worktrees/<carpeta>.patch` (anótalo en el índice); después borra la carpeta. Si no puedes verificarla, no la borres y anótala en `dudas.md`.

8. Cierre. Commit de `docs/respaldos/` y de los informes en `dev`. En `CLAUDE.md` corrige solo los estados de rama que quedaron viejos (modo fábrica y fuentes offscreen ya unidas; composición de módulos abierta). Estado final esperado: en `dev`, `git status` limpio, `git worktree list` solo con el repositorio principal, ramas `dev` y `composicion-modulos`, sin stashes. Informe `docs/informes/cierre_limpieza/R_informe.md`: qué se unió, qué se borró y dónde quedó cada respaldo, fallas de base, dudas. Di explícitamente que no se compiló la entrega (decisión 6) y que el comando es `python tools/entrega/compilar_entrega.py` desde `dev` limpio; y que no se hizo push. Último acto: `docs/informes/cierre_limpieza/CERRADO.txt` (fecha, último commit de `dev`, resultado de la suite).
