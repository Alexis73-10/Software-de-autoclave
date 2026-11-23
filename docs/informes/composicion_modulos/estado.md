# Composición de módulos M31-U (CMP) — estado

Rama `composicion-modulos` (worktree `codigo_autoclave_cmp`, desde `dev` d0367ef2).
Planeación: `docs/mis_plans/planeacion_composicion_modulos.md`.

Decisiones de Cristian del 23-nov (en el chat de esta sesión):
- Código sin banco, **mapa fijo**: la conexión solo admite la composición base
  hasta el banco (BCO-02..04); CMP-06/07 quedan restringidos (el mapa se calcula
  y se prueba, pero el enlace sigue con las direcciones y cantidades fijas).
- P-5 = (a): la calibración de usuario y de fábrica viaja con la función al
  puerto nuevo, en la misma escritura que la reasignación.

| Paso | Contenido | Estado |
|---|---|---|
| A | `core/runtime/composicion_modulos.py`: catálogo, capacidad, mapa, compuerta, archivo, migración | Hecho |
| B | `asignacion_io`: capacidad desde la composición, necesidad, compactación, por defecto del equipo | Hecho |
| C | Contexto: carga de la composición, enlace, bloqueo por composición inválida | Hecho |
| D | Instalación: capacidad, compactación, listado de cableado, prueba de salidas | Pendiente |
| E | Opciones: cambio de composición (backend hecho; pantalla pendiente) | En curso |
| F | Reasignación: calibración con la función (P-5 a), recomendación CMP-16 (backend hecho; diálogo pendiente) | En curso |
| G | `configurar_modulo`: composición contra el catálogo (CMP-15, mínimo) | Pendiente |
| H | Riesgos, trazabilidad, CLAUDE.md, informe | Pendiente |

Último commit: —
