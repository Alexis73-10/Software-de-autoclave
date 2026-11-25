---
name: sonda-ui
description: Operar y revisar las dos pantallas QML del autoclave (puerta 1 y puerta 2) como un operador, con la sonda SUI (MCP sonda-ui o tools/sonda_ui/cli.py): leer el árbol de ítems, tocar, arrastrar, pellizcar, escribir con el teclado en pantalla, esperar y preparar condiciones con el M31 simulado. Úsala para verificar en vivo un cambio de interfaz o reproducir un flujo de la UI, solo desde un worktree.
---

# Sonda de interacción con la UI (SUI)

Plan: `docs/mis_plans/planeacion_sonda_ui.md`. Código: `tools/sonda_ui/`.

## Iniciar

1. Trabaja en un worktree (la sonda se niega en el repositorio principal).
2. `sesion_iniciar` (MCP) o `python tools/sonda_ui/cli.py iniciar` [`--visible --escala 0.4`].
   Levanta el backend real contra el M31 simulado (127.0.0.1:15020) y las dos
   pantallas offscreen con su sonda (127.0.0.1:18761 y :18762). Tarda ~10 s; la
   intro de arranque dura ~30 s más.
3. Cuenta de prueba del worktree: usuario `sondaing`, contraseña `sonda1234` (ingeniero).
4. Al terminar: `sesion_detener` (restaura `modbus_link.json` y los programas reescritos).

## Cómo trabajar (pocos tokens)

- Prefiere `instantanea(puerta)` (solo interactivos, tope 250) y `buscar` a `captura`.
  Acota con `raiz` (ref u objectName). La captura es apoyo para lo visual.
- Cada nodo: `ref` (p1e37), `t` tipo, `on` objectName (o `ctx` del ancestro con nombre),
  `tx` texto, `rol`/`nom` accesibles, `r` [x, y, w, h], `en`: 0 si deshabilitado,
  `desv` si el centro lo recibe otro ítem (algo lo tapa).
- **Refresca la instantánea tras cada acción**: la pantalla cambia. Una ref sirve
  mientras su ítem viva; si responde `ref_vencida`, pide otra instantánea.
- Acciones: `tocar(ref)`, `tocar_en(puerta, x, y)` (lienzo 1200 × 1920),
  `arrastrar(ref, dx)` (deslizadores: la manija `manijaDeslizadorInicio`),
  `dos_dedos(ref, sep0, sep1, eje)` (zoom de la gráfica), `teclear(puerta, texto)`
  (abre antes el teclado tocando el campo; confirma con `teclaConfirmar`).
- `esperar(puerta, objectName=...)` o `esperar(campo="machine_state", igual="CICLO")`, tope 30 s.
- Prepara condiciones solo con `m31` (DI, AI en µA o `kpa`, RTD en °C) y con la propia UI.
- Revisa `avisos_qml(puerta)` tras los pasos importantes; `aviso: toque_desviado` en
  una respuesta es un hallazgo (otro ítem tapa el control).

## Límites (no los evites)

- Solo como operador: no fija propiedades ni invoca métodos (no existe esa operación).
- No acciona apagar, reiniciar, restaurar, respaldo, instalación, módulo, red, fecha/hora,
  correo, impresión ni cierre de fábrica: responde `prohibido`.
- Solo 127.0.0.1, con token; solo en worktree; nunca contra el módulo real ni en el banco con vapor.
- Herramienta de desarrollo (no es SOUP); si se usa como evidencia, regístrala como herramienta del SGC.
- Cada acción queda en `docs/informes/sonda_ui/sesiones/<fecha>/`.

## Sin MCP (chat)

`python tools/sonda_ui/cli.py <op> clave=valor ... [--buzon]`; con `--buzon` la petición va
por `_sonda_buzon/` del repositorio principal (para quien no alcanza 127.0.0.1); el token
está en `_sonda_buzon/sesion.json`.
