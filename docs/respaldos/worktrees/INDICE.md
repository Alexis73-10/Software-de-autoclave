# Carpetas sueltas de `.claude/worktrees/` (cierre_limpieza, 25-nov)

Ninguna estaba registrada en `git worktree list` (sus `.git/worktrees/<nombre>` ya no existían). Para verificarlas se calculó el árbol git de su contenido no ignorado (índice temporal, `git add -A` con el `.gitignore` de cada carpeta, `write-tree`) y se buscó un commit con el mismo árbol en ramas o etiquetas. Lo ignorado (`data/`, logs, `__pycache__`, `.pytest_cache`, `.bak`) es de ejecución y no se respaldó.

| Carpeta | Último cambio | Resultado | Respaldo |
|---|---|---|---|
| agent-a08c74e02fb125a60 | 28-oct | Idéntica a 104521e3 (en `dev`) | No hace falta |
| agent-a0aabd525ff218de0 | 28-oct | Idéntica a eb519b01 (en `dev`) | No hace falta |
| agent-a3ba6aab10149af62 | 29-oct | Idéntica a e8bf32fc (en `dev`) | No hace falta |
| agent-aafc9fa4694991c04 | 28-oct | Idéntica a fa3c4e5e (en `dev`) | No hace falta |
| agent-ab4543d8581c417c9 | 29-oct | Idéntica a ef295843 (en `dev`) | No hace falta |
| agent-ad1a3db2117cb7402 | 28-oct | Idéntica a 0cc86b81 (en `dev`) | No hace falta |
| agent-ad265c7339bc98e37 | — | Solo `.pytest_cache` (sin permiso de lectura), sin checkout | No hace falta |
| tanda-23-ain | 29-oct | Idéntica a 90e86ab0 (en `dev`) | No hace falta |
| tanda-23-docs | 29-oct | Idéntica a 891a6220 (en `dev`) | No hace falta |
| tanda-23-nucleo | 29-oct | Idéntica a 04000cf2 (en `dev`) | No hace falta |
| tanda-23-tools | 29-oct | Idéntica a bd4835cb (en `dev`) | No hace falta |
| tanda-23-ui | 29-oct | Idéntica a 3248589e (en `dev`) | No hace falta |
| anuncios-voz | 13-ago | Más cercana: 786c7357 (etiqueta `archivo/worktree-anuncios-voz`, rama remota `origin/worktree-anuncios-voz`). Diferencias sin commit: `data/autoclave.db*`, `data/preferences.json`, `src/autoclave.egg-info/*` y `docs/superpowers/plans/2026-08-12-anuncios-voz.md` (este último ya está en `dev`); además los `.pyc` que el commit versionaba y la carpeta ignora | `anuncios-voz.patch` = `git diff --binary 786c7357 <árbol de la carpeta>` sin `.pyc` ni `.claude/settings.local.json` (este está en el commit; la carpeta solo lo ignora). Se aplica con `git checkout 786c7357 && git apply --binary anuncios-voz.patch` |

## Worktrees registrados (paso 4)

| Carpeta | Rama | Resultado | Respaldo |
|---|---|---|---|
| `C:\Users\tecni\Documents\codigo_autoclave_fof` | `fuentes-offscreen` (5558e09a, unida a `dev` en dcf81ca7) | Limpia salvo un temporal del arnés de capturas (`src/autoclave/ui_qml/qml/_hor_23224.qml`, sin seguimiento); quitada con `git worktree remove --force` para poder borrar la rama | `codigo_autoclave_fof.patch` (el temporal) |
| `C:\Users\tecni\Documents\codigo_autoclave_cmp` | `composicion-modulos` (f51fd843, abierta) | Limpia; se conserva (la rama sigue abierta, decisión 3; ver `dudas.md` D-03) | No hace falta |
