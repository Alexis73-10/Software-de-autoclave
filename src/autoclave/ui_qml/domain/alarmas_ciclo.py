# ui_qml/domain/alarmas_ciclo.py
#
# RAC-02 (8-dic, pedido de Cristian Cubides): sección «Alarmas del ciclo» del
# PDF del correo, a partir de las filas de alarmas_historial del ciclo que
# publica GET /cycle/history/{id}/ticket (`ciclo["alarmas"]`, FC-03). Puro, sin
# Qt: solo arma los textos. El código se muestra con codigo_visible (MES-04) y
# el título en el idioma vigente (el mismo del ticket).

from autoclave.services.domain.logging.ticket_formatter import (alarmas_validas, hora_alarma,
                                                                titulo_alarma)
from autoclave.state_machine.alarms.catalogo import codigo_visible


def seccion_alarmas(alarmas, idioma: str, t) -> dict | None:
    """{"titulo", "columnas": [4], "filas": [[aparición, código, alarma,
    resuelta]]} o None si el ciclo no tuvo alarmas. `t(clave, **kw)`: el
    traductor (i18n.t). Una alarma sin resolver al cerrar dice «Sin resolver»."""
    filas = alarmas_validas(alarmas)
    if not filas:
        return None
    sin_resolver = t("exportacion.alarmas_sin_resolver")
    return {
        "titulo": t("exportacion.alarmas_titulo", n=len(filas)),
        "columnas": [t("exportacion.alarmas_col_aparicion"), t("exportacion.alarmas_col_codigo"),
                     t("exportacion.alarmas_col_alarma"), t("exportacion.alarmas_col_resuelta")],
        "filas": [[hora_alarma(a.get("aparecida")), codigo_visible(str(a.get("codigo"))),
                   titulo_alarma(a, idioma),
                   hora_alarma(a.get("resuelta")) if a.get("resuelta") else sin_resolver]
                  for a in filas],
    }
