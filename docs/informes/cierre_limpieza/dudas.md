# Dudas y desvíos del cierre_limpieza (25-nov)

## D-01. `tanda28` NO está en `dev`: la rama no se borra (paso 5)

La verificación de c27b1ebb y 4bbea3c5 (A7: mensaje de incoherencia propio por regla en Parámetros del equipo, y H1/H2) contra `dev` dio que **su contenido no llegó a `dev`**:

- `tests/test_t28_a7_incoherencia_parametros.py` no existe en `dev`.
- Faltan en `i18n/es.json` y `en.json` las claves `opciones.equipo_err_empaque`, `equipo_err_limites`, `equipo_err_limites_suministro`, … (0 de 7 líneas añadidas presentes) y `calibracion_atm.motivo_incoherente_empaque/_limites` (0 de 4).
- `config_manager.py`: 28 de 95 líneas añadidas presentes (`dev` tiene los códigos `incoherente_empaque` e `incoherente_limites`, pero no el detalle de la regla rota con los valores propuestos ni `_NOMBRE_LIMITE`).
- `backend/rutas/sistema.py` 5/13, `parametros_equipo_controller.py` 8/47, `OpcionesParametrosEquipo.qml` 14/55, `sesion_backend.py` 1/3, `tests/test_f6_codigos_rutas.py` 0/1.
- `docs/informes/tanda28/A_informe_a.md` y `estado.md` no existen en `dev`; la sección «Parámetros del equipo: mensajes de incoherencia (tanda 28, A7)» no está en `CLAUDE.md`.

Base común con `dev`: 3f5e8c41 (5-nov, tanda 27). La rama `tanda28` queda **sin borrar** (no se le puso la etiqueta `respaldo-tanda28`, que el prompt pedía solo para el caso de borrarla). Decisión de Cristian Cubides: unir A7 a `dev` (habrá conflictos con lo posterior al 5-nov en `config_manager.py`, i18n y la pantalla de Parámetros del equipo) o descartarlo. Resultado de correr la prueba de la rama sobre el código de `dev`: ver D-02.

## D-03. Carpetas de worktree registradas que sí existen (paso 4)

El prompt suponía que `codigo_autoclave_cmp` y `codigo_autoclave_fof` eran registros sin carpeta, pero **las dos carpetas existen**, así que `git worktree prune` no las quita (ver informe).

## D-04. Stashes con binarios

`git stash show -p --include-untracked` no guarda el contenido de los binarios («Binary files differ»: 537 en stash@{2}, 10 en stash@{3}, 33 en stash@{4}). Con `--binary` el stash@{2} pesa 224 MB (es casi entero una copia de trabajo `_suites_t11/integ/` y `Claude outputs/`), demasiado para versionarlo. Se guardaron los `.patch` de texto, como pide el prompt, y además una etiqueta local `respaldo-stash-<n>` sobre el commit de cada stash, que lo conserva completo (sin push: solo en este repositorio).

## D-05. Cuelgue de una corrida combinada de pruebas

En el paso 1, la corrida conjunta de `test_precalentamiento_fase`, `test_prevacio_*`, `test_t26_ald_detalle_alarmas`, `test_t28_a12_prevacio` y `test_ui_bridge` no terminó en 14 min y se detuvo. Cada archivo por separado pasa (incluido `test_t26_ald_detalle_alarmas`, 12/12 en 3 s). No se investigó más; ver si se repite en la suite completa (paso 3).

## D-02. Prueba A7 de `tanda28` sobre el código de `dev`

`tests/test_t28_a7_incoherencia_parametros.py` (tomada de `tanda28`, copia temporal ya borrada) corrida contra `dev` (dcf81ca7): **21 fallos, 14 pasan** (p. ej. `test_todo_motivo_de_calibracion_atm_tiene_texto_es_en`). Confirma D-01: A7 no está en `dev`.

## D-06. Fallos de la suite que dependen del entorno

`test_c2_programas_persistentes.py::test_usuario_con_valores_fuera_de_catalogo_no_es_ejecutable` pasa en un checkout limpio de `respaldo-pre-cierre-dev` y falla en el repositorio principal; falla igual en la base al copiarle los `cycles/user/*.bak` y `fabrica_vistos.lst` ignorados que deja la propia suite. Es de base (ya estaba en `docs/informes/modo_fabrica/suite_base.txt`) y depende de esos restos de ejecución; no se tocó. Con `test_t28_a14_m3_brecha.py` pasa algo parecido: falla en la suite, pasa solo en `dev` y en la base.

## D-07. `.claude/worktrees/agent-ad265c7339bc98e37` no se pudo borrar

Solo contiene `.pytest_cache`, con permisos que niegan el acceso a la cuenta (lectura y borrado: «Acceso denegado»). No es un checkout ni tiene nada que respaldar. Quedó en su sitio; se puede borrar como administrador (no versionada, no afecta a git).

## D-08. Otro estado de rama viejo en `CLAUDE.md`, sin tocar

La sección PAM dice «Rama `pam-presion-add-margen`, sin unir a `dev`», pero esa rama ya no existe (limpieza del 22-nov: todo en `dev`). El prompt pedía corregir solo modo fábrica, fuentes offscreen y composición de módulos; se deja para Cristian Cubides.

## D-09. `main` borrada con `-D`

`main` (fa58d851, 31-oct) no estaba contenida en `dev`: tiene 35 commits fuera de `dev`, de ellos 4 sin ser uniones (5fe9e1c1 reorganizar entrega de diseño UI v2, 0f79cb06 íconos SVG, d5e602fe audios de puerta, 3d55cc1d máquina de estados de AdvancedDoor), al parecer integrados en `dev` por otra vía o reemplazados (no se comparó contenido; el prompt pedía solo etiqueta y borrado). `git branch -d` no la habría borrado; se borró con `-D` después de crear y verificar la etiqueta `respaldo-main-31oct` (fa58d851), que la conserva entera. `origin/main` no se tocó.
