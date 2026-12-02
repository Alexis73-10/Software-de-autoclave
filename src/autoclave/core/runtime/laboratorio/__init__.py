# core/runtime/laboratorio/
#
# Conexión del lector de la ventana «Carga» con el Software de trazabilidad de
# laboratorio de Especifika (LAB, 2-dic; informe
# docs/informes/laboratorio_autoclave/R_informe.md). Producto separado: el
# autoclave implementa por su cuenta el contrato de la API
# (`/api/v1/autoclave/...`), sin código compartido.
#
# - identificador.py: formato `<PREFIJO>-<7 dígitos><Luhn>`, lote, prefijos.
# - configuracion.py: data/laboratorio.json (ausente o inválido = deshabilitado).
# - envio.py: cuerpo del PUT del ciclo y mapeo de resultados (puro).
# - cola.py: estado persistente (ciclos abiertos, cola de envíos, rechazados).
# - cliente.py: HTTP con la biblioteca estándar (urllib), tiempos cortos.
# - servicio.py: hilo trabajador (verificación en caché, enlace con el ciclo
#   de la base, envíos con reintento).
#
# Nada de esto toca el control del ciclo, las fases, las salidas ni la
# seguridad de la cámara; ningún error de red detiene la producción (D-13/D-14).
