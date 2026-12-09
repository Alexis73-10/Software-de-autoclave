# tests/banco/hor_escenarios_g.py
#
# RAC-03/RAC-04 (8-dic): botones de envío por correo de la bitácora (Opciones ›
# Bitácora) y del informe de fallos (Reportes), con un ingeniero con sesión.
# Lo ejecuta tests/banco/hor_capturas.py (qml, ACCIONES, _d_abrir y _D_QML del
# grupo D a la vista).

_G_VIVOS = []


def _config_con_guardados():
    """Correo de ejemplo con un destinatario guardado (los envíos de RAC-03/04
    solo van a los guardados)."""
    from autoclave.ui_qml import historial_ejemplo as ejemplo
    config = ejemplo.config_correo_ejemplo()
    config.destinos = [{"nombre": "Calidad", "correo": "calidad@ejemplo.com"}]
    return config


def _g_acciones_ingeniero():
    from autoclave.ui_qml import historial_ejemplo as ejemplo
    from autoclave.ui_qml.bridge.acciones_ciclos import AccionesCiclos
    a = AccionesCiclos(ejemplo.BackendEjemplo(), cargar_config=_config_con_guardados,
                       enviar=ejemplo.enviar_ejemplo, ejecutar=lambda t: t(),
                       rol_actual=lambda: "ingeniero")
    _G_VIVOS.append(a)
    return a


def _g_bitacora(modal):
    def f(win, h, op):
        op.setProperty("acciones", _g_acciones_ingeniero())
        op.setProperty("sesionActiva", True)
        h.QTest.qWait(400)
        if modal:
            for o in h.por_nombre("botonEnviarBitacora"):
                h.tocar(o)
                break
    return f


for _n, _m in (("g_bitacora_correo", False), ("g_bitacora_correo_modal", True)):
    ACCIONES[_n] = (lambda m: (lambda win, h: _d_abrir(win, h, "bitacora", _g_bitacora(m))))(_m)  # noqa: F821
    qml(_n, _D_QML, accion="py:" + _n)  # noqa: F821


def _g_informe_modal(win, h):
    for o in h.por_nombre("contenidoReportes"):
        o.setProperty("contentY", max(0, o.property("contentHeight") - o.property("height")))
    h.QTest.qWait(500)
    for o in h.por_nombre("botonEnviarInformeFallos"):
        h.tocar(o)
        break


ACCIONES["reportes_informe_fallos_modal"] = _g_informe_modal  # noqa: F821
