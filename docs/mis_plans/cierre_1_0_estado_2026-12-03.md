# Cierre de la 1.0: estado al 3-dic-2026 (camino a RC)

Actualiza `cierre_1_0_estado_2026-11-09.md` y `cierre_1_0_checklist.md`. Base:
`dev` en `1.0.0-beta.12` (72bf618). Verificado en el código y en `docs/`; lo de
banco no se puede saber desde el repositorio.

## Veredicto

**Todavía no está para RC.** El criterio del checklist para pasar de beta a rc
es el banco aprobado, con las funciones congeladas. Desde el 9-nov siguieron
entrando funciones (TIR, ACT, rama de laboratorio) y el banco de las tandas 31
a 35, CRI, PAM, RCB, PRI, FAB, TIR y ACT no tiene resultados registrados.

## 1. Software (se puede hacer ya, sin equipo)

| Id | Qué | Estado 3-dic |
|---|---|---|
| A-04 | Suite verde con `-n auto` | En curso: rama `actualizar-pruebas-dev` (8 pruebas puestas al día, falta correr la suite completa). Faltan además las intermitentes en paralelo. |
| A-01 | Indicador de puerta con DI vencida (no decir «PUERTA CERRADA» con la trama DI vieja) | Sin hacer: `IndicadorPuerta.datosVigentes` sigue siendo solo la conexión. |
| A-05 | `/cycle/abort` idempotente | Sin hacer. |
| A-06 | Anomalías conocidas | La última es la de la alpha.4; falta la de la beta actual. |
| A-07 | Registro de riesgos con P/S y aprobación | Sigue «BORRADOR» y con 3 «por completar». |
| — | Riesgo y trazabilidad de los ajustes recientes | Sin actualizar: ajustes 12-nov, 22-nov y 27-nov, preselección del programa (2/3-dic). |
| A-12 | `docs/referencia/parametros_software.accdb` versionado | Sigue versionado. |
| A-03 | Hoja de banco al día | Sin verificar (precondiciones viejas). |
| — | JSON de programas sin la marca CRI | Cada instalación nueva anota una «migración CRI» que no hubo; los de fábrica se migran en memoria en cada arranque. Basta agregar la marca a los 12 JSON (y ajustar `test_cri_migracion`/`test_t28_a14_m3_brecha`). |
| — | Push | `origin/dev` está en d0367ef (23-nov): 48 commits de `dev` (hasta la beta.12) solo existen en este PC. Riesgo de pérdida. |

Resuelto desde el 9-nov: A-08 (la entrega ya acepta beta/rc/final) y AUT-R3
(los vectores INSA/REIA pasan, sin skip).

## 2. Ramas sin unir a `dev`

- `composicion-modulos` (11 commits): espera el banco BCO-01..07 y 5 decisiones.
- `laboratorio-autoclave` (Software de laboratorio): **función nueva**; si entra, va antes del congelamiento o queda para la 1.1.
- `tanda28` (A7, 2 commits de textos de calibración atmosférica): pequeña, se puede unir o descartar.

## 3. Banco (solo en el equipo)

Del checklist siguen sin resultado registrado: B-01 primer ciclo real, B-03
fc04 ×16, B-04 AI 09–16 calibradas, B-05 exactitud PT100/AI (liberación
clínica), B-06 VCH-01 (modo chaqueta), B-10 bloque M, B-11 bloque T23, B-14
líquidos con vidrio. Además, de lo hecho después:

- **HAZ-CAS-02 (ALTA):** calibrar `pres_chaqueta` con patrón antes de liberar (la cascada depende de ella).
- Bloques T31 (entrega), T32 (contrapresión), T33 (cascada, tope 350), CRI, PAM (PAM-00 primero), M2-REC-01, T34, RCB, PRI, FAB, TIR, ACT-B1..B9, y la prueba de hoy (preselección e inicio).
- Puerta con actuador real (HAZ-IO-07).

## 4. Decisiones de Cristian Cubides

- C-01 alcance de la 1.0 (equipo de pruebas o liberación clínica) y C-02 licencia L1/L2: las que más cambian el camino.
- C-03 MED-01 (PT100 ±1,1 °C frente a `brecha_error_temperatura` 0,1 °C); C-04 CIC-19 sin debounce; C-05..C-09 del checklist.
- AJ27-01 (MEDIA): motor de puerta o bomba de vacío en modo prueba pueden quedar ON sin tope con la pantalla abierta.
- HAZ-ENT-04, M2-REC en ESTABLE_PREESTERILIZACION, PAM-P1, B-1/B-2 de la T32, y todas las `DECISIÓN SIN CONFIRMAR` de los R_informe (C-10).
- Calendario de Reportes: días pasados «Faltó» → «No ejecutado» si se deshabilita Bowie & Dick.
- Copia de respaldo de la clave privada de firma (ACT).

## Orden sugerido

1. Push de `dev` y de las etiquetas (respaldo).
2. Decidir C-01/C-02 y **congelar funciones** (qué hacer con `laboratorio-autoclave` y `composicion-modulos`).
3. Suite verde (A-04), A-01, A-05, marca CRI, A-12.
4. Riesgos y trazabilidad al día (A-07 y los ajustes sin registrar), anomalías conocidas (A-06), hoja de banco (A-03).
5. Banco completo y decisiones C; entonces `1.0.0-rc.1`.
