# Estado de la tanda sonda_ui

Rama `sonda-ui` (worktree `.claude/worktrees/sonda-ui`), desde `dev` 2cf5c314.

| Paso | Estado | Commit |
|---|---|---|
| Precondición (cierre_limpieza cerrado, dev limpio) | Hecho | — |
| A. Diseño | Hecho | ver git log |
| B. Sonda, sesión, CLI, buzón y pruebas | Hecho | ver git log |
| C. MCP y skill | Hecho | ver git log |
| D. Accesibilidad | Hecho | ver git log |
| E. Verificación en vivo | Hecho | ver git log |
| F. Revisor y suite completa | Hecho | ver git log |
| K. Informe final, CLAUDE.md, riesgos, trazabilidad, CERRADO.txt | Hecho | ver git log |

Notas para reanudar: los archivos de datos del worktree (`data/`, `installation_profile.json`) no van en git; `tools/sonda_ui/preparar_datos.py` los copia. El lanzador busca `CERRADO.txt` en `docs/informes/sonda_ui/` del repositorio principal: el último acto lo escribe allí y en el worktree.
