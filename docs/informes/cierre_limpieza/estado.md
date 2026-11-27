# Estado: cierre_limpieza

| Paso | Estado | Último commit |
|---|---|---|
| 0 Respaldo inicial | Hecho | (sin commit; etiquetas respaldo-pre-cierre-dev d0367ef2, respaldo-pre-cierre-modo-fabrica a977f51f) |
| 1 Ajustes 22-nov | Hecho | f2a32ed9 (código y pruebas), 851e606e (docs), merge 3c8307be en dev |
| 2 fuentes-offscreen | Hecho | merge dcf81ca7 en dev (sin conflictos; CLAUDE.md con FOF y ajustes 22-nov) |
| 3 Suite completa | Hecho: 22 failed, 13113 passed, 11 skipped, 15 xfailed, 6 errors (35 min, -n 4); 0 regresiones de la unión; test_t27_sin_esp32 (por docs/respaldos/) corregida | 07ef8b5d |
| 4 composicion-modulos (prune) | Hecho: prune sin efecto (las carpetas existían); fof quitado con respaldo; cmp conservado (D-03) | 07ef8b5d |
| 5 tanda28 y main | Hecho: main → etiqueta respaldo-main-31oct (fa58d851) y borrada; modo-fabrica, ajustes-22nov, fuentes-offscreen borradas (-d); tanda28 NO borrada (D-01) | 07ef8b5d |
| 6 Stashes | Hecho: 5 exportados a docs/respaldos/stashes/ (INDICE.md) + etiquetas respaldo-stash-0..4; git stash clear | 07ef8b5d |
| 7 Carpetas .claude/worktrees | Hecho: 12 de 13 borradas (11 idénticas a commits de dev, anuncios-voz con .patch); agent-ad265… sin permiso (D-07) | 07ef8b5d |
| 8 Cierre | Hecho: CLAUDE.md, R_informe.md, commit de respaldos e informes; CERRADO.txt | (ver git log) |

## Situación inicial (25-nov)

```
$ git status --short
 M CLAUDE.md
 M src/autoclave/core/runtime/alarmas_i18n.py
 M src/autoclave/core/runtime/motivos_fase.py
 M src/autoclave/i18n/en.json
 M src/autoclave/i18n/es.json
 M src/autoclave/state_machine/cycle_phases/precalentamiento.py
 M src/autoclave/state_machine/cycle_phases/prevacio.py
 M src/autoclave/state_machine/state_machine.py
 M src/autoclave/ui_qml/bridge/ui_bridge.py
 M src/autoclave/ui_qml/qml/Componentes/SeccionEstadoSeguro.qml
 M tests/test_esterilizacion_fase.py
 M tests/test_secado_fase.py
 M tests/test_t12_c13_excursion_referencia.py
 M tests/test_x9_d9_13_4_ticket_motivos_idioma.py
?? docs/alarmas_y_notificaciones.txt
?? docs/informes/cierre_limpieza/
?? docs/informes/fuentes_offscreen/
?? docs/mis_plans/planeacion_composicion_modulos.md
?? docs/mis_plans/planeacion_demo_movil.md
?? docs/mis_plans/planeacion_sonda_ui.md
?? docs/mis_plans/prompt_banco_composicion_modulos.txt
?? docs/mis_plans/prompt_claude_code_cierre_limpieza.md
?? docs/mis_plans/prompt_claude_code_fuentes_offscreen.md
?? docs/mis_plans/prompt_claude_code_sonda_ui.md
?? docs/respaldos/
?? tests/test_motivos_y_acciones_por_causa.py
?? tests/test_no_abrir_oculto_en_ciclo.py

$ git branch -vv
+ composicion-modulos f51fd843 (C:/Users/tecni/Documents/codigo_autoclave_cmp) docs(cmp): CERRADO.txt y estado
  dev                 d0367ef2 [origin/dev] Merge rama modo-fabrica: modo fábrica y liberación del equipo
+ fuentes-offscreen   5558e09a (C:/Users/tecni/Documents/codigo_autoclave_fof) FOF: cierre del trabajo
  main                fa58d851 [origin/main] Merge branch 'dev'
* modo-fabrica        a977f51f docs(fab): decisiones urgentes cerradas por delegación de Cristian Cubides
  tanda28             4bbea3c5 fix(A7/H1,H2): texto de motivo para incoherente_empaque en calibración atmosférica y retiro de la clave incoherente

$ git worktree list
C:/Users/tecni/Documents/codigo_autoclave     a977f51f [modo-fabrica]
C:/Users/tecni/Documents/codigo_autoclave_cmp f51fd843 [composicion-modulos]
C:/Users/tecni/Documents/codigo_autoclave_fof 5558e09a [fuentes-offscreen]

$ git stash list
stash@{0}: On revision-visual: 21-nov: copia ya commiteada en dev (090d466f, 7b5c2873)
stash@{1}: On ciclo-prion: ajuste abrir_puerta_descarga (siguiente version)
stash@{2}: On dev: sin-seguimiento antes de compilar alpha.15 (2026-11-04)
stash@{3}: WIP on dev: 488b1cd docs: corregir referencia obsoleta a chequeo de falla removido
stash@{4}: On dev: runtime files before merge to main
```

Respaldo de cambios sin commit: docs/respaldos/cierre_25nov/sin_commit.patch (35929 bytes); archivos sin seguimiento listados en sin_seguimiento.txt y copiados en sin_seguimiento/.
