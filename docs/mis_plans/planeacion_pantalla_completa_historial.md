# Gráfica a pantalla completa en el detalle de un ciclo (PCH) — versión 1.1

Pedido de Cristian, 23-dic-2026. Aprobado el mismo día, con mockup, para la **1.1**; la 1.0 no cambia. **Implementado** el 30-dic en `dev-1.1` (junto con MFG).
El número `V11-NN` se asigna al integrar el plan en `planeacion_v1_1.md` (hay otros planes de la 1.1 en ramas sin unir).

Mockups (carpeta del proyecto, no versionados): `grafica_historial/2_mockup_pantalla_completa_vertical.png` y `3_mockup_pantalla_completa_horizontal.png`.

## Situación actual (dev dfb082b5, beta.24)

`DetalleCiclo.qml` usa `GraficaCiclo` con `modoPantallaCompleta: true`: ya tiene cursor con tarjeta de valores y zoom con dos dedos. Falta el botón de pantalla completa de Ciclo en curso. Su botón CERRAR cierra la ventana, igual que la X (en Reportes, igual que «Volver»).

## Cambio

- **PCH-01:** en la tarjeta de la gráfica del detalle, el botón de pantalla completa (`pantalla_completa.svg`) reemplaza a CERRAR. El botón Tiempos no se muestra: el detalle no recibe esos datos.
- **PCH-02:** al tocarlo, la misma gráfica ocupa toda la pantalla, sobre el menú y la ventana, con cursor, zoom y botón CERRAR. CERRAR vuelve al detalle del ciclo, no al menú.
- **PCH-03:** al estar en `DetalleCiclo`, aplica a los cuatro usos: Último ciclo, Ciclos hoy, Historial y Reportes. El mockup muestra Historial.
- **PCH-04:** sin curva disponible (`graficaDisponible` false), el botón no se muestra.
- **PCH-05:** la pantalla completa se cierra sola si se cierra el detalle o la ventana, o si cambia el ciclo.
- **PCH-06:** `Exportacion/CapturaDetalleCiclo.qml` también usa `DetalleCiclo`: el PDF no debe mostrar el botón nuevo.

Solo presentación: sin cambios en backend, base de datos ni control.

## Por definir al implementar (resuelto el 30-dic)

La capa usa el mismo criterio que las demás ventanas: se cierra con `Capas.cierreSolicitado`, que emite `Main.qml` ante un aviso de seguridad urgente. Una pérdida de conexión no la cierra. La señal `cerrarPulsado` de `DetalleCiclo.qml` se retiró. Texto original:

- Un aviso crítico cierra hoy la pantalla completa en Ciclo en curso (`avisoCritico`). Revisar qué avisos se ven sobre las ventanas del menú y aplicar el mismo criterio.
- Coordinar con MFG (`planeacion_marca_fin_grafica.md`, marca de fallo o cancelación): modifica la misma `GraficaCiclo.qml`.

## Pruebas

- Toque en el botón, apertura, cursor y zoom en pantalla completa, y regreso al detalle, en los cuatro usos, vertical y horizontal.
- PCH-04, PCH-05 y PCH-06; textos sin recortes y zona táctil mínima; tema claro y oscuro.
- Capturas con `xvfb` y OpenGL: la plataforma `offscreen` no dibuja la tarjeta de valores ni los íconos.
