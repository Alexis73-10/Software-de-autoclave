# Arranque rápido (ARV, 29-dic-2026)

Pedido de Cristian Cubides: respuesta visual desde el primer instante, sin quitar comprobaciones. Aprobó el mockup «Logo inmediato e intro corta». Sin revisión de seguridad formal ni banco. Entrega no compilada.

## Causa

Las comprobaciones del backend tardaban menos que la presentación: la intro animaba 3,5 s, repetía las etapas ya cumplidas (hasta 2,8 s) y salía en 1 s; el equipo se liberaba al terminar todo eso. Además, hasta que Qt cargaba no se veía nada.

## Tiempos (compilado en Linux, módulo E/S simulado, segundos desde abrir)

| Momento | Antes | Después |
|---|---|---|
| Logo visible | 3,7 | 1,1 (primer cuadro de la interfaz) |
| Comprobaciones terminadas | 3,0–3,2 | 2,2 |
| Equipo liberado | 8,8–9,0 | 3,4 |

Dos corridas en caliente después del cambio; la primera corrida tras compilar, en frío, tardó 9,8 s y no tiene valor anterior comparable. **No son los tiempos del PC del equipo**, donde no se ha medido.

La ventana inicial es solo de Windows. Bajo Wine, con Python de Windows, apareció 0,43–0,47 s después de iniciar el proceso, en claro y oscuro, y se cerró con el aviso de la interfaz y con el tope.

## Cambios

- **ARV-01:** ventana inicial Win32 desde el lanzador (`estacion/ventana_inicial.py`). Reemplaza la decisión EST-08.
- **ARV-02:** intro sin cuadro oscuro, halo ni volutas; logo y progreso real desde el primer cuadro; sin repetición de etapas.
- **ARV-03:** prioridad normal. El Programador de tareas usa 7 (por debajo de lo normal) si la tarea no la fija.
- **ARV-04:** si el PID del backend anterior no existe, no se abre PowerShell.
- `lanzador.log` registra los segundos entre la creación del proceso y el inicio del código: separa la carga del ejecutable (disco, antivirus) del tiempo del programa.

La retención del control hasta la interfaz lista (ARQ) y las 8 etapas no cambian.

## No se hizo

- Generar la caché de QML al final del Setup: es por usuario y el Setup corre elevado; solo ayudaría en la primera apertura.
- Carga diferida de pantallas: se decide con la medición en el equipo.

## `DECISIÓN SIN CONFIRMAR`

- Tope de 30 s de la ventana inicial.

## Pruebas

118 archivos de prueba relacionados. En Linux fallan también en `dev` las que exigen Tahoma y Consolas y otras propias de Windows; la única falla propia de la rama se corrigió. No se corrió la suite completa.

## Pendiente

Banco ARV-B1 a ARV-B5: tiempos reales, las dos pantallas (no se vio la ventana con dos monitores) y antivirus.
