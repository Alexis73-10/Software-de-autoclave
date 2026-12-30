# ui_qml/exportacion/captura_detalle.py
#
# RAC-01 (8-dic, pedido de Cristian Cubides): imagen de la vista del ciclo del
# Historial (Componentes/DetalleCiclo.qml dentro de la tarjeta de la ventana
# flotante) para la primera página del PDF del correo, «una copia de la
# visualización».
#
# El PDF se arma en un hilo de trabajo y Qt Quick solo dibuja en el hilo de la
# GUI, y las dos pantallas ya están dibujando: por eso la captura la hace un
# proceso aparte, `Autoclave.exe --rol captura-detalle --entrada E --salida S`
# (en desarrollo `python -m autoclave.exe_unico ...`), con la plataforma
# offscreen, sin backend ni red: lee los datos ya armados de E (JSON) y guarda
# la imagen en S (PNG). Ninguna salida, actuador ni dato del equipo cambia.
#
# capturar() lanza ese proceso con un tope y nunca lanza: si algo falla (o no
# termina a tiempo) devuelve False y el PDF sale como antes, sin esa página.

import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# tope del proceso de captura (arranque de Qt + QML + dibujo); DECISIÓN SIN CONFIRMAR
TOPE_CAPTURA_S = 45
# espera tras mostrar la ventana para que el QML termine de dibujar
_ESPERA_DIBUJO_MS = 400
_QML = "Exportacion/CapturaDetalleCiclo.qml"
_GRAFICA_VACIA = {"t_min": [], "temp_camara": [], "temp_ref": [], "pres_camara": []}


def datos_captura(ciclo: dict, grafica: dict | None, fases: list | None,
                  carga: dict | None = None, terminacion: dict | None = None) -> dict:
    """Textos de la vista del ciclo (los mismos de la fila del Historial,
    domain/resumen_sistema.ciclo_presentable) a partir del ciclo de
    GET /cycle/history/{id}/ticket, más la curva y las fases ya acumuladas
    (AcumuladorGrafica.datos / inicios_de_fase, como el Historial)."""
    from autoclave.ui_qml.domain import resumen_sistema as dominio
    c = ciclo if isinstance(ciclo, dict) else {}
    fila = dominio.ciclo_presentable({
        "id": c.get("id"), "numero_ciclo": c.get("numero_ciclo"),
        "fecha_inicio": c.get("fecha_inicio"), "programa_numero": c.get("programa_numero"),
        "programa_nombre": c.get("nombre_ciclo"), "resultado": c.get("resultado"),
        "operador": c.get("operador")})
    grafica = grafica if isinstance(grafica, dict) else dict(_GRAFICA_VACIA)
    return {
        "titulo_numero": fila["numero"],
        "fecha": fila["fecha"], "hora": fila["hora"],
        "programa": fila["programa"], "programa_nombre": fila["programa_nombre"],
        "resultado": fila["resultado"], "resultado_detalle": fila["resultado_detalle"],
        "operador": fila["operador"],
        "no_conforme": dominio.no_conforme(c),
        "grafica": grafica,
        "fases": list(fases or []),
        # MFG (1.1): marca de fallo o cancelación (AcumuladorGrafica.terminacion)
        "terminacion": terminacion if isinstance(terminacion, dict) else {},
        "grafica_disponible": bool(grafica.get("t_min")),
        "carga": carga if isinstance(carga, dict) else {},
    }


def _comando(entrada: str, salida: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--rol", "captura-detalle", "--entrada", entrada, "--salida", salida]
    return [sys.executable, "-m", "autoclave.exe_unico", "--rol", "captura-detalle",
            "--entrada", entrada, "--salida", salida]


def capturar(datos: dict, ruta_png, idioma: str = "es", tope_s: float = TOPE_CAPTURA_S,
             ejecutar=subprocess.run) -> bool:
    """Guarda en `ruta_png` la imagen de la vista del ciclo (datos_captura).
    True solo si el proceso terminó bien y dejó una imagen. Nunca lanza."""
    ruta_png = Path(ruta_png)
    try:
        with tempfile.TemporaryDirectory() as carpeta:
            entrada = Path(carpeta) / "captura.json"
            entrada.write_text(json.dumps({"idioma": idioma, "datos": datos},
                                          ensure_ascii=False), encoding="utf-8")
            entorno = dict(os.environ)
            entorno["QT_QPA_PLATFORM"] = "offscreen"
            opciones = {}
            if sys.platform == "win32":
                opciones["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = ejecutar(_comando(str(entrada), str(ruta_png)), env=entorno, timeout=tope_s,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **opciones)
        if getattr(r, "returncode", 1) != 0:
            logger.warning("Captura de la vista del ciclo fallida (código %s)",
                           getattr(r, "returncode", None))
            return False
        return ruta_png.is_file() and ruta_png.stat().st_size > 0
    except subprocess.TimeoutExpired:
        logger.warning("Captura de la vista del ciclo sin terminar en %s s", tope_s)
    except Exception as e:
        logger.warning("Captura de la vista del ciclo fallida (%s)", type(e).__name__)
    return False


def main(argv=None) -> int:
    """Rol `captura-detalle`: --entrada JSON {"idioma", "datos"} --salida PNG.
    Salida 0 con la imagen guardada; 2 argumentos; 3 error."""
    import argparse
    parser = argparse.ArgumentParser(prog="captura-detalle")
    parser.add_argument("--entrada", required=True)
    parser.add_argument("--salida", required=True)
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        pedido = json.loads(Path(args.entrada).read_text(encoding="utf-8"))
        datos = pedido.get("datos") or {}
        idioma = pedido.get("idioma") or "es"
        return 0 if _dibujar(datos, idioma, args.salida) else 3
    except Exception:
        logger.exception("Captura de la vista del ciclo fallida")
        return 3


def _dibujar(datos: dict, idioma: str, salida: str) -> bool:
    # app.py fija las fuentes de offscreen al importarse y registra los
    # singletons QML (I18n, PosicionCard...) de las pantallas reales
    from autoclave.ui_qml import app as app_qml
    from autoclave.ui_qml.bridge import i18n_qml
    from autoclave import i18n
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlComponent, QQmlEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401  (grabWindow del Window de QML)

    i18n.cargar()
    i18n.fijar_idioma(idioma)
    i18n_qml.instancia._consultar = lambda: None   # sin backend: sin sondeo del idioma
    app = QGuiApplication.instance() or QGuiApplication([])
    app_qml.forzar_tema_claro(app)
    app_qml._cargar_fuentes()
    faltan = app_qml.fuentes_faltantes()
    if faltan:
        logger.warning("Captura de la vista del ciclo con fuentes faltantes: %s", faltan)
    engine = QQmlEngine()
    engine.addImportPath(app_qml.QML_DIR)
    comp = QQmlComponent(engine, QUrl.fromLocalFile(os.path.join(app_qml.QML_DIR, _QML)))
    titulo = i18n.t("menu.ciclo_titulo") + " " + str(datos.get("titulo_numero") or "")
    ventana = comp.createWithInitialProperties({"titulo": titulo, "datos": datos})
    if ventana is None:
        logger.error("Captura de la vista del ciclo: %s", comp.errorString())
        return False
    ventana.show()
    espera = QEventLoop()
    QTimer.singleShot(_ESPERA_DIBUJO_MS, espera.quit)
    espera.exec()
    imagen = ventana.grabWindow()
    ok = (not imagen.isNull()) and imagen.save(salida, "PNG")
    ventana.close()
    return bool(ok)
