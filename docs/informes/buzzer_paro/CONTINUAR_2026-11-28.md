# Dónde quedamos (27-nov) y qué falta para continuar (28-nov)

Sesión del 27-nov con Cristian Cubides. Detalle técnico completo en
`docs/informes/buzzer_paro/R_informe.md`; resumen para el repositorio en la sección
«Ajustes 27-nov» de `CLAUDE.md`.

## Estado del repositorio

- Rama de trabajo `buzzer-arranque-carga`, unida a `dev` por avance rápido.
- `dev` = `824a1ad8 chore(ver): 1.0.0-beta.9`. Etiquetas locales `v1.0.0-beta.8` (a55e19f9) y
  `v1.0.0-beta.9` (824a1ad8). **Sin push**: `git push origin dev v1.0.0-beta.8 v1.0.0-beta.9`.
- Commits de la sesión (sobre `aab95cd8`, beta.7):
  - `634faf17` buzzer y paro, arranque, botón Carga e impresora
  - `209bee35` versión larga del ticket de arranque sin cortar a 32 columnas
  - `a55e19f9` chore(ver): 1.0.0-beta.8
  - `e210645f` sin Bowie & Dick el equipo arranca con otro programa
  - `824a1ad8` chore(ver): 1.0.0-beta.9

## Entregas

| Versión | Carpeta | En la USB E: «AUTOCLAVE» |
|---|---|---|
| beta.8 | `entrega/v1.0.0-beta.8_2026-11-27/` | **Sí** (raíz). La beta.3 quedó en `E:\anteriores\` |
| beta.9 | `entrega/v1.0.0-beta.9_2026-11-27/` | **No**: la USB estaba desconectada al terminar |

SHA-256 del Setup beta.9: `91e13d447da7c6a355fa7dc51336546b466cb90f4d8ea14cc96857190bd88e37`.

**Primer paso de mañana:** conectar la USB y copiar `entrega\v1.0.0-beta.9_2026-11-27\usb\*` a
su raíz (mover antes `Autoclave_Setup_1.0.0-beta.8.exe` a `E:\anteriores\`), verificar el hash e
instalar la beta.9 en el equipo. La beta.8 instalada en el equipo **no arranca** si falta Bowie &
Dick (ver abajo).

Las dos se compilaron con `--sin-suite`. La suite en paralelo (`pytest tests -n auto`) da 21 fallos
y 6 errores que ya fallaban igual en `dev` antes de la sesión (verificado corriéndolos sobre
`aab95cd8` en un worktree aparte). Además, `test_t26_arq_revision::test_latido_se_renueva...` y
dos de `test_t28_a14_m3_brecha` fallan solo bajo carga en paralelo: solos pasan.

## Qué se hizo

1. **Buzzer y paro de emergencia.** El patrón avanzaba con el tick de 0,5 s; el ALL_OFF del paro
   (cada 1 s) apagaba el buzzer; en CICLO el paro no sonaba; los estados apagaban el buzzer en cada
   tick. Ahora: hilo propio de 10 ms con latido del lazo, pausa durante el ALL_OFF, emergencia en
   todos los estados (también CICLO). Revisión de seguridad hecha (sin hallazgos altos; SAF-01,
   SAF-04 y las preguntas 1 y 2 corregidos).
2. **Fallo de arranque en «Cargando configuración».**
   - La etapa se reintenta 3 veces y la pantalla ya muestra el código.
   - En el equipo (beta.8) salió **`ARR_CICLO_DEFECTO`**: el programa Bowie & Dick (`bowe_dick`)
     no se carga ni de `factory` ni de `user`, en los 3 reintentos.
   - Causa posible confirmada en el código: el modo fábrica permite **borrar** Bowie & Dick
     (`gestion_programas.borrar_fabrica` solo impide borrar el seleccionado). La otra posibilidad
     es que su JSON sea ilegible. Sin el log no se sabe cuál.
   - En la beta.9: sin Bowie & Dick el equipo **arranca** con el primer programa habilitado
     preseleccionado (etapa degradada `ARR_CICLO_DEFECTO`); el programa que no se pudo leer queda
     en el log (antes era un `print` perdido).
   - También: `numeros_usados.json` ya no se carga como programa (degradaba todos los arranques,
     visto en el log del 7-nov).
3. **Botón «Carga» de Preciclo:** desaparece con «Registro de carga obligatorio» en No.
4. **Impresora térmica** (nueva de prueba: SUPERRISC S31, USB 0FE6:811E, papel de 56 mm):
   - En este PC: cola `Impresora_Termica` reasociada de USB005 a **USB006**, quitada la marca «sin
     conexión», borrados ~148 trabajos atascados. Pruebas en papel A–F: la F (ticket corregido)
     salió bien.
   - Código: logo por columnas (`bitImageColumn`; el raster corrompía el ticket), ticket de
     arranque a 32 columnas, autocorrección de la cola en el programa, no se envía a una cola sin
     conexión, rol `--rol reparar-impresora`, paso 09 del Setup (tarea SYSTEM al iniciar Windows)
     y botón «Imprimir prueba» en Parámetros del equipo › Impresión.

## Qué falta (en orden)

1. Copiar la beta.9 a la USB e instalarla en el equipo (ver arriba).
2. **Diagnóstico de `ARR_CICLO_DEFECTO`**: traer del equipo
   `D:\Especifika\Autoclave\datos\data\backend.log` y la carpeta
   `D:\Especifika\Autoclave\datos\programa\autoclave\cycles` completa. Revisar:
   - si existe `bowe_dick.json` en `factory\` y en `user\`;
   - si `bowe_dick` aparece en `user\fabrica_borrados.lst`;
   - con la beta.9, la línea «No se pudo cargar el programa ...» del log.
   Preguntar a Cristian si borró Bowie & Dick en modo fábrica.
3. Según el resultado: **recuperar Bowie & Dick** en el equipo y decidir si el modo fábrica debe
   impedir borrarlo (propuesta: 409 `programa_por_defecto` en `borrar_fabrica`; decisión de
   Cristian, toca lo decidido en D-05..07 del modo fábrica).
4. **Banco** (hoja en `R_informe.md`):
   - paro en PREPARADO y durante un ciclo: 4 pitidos rápidos continuos, sin cortes; soltar y
     confirmar; fallo o cancelación: dos cortos y uno largo distinguibles; modo prueba; buzzer que
     no queda encendido al matar el lazo; sin `DISCREPANCIA_SALIDAS` en DO 25;
   - paso 09 del Setup en el PC industrial (instalar, Reparar, desinstalar) — **no se ha ejecutado
     en un equipo real**;
   - cambio de impresora en caliente y con reinicio; «Imprimir prueba»; ticket de arranque a 32
     columnas con modelo y serie largos;
   - botón «Carga» con el registro en Sí y en No.
5. Decisiones pendientes de Cristian:
   - **DO 25 (buzzer): ¿relé o transistor?** La emergencia conmuta ~15 veces/s; con relé se
     desgasta rápido (alargar pasos o usar buzzer con patrón propio).
   - **Secuencias del buzzer:** hoy hay 3 definidas y 2 en uso (`BEEP_EMERGENCY`, `BEEP_FALLO`;
     `BEEP_ALARMA` sin uso). Definir qué alarmas suenan, por prioridad (IEC 60601-1-8), y su
     silenciado.
   - SAF-02 de la revisión: con paro real en CICLO la emergencia tapa el aviso de «cámara segura»
     y no se repite.
   - Con el registro de carga en No ya no se puede registrar la carga de forma opcional.
   - `DECISIÓN SIN CONFIRMAR` del informe (reintento 3×1 s, emergencia sin hueco, etc.).
6. Push de `dev` y de las etiquetas cuando Cristian lo indique.
7. Pendiente sin hacer, propuesto: que un solo proceso siembre y refresque la configuración con
   candado entre procesos (candidata a causar fallos intermitentes del arranque tras una
   actualización).
8. Actualizar trazabilidad y registro de riesgos (no se tocaron en esta sesión).

## Notas para quien continúe

- La suite reescribe `src/autoclave/cycles/user/*.json`: después de correrla,
  `git checkout -- src/autoclave/cycles/user`.
- No quitar `addopts` de `pyproject.toml` al correr pytest (ignora dos archivos rotos a propósito).
- La suite completa en serie tarda más de 1 h; usar `-n auto` (~18 min).
- Compilar: `python tools/entrega/compilar_entrega.py --etapa beta --sin-suite` desde `dev` limpio.
- Inno Setup está en `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`.
